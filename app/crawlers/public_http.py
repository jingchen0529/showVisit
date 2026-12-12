"""Shared lifecycle for anonymous ticket APIs; adapters own wire formats."""

from __future__ import annotations

import abc
import asyncio
import inspect
import re
import time
from collections.abc import AsyncIterator, Callable, Sequence
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from app.crawlers.base import BaseCrawler, ItemCallback, ItemsCallback
from app.crawlers.showstart.captcha import ShowstartCaptchaSolver
from app.models import RawShowItem
from app.utils.timeparse import parse_chinese_datetime


def city_key(value: str) -> str:
    return re.sub(r"(市|特别行政区)$", "", str(value).strip().replace("中国", ""))


_CITY_CODE_RE = re.compile(r"[1-9][0-9]*")


def parse_public_city_dictionary(
    data: Any,
    *,
    label: str,
    name_field: str,
    id_field: str,
    skip_non_city: Callable[[str, str], bool] | None = None,
) -> tuple[list[tuple[str, str, int]], set[str]]:
    """Validate an upstream city dictionary and detect normalized-name collisions.

    Returns ``(unique_entries, ambiguous_names)`` where each entry is
    ``(normalized_name, city_code, original_index)``. Any normalized name mapped
    to two different codes is excluded from ``unique_entries`` and reported in
    ``ambiguous_names``.
    """
    if not isinstance(data, list) or not data:
        raise ValueError(f"{label}城市列表为空或格式异常")

    candidates: dict[str, tuple[str, int]] = {}
    ambiguous: set[str] = set()
    for index, row in enumerate(data):
        raw_name = row.get(name_field) if isinstance(row, dict) else None
        raw_id = row.get(id_field) if isinstance(row, dict) else None
        name = city_key(raw_name) if isinstance(raw_name, str) else ""
        code = str(raw_id) if type(raw_id) in (int, str) else ""
        if skip_non_city and skip_non_city(name, code):
            continue
        if (
            not name
            or name != city_key(name)
            or not any(c.isalpha() for c in name)
            or name.casefold() in {"all", "全部", "全国"}
            or not _CITY_CODE_RE.fullmatch(code)
        ):
            raise ValueError(f"{label}城市列表第 {index + 1} 项缺少有效名称或编号")
        if name in candidates and candidates[name][0] != code:
            ambiguous.add(name)
        else:
            candidates.setdefault(name, (code, index))

    entries = [
        (name, code, index)
        for name, (code, index) in candidates.items()
        if name not in ambiguous
    ]
    return entries, ambiguous


def discard_reason(item: RawShowItem, *, now: datetime | None = None) -> str:
    """Conservative exclusions: named test products, memberships, expired projects."""
    title = item.title.strip()
    if re.search(r"测试项目|测试商品|请勿购买|测试勿拍|仅供测试", title):
        return "测试商品"
    if re.search(r"会员(?:年费|权益|卡)|(?:金卡|银卡|艺享卡|艺术卡|权益年卡|圆梦卡).*?(?:年费|会员|\d|$)|年费链接", title):
        return "会员卡商品"
    reference = now or datetime.now(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None)
    end = parse_chinese_datetime(item.end_time_raw)
    if end is None and item.sessions_raw:
        dates = [parse_chinese_datetime(str(s.get("end_time") or s.get("start_time") or ""))
                 for s in item.sessions_raw]
        # Do not remove a project whose unknown sessions might still be upcoming.
        if all(d is not None for d in dates):
            end = max(dates)
    if end is not None and end.date() < reference.date():
        return "已过期项目"
    return ""


class PublicHttpCrawler(BaseCrawler):
    requires_browser = False

    def __init__(self, session, config):
        super().__init__(session, config)
        self._last_request = 0.0

    def build_captcha_solver(self):
        return ShowstartCaptchaSolver(self.config)

    @abc.abstractmethod
    def iter_list(self, client: httpx.AsyncClient, *, cities, keywords,
                  max_pages, category) -> AsyncIterator[RawShowItem]:
        raise NotImplementedError

    @abc.abstractmethod
    async def enrich(self, client: httpx.AsyncClient, item: RawShowItem) -> RawShowItem:
        raise NotImplementedError

    async def request(self, client: httpx.AsyncClient, method: str, url: str, **kwargs) -> httpx.Response:
        attempts = self.config.crawl.detail_retry_attempts
        for attempt in range(attempts):
            gap = max(0.0, self.config.crawl.request_delay_seconds)
            remaining = gap - (time.monotonic() - self._last_request)
            if remaining > 0:
                await asyncio.sleep(remaining)
            self._last_request = time.monotonic()
            try:
                response = await client.request(method, url, **kwargs)
                response.raise_for_status()
                return response
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                if (status is not None and status not in {408, 429, 500, 502, 503, 504}) or attempt + 1 >= attempts:
                    raise
                delay = self.config.crawl.detail_retry_delay_seconds
                if status == 429:
                    try:
                        delay = max(delay, min(60, float(exc.response.headers.get("retry-after", delay))))
                    except ValueError:
                        pass
                self.log.warning("请求暂时失败 (%s)，重试 %s/%s", status or "network", attempt + 1, attempts)
                await asyncio.sleep(delay)
        raise RuntimeError("HTTP retry exhausted")

    async def crawl(self, *, cities: Sequence[str], keywords: Sequence[str], max_pages: int,
                    category: str = "", on_item: ItemCallback | None = None,
                    on_items_discovered: ItemsCallback | None = None) -> list[RawShowItem]:
        wanted_cities = {city_key(c) for c in cities if c and c.lower() not in {"all", "全部", "全国"}}
        any_city = not cities or any(c.lower() in {"all", "全部", "全国"} for c in cities)
        words = [w.strip().casefold() for w in keywords if w.strip()]
        output, failures, seen = [], [], set()
        proxy = self.config.browser.proxy or None
        async with httpx.AsyncClient(
            timeout=max(1, self.config.browser.timeout_ms / 1000),
            follow_redirects=True, proxy=proxy,
            headers={"User-Agent": self.config.browser.user_agent or "Mozilla/5.0", "Accept": "application/json,text/html;q=0.9"},
        ) as client:
            # Take the list snapshot before slow detail requests, minimizing
            # offset shifts when the selling catalog changes during a crawl.
            listed = []
            list_error = None
            try:
                async for item in self.iter_list(client, cities=cities, keywords=keywords,
                                                 max_pages=max_pages, category=category):
                    listed.append(item)
            except Exception as exc:
                list_error = exc
            for item in listed:
                if not item.source_id or item.source_id in seen:
                    continue
                seen.add(item.source_id)
                if not any_city and city_key(item.city) not in wanted_cities:
                    continue
                if words and not any(w in item.title.casefold() for w in words):
                    continue
                if category and category not in {item.category, str(item.raw_payload.get("record", {}).get("subcategoryname", "")), str(item.raw_payload.get("record", {}).get("subCategoryName", ""))}:
                    continue
                reason = discard_reason(item)
                if reason:
                    self.log.info("过滤 %s: %s", reason, item.title)
                    continue
                item.raw_payload.setdefault("detail", {})["detail_complete"] = False
                if self.config.crawl.enrich_detail:
                    try:
                        item = await self.enrich(client, item)
                    except Exception as exc:
                        # CancelledError is BaseException: cancellation propagates.
                        detail = item.raw_payload.setdefault("detail", {})
                        detail.update(detail_complete=False, error=str(exc))
                        self.log.warning("详情获取失败 %s: %s", item.source_id, exc)
                reason = discard_reason(item)
                if reason:
                    self.log.info("过滤 %s: %s", reason, item.title)
                    continue
                detail = item.raw_payload["detail"]
                if self.config.crawl.enrich_detail and not detail.get("detail_complete"):
                    reason = detail.get("error") or "部分场次或票档未完成"
                    failures.append(f"{item.source_id}: {reason}")
                # Persist only after the final exclusion decision. A failed detail is
                # still checkpointed, without claiming that it is complete.
                if on_items_discovered:
                    value = on_items_discovered([item])
                    if inspect.isawaitable(value):
                        await value
                await self._emit_item(item, on_item)
                output.append(item)
                self.log.info("已获取 %s 场次=%s 票档=%s", item.title, len(item.sessions_raw),
                              sum(len(s.get("ticket_tiers", [])) for s in item.sessions_raw))
        if list_error is not None and not failures:
            raise list_error
        if failures:
            message = f"{len(failures)} 个项目详情未完整获取；已保留部分结果：" + "; ".join(failures[:5])
            if list_error is not None:
                raise RuntimeError(f"列表遍历失败：{list_error}；{message}") from list_error
            raise RuntimeError(message)
        return output
