"""统一日志配置。

CLI / 服务共用：终端（rich 彩色）+ 落盘文件双通道。

- 终端：开发者本地排障。
- 文件：`data_dir()/logs/server.log`。Windows 打包版后端控制台被 Tauri
  用 CREATE_NO_WINDOW 抑制，任务日志里「详细原因已记录在服务端日志」指的
  就是这份文件——客户机器出问题时把 server.log 发回来即可定位。

业务模块入口（LogManager 单例）：

- ``get_logger(name)``：取统一配置的 stdlib Logger（幂等，额外落
  ``data/logs/task.log``，午夜轮转）。
- ``log_manager.add_task_log(job_id, msg, level)``：任务级日志（自动走
  前端翻译，带 ``[Job:xxx]`` 前缀）。
- ``log_manager.clean_logs()`` / ``log_manager.shutdown()``：task.log
  清理与优雅关闭。
"""

from __future__ import annotations

import logging
import logging.handlers
import threading
import weakref
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Optional, Union

from rich.console import Console
from rich.logging import RichHandler

from app.utils.task_log_translation import translate_task_log

_SERVER_LOG_NAME = "server.log"
_SERVER_LOG_MAX_BYTES = 5 * 1024 * 1024
_SERVER_LOG_BACKUPS = 3

_TASK_LOG_NAME = "task.log"
_TASK_LOG_BACKUPS = 30
_TASK_LOG_FMT = "%(asctime)s | %(name)s | %(levelname)s | %(message)s"
_CONSOLE_FMT = "{message}"

_LEVEL_NAMES = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARN": logging.WARNING,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}


def _attach_file_handler(root: logging.Logger) -> logging.Handler | None:
    """把落盘日志挂到根 logger；同一路径只挂一次（幂等）。"""
    from app.core.paths import data_dir

    try:
        log_dir = data_dir() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        # 数据目录不可写（异常环境）时不落盘，不阻塞启动。
        return None

    try:
        target = str((log_dir / _SERVER_LOG_NAME).resolve(strict=False))
    except (OSError, RuntimeError):
        return None
    for existing in root.handlers:
        if (
            isinstance(existing, logging.handlers.RotatingFileHandler)
            and getattr(existing, "baseFilename", "") == target
        ):
            return existing

    try:
        handler = logging.handlers.RotatingFileHandler(
            target,
            maxBytes=_SERVER_LOG_MAX_BYTES,
            backupCount=_SERVER_LOG_BACKUPS,
            encoding="utf-8",
        )
    except OSError:
        return None
    handler.setLevel(logging.INFO)
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    root.addHandler(handler)
    return handler


def setup_logging(verbose: bool = False, console: Console | None = None) -> None:
    """初始化根日志：rich 控制台（终端可见）+ 落盘文件（排障用）。

    verbose=True 时输出 DEBUG，否则 INFO。可传入已有 Console 复用。
    重复调用安全：处理器按类型/路径去重，不会叠加。
    """
    level = logging.DEBUG if verbose else logging.INFO
    root = logging.getLogger()
    root.setLevel(level)
    _attach_file_handler(root)
    if not any(isinstance(h, RichHandler) for h in root.handlers):
        root.addHandler(
            RichHandler(
                console=console,
                rich_tracebacks=True,
                show_path=False,
            )
        )


class SingletonMeta(type):
    """线程安全的单例元类：按 (cls, args, kwargs) 缓存实例。"""

    _instances: dict = {}
    _lock: threading.Lock = threading.Lock()

    def __call__(cls, *args, **kwargs):
        key = (cls, args, frozenset(kwargs.items()))
        with cls._lock:
            if key not in cls._instances:
                instance = super().__call__(*args, **kwargs)
                cls._instances[key] = instance
        return cls._instances[key]


class LogManager(metaclass=SingletonMeta):
    """任务日志管理器（单例）。

    - 控制台：默认交给根 logger（``setup_logging`` 已挂 RichHandler），
      避免重复打印；显式 ``console=True`` 时才在本 logger 上挂独立控制台。
    - 文件：``data/logs/task.log``（TimedRotatingFileHandler，午夜轮转）。
    - ``get_logger`` 幂等：同一 logger 不会叠加重复 handler。
    - propagate 保持默认 True：任务运行期根 logger 上的 ``_JobLogHandler``
      才能把日志捕获进前端 Console。
    """

    def __init__(self) -> None:
        self.log_dir: Optional[Path] = None
        self._task_file_handler: Optional[TimedRotatingFileHandler] = None
        self._task_loggers: weakref.WeakSet[logging.Logger] = weakref.WeakSet()
        self._lock = threading.Lock()

    @staticmethod
    def _default_log_dir() -> Path:
        # 局部导入，避免与 app.core.paths 形成导入环
        from app.core.paths import data_dir

        return data_dir() / "logs"

    def _detach_and_close_task_handler(self) -> None:
        """摘除并关闭当前 task handler；调用方必须持有 ``self._lock``。"""
        handler = self._task_file_handler
        if handler is not None:
            for log in list(self._task_loggers):
                log.removeHandler(handler)
            handler.close()
            self._task_file_handler = None
        self._task_loggers.clear()

    def _ensure_task_file_handler(
        self, log_path: Optional[Union[str, Path]] = None
    ) -> Optional[TimedRotatingFileHandler]:
        """确保 task.log 轮转 handler 就绪；同一路径只创建一次（幂等）。"""
        with self._lock:
            target_dir: Optional[Path]
            if log_path:
                target_dir = Path(log_path)
            else:
                if self._task_file_handler is not None:
                    return self._task_file_handler
                try:
                    target_dir = self._default_log_dir()
                except Exception:  # noqa: BLE001 - 数据目录解析失败时不落盘
                    return None

            try:
                target_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                return None

            # FileHandler 会把 baseFilename 保存为绝对路径；同时解析符号链接，
            # 避免 /var 与 /private/var 等同一路径别名被误判为切换目录。
            try:
                target = str((target_dir / _TASK_LOG_NAME).resolve(strict=False))
            except (OSError, RuntimeError):
                return None
            if (
                self._task_file_handler is not None
                and getattr(self._task_file_handler, "baseFilename", "") == target
            ):
                return self._task_file_handler

            try:
                handler = TimedRotatingFileHandler(
                    target,
                    when="midnight",
                    interval=1,
                    backupCount=_TASK_LOG_BACKUPS,
                    encoding="utf-8",
                )
            except OSError:
                return None
            handler.setLevel(logging.INFO)
            handler.setFormatter(logging.Formatter(_TASK_LOG_FMT))
            self._detach_and_close_task_handler()
            self.log_dir = target_dir
            self._task_file_handler = handler
            return handler

    def get_logger(
        self,
        name: Optional[str] = None,
        *,
        level: int = logging.INFO,
        console: bool = False,
        file: bool = True,
        log_path: Optional[Union[str, Path]] = None,
    ) -> logging.Logger:
        """取一个统一配置的 stdlib Logger（幂等，可重复调用）。

        - ``console=False``（默认）：控制台输出交给根 logger，避免重复打印。
        - ``file=True``：挂 ``task.log`` 轮转文件 handler。
        - ``propagate`` 保持 True，保证任务日志能被根上的 ``_JobLogHandler`` 捕获。
        """
        log = logging.getLogger(name or __name__)
        log.setLevel(level)

        if file:
            handler = self._ensure_task_file_handler(log_path)
            if handler is not None:
                with self._lock:
                    if handler is self._task_file_handler:
                        if not any(
                            isinstance(h, TimedRotatingFileHandler) for h in log.handlers
                        ):
                            log.addHandler(handler)
                        if handler in log.handlers:
                            self._task_loggers.add(log)

        if console and not any(isinstance(h, RichHandler) for h in log.handlers):
            rich_handler = RichHandler(
                show_time=False, show_path=False, rich_tracebacks=True
            )
            rich_handler.setFormatter(
                logging.Formatter(_CONSOLE_FMT, style="{", datefmt="[%X]")
            )
            log.addHandler(rich_handler)

        return log

    def add_task_log(self, job_id: Optional[str], msg: str, level: str = "INFO") -> None:
        """任务级日志：自动走前端翻译，带 ``[Job:xxx]`` 前缀。"""
        text = (msg or "").strip()
        if not text:
            return
        normalized = (level or "INFO").upper()
        level_no = _LEVEL_NAMES.get(normalized, logging.INFO)
        translated = translate_task_log(text, level=normalized)
        if not translated:
            translated = text
        prefix = f"[Job:{job_id}] " if job_id else ""
        self.get_logger("app.task").log(level_no, f"{prefix}{translated}")

    def clean_logs(self, keep_last_n: int = 10) -> None:
        """只保留最近 n 个轮转任务日志（``task.log*``）；0 表示全删。"""
        if self.log_dir is None:
            return
        logs = sorted(p for p in self.log_dir.glob(f"{_TASK_LOG_NAME}*") if p.is_file())
        if keep_last_n <= 0:
            files_to_delete = logs
        else:
            files_to_delete = logs[:-keep_last_n] if len(logs) > keep_last_n else []
        for path in files_to_delete:
            try:
                path.unlink()
            except OSError:
                self.get_logger(__name__).warning("无法删除日志文件 %s", path)

    def shutdown(self) -> None:
        """关闭并摘除本管理器创建的 task.log handler（优雅退出用）。"""
        with self._lock:
            self._detach_and_close_task_handler()


log_manager = LogManager()


def get_logger(name: Optional[str] = None, **kwargs) -> logging.Logger:
    """模块级便捷入口，等价于 ``log_manager.get_logger(name, **kwargs)``。"""
    return log_manager.get_logger(name, **kwargs)
