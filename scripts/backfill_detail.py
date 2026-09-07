#!/usr/bin/env python3
"""补跑详情富化：为已入库但未富化的演出补全场次/票档/地址信息。"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import orjson

# 添加项目根目录到 Python 路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from app.browser.session import browser_session
from app.core import paths
from app.core.config import load_config
from app.crawlers.damai.detail import enrich_items_detail
from app.models import RawShowItem
from app.pipeline.normalize import normalize_items
from app.repositories.storage.sqlite_store import SqliteStorage

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def _item_key(item: RawShowItem) -> str:
    return str(item.source_id or item.url or "")


@dataclass(frozen=True)
class _CheckpointSnapshot:
    payload: dict[str, Any]
    items: list[RawShowItem]
    deferred: bool = False


def _resume_after_is_future(payload: dict[str, Any]) -> bool:
    state = str(payload.get("state") or "").strip().lower()
    raw_resume_after = payload.get("resume_after")
    if state != "cooling_down" or not isinstance(raw_resume_after, str):
        return False
    value = raw_resume_after.strip()
    if not value:
        return False
    try:
        resume_after = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if resume_after.tzinfo is None:
            resume_after = resume_after.replace(tzinfo=timezone.utc)
        return resume_after.astimezone(timezone.utc) > datetime.now(timezone.utc)
    except (TypeError, ValueError) as exc:
        logger.warning("详情断点 resume_after 无效 value=%r reason=%s", value, exc)
        return False


def _load_checkpoint_snapshot(checkpoint_path: Path) -> _CheckpointSnapshot:
    if not checkpoint_path.exists():
        return _CheckpointSnapshot(payload={}, items=[])
    try:
        payload = orjson.loads(checkpoint_path.read_bytes())
        if not isinstance(payload, dict):
            return _CheckpointSnapshot(payload={}, items=[])
        deferred = _resume_after_is_future(payload)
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
        return _CheckpointSnapshot(
            payload=payload,
            items=items,
            deferred=deferred,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取详情断点失败 path=%s reason=%s", checkpoint_path, exc)
        return _CheckpointSnapshot(payload={}, items=[])


def _load_checkpoint_items(checkpoint_path: Path) -> list[RawShowItem]:
    return _load_checkpoint_snapshot(checkpoint_path).items


def _load_incomplete_raw_items(db_path: Path, *, limit: int = 1000) -> list[RawShowItem]:
    """读取 raw_items；移动区间价和仅列表项目都重新尝试 PC 详情。"""
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as db:
        rows = db.execute(
            """
            SELECT payload
            FROM raw_items
            WHERE source = 'damai'
              AND (
                    json_extract(payload, '$.raw_payload.detail.detail_complete') IS NOT 1
                 OR json_extract(payload, '$.raw_payload.detail.detail_source')
                    IS NOT 'damai_pc_subpage'
              )
            ORDER BY id DESC
            LIMIT ?
            """,
            (max(1, int(limit)),),
        ).fetchall()
    out: list[RawShowItem] = []
    for (payload_json,) in rows:
        try:
            out.append(RawShowItem.model_validate(orjson.loads(payload_json)))
        except Exception as exc:  # noqa: BLE001
            logger.warning("反序列化 raw_items 失败: %s", exc)
    return out


def load_pending_items(
    db_path: Path,
    checkpoint_path: Path,
    *,
    limit: int = 1000,
) -> tuple[list[RawShowItem], set[str]]:
    """断点项目优先，然后补充数据库内所有非 PC 完整详情项目。"""
    snapshot = _load_checkpoint_snapshot(checkpoint_path)
    return _load_pending_from_snapshot(db_path, snapshot, limit=limit)


def _load_pending_from_snapshot(
    db_path: Path,
    snapshot: _CheckpointSnapshot,
    *,
    limit: int = 1000,
) -> tuple[list[RawShowItem], set[str]]:
    checkpoint_items = snapshot.items
    checkpoint_ids = {_item_key(item) for item in checkpoint_items if _item_key(item)}
    if snapshot.deferred:
        return [], checkpoint_ids
    merged: dict[str, RawShowItem] = {}
    unkeyed: list[RawShowItem] = []
    for item in checkpoint_items + _load_incomplete_raw_items(db_path, limit=limit):
        key = _item_key(item)
        if key:
            merged.setdefault(key, item)
        else:
            unkeyed.append(item)
    return list(merged.values())[:limit] + unkeyed[: max(0, limit - len(merged))], checkpoint_ids


def _remaining_items(
    checkpoint_items: list[RawShowItem],
    batch_items: list[RawShowItem],
    successful_ids: set[str],
) -> list[RawShowItem]:
    merged: dict[tuple[str, str | bytes], RawShowItem] = {}
    for item in checkpoint_items + batch_items:
        key = _item_key(item)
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


def _save_remaining_checkpoint(
    checkpoint_path: Path,
    snapshot: _CheckpointSnapshot,
    remaining_items: list[RawShowItem],
) -> None:
    if not remaining_items:
        checkpoint_path.unlink(missing_ok=True)
        return

    payload = dict(snapshot.payload)
    payload.setdefault("version", 1)
    payload.setdefault("source", "damai")
    payload.update(
        {
            "state": "backfill_pending",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "resume_after": None,
            "pending_items": [
                item.model_dump(mode="json") for item in remaining_items
            ],
        }
    )
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = checkpoint_path.with_suffix(checkpoint_path.suffix + ".tmp")
    try:
        temp_path.write_bytes(orjson.dumps(payload, option=orjson.OPT_INDENT_2))
        temp_path.replace(checkpoint_path)
    finally:
        temp_path.unlink(missing_ok=True)


async def backfill_detail() -> None:
    """从持久化断点/raw_items 加载待处理项目，逐项补跑并即时入库。"""
    config = load_config()
    db_path = Path(config.storage.db_path)
    if not db_path.is_absolute():
        db_path = project_root / db_path
    checkpoint_path = paths.data_dir() / "damai_detail_checkpoint.json"

    logger.info("数据库路径: %s", db_path)
    snapshot = _load_checkpoint_snapshot(checkpoint_path)
    raw_items, checkpoint_ids = _load_pending_from_snapshot(db_path, snapshot)
    logger.info(
        "成功加载 %s 个待处理项目（断点项目 %s 个）",
        len(raw_items),
        len(checkpoint_ids),
    )
    if not raw_items:
        logger.info("没有需要补跑的数据")
        return

    storage = SqliteStorage(root=db_path.parent / "backfill_run", db_path=db_path)

    async def persist_item(item: RawShowItem) -> None:
        shows = normalize_items([item], config=config.pipeline)
        storage.save_checkpoint([item], shows)
        logger.info(
            "补跑项目已即时入库 item=%s sessions=%s rows=%s",
            item.source_id,
            len(item.sessions_raw),
            len(shows),
        )

    logger.info("启动浏览器进行详情补跑...")
    enriched_count = 0
    async with browser_session(config.browser, config.captcha, platform="damai") as session:
        async with session.page() as page:
            while raw_items:
                enriched = await enrich_items_detail(
                    page,
                    raw_items,
                    delay_s=float(config.crawl.detail_delay_seconds or 1.5),
                    fetch_all_dates=True,
                    date_limit=int(config.crawl.detail_date_limit),
                    request_attempts=int(config.crawl.detail_retry_attempts),
                    retry_delay_s=float(config.crawl.detail_retry_delay_seconds),
                    max_retry_delay_s=float(config.crawl.detail_retry_max_backoff_seconds),
                    project_attempts=int(config.crawl.detail_project_attempts),
                    project_cooldown_s=float(config.crawl.detail_project_cooldown_seconds),
                    punish_cooldown_min_s=float(
                        config.crawl.detail_punish_cooldown_min_seconds
                    ),
                    punish_cooldown_max_s=float(
                        config.crawl.detail_punish_cooldown_max_seconds
                    ),
                    punish_retry_cooldown_min_s=float(
                        config.crawl.detail_punish_retry_cooldown_min_seconds
                    ),
                    punish_retry_cooldown_max_s=float(
                        config.crawl.detail_punish_retry_cooldown_max_seconds
                    ),
                    punish_max_cooldowns=int(config.crawl.detail_punish_max_cooldowns),
                    checkpoint_path=checkpoint_path,
                    on_item=persist_item,
                )

                successful_ids = {
                    _item_key(item) for item in enriched if _item_key(item)
                }
                remaining = _remaining_items(
                    snapshot.items,
                    raw_items,
                    successful_ids,
                )
                _save_remaining_checkpoint(checkpoint_path, snapshot, remaining)
                enriched_count += len(enriched)
                if not successful_ids:
                    logger.warning(
                        "本批详情补跑没有成功项目，保留 %s 个待处理项目后停止",
                        len(remaining),
                    )
                    break

                snapshot = _load_checkpoint_snapshot(checkpoint_path)
                raw_items, checkpoint_ids = _load_pending_from_snapshot(
                    db_path,
                    snapshot,
                )
                logger.info(
                    "继续下一批：待处理 %s 个（断点项目 %s 个）",
                    len(raw_items),
                    len(checkpoint_ids),
                )

    logger.info("补跑完成：项目 %s 个；每个完成项目均已即时入库", enriched_count)


if __name__ == "__main__":
    asyncio.run(backfill_detail())
