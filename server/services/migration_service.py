"""历史本地 SQLite 数据无损迁移入云服务（防劣化合并 + 保留首采/确认时间 + 幂等去重）。"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import orjson
from pydantic import ValidationError
from sqlalchemy import delete, select, tuple_
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.models import RawShowItem, Show
from app.pipeline.normalize import split_show_by_sessions
from app.repositories.storage.sqlite_store import SqliteStorage
from server.models import CloudCrawlRun, CloudShow
from server.services.show_service import (
    _apply_raw,
    _extract_index_fields,
    _prepare_raw,
    _strip_timestamps,
)

logger = logging.getLogger(__name__)

_SQLITE_MAGIC = b"SQLite format 3\x00"


def _earlier_iso(a: str | None, b: str | None) -> str | None:
    vals = [v.strip() for v in (a, b) if isinstance(v, str) and v.strip()]
    return min(vals) if vals else None


def _later_iso(a: str | None, b: str | None) -> str | None:
    vals = [v.strip() for v in (a, b) if isinstance(v, str) and v.strip()]
    return max(vals) if vals else None


def _parse_naive_utc(value: str | None) -> datetime | None:
    if not value or not value.strip():
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        try:
            dt = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    if dt.tzinfo is not None:
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt


def _run_dedupe_key(payload: dict[str, Any], created_at: str | None) -> str:
    clean = {k: v for k, v in payload.items() if k != "_migration_key"}
    blob = orjson.dumps(
        {"created_at": (created_at or "").strip(), "payload": clean},
        option=orjson.OPT_SORT_KEYS,
    )
    return hashlib.sha256(blob).hexdigest()


def validate_sqlite_file(db_path: Path) -> None:
    if not db_path.exists() or not db_path.is_file():
        raise ValueError(f"SQLite 文件不存在: {db_path}")
    with db_path.open("rb") as f:
        header = f.read(16)
    if header != _SQLITE_MAGIC:
        raise ValueError("无效的 SQLite 数据库文件（文件头校验失败）")


def _open_readonly_sqlite(db_path: Path) -> sqlite3.Connection:
    validate_sqlite_file(db_path)
    conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def inspect_sqlite_file(db_path: Path) -> dict[str, Any]:
    """只读检查本地 SQLite 库结构与记录数，绝不修改原文件。"""
    if not db_path.exists():
        return {
            "exists": False,
            "path": str(db_path),
            "file_size_bytes": 0,
            "shows": 0,
            "raw_items": 0,
            "crawl_runs": 0,
            "has_last_confirmed_at": False,
        }
    with _open_readonly_sqlite(db_path) as conn:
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

        has_last_confirmed = False
        if "shows" in tables:
            cols = {
                str(r[1])
                for r in conn.execute("PRAGMA table_info(shows)").fetchall()
            }
            has_last_confirmed = "last_confirmed_at" in cols

        return {
            "exists": True,
            "path": str(db_path),
            "file_size_bytes": db_path.stat().st_size,
            "shows": _count("shows"),
            "raw_items": _count("raw_items"),
            "crawl_runs": _count("crawl_runs"),
            "has_last_confirmed_at": has_last_confirmed,
        }


def iter_sqlite_migration_batches(
    db_path: Path,
    *,
    batch_size: int = 120,
) -> Iterator[dict[str, list[dict[str, Any]]]]:
    """按批流式读取 SQLite 的 raw_items / shows / crawl_runs。

    关键约束：shows 按 (source, source_id) 排序并按项目边界切批，确保同一演出项目的
    多个场次永远落在同一批次，避免跨批误判项目完整度。
    """
    batch_size = max(10, min(int(batch_size), 500))
    with _open_readonly_sqlite(db_path) as conn:
        tables = {
            str(r[0])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }

        # 1. raw_items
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
                    buf.append(
                        {
                            "payload": payload,
                            "crawled_at": row["crawled_at"],
                        }
                    )
                if len(buf) >= batch_size:
                    yield {"raw_items": buf, "shows": [], "crawl_runs": []}
                    buf = []
            if buf:
                yield {"raw_items": buf, "shows": [], "crawl_runs": []}

        # 2. shows（按 (source, source_id) 完整分组切批）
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
                if (
                    buf
                    and len(buf) >= batch_size
                    and row_key != current_key
                ):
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

        # 3. crawl_runs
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
                    buf.append(
                        {
                            "payload": payload,
                            "created_at": row["created_at"],
                        }
                    )
                if len(buf) >= batch_size:
                    yield {"raw_items": [], "shows": [], "crawl_runs": buf}
                    buf = []
            if buf:
                yield {"raw_items": [], "shows": [], "crawl_runs": buf}


def empty_migration_summary() -> dict[str, int]:
    return {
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


def merge_summary(total: dict[str, int], part: dict[str, int]) -> dict[str, int]:
    for key in total:
        total[key] += int(part.get(key, 0))
    return total


def ingest_migration_batch(
    db: Session,
    *,
    raw_records: list[dict[str, Any]] | None = None,
    show_records: list[dict[str, Any]] | None = None,
    crawl_runs: list[dict[str, Any]] | None = None,
    license_id: int | None = None,
    device_fingerprint: str = "",
) -> dict[str, int]:
    """将一批历史数据按防劣化规则与时间合并策略安全写入云端库。"""
    summary = empty_migration_summary()
    raw_records = raw_records or []
    show_records = show_records or []
    crawl_runs = crawl_runs or []

    # 1. raw_items（复用防劣化保护）
    summary["raw_received"] = len(raw_records)
    parsed_raw: list[RawShowItem] = []
    for rec in raw_records:
        payload = rec.get("payload") if isinstance(rec, dict) and "payload" in rec else rec
        if not isinstance(payload, dict):
            summary["raw_invalid"] += 1
            continue
        if isinstance(rec, dict) and rec.get("crawled_at") and not payload.get("crawled_at"):
            payload = {**payload, "crawled_at": rec["crawled_at"]}
        try:
            parsed_raw.append(RawShowItem.model_validate(payload))
        except ValidationError:
            summary["raw_invalid"] += 1
    if parsed_raw:
        unique_raw, existing_raw, protected_raw = _prepare_raw(db, parsed_raw)
        summary["raw_written"] = _apply_raw(db, unique_raw, existing_raw, protected_raw)
        summary["raw_protected"] = len(protected_raw)

    # 2. shows（按场次拆分 + 保留首采 min(crawled_at) & 最近确认 max(last_confirmed_at) + 防劣化）
    summary["shows_received"] = len(show_records)
    expanded: list[tuple[Show, str | None, str | None]] = []
    for rec in show_records:
        if isinstance(rec, dict) and "payload" in rec:
            payload = rec["payload"]
            col_crawled = rec.get("crawled_at")
            col_confirmed = rec.get("last_confirmed_at")
        else:
            payload = rec
            col_crawled = rec.get("crawled_at") if isinstance(rec, dict) else None
            col_confirmed = (
                rec.get("last_confirmed_at") if isinstance(rec, dict) else None
            )
        if not isinstance(payload, dict):
            summary["shows_invalid"] += 1
            continue
        try:
            show = Show.model_validate(payload)
        except ValidationError:
            summary["shows_invalid"] += 1
            continue
        fallback_crawled = show.crawled_at.isoformat() if show.crawled_at else None
        eff_crawled = col_crawled or fallback_crawled
        eff_confirmed = col_confirmed or eff_crawled
        split_list = split_show_by_sessions(show) if show.sessions else [show]
        for s in split_list:
            expanded.append((s, eff_crawled, eff_confirmed))

    if expanded:
        incoming_by_key: dict[tuple[str, str], list[tuple[Show, str | None, str | None]]] = {}
        for entry in expanded:
            s = entry[0]
            if s.source_id:
                incoming_by_key.setdefault((s.source.value, s.source_id), []).append(entry)

        existing_by_id: dict[str, CloudShow] = {}
        existing_by_key: dict[tuple[str, str], list[CloudShow]] = {}
        keys = list(incoming_by_key)
        for start in range(0, len(keys), 200):
            chunk = keys[start : start + 200]
            rows = (
                db.execute(
                    select(CloudShow)
                    .where(tuple_(CloudShow.source, CloudShow.source_id).in_(chunk))
                    .order_by(CloudShow.id.asc())
                )
                .scalars()
                .all()
            )
            for row in rows:
                existing_by_id[row.id] = row
                existing_by_key.setdefault((row.source, row.source_id), []).append(row)

        id_only = [
            s.id for s, _, _ in expanded if not s.source_id and s.id not in existing_by_id
        ]
        if id_only:
            rows = (
                db.execute(select(CloudShow).where(CloudShow.id.in_(id_only)))
                .scalars()
                .all()
            )
            for row in rows:
                existing_by_id[row.id] = row

        # 防劣化判定
        protected_keys: set[tuple[str, str]] = set()
        for key, entries in incoming_by_key.items():
            existing_rows = existing_by_key.get(key) or []
            if not existing_rows:
                continue
            new_quality = SqliteStorage._show_payload_quality(
                [orjson.dumps(s.model_dump(mode="json")).decode() for s, _, _ in entries]
            )
            old_quality = SqliteStorage._show_payload_quality(
                [orjson.dumps(r.payload).decode() for r in existing_rows]
            )
            new_count, new_enriched, new_complete, new_tiers = new_quality
            old_count, old_enriched, old_complete, old_tiers = old_quality
            if old_complete and not new_complete:
                protected_keys.add(key)
            elif old_enriched and not new_enriched:
                protected_keys.add(key)
            elif old_count > new_count and not new_complete:
                protected_keys.add(key)
            elif old_tiers > new_tiers and not new_complete:
                protected_keys.add(key)

        accepted_ids_by_key: dict[tuple[str, str], list[str]] = {}
        for s, eff_crawled, eff_confirmed in expanded:
            key = (s.source.value, s.source_id)
            old_row = existing_by_id.get(s.id)
            if key in protected_keys:
                summary["shows_protected"] += 1
                # 即便被防劣化拦下，仍合并历史首采/最近确认边界时间，不丢历史轨迹
                if old_row is not None:
                    old_row.crawled_at = _earlier_iso(old_row.crawled_at, eff_crawled)
                    old_row.last_confirmed_at = _later_iso(
                        old_row.last_confirmed_at, eff_confirmed
                    )
                continue

            if s.source_id:
                accepted_ids_by_key.setdefault(key, []).append(s.id)

            payload = s.model_dump(mode="json")
            if old_row is not None:
                merged_crawled = _earlier_iso(old_row.crawled_at, eff_crawled)
                merged_confirmed = _later_iso(old_row.last_confirmed_at, eff_confirmed)
                if _strip_timestamps(old_row.payload) == _strip_timestamps(payload):
                    old_row.crawled_at = merged_crawled
                    old_row.last_confirmed_at = merged_confirmed
                    summary["shows_unchanged"] += 1
                    continue

                grp, detail_pending, detail_complete, tier_count = _extract_index_fields(s)
                old_row.title = s.title
                old_row.city = s.venue.city
                old_row.venue_name = s.venue.name
                old_row.category = s.category
                old_row.status = s.status.value
                old_row.min_price = s.price.min_price
                old_row.max_price = s.price.max_price
                old_row.start_time = s.start_time.isoformat() if s.start_time else None
                old_row.url = s.url
                old_row.poster_url = s.poster_url
                old_row.event_group_id = grp
                old_row.detail_pending = detail_pending
                old_row.detail_complete = detail_complete
                old_row.ticket_tier_count = tier_count
                old_row.payload = payload
                old_row.crawled_at = merged_crawled
                old_row.normalized_at = s.normalized_at.isoformat() if s.normalized_at else None
                old_row.last_confirmed_at = merged_confirmed
                if license_id is not None:
                    old_row.last_license_id = license_id
                summary["shows_updated"] += 1
            else:
                grp, detail_pending, detail_complete, tier_count = _extract_index_fields(s)
                new_row = CloudShow(
                    id=s.id,
                    source=s.source.value,
                    source_id=s.source_id,
                    title=s.title,
                    city=s.venue.city,
                    venue_name=s.venue.name,
                    category=s.category,
                    status=s.status.value,
                    min_price=s.price.min_price,
                    max_price=s.price.max_price,
                    start_time=s.start_time.isoformat() if s.start_time else None,
                    url=s.url,
                    poster_url=s.poster_url,
                    event_group_id=grp,
                    detail_pending=detail_pending,
                    detail_complete=detail_complete,
                    ticket_tier_count=tier_count,
                    payload=payload,
                    crawled_at=eff_crawled,
                    normalized_at=s.normalized_at.isoformat() if s.normalized_at else None,
                    last_confirmed_at=eff_confirmed or eff_crawled,
                    last_license_id=license_id,
                )
                db.add(new_row)
                existing_by_id[s.id] = new_row
                summary["shows_inserted"] += 1

        # 历史多端合并只清理已被真实场次替代的列表兜底行，绝不删除其他客户端已上传的真实场次行
        for (source, source_id), ids in accepted_ids_by_key.items():
            project_id = f"{source}:{source_id}"
            if any(rid.startswith(f"{project_id}:s:") for rid in ids):
                fallback_ids = [
                    fid for fid in (project_id, f"{project_id}:1") if fid not in ids
                ]
                if fallback_ids:
                    db.execute(
                        delete(CloudShow).where(
                            CloudShow.source == source,
                            CloudShow.source_id == source_id,
                            CloudShow.id.in_(fallback_ids),
                        )
                    )

    # 3. crawl_runs（幂等指纹去重）
    summary["runs_received"] = len(crawl_runs)
    if crawl_runs:
        existing_run_keys: set[str] = set()
        for existing_payload, existing_created in db.execute(
            select(CloudCrawlRun.payload, CloudCrawlRun.created_at)
        ).all():
            if isinstance(existing_payload, dict):
                key = existing_payload.get("_migration_key")
                if isinstance(key, str) and key:
                    existing_run_keys.add(key)
                else:
                    existing_run_keys.add(
                        _run_dedupe_key(
                            existing_payload,
                            existing_created.isoformat() if existing_created else "",
                        )
                    )

        for rec in crawl_runs:
            payload = (
                rec.get("payload")
                if isinstance(rec, dict) and "payload" in rec
                else rec
            )
            created_str = rec.get("created_at") if isinstance(rec, dict) else None
            if not isinstance(payload, dict):
                continue
            dedupe_key = _run_dedupe_key(payload, created_str)
            if dedupe_key in existing_run_keys:
                summary["runs_skipped"] += 1
                continue
            existing_run_keys.add(dedupe_key)
            stored_payload = {**payload, "_migration_key": dedupe_key}
            db.add(
                CloudCrawlRun(
                    license_id=license_id,
                    device_fingerprint=device_fingerprint,
                    payload=stored_payload,
                    created_at=_parse_naive_utc(created_str) or utc_now(),
                )
            )
            summary["runs_inserted"] += 1

    db.commit()
    return summary


def import_sqlite_file(
    db: Session,
    db_path: Path,
    *,
    license_id: int | None = None,
    device_fingerprint: str = "",
    batch_size: int = 120,
) -> dict[str, Any]:
    """在服务端直接读取 SQLite 文件并分批无损合入云端 PostgreSQL。"""
    info = inspect_sqlite_file(db_path)
    total = empty_migration_summary()
    batches = 0
    for batch in iter_sqlite_migration_batches(db_path, batch_size=batch_size):
        part = ingest_migration_batch(
            db,
            raw_records=batch["raw_items"],
            show_records=batch["shows"],
            crawl_runs=batch["crawl_runs"],
            license_id=license_id,
            device_fingerprint=device_fingerprint,
        )
        merge_summary(total, part)
        batches += 1
    return {
        "source_info": info,
        "batches": batches,
        "summary": total,
    }
