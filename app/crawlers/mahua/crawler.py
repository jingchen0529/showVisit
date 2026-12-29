"""开心麻花公开 H5 票务入口的匿名采集器。

微信小程序使用的 mmtls 通道不可直接作为采集协议。官方 H5 入口公开返回城市、
剧目、场次和票档数据，本适配器只读取这些公开 GET 接口，不登录、不下单、不锁座。
"""

from __future__ import annotations

import math
import re
from datetime import datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import httpx

from app.crawlers.public_http import PublicHttpCrawler, city_key
from app.models import RawShowItem, SourcePlatform
from app.utils.text import html_to_text
from app.utils.timeparse import parse_chinese_datetime

DEFAULT_BASE = "http://h5.kaixinguopiao.com"
_BEIJING = ZoneInfo("Asia/Shanghai")


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) and result >= 0 else None


def _time(value: Any) -> str:
    number = _number(value)
    if number is None:
        return ""
    if number > 10_000_000_000:
        number /= 1000
    try:
        parsed = datetime.fromtimestamp(number, _BEIJING)
    except (OverflowError, OSError, ValueError):
        return ""
    if not 2000 <= parsed.year <= datetime.now(_BEIJING).year + 10:
        return ""
    return parsed.strftime("%Y-%m-%d %H:%M:%S")


class _CityParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[tuple[str, str]] = []
        self._current: tuple[str, str] | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "div":
            return
        values = dict(attrs)
        if values.get("name") != "choose_city" or not values.get("id"):
            return
        self._current = (str(values["id"]), "")
        self._text = []

    def handle_data(self, data: str) -> None:
        if self._current is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "div" or self._current is None:
            return
        city_id, _ = self._current
        name = city_key("".join(self._text))
        if name:
            self.rows.append((name, city_id))
        self._current = None
        self._text = []


class _SessionParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[tuple[str, str]] = []
        self._current: tuple[str, list[str]] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "li":
            return
        values = dict(attrs)
        if values.get("ischeckedtime") != "true" or not values.get("drama_id"):
            return
        self._current = (str(values["drama_id"]), [])

    def handle_data(self, data: str) -> None:
        if self._current is not None:
            self._current[1].append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "li" or self._current is None:
            return
        drama_id, text = self._current
        label = " ".join("".join(text).split())
        if label:
            self.rows.append((drama_id, label))
        self._current = None


class _Images(HTMLParser):
    def __init__(self, base: str) -> None:
        super().__init__()
        self.base = base
        self.urls: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "img":
            return
        src = dict(attrs).get("src") or dict(attrs).get("data-src") or ""
        url = urljoin(self.base, src)
        if url.startswith(("http://", "https://")) and url not in self.urls:
            self.urls.append(url)


def parse_city_rows(html: str) -> list[tuple[str, str]]:
    parser = _CityParser()
    parser.feed(html)
    unique: dict[str, str] = {}
    for name, city_id in parser.rows:
        unique.setdefault(name, city_id)
    return list(unique.items())


def parse_session_rows(html: str) -> list[tuple[str, str]]:
    parser = _SessionParser()
    parser.feed(html)
    return list(dict.fromkeys(parser.rows))


class MahuaCrawler(PublicHttpCrawler):
    source = SourcePlatform.MAHUA

    def __init__(self, session, config):
        super().__init__(session, config)
        self._city_rows: list[tuple[str, str]] | None = None

    @property
    def base_url(self) -> str:
        configured = self.config.sources.mahua.base_url.strip()
        return (configured or DEFAULT_BASE).rstrip("/")

    async def _get(self, client: httpx.AsyncClient, path: str, **kwargs) -> httpx.Response:
        headers = {
            "Accept": "application/json, text/html;q=0.9",
            "Referer": self.base_url + "/home",
        }
        headers.update(kwargs.pop("headers", {}))
        return await self.request(client, "GET", self.base_url + path, headers=headers, **kwargs)

    async def _load_city_rows(self, client: httpx.AsyncClient) -> list[tuple[str, str]]:
        if self._city_rows is None:
            response = await self._get(client, "/home")
            self._city_rows = parse_city_rows(response.text)
            if not self._city_rows:
                raise RuntimeError("开心麻花城市列表为空")
        return self._city_rows

    async def list_project_cities(self, client: httpx.AsyncClient) -> list[tuple[str, str]]:
        return await self._load_city_rows(client)

    @staticmethod
    def _snapshot(record: dict[str, Any]) -> dict[str, Any]:
        # Keep public display fields only. The upstream record also contains an
        # unrelated producer phone field, which is deliberately not persisted.
        keys = (
            "id", "abb_id", "cycle", "city_id", "sub_title", "f_title", "short_name",
            "brief", "theater_name", "theater_id", "lowest_price", "highest_price",
            "start_time", "end_time", "status", "poster_pic", "mobile_list_pic",
        )
        return {key: record.get(key) for key in keys if key in record}

    def parse_record(self, record: dict[str, Any], *, city: str) -> RawShowItem:
        required = (record.get("abb_id"), record.get("cycle"), record.get("city_id"))
        if any(value in (None, "") for value in required):
            raise ValueError("开心麻花列表缺少 abb_id/cycle/city_id")
        title = str(record.get("f_title") or record.get("sub_title") or record.get("short_name") or "").strip()
        if not title:
            raise ValueError("开心麻花列表缺少剧目名称")
        city_name = city_key(city or str(record.get("city_name") or ""))
        source_id = f"{record['city_id']}:{record['cycle']}:{record['abb_id']}"
        lower = _number(record.get("lowest_price"))
        upper = _number(record.get("highest_price"))
        price_raw = ""
        if lower is not None:
            price_raw = f"{lower:g}"
            if upper is not None and upper != lower:
                price_raw += f"-{upper:g}"
            price_raw += "元"
        status = "onsale" if str(record.get("status")) == "1" else "unknown"
        url = (
            f"{self.base_url}/drama/drama_cycle_detail/"
            f"{record['cycle']}_{record['city_id']}_{record['abb_id']}.html?act=2"
        )
        return RawShowItem(
            source=self.source,
            source_id=source_id,
            url=url,
            title=title,
            city=city_name,
            venue_name=str(record.get("theater_name") or ""),
            category=str(record.get("category_name") or ""),
            poster_url=urljoin(self.base_url + "/", str(record.get("poster_pic") or "")),
            price_raw=price_raw,
            status_raw=status,
            start_time_raw=_time(record.get("start_time")),
            end_time_raw=_time(record.get("end_time")),
            raw_payload={"from_api": True, "record": self._snapshot(record), "detail": {"detail_complete": False}},
        )

    async def iter_list(self, client, *, cities, keywords, max_pages, category):
        if max_pages < 0:
            raise ValueError("max_pages 不能为负数")
        city_rows = await self._load_city_rows(client)
        requested = [city_key(city) for city in cities if city]
        all_cities = not requested or any(city.casefold() in {"all", "全部", "全国"} for city in requested)
        city_map = dict(city_rows)
        if all_cities:
            scopes = city_rows
        else:
            unknown = [city for city in dict.fromkeys(requested) if city not in city_map]
            if unknown:
                raise ValueError("开心麻花不支持城市: " + ", ".join(unknown))
            scopes = [(city, city_map[city]) for city in dict.fromkeys(requested)]

        words = [str(word).strip().casefold() for word in keywords if str(word).strip()]
        seen: set[str] = set()
        for city, city_id in scopes:
            response = await self._get(client, "/search/search_drama_list", params={"city_id": city_id})
            payload = response.json()
            if not isinstance(payload, dict) or str(payload.get("status")) not in {"200", "202"}:
                raise RuntimeError(f"开心麻花列表接口返回异常: {str(payload)[:200]}")
            rows = payload.get("data") or []
            if isinstance(rows, dict):
                rows = list(rows.values())
            if not isinstance(rows, list):
                raise RuntimeError("开心麻花列表 data 不是数组")
            for record in rows:
                if not isinstance(record, dict):
                    raise RuntimeError("开心麻花列表含无效项目")
                item = self.parse_record(record, city=city)
                if item.source_id in seen:
                    continue
                if words and not any(word in item.title.casefold() for word in words):
                    continue
                if category and item.category != category:
                    continue
                seen.add(item.source_id)
                yield item

    @staticmethod
    def _tier(grade: dict[str, Any], tickets: list[dict[str, Any]]) -> dict[str, Any]:
        code = str(grade.get("grade") or "")
        price = _number(grade.get("price"))
        matching = [ticket for ticket in tickets if str(ticket.get("grade") or "") == code]
        available = sum(1 for ticket in matching if str(ticket.get("ticket_status")) == "0")
        if available:
            status = "onsale"
        elif matching:
            status = "sold_out"
        else:
            status = "onsale" if str(grade.get("status")) == "1" else "unknown"
        name = f"{price:g}元" if price is not None else (code or "票档")
        return {
            "sku_id": code,
            "name": name,
            "price": price,
            "original_price": price,
            "status": status,
            "salable": status == "onsale",
            "ticket_count": 1,
            "price_kind": "standard",
            "raw": f"{code} {name}".strip(),
            "instruction": "",
            "source_record": {"grade": code, "price": price, "grade_status": grade.get("status"), "available_count": available},
        }

    async def enrich(self, client, item: RawShowItem) -> RawShowItem:
        detail = item.raw_payload.setdefault("detail", {})
        detail.update(
            description="", pictures=[], ticket_sessions_requested=0,
            ticket_sessions_fetched=0, ticket_sessions_failed=[], detail_complete=False,
        )
        response = await self._get(client, item.url.removeprefix(self.base_url))
        page = response.text
        sessions = parse_session_rows(page)
        if not sessions:
            detail["ticket_sessions_failed"].append({"session_id": "", "error": "session list missing"})
        images = _Images(self.base_url + "/")
        mobile_detail = re.search(r"<div[^>]*class=['\"]ab_mobile_detail['\"][^>]*>(.*?)</div>", page, re.I | re.S)
        description_html = mobile_detail.group(1) if mobile_detail else ""
        images.feed(description_html)
        detail.update(description=html_to_text(description_html), pictures=images.urls)
        theater = re.search(r"<div[^>]*class=['\"]ab_theater['\"][^>]*>.*?<p>.*?</p>.*?</div>", page, re.I | re.S)
        if theater:
            venue = html_to_text(theater.group(0))
            venue = re.sub(r"^北京\s*", "", venue).strip()
            if venue:
                item.venue_name = venue

        item.sessions_raw = []
        detail["ticket_sessions_requested"] = len(sessions)
        for session_id, label in sessions:
            start_time = parse_chinese_datetime(label)
            session = {"id": session_id, "name": label, "start_time": start_time.strftime("%Y-%m-%d %H:%M:%S") if start_time else "", "end_time": "", "status": "unknown", "ticket_tiers": []}
            item.sessions_raw.append(session)
            if not start_time:
                detail["ticket_sessions_failed"].append({"session_id": session_id, "error": "session time invalid"})
                continue
            try:
                seat_response = await self._get(client, "/ticket/get_seat_tickets", params={"drama_id": session_id})
                payload = seat_response.json()
                data = payload.get("data") if isinstance(payload, dict) else None
                grades = data.get("grade") if isinstance(data, dict) else None
                tickets = data.get("tickets") if isinstance(data, dict) else None
                if not isinstance(grades, list) or not isinstance(tickets, list):
                    raise RuntimeError("seat ticket data missing grade/tickets")
                raw_tickets = [ticket for ticket in tickets if isinstance(ticket, dict)]
                session["ticket_tiers"] = [self._tier(grade, raw_tickets) for grade in grades if isinstance(grade, dict)]
                if not session["ticket_tiers"]:
                    raise RuntimeError("no ticket tiers")
                statuses = {tier["status"] for tier in session["ticket_tiers"]}
                session["status"] = "onsale" if "onsale" in statuses else ("sold_out" if statuses == {"sold_out"} else "unknown")
                detail["ticket_sessions_fetched"] += 1
            except (httpx.HTTPError, ValueError, TypeError, KeyError, RuntimeError) as exc:
                detail["ticket_sessions_failed"].append({"session_id": session_id, "error": str(exc)})

        statuses = {session["status"] for session in item.sessions_raw}
        item.status_raw = "onsale" if "onsale" in statuses else ("sold_out" if statuses == {"sold_out"} else "unknown")
        starts = [session["start_time"] for session in item.sessions_raw if session["start_time"]]
        if starts:
            item.start_time_raw = min(starts)
        detail["detail_complete"] = bool(item.sessions_raw) and not detail["ticket_sessions_failed"] and detail["ticket_sessions_fetched"] == detail["ticket_sessions_requested"]
        prices = [tier["price"] for session in item.sessions_raw for tier in session["ticket_tiers"] if tier["price"] is not None]
        if prices:
            item.price_raw = f"{min(prices):g}-{max(prices):g}元" if min(prices) != max(prices) else f"{prices[0]:g}元"
        return item
