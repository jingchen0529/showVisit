"""大麦详情断点续采与增量跳过服务。

将原命令行脚本 ``scripts/backfill_detail.py`` 的断点/待补详情读写能力
沉淀为后端公共模块，供三处复用：
1. 采集编排与路由（``GET /api/crawl/pending`` / ``POST /api/crawl/resume-pending``）；
2. 大麦详情阶段增量跳过（跳过库内近期已完整且列表摘要未变的老项目）；
3. 命令行补跑脚本 ``scripts/backfill_detail.py``。
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import orjson

from app.core import paths
from app.models import RawShowItem
from app.utils.text import clean_text

logger = logging.getLogger(__name__)

_SQLITE_CHUNK_SIZE = 300


def item_key(item: RawShowItem) -> str:
    return str(item.source_id or item.url or "")


def checkpoint_path_for(data_dir: Path | None = None) -> Path:
    root = Path(data_dir) if data_dir is not None else paths.data_dir()
    return root / "damai_detail_checkpoint.json"


@dataclass(frozen=True)
class CheckpointSnapshot:
    payload: dict[str, Any]
    items: list[RawShowItem]
    deferred: bool = False
    state: str = ""
    resume_after: str | None = None
    updated_at: str | None = None


def _parse_utc_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def resume_after_is_future(payload: dict[str, Any]) -> bool:
    state = str(payload.get("state") or "").strip().lower()
    raw_resume_after = payload.get("resume_after")
    if state != "cooling_down" or not isinstance(raw_resume_after, str):
        return False
    value = raw_resume_after.strip()
    if not value:
        return False
    resume_after = _parse_utc_timestamp(value)
    if resume_after is None:
        logger.warning("详情断点 resume_after 无效 value=%r", value)
        return False
    return resume_after > datetime.now(timezone.utc)


def load_checkpoint_snapshot(checkpoint_path: Path) -> CheckpointSnapshot:
    if not checkpoint_path.exists():
        return CheckpointSnapshot(payload={}, items=[])
    try:
        payload = orjson.loads(checkpoint_path.read_bytes())
        if not isinstance(payload, dict):
            return CheckpointSnapshot(payload={}, items=[])
        deferred = resume_after_is_future(payload)
        state = str(payload.get("state") or "").strip()
        raw_resume = payload.get("resume_after")
        resume_after = str(raw_resume).strip() if isinstance(raw_resume, str) and raw_resume.strip() else None
        raw_updated = payload.get("updated_at")
        updated_at = str(raw_updated).strip() if isinstance(raw_updated, str) and raw_updated.strip() else None
        pending = payload.get("pending_items")
        if not isinstance(pending, list):
            pending = []
        items: list[RawShowItem] = []
        for index, item in enumerate(pending):
            try:
                items.append(RawShowItem.model_validate(item))
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "忽略无效详情断点项目 path=%s index=%s reason=%s",
                    checkpoint_path,
                    index,
                    exc,
                )
        return CheckpointSnapshot(
            payload=payload,
            items=items,
            deferred=deferred,
            state=state,
            resume_after=resume_after,
            updated_at=updated_at,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取详情断点失败 path=%s reason=%s", checkpoint_path, exc)
        return CheckpointSnapshot(payload={}, items=[])


def load_complete_damai_source_ids(
    db_path: Path,
    source_ids: Sequence[str] | None = None,
) -> set[str]:
    """查询 SQLite ``raw_items`` 中已经标记 ``detail_complete=true`` 的大麦项目 ID。"""
    if not db_path.exists():
        return set()
    complete: set[str] = set()
    try:
        with sqlite3.connect(db_path) as db:
            if source_ids is None:
                rows = db.execute(
                    """
                    SELECT DISTINCT source_id
                    FROM raw_items
                    WHERE source = 'damai'
                      AND source_id IS NOT NULL
                      AND source_id != ''
                      AND json_extract(payload, '$.raw_payload.detail.detail_complete') = 1
                    """
                ).fetchall()
                for (sid,) in rows:
                    complete.add(str(sid))
            else:
                unique_ids = list(dict.fromkeys(str(s) for s in source_ids if s))
                for start in range(0, len(unique_ids), _SQLITE_CHUNK_SIZE):
                    chunk = unique_ids[start : start + _SQLITE_CHUNK_SIZE]
                    placeholders = ",".join("?" for _ in chunk)
                    rows = db.execute(
                        f"""
                        SELECT DISTINCT source_id
                        FROM raw_items
                        WHERE source = 'damai'
                          AND source_id IN ({placeholders})
                          AND json_extract(payload, '$.raw_payload.detail.detail_complete') = 1
                        """,
                        chunk,
                    ).fetchall()
                    for (sid,) in rows:
                        complete.add(str(sid))
    except sqlite3.OperationalError:
        return set()
    return complete


def load_incomplete_raw_items(
    db_path: Path,
    *,
    limit: int = 1000,
    include_mobile_fallback: bool = False,
) -> list[RawShowItem]:
    """读取 SQLite ``raw_items`` 中待补全详情的大麦项目。

    - ``include_mobile_fallback=False``（默认，供桌面端/API 续采使用）：只返回
      ``detail_complete IS NOT 1`` 的项目，避免将合法的 App 专购/移动端详情项
      反复误判为待补。
    - ``include_mobile_fallback=True``（兼容原命令行迁移脚本）：同时包含
      ``detail_source IS NOT 'damai_pc_subpage'`` 的记录。
    """
    if not db_path.exists():
        return []
    where_detail = (
        """
        (
              json_extract(payload, '$.raw_payload.detail.detail_complete') IS NOT 1
           OR json_extract(payload, '$.raw_payload.detail.detail_source')
              IS NOT 'damai_pc_subpage'
        )
        """
        if include_mobile_fallback
        else "json_extract(payload, '$.raw_payload.detail.detail_complete') IS NOT 1"
    )
    try:
        with sqlite3.connect(db_path) as db:
            rows = db.execute(
                f"""
                SELECT payload
                FROM raw_items
                WHERE source = 'damai'
                  AND {where_detail}
                ORDER BY id DESC
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
    except sqlite3.OperationalError:
        return []
    out: list[RawShowItem] = []
    for (payload_json,) in rows:
        try:
            out.append(RawShowItem.model_validate(orjson.loads(payload_json)))
        except Exception as exc:  # noqa: BLE001
            logger.warning("反序列化 raw_items 失败: %s", exc)
    return out


def load_pending_from_snapshot(
    db_path: Path,
    snapshot: CheckpointSnapshot,
    *,
    limit: int = 1000,
    include_mobile_fallback: bool = False,
    filter_completed_checkpoint: bool = False,
    ignore_cooldown: bool = False,
) -> tuple[list[RawShowItem], set[str]]:
    """合并断点项目与库内待补详情项目，断点项目优先。"""
    checkpoint_items = list(snapshot.items)
    if filter_completed_checkpoint and checkpoint_items:
        candidate_ids = [
            str(item.source_id) for item in checkpoint_items if item.source_id
        ]
        completed_ids = load_complete_damai_source_ids(db_path, candidate_ids)
        if completed_ids:
            checkpoint_items = [
                item
                for item in checkpoint_items
                if not item.source_id or str(item.source_id) not in completed_ids
            ]

    checkpoint_ids = {item_key(item) for item in checkpoint_items if item_key(item)}
    if snapshot.deferred and not ignore_cooldown:
        return [], checkpoint_ids

    merged: dict[str, RawShowItem] = {}
    unkeyed: list[RawShowItem] = []
    db_items = load_incomplete_raw_items(
        db_path,
        limit=limit,
        include_mobile_fallback=include_mobile_fallback,
    )
    for item in checkpoint_items + db_items:
        key = item_key(item)
        if key:
            merged.setdefault(key, item)
        else:
            unkeyed.append(item)
    return (
        list(merged.values())[:limit] + unkeyed[: max(0, limit - len(merged))],
        checkpoint_ids,
    )


def load_pending_items(
    db_path: Path,
    checkpoint_path: Path,
    *,
    limit: int = 1000,
    include_mobile_fallback: bool = False,
    filter_completed_checkpoint: bool = False,
    ignore_cooldown: bool = False,
) -> tuple[list[RawShowItem], set[str]]:
    snapshot = load_checkpoint_snapshot(checkpoint_path)
    return load_pending_from_snapshot(
        db_path,
        snapshot,
        limit=limit,
        include_mobile_fallback=include_mobile_fallback,
        filter_completed_checkpoint=filter_completed_checkpoint,
        ignore_cooldown=ignore_cooldown,
    )


def summarize_pending_damai(
    db_path: Path,
    checkpoint_path: Path,
    *,
    limit: int = 5000,
) -> dict[str, Any]:
    """统计当前待补全详情的大麦项目概况，供采集页断点续采横幅展示。"""
    snapshot = load_checkpoint_snapshot(checkpoint_path)
    db_items = load_incomplete_raw_items(
        db_path,
        limit=limit,
        include_mobile_fallback=False,
    )
    checkpoint_items = list(snapshot.items)
    if checkpoint_items:
        completed_ids = load_complete_damai_source_ids(
            db_path,
            [str(item.source_id) for item in checkpoint_items if item.source_id],
        )
        if completed_ids:
            checkpoint_items = [
                item
                for item in checkpoint_items
                if not item.source_id or str(item.source_id) not in completed_ids
            ]

    merged: dict[str, RawShowItem] = {}
    unkeyed: list[RawShowItem] = []
    for item in checkpoint_items + db_items:
        key = item_key(item)
        if key:
            merged.setdefault(key, item)
        else:
            unkeyed.append(item)
    all_pending = list(merged.values()) + unkeyed

    cities: list[str] = []
    seen_cities: set[str] = set()
    for item in all_pending:
        city = clean_text(item.city)
        if city and city not in seen_cities:
            seen_cities.add(city)
            cities.append(city)

    request_meta = (
        snapshot.payload.get("request")
        if isinstance(snapshot.payload.get("request"), dict)
        else {}
    )
    last_block_summary = ""
    if checkpoint_items and snapshot.state in {"suspended", "cooling_down"}:
        last_block_summary = str(
            request_meta.get("summary") or request_meta.get("reason") or ""
        ).strip()

    return {
        "pending_count": len(all_pending),
        "checkpoint_count": len(checkpoint_items),
        "db_pending_count": len(db_items),
        "state": snapshot.state if checkpoint_items else "",
        "deferred": bool(snapshot.deferred and checkpoint_items),
        "resume_after": snapshot.resume_after if snapshot.deferred and checkpoint_items else None,
        "updated_at": snapshot.updated_at if checkpoint_items else None,
        "last_block_summary": last_block_summary,
        "cities": cities[:12],
    }


def remaining_items(
    checkpoint_items: Sequence[RawShowItem],
    batch_items: Sequence[RawShowItem],
    successful_ids: set[str],
) -> list[RawShowItem]:
    merged: dict[tuple[str, str | bytes], RawShowItem] = {}
    for item in list(checkpoint_items) + list(batch_items):
        key = item_key(item)
        if key and key in successful_ids:
            continue
        queue_key: tuple[str, str | bytes]
        if key:
            queue_key = ("identity", key)
        else:
            canonical_payload = orjson.dumps(
                item.model_dump(mode="json", exclude={"crawled_at"}),
                option=orjson.OPT_SORT_KEYS,
            )
            queue_key = ("payload", canonical_payload)
        merged.setdefault(queue_key, item)
    return list(merged.values())


def save_remaining_checkpoint(
    checkpoint_path: Path,
    snapshot: CheckpointSnapshot,
    items: Sequence[RawShowItem],
    *,
    state: str = "backfill_pending",
    preserve_resume_after: bool = False,
) -> None:
    if not items:
        checkpoint_path.unlink(missing_ok=True)
        return

    payload = dict(snapshot.payload)
    payload.setdefault("version", 1)
    payload.setdefault("source", "damai")
    payload.update(
        {
            "state": state,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "resume_after": snapshot.resume_after if preserve_resume_after else None,
            "pending_items": [item.model_dump(mode="json") for item in items],
        }
    )
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = checkpoint_path.with_suffix(checkpoint_path.suffix + ".tmp")
    try:
        temp_path.write_bytes(orjson.dumps(payload, option=orjson.OPT_INDENT_2))
        temp_path.replace(checkpoint_path)
    finally:
        temp_path.unlink(missing_ok=True)


def append_deferred_to_checkpoint(
    checkpoint_path: Path,
    deferred_items: Sequence[RawShowItem],
) -> None:
    """将因单批上限延后的项目追加写入断点文件，保留现有风控状态与顺序。"""
    if not deferred_items:
        return
    snapshot = load_checkpoint_snapshot(checkpoint_path)
    merged = remaining_items(snapshot.items, deferred_items, set())
    state = snapshot.state or "backfill_pending"
    save_remaining_checkpoint(
        checkpoint_path,
        snapshot,
        merged,
        state=state,
        preserve_resume_after=snapshot.deferred,
    )


def _damai_list_fingerprint(item: RawShowItem) -> tuple[str, str, str, str, str] | None:
    """从 searchajax 原始列表记录提取摘要指纹，用于判断列表层是否有变化。

    ``apply_detail_to_raw`` 会覆盖 ``RawShowItem`` 顶层的 ``price_raw`` /
    ``venue_name``，但不会改写 ``raw_payload["record"]``，因此比对
    ``record`` 里的原始列表字段才能与本次列表发现做同口径比较。
    """
    payload = item.raw_payload if isinstance(item.raw_payload, dict) else {}
    rec = payload.get("record")
    if isinstance(rec, dict) and rec:
        title = clean_text(
            str(
                rec.get("nameNoHtml")
                or rec.get("name")
                or rec.get("projectName")
                or rec.get("title")
                or item.title
                or ""
            )
        )
        showtime = clean_text(
            str(
                rec.get("showtime")
                or rec.get("showTime")
                or rec.get("actdate")
                or rec.get("showStartTime")
                or item.start_time_raw
                or ""
            )
        )
        price_str = clean_text(
            str(
                rec.get("priceStr")
                or rec.get("price_str")
                or rec.get("price")
                or rec.get("priceLow")
                or ""
            )
        )
        status = clean_text(
            str(
                rec.get("showStatus")
                or rec.get("showstatus")
                or rec.get("status")
                or item.status_raw
                or ""
            )
        )
        venue = clean_text(
            str(
                rec.get("venue")
                or rec.get("venueName")
                or rec.get("venue_name")
                or item.venue_name
                or ""
            )
        )
        return (title, showtime, price_str, status, venue)
    return None


def _existing_detail_is_fresh_and_complete(
    existing: RawShowItem,
    *,
    fresh_hours: float,
    now_utc: datetime,
) -> bool:
    payload = existing.raw_payload if isinstance(existing.raw_payload, dict) else {}
    detail = payload.get("detail")
    if not isinstance(detail, dict):
        return False
    if not bool(detail.get("detail_complete")):
        return False
    has_sessions = bool(existing.sessions_raw)
    price_unavailable = bool(detail.get("price_unavailable"))
    if not has_sessions and not price_unavailable:
        return False
    enriched_at = _parse_utc_timestamp(detail.get("enriched_at")) or _parse_utc_timestamp(
        existing.crawled_at
    )
    if enriched_at is None:
        return False
    return (now_utc - enriched_at) <= timedelta(hours=fresh_hours)


def filter_incremental_damai_items(
    items: Sequence[RawShowItem],
    db_path: Path,
    *,
    fresh_hours: float = 24.0,
    now: datetime | None = None,
) -> tuple[list[RawShowItem], dict[str, RawShowItem]]:
    """过滤出需要抓取详情的大麦项目，跳过库内近期已完整且列表摘要未变的老项目。

    返回 ``(items_to_fetch, skipped_existing_by_key)``。
    """
    if not items or fresh_hours <= 0 or not db_path.exists():
        return list(items), {}

    source_ids = list(dict.fromkeys(str(i.source_id) for i in items if i.source_id))
    if not source_ids:
        return list(items), {}

    existing_by_id: dict[str, RawShowItem] = {}
    try:
        with sqlite3.connect(db_path) as db:
            for start in range(0, len(source_ids), _SQLITE_CHUNK_SIZE):
                chunk = source_ids[start : start + _SQLITE_CHUNK_SIZE]
                placeholders = ",".join("?" for _ in chunk)
                rows = db.execute(
                    f"""
                    SELECT source_id, payload
                    FROM raw_items
                    WHERE source = 'damai'
                      AND source_id IN ({placeholders})
                    ORDER BY id DESC
                    """,
                    chunk,
                ).fetchall()
                for sid, payload_json in rows:
                    key = str(sid)
                    if key in existing_by_id:
                        continue
                    try:
                        existing_by_id[key] = RawShowItem.model_validate(
                            orjson.loads(payload_json)
                        )
                    except Exception:  # noqa: BLE001
                        continue
    except sqlite3.OperationalError:
        return list(items), {}

    now_utc = _parse_utc_timestamp(now) or datetime.now(timezone.utc)
    to_fetch: list[RawShowItem] = []
    skipped_by_key: dict[str, RawShowItem] = {}

    for item in items:
        sid = str(item.source_id or "")
        existing = existing_by_id.get(sid) if sid else None
        if existing is None:
            to_fetch.append(item)
            continue
        if not _existing_detail_is_fresh_and_complete(
            existing,
            fresh_hours=fresh_hours,
            now_utc=now_utc,
        ):
            to_fetch.append(item)
            continue
        incoming_fp = _damai_list_fingerprint(item)
        existing_fp = _damai_list_fingerprint(existing)
        if incoming_fp is None or existing_fp is None or incoming_fp != existing_fp:
            to_fetch.append(item)
            continue
        skipped_by_key[item_key(item)] = existing

    return to_fetch, skipped_by_key
