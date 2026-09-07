"""秀动签名 HTTP API 采集策略。"""

from __future__ import annotations

import asyncio
import inspect
import math
import random
import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

import httpx

from app.browser.captcha.base import CaptchaSolver
from app.crawlers.base import BaseCrawler, ItemCallback, ItemsCallback
from app.crawlers.showstart.captcha import ShowstartCaptchaSolver
from app.crawlers.showstart.client import ShowstartClient
from app.models import RawShowItem, SourcePlatform
from app.utils.text import clean_text, html_to_text, split_artists
from app.utils.timeparse import parse_chinese_datetime

# 详情 showTime 的起止分隔符；后随「MM月」或「HH:」才算分隔，
# 避免把「2026-09-25」这种日期里的连字符也切开。
_END_SEP_RE = re.compile(r"\s*[-~—至]\s*(?=\d{1,2}(?:月|:))")


class ShowstartCrawler(BaseCrawler):
    """通过秀动签名 JSON API 采集演出。"""

    source = SourcePlatform.SHOWSTART
    requires_browser = False

    def build_captcha_solver(self) -> CaptchaSolver:
        return ShowstartCaptchaSolver(self.config)

    @staticmethod
    def _ticket_price(value: Any) -> float | None:
        try:
            return float(str(value))
        except (TypeError, ValueError):
            return None

    @classmethod
    def _status_from_show_time(
        cls,
        show_time: str,
        end_time: str = "",
        now: datetime | None = None,
    ) -> str:
        """只有演出时间时的兜底口径：演完了叫已结束，否则按在售。

        与 utils.showstate 对齐用本地墙钟比较 —— parse_chinese_datetime 产出的
        是本地时间，此处若用 utcnow 会把刚结束 8 小时内的场次误判成在售。
        """
        over = parse_chinese_datetime(end_time) or parse_chinese_datetime(show_time)
        if over is not None and over < (now or datetime.now()):
            return "已结束"
        return "在售"

    @classmethod
    def _status_from_tickets(
        cls,
        tickets: list[dict[str, Any]],
        now: datetime | None = None,
    ) -> str:
        """按票档售票窗口判在售/预售/停售。

        秀动列表 soldOut 恒为 1、票档 status 恒为 0（采样 150/150），都区分不出
        售罄；能用的只有票档的 startTime/endTime 售票窗口：
        - 任一票档窗口已开且未关 → 在售
        - 全部票档还没到开售时间 → 预售
        - 全部票档窗口都已关闭   → 停售（不等于售罄，也可能是主办停售）
        窗口时间缺失或解析不出 → 返回空串，交给调用方走演出时间兜底。
        """
        reference = now or datetime.now()
        states = [
            cls._ticket_window_status(ticket, reference)[0]
            for ticket in tickets
            if isinstance(ticket, dict)
        ]
        if not states:
            return ""
        if "onsale" in states:
            return "在售"
        if all(state == "presale" for state in states):
            return "预售"
        if all(state == "off_sale" for state in states):
            return "停售"
        return ""

    @staticmethod
    def _ticket_window_status(
        ticket: dict[str, Any],
        now: datetime,
    ) -> tuple[str, bool]:
        """单个票档的状态与可售标记。

        秀动票档 status 恒为 0，不可信；用售票窗口判定。窗口缺失时退回
        未提供完整窗口或窗口自相矛盾时返回未知，交给项目/场次走时间兜底。
        """
        start = parse_chinese_datetime(str(ticket.get("startTime") or ""))
        end = parse_chinese_datetime(str(ticket.get("endTime") or ""))
        if start is None or end is None or start > end:
            return ("", False)
        if start > now:
            return ("presale", False)
        if end < now:
            return ("off_sale", False)
        return ("onsale", True)

    @staticmethod
    def _coord(value: Any) -> float | None:
        if isinstance(value, bool):
            return None
        try:
            num = float(value)
        except (TypeError, ValueError):
            return None
        return num if num != 0.0 and math.isfinite(num) else None

    @classmethod
    def _detail_has_usable_data(cls, detail: dict[str, Any] | None) -> bool:
        """详情至少包含一个可消费的叶子值才算富化成功。"""
        if not isinstance(detail, dict):
            return False

        def has_text(value: Any) -> bool:
            if isinstance(value, bool):
                return False
            if isinstance(value, str):
                return bool(clean_text(value))
            return isinstance(value, (int, float)) and value != 0

        performers = detail.get("performers")
        if isinstance(performers, (list, tuple)) and any(
            isinstance(performer, dict) and has_text(performer.get("name"))
            for performer in performers
        ):
            return True

        if any(has_text(detail.get(key)) for key in ("styles", "showTime")):
            return True

        site = detail.get("site")
        if isinstance(site, dict) and (
            any(
                has_text(site.get(key))
                for key in ("name", "address", "contact", "cityName")
            )
            or cls._coord(site.get("latitude")) is not None
            or cls._coord(site.get("longitude")) is not None
        ):
            return True

        tickets = detail.get("tickets")
        if isinstance(tickets, (list, tuple)) and any(
            isinstance(ticket, dict)
            and any(
                has_text(ticket.get(key))
                for key in (
                    "id",
                    "ticketName",
                    "sellPriceStr",
                    "originalPriceStr",
                    "startTime",
                    "endTime",
                    "instruction",
                )
            )
            for ticket in tickets
        ):
            return True

        content = detail.get("content")
        if isinstance(content, str) and bool(html_to_text(content)):
            return True

        pictures = detail.get("picture")
        return isinstance(pictures, (list, tuple)) and any(
            isinstance(picture, str) and bool(clean_text(picture))
            for picture in pictures
        )

    @staticmethod
    def _detail_end_time(detail_show_time: str, start_time_raw: str) -> str:
        """详情 showTime 形如「09月25日 20:00-09月25日 22:00」，列表只有开始时间。

        末段缺年份，用列表开始时间的年份补：
        - 末段带月日：结束早于开始视为跨年，年份 +1
        - 末段只有时刻：按开始日期补日期，早于开始视为跨天，+1 天
        """
        parts = _END_SEP_RE.split(clean_text(detail_show_time))
        if len(parts) < 2:
            return ""
        start = parse_chinese_datetime(start_time_raw)
        if start is None:
            return ""
        tail = parts[-1]
        time_only = "月" not in tail
        if time_only:
            tail = f"{start.month}月{start.day}日 {tail}"
        end = parse_chinese_datetime(tail)
        if end is None:
            return ""
        try:
            end = end.replace(year=start.year)
        except ValueError:  # 2月29日 遇非闰年
            return ""
        if end < start:
            end = end + timedelta(days=1) if time_only else end.replace(year=start.year + 1)
        return end.strftime("%Y-%m-%d %H:%M")

    @classmethod
    def _raw_item(
        cls,
        record: dict[str, Any],
        detail: dict[str, Any] | None = None,
    ) -> RawShowItem:
        source_id = str(record["id"])
        start_time_raw = str(record.get("showTime") or "")
        detail_payload: dict[str, Any] = {}
        sessions: list[dict[str, Any]] = []
        # 列表 performers 是「犬儒」这类顿号/斜杠串，详情才是结构化数组。
        artists = split_artists(str(record.get("performers") or ""))
        category = ""
        venue_address = ""
        end_time_raw = ""
        tickets: list[dict[str, Any]] = []
        detail_usable = cls._detail_has_usable_data(detail)
        if detail_usable:
            assert detail is not None
            performers = detail.get("performers")
            if not isinstance(performers, (list, tuple)):
                performers = []
            detail_artists = [
                clean_text(str(performer.get("name") or ""))
                for performer in performers
                if isinstance(performer, dict)
            ]
            detail_artists = [name for name in detail_artists if name]
            if detail_artists:
                artists = detail_artists
            category = str(detail.get("styles") or "")
            site_value = detail.get("site")
            site = site_value if isinstance(site_value, dict) else {}
            venue_address = str(site.get("address") or "")
            end_time_raw = cls._detail_end_time(
                str(detail.get("showTime") or ""), start_time_raw
            )
            ticket_values = detail.get("tickets")
            if not isinstance(ticket_values, (list, tuple)):
                ticket_values = []
            tickets = [t for t in ticket_values if isinstance(t, dict)]

        # 演出已结束优先于票档口径；未结束再用票档售票窗口细分在售/预售/停售
        now = datetime.now()
        status = cls._status_from_show_time(start_time_raw, end_time_raw, now=now)
        if status != "已结束":
            status = cls._status_from_tickets(tickets, now=now) or status

        if detail_usable:
            assert detail is not None
            tiers = []
            for ticket in tickets:
                tier_status, salable = cls._ticket_window_status(ticket, now)
                tiers.append(
                    {
                        "sku_id": str(ticket.get("id") or ""),
                        "name": clean_text(str(ticket.get("ticketName") or "")),
                        "price": cls._ticket_price(ticket.get("sellPriceStr")),
                        "original_price": cls._ticket_price(ticket.get("originalPriceStr")),
                        "status": tier_status,
                        "salable": salable,
                        # 售票窗口：秀动票档独有，用于判断开售/停售时点
                        "sale_start_time": str(ticket.get("startTime") or ""),
                        "sale_end_time": str(ticket.get("endTime") or ""),
                        "instruction": clean_text(str(ticket.get("instruction") or "")),
                        "raw": clean_text(
                            f"{ticket.get('ticketName') or ''} "
                            f"{ticket.get('sellPriceStr') or ''}"
                        ),
                    }
                )
            sessions = [
                {
                    "name": start_time_raw,
                    "start_time": start_time_raw,
                    "end_time": end_time_raw,
                    "status": status,
                    "ticket_tiers": tiers,
                }
            ]
            description = html_to_text(str(detail.get("content") or ""))
            picture_values = detail.get("picture")
            if not isinstance(picture_values, (list, tuple)):
                picture_values = []
            pictures = [
                clean_text(pic)
                for pic in picture_values
                if isinstance(pic, str) and clean_text(pic)
            ]
            detail_payload = {
                "detail_complete": True,
                "performers": artists,
                "styles": category,
                "site": site,
                "tickets": tickets,
                "description": description[:8000],
                "norm_venue": clean_text(str(site.get("name") or "")) or None,
                "venue_contact": clean_text(str(site.get("contact") or "")),
                "lat": cls._coord(site.get("latitude")),
                "lng": cls._coord(site.get("longitude")),
                "group_city": clean_text(str(site.get("cityName") or "")) or None,
                "pictures": pictures,
                "session_count": len(sessions),
            }
            # None 只是「详情没给」的占位，不覆盖 normalize 里的兜底值
            detail_payload = {k: v for k, v in detail_payload.items() if v is not None}
        return RawShowItem(
            source=SourcePlatform.SHOWSTART,
            source_id=source_id,
            url=f"https://www.showstart.com/event/{source_id}",
            title=str(record.get("title") or ""),
            city=str(record.get("cityName") or ""),
            venue_name=str(record.get("siteName") or ""),
            venue_address=venue_address,
            category=category,
            artists=artists,
            poster_url=str(record.get("poster") or ""),
            price_raw=str(record.get("price") or ""),
            status_raw=status,
            start_time_raw=start_time_raw,
            end_time_raw=end_time_raw,
            sessions_raw=sessions,
            raw_payload={
                "record": record,
                "from_api": True,
                "detail": detail_payload,
            },
        )

    async def _emit_discovered(
        self,
        items: list[RawShowItem],
        callback: ItemsCallback | None,
    ) -> None:
        if callback is None:
            return
        result = callback(items)
        if inspect.isawaitable(result):
            await result

    async def _enrich_and_emit(
        self,
        client: ShowstartClient,
        item: RawShowItem,
        on_item: ItemCallback | None,
    ) -> RawShowItem:
        try:
            detail = await client.activity_info(item.source_id)
            enriched = self._raw_item(item.raw_payload["record"], detail)
        except (RuntimeError, httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            self.log.warning("showstart detail failed activity_id=%s error=%s", item.source_id, exc)
            enriched = item
        await self._emit_item(enriched, on_item)
        delay = self.config.crawl.detail_delay_seconds
        if delay > 0:
            await asyncio.sleep(delay * random.uniform(1.0, 1.25))
        return enriched

    async def crawl(
        self,
        *,
        cities: Sequence[str],
        keywords: Sequence[str],
        max_pages: int,
        category: str = "",
        site_id: str = "",
        on_item: ItemCallback | None = None,
        on_items_discovered: ItemsCallback | None = None,
    ) -> list[RawShowItem]:
        client = ShowstartClient()
        try:
            params = await client.list_params()
            city_map = {str(city["cityName"]): str(city["cityCode"]) for city in params}
            style_map = {
                str(style["showName"]): str(style["key"])
                for city in params
                for style in city.get("styles", [])
            }
            show_style = style_map.get(category, "") if category else ""
            if category and not show_style:
                self.log.warning("unknown showstart category=%s; using all styles", category)
            requested_cities = list(cities)
            supported_cities = [
                (city, city_map[city])
                for city in requested_cities
                if city in city_map
            ]
            unsupported_cities = [
                city for city in requested_cities if city not in city_map
            ]
            for city in unsupported_cities:
                self.log.warning("unknown showstart city=%s; skipped", city)
            if requested_cities and not supported_cities:
                raise RuntimeError(
                    "showstart all requested cities unsupported "
                    f"cities={','.join(unsupported_cities)}"
                )

            items: list[RawShowItem] = []
            item_indexes: dict[str, int] = {}
            for city, city_code in supported_cities:
                for keyword in keywords or [""]:
                    pair_items: list[RawShowItem] = []
                    seen_page_fingerprints: set[tuple[str, ...]] = set()
                    page_no = 1
                    while True:
                        page = await client.activity_list(
                            page_no=page_no,
                            city_code=city_code,
                            show_style=show_style,
                            keyword=keyword,
                            site_id=site_id,
                        )
                        records = page.get("result") or []
                        if not records:
                            break

                        parsed_page: list[RawShowItem] = []
                        for record_no, record in enumerate(records, start=1):
                            try:
                                if not isinstance(record, dict):
                                    raise TypeError(
                                        "expected object, got "
                                        f"{type(record).__name__}"
                                    )
                                item = self._raw_item(record)
                                if record.get("id") is None or not item.source_id.strip():
                                    raise ValueError("record id is empty")
                            except (KeyError, TypeError, ValueError) as exc:
                                self.log.warning(
                                    "showstart malformed list record skipped "
                                    "city=%s keyword=%r page=%s record=%s error=%s",
                                    city,
                                    keyword,
                                    page_no,
                                    record_no,
                                    exc,
                                )
                                continue
                            parsed_page.append(item)

                        fingerprint = tuple(item.source_id for item in parsed_page)
                        if fingerprint in seen_page_fingerprints:
                            source_ids = ",".join(fingerprint) or "<none>"
                            raise RuntimeError(
                                "showstart repeated page "
                                f"city={city!r} keyword={keyword!r} "
                                f"page={page_no} source_ids={source_ids}"
                            )
                        seen_page_fingerprints.add(fingerprint)

                        discovered_page: list[RawShowItem] = []
                        for item in parsed_page:
                            if item.source_id in item_indexes:
                                continue
                            item_indexes[item.source_id] = len(items)
                            items.append(item)
                            pair_items.append(item)
                            discovered_page.append(item)
                        await self._emit_discovered(
                            discovered_page,
                            on_items_discovered,
                        )
                        total_page = int(page.get("totalPage") or 0)
                        if (max_pages > 0 and page_no >= max_pages) or (
                            total_page > 0 and page_no >= total_page
                        ):
                            break
                        page_no += 1
                        await self._delay()
                    if self.config.crawl.enrich_detail:
                        for item in pair_items:
                            enriched = await self._enrich_and_emit(client, item, on_item)
                            index = item_indexes[item.source_id]
                            items[index] = enriched
                    else:
                        for item in pair_items:
                            await self._emit_item(item, on_item)
            return items
        finally:
            await client.aclose()
