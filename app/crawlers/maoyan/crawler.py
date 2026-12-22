"""猫眼演出 crawler 策略。

策略特点：
- 与 show.maoyan.com 前端同源：先打开 SPA（/qqw），再从页面上下文
  fetch my/ianvs/categoryChannel/wonderfulPerformances 列表接口。
  openresty WAF 只放行 SPA origin + 页面 cookie，脚本直连/httpx 会被 403。
- 分页按响应 paging.hasMore 推进；categoryId=0 表示全部分类（null 会报 500）。
- 城市 ID 与旧 m.dianping.com 体系完全不同（如 上海=10、成都=59），
  取自猫眼前端城市配置接口的官方映射表。
- 验证码：crawlers/maoyan/captcha.py（美团 Yoda / 滑块，自动过验证）
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import random
import re
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.parse import quote, urlencode

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from app.browser.captcha.base import CaptchaSolver
from app.core.clock import utc_now
from app.crawlers.base import BaseCrawler, ItemCallback, ItemsCallback
from app.crawlers.maoyan.captcha import MaoyanCaptchaSolver
from app.crawlers.maoyan.detail import (
    build_date_card_url,
    build_detail_url,
    date_card_has_more,
    fetch_maoyan_date_card,
    fetch_maoyan_detail,
    parse_maoyan_date_card,
    parse_maoyan_detail,
)
from app.models import RawShowItem, SourcePlatform
from app.repositories.meta_repo import MetaRepository
from app.repositories.remote_meta_repo import RemoteMetaRepository
from app.services.license_client import get_license_client
from app.utils.identity import stable_fallback_source_id
from app.utils.text import clean_text

logger = logging.getLogger(__name__)

# 城市 ID 来自猫眼前端配置（maoyansh/myshow/ajax/config/...frontEnd.config.cities），
# 与旧 m.dianping.com 接口的体系完全不同（上海=10、成都=59 等）。
_MAOYAN_CITY_IDS = {
    "北京": 1, "上海": 10, "广州": 20, "深圳": 30,
    "杭州": 50, "成都": 59, "武汉": 57, "南京": 55,
    "西安": 42, "重庆": 45, "天津": 40, "苏州": 80,
    "长沙": 70, "青岛": 60, "郑州": 73, "厦门": 62,
    "福州": 44, "合肥": 56, "宁波": 51, "无锡": 52,
    "沈阳": 66, "大连": 65, "济南": 96, "昆明": 114,
    "佛山": 92, "东莞": 91, "珠海": 108, "温州": 112,
    "贵阳": 107, "石家庄": 76, "太原": 101, "哈尔滨": 105,
    "南昌": 83, "南宁": 99, "兰州": 361, "乌鲁木齐": 387,
    "海口": 94, "三亚": 111, "银川": 382, "呼和浩特": 139,
}

# categoryChannel「精彩演出」列表接口（POST JSON）。
# 必须在 show.maoyan.com 页面上下文内调用，uuid 等指纹参数可省略。
_MAOYAN_CHANNEL_API_PATH = "/my/ianvs/categoryChannel/wonderfulPerformances"
_MAOYAN_CHANNEL_PAGE = 20
# 经纬度只影响「附近」类排序参考，不影响按 cityId 过滤；统一给北京中心点。
_MAOYAN_CHANNEL_LNG = "116.4075"
_MAOYAN_CHANNEL_LAT = "39.9040"

_MAOYAN_EMERGENCY_PAGE_LIMIT = 1000

_MAOYAN_CATEGORY_IDS = {
    "演唱会": 1,
    "话剧音乐剧": 4,
    "音乐节": 10,
    "脱口秀": 15,
    "音乐会": 6,
    "戏曲艺术": 3,
    "沉浸剧场": 14,
    "相声": 16,
    "休闲展览": 9,
    "亲子演出": 7,
    "舞蹈芭蕾": 5,
    "Livehouse": 17,
    "电竞赛事": 12,
    "体育赛事": 2,
    "剧本杀": 13,
    "其他": 8,
}

_MAOYAN_CATEGORY_ID_NAMES = {value: name for name, value in _MAOYAN_CATEGORY_IDS.items()}

_MAOYAN_CHANNEL_FETCH_JS = """
async ({ url, body }) => {
    const resp = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        credentials: "include",
    });
    return { status: resp.status, text: await resp.text() };
}
"""


def maoyan_supported_cities() -> list[str]:
    """Return the built-in fallback cities for the legacy sources API."""
    return list(_MAOYAN_CITY_IDS)


def _get_city_id(city: str, extra_ids: Mapping[str, int] | None = None) -> int:
    """将城市名映射为猫眼 cityId。"""
    normalized = clean_text(city)
    city_id = _MAOYAN_CITY_IDS.get(normalized)
    if city_id is None and extra_ids is not None:
        city_id = extra_ids.get(normalized)
    if city_id is None:
        raise ValueError(f"unknown maoyan city: {normalized or city}")
    return city_id


class MaoyanCrawler(BaseCrawler):
    source = SourcePlatform.MAOYAN

    def build_captcha_solver(self) -> CaptchaSolver:
        return MaoyanCaptchaSolver(self.config)

    def _load_extra_city_ids(self) -> dict[str, int]:
        repo = (
            RemoteMetaRepository()
            if get_license_client().is_cloud_enabled()
            else MetaRepository(Path(self.config.storage.db_path))
        )
        ids: dict[str, int] = {}
        for row in repo.cities(self.source.value):
            name = clean_text(row["name"])
            raw_id = str(row["external_id"] or "").strip()
            if name and re.fullmatch(r"[0-9]+", raw_id) and (city_id := int(raw_id)) > 0:
                ids[name] = city_id
        return ids

    async def crawl(
        self,
        *,
        cities: Sequence[str],
        keywords: Sequence[str],
        max_pages: int,
        category: str = "",
        on_item: ItemCallback | None = None,
        on_items_discovered: ItemsCallback | None = None,
    ) -> list[RawShowItem]:
        items: list[RawShowItem] = []
        seen_projects: set[str] = set()
        normalized_keywords: list[str] = []
        for keyword in keywords:
            normalized = clean_text(str(keyword)).casefold()
            if normalized and normalized not in normalized_keywords:
                normalized_keywords.append(normalized)
        city_names = [clean_text(str(city)) for city in cities]
        extra_ids = None
        if any(city not in _MAOYAN_CITY_IDS for city in city_names):
            extra_ids = await asyncio.to_thread(self._load_extra_city_ids)
        city_list = [(city, _get_city_id(city, extra_ids)) for city in city_names]
        page_callback_invoked = False

        async def persist_page(page_items: list[RawShowItem]) -> None:
            nonlocal page_callback_invoked
            page_callback_invoked = True
            fresh_items: list[RawShowItem] = []
            for item in page_items:
                key = item.source_id or item.url
                if key and key in seen_projects:
                    continue
                if key:
                    seen_projects.add(key)
                fresh_items.append(item)
            if on_items_discovered is not None:
                callback_result = on_items_discovered(fresh_items)
                if inspect.isawaitable(callback_result):
                    await callback_result
            if not fresh_items:
                return
            items.extend(fresh_items)
            for item in fresh_items:
                await self._emit_item(item, on_item)

        async with self.session.page() as page:
            await self._ensure_channel_page(page)
            for city, city_id in city_list:
                page_callback_invoked = False
                pages_label = "全部" if max_pages <= 0 else str(max_pages)
                self.log.info(
                    "maoyan crawl city=%s category=%r keywords=%r pages=%s",
                    city,
                    category,
                    normalized_keywords,
                    pages_label,
                )
                page_items = await self._crawl_city_keyword(
                    page,
                    city,
                    "",
                    max_pages,
                    category,
                    city_id=city_id,
                    keywords=normalized_keywords,
                    on_items_discovered=persist_page,
                )
                # Compatibility for test doubles or adapters that return a sequence
                # without invoking the page callback themselves.
                if page_items and not page_callback_invoked:
                    await persist_page(page_items)
                await self._delay()

        self.log.info("maoyan done raw=%s", len(items))
        return items

    async def _crawl_city_keyword(
        self,
        page: Page,
        city: str,
        keyword: str,
        max_pages: int,
        category: str = "",
        *,
        city_id: int | None = None,
        keywords: Sequence[str] | None = None,
        on_items_discovered: ItemsCallback | None = None,
    ) -> list[RawShowItem]:
        collected: list[RawShowItem] = []
        if city_id is None:
            city_id = _get_city_id(city)
        category_id = self._category_id(category)
        self.log.info(
            "maoyan channel crawl: city=%s cityId=%s category=%r categoryId=%s keyword=%r",
            city,
            city_id,
            category,
            category_id,
            keyword,
        )

        normalized_keywords: list[str] = []
        for value in keywords if keywords is not None else [keyword]:
            normalized = clean_text(str(value)).casefold()
            if normalized and normalized not in normalized_keywords:
                normalized_keywords.append(normalized)
        page_no = 1
        seen_ids: set[str] = set()
        seen_page_fingerprints: set[tuple[str, ...]] = set()
        api_url = self._build_channel_url(city_id)

        while max_pages <= 0 or page_no <= max_pages:
            payload = self._build_channel_payload(page_no, category_id)
            self.log.info("maoyan fetching page=%s", page_no)

            try:
                result = await self._fetch_channel(page, api_url, payload)
            except (PlaywrightError, TimeoutError) as exc:
                raise RuntimeError(
                    f"maoyan API error city={city} page={page_no} "
                    f"request failed: {exc}"
                ) from exc

            if result["status"] != 200:
                raise RuntimeError(
                    f"maoyan API error city={city} page={page_no} "
                    f"status={result['status']}"
                )

            data = self._try_parse_json(result["text"])
            if data is None or not isinstance(data, dict):
                raise RuntimeError(
                    f"maoyan API error city={city} page={page_no} invalid JSON"
                )
            if data.get("success") is not True:
                error = data.get("error")
                if not isinstance(error, dict):
                    error = {}
                code = error.get("code")
                message = clean_text(str(error.get("message") or "unknown"))
                raise RuntimeError(
                    f"maoyan API error city={city} page={page_no} "
                    f"business error code={code} message={message}"
                )

            records = self._extract_channel_records(data.get("data"))
            if not records:
                self.log.info("maoyan empty page=%s, stopping", page_no)
                break

            parsed_items: list[RawShowItem] = []
            for rec in records:
                item = self._record_to_raw(rec, city=city, from_api=True)
                if item is not None:
                    parsed_items.append(item)

            fingerprint = tuple(
                item.source_id or item.url for item in parsed_items
            )
            if fingerprint in seen_page_fingerprints:
                raise RuntimeError(
                    f"maoyan repeated page city={city} page={page_no}"
                )
            seen_page_fingerprints.add(fingerprint)

            batch_items: list[RawShowItem] = []
            for item in parsed_items:
                identity = item.source_id or item.url
                if identity in seen_ids:
                    continue
                seen_ids.add(identity)
                title = clean_text(item.title).casefold()
                if normalized_keywords and not any(
                    keyword_filter in title
                    for keyword_filter in normalized_keywords
                ):
                    continue
                batch_items.append(item)

            paging = data.get("paging")
            has_more = (
                "?"
                if not isinstance(paging, dict)
                else "true" if paging.get("hasMore") is True else "false"
            )
            self.log.info(
                "maoyan page=%s city=%s category=%s records=%s new_items=%s has_more=%s",
                page_no,
                city,
                category or "全部",
                len(records),
                len(batch_items),
                has_more,
            )
            if batch_items and self._should_enrich_detail():
                await self._enrich_details(page, city_id, batch_items)
            collected.extend(batch_items)
            if on_items_discovered is not None:
                callback_result = on_items_discovered(batch_items)
                if inspect.isawaitable(callback_result):
                    await callback_result

            if isinstance(paging, dict) and paging.get("hasMore") is False:
                self.log.info("maoyan last page=%s reached, stopping", page_no)
                break

            if max_pages <= 0 and page_no >= _MAOYAN_EMERGENCY_PAGE_LIMIT:
                raise RuntimeError(
                    f"maoyan emergency page limit city={city} "
                    f"page={page_no} limit={_MAOYAN_EMERGENCY_PAGE_LIMIT}"
                )
            page_no += 1
            await self._delay()

        self.log.info("maoyan crawl finished: city=%s total_items=%s", city, len(collected))
        return collected

    @staticmethod
    def _category_id(category: str) -> int:
        if not category:
            return 0
        try:
            return _MAOYAN_CATEGORY_IDS[category]
        except KeyError as exc:
            raise ValueError(f"unknown maoyan category: {category}") from exc

    def _build_channel_url(self, city_id: int) -> str:
        base = self.config.sources.maoyan.base_url or "https://show.maoyan.com"
        return (
            f"{base}{_MAOYAN_CHANNEL_API_PATH}"
            "?optimus_risk_level=71&optimus_code=10"
            f"&clientPlatform=3&sellChannel=13&cityId={city_id}"
            f"&lng={_MAOYAN_CHANNEL_LNG}&lat={_MAOYAN_CHANNEL_LAT}"
            "&yodaReady=h5&csecplatform=4&csecversion=4.3.0"
        )

    @staticmethod
    def _build_channel_payload(page_no: int, category_id: int = 0) -> dict[str, Any]:
        # categoryId=0 表示全部分类；传 null 会被网关判 500
        return {
            "pageNo": page_no,
            "pageSize": _MAOYAN_CHANNEL_PAGE,
            "categoryId": category_id,
            "sortType": 2,
            "startTime": None,
            "endTime": None,
            "currentCity": True,
            "celebrityFilterIdList": None,
            "quickFilterIdList": [],
        }

    async def _ensure_channel_page(self, page: Page) -> None:
        """打开猫眼 SPA，让后续页内 fetch 拿到 show.maoyan.com origin 与 cookie。

        WAF 只放行同源页面上下文请求，脚本直连必 403。
        """
        base = self.config.sources.maoyan.base_url or "https://show.maoyan.com"
        entry = f"{base}/qqw"
        try:
            await page.goto(entry, wait_until="domcontentloaded", timeout=30_000)
        except (PlaywrightError, TimeoutError) as exc:
            raise RuntimeError(f"maoyan SPA 加载失败: {entry}: {exc}") from exc

    async def _fetch_channel(
        self,
        page: Page,
        url: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        raw = await page.evaluate(_MAOYAN_CHANNEL_FETCH_JS, {"url": url, "body": payload})
        if not isinstance(raw, dict) or raw.get("status") is None or raw.get("text") is None:
            raise PlaywrightError(f"maoyan channel fetch returned {raw!r}")
        return {"status": int(raw["status"]), "text": str(raw["text"])}

    def _should_enrich_detail(self) -> bool:
        crawl = self.config.crawl
        return bool(getattr(crawl, "enrich_detail", True))

    async def _enrich_details(
        self,
        page: Page,
        city_id: int,
        items: list[RawShowItem],
    ) -> None:
        for item in items:
            url = build_detail_url(
                self.config.sources.maoyan.base_url, item.source_id, city_id
            )
            try:
                result = await self._fetch_detail(page, url)
                status_code = result.get("status")
                text = str(result.get("text") or "")
                data = self._try_parse_json(text) if text else None
                err_dict = {}
                if isinstance(data, dict):
                    err_dict = (
                        data.get("error")
                        if isinstance(data.get("error"), dict)
                        else data
                    )
                err_code = err_dict.get("code") if isinstance(err_dict, dict) else None
                err_msg = str(err_dict.get("message") or "") if isinstance(err_dict, dict) else ""

                if (
                    "前方拥堵" in text
                    or "前方拥堵" in err_msg
                    or err_code == 500
                    or status_code == 500
                ):
                    self.log.warning(
                        "maoyan detail congested id=%s: 猫眼方提示前方拥堵 请稍后重试",
                        item.source_id,
                    )
                elif status_code != 200:
                    raise RuntimeError(f"status={status_code}")
                elif not isinstance(data, dict) or data.get("success") is not True:
                    raise RuntimeError(
                        f"code={err_code} message={err_msg}"
                    )
                else:
                    blob = parse_maoyan_detail(data.get("data"))
                    if blob.get("detail_complete"):
                        self._apply_detail(item, blob)
                        self.log.info(
                            "maoyan detail id=%s status=%s price=%s",
                            item.source_id,
                            item.status_raw,
                            item.price_raw,
                        )
                    else:
                        self.log.info("maoyan detail id=%s empty payload", item.source_id)
            except (PlaywrightError, TimeoutError, RuntimeError) as exc:
                exc_str = str(exc)
                if (
                    "前方拥堵" in exc_str
                    or "code=500" in exc_str
                    or "status=500" in exc_str
                ):
                    self.log.warning(
                        "maoyan detail congested id=%s: 猫眼方提示前方拥堵 请稍后重试",
                        item.source_id,
                    )
                else:
                    self.log.warning(
                        "maoyan detail failed id=%s error=%s", item.source_id, exc
                    )
            # dateCard 只需 projectId，与详情独立：详情失败也尝试补场次。
            await self._enrich_date_card(page, city_id, item)
            delay = getattr(self.config.crawl, "detail_delay_seconds", 1.5)
            if delay > 0:
                min_s = float(
                    getattr(self.config.crawl, "maoyan_detail_delay_min", 5.0) or 5.0
                )
                max_s = float(
                    getattr(self.config.crawl, "maoyan_detail_delay_max", 10.0) or 10.0
                )
                if min_s > max_s:
                    min_s, max_s = max_s, min_s
                await asyncio.sleep(random.uniform(min_s, max_s))

    @staticmethod
    def _apply_detail(item: RawShowItem, blob: dict[str, Any]) -> None:
        status_text = str(blob.get("status_raw") or "")
        if status_text:
            item.status_raw = status_text
        if not item.price_raw and blob.get("price_raw"):
            item.price_raw = str(blob["price_raw"])
        address = clean_text(str(blob.get("address") or ""))
        if address and not item.venue_address:
            item.venue_address = address
        for name in blob.get("celebrities") or []:
            if name and name not in item.artists:
                item.artists.append(name)
        item.raw_payload["detail"] = blob

    async def _enrich_date_card(
        self, page: Page, city_id: int, item: RawShowItem
    ) -> None:
        """dateCard 补多场次具体演出时间（POST，projectId 在请求体）。

        单场次项目返回 data=null，此时回退到详情/列表档期逻辑；任何失败
        只告警不抛，保持原有单条记录行为。场次数据与详情独立，详情失败
        也会调用，因为 dateCard 只依赖 projectId。
        """
        try:
            url = build_date_card_url(
                self.config.sources.maoyan.base_url, city_id
            )
            result = await self._fetch_date_card(page, url, item.source_id)
            text = str(result.get("text") or "")
            data = self._try_parse_json(text) if text else None
            message = str(data.get("message") or "") if isinstance(data, dict) else ""
            if "前方拥堵" in text or "前方拥堵" in message:
                self.log.warning(
                    "maoyan dateCard congested id=%s: 猫眼方提示前方拥堵 请稍后重试",
                    item.source_id,
                )
                return
            if not isinstance(data, dict) or data.get("success") is not True:
                self.log.warning(
                    "maoyan dateCard failed id=%s status=%s message=%s",
                    item.source_id,
                    result.get("status"),
                    message,
                )
                return
            payload = data.get("data")
            if payload is None:
                # 单场次项目：data=null，没有多场次可补。
                self.log.info(
                    "maoyan dateCard id=%s single session (data=null)", item.source_id
                )
                return
            sessions = parse_maoyan_date_card(payload)
            if date_card_has_more(payload):
                self.log.warning(
                    "maoyan dateCard id=%s hasMore=true 可能仍有未返回的场次日期",
                    item.source_id,
                )
            if sessions:
                item.sessions_raw = sessions
                self.log.info(
                    "maoyan dateCard id=%s sessions=%d first=%s",
                    item.source_id,
                    len(sessions),
                    sessions[0].get("start_time"),
                )
            else:
                self.log.info(
                    "maoyan dateCard id=%s no cardInfo", item.source_id
                )
        except Exception as exc:  # noqa: BLE001
            self.log.warning(
                "maoyan dateCard failed id=%s error=%s", item.source_id, exc
            )

    async def _fetch_detail(self, page: Page, url: str) -> dict[str, Any]:
        return await fetch_maoyan_detail(page, url)

    async def _fetch_date_card(
        self, page: Page, url: str, project_id: str
    ) -> dict[str, Any]:
        return await fetch_maoyan_date_card(page, url, project_id)

    def _build_list_url(self, city: str, keyword: str, page_no: int) -> str:
        """构造猫眼演出列表 / 搜索 URL。

        猫眼前端路由多变，这里用几套常见形态；页面加载后靠 XHR + DOM 兜底。
        """
        base = self.config.sources.maoyan.base_url or "https://show.maoyan.com"
        if keyword:
            # 搜索页
            q = urlencode({"keyword": keyword, "cityName": city}, quote_via=quote)
            return f"{base}/qqw#/search?{q}"
        # 列表页 - 支持多个入口（qqw 可能已调整）
        list_url = self.config.sources.maoyan.list_url or f"{base}/qqw#/list"
        # 备选入口
        if "qqw#/list" in list_url:
            list_url = f"{base}/qqw#/list"
        elif "list" not in list_url.lower():
            list_url = f"{base}/qqw#/list"

        q = urlencode({"cityName": city, "pageNo": page_no}, quote_via=quote)
        sep = "&" if "?" in list_url or "#" in list_url else "?"
        # hash 路由参数拼在 hash 后
        if "#/" in list_url:
            if "?" in list_url.split("#", 1)[-1]:
                return f"{list_url}&cityName={quote(city)}&pageNo={page_no}"
            return f"{list_url}?cityName={quote(city)}&pageNo={page_no}"
        return f"{list_url}{sep}{q}"

    async def _try_load_more(self, page: Page) -> None:
        selectors = [
            "text=加载更多",
            "text=查看更多",
            ".load-more",
            "[class*='loadMore']",
            "[class*='load-more']",
        ]
        for sel in selectors:
            try:
                el = page.locator(sel).first
                if await el.count() and await el.is_visible():
                    await el.click()
                    await page.wait_for_timeout(1500)
                    return
            except Exception:  # noqa: BLE001
                continue

    @staticmethod
    def _try_parse_json(body: str) -> dict[str, Any] | list[Any] | None:
        body = body.strip()
        if not body:
            return None
        if body.startswith("callback") or "({" in body[:20]:
            m = re.search(r"\((\{.*\}|\[.*\])\)\s*;?\s*$", body, re.S)
            if m:
                body = m.group(1)
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return None

    @staticmethod
    def _extract_channel_records(data: Any) -> list[dict[str, Any]]:
        """categoryChannel data 形如 [{itemType: 1, itemInfo: {projectInfo}}]。

        itemType=2 是榜单楼层（itemInfo 里只有 rankInfo），跳过。
        """
        if not isinstance(data, list):
            return []
        records: list[dict[str, Any]] = []
        for entry in data:
            if not isinstance(entry, dict):
                continue
            info = entry.get("itemInfo")
            if not isinstance(info, dict):
                continue
            project = info.get("projectInfo")
            if isinstance(project, dict):
                records.append(project)
        return records

    @staticmethod
    def _channel_price_raw(rec: dict[str, Any]) -> str:
        price_info = rec.get("priceInfo")
        if isinstance(price_info, dict):
            min_price = price_info.get("minPrice")
            max_price = price_info.get("maxPrice")
            if min_price is not None and max_price is not None:
                return f"{clean_text(str(min_price))}-{clean_text(str(max_price))}"
            if min_price is not None or max_price is not None:
                return clean_text(str(min_price if min_price is not None else max_price))
            return clean_text(str(price_info.get("priceDisplayText") or ""))
        return clean_text(
            str(
                rec.get("priceRange")
                or rec.get("price")
                or rec.get("minPrice")
                or rec.get("lowestPrice")
                or ""
            )
        )

    def _record_to_raw(
        self,
        rec: dict[str, Any],
        *,
        city: str,
        from_api: bool,
    ) -> RawShowItem | None:
        source_id = str(
            rec.get("performanceId")
            or rec.get("projectId")
            or rec.get("showId")
            or rec.get("id")
            or rec.get("itemId")
            or ""
        )
        title = clean_text(
            str(
                rec.get("performanceName")
                or rec.get("projectName")
                or rec.get("showName")
                or rec.get("name")
                or rec.get("title")
                or ""
            )
        )
        if not title and not source_id:
            return None
        artists: list[str] = []
        celebrities = rec.get("celebrityList")
        if isinstance(celebrities, list):
            for value in celebrities:
                name = clean_text(str(value))
                if name and name not in artists:
                    artists.append(name)

        venue = clean_text(
            str(
                rec.get("shopName")
                or rec.get("venueName")
                or rec.get("venue")
                or rec.get("address")
                or ""
            )
        )
        city_name = clean_text(
            str(rec.get("cityName") or rec.get("city") or rec.get("city_name") or city)
        )
        price_raw = self._channel_price_raw(rec)
        if isinstance(rec.get("minPrice"), (int, float)) and not price_raw:
            max_p = rec.get("maxPrice")
            if max_p is not None:
                price_raw = f"{rec['minPrice']}-{max_p}"
            else:
                price_raw = str(rec["minPrice"])

        status_raw = clean_text(str(rec.get("saleStatus") or rec.get("status") or rec.get("ticketStatus") or ""))
        start_raw = clean_text(
            str(
                rec.get("showTime")
                or rec.get("startTime")
                or rec.get("showTimeRange")
                or rec.get("performanceTime")
                or ""
            )
        )
        category = clean_text(
            str(
                rec.get("categoryName")
                or rec.get("cornerDisplayName")
                or rec.get("category")
                or rec.get("typeName")
                or ""
            )
        )
        if not category:
            echo_category_id = rec.get("categoryId")
            if isinstance(echo_category_id, (int, str)):
                try:
                    category = _MAOYAN_CATEGORY_ID_NAMES.get(int(echo_category_id), "")
                except (TypeError, ValueError):
                    category = ""
        poster = str(
            rec.get("posterUrl")
            or rec.get("poster")
            or rec.get("imgUrl")
            or rec.get("pic")
            or rec.get("cover")
            or ""
        )
        url = str(
            rec.get("jumpDetailUrl") or rec.get("detailUrl") or rec.get("url") or rec.get("link") or ""
        )
        if source_id and not url:
            url = f"https://show.maoyan.com/qqw#/detail/{source_id}"

        return RawShowItem(
            source=SourcePlatform.MAOYAN,
            source_id=source_id or self._fallback_id(title, venue, start_raw, url),
            url=url,
            title=title,
            artists=artists,
            city=city_name,
            venue_name=venue,
            category=category,
            poster_url=poster,
            price_raw=price_raw,
            status_raw=status_raw,
            start_time_raw=start_raw,
            raw_payload={"from_api": from_api, "record": rec},
            crawled_at=utc_now(),
        )

    async def _parse_dom(self, page: Page, *, city: str) -> list[RawShowItem]:
        items: list[RawShowItem] = []
        selectors = [
            ".show-list .show-item",
            ".list-item",
            "[class*='show-item']",
            "[class*='project-item']",
            "[class*='performance-item']",
            "[class*='item']",
            "a[href*='detail']",
            ".performance",
            ".item",
            "[data-item-id]",
            "[data-show-id]",
            "[data-project-id]",
            ".title",
            ".name",
            ".venue",
            ".price",
            ".time",
            ".date",
            "a[href*='/detail/']",
            ".show-item",
            ".performance-item",
        ]
        cards = []
        for sel in selectors:
            cards = await page.query_selector_all(sel)
            if len(cards) >= 1:
                self.log.debug("maoyan dom selector hit: %s count=%s", sel, len(cards))
                break

        for card in cards:
            try:
                href = await card.get_attribute("href") or ""
                if not href:
                    link = await card.query_selector("a[href]")
                    href = (await link.get_attribute("href")) if link else ""

                source_id = ""
                for pattern in (r"detail[/=](\d+)", r"[?&]id=(\d+)", r"/(\d{5,})", r"itemId=(\d+)", r"showId=(\d+)", r"projectId=(\d+)"):
                    m = re.search(pattern, href or "")
                    if m:
                        source_id = m.group(1)
                        break

                title_el = await card.query_selector(
                    ".title, .name, [class*='title'], [class*='name'], h3, h2, .item-title"
                )
                title = clean_text(await title_el.inner_text()) if title_el else ""
                if not title:
                    full = clean_text(await card.inner_text())
                    title = full.split("\n", 1)[0] if full else ""

                venue_el = await card.query_selector(
                    ".venue, .address, [class*='venue'], [class*='address'], [class*='shop'], .location"
                )
                venue = clean_text(await venue_el.inner_text()) if venue_el else ""

                time_el = await card.query_selector(".time, [class*='time'], [class*='date'], .schedule")
                start_raw = clean_text(await time_el.inner_text()) if time_el else ""

                price_el = await card.query_selector(".price, [class*='price'], .price-range")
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
                    href = "https://show.maoyan.com" + href
                elif href and href.startswith("#"):
                    href = "https://show.maoyan.com/qqw" + href

                items.append(
                    RawShowItem(
                        source=SourcePlatform.MAOYAN,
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
                self.log.debug("maoyan card parse error: %s", exc)

        if items:
            self.log.info("maoyan dom parse success: %s items found", len(items))
        return items

    @staticmethod
    def _fallback_id(title: str, venue: str, start: str, url: str = "") -> str:
        return stable_fallback_source_id(
            source=SourcePlatform.MAOYAN.value,
            url=url,
            title=title,
            venue=venue,
            start_time=start,
        )
