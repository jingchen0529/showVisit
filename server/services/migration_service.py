"""迁移历史演出、结构化详情和采集统计，保护云端较新数据及完整场次。"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import orjson
from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.models import RawShowItem, Show
from app.pipeline.normalize import split_show_by_sessions
from app.repositories.storage.sqlite_store import SqliteStorage
from app.services.migration_records import (
    TABLES,
    check_receipt,
    empty_migration_summary,
    inspect_sqlite_file,
    iter_sqlite_migration_batches,
    merge_summary,
    migration_payload,
)
from server.models import CloudCrawlRun, CloudShow, LicenseKey
from server.services.show_service import (
    _apply_raw,
    _exact_owner_clause,
    _extract_index_fields,
    _prepare_raw,
    _strip_timestamps,
    scoped_show_key,
)


def _resolve_owner_id(
    db: Session, owner_user_id: int | None, license_id: int | None
) -> int | None:
    if owner_user_id is not None:
        return owner_user_id
    if license_id is not None:
        lic = db.get(LicenseKey, license_id)
        if lic is not None:
            return lic.owner_user_id if lic.owner_user_id is not None else lic.created_by
    return None


def _earlier_iso(a: str | None, b: str | None) -> str | None:
    vals = [dt for v in (a, b) if (dt := _parse_naive_utc(v)) is not None]
    return min(vals).isoformat() if vals else None


def _later_iso(a: str | None, b: str | None) -> str | None:
    vals = [dt for v in (a, b) if (dt := _parse_naive_utc(v)) is not None]
    return max(vals).isoformat() if vals else None


def _parse_naive_utc(value: str | None) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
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


def _is_newer(incoming: str | None, stored: str | None) -> bool:
    current = _parse_naive_utc(stored)
    candidate = _parse_naive_utc(incoming)
    return candidate is not None and (current is None or candidate > current)


def _run_dedupe_key(payload: dict[str, Any], created_at: str | None) -> str:
    clean = {k: v for k, v in payload.items() if k != "_migration_key"}
    blob = orjson.dumps(
        {"created_at": (created_at or "").strip(), "payload": clean},
        option=orjson.OPT_SORT_KEYS,
    )
    return hashlib.sha256(blob).hexdigest()


def ingest_migration_batch(
    db: Session,
    *,
    raw_records: list[dict[str, Any]] | None = None,
    show_records: list[dict[str, Any]] | None = None,
    crawl_runs: list[dict[str, Any]] | None = None,
    owner_user_id: int | None = None,
    license_id: int | None = None,
    device_fingerprint: str = "",
    issues: list[dict[str, Any]] | None = None,
    failures: list[dict[str, str]] | None = None,
    references: set[tuple[str, str]] | None = None,
    commit: bool = True,
) -> dict[str, int]:
    """将一批历史数据按防劣化规则与时间合并策略安全写入对应账号的云端空间。"""
    resolved_owner_id = _resolve_owner_id(db, owner_user_id, license_id)
    summary = empty_migration_summary()
    raw_records = raw_records or []
    show_records = show_records or []
    crawl_runs = crawl_runs or []

    def reject(table: str, rec: dict[str, Any], reason: str) -> None:
        summary[f"{TABLES[table]}_invalid"] += 1
        if failures is not None:
            row = str(rec.get("source_row", ""))[:200] if isinstance(rec, dict) else ""
            failures.append({"table": table, "row": row, "reason": reason})

    # 1. raw_items（复用防劣化保护）
    summary["raw_received"] = len(raw_records)
    parsed_raw: list[RawShowItem] = []
    for rec in raw_records:
        payload = rec.get("payload") if isinstance(rec, dict) and "payload" in rec else rec
        payload = migration_payload("raw_items", payload)
        if not payload or not payload.get("source_id"):
            reject("raw_items", rec, "内容无法解析或缺少项目编号")
            continue
        stamp = _parse_naive_utc(rec.get("crawled_at") or payload.get("crawled_at"))
        if stamp is None:
            reject("raw_items", rec, "采集时间无效")
            continue
        try:
            item = RawShowItem.model_validate({**payload, "crawled_at": stamp})
            SqliteStorage._raw_session_quality(item.model_dump(mode="json"))
            parsed_raw.append(item)
        except (ValueError, TypeError):
            reject("raw_items", rec, "详情字段无效")
    if parsed_raw:
        # 同批同项目有多份快照时也按采集时间比较，不能依赖旧库行号。
        parsed_raw.sort(key=lambda item: item.crawled_at)
        unique_raw, existing_raw, protected_raw = _prepare_raw(
            db, parsed_raw, owner_user_id=resolved_owner_id, lock_rows=True
        )
        for item in unique_raw:
            key = (item.source.value, item.source_id)
            old = existing_raw.get(key)
            if old and references is not None:
                references.add(("raw_items", str(old.id)))
            if old and not _is_newer(item.crawled_at.isoformat(), old.crawled_at):
                protected_raw.add(key)
        summary["raw_written"] = _apply_raw(
            db, unique_raw, existing_raw, protected_raw, owner_user_id=resolved_owner_id
        )
        summary["raw_protected"] = len(parsed_raw) - summary["raw_written"]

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
        payload = migration_payload("shows", payload)
        if payload is None:
            reject("shows", rec, "演出内容无法解析")
            continue
        try:
            show = Show.model_validate(payload)
            split_list = split_show_by_sessions(show) if show.sessions else [show]
            if show.extras.get("price_edited"):
                summary["manual_prices"] += 1
                # 旧版按场次记录改价。重新拆场时不能用原票档覆盖修订价。
                if len(split_list) != 1:
                    raise ValueError("无法将人工改价归到特定场次")
                split_list[0].price = show.price
                split_list[0].extras.update(
                    price_edited=True, session_price_missing=False, price_raw=show.price.raw,
                )
            for key in ("ticket_sessions_requested", "dropped_invalid_sessions", "ticket_tier_count"):
                int(show.extras.get(key) or 0)
        except (ValueError, TypeError):
            reject("shows", rec, "演出字段无效或人工改价无法对应唯一场次")
            continue
        # 缺失时间的历史记录不能使用模型默认的“当前时间”抢占云端数据。
        eff_crawled = _earlier_iso(col_crawled or payload.get("crawled_at"), None)
        eff_confirmed = _later_iso(col_confirmed, eff_crawled)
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
                    .where(
                        _exact_owner_clause(CloudShow.owner_user_id, resolved_owner_id),
                        tuple_(CloudShow.source, CloudShow.source_id).in_(chunk),
                    )
                    .order_by(CloudShow.id.asc())
                    .with_for_update()
                )
                .scalars()
                .all()
            )
            for row in rows:
                existing_by_id[row.id] = row
                existing_by_key.setdefault((row.source, row.source_id), []).append(row)

        id_only = [
            scoped_show_key(resolved_owner_id, s.id)
            for s, _, _ in expanded
            if not s.source_id
            and scoped_show_key(resolved_owner_id, s.id) not in existing_by_id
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

        replacement_times: dict[tuple[str, str], str | None] = {}
        for s, eff_crawled, eff_confirmed in expanded:
            key = (s.source.value, s.source_id)
            storage_id = scoped_show_key(resolved_owner_id, s.id)
            old_row = existing_by_id.get(storage_id)
            if old_row and references is not None:
                references.add(("shows", storage_id))
            # 项目不完整时仍可补充此前没有的真实场次，不能补入列表兜底行。
            if old_row is None and key in protected_keys and not (s.sessions and s.start_time):
                summary["shows_protected"] += 1
                continue

            if s.source_id and s.sessions and s.start_time and key not in protected_keys:
                replacement_times[key] = _later_iso(replacement_times.get(key), eff_confirmed)

            payload = s.model_dump(mode="json")
            if old_row is not None:
                merged_crawled = _earlier_iso(old_row.crawled_at, eff_crawled)
                merged_confirmed = _later_iso(old_row.last_confirmed_at, eff_confirmed)
                newer = _is_newer(eff_confirmed, old_row.last_confirmed_at or old_row.crawled_at)
                old_row.crawled_at = merged_crawled
                old_row.last_confirmed_at = merged_confirmed
                if _strip_timestamps(old_row.payload) == _strip_timestamps(payload):
                    summary["shows_unchanged"] += 1
                    continue

                grp, detail_pending, detail_complete, tier_count = _extract_index_fields(s)
                manual = bool(s.extras.get("price_edited"))
                cloud_manual = bool((old_row.payload.get("extras") or {}).get("price_edited"))
                different_price = payload["price"] != old_row.payload.get("price")
                if manual and different_price:
                    summary["conflicts"] += 1
                    summary["shows_protected"] += 1
                    if issues is not None:
                        issues.append({
                            "id": storage_id,
                            "show_id": s.id,
                            "title": s.title,
                            "start_time": old_row.start_time,
                            "cloud_price": old_row.payload.get("price"),
                            "incoming_price": payload["price"],
                            "decision": "pending",
                        })
                    continue
                if (
                    not newer
                    or key in protected_keys
                    or cloud_manual
                    or (old_row.detail_complete and not detail_complete)
                    or (old_row.ticket_tier_count and not tier_count)
                ):
                    summary["shows_protected"] += 1
                    continue
                old_row.show_id = s.id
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
                old_row.normalized_at = s.normalized_at.isoformat() if s.normalized_at else None
                if license_id is not None:
                    old_row.last_license_id = license_id
                summary["shows_updated"] += 1
            else:
                grp, detail_pending, detail_complete, tier_count = _extract_index_fields(s)
                new_row = CloudShow(
                    id=storage_id,
                    owner_user_id=resolved_owner_id,
                    show_id=s.id,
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
                existing_by_id[storage_id] = new_row
                summary["shows_inserted"] += 1

        # 列表兜底也是云端记录。仅允许较新的真实场次替代未人工改价的旧兜底。
        for key, confirmed in replacement_times.items():
            project_id = f"{key[0]}:{key[1]}"
            fallback_storage_ids = {
                scoped_show_key(resolved_owner_id, project_id),
                scoped_show_key(resolved_owner_id, f"{project_id}:1"),
            }
            for row in existing_by_key.get(key, []):
                if (
                    row.id in fallback_storage_ids
                    and not row.payload.get("sessions")
                    and not (row.payload.get("extras") or {}).get("price_edited")
                    and _is_newer(confirmed, row.last_confirmed_at or row.crawled_at)
                ):
                    db.delete(row)

    # 3. crawl_runs（幂等指纹去重）
    summary["runs_received"] = len(crawl_runs)
    if crawl_runs:
        existing_run_keys: set[str] = set()
        owner_records = select(CloudCrawlRun.payload, CloudCrawlRun.created_at).where(
            _exact_owner_clause(CloudCrawlRun.owner_user_id, resolved_owner_id),
            CloudCrawlRun.license_id == license_id,
        )
        if license_id is None:
            owner_records = owner_records.where(CloudCrawlRun.device_fingerprint == device_fingerprint)
        for existing_payload, existing_created in db.execute(owner_records):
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
            payload = migration_payload("crawl_runs", payload)
            if payload is None:
                reject("crawl_runs", rec, "采集记录无法解析")
                continue
            dedupe_key = _run_dedupe_key(payload, created_str)
            if dedupe_key in existing_run_keys:
                summary["runs_skipped"] += 1
                continue
            existing_run_keys.add(dedupe_key)
            stored_payload = {**payload, "_migration_key": dedupe_key}
            db.add(
                CloudCrawlRun(
                    owner_user_id=resolved_owner_id,
                    license_id=license_id,
                    device_fingerprint=device_fingerprint,
                    payload=stored_payload,
                    created_at=_parse_naive_utc(created_str) or utc_now(),
                )
            )
            summary["runs_inserted"] += 1

    if commit:
        db.commit()
    return summary


def import_sqlite_file(
    db: Session,
    db_path: Path,
    *,
    owner_user_id: int | None = None,
    license_id: int | None = None,
    device_fingerprint: str = "",
    batch_size: int = 120,
    origin: str = "cli",
) -> dict[str, Any]:
    """在服务端读取 SQLite 文件，分批合入对应账号的云端库并按来源行核对结果。"""
    resolved_owner_id = _resolve_owner_id(db, owner_user_id, license_id)
    info = inspect_sqlite_file(db_path)
    if not info["exists"] or not (info["shows"] or info["raw_items"] or info["crawl_runs"]):
        raise ValueError("未找到可导入的历史演出、原始详情或采集记录")
    from uuid import uuid4

    from server.services.migration_jobs import apply_batch

    job_id = uuid4().hex
    counts = {table: info[table] for table in TABLES}
    if license_id is None and counts["crawl_runs"]:
        # 管理员未提供授权编号时按原库隔离，不能把不同离线客户的任务混为同一人。
        with db_path.open("rb") as stream:
            device_fingerprint = "offline:" + hashlib.file_digest(stream, "sha256").hexdigest()
    total = empty_migration_summary()
    batches = 0
    for batch in iter_sqlite_migration_batches(db_path, batch_size=batch_size):
        part = apply_batch(
            db,
            job_id,
            batches + 1,
            counts,
            batch,
            origin=origin,
            owner_user_id=resolved_owner_id,
            license_id=license_id,
            device_fingerprint=device_fingerprint,
        )
        merge_summary(total, part)
        batches += 1
    check_receipt(info, total)
    return {
        "job_id": job_id,
        "source_info": info,
        "batches": batches,
        "summary": total,
    }
