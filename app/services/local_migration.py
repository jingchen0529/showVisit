"""桌面旧库只读检测、SQLite 一致性备份与分批续传。"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.core import paths
from app.core.config import load_config
from app.services.license_client import get_license_client
from app.services.migration_records import (
    TABLES,
    check_receipt,
    empty_migration_summary,
    inspect_sqlite_file,
    invalid_count,
    iter_sqlite_migration_batches,
    merge_summary,
    open_readonly_sqlite,
)
from app.services.remote_client import RemoteCloudError, get_remote_client

_migration_lock = threading.Lock()


def _migration_state_path() -> Path:
    return paths.data_dir() / "local_migration_state.json"


def _load_migration_state() -> dict[str, Any]:
    try:
        data = json.loads(_migration_state_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_migration_state(data: dict[str, Any]) -> None:
    p = _migration_state_path()
    temp = p.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(p)


def default_local_db_path() -> Path:
    configured = Path(load_config().storage.db_path)
    if not paths.is_frozen() or os.getenv("DAXI_DATA_DIR") or configured.name != "daxi.sqlite3":
        return configured
    # 仅检查本产品已使用过的目录。配置的库有业务数据时始终优先。
    exe = paths.executable_dir()
    candidates = [
        configured,
        paths._system_user_data_dir() / configured.name,
        *(folder / "data" / configured.name for folder in (
            exe, exe.parent / "backend", exe.parent / "daxi", exe.parent,
        )),
    ]
    found = []
    for path in dict.fromkeys(candidates):
        if not path.is_file():
            continue
        try:
            info = inspect_sqlite_file(path)
        except (OSError, ValueError, sqlite3.Error):
            if path == configured:
                return configured  # 显式报告当前库损坏，避免静默切换。
            continue
        if any(info[table] for table in TABLES):
            if path == configured:
                return path
            found.append(path)
    if len(found) > 1:
        raise ValueError("找到多份旧库，请用 DAXI_DATA_DIR 指定其中一份：" + "、".join(map(str, found)))
    return found[0] if found else configured


def _destination() -> tuple:
    status = get_license_client().status(auto_verify=False)
    return (
        status["server_url"], (status.get("license") or {}).get("id"),
        status["device"].get("device_fingerprint"),
    )


def _source_key(target: Path) -> str:
    # WAL 中尚未合回主文件的新数据也会让旧回执失效。不要持久化授权密钥。
    identity = [*_destination(), str(target.resolve())]
    for p in (target, Path(f"{target}-wal")):
        try:
            stat = p.stat()
        except FileNotFoundError:
            continue
        if stat.st_size:
            identity.extend((stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def inspect_local_sqlite(db_path: Path | None = None) -> dict[str, Any]:
    base = {
        "exists": False, "path": "", "file_size_bytes": 0,
        **dict.fromkeys(TABLES, 0), "has_data": False, "already_migrated": False,
        "last_migrated_at": None, "last_summary": None,
    }
    try:
        target = Path(db_path) if db_path else default_local_db_path()
        base["path"] = str(target)
        info = inspect_sqlite_file(target)
        if not info["exists"]:
            return base
        state = _load_migration_state()
        key = _source_key(target)
        if state.get("source_key") != key:
            state = {}
        return {
            **info,
            "source_key": key,
            "job_id": state.get("job_id"),
            "has_data": any(info[table] for table in TABLES),
            "already_migrated": bool(state.get("last_migrated_at")),
            "confirmed_batches": state["batches"] if state.get("in_progress") else 0,
            "last_migrated_at": state.get("last_migrated_at"),
            "last_summary": state.get("last_summary"),
        }
    except (OSError, ValueError, sqlite3.Error) as exc:
        return {**base, "error": str(exc)}


def inspect_migration_status() -> dict[str, Any]:
    info = inspect_local_sqlite()
    if not info.get("job_id") or _migration_lock.locked():
        return info
    try:
        job = get_remote_client().request_json("GET", f"/api/client/migrations/{info['job_id']}")
    except RemoteCloudError as exc:
        if exc.status_code == 404:
            return {**info, "already_migrated": False, "confirmed_batches": 0, "restart": True}
        return {**info, "already_migrated": False, "error": "暂时无法核对后台迁移状态，请重新检测"}
    if job["status"] in ("rolled_back", "partial_rollback"):
        return {
            **info, "already_migrated": False, "confirmed_batches": 0, "restart": True,
            "last_summary": None,
        }
    return {**info, "last_summary": job["summary"]}


def _backup(target: Path, snapshot: Path) -> None:
    snapshot.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = snapshot.with_suffix(".tmp")
    try:
        with closing(open_readonly_sqlite(target)) as src, closing(sqlite3.connect(temp)) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeError("本地备份校验未通过，未上传数据")
        temp.replace(snapshot)
    finally:
        temp.unlink(missing_ok=True)


def migrate_local_sqlite_to_cloud(
    db_path: Path | None = None,
    *,
    batch_size: int = 100,
    on_batch: Callable[[int, dict[str, int]], None] | None = None,
    expected_source: str | None = None,
    restart: bool = False,
) -> dict[str, Any]:
    """只上传固定快照。每批收到可核对的回执后落盘，失败时从最后的回执继续。"""
    if not _migration_lock.acquire(blocking=False):
        raise RuntimeError("已有本地历史数据上传任务正在执行，请稍候")
    try:
        info = inspect_local_sqlite(db_path)
        if info.get("error"):
            raise RuntimeError(f"无法读取旧库：{info['error']}")
        target = Path(info["path"])
        if not info["exists"]:
            raise FileNotFoundError(f"未找到本地历史数据库: {target}")
        if not info["has_data"]:
            raise RuntimeError("本地数据库没有可迁移的历史数据")
        key = info["source_key"]
        if expected_source is not None and expected_source != key:
            raise RuntimeError("旧库或授权已变化，请重新检测并确认")
        destination = _destination()
        snapshot = paths.data_dir() / "migration_backups" / f"{key}.sqlite3"
        state = _load_migration_state()
        if state.get("source_key") != key or not snapshot.is_file():
            _backup(target, snapshot)
            state = {}
        with snapshot.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        if state and state.get("snapshot_digest") != digest:
            raise RuntimeError("本地备份已变化，请保留该文件并将它移出备份目录后重新核对")
        if _source_key(target) != key:
            raise RuntimeError("备份期间旧库发生变化，请关闭旧版后重试")
        source = inspect_sqlite_file(snapshot)
        if restart or not state.get("job_id") or state.get("batch_size") != batch_size or not state.get("in_progress"):
            state = {
                "job_id": uuid4().hex,
                "source_key": key,
                "snapshot_digest": digest,
                "batch_size": batch_size,
                "in_progress": True,
                "batches": 0,
                "last_summary": empty_migration_summary(),
            }
            _save_migration_state(state)
        totals = state["last_summary"]
        client = get_remote_client()
        for index, batch in enumerate(iter_sqlite_migration_batches(snapshot, batch_size=batch_size), 1):
            if index <= state["batches"]:
                continue
            if destination != _destination():
                raise RuntimeError("上传期间授权或服务器已变化，已停止上传")
            resp = client.request_json(
                "POST", f"/api/client/migrations/{state['job_id']}/batches/{index}",
                json_body={**batch, "counts": {table: source[table] for table in TABLES}},
            )
            if not isinstance(resp, dict):
                raise RuntimeError("未收到有效的迁移回执，请重新核对补传")
            check_receipt({t: len(rows) for t, rows in batch.items()}, resp)
            merge_summary(totals, resp)
            state["batches"] = index
            _save_migration_state(state)
            if on_batch is not None:
                on_batch(index, dict(totals))

        check_receipt(source, totals)
        state["in_progress"] = False
        if not invalid_count(totals) and _source_key(target) == key:
            state["last_migrated_at"] = datetime.now(UTC).isoformat()
        _save_migration_state(state)
        return {
            "job_id": state["job_id"],
            "source_info": inspect_local_sqlite(target),
            "batches": state["batches"],
            "summary": totals,
            "migrated_at": state.get("last_migrated_at"),
        }
    except (sqlite3.Error, OSError) as exc:
        raise RuntimeError(f"旧库读取或备份失败：{exc}") from exc
    finally:
        _migration_lock.release()
