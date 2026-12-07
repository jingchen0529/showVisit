#!/usr/bin/env python3
"""补跑详情富化：为已入库但未富化的演出补全场次/票档/地址信息。"""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path

# 添加项目根目录到 Python 路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from app.browser.session import browser_session
from app.core import paths
from app.core.config import load_config, resolve_damai_detail_pacing
from app.crawlers.damai.detail import enrich_items_detail
from app.models import RawShowItem
from app.pipeline.normalize import normalize_items
from app.repositories.storage.sqlite_store import SqliteStorage
from app.services.damai_backfill import (
    CheckpointSnapshot as _CheckpointSnapshot,
    item_key as _item_key,
    load_checkpoint_snapshot as _load_checkpoint_snapshot,
    load_incomplete_raw_items as _shared_load_incomplete_raw_items,
    load_pending_from_snapshot as _shared_load_pending_from_snapshot,
    remaining_items as _remaining_items,
    resume_after_is_future as _resume_after_is_future,
    save_remaining_checkpoint as _save_remaining_checkpoint,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def _load_checkpoint_items(checkpoint_path: Path) -> list[RawShowItem]:
    return _load_checkpoint_snapshot(checkpoint_path).items


def _load_incomplete_raw_items(db_path: Path, *, limit: int = 1000) -> list[RawShowItem]:
    """读取 raw_items；移动区间价和仅列表项目都重新尝试 PC 详情。"""
    return _shared_load_incomplete_raw_items(
        db_path,
        limit=limit,
        include_mobile_fallback=True,
    )


def _load_pending_from_snapshot(
    db_path: Path,
    snapshot: _CheckpointSnapshot,
    *,
    limit: int = 1000,
) -> tuple[list[RawShowItem], set[str]]:
    return _shared_load_pending_from_snapshot(
        db_path,
        snapshot,
        limit=limit,
        include_mobile_fallback=True,
        filter_completed_checkpoint=False,
    )


def load_pending_items(
    db_path: Path,
    checkpoint_path: Path,
    *,
    limit: int = 1000,
) -> tuple[list[RawShowItem], set[str]]:
    """断点项目优先，然后补充数据库内所有非 PC 完整详情项目。"""
    snapshot = _load_checkpoint_snapshot(checkpoint_path)
    return _load_pending_from_snapshot(db_path, snapshot, limit=limit)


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

    delay_s, _stage_cooldown_s, rest_every, rest_min_s, rest_max_s = (
        resolve_damai_detail_pacing(config.crawl)
    )

    logger.info("启动浏览器进行详情补跑...")
    enriched_count = 0
    async with browser_session(config.browser, config.captcha, platform="damai") as session:
        async with session.page() as page:
            while raw_items:
                enriched = await enrich_items_detail(
                    page,
                    raw_items,
                    delay_s=delay_s,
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
                    batch_rest_every=rest_every,
                    batch_rest_min_s=rest_min_s,
                    batch_rest_max_s=rest_max_s,
                    proxy=str(getattr(config.browser, "proxy", "") or ""),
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
