"""采集编排：按源启浏览器 → 平台策略采集 → 统一规范化 → 落盘。

每个源使用独立 BrowserSession，以便加载该平台 cookie / 验证码状态。
"""

from __future__ import annotations

import asyncio
import contextvars
import inspect
from pathlib import Path

from app.browser.session import BrowserSession, browser_session
from app.core.clock import utc_now
from app.core.config import AppConfig, resolve_damai_batch_policy
from app.core.source_catalog import SOURCE_LABELS
from app.crawlers.damai.detail import enrich_items_detail
from app.crawlers.registry import get_crawler, get_crawler_class
from app.models import CrawlJob, CrawlResult, RawShowItem, SourcePlatform
from app.pipeline.normalize import normalize_items
from app.repositories.storage.factory import create_storage
from app.repositories.storage.remote_store import RemoteStorage
from app.services.damai_backfill import (
    append_deferred_to_checkpoint,
    checkpoint_path_for,
    item_key,
    load_checkpoint_snapshot,
    load_pending_from_snapshot,
    remaining_items,
    save_remaining_checkpoint,
)
from app.utils.logging import get_logger
from app.utils.show_visibility import summarize_ledger_visibility

# logger 名必须保持 "app." 前缀：_JobLogHandler 按前缀捕获进前端 Console
logger = get_logger(__name__)

# 任务管理器绑定的部分结果接收槽：在不改变 run_crawl(job, config) 双参签名的
# 前提下，让 CancelledError 发生时仍能把已落盘统计回传给 JobRecord。
_partial_result_sink: contextvars.ContextVar[list[CrawlResult] | None] = (
    contextvars.ContextVar("_crawl_partial_result_sink", default=None)
)


async def run_crawl(job: CrawlJob, config: AppConfig) -> CrawlResult:
    started = utc_now()
    result = CrawlResult(job=job, started_at=started)
    raw_all: list[RawShowItem] = []
    # 详情开始前保存的列表快照。最终 raw 快照也保留这些项目；已经完成的
    # 详情会按同键覆盖列表版本，但未完成项目不会因任务中断而消失。
    raw_checkpoint: dict[tuple[str, str], RawShowItem] = {}
    completed_checkpoint: dict[tuple[str, str], RawShowItem] = {}

    def raw_key(item: RawShowItem) -> tuple[str, str]:
        identity = item.source_id or item.url or f"__unkeyed__:{id(item)}"
        return (item.source.value, identity)

    from app.services.license_client import get_license_client

    if config.cloud.enabled or get_license_client().is_cloud_enabled():
        storage = RemoteStorage()
    else:
        storage = create_storage(config.storage)
    result.output_path = str(storage.root)
    # 采集前的库存量快照：必须在任何 checkpoint 写入之前取，否则会把本次
    # 增量写进去的行算成"采集前就有"。后端不支持统计时为 None。
    rows_before = storage.count_shows()
    if rows_before is not None:
        result.db_rows_before, result.db_visible_before = rows_before

    enabled_sources: list[SourcePlatform] = []
    for src in job.sources:
        src_cfg = getattr(config.sources, src.value, None)
        if src_cfg is not None and not src_cfg.enabled:
            logger.info("skip %s (disabled in config)", src.value)
            continue
        enabled_sources.append(src)

    def _finalize_result(
        *,
        persist_final_checkpoint: bool,
    ) -> CrawlResult:
        # crawler 在后续页或详情阶段中断时，已经发现的列表项目仍是有效采集结果；
        # 完整详情按同键覆盖列表版本，未完成项目保留 detail_complete=false。
        merged_completed = dict(raw_checkpoint)
        merged_completed.update(completed_checkpoint)
        for item in raw_all:
            merged_completed[raw_key(item)] = item
        final_items = list(merged_completed.values())

        for src in enabled_sources:
            if src.value not in result.by_source:
                completed_count = sum(
                    1 for item in final_items if item.source == src
                )
                if completed_count:
                    result.by_source[src.value] = completed_count

        shows = normalize_items(final_items, config.pipeline)
        result.raw_count = len(final_items)
        result.show_count = len(shows)
        (
            result.ledger_visible_count,
            result.ledger_hidden_count,
            result.ledger_hidden_by_category,
        ) = summarize_ledger_visibility(show.category for show in shows)
        result.finished_at = utc_now()

        if persist_final_checkpoint:
            final_raw = dict(raw_checkpoint)
            final_raw.update(completed_checkpoint)
            for item in raw_all:
                final_raw[raw_key(item)] = item
            storage.save_checkpoint(
                list(final_raw.values()) if final_raw else final_items,
                shows,
            )

        # 写库之后再统计：库内此刻既有本次新增行，也有被重采确认的老行。
        result.duplicate_count = storage.count_preexisting_rows(shows)
        rows_after = storage.count_shows()
        if rows_after is not None:
            result.db_rows_after, result.db_visible_after = rows_after
        storage.save_result(result)
        return result

    async def _persist_item_for(src: SourcePlatform, item: RawShowItem) -> None:
        # 详情一返回就按场次规范化并替换该项目的库内记录。前端轮询
        # 数据库时能立即看到拆分结果，不必等整个城市/全国任务结束。
        item_shows = normalize_items([item], config.pipeline)
        item_key_pair = raw_key(item)
        raw_checkpoint[item_key_pair] = item
        completed_checkpoint[item_key_pair] = item
        # JSON 后端是整文件快照，必须把待处理列表一起保留；SQLite / 云端存储
        # 是逐项目 upsert，单项覆盖即可，避免每场 O(n²) 写盘或重复上传。
        use_full_snapshot = (
            (config.storage.backend or "").lower() == "json"
            and not isinstance(storage, RemoteStorage)
        )
        raw_snapshot = (
            list(raw_checkpoint.values())
            if use_full_snapshot and raw_checkpoint
            else [item]
        )
        show_snapshot = (
            normalize_items(
                list(raw_checkpoint.values()),
                config.pipeline,
            )
            if use_full_snapshot
            else item_shows
        )
        storage.save_checkpoint(raw_snapshot, show_snapshot)
        logger.info(
            "source %s item=%s persisted sessions=%s rows=%s",
            src.value,
            item.source_id,
            len(item.sessions_raw),
            len(item_shows),
        )

    async def _run_resume_damai_detail() -> None:
        """从断点文件与 SQLite 待补详情队列续跑大麦详情，不重抓列表。"""
        db_path = Path(config.storage.db_path)
        checkpoint_path = checkpoint_path_for()
        snapshot = load_checkpoint_snapshot(checkpoint_path)
        pending_all, checkpoint_ids = load_pending_from_snapshot(
            db_path,
            snapshot,
            limit=5000,
            include_mobile_fallback=False,
            filter_completed_checkpoint=True,
            ignore_cooldown=bool(getattr(job, "ignore_cooldown", False)),
        )
        if snapshot.deferred and not bool(getattr(job, "ignore_cooldown", False)):
            resume_label = snapshot.resume_after or "稍后"
            logger.warning(
                "damai backfill deferred resume_after=%s checkpoint=%s",
                resume_label,
                len(checkpoint_ids),
            )
            result.errors.append(
                f"damai: 大麦网仍在风控冷却期内（预计解除时间 {resume_label}），请稍后再续采"
            )
            return

        if not pending_all:
            logger.info("当前没有待补全详情的大麦项目")
            return

        batch_limit = int(getattr(job, "detail_batch_limit", 0) or 0)
        if batch_limit <= 0:
            batch_limit = int(getattr(config.crawl, "detail_batch_limit", 0) or 0)
        batch_items = (
            pending_all[:batch_limit]
            if batch_limit > 0 and len(pending_all) > batch_limit
            else list(pending_all)
        )
        deferred_tail = (
            pending_all[batch_limit:]
            if batch_limit > 0 and len(pending_all) > batch_limit
            else []
        )

        logger.info(
            "damai backfill start pending=%s checkpoint=%s batch_limit=%s",
            len(pending_all),
            len(checkpoint_ids),
            batch_limit if batch_limit > 0 else 0,
        )
        if deferred_tail:
            logger.info(
                "damai detail batch capped queued=%s limit=%s deferred=%s",
                len(pending_all),
                len(batch_items),
                len(deferred_tail),
            )

        run_config = config.model_copy(deep=True)
        run_config.captcha = config.captcha_for(SourcePlatform.DAMAI.value)
        pace_profile = str(getattr(job, "pace_profile", "") or "")
        detail_max_requests = getattr(job, "detail_max_requests", None)
        policy = resolve_damai_batch_policy(
            run_config.crawl,
            pace_profile,
            detail_max_requests=detail_max_requests,
        )

        async def persist_resume_item(item: RawShowItem) -> None:
            await _persist_item_for(SourcePlatform.DAMAI, item)

        try:
            async with browser_session(
                run_config.browser,
                run_config.captcha,
                platform=SourcePlatform.DAMAI.value,
            ) as session:
                async with session.page() as page:
                    try:
                        enriched = await enrich_items_detail(
                            page,
                            batch_items,
                            delay_s=policy.delay_s,
                            fetch_all_dates=True,
                            date_limit=int(run_config.crawl.detail_date_limit),
                            request_attempts=int(run_config.crawl.detail_retry_attempts),
                            retry_delay_s=float(run_config.crawl.detail_retry_delay_seconds),
                            max_retry_delay_s=float(
                                run_config.crawl.detail_retry_max_backoff_seconds
                            ),
                            punish_cooldown_min_s=float(
                                run_config.crawl.detail_punish_cooldown_min_seconds
                            ),
                            punish_cooldown_max_s=float(
                                run_config.crawl.detail_punish_cooldown_max_seconds
                            ),
                            punish_retry_cooldown_min_s=float(
                                run_config.crawl.detail_punish_retry_cooldown_min_seconds
                            ),
                            punish_retry_cooldown_max_s=float(
                                run_config.crawl.detail_punish_retry_cooldown_max_seconds
                            ),
                            punish_max_cooldowns=policy.punish_max_cooldowns,
                            batch_rest_every=policy.rest_every,
                            batch_rest_min_s=policy.rest_min_s,
                            batch_rest_max_s=policy.rest_max_s,
                            max_requests=policy.max_requests,
                            proxy=str(getattr(run_config.browser, "proxy", "") or ""),
                            checkpoint_path=checkpoint_path,
                            on_item=persist_resume_item,
                        )
                    except BaseException:
                        if deferred_tail:
                            append_deferred_to_checkpoint(checkpoint_path, deferred_tail)
                        raise

                await session.save_platform_cookies(SourcePlatform.DAMAI.value)
        except Exception as exc:  # noqa: BLE001
            msg = f"{SourcePlatform.DAMAI.value}: {exc}"
            logger.exception("crawler failed: %s", msg)
            result.errors.append(msg)
            return

        successful_ids = {item_key(item) for item in enriched if item_key(item)}
        latest_snapshot = load_checkpoint_snapshot(checkpoint_path)
        next_state = (
            "batch_paused"
            if latest_snapshot.state == "batch_paused" or len(enriched) < len(pending_all)
            else "backfill_pending"
        )
        remaining = remaining_items(
            [
                item
                for item in snapshot.items
                if item_key(item) in {item_key(p) for p in pending_all}
            ],
            pending_all,
            successful_ids,
        )
        save_remaining_checkpoint(
            checkpoint_path,
            latest_snapshot if latest_snapshot.payload else snapshot,
            remaining,
            state=next_state,
        )
        raw_all.extend(enriched)
        result.by_source[SourcePlatform.DAMAI.value] = len(enriched)
        logger.info(
            "damai backfill batch finished enriched=%s remaining=%s",
            len(enriched),
            len(remaining),
        )

    async def _crawl_source(
        src: SourcePlatform,
        session: BrowserSession | None,
        run_config: AppConfig,
        cities: list[str],
    ) -> None:
        try:
            # 任务显式指定时覆盖配置；None 表示遵循配置文件 crawl.enrich_detail
            if getattr(job, "enrich_detail", None) is not None:
                run_config.crawl.enrich_detail = bool(job.enrich_detail)
            crawler = get_crawler(src, session, run_config)

            async def persist_discovered(items: list[RawShowItem]) -> None:
                """列表一发现就进入 raw + shows；详情成功后再按同键覆盖。"""
                for discovered in items:
                    raw_checkpoint[raw_key(discovered)] = discovered
                if (config.storage.backend or "").lower() == "json":
                    raw_snapshot = list(raw_checkpoint.values())
                    show_snapshot = normalize_items(raw_snapshot, config.pipeline)
                else:
                    raw_snapshot = items
                    show_snapshot = normalize_items(items, config.pipeline)
                storage.save_checkpoint(raw_snapshot, show_snapshot)
                logger.info(
                    "source %s list checkpoint persisted projects=%s pending_rows=%s",
                    src.value,
                    len(items),
                    len(show_snapshot),
                )

            async def persist_item(item: RawShowItem) -> None:
                await _persist_item_for(src, item)

            crawl_kwargs = {
                "cities": cities,
                "keywords": job.keywords,
                "max_pages": job.max_pages,
                "category": job.category,
                "on_item": persist_item,
            }
            # 秀动专有筛选（site_id/time_range）、大麦子类（subcategory）与
            # 增量/分批/节拍控制：仅当 crawler 签名接受时传入
            crawl_params = list(inspect.signature(crawler.crawl).parameters.values())

            def _accepts(param_name: str) -> bool:
                return any(
                    parameter.kind is inspect.Parameter.VAR_KEYWORD
                    or parameter.name == param_name
                    for parameter in crawl_params
                )

            if _accepts("site_id"):
                crawl_kwargs["site_id"] = job.site_id or ""
            if _accepts("time_range"):
                crawl_kwargs["time_range"] = job.time_range or ""
            if _accepts("subcategory"):
                crawl_kwargs["subcategory"] = job.subcategory or ""
            if _accepts("on_items_discovered"):
                crawl_kwargs["on_items_discovered"] = persist_discovered
            if _accepts("incremental_detail"):
                crawl_kwargs["incremental_detail"] = bool(
                    getattr(job, "incremental_detail", True)
                )
            if _accepts("detail_fresh_hours"):
                crawl_kwargs["detail_fresh_hours"] = getattr(
                    job, "detail_fresh_hours", None
                )
            if _accepts("detail_batch_limit"):
                crawl_kwargs["detail_batch_limit"] = int(
                    getattr(job, "detail_batch_limit", 0) or 0
                )
            if _accepts("detail_max_requests"):
                crawl_kwargs["detail_max_requests"] = getattr(
                    job, "detail_max_requests", None
                )
            if _accepts("pace_profile"):
                crawl_kwargs["pace_profile"] = str(
                    getattr(job, "pace_profile", "") or ""
                )
            items = await crawler.crawl(**crawl_kwargs)
            raw_all.extend(items)
            result.by_source[src.value] = len(items)
            if session is not None:
                await session.save_platform_cookies(src.value)
            logger.info("source %s raw=%s", src.value, len(items))
        except Exception as exc:  # noqa: BLE001
            msg = f"{src.value}: {exc}"
            logger.exception("crawler failed: %s", msg)
            result.errors.append(msg)

    try:
        if str(getattr(job, "mode", "full") or "full").strip().lower() == "resume_detail":
            await _run_resume_damai_detail()
        else:
            for src in enabled_sources:
                cities = job.cities if job.city_scopes is None else job.city_scopes.get(src, [])
                if job.city_scopes is not None and not cities:
                    result.by_source[src.value] = 0
                    logger.info("%s没有匹配的所选城市，已跳过", SOURCE_LABELS[src.value])
                    continue
                # 平台专属 captcha 配置注入到 session
                platform_captcha = config.captcha_for(src.value)
                # 临时把合并后的 captcha 挂到 config 上，供 solver 读取
                run_config = config.model_copy(deep=True)
                run_config.captcha = platform_captcha

                try:
                    cls = get_crawler_class(src)
                    if getattr(cls, "requires_browser", True):
                        async with browser_session(
                            run_config.browser,
                            run_config.captcha,
                            platform=src.value,
                        ) as session:
                            await _crawl_source(src, session, run_config, cities)
                    else:
                        await _crawl_source(src, None, run_config, cities)
                except Exception as exc:  # noqa: BLE001
                    # 走到这里 = 浏览器会话建立失败（采集环境起不来）：把真实异常
                    # 摘要写进任务日志，完整堆栈经 logger.exception 落盘 server.log。
                    brief = (str(exc).strip().splitlines() or [""])[0] or type(exc).__name__
                    logger.error("browser session startup failed: %s", brief)
                    msg = f"{src.value}: {exc}"
                    logger.exception("crawler failed: %s", msg)
                    result.errors.append(msg)
    except asyncio.CancelledError:
        try:
            cancelled_result = _finalize_result(persist_final_checkpoint=False)
            sink = _partial_result_sink.get()
            if sink is not None:
                sink.append(cancelled_result)
            if cancelled_result.raw_count > 0 or cancelled_result.show_count > 0:
                logger.warning(
                    "crawl cancelled persisted raw=%s shows=%s",
                    cancelled_result.raw_count,
                    cancelled_result.show_count,
                )
        except Exception:  # noqa: BLE001 - 结算失败不得吞掉取消信号
            logger.exception("failed to finalize cancelled crawl result")
        raise

    is_resume = str(getattr(job, "mode", "full") or "full").strip().lower() == "resume_detail"
    # resume_detail 模式下每个完成项已即时写库，不再用空/子集覆盖 json 快照；
    # 正常 full 模式保持原有最终全量 checkpoint 契约。
    _finalize_result(persist_final_checkpoint=not is_resume)

    logger.info(
        "crawl finished raw=%s shows=%s ledger_visible=%s ledger_hidden=%s "
        "out=%s errors=%s",
        result.raw_count,
        result.show_count,
        result.ledger_visible_count,
        result.ledger_hidden_count,
        result.output_path,
        len(result.errors),
    )
    return result
