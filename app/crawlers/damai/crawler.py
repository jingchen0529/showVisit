"""大麦 crawler 策略。

策略特点：
- 列表数据走 search.damai.cn/searchajax.html（pageData.resultData）
- 先打开一次 search.htm 建会话/cookie，再优先用页面内 fetch 翻页
- 页面内 fetch 失败时才回退 BrowserContext.request，保留风控诊断能力
- 命中 FAIL_SYS_USER_VALIDATE / 水果滑块时调用 captcha solver，同页重试
- 首屏接口成功但无记录时回退 DOM 卡片解析
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import random
import re
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Sequence
from urllib.parse import parse_qs, quote, urlencode, urljoin, urlparse

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from app.browser.captcha.base import CaptchaSolver
from app.core import paths
from app.core.clock import utc_now
from app.core.config import resolve_damai_batch_policy
from app.crawlers.base import BaseCrawler, ItemCallback, ItemsCallback
from app.crawlers.damai.captcha import DamaiCaptchaSolver
from app.crawlers.damai.detail import DAMAI_DESKTOP_UA, enrich_items_detail
from app.crawlers.damai.fruit_slider import (
    CaptchaPayload,
    attach_payload_listener,
    close_listener,
    wait_fruit_slider,
)
from app.models import RawShowItem, SourcePlatform
from app.services.damai_backfill import (
    append_deferred_to_checkpoint,
    filter_incremental_damai_items,
)
from app.utils.identity import stable_fallback_source_id
from app.utils.text import clean_text

logger = logging.getLogger(__name__)

SEARCH_AJAX_URL = "https://search.damai.cn/searchajax.html"

# 大麦搜索相关接口 URL 片段
_DAMAI_API_HINTS = (
    "searchajax",
    "search.htm",
    "search.damai.cn",
    "mtop.alibaba.damai",
    "project/list",
)

_DAMAI_CHALLENGE_URL_MARKERS = (
    "_____tmd_____",
    "punish",
    "captcha",
    "x5sec",
    "capslide",
)

# searchajax 偶尔会把大麦商城周边混进演出结果。这类记录通常落在
# categoryid=51（“其他”），但没有 detail.damai.cn 演出详情；若继续富化，
# subpage 只会返回一个缺少 itemBasicInfo 的成功空壳并触发无意义重试。
_DAMAI_MERCHANDISE_TITLE_MARKERS = (
    "官方荧光棒",
    "官方应援棒",
    "官方周边",
    "演出周边",
    "周边商品",
)

# 大麦主题频道分类（官网首页导航实测）：必须走 tn 参数，放 ctl 无效返回空。
# 「旅游展览」也属于这一类，但已从可选分类中移除，故不在此列出。
_DAMAI_THEME_CATEGORIES = frozenset(("儿童亲子", "二次元"))


class _SearchAjaxError(RuntimeError):
    """searchajax transport or response-format failure."""


class DamaiCrawler(BaseCrawler):
    source = SourcePlatform.DAMAI

    def build_captcha_solver(self) -> CaptchaSolver:
        return DamaiCaptchaSolver(self.config)

    async def _delay(self) -> None:
        override = getattr(self, "_active_list_delay_s", None)
        delay = (
            float(override)
            if override is not None
            else float(getattr(self.config.crawl, "request_delay_seconds", 0.0) or 0.0)
        )
        if delay > 0:
            await asyncio.sleep(delay + random.uniform(0.0, delay * 0.25))

    async def crawl(
        self,
        *,
        cities: Sequence[str],
        keywords: Sequence[str],
        max_pages: int,
        category: str = "",
        subcategory: str = "",
        on_item: ItemCallback | None = None,
        on_items_discovered: ItemsCallback | None = None,
        incremental_detail: bool | None = None,
        detail_fresh_hours: float | None = None,
        detail_batch_limit: int | None = None,
        detail_max_requests: int | None = None,
        pace_profile: str = "",
    ) -> list[RawShowItem]:
        items: list[RawShowItem] = []
        seen_projects: set[str] = set()
        kw_list = list(keywords) if keywords else [""]
        policy = resolve_damai_batch_policy(
            self.config.crawl,
            pace_profile,
            detail_max_requests=detail_max_requests,
        )
        self._active_list_delay_s = policy.list_delay_s

        async def remember_discovered(batch: list[RawShowItem]) -> None:
            """全局去重并立即交给编排层保存，避免后续页/详情失败丢列表。"""
            fresh: list[RawShowItem] = []
            for item in batch:
                key = item.source_id or item.url
                if key and key in seen_projects:
                    continue
                if key:
                    seen_projects.add(key)
                items.append(item)
                fresh.append(item)
            if fresh and on_items_discovered is not None:
                discovered_result = on_items_discovered(fresh)
                if inspect.isawaitable(discovered_result):
                    await discovered_result

        async with self.session.page() as page:
            for city in cities:
                for keyword in kw_list:
                    pages_label = "全部" if not max_pages or max_pages <= 0 else str(max_pages)
                    self.log.info(
                        "damai crawl city=%s category=%r subcategory=%r keyword=%r pages=%s",
                        city,
                        category,
                        subcategory,
                        keyword,
                        pages_label,
                    )
                    page_items = await self._crawl_city_keyword(
                        page,
                        city,
                        keyword,
                        max_pages,
                        category,
                        subcategory=subcategory,
                        on_items_discovered=remember_discovered,
                    )
                    # 测试替身或旧实现可能没有逐页调用 callback；返回值再兜底一次。
                    await remember_discovered(page_items)
                    await self._delay()

            # 列表完成后：用同一浏览器上下文拉 subpage，补全场次/票档/场馆
            if items and self._should_enrich_detail():
                items_to_fetch = list(items)
                skipped_existing_by_key: dict[str, RawShowItem] = {}

                use_incremental = (
                    bool(incremental_detail)
                    if incremental_detail is not None
                    else bool(
                        getattr(self.config.crawl, "detail_incremental_enabled", True)
                    )
                )
                fresh_hours = (
                    float(detail_fresh_hours)
                    if detail_fresh_hours is not None
                    else float(getattr(self.config.crawl, "detail_fresh_hours", 24.0))
                )
                storage_cfg = getattr(self.config, "storage", None)
                is_sqlite = (
                    storage_cfg is not None
                    and str(getattr(storage_cfg, "backend", "") or "").lower() == "sqlite"
                )
                if use_incremental and fresh_hours > 0 and is_sqlite:
                    db_path = Path(str(getattr(storage_cfg, "db_path", "") or ""))
                    if db_path.exists():
                        items_to_fetch, skipped_existing_by_key = (
                            filter_incremental_damai_items(
                                items,
                                db_path,
                                fresh_hours=fresh_hours,
                            )
                        )
                        if skipped_existing_by_key:
                            self.log.info(
                                "damai detail incremental skip total=%s skipped=%s "
                                "fetch=%s ttl_hours=%s",
                                len(items),
                                len(skipped_existing_by_key),
                                len(items_to_fetch),
                                int(fresh_hours)
                                if float(fresh_hours).is_integer()
                                else round(fresh_hours, 1),
                            )

                effective_batch_limit = (
                    int(detail_batch_limit)
                    if detail_batch_limit is not None and int(detail_batch_limit) > 0
                    else int(getattr(self.config.crawl, "detail_batch_limit", 0) or 0)
                )
                deferred_items: list[RawShowItem] = []
                if effective_batch_limit > 0 and len(items_to_fetch) > effective_batch_limit:
                    deferred_items = items_to_fetch[effective_batch_limit:]
                    items_to_fetch = items_to_fetch[:effective_batch_limit]
                    self.log.info(
                        "damai detail batch capped queued=%s limit=%s deferred=%s",
                        len(items_to_fetch) + len(deferred_items),
                        effective_batch_limit,
                        len(deferred_items),
                    )

                checkpoint_path = paths.data_dir() / "damai_detail_checkpoint.json"
                enriched_items: list[RawShowItem] = []

                if items_to_fetch:
                    self.log.info("damai detail enrich start count=%s", len(items_to_fetch))
                    delay = policy.delay_s
                    stage_cooldown_s = policy.stage_cooldown_s
                    rest_every = policy.rest_every
                    rest_min_s = policy.rest_min_s
                    rest_max_s = policy.rest_max_s
                    request_delay = float(
                        getattr(self.config.crawl, "request_delay_seconds", 0.0) or 0.0
                    )
                    if stage_cooldown_s > 0 and delay > 0 and request_delay > 0:
                        self.log.info(
                            "damai detail stage cooldown wait=%.1fs items=%s",
                            stage_cooldown_s,
                            len(items_to_fetch),
                        )
                        await asyncio.sleep(stage_cooldown_s)

                    raw_date_limit = getattr(self.config.crawl, "detail_date_limit", 0)
                    date_limit = int(raw_date_limit) if raw_date_limit is not None else 0
                    raw_retry_attempts = getattr(
                        self.config.crawl, "detail_retry_attempts", 3
                    )
                    retry_attempts = (
                        int(raw_retry_attempts) if raw_retry_attempts is not None else 3
                    )
                    raw_retry_delay = getattr(
                        self.config.crawl, "detail_retry_delay_seconds", 2.0
                    )
                    retry_delay = (
                        float(raw_retry_delay) if raw_retry_delay is not None else 2.0
                    )
                    raw_max_retry_backoff = getattr(
                        self.config.crawl,
                        "detail_retry_max_backoff_seconds",
                        2.0,
                    )
                    max_retry_backoff = (
                        float(raw_max_retry_backoff)
                        if raw_max_retry_backoff is not None
                        else 2.0
                    )
                    punish_cooldown_min = float(
                        getattr(
                            self.config.crawl,
                            "detail_punish_cooldown_min_seconds",
                            105.0,
                        )
                    )
                    punish_cooldown_max = float(
                        getattr(
                            self.config.crawl,
                            "detail_punish_cooldown_max_seconds",
                            135.0,
                        )
                    )
                    punish_retry_cooldown_min = float(
                        getattr(
                            self.config.crawl,
                            "detail_punish_retry_cooldown_min_seconds",
                            240.0,
                        )
                    )
                    punish_retry_cooldown_max = float(
                        getattr(
                            self.config.crawl,
                            "detail_punish_retry_cooldown_max_seconds",
                            360.0,
                        )
                    )
                    punish_max_cooldowns = policy.punish_max_cooldowns
                    try:
                        enriched_items = await enrich_items_detail(
                            page,
                            items_to_fetch,
                            delay_s=delay,
                            fetch_all_dates=True,
                            date_limit=date_limit,
                            request_attempts=retry_attempts,
                            retry_delay_s=retry_delay,
                            max_retry_delay_s=max_retry_backoff,
                            punish_cooldown_min_s=punish_cooldown_min,
                            punish_cooldown_max_s=punish_cooldown_max,
                            punish_retry_cooldown_min_s=punish_retry_cooldown_min,
                            punish_retry_cooldown_max_s=punish_retry_cooldown_max,
                            punish_max_cooldowns=punish_max_cooldowns,
                            batch_rest_every=rest_every,
                            batch_rest_min_s=rest_min_s,
                            batch_rest_max_s=rest_max_s,
                            max_requests=policy.max_requests,
                            proxy=str(getattr(self.config.browser, "proxy", "") or ""),
                            checkpoint_path=checkpoint_path,
                            on_item=on_item,
                        )
                    except BaseException:
                        if deferred_items:
                            append_deferred_to_checkpoint(checkpoint_path, deferred_items)
                        raise
                    if deferred_items:
                        append_deferred_to_checkpoint(checkpoint_path, deferred_items)

                # 详情通道可能只返回成功项目；列表发现本身仍是有效采集结果，
                # 不能因此从 crawler 返回值和任务统计中消失。优先级：
                # 本次新补全 > 增量跳过保留的库内完整详情 > 原始列表（detail_pending）。
                enriched_by_key = {
                    (item.source_id or item.url): item for item in enriched_items
                }
                merged_items: list[RawShowItem] = []
                completed_total = 0
                for item in items:
                    key = item.source_id or item.url
                    if key in enriched_by_key:
                        merged_items.append(enriched_by_key[key])
                        completed_total += 1
                    elif key in skipped_existing_by_key:
                        merged_items.append(skipped_existing_by_key[key])
                        completed_total += 1
                    else:
                        merged_items.append(item)
                items = merged_items
                self.log.info(
                    "damai detail enrich done success=%s pending=%s with_sessions=%s",
                    completed_total,
                    len(items) - completed_total,
                    sum(1 for i in items if i.sessions_raw),
                )
            elif on_item is not None:
                for item in items:
                    await self._emit_item(item, on_item)

        self.log.info("damai done raw=%s", len(items))
        return items

    def _should_enrich_detail(self) -> bool:
        crawl = getattr(self.config, "crawl", None)
        if crawl is None:
            return True
        return bool(getattr(crawl, "enrich_detail", True))

    def _navigation_guard_seconds(self) -> float:
        raw_ms = float(getattr(self.config.browser, "navigation_timeout_ms", 45_000) or 45_000)
        # Damai normally commits in well under two seconds. Keep a separate Python-side
        # ceiling because Playwright's navigation promise can remain pending during risk redirects.
        return max(5.0, min(20.0, raw_ms / 1000.0))

    def _has_early_payload(self) -> bool:
        early = getattr(self, "_early_payloads", None) or []
        ignored = getattr(self, "_early_ignored_keys", set())
        for payload in early:
            # The listener creates a fresh object for every response.  Identity,
            # rather than image content, prevents a late copy of the consumed
            # response from racing the next navigation while allowing a server to
            # legitimately issue the same image again.
            key = str(id(payload))
            if key not in ignored:
                return True
        return False

    async def _cancel_task(self, task: asyncio.Task[Any]) -> None:
        if not task.done():
            task.cancel()
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=0.25)
        except asyncio.TimeoutError:
            self._track_detached_operation(task)
        except asyncio.CancelledError:
            # A cancellation raised by the target itself is expected.  If the
            # owner task was cancelled while the target is still alive, retain
            # it so a late Playwright callback cannot become an unobserved task.
            if task.done():
                return
            self._track_detached_operation(task)
            raise
        except Exception:  # noqa: BLE001
            pass

    def _track_detached_operation(
        self,
        task: asyncio.Future[Any],
        cleanup: Callable[[Any], Awaitable[None] | None] | None = None,
    ) -> None:
        """Keep a Playwright operation alive until its protocol callback settles."""
        registry: set[asyncio.Task[Any]] = getattr(self, "_detached_operations", set())
        self._detached_operations = registry
        tracked_ids: set[int] = getattr(self, "_detached_operation_ids", set())
        self._detached_operation_ids = tracked_ids
        task_id = id(task)
        if task_id in tracked_ids:
            return
        tracked_ids.add(task_id)

        async def drain() -> None:
            try:
                result = await task
            except BaseException:  # noqa: BLE001
                return
            if cleanup is not None:
                try:
                    outcome = cleanup(result)
                    if inspect.isawaitable(outcome):
                        await outcome
                except Exception:  # noqa: BLE001
                    self.log.debug("detached Damai operation cleanup failed", exc_info=True)

        monitor = asyncio.create_task(drain())
        registry.add(monitor)

        def forget(_done: asyncio.Task[Any]) -> None:
            registry.discard(_done)
            tracked_ids.discard(task_id)

        monitor.add_done_callback(forget)

    async def _await_operation_or_payload(
        self,
        operation: Awaitable[Any],
        *,
        timeout_s: float,
        retain_on_payload: bool = False,
        retain_on_timeout: bool = False,
        cleanup: Callable[[Any], Awaitable[None] | None] | None = None,
        retained_tasks: list[asyncio.Task[Any]] | None = None,
    ) -> tuple[bool, Any]:
        """等待页面操作；一次性验证码题面先到时立即抢占。"""
        operation_task = asyncio.ensure_future(operation)
        ready_event = getattr(self, "_early_payload_ready", None)
        payload_task: asyncio.Task[Any] | None = None
        if isinstance(ready_event, asyncio.Event):
            payload_task = asyncio.create_task(ready_event.wait())
        deadline = asyncio.get_running_loop().time() + max(0.05, float(timeout_s))
        operation_retained = False

        def retain_operation() -> None:
            """Keep the underlying Playwright operation observable and cancellable.

            A Python task cancellation does not necessarily cancel a browser-side
            navigation.  Callers that need to release a retained navigation later
            therefore receive the original task through ``retained_tasks``.
            """

            nonlocal operation_retained
            if operation_retained:
                return
            self._track_detached_operation(operation_task, cleanup)
            operation_retained = True
            if retained_tasks is not None and operation_task not in retained_tasks:
                retained_tasks.append(operation_task)

        def operation_result_if_successful() -> tuple[bool, Any] | None:
            if not operation_task.done() or operation_task.cancelled():
                return None
            try:
                return False, operation_task.result()
            except BaseException:  # noqa: BLE001
                return None

        async def payload_result() -> tuple[bool, Any]:
            if retain_on_payload:
                retain_operation()
            else:
                await self._cancel_task(operation_task)
            return True, None

        try:
            while True:
                # If both the page operation and payload callback completed in
                # the same loop turn, retain the operation result so callers can
                # dispose a response and avoid losing a completed navigation.
                if operation_task.done():
                    # A one-shot challenge is authoritative even when the
                    # navigation promise happened to resolve in the same event
                    # loop turn.  Treat it as the race winner so callers retain
                    # and quiesce the browser operation before solving.
                    if self._has_early_payload() and retain_on_payload:
                        return await payload_result()
                    successful = operation_result_if_successful()
                    if successful is not None:
                        return successful
                    if self._has_early_payload():
                        return await payload_result()
                    return False, await operation_task
                if self._has_early_payload():
                    return await payload_result()

                waiters = {operation_task}
                if payload_task is not None:
                    waiters.add(payload_task)
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    if retain_on_timeout:
                        retain_operation()
                    else:
                        await self._cancel_task(operation_task)
                    raise asyncio.TimeoutError
                done, _ = await asyncio.wait(
                    waiters,
                    timeout=remaining,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if operation_task in done:
                    if self._has_early_payload() and retain_on_payload:
                        return await payload_result()
                    successful = operation_result_if_successful()
                    if successful is not None:
                        return successful
                    if self._has_early_payload():
                        return await payload_result()
                    return False, await operation_task
                if self._has_early_payload():
                    return await payload_result()
                if not done:
                    if retain_on_timeout:
                        retain_operation()
                    else:
                        await self._cancel_task(operation_task)
                    raise asyncio.TimeoutError

                # Event may remain set after an external probe clears its shared list.
                # Re-arm it instead of misclassifying the stale notification as a timeout.
                if payload_task is not None and payload_task in done:
                    ready_event.clear()
                    payload_task = asyncio.create_task(ready_event.wait())
        finally:
            if not operation_task.done():
                if not operation_retained:
                    await self._cancel_task(operation_task)
            if payload_task is not None:
                await self._cancel_task(payload_task)

    async def _stop_page_loading(self, page: Page) -> None:
        """Stop a browser-side navigation after its Python waiter is abandoned."""
        context = getattr(page, "context", None)
        new_cdp_session = getattr(context, "new_cdp_session", None)
        if callable(new_cdp_session):
            session = None
            try:
                session = await asyncio.wait_for(new_cdp_session(page), timeout=1.0)
                send = getattr(session, "send", None)
                if callable(send):
                    await asyncio.wait_for(send("Page.stopLoading"), timeout=1.0)
                    return
            except Exception:  # noqa: BLE001
                self.log.debug("could not stop Damai page loading through CDP", exc_info=True)
            finally:
                detach = getattr(session, "detach", None)
                if callable(detach):
                    try:
                        result = detach()
                        if inspect.isawaitable(result):
                            await asyncio.wait_for(result, timeout=1.0)
                    except Exception:  # noqa: BLE001
                        pass

        # Firefox/WebKit and test doubles may not expose CDP.  window.stop is
        # best-effort and is deliberately bounded so it cannot reintroduce the
        # original navigation hang.
        try:
            await asyncio.wait_for(page.evaluate("window.stop()"), timeout=0.5)
        except Exception:  # noqa: BLE001
            pass

    async def _release_retained_navigation(
        self,
        page: Page,
        retained_tasks: Sequence[asyncio.Task[Any]],
        *,
        force_stop: bool = False,
    ) -> None:
        """Stop and release browser navigations retained for captcha resources.

        When a one-shot captcha response wins the race, cancelling the Python
        ``page.goto`` task alone does not stop Chromium.  Let the captcha solver
        finish loading/using the challenge first, then stop the browser-side
        load and cancel the retained waiter so it cannot later replace the page.
        """
        pending = [task for task in retained_tasks if not task.done()]
        if force_stop or pending:
            await self._stop_page_loading(page)
        for task in retained_tasks:
            await self._cancel_task(task)

    async def _quiesce_retained_navigation(
        self,
        page: Page,
        retained_tasks: Sequence[asyncio.Task[Any]],
    ) -> bool:
        """Wait for the fruit UI, then stop a retained navigation before solving.

        The payload body can arrive a little before the external captcha script
        finishes rendering.  Stopping at payload time drops that script; waiting
        for the slider and then stopping gives the solver a stable DOM while also
        preventing a late navigation callback from replacing it during the drag.
        """
        if not retained_tasks:
            return False
        try:
            ready = await wait_fruit_slider(page, timeout_s=3.0)
        except Exception:  # noqa: BLE001
            ready = False
        if ready:
            # Let the final render/microtasks settle before issuing
            # Page.stopLoading.  If the UI did not appear in the bounded window,
            # stopping is still required: otherwise the retained navigation can
            # replace the execution context while the solver is running.
            try:
                await page.wait_for_timeout(200)
            except Exception:  # noqa: BLE001
                await asyncio.sleep(0.2)
        # Even if the ``commit`` promise resolved while the payload callback was
        # running, client-side redirects/subresource navigation may still be in
        # flight.  Stop the page after the bounded render grace in all cases.
        await self._release_retained_navigation(
            page,
            retained_tasks,
            force_stop=True,
        )
        return ready

    async def goto(self, page: Page, url: str, *, wait_until: str = "domcontentloaded") -> None:
        """导航并过验证；优先使用外层已截获的 newslidecaptcha 双图。

        出题响应只会出现一次。必须在 page.goto 之前挂好 listener（见
        `_crawl_city_keyword` 的 early payload 池），这里把最新 payload 传给 solver。
        """
        started = time.monotonic()
        guard_s = self._navigation_guard_seconds()
        retained_navigation: list[asyncio.Task[Any]] = []
        self.log.info("damai navigation start wait=%s url=%s", wait_until, url[:180])
        try:
            payload_won, _ = await self._await_operation_or_payload(
                page.goto(
                    url,
                    wait_until="commit",
                    timeout=max(1, int(guard_s * 1000)),
                ),
                timeout_s=guard_s + 1.0,
                retain_on_payload=True,
                retained_tasks=retained_navigation,
            )
            if payload_won:
                self.log.warning(
                    "damai navigation commit wait interrupted by captcha payload "
                    "elapsed=%.1fs url=%s",
                    time.monotonic() - started,
                    str(page.url or "")[:180],
                )
        except (PlaywrightError, asyncio.TimeoutError) as exc:
            if not self._has_early_payload():
                raise PlaywrightError(
                    f"damai navigation commit failed after {time.monotonic() - started:.1f}s: {exc}"
                ) from exc
            await self._stop_page_loading(page)
            self.log.warning(
                "damai navigation commit interrupted by captcha payload elapsed=%.1fs url=%s",
                time.monotonic() - started,
                str(page.url or "")[:180],
            )

        if wait_until != "commit" and not self._has_early_payload():
            try:
                payload_won, _ = await self._await_operation_or_payload(
                    page.wait_for_load_state(
                        wait_until,
                        timeout=max(1, int(guard_s * 1000)),
                    ),
                    timeout_s=guard_s,
                    retain_on_payload=True,
                    retained_tasks=retained_navigation,
                )
                if payload_won:
                    self.log.warning(
                        "damai navigation load wait interrupted by captcha payload "
                        "elapsed=%.1fs url=%s",
                        time.monotonic() - started,
                        str(page.url or "")[:180],
                    )
            except (PlaywrightError, asyncio.TimeoutError) as exc:
                if not self._has_early_payload():
                    try:
                        challenge = await self.captcha.detect(page)
                    except Exception:  # noqa: BLE001
                        challenge = None
                    if challenge is None:
                        raise PlaywrightError(
                            f"damai navigation {wait_until} failed after "
                            f"{time.monotonic() - started:.1f}s: {exc}"
                        ) from exc
                await self._stop_page_loading(page)
                self.log.warning(
                    "damai navigation wait ended with captcha evidence elapsed=%.1fs url=%s",
                    time.monotonic() - started,
                    str(page.url or "")[:180],
                )

        hint = self._consume_early_payload()
        if hint is not None:
            self.log.info(
                "damai early captcha payload ready image=%sB ques=%sB token=%s",
                len(hint.image_data or b""),
                len(hint.ques or b""),
                bool(hint.encrypt_token),
            )
        if retained_navigation:
            await self._quiesce_retained_navigation(page, retained_navigation)
        try:
            result = await self.captcha.ensure_cleared(page, payload_hint=hint)
        finally:
            # Do this only after the solver had a chance to load and use the
            # challenge.  Stopping immediately when the payload arrives can
            # abort the external captcha script before its UI is rendered.
            await self._release_retained_navigation(page, retained_navigation)
        if result.method != "skipped":
            # 求解已结束，队列里的题面全部作废；不清会让下一次取数被残题抢占。
            self._discard_early_payloads()
        if not result.ok:
            raise RuntimeError(
                f"[{self.captcha.platform}] captcha not cleared via {result.method}: "
                f"{result.message}"
            )
        # 通过后持久化 cookie，减少下次验证
        if (
            result.method not in ("skipped",)
            and getattr(self.session, "captcha_config", None) is not None
            and getattr(self.session.captcha_config, "persist_cookies", False)
            and hasattr(self.session, "save_platform_cookies")
        ):
            await self.session.save_platform_cookies(self.source.value)
        self.log.info(
            "damai navigation ready method=%s elapsed=%.1fs url=%s",
            result.method,
            time.monotonic() - started,
            str(page.url or "")[:180],
        )

    @staticmethod
    def _page_host(page: Page) -> str:
        try:
            return str(urlparse(str(page.url or "")).hostname or "").lower()
        except ValueError:
            return ""

    @classmethod
    def _is_search_page(cls, page: Page) -> bool:
        current_url = str(page.url or "")
        parsed = urlparse(current_url)
        path = (parsed.path or "").rstrip("/").lower()
        return (
            cls._page_host(page) == "search.damai.cn"
            and path == "/search.htm"
            and not any(
                marker in current_url.lower() for marker in _DAMAI_CHALLENGE_URL_MARKERS
            )
        )

    @classmethod
    def _is_search_entry_page(cls, page: Page, entry: str) -> bool:
        """验证当前文档确实对应本轮 search entry，而非旧 search DOM。

        仅检查 host 会把一次失败的导航误当成成功，并继续在上一轮城市/分类
        的页面上下文里发 searchajax。路径和筛选 query 是大麦 search 页的稳定
        语义字段；``currPage`` 则由页面脚本自行改写，故不参与匹配。
        """
        if not cls._is_search_page(page):
            return False
        expected = urlparse(str(entry or ""))
        actual = urlparse(str(page.url or ""))
        if (expected.hostname or "").lower() != (actual.hostname or "").lower():
            return False
        expected_path = (expected.path or "").rstrip("/").lower()
        actual_path = (actual.path or "").rstrip("/").lower()
        if expected_path != actual_path:
            return False

        expected_q = parse_qs(expected.query, keep_blank_values=True)
        actual_q = parse_qs(actual.query, keep_blank_values=True)

        def first(values: dict[str, list[str]], key: str) -> str:
            return str((values.get(key) or [""])[0])

        # These are the filters used to build ``entry``.  Compare decoded values
        # so harmless URL escaping/order differences do not reject a valid page.
        # Missing and blank values both normalize to "", while pagination keys
        # remain irrelevant because the page script may rewrite them.
        for key in ("cty", "ctl", "tn", "keyword"):
            expected_value = first(expected_q, key)
            if expected_value != first(actual_q, key):
                return False
        return True

    async def _return_to_search(self, page: Page, entry: str) -> None:
        """重新进入搜索页，并校验导航最终没有再次落到风控或跨域页面。"""
        await self.goto(page, entry, wait_until="domcontentloaded")
        await page.wait_for_timeout(800)
        if not self._is_search_entry_page(page, entry):
            raise RuntimeError(
                f"unexpected destination after search recovery: {page.url}"
            )

    def _consume_early_payload(self) -> CaptchaPayload | None:
        """取出当前题并清空缓存，禁止把上一题图片复用于下一次验证。"""
        early = getattr(self, "_early_payloads", None)
        if not early:
            return None
        ignored = getattr(self, "_early_ignored_keys", set())
        hint = None
        hint_index = -1
        for candidate in reversed(early):
            key = str(id(candidate))
            if key not in ignored:
                hint = candidate
                ignored.add(key)
                hint_index = early.index(candidate)
                break
        if hint is None:
            self._discard_early_payloads()
            return None
        # Drop the selected payload and anything older, but preserve a newer
        # challenge that may have arrived while the current one was consumed.
        for stale in early[: hint_index + 1]:
            ignored.add(str(id(stale)))
        del early[: hint_index + 1]
        ready_event = getattr(self, "_early_payload_ready", None)
        if isinstance(ready_event, asyncio.Event):
            if self._has_early_payload():
                ready_event.set()
            else:
                ready_event.clear()
        return hint

    def _discard_early_payloads(self) -> None:
        """清空全部缓存题面。

        题面是一次性响应：一旦求解结束（自动/人工/失败），队列里剩下的都是
        已作答会话的残题。不清掉的话，下一次取数请求会被旧题面 0 秒假抢占，
        白白多绕一轮验证码流程；真正的新题由仍在挂载的监听器此后重新捕获。
        """
        early = getattr(self, "_early_payloads", None)
        ignored = getattr(self, "_early_ignored_keys", None)
        if early is not None:
            if ignored is not None:
                for payload in early:
                    ignored.add(str(id(payload)))
            early.clear()
        ready_event = getattr(self, "_early_payload_ready", None)
        if isinstance(ready_event, asyncio.Event):
            if self._has_early_payload():
                ready_event.set()
            else:
                ready_event.clear()

    async def _attach_early_payload_listener(self, page: Page) -> Any:
        """在导航前挂 newslidecaptcha 监听；测试用假 page 无 on 时跳过。"""
        self._early_payloads: list[CaptchaPayload] = []
        self._early_ignored_keys: set[str] = set()
        self._early_payload_ready = asyncio.Event()

        def _noop() -> None:
            return None

        if not hasattr(page, "on"):
            return _noop
        try:
            detach = await attach_payload_listener(
                page,
                self._early_payloads,
                ready_event=self._early_payload_ready,
            )
            self.log.info("damai early newslidecaptcha listener attached")
            return detach
        except Exception as exc:  # noqa: BLE001
            self.log.warning("damai early payload listener unavailable: %s", exc)
            return _noop

    async def _crawl_city_keyword(
        self,
        page: Page,
        city: str,
        keyword: str,
        max_pages: int,
        category: str = "",
        subcategory: str = "",
        on_items_discovered: ItemsCallback | None = None,
    ) -> list[RawShowItem]:
        """search.htm 建会话 → searchajax 翻页 → 风控时过验证后从当前页重试。"""
        collected: list[RawShowItem] = []

        # 整城关键词周期内保持 listener，避免出题响应在 solver 挂载前就结束
        detach_early = await self._attach_early_payload_listener(page)
        try:
            return await self._crawl_city_keyword_body(
                page,
                city,
                keyword,
                max_pages,
                collected,
                category,
                subcategory=subcategory,
                on_items_discovered=on_items_discovered,
            )
        finally:
            try:
                await close_listener(detach_early)
            except Exception:  # noqa: BLE001
                pass
            self._early_payloads = []
            self._early_ignored_keys = set()

    async def _crawl_city_keyword_body(
        self,
        page: Page,
        city: str,
        keyword: str,
        max_pages: int,
        collected: list[RawShowItem],
        category: str = "",
        subcategory: str = "",
        on_items_discovered: ItemsCallback | None = None,
    ) -> list[RawShowItem]:
        # 1) 打开搜索页一次，建立 XSRF / 站点 cookie（会顺带打一发 currPage=1）
        entry = self._build_search_url(city, keyword, 1, category, subcategory)
        try:
            await self.goto(page, entry, wait_until="domcontentloaded")
        except RuntimeError as exc:
            raise RuntimeError(
                f"damai search.htm captcha failed city={city} keyword={keyword!r}: {exc}"
            ) from exc
        except PlaywrightError as exc:
            self.log.warning("search.htm goto failed: %s", exc)
            # 风控重定向可能让 Playwright 的导航 promise 失败，但页面 URL 与
            # execution context 已经可用。不要再做一次更容易重复卡住的盲导航；
            # searchajax 自身有 Python 硬超时、context fallback 和验证码抢占。
            if not self._is_search_entry_page(page, entry):
                raise RuntimeError(
                    f"damai search.htm navigation failed city={city} keyword={keyword!r}: "
                    f"{exc}"
                ) from exc
            await self._stop_page_loading(page)
            self.log.warning(
                "damai search navigation promise failed but search context is usable; "
                "continue with bounded searchajax"
            )
        if not self._is_search_entry_page(page, entry):
            raise RuntimeError(
                f"damai search.htm reached unexpected destination city={city} "
                f"keyword={keyword!r}: {page.url}"
            )
        await page.wait_for_timeout(1200)

        captcha_retries = 0
        raw_captcha_retries = getattr(
            self.config.crawl,
            "search_captcha_retries",
            3,
        )
        max_captcha_retries = max(1, int(raw_captcha_retries or 3))
        page_no = 1
        # max_pages<=0：不设硬上限，以大麦 totalPage / 空页为准
        page_cap = max_pages if max_pages and max_pages > 0 else None
        while page_cap is None or page_no <= page_cap:
            fetch_error: _SearchAjaxError | None = None
            try:
                payload = await self._fetch_search_ajax(
                    page,
                    city=city,
                    keyword=keyword,
                    page_no=page_no,
                    category=category,
                    subcategory=subcategory,
                )
            except _SearchAjaxError as exc:
                fetch_error = exc
                payload = None

            # A timeout/non-JSON response can be either a challenge or an ordinary outage.
            # Only consume captcha budget when the page currently contains a challenge.
            if fetch_error is not None:
                try:
                    challenge = await self.captcha.detect(page)
                except Exception as exc:  # noqa: BLE001
                    raise RuntimeError(
                        f"damai could not classify searchajax failure city={city} "
                        f"keyword={keyword!r} page={page_no}: {fetch_error}"
                    ) from exc
                if challenge is None:
                    raise RuntimeError(
                        f"damai searchajax failed city={city} keyword={keyword!r} "
                        f"page={page_no}: {fetch_error}"
                    ) from fetch_error

            if self._is_user_validate(payload) or fetch_error is not None:
                punish = self._punish_url(payload) if isinstance(payload, dict) else None
                self.log.warning(
                    "damai captcha block city=%s kw=%r page=%s fetch_error=%s punish=%s",
                    city,
                    keyword,
                    page_no,
                    fetch_error is not None,
                    (punish or "")[:120],
                )
                if captcha_retries >= max_captcha_retries:
                    raise RuntimeError(
                        f"damai captcha retries exhausted city={city} keyword={keyword!r} "
                        f"page={page_no}"
                    )
                captcha_retries += 1
                if punish:
                    try:
                        await self.goto(page, punish, wait_until="domcontentloaded")
                    except Exception as exc:  # noqa: BLE001
                        # 阿里安全链路偶尔会把 punish 导向淘宝。跨域页绝不能
                        # 进入人工验证；尝试一次干净的 search 入口恢复后重放当前页。
                        host = self._page_host(page)
                        if host == "damai.cn" or host.endswith(".damai.cn"):
                            raise RuntimeError(
                                f"damai captcha navigation/solve failed city={city} "
                                f"keyword={keyword!r} page={page_no}: {exc}"
                            ) from exc
                        try:
                            await self._return_to_search(page, entry)
                        except Exception as recovery_exc:  # noqa: BLE001
                            raise RuntimeError(
                                f"damai captcha left platform and search recovery failed "
                                f"city={city} keyword={keyword!r} page={page_no}: "
                                f"captcha={exc}; recovery={recovery_exc}"
                            ) from recovery_exc
                        self.log.warning(
                            "damai captcha cross-domain navigation recovered city=%s "
                            "kw=%r page=%s",
                            city,
                            keyword,
                            page_no,
                        )
                else:
                    try:
                        cleared = await self._maybe_solve_captcha(page)
                    except Exception as exc:  # noqa: BLE001
                        raise RuntimeError(
                            f"damai captcha solver errored city={city} keyword={keyword!r} "
                            f"page={page_no}: {exc}"
                        ) from exc
                    if not cleared:
                        raise RuntimeError(
                            f"damai captcha solver failed city={city} keyword={keyword!r} "
                            f"page={page_no}"
                        )
                # 过验证后显式回到 search 域，再直接重试当前 page_no。
                # 不能只看 punish 字样，否则淘宝/登录等异常导航会污染后续请求。
                if not self._is_search_entry_page(page, entry):
                    try:
                        await self._return_to_search(page, entry)
                    except Exception as exc:  # noqa: BLE001
                        raise RuntimeError(
                            f"damai failed to return to search page city={city} "
                            f"keyword={keyword!r} page={page_no}: {exc}"
                        ) from exc
                continue

            batch = self._parse_api_payload({"url": SEARCH_AJAX_URL, "data": payload}, city=city)
            if not batch and page_no == 1:
                # 首屏接口空时尝试 DOM
                batch = await self._parse_dom(page, city=city)

            if not batch:
                self.log.info("damai empty page city=%s kw=%r page=%s", city, keyword, page_no)
                break

            collected.extend(batch)
            if on_items_discovered is not None:
                discovered_result = on_items_discovered(batch)
                if inspect.isawaitable(discovered_result):
                    await discovered_result
            total_page = None
            if isinstance(payload, dict):
                pd = payload.get("pageData") or {}
                if isinstance(pd, dict):
                    total_page = pd.get("totalPage") or pd.get("maxPage")
            self.log.info(
                "damai city=%s kw=%r page=%s got=%s totalPage=%s",
                city,
                keyword,
                page_no,
                len(batch),
                total_page,
            )
            captcha_retries = 0
            if total_page is not None and page_no >= int(total_page):
                break
            page_no += 1
            await self._delay()

        return collected

    async def _fetch_search_ajax(
        self,
        page: Page,
        *,
        city: str,
        keyword: str,
        page_no: int,
        category: str = "",
        subcategory: str = "",
        timeout_ms: int = 12000,
    ) -> dict[str, Any] | list[Any]:
        """优先从真实 search 页面内 fetch，失败时回退独立 request context。

        页面内请求会自然携带 Chromium 的真实 UA / client hints / fetch metadata，
        与已经验证成功的线上探针保持一致。独立 request context 仅用于页面上下文
        临时不可用或 CORS/导航异常时的兜底，并继续负责识别 302 punish。
        """
        url = self._build_ajax_url(city, keyword, page_no, category, subcategory)
        referer = self._build_search_url(city, keyword, 1, category, subcategory)
        try:
            return await self._fetch_search_ajax_in_page(
                page,
                url=url,
                timeout_ms=timeout_ms,
            )
        except _SearchAjaxError as page_error:
            self.log.warning(
                "damai page fetch failed page=%s; fallback context request: %s",
                page_no,
                page_error,
            )

        try:
            return await self._fetch_search_ajax_context(
                page,
                url=url,
                referer=referer,
                timeout_ms=timeout_ms,
            )
        except _SearchAjaxError as context_error:
            raise _SearchAjaxError(
                f"page fetch failed; context fallback failed: {context_error}"
            ) from context_error

    async def _fetch_search_ajax_in_page(
        self,
        page: Page,
        *,
        url: str,
        timeout_ms: int,
    ) -> dict[str, Any] | list[Any]:
        started = time.monotonic()
        hard_timeout_s = max(0.25, timeout_ms / 1000.0 + 0.25)
        try:
            payload_won, result = await self._await_operation_or_payload(
                page.evaluate(
                """async ({url, timeoutMs}) => {
                      const ctrl = new AbortController();
                      const timer = setTimeout(() => ctrl.abort(), timeoutMs);
                      try {
                        const response = await fetch(url, {
                          credentials: 'include',
                          cache: 'no-store',
                          signal: ctrl.signal,
                          headers: {
                            'Accept': 'application/json, text/javascript, */*; q=0.01',
                            'X-Requested-With': 'XMLHttpRequest'
                          }
                        });
                        const body = await response.text();
                        let parsed = false;
                        let json = null;
                        try {
                          json = JSON.parse(body);
                          parsed = true;
                        } catch (_) {}
                        return {
                          status: response.status,
                          ok: response.ok,
                          url: response.url,
                          redirected: response.redirected,
                          contentType: response.headers.get('content-type') || '',
                          parsed,
                          json,
                          body: parsed ? '' : body.slice(0, 4000)
                        };
                      } finally {
                        clearTimeout(timer);
                      }
                }""",
                {"url": url, "timeoutMs": timeout_ms},
                ),
                timeout_s=hard_timeout_s,
                retain_on_payload=True,
                retain_on_timeout=True,
            )
            if payload_won:
                self.log.warning(
                    "damai page fetch interrupted by captcha payload elapsed=%.1fs url=%s",
                    time.monotonic() - started,
                    str(page.url or "")[:180],
                )
                return {"ret": ["FAIL_SYS_USER_VALIDATE"], "data": {}}
        except asyncio.TimeoutError as exc:
            raise _SearchAjaxError(
                f"page fetch hard timeout after {hard_timeout_s:.2f}s"
            ) from exc
        except Exception as exc:  # noqa: BLE001
            raise _SearchAjaxError(f"page fetch failed: {str(exc)[:240]}") from exc

        if not isinstance(result, dict):
            raise _SearchAjaxError("page fetch returned invalid envelope")

        response_url = str(result.get("url") or url)
        body = str(result.get("body") or "")
        challenge_url = self._challenge_url_from_response(response_url, {}, body)
        if challenge_url:
            return {
                "ret": ["FAIL_SYS_USER_VALIDATE"],
                "data": {"url": challenge_url},
            }

        raw = result.get("json") if result.get("parsed") else None
        if isinstance(raw, (dict, list)):
            return raw

        status = int(result.get("status") or 0)
        if not bool(result.get("ok")):
            raise _SearchAjaxError(f"page fetch http status={status}")
        content_type = str(result.get("contentType") or "unknown")
        raise _SearchAjaxError(
            f"page fetch non-json response status={status} content-type={content_type[:80]}"
        )

    async def _fetch_search_ajax_context(
        self,
        page: Page,
        *,
        url: str,
        referer: str,
        timeout_ms: int,
    ) -> dict[str, Any] | list[Any]:
        configured_ua = str(getattr(self.config.browser, "user_agent", "") or "").strip()
        user_agent = (configured_ua or DAMAI_DESKTOP_UA).replace("HeadlessChrome", "Chrome")
        response = None
        body_timeout_s = max(0.25, timeout_ms / 1000.0 + 0.5)

        async def dispose_detached_response(response_obj: Any) -> None:
            if response_obj is None:
                return
            try:
                await asyncio.wait_for(response_obj.dispose(), timeout=body_timeout_s)
            except Exception:  # noqa: BLE001
                self.log.debug("detached Damai response dispose failed", exc_info=True)

        try:
            payload_won, response = await self._await_operation_or_payload(
                page.context.request.get(
                    url,
                    timeout=timeout_ms,
                    max_retries=1,
                    max_redirects=0,
                    headers={
                        "accept": "application/json, text/plain, */*",
                        "accept-language": "zh-CN,zh;q=0.9",
                        "referer": referer,
                        "user-agent": user_agent,
                        "x-requested-with": "XMLHttpRequest",
                    },
                ),
                timeout_s=max(0.25, timeout_ms / 1000.0 + 0.5),
                retain_on_payload=True,
                retain_on_timeout=True,
                cleanup=dispose_detached_response,
            )
            if payload_won:
                return {"ret": ["FAIL_SYS_USER_VALIDATE"], "data": {}}
            challenge_url = self._challenge_url_from_response(
                response.url,
                response.headers,
            )
            if challenge_url:
                return {
                    "ret": ["FAIL_SYS_USER_VALIDATE"],
                    "data": {"url": challenge_url},
                }

            text = await asyncio.wait_for(
                response.text(),
                timeout=body_timeout_s,
            )
            raw = self._try_parse_json(text)
            if isinstance(raw, (dict, list)):
                return raw

            challenge_url = self._challenge_url_from_response(
                response.url,
                response.headers,
                text,
            )
            if challenge_url:
                return {
                    "ret": ["FAIL_SYS_USER_VALIDATE"],
                    "data": {"url": challenge_url},
                }
            if not response.ok:
                raise _SearchAjaxError(f"http status={response.status}")
            content_type = str(response.headers.get("content-type") or "unknown")
            raise _SearchAjaxError(
                f"non-json response status={response.status} content-type={content_type[:80]}"
            )
        except _SearchAjaxError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise _SearchAjaxError(f"context request failed: {str(exc)[:240]}") from exc
        finally:
            if response is not None:
                try:
                    await asyncio.wait_for(response.dispose(), timeout=body_timeout_s)
                except asyncio.TimeoutError:
                    self.log.warning(
                        "damai context response dispose timed out after %.2fs url=%s",
                        body_timeout_s,
                        str(getattr(response, "url", "") or "")[:160],
                    )
                except Exception:  # noqa: BLE001
                    pass

    @staticmethod
    def _challenge_url_from_response(
        response_url: str,
        headers: dict[str, str],
        body: str = "",
    ) -> str | None:
        base_url = response_url or SEARCH_AJAX_URL
        candidates = [str(headers.get("location") or ""), response_url]
        if body:
            candidates.extend(re.findall(r"https?://[^\s\"'<>]+", body[:4000], re.I))
        for candidate in candidates:
            if not candidate:
                continue
            resolved = urljoin(base_url, candidate)
            if any(marker in resolved.lower() for marker in _DAMAI_CHALLENGE_URL_MARKERS):
                return resolved
        return None

    async def _maybe_solve_captcha(self, page: Page) -> bool:
        hint = self._consume_early_payload()
        if hint is not None:
            self.log.info(
                "damai solve with early payload image=%sB ques=%sB",
                len(hint.image_data or b""),
                len(hint.ques or b""),
            )
        result = await self.captcha.ensure_cleared(page, payload_hint=hint)
        if result and result.method != "skipped":
            # 求解已结束，队列里的题面全部作废；不清会让下一次取数被残题抢占。
            self._discard_early_payloads()
        if result and result.ok and result.method != "skipped":
            self.log.info("damai captcha solved: %s", result.method)
        await page.wait_for_timeout(500)
        # A blocked API response cannot be cleared merely because no UI was detected.
        return bool(result and result.ok and result.method != "skipped")

    @staticmethod
    def _is_user_validate(payload: Any) -> bool:
        if not isinstance(payload, dict):
            return False
        ret = payload.get("ret")
        if isinstance(ret, list) and any("USER_VALIDATE" in str(x) or "RGV587" in str(x) for x in ret):
            return True
        data = payload.get("data")
        if isinstance(data, dict):
            url = str(data.get("url") or "")
            if "punish" in url or "captcha" in url or "capslide" in url:
                return True
        return False

    @staticmethod
    def _punish_url(payload: Any) -> str | None:
        if not isinstance(payload, dict):
            return None
        data = payload.get("data")
        if isinstance(data, dict):
            url = data.get("url")
            if isinstance(url, str) and url.startswith("http"):
                return url
        return None

    @staticmethod
    def _category_params(category: str) -> tuple[str, str]:
        """大麦分类分两类：ctl=演出类目（演唱会/话剧歌剧…），tn=主题频道（儿童亲子/二次元…）。

        官网首页导航实测：主题频道放 ctl 无效（接口返回空数据），必须走 tn。
        """
        category = (category or "").strip()
        if category in _DAMAI_THEME_CATEGORIES:
            return "", category
        return category, ""

    @classmethod
    def _subcategory_param(cls, category: str, subcategory: str) -> str:
        """子类对应搜索接口 sctl，且只有选中 ctl 类目时才有效。

        线上搜索页行为：子类筛选行数据来自 searchajax 响应的
        factMap.subcategoryname，仅在 params.ctl 非空时填充；「全部」与主题
        频道（tn）没有子类行。这里同样只在 ctl 生效时透传 sctl。
        """
        ctl, _ = cls._category_params(category)
        subcategory = (subcategory or "").strip()
        if not ctl or not subcategory:
            return ""
        return subcategory

    def _build_search_url(
        self,
        city: str,
        keyword: str,
        page_no: int,
        category: str = "",
        subcategory: str = "",
    ) -> str:
        base = self.config.sources.damai.search_url or "https://search.damai.cn/search.htm"
        ctl, tn = self._category_params(category)
        sctl = self._subcategory_param(category, subcategory)
        params: dict[str, str] = {
            "order": "1",
            "cty": city or "",
            "ctl": ctl,
            "currPage": str(page_no),
        }
        if keyword:
            params["keyword"] = keyword
        else:
            # 与线上 MCP 验证一致：空关键词 + order=1 可拉全部分类
            params["keyword"] = ""
        if sctl:
            params["sctl"] = sctl
        if tn:
            params["tn"] = tn
        return f"{base}?{urlencode(params, quote_via=quote)}"

    def _build_ajax_url(
        self,
        city: str,
        keyword: str,
        page_no: int,
        category: str = "",
        subcategory: str = "",
    ) -> str:
        ctl, tn = self._category_params(category)
        sctl = self._subcategory_param(category, subcategory)
        params = {
            "keyword": keyword or "",
            "cty": city or "",
            "ctl": ctl,
            "sctl": sctl,
            "tsg": "0",
            "st": "",
            "et": "",
            "order": "1",
            "pageSize": "30",
            "currPage": str(page_no),
            "tn": tn,
        }
        return f"{SEARCH_AJAX_URL}?{urlencode(params, quote_via=quote)}"

    @staticmethod
    def _try_parse_json(body: str) -> dict[str, Any] | list[Any] | None:
        body = body.strip()
        if not body:
            return None
        # 有时是 JSONP
        if body.startswith("callback") or body.startswith("jsonp"):
            m = re.search(r"\((\{.*\}|\[.*\])\)\s*;?\s*$", body, re.S)
            if m:
                body = m.group(1)
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return None

    def _parse_api_payload(self, payload: dict[str, Any], *, city: str) -> list[RawShowItem]:
        data = payload.get("data")
        records = self._extract_records(data)
        items: list[RawShowItem] = []
        for rec in records:
            # 搜索接口的推荐位/热门位会混入跨城项目（如详情页「为你推荐」的
            # 外地相声社），记录自带城市与请求城市不一致时直接丢弃。
            if not self._city_matches(rec, city):
                self.log.info(
                    "damai skip cross-city item=%s city=%r requested=%r",
                    str(rec.get("projectId") or rec.get("id") or "-"),
                    str(
                        rec.get("cityname")
                        or rec.get("cityName")
                        or rec.get("city")
                        or ""
                    ),
                    city,
                )
                continue
            item = self._record_to_raw(rec, city=city, from_api=True)
            if item:
                items.append(item)
        return items

    @staticmethod
    def _city_matches(rec: dict[str, Any], requested: str) -> bool:
        """记录自带城市与请求城市是否一致；记录无城市信息时不拦截。"""
        record_city = clean_text(
            str(rec.get("cityname") or rec.get("cityName") or rec.get("city") or "")
        )
        if not record_city:
            return True

        def norm(name: str) -> str:
            return name.strip().removesuffix("市").removesuffix("省").strip()

        return norm(record_city) == norm(requested)

    def _extract_records(self, data: Any) -> list[dict[str, Any]]:
        """从各种大麦响应结构里抠出项目列表。"""
        if data is None:
            return []
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]

        if not isinstance(data, dict):
            return []

        # 线上实测：searchajax → pageData.resultData: list[project]
        page_data = data.get("pageData") if isinstance(data.get("pageData"), dict) else {}
        result_data = page_data.get("resultData") if isinstance(page_data, dict) else None
        if isinstance(result_data, list) and result_data and isinstance(result_data[0], dict):
            return result_data  # type: ignore[return-value]
        if isinstance(result_data, dict):
            for key in ("projectInfo", "result", "list", "data"):
                inner = result_data.get(key)
                if isinstance(inner, list) and inner and isinstance(inner[0], dict):
                    return inner  # type: ignore[return-value]

        # 其它常见路径
        candidates = [
            data.get("pageData", {}).get("resultData", {}).get("projectInfo")
            if isinstance(data.get("pageData", {}).get("resultData"), dict)
            else None,
            data.get("data", {}).get("projectInfo") if isinstance(data.get("data"), dict) else None,
            data.get("projectInfo"),
            data.get("result"),
            data.get("data") if isinstance(data.get("data"), list) else None,
        ]
        for c in candidates:
            if isinstance(c, list) and c and isinstance(c[0], dict):
                return c  # type: ignore[return-value]

        # 深度搜索：找含 name/projectName + id 的 dict 列表
        found: list[dict[str, Any]] = []

        def walk(node: Any) -> None:
            if isinstance(node, list) and node and isinstance(node[0], dict):
                sample = node[0]
                keys = set(sample.keys())
                if keys & {"projectid", "projectId", "id", "itemId"} and keys & {
                    "name",
                    "projectName",
                    "title",
                    "nameNoHtml",
                }:
                    found.extend(x for x in node if isinstance(x, dict))
                    return
            if isinstance(node, dict):
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)

        walk(data)
        return found

    def _record_to_raw(
        self,
        rec: dict[str, Any],
        *,
        city: str,
        from_api: bool,
    ) -> RawShowItem | None:
        source_id = str(
            rec.get("projectid")
            or rec.get("projectId")
            or rec.get("id")
            or rec.get("itemId")
            or ""
        )
        title = clean_text(
            str(
                rec.get("nameNoHtml")
                or rec.get("name")
                or rec.get("projectName")
                or rec.get("title")
                or ""
            )
        )
        if not title and not source_id:
            return None

        category_id = str(rec.get("categoryid") or rec.get("categoryId") or "")
        category = clean_text(
            str(
                rec.get("categoryName")
                or rec.get("categoryname")
                or rec.get("category")
                or ""
            )
        )
        if category_id == "51" and any(
            marker in title for marker in _DAMAI_MERCHANDISE_TITLE_MARKERS
        ):
            self.log.info(
                "damai skip merchandise item=%s category=%s title=%s",
                source_id or "-",
                category or "-",
                title,
            )
            return None

        venue = clean_text(str(rec.get("venue") or rec.get("venueName") or rec.get("venue_name") or ""))
        price_raw = clean_text(
            str(rec.get("priceStr") or rec.get("price_str") or rec.get("price") or rec.get("priceLow") or "")
        )
        if price_raw and not price_raw.endswith("元") and re.search(r"\d", price_raw):
            price_raw = f"{price_raw}元"

        status_raw = clean_text(
            str(rec.get("showStatus") or rec.get("showstatus") or rec.get("status") or "")
        )
        start_raw = clean_text(
            str(
                rec.get("showtime")
                or rec.get("showTime")
                or rec.get("actdate")
                or rec.get("showStartTime")
                or ""
            )
        )
        poster = str(rec.get("verticalPic") or rec.get("poster") or rec.get("imgUrl") or rec.get("pic") or "")
        url = str(rec.get("projectLink") or rec.get("url") or "")
        if source_id and not url:
            url = f"https://detail.damai.cn/item.htm?id={source_id}"

        city_name = clean_text(str(rec.get("cityname") or rec.get("cityName") or rec.get("city") or city))

        # 列表 actors 常为「艺人：A、B」或「艺人：某某乐团」
        artists: list[str] = []
        actors_raw = clean_text(str(rec.get("actors") or rec.get("artistName") or ""))
        if actors_raw:
            actors_raw = re.sub(r"^艺人[：:]\s*", "", actors_raw)
            for part in re.split(r"[、,/|]", actors_raw):
                part = clean_text(part)
                if part and part not in artists:
                    artists.append(part)

        return RawShowItem(
            source=SourcePlatform.DAMAI,
            source_id=source_id or self._fallback_id(title, venue, start_raw, url),
            url=url,
            title=title,
            city=city_name,
            venue_name=venue,
            category=category,
            artists=artists,
            poster_url=poster,
            price_raw=price_raw,
            status_raw=status_raw,
            start_time_raw=start_raw,
            raw_payload={"from_api": from_api, "record": rec},
            crawled_at=utc_now(),
        )

    async def _parse_dom(self, page: Page, *, city: str) -> list[RawShowItem]:
        """DOM 回退解析：兼容 search 列表卡片。"""
        items: list[RawShowItem] = []

        # 多种选择器兜底
        selectors = [
            ".items .item",
            ".search__itemlist .item__box",
            "[class*='item'] a[href*='detail.damai.cn']",
            "a[href*='item.htm']",
        ]
        cards = []
        for sel in selectors:
            cards = await page.query_selector_all(sel)
            if cards:
                self.log.debug("damai dom selector hit: %s count=%s", sel, len(cards))
                break

        for card in cards:
            try:
                href = await card.get_attribute("href") or ""
                if not href:
                    link = await card.query_selector("a[href*='item.htm'], a[href*='detail.damai']")
                    href = (await link.get_attribute("href")) if link else ""

                source_id = ""
                m = re.search(r"[?&]id=(\d+)", href or "")
                if m:
                    source_id = m.group(1)

                title_el = await card.query_selector(
                    ".items__txt__title, .item__box__name, h3, .title, [class*='title']"
                )
                title = clean_text(await title_el.inner_text()) if title_el else clean_text(await card.inner_text())
                # 卡片全文过长时截第一行
                if title and "\n" in title:
                    title = title.split("\n", 1)[0].strip()

                venue_el = await card.query_selector(
                    ".items__txt__venue, .item__box__venue, [class*='venue']"
                )
                venue = clean_text(await venue_el.inner_text()) if venue_el else ""

                time_el = await card.query_selector(
                    ".items__txt__time, .item__box__time, [class*='time']"
                )
                start_raw = clean_text(await time_el.inner_text()) if time_el else ""

                price_el = await card.query_selector(
                    ".items__txt__price, .item__box__price, [class*='price']"
                )
                price_raw = clean_text(await price_el.inner_text()) if price_el else ""

                img_el = await card.query_selector("img")
                poster = ""
                if img_el:
                    poster = (await img_el.get_attribute("src")) or (
                        await img_el.get_attribute("data-src")
                    ) or ""

                if not title:
                    continue

                if href and href.startswith("//"):
                    href = "https:" + href
                elif href and href.startswith("/"):
                    href = "https://detail.damai.cn" + href

                items.append(
                    RawShowItem(
                        source=SourcePlatform.DAMAI,
                        source_id=source_id or self._fallback_id(
                            title, venue, start_raw, href or ""
                        ),
                        url=href or "",
                        title=title,
                        city=city,
                        venue_name=venue,
                        poster_url=poster,
                        price_raw=price_raw,
                        start_time_raw=start_raw,
                        raw_payload={"from_api": False},
                        crawled_at=utc_now(),
                    )
                )
            except Exception as exc:  # noqa: BLE001
                self.log.debug("damai card parse error: %s", exc)

        return items

    @staticmethod
    def _fallback_id(title: str, venue: str, start: str, url: str = "") -> str:
        return stable_fallback_source_id(
            source=SourcePlatform.DAMAI.value,
            url=url,
            title=title,
            venue=venue,
            start_time=start,
        )
