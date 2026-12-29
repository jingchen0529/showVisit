"""爱乐汇艺术空间公开购票通页面采集器。

爱乐汇小程序展示的剧目也通过购票通的公开剧院页发布。本适配器只读取该
匿名 HTML 页面和公开票价 POST 接口，不登录、不下单、不锁座。
"""

from __future__ import annotations

import asyncio
import html as html_lib
import json
import math
import re
from collections.abc import AsyncIterator, Sequence
from html.parser import HTMLParser
from typing import Any
from urllib.request import Request, urlopen
from urllib.parse import urlencode, urljoin

import httpx

from app.crawlers.public_http import PublicHttpCrawler, city_key
from app.models import RawShowItem, SourcePlatform
from app.utils.text import clean_text, html_to_text

DEFAULT_BASE = "http://ayhyskj.goupiaotong.cn"
DETAIL_BASE = "https://www.goupiaotong.cn"
VENUE_ID = "1181"


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _clean(value: Any) -> str:
    return clean_text(html_lib.unescape(str(value or "")))


def _city_from_title(title: str) -> str:
    match = re.search(r"[【\[]([^】\]]+)[】\]]", title)
    return city_key(match.group(1)) if match else "北京"


def _price_kind(name: str) -> str:
    if any(word in name for word in ("套票", "家庭票", "双人", "多人")):
        return "package"
    if "学生" in name:
        return "student"
    if any(word in name for word in ("早鸟", "优惠", "特惠", "折")):
        return "promotion"
    return "standard" if name else "unknown"


def _tier(record: dict[str, Any]) -> dict[str, Any]:
    value = _number(record.get("price") if "price" in record else record.get("price-value"))
    suffix = _clean(record.get("suit") if "suit" in record else record.get("remark-value"))
    name = _clean(f"{value:g}元" if value is not None else "")
    if suffix:
        name = f"{name}{suffix}"
    css = str(record.get("price_class") or record.get("class") or "").casefold()
    sold_out = bool(re.search(r"sold|sell.?out|disable|disabled|gray|grey|none", css))
    raw_status = record.get("pricestatus")
    if str(raw_status) in {"0", "false", "False"}:
        sold_out = True
    status = "sold_out" if sold_out else "onsale"
    raw_count = record.get("ticketCount") or record.get("ticket_count")
    if raw_count is None:
        count_match = re.search(r"(\d+)\s*(?:张|人|位)", suffix)
        raw_count = count_match.group(1) if count_match else None
    try:
        ticket_count = int(raw_count) if raw_count is not None and int(raw_count) >= 1 else None
    except (TypeError, ValueError):
        ticket_count = None
    return {
        "sku_id": str(record.get("priceID") or record.get("price-priceID") or ""),
        "name": name,
        "price": value,
        "original_price": None,
        "status": status,
        "salable": status == "onsale",
        "ticket_count": ticket_count,
        "price_kind": _price_kind(suffix or name),
        "raw": _clean(f"{name} {suffix}"),
        "instruction": suffix,
        "source_record": record,
    }


class _ListParser(HTMLParser):
    """Read only the ``upcoming_events`` list and ignore sidebar links."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_list = False
        self.li_depth = 0
        self.current: dict[str, Any] | None = None
        self.rows: list[dict[str, Any]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_map = dict(attrs)
        tag = tag.casefold()
        if tag == "ul" and attrs_map.get("id") == "upcoming_events":
            self.in_list = True
            return
        if not self.in_list:
            return
        if tag == "li":
            if self.current is None:
                self.current = {"title": "", "url": "", "poster": "", "text": []}
                self.li_depth = 1
            else:
                self.li_depth += 1
            return
        if self.current is None:
            return
        if tag == "a":
            href = attrs_map.get("href") or ""
            match = re.search(r"/Product/(\d+)\.shtml", html_lib.unescape(href))
            if match:
                self.current["source_id"] = match.group(1)
                self.current["url"] = urljoin(DETAIL_BASE + "/", href)
                self.current["title"] = _clean(attrs_map.get("title") or "")
        elif tag == "img" and not self.current["poster"]:
            self.current["poster"] = urljoin(self.base_url, attrs_map.get("src") or attrs_map.get("data-src") or "")

    def handle_data(self, data: str) -> None:
        if self.current is not None and self.in_list:
            self.current["text"].append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if tag == "li" and self.current is not None and self.in_list:
            self.li_depth -= 1
            if self.li_depth <= 0:
                row = dict(self.current)
                row["text"] = _clean(" ".join(row["text"]))
                if row.get("source_id"):
                    self.rows.append(row)
                self.current = None
                self.li_depth = 0
        elif tag == "ul" and self.in_list and self.current is None:
            self.in_list = False

    @property
    def base_url(self) -> str:
        return DETAIL_BASE + "/"


def parse_list_page(body: str) -> tuple[list[dict[str, Any]], int]:
    parser = _ListParser()
    parser.feed(body)
    pages = [int(v) for v in re.findall(r"index\.html\?Venueid=\d+&(?:amp;)?page=(\d+)", html_lib.unescape(body))]
    return parser.rows, max(pages or [1])


class _DetailParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.poster = ""
        self.venue = ""
        self.sessions: list[dict[str, str]] = []
        self.tiers: list[dict[str, str]] = []
        self._in_venue_body = False
        self._venue_text: list[str] = []
        self._in_content = False
        self._content_depth = 0
        self.content: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_map = dict(attrs)
        tag = tag.casefold()
        element_id = attrs_map.get("id") or ""
        classes = str(attrs_map.get("class") or "")
        if element_id == "productname":
            self.title = _clean(attrs_map.get("data-value") or "")
        if (
            "background-image" in str(attrs_map.get("style") or "")
            and not self.poster
            and ("bg_cover" in classes or attrs_map.get("title"))
        ):
            match = re.search(r"url\(['\"]?([^'\")]+)", str(attrs_map.get("style") or ""))
            if match:
                self.poster = html_lib.unescape(match.group(1))
        if tag == "div" and "item-header" in classes:
            self._header = []
        if tag == "div" and "item-body" in classes and getattr(self, "_header", []) and "场馆" in _clean("".join(self._header)):
            self._in_venue_body = True
            self._venue_text = []
        if tag == "li":
            date_value = attrs_map.get("date-value")
            if date_value:
                self.sessions.append({"id": str(attrs_map.get("data-id") or ""), "start_time": _clean(date_value), "name": ""})
            price_id = attrs_map.get("price-priceID")
            if price_id:
                self.tiers.append({"priceID": str(price_id), "price": str(attrs_map.get("price-value") or ""), "suit": str(attrs_map.get("remark-value") or ""), "class": str(attrs_map.get("class") or "")})
        if tag == "div" and "item-content" in classes:
            self._in_content = True
            self._content_depth = 1
        elif self._in_content and tag == "div":
            self._content_depth += 1

    def handle_data(self, data: str) -> None:
        if hasattr(self, "_header"):
            self._header.append(data)
        if self._in_venue_body:
            self._venue_text.append(data)
        if self._in_content:
            self.content.append(data)
        if self.sessions and not self.sessions[-1]["name"] and data.strip():
            self.sessions[-1]["name"] = _clean(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if tag == "div" and self._in_venue_body:
            self.venue = _clean(" ".join(self._venue_text))
            self._in_venue_body = False
        if tag == "div" and self._in_content:
            self._content_depth -= 1
            if self._content_depth <= 0:
                self._in_content = False


def parse_detail_page(body: str) -> _DetailParser:
    parser = _DetailParser()
    parser.feed(body)
    # The venue block is simple enough to recover even when malformed HTML closes
    # a div early and the parser missed its item-header relationship.
    if not parser.venue:
        match = re.search(r"场馆</div>\s*<div[^>]*item-body[^>]*>(.*?)</div>", body, re.S | re.I)
        if match:
            parser.venue = html_to_text(match.group(1)).strip()
    return parser


def _read_detail_with_urllib(url: str) -> str:
    """Read the detail page when the origin emits an invalid HTTP header.

    ``www.goupiaotong.cn`` has intermittently returned an extra space before a
    header colon.  httpx rejects that response before exposing the HTML, while
    urllib accepts it.  This helper is isolated so tests can monkeypatch it and
    so the normal MockTransport path remains fully deterministic.
    """
    request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html"})
    with urlopen(request, timeout=30) as response:  # noqa: S310 - fixed public URL
        return response.read().decode(response.headers.get_content_charset() or "utf-8", errors="replace")


def _read_prices_with_urllib(url: str, data: dict[str, str], referer: str) -> dict[str, Any]:
    request = Request(
        url,
        data=urlencode(data).encode(),
        headers={
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/json",
            "Referer": referer,
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    with urlopen(request, timeout=30) as response:  # noqa: S310 - fixed public URL
        body = response.read().decode(response.headers.get_content_charset() or "utf-8", errors="replace")
    payload = json.loads(body)
    if not isinstance(payload, dict):
        raise ValueError("票档接口返回非对象")
    return payload


class AilehuiCrawler(PublicHttpCrawler):
    source = SourcePlatform.AILEHUI
    page_size = 8

    @property
    def base_url(self) -> str:
        source_cfg = getattr(self.config.sources, "ailehui", None)
        value = getattr(source_cfg, "base_url", "") if source_cfg is not None else ""
        return (str(value).strip() or DEFAULT_BASE).rstrip("/")

    async def _get(self, client: httpx.AsyncClient, path: str, **kwargs) -> httpx.Response:
        headers = {"Accept": "text/html,application/json;q=0.9", "Referer": self.base_url + "/"}
        headers.update(kwargs.pop("headers", {}))
        return await self.request(client, "GET", self.base_url + path, headers=headers, **kwargs)

    async def _detail_html(self, client: httpx.AsyncClient, source_id: str) -> tuple[str, str]:
        url = f"{DETAIL_BASE}/Product/{source_id}.shtml"
        try:
            response = await self.request(
                client, "GET", url,
                headers={"Accept": "text/html", "Referer": self.base_url + "/"},
            )
            return response.text, str(response.url)
        except httpx.RemoteProtocolError:
            return await asyncio.to_thread(_read_detail_with_urllib, url), url

    @staticmethod
    def parse_record(record: dict[str, Any]) -> RawShowItem:
        source_id = str(record.get("source_id") or "").strip()
        title = _clean(record.get("title"))
        if not source_id or not title:
            raise ValueError("爱乐汇列表缺少项目编号或标题")
        text = _clean(record.get("text"))
        venue_match = re.search(r"场馆\s*[:：]\s*(.*?)(?:票价|$)", text)
        venue = _clean(venue_match.group(1) if venue_match else "")
        city = _city_from_title(title)
        price_match = re.search(r"票价\s*[:：]?\s*[￥¥]?\s*([0-9]+(?:\.[0-9]+)?)", text)
        price = price_match.group(1) if price_match else ""
        return RawShowItem(
            source=SourcePlatform.AILEHUI,
            source_id=source_id,
            url=str(record.get("url") or f"{DETAIL_BASE}/Product/{source_id}.shtml"),
            title=title,
            city=city,
            venue_name=venue,
            poster_url=str(record.get("poster") or ""),
            price_raw=f"{price}元起" if price else "",
            status_raw="unknown",
            raw_payload={"from_api": False, "record": record, "detail": {"detail_complete": False}},
        )

    async def iter_list(self, client: httpx.AsyncClient, *, cities: Sequence[str], keywords: Sequence[str], max_pages: int, category: str = "") -> AsyncIterator[RawShowItem]:
        if max_pages < 0:
            raise ValueError("max_pages 不能为负数")
        wanted = {city_key(c) for c in cities if c and c.casefold() not in {"all", "全部", "全国"}}
        words = [str(w).strip().casefold() for w in keywords if str(w).strip()]
        page = 1
        total_pages: int | None = None
        seen_pages: set[tuple[str, ...]] = set()
        seen: set[str] = set()
        while not max_pages or page <= max_pages:
            response = await self._get(client, "/index.html", params={"Venueid": VENUE_ID, "page": page})
            records, declared = parse_list_page(response.text)
            total_pages = declared if total_pages is None else max(total_pages, declared)
            fingerprint = tuple(str(row.get("source_id")) for row in records)
            if fingerprint in seen_pages:
                raise RuntimeError("爱乐汇分页重复，拒绝将未完成分页报告为成功")
            seen_pages.add(fingerprint)
            if not records:
                if total_pages and page < total_pages:
                    raise RuntimeError(f"爱乐汇分页异常（第 {page} 页为空但声明共 {total_pages} 页）")
                break
            for record in records:
                item = self.parse_record(record)
                if item.source_id in seen:
                    continue
                if wanted and city_key(item.city) not in wanted:
                    continue
                if words and not any(word in item.title.casefold() for word in words):
                    continue
                if category and item.category != category:
                    continue
                seen.add(item.source_id)
                yield item
            if total_pages is not None and page >= total_pages:
                break
            page += 1

    async def list_project_cities(self, client: httpx.AsyncClient) -> list[tuple[str, str]]:
        names: set[str] = set()
        async for item in self.iter_list(client, cities=[], keywords=[], max_pages=0, category=""):
            if item.city:
                names.add(city_key(item.city))
        return [(name, "") for name in sorted(names)]

    async def enrich(self, client: httpx.AsyncClient, item: RawShowItem) -> RawShowItem:
        detail = item.raw_payload.setdefault("detail", {})
        detail.update(detail_complete=False, ticket_sessions_requested=0, ticket_sessions_fetched=0, ticket_sessions_failed=[])
        body, detail_url = await self._detail_html(client, item.source_id)
        parser = parse_detail_page(body)
        if parser.title:
            item.title = parser.title
        item.poster_url = parser.poster or item.poster_url
        if parser.venue:
            item.venue_name = parser.venue
        description = _clean(" ".join(parser.content)) or html_to_text(body)
        item.raw_payload["source_detail"] = {"title": parser.title, "venue": parser.venue, "html": body}
        detail["description"] = description
        detail["pictures"] = [item.poster_url] if item.poster_url else []
        sessions = parser.sessions
        if not sessions:
            detail["ticket_sessions_failed"].append({"session_id": "", "error": "场次缺失"})
            return item
        item.sessions_raw = []
        detail["ticket_sessions_requested"] = len(sessions)
        all_tiers: list[dict[str, Any]] = []
        for index, row in enumerate(sessions):
            sid = str(row.get("id") or item.source_id).strip()
            start = str(row.get("start_time") or "").strip()
            session = {"id": f"{sid}:{start}", "name": row.get("name") or start, "start_time": start, "end_time": "", "status": "unknown", "ticket_tiers": []}
            item.sessions_raw.append(session)
            failures: list[str] = []
            if not start:
                failures.append("场次时间缺失")
            try:
                price_data = {"productsid": item.source_id, "producttime": start}
                try:
                    price_response = await self.request(
                        client, "POST", DETAIL_BASE + "/Product/getPricList",
                        data=price_data,
                        headers={"Accept": "application/json", "Referer": detail_url},
                    )
                    payload = price_response.json()
                except httpx.RemoteProtocolError:
                    payload = await asyncio.to_thread(
                        _read_prices_with_urllib,
                        DETAIL_BASE + "/Product/getPricList",
                        price_data,
                        detail_url,
                    )
                rows = payload.get("list") if isinstance(payload, dict) and str(payload.get("code")) == "1" else None
                if not isinstance(rows, list):
                    raise RuntimeError("票档接口返回异常")
                tiers = [_tier(r) for r in rows if isinstance(r, dict)]
                if not tiers or any(not tier["sku_id"] or tier["price"] is None for tier in tiers):
                    raise RuntimeError("票档缺少编号或价格")
                session["ticket_tiers"] = tiers
                states = {tier["status"] for tier in tiers}
                session["status"] = "onsale" if "onsale" in states else ("sold_out" if states == {"sold_out"} else "unknown")
                detail["ticket_sessions_fetched"] += 1
                all_tiers.extend(tiers)
            except (httpx.HTTPError, ValueError, TypeError, KeyError, RuntimeError) as exc:
                failures.append(str(exc))
            if failures:
                detail["ticket_sessions_failed"].append({"session_id": sid, "error": "; ".join(failures)})
        if item.sessions_raw:
            statuses = {str(session["status"]) for session in item.sessions_raw}
            item.status_raw = "onsale" if "onsale" in statuses else ("sold_out" if statuses == {"sold_out"} else "unknown")
            starts = [str(session["start_time"]) for session in item.sessions_raw if session.get("start_time")]
            if starts:
                item.start_time_raw = min(starts)
        if all_tiers:
            prices = [float(t["price"]) for t in all_tiers if t.get("price") is not None]
            item.price_raw = f"{min(prices):g}-{max(prices):g}元" if min(prices) != max(prices) else f"{prices[0]:g}元"
        detail["detail_complete"] = bool(item.sessions_raw) and not detail["ticket_sessions_failed"] and detail["ticket_sessions_fetched"] == detail["ticket_sessions_requested"]
        return item
