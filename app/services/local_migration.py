"""桌面端本地历史 SQLite 库检测与分批上传至中央云端服务。

设计原则：
1. 只读打开本地 daxi.sqlite3，绝不修改或删除客户旧库（保留作本地备份）。
2. shows 按 (source, source_id) 完整分组切批上传，确保多场次演出在同一批参与云端防劣化评估。
3. 保留原始 shows.crawled_at / shows.last_confirmed_at 与 crawl_runs.created_at，可安全重复上传。
4. 独立于 server/ 包，可直接随 PyInstaller 桌面端打包分发。
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import orjson

from app.core import paths
from app.core.config import load_config
from app.services.remote_client import get_remote_client

_SQLITE_MAGIC = b"SQLite format 3\x00"
_migration_lock = threading.Lock()


def _migration_state_path() -> Path:
    return paths.data_dir() / "local_migration_state.json"


def _load_migration_state() -> dict[str, Any]:
    p = _migration_state_path()
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_migration_state(data: dict[str, Any]) -> None:
    p = _migration_state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def default_local_db_path() -> Path:
    cfg = load_config()
    return Path(cfg.storage.db_path)


def _open_readonly_sqlite(db_path: Path) -> sqlite3.Connection:
    if not db_path.exists() or not db_path.is_file():
        raise FileNotFoundError(f"本地数据库不存在: {db_path}")
    with db_path.open("rb") as f:
        if f.read(16) != _SQLITE_MAGIC:
            raise ValueError(f"不是有效的 SQLite 数据库文件: {db_path}")
    conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def inspect_local_sqlite(db_path: Path | None = None) -> dict[str, Any]:
    target = Path(db_path) if db_path else default_local_db_path()
    state = _load_migration_state()
    base = {
        "exists": False,
        "path": str(target),
        "file_size_bytes": 0,
        "shows": 0,
        "raw_items": 0,
        "crawl_runs": 0,
        "has_data": False,
        "already_migrated": False,
        "last_migrated_at": state.get("last_migrated_at"),
        "last_summary": state.get("last_summary"),
    }
    if not target.exists() or not target.is_file():
        return base
    try:
        with _open_readonly_sqlite(target) as conn:
            tables = {
                str(r[0])
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }

            def _count(table: str) -> int:
                if table not in tables:
                    return 0
                row = conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
                return int(row["n"]) if row else 0

            shows = _count("shows")
            raw_items = _count("raw_items")
            crawl_runs = _count("crawl_runs")
            mtime = int(target.stat().st_mtime)
            size = target.stat().st_size
            already = (
                bool(state.get("last_migrated_at"))
                and state.get("source_path") == str(target.resolve())
                and state.get("source_size") == size
                and state.get("source_mtime") == mtime
            )
            return {
                **base,
                "exists": True,
                "file_size_bytes": size,
                "shows": shows,
                "raw_items": raw_items,
                "crawl_runs": crawl_runs,
                "has_data": (shows + raw_items + crawl_runs) > 0,
                "already_migrated": already,
            }
    except Exception as exc:  # noqa: BLE001
        return {**base, "error": str(exc)}


def iter_local_sqlite_batches(
    db_path: Path, *, batch_size: int = 100
) -> Iterator[dict[str, list[dict[str, Any]]]]:
    batch_size = max(10, min(int(batch_size), 400))
    with _open_readonly_sqlite(db_path) as conn:
        tables = {
            str(r[0])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }

        if "raw_items" in tables:
            cur = conn.execute(
                "SELECT payload, crawled_at FROM raw_items ORDER BY id ASC"
            )
            buf: list[dict[str, Any]] = []
            for row in cur:
                try:
                    payload = orjson.loads(row["payload"])
                except (orjson.JSONDecodeError, TypeError):
                    continue
                if isinstance(payload, dict):
                    buf.append({"payload": payload, "crawled_at": row["crawled_at"]})
                if len(buf) >= batch_size:
                    yield {"raw_items": buf, "shows": [], "crawl_runs": []}
                    buf = []
            if buf:
                yield {"raw_items": buf, "shows": [], "crawl_runs": []}

        if "shows" in tables:
            cols = {
                str(r[1])
                for r in conn.execute("PRAGMA table_info(shows)").fetchall()
            }
            if "last_confirmed_at" in cols:
                sql = (
                    "SELECT source, source_id, payload, crawled_at, last_confirmed_at "
                    "FROM shows ORDER BY source ASC, source_id ASC, id ASC"
                )
            else:
                sql = (
                    "SELECT source, source_id, payload, crawled_at, crawled_at AS last_confirmed_at "
                    "FROM shows ORDER BY source ASC, source_id ASC, id ASC"
                )
            cur = conn.execute(sql)
            buf = []
            current_key: tuple[str, str] | None = None
            for row in cur:
                row_key = (str(row["source"] or ""), str(row["source_id"] or ""))
                if buf and len(buf) >= batch_size and row_key != current_key:
                    yield {"raw_items": [], "shows": buf, "crawl_runs": []}
                    buf = []
                current_key = row_key
                try:
                    payload = orjson.loads(row["payload"])
                except (orjson.JSONDecodeError, TypeError):
                    continue
                if isinstance(payload, dict):
                    buf.append(
                        {
                            "payload": payload,
                            "crawled_at": row["crawled_at"],
                            "last_confirmed_at": row["last_confirmed_at"]
                            or row["crawled_at"],
                        }
                    )
            if buf:
                yield {"raw_items": [], "shows": buf, "crawl_runs": []}

        if "crawl_runs" in tables:
            cur = conn.execute(
                "SELECT payload, created_at FROM crawl_runs ORDER BY id ASC"
            )
            buf = []
            for row in cur:
                try:
                    payload = orjson.loads(row["payload"])
                except (orjson.JSONDecodeError, TypeError):
                    continue
                if isinstance(payload, dict):
                    buf.append({"payload": payload, "created_at": row["created_at"]})
                if len(buf) >= batch_size:
                    yield {"raw_items": [], "shows": [], "crawl_runs": buf}
                    buf = []
            if buf:
                yield {"raw_items": [], "shows": [], "crawl_runs": buf}


def migrate_local_sqlite_to_cloud(
    db_path: Path | None = None,
    *,
    batch_size: int = 100,
    on_batch: Callable[[int, dict[str, int]], None] | None = None,
) -> dict[str, Any]:
    """将本地 SQLite 历史数据分批上传到中央云端服务（幂等，保留原库备份）。"""
    target = Path(db_path) if db_path else default_local_db_path()
    info = inspect_local_sqlite(target)
    if not info["exists"]:
        raise FileNotFoundError(f"未找到本地历史数据库: {target}")

    if not _migration_lock.acquire(blocking=False):
        raise RuntimeError("已有本地历史数据上传任务正在执行，请稍候")

    totals = {
        "shows_received": 0,
        "shows_inserted": 0,
        "shows_updated": 0,
        "shows_unchanged": 0,
        "shows_protected": 0,
        "shows_invalid": 0,
        "raw_received": 0,
        "raw_written": 0,
        "raw_protected": 0,
        "raw_invalid": 0,
        "runs_received": 0,
        "runs_inserted": 0,
        "runs_skipped": 0,
    }
    batches = 0
    try:
        client = get_remote_client()
        for batch in iter_local_sqlite_batches(target, batch_size=batch_size):
            resp = client.request_json(
                "POST",
                "/api/client/ingest/migrate-batch",
                json_body=batch,
            )
            batches += 1
            if isinstance(resp, dict):
                for key in totals:
                    totals[key] += int(resp.get(key, 0))
            if on_batch is not None:
                on_batch(batches, dict(totals))

        now_iso = datetime.now(UTC).isoformat()
        stat = target.stat()
        _save_migration_state(
            {
                "last_migrated_at": now_iso,
                "source_path": str(target.resolve()),
                "source_size": stat.st_size,
                "source_mtime": int(stat.st_mtime),
                "batches": batches,
                "last_summary": totals,
            }
        )
        return {
            "source_info": inspect_local_sqlite(target),
            "batches": batches,
            "summary": totals,
            "migrated_at": now_iso,
        }
    finally:
        _migration_lock.release()
