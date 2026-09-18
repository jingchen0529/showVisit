"""采集编排：按源启浏览器 → 平台策略采集 → 统一规范化 → 落盘。

每个源使用独立 BrowserSession，以便加载该平台 cookie / 验证码状态。
"""

from __future__ import annotations

import inspect

from app.browser.session import BrowserSession, browser_session
from app.core.clock import utc_now
from app.core.config import AppConfig
from app.crawlers.registry import get_crawler, get_crawler_class
from app.models import CrawlJob, CrawlResult, RawShowItem, SourcePlatform
from app.pipeline.normalize import normalize_items
from app.repositories.storage.factory import create_storage
from app.utils.logging import get_logger
from app.utils.show_visibility import summarize_ledger_visibility

# logger 名必须保持 "app." 前缀：_JobLogHandler 按前缀捕获进前端 Console
logger = get_logger(__name__)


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

    async def _crawl_source(
        src: SourcePlatform,
        session: BrowserSession | None,
        run_config: AppConfig,
    ) -> None:
        try:
            crawler = get_crawler(src, session, run_config)
            # 任务级开关覆盖配置（桌面端可关详情加速）
            if hasattr(job, "enrich_detail"):
                run_config.crawl.enrich_detail = bool(job.enrich_detail)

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
                # 详情一返回就按场次规范化并替换该项目的库内记录。前端轮询
                # 数据库时能立即看到拆分结果，不必等整个城市/全国任务结束。
                item_shows = normalize_items([item], config.pipeline)
                item_key = raw_key(item)
                raw_checkpoint[item_key] = item
                completed_checkpoint[item_key] = item
                # JSON 后端是整文件快照，必须把待处理列表一起保留；SQLite
                # 是逐项目 upsert，单项覆盖即可，避免每场 O(n²) 写盘。
                raw_snapshot = (
                    list(raw_checkpoint.values())
                    if (config.storage.backend or "").lower() == "json"
                    and raw_checkpoint
                    else [item]
                )
                show_snapshot = (
                    normalize_items(
                        list(raw_checkpoint.values()),
                        config.pipeline,
                    )
                    if (config.storage.backend or "").lower() == "json"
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

            crawl_kwargs = {
                "cities": job.cities,
                "keywords": job.keywords,
                "max_pages": job.max_pages,
                "category": job.category,
                "on_item": persist_item,
            }
            # 秀动专有筛选（site_id/time_range）与大麦子类（subcategory）：
            # 仅当 crawler 签名接受时传入
            crawl_params = inspect.signature(crawler.crawl).parameters.values()
            if any(
                parameter.kind is inspect.Parameter.VAR_KEYWORD
                or parameter.name == "site_id"
                for parameter in crawl_params
            ):
                crawl_kwargs["site_id"] = job.site_id or ""
            if any(
                parameter.kind is inspect.Parameter.VAR_KEYWORD
                or parameter.name == "time_range"
                for parameter in crawl_params
            ):
                crawl_kwargs["time_range"] = job.time_range or ""
            if any(
                parameter.kind is inspect.Parameter.VAR_KEYWORD
                or parameter.name == "subcategory"
                for parameter in crawl_params
            ):
                crawl_kwargs["subcategory"] = job.subcategory or ""
            if any(
                parameter.kind is inspect.Parameter.VAR_KEYWORD
                or parameter.name == "on_items_discovered"
                for parameter in crawl_params
            ):
                crawl_kwargs["on_items_discovered"] = persist_discovered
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

    for src in enabled_sources:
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
                    await _crawl_source(src, session, run_config)
            else:
                await _crawl_source(src, None, run_config)
        except Exception as exc:  # noqa: BLE001
            # 走到这里 = 浏览器会话建立失败（采集环境起不来）：把真实异常
            # 摘要写进任务日志，完整堆栈经 logger.exception 落盘 server.log。
            brief = (str(exc).strip().splitlines() or [""])[0] or type(exc).__name__
            logger.error("browser session startup failed: %s", brief)
            msg = f"{src.value}: {exc}"
            logger.exception("crawler failed: %s", msg)
            result.errors.append(msg)

    # crawler 在后续页或详情阶段中断时，已经发现的列表项目仍是有效采集结果；
    # 完整详情按同键覆盖列表版本，未完成项目保留 detail_complete=false。
    merged_completed = dict(raw_checkpoint)
    merged_completed.update(completed_checkpoint)
    for item in raw_all:
        merged_completed[raw_key(item)] = item
    raw_all = list(merged_completed.values())

    for src in enabled_sources:
        if src.value not in result.by_source:
            completed_count = sum(
                1 for item in raw_all if item.source == src
            )
            if completed_count:
                result.by_source[src.value] = completed_count

    shows = normalize_items(raw_all, config.pipeline)
    result.raw_count = len(raw_all)
    result.show_count = len(shows)
    (
        result.ledger_visible_count,
        result.ledger_hidden_count,
        result.ledger_hidden_by_category,
    ) = summarize_ledger_visibility(show.category for show in shows)
    result.finished_at = utc_now()

    final_raw = dict(raw_checkpoint)
    for item in raw_all:
        final_raw[raw_key(item)] = item
    storage.save_checkpoint(
        list(final_raw.values()) if final_raw else raw_all,
        shows,
    )
    # 写库之后再统计：库内此刻既有本次新增行，也有被重采确认的老行。
    result.duplicate_count = storage.count_preexisting_rows(shows)
    rows_after = storage.count_shows()
    if rows_after is not None:
        result.db_rows_after, result.db_visible_after = rows_after
    storage.save_result(result)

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
