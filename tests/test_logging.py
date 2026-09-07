"""Logging must remain optional infrastructure during service startup."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

import app.utils.logging as logging_utils


def _isolated_manager() -> logging_utils.LogManager:
    """Build a manager without sharing the module-level singleton's state."""
    manager = object.__new__(logging_utils.LogManager)
    logging_utils.LogManager.__init__(manager)
    return manager


def _reset_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    return logger


def test_get_logger_stays_usable_when_task_log_cannot_open(monkeypatch, tmp_path):
    """A task.log permission failure must not prevent callers from logging."""

    def deny_open(*_args, **_kwargs):
        raise PermissionError("task log is read-only")

    monkeypatch.setattr(logging_utils, "TimedRotatingFileHandler", deny_open)
    manager = _isolated_manager()
    logger = _reset_logger("app.test.logging.permission")

    try:
        returned = manager.get_logger(logger.name, log_path=tmp_path)

        assert returned is logger
        returned.info("console logging remains usable")
        assert returned.handlers == []
    finally:
        manager.shutdown()
        _reset_logger(logger.name)


def test_server_file_open_failure_does_not_block_logging(monkeypatch, tmp_path):
    """A server.log permission failure must degrade to non-file logging."""

    class DeniedRotatingFileHandler(logging.Handler):
        def __init__(self, *_args, **_kwargs):
            raise PermissionError("server log is read-only")

    monkeypatch.setattr(
        logging_utils.logging.handlers,
        "RotatingFileHandler",
        DeniedRotatingFileHandler,
    )
    monkeypatch.setattr("app.core.paths.data_dir", lambda: tmp_path)
    root = logging.Logger("isolated-root")

    assert logging_utils._attach_file_handler(root) is None
    root.info("fallback logging remains usable")
    assert root.handlers == []


def test_relative_server_log_path_is_reused_by_attach_and_setup(monkeypatch, tmp_path):
    """Equivalent relative server paths must not stack file handlers."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("app.core.paths.data_dir", lambda: Path("relative-data"))
    root = logging.Logger("isolated-relative-root")
    monkeypatch.setattr(logging_utils.logging, "getLogger", lambda: root)

    try:
        first = logging_utils._attach_file_handler(root)
        assert first is not None

        logging_utils.setup_logging()
        logging_utils.setup_logging()

        server_handlers = [
            handler
            for handler in root.handlers
            if isinstance(handler, logging.handlers.RotatingFileHandler)
        ]
        assert server_handlers == [first]
    finally:
        for handler in list(root.handlers):
            root.removeHandler(handler)
            handler.close()


def test_server_log_symlink_loop_fails_open(monkeypatch, tmp_path):
    """A circular server.log symlink must not interrupt logging setup."""
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    try:
        (log_dir / "server.log").symlink_to("server.log")
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlinks are unavailable: {exc}")
    monkeypatch.setattr("app.core.paths.data_dir", lambda: tmp_path)
    root = logging.Logger("isolated-loop-root")

    assert logging_utils._attach_file_handler(root) is None
    assert root.handlers == []


def test_shutdown_detaches_shared_task_handler_from_every_logger(tmp_path):
    """Shutdown must not leave a closed shared handler attached to any logger."""
    manager = _isolated_manager()
    first = _reset_logger("app.test.logging.first")
    second = _reset_logger("app.test.logging.second")

    try:
        manager.get_logger(first.name, log_path=tmp_path)
        manager.get_logger(second.name, log_path=tmp_path)
        handler = manager._task_file_handler

        assert handler is not None
        assert handler in first.handlers
        assert handler in second.handlers

        manager.shutdown()

        assert handler not in first.handlers
        assert handler not in second.handlers
        assert manager._task_file_handler is None
    finally:
        manager.shutdown()
        _reset_logger(first.name)
        _reset_logger(second.name)


def test_switching_task_log_path_detaches_and_closes_previous_handler(tmp_path):
    """Replacing task.log must not leak the previous path's shared handler."""
    manager = _isolated_manager()
    first = _reset_logger("app.test.logging.switch.first")
    second = _reset_logger("app.test.logging.switch.second")
    replacement_owner = _reset_logger("app.test.logging.switch.replacement")

    try:
        manager.get_logger(first.name, log_path=tmp_path / "first")
        manager.get_logger(second.name, log_path=tmp_path / "first")
        previous = manager._task_file_handler
        assert previous is not None

        manager.get_logger(replacement_owner.name, log_path=tmp_path / "second")

        replacement = manager._task_file_handler
        assert replacement is not None
        assert replacement is not previous
        assert previous not in first.handlers
        assert previous not in second.handlers
        assert previous._closed is True
        assert replacement in replacement_owner.handlers
        assert replacement._closed is False
    finally:
        manager.shutdown()
        _reset_logger(first.name)
        _reset_logger(second.name)
        _reset_logger(replacement_owner.name)


def test_shutdown_allows_reinitialization_and_closes_each_handler(tmp_path):
    """A manager can create a fresh working handler after a full shutdown."""
    manager = _isolated_manager()
    logger = _reset_logger("app.test.logging.reinitialize")

    try:
        manager.get_logger(logger.name, log_path=tmp_path)
        first = manager._task_file_handler
        assert first is not None

        manager.shutdown()

        assert first not in logger.handlers
        assert first._closed is True

        manager.get_logger(logger.name, log_path=tmp_path)
        second = manager._task_file_handler
        assert second is not None
        assert second is not first
        assert second in logger.handlers
        assert second._closed is False

        manager.shutdown()

        assert second not in logger.handlers
        assert second._closed is True
    finally:
        manager.shutdown()
        _reset_logger(logger.name)


def test_same_relative_log_path_reuses_handler_across_loggers(monkeypatch, tmp_path):
    """Equivalent relative paths must not replace the shared task handler."""
    monkeypatch.chdir(tmp_path)
    manager = _isolated_manager()
    first = _reset_logger("app.test.logging.relative.first")
    second = _reset_logger("app.test.logging.relative.second")

    try:
        manager.get_logger(first.name, log_path="relative-logs")
        original = manager._task_file_handler
        assert original is not None

        manager.get_logger(second.name, log_path="relative-logs")

        assert manager._task_file_handler is original
        assert original in first.handlers
        assert original in second.handlers
        assert original._closed is False
    finally:
        manager.shutdown()
        _reset_logger(first.name)
        _reset_logger(second.name)


def test_task_log_reuses_relative_symlink_and_resolved_path(monkeypatch, tmp_path):
    """Path aliases for one directory must share the same task handler."""
    real_dir = tmp_path / "real-logs"
    real_dir.mkdir()
    alias_dir = tmp_path / "alias-logs"
    alias_dir.symlink_to(real_dir, target_is_directory=True)
    monkeypatch.chdir(tmp_path)
    manager = _isolated_manager()
    first = _reset_logger("app.test.logging.alias.first")
    second = _reset_logger("app.test.logging.alias.second")

    try:
        manager.get_logger(first.name, log_path=Path("alias-logs"))
        original = manager._task_file_handler
        assert original is not None

        manager.get_logger(second.name, log_path=real_dir.resolve())

        assert manager._task_file_handler is original
        assert original in first.handlers
        assert original in second.handlers
        assert original._closed is False
    finally:
        manager.shutdown()
        _reset_logger(first.name)
        _reset_logger(second.name)


def test_failed_log_path_replacement_preserves_existing_handler(monkeypatch, tmp_path):
    """A failed replacement must leave the previous logging channel intact."""
    manager = _isolated_manager()
    original_owner = _reset_logger("app.test.logging.failed-switch.original")
    failed_owner = _reset_logger("app.test.logging.failed-switch.new")

    try:
        manager.get_logger(original_owner.name, log_path=tmp_path / "working")
        original = manager._task_file_handler
        assert original is not None

        def deny_open(*_args, **_kwargs):
            raise PermissionError("replacement path is read-only")

        monkeypatch.setattr(logging_utils, "TimedRotatingFileHandler", deny_open)
        returned = manager.get_logger(failed_owner.name, log_path=tmp_path / "denied")

        assert returned is failed_owner
        assert manager._task_file_handler is original
        assert original in original_owner.handlers
        assert original not in failed_owner.handlers
        assert original._closed is False
    finally:
        manager.shutdown()
        _reset_logger(original_owner.name)
        _reset_logger(failed_owner.name)


def test_task_log_symlink_loop_preserves_existing_handler(tmp_path):
    """A circular replacement target must leave the working handler intact."""
    manager = _isolated_manager()
    original_owner = _reset_logger("app.test.logging.loop.original")
    failed_owner = _reset_logger("app.test.logging.loop.new")
    loop_dir = tmp_path / "loop"
    loop_dir.mkdir()
    try:
        (loop_dir / "task.log").symlink_to("task.log")
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlinks are unavailable: {exc}")

    try:
        manager.get_logger(original_owner.name, log_path=tmp_path / "working")
        original = manager._task_file_handler
        assert original is not None

        returned = manager.get_logger(failed_owner.name, log_path=loop_dir)

        assert returned is failed_owner
        assert manager._task_file_handler is original
        assert original in original_owner.handlers
        assert original not in failed_owner.handlers
        assert original._closed is False
    finally:
        manager.shutdown()
        _reset_logger(original_owner.name)
        _reset_logger(failed_owner.name)
