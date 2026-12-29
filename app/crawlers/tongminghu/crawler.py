"""通明湖中演大剧院公开 CYY/票星球接口采集器。"""
from __future__ import annotations

import math
import re
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

import httpx

from app.crawlers.public_http import PublicHttpCrawler, city_key
from app.models import RawShowItem, SourcePlatform
from app.utils.text import html_to_text

BASE = "https://m.piaoxingqiu.com"
GATEWAY = BASE + "/cyy_gatewayapi"
SHOW = GATEWAY + "/show/pub/v3/"
LIST_URL = GATEWAY + "/home/pub/v3/show_list/search"
VENUE_ID = "6b0524c7cee15c0001407776"
THEATRE_CITY = "北京"


def _number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) and number >= 0 and not isinstance(value, bool) else None
    except (ValueError, TypeError):
        return None


def _time(value):
    number = _number(value)
    if number is None:
        return ""
    try:
        dt = datetime.fromtimestamp(number / 1000, ZoneInfo("Asia/Shanghai"))
    except (ValueError, OverflowError, OSError):
        return ""
    return dt.strftime("%Y-%m-%d %H:%M:%S") if 2000 <= dt.year <= datetime.now(ZoneInfo("Asia/Shanghai")).year + 10 else ""


def _status(tiers):
    statuses = {t["status"] for t in tiers}
    return "onsale" if "onsale" in statuses else ("sold_out" if statuses == {"sold_out"} else "unknown")


class _Images(HTMLParser):
    def __init__(self, html, base):
        super().__init__()
        self.base, self.urls = base, []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "img":
            return
        src = dict(attrs).get("src") or dict(attrs).get("data-src")
        if src:
            url = urljoin(self.base, src)
            if url.startswith(("http://", "https://")) and url not in self.urls:
                self.urls.append(url)


class TongminghuCrawler(PublicHttpCrawler):
    source = SourcePlatform.TONGMINGHU

    @property
    def site_headers(self):
        return {
            "product": "CYY",
            "terminal-src": "H5",
            "platform": "H5",
            "version": "4.8.0",
            "src": "H5",
            "Referer": BASE + "/",
        }

    async def _get(self, client, url, params=None):
        response = await self.request(client, "GET", url, params=params or {}, headers=self.site_headers)
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("statusCode") != 200:
            raise RuntimeError(f"通明湖票务接口 {url}: {str(payload)[:200]}")
        return payload.get("data")

    @staticmethod
    def parse_record(record):
        if not isinstance(record, dict) or not record.get("showId"):
            raise ValueError("通明湖 showId missing")
        city = city_key(record.get("cityName") or THEATRE_CITY)
        category = (record.get("backendCategory") or record.get("showType") or {}).get("displayName", "")
        return RawShowItem(
            source=SourcePlatform.TONGMINGHU,
            source_id=str(record["showId"]),
            url=f"{BASE}/cyy_gatewayapi/show/pub/v3/show_static_data/{record['showId']}",
            title=str(record.get("showName") or ""), city=city,
            venue_name=str(record.get("venueName") or ""), category=str(category),
            poster_url=str(record.get("posterUrl") or ""),
            price_raw=str(record.get("minOriginalPrice") or ""),
            status_raw=("sold_out" if record.get("soldOut") is True else
                        ("onsale" if record.get("showStatus") == "ONSALE" else "unknown")),
            start_time_raw=_time(record.get("firstShowTime")),
            end_time_raw=_time(record.get("lastShowTime")),
            raw_payload={"from_api": True, "record": record, "detail": {"detail_complete": False}},
        )

    async def _iter_records(self, client, *, keyword, max_pages):
        page, offset, length = 1, 0, 20
        fingerprints = set()
        while True:
            params = {
                "keyword": keyword or "通明湖", "pageType": "SEARCH_PAGE", "offset": offset,
                "length": length, "startDate": "", "endDate": "", "cityId": "", "siteId": "",
                "lat": "", "lng": "", "backendCategoryCode": "", "sortType": "",
            }
            data = await self._get(client, LIST_URL, params)
            if not isinstance(data, dict) or not isinstance(data.get("searchData"), list):
                raise RuntimeError("通明湖列表缺少 searchData")
            rows = [r for r in data["searchData"] if isinstance(r, dict) and str(r.get("venueId") or "") == VENUE_ID]
            total = (data.get("pagination") or {}).get("total")
            try:
                total = int(total) if total is not None else None
            except (TypeError, ValueError):
                total = None
            if not rows:
                if data.get("isLastPage") is False and (total is None or offset < total):
                    raise RuntimeError(f"通明湖列表分页不完整（第 {page} 页为空）")
                break
            signature = tuple(str(r.get("showId")) for r in rows)
            if signature in fingerprints:
                raise RuntimeError(f"通明湖列表第 {page} 页重复")
            fingerprints.add(signature)
            for row in rows:
                yield row
            if max_pages > 0 and page >= max_pages:
                break
            if data.get("isLastPage") is True or (total is not None and offset + length >= total):
                break
            if total is None and len(data["searchData"]) < length:
                break
            page, offset = page + 1, offset + length

    async def iter_list(self, client, *, cities, keywords, max_pages, category):
        if cities and not any(city_key(c).lower() in {THEATRE_CITY, "全国", "全部", "all"} for c in cities):
            return
        for keyword in dict.fromkeys(keywords or [""]):
            async for row in self._iter_records(client, keyword=keyword, max_pages=max_pages):
                item = self.parse_record(row)
                if category and item.category != category:
                    continue
                if keyword and keyword.casefold() not in item.title.casefold():
                    continue
                yield item

    async def list_project_cities(self, client):
        names = set()
        async for row in self._iter_records(client, keyword="", max_pages=0):
            name = city_key(row.get("cityName") or "")
            if not name:
                raise RuntimeError("通明湖项目城市缺失")
            if name != THEATRE_CITY:
                raise RuntimeError(f"unexpected tongminghu city: {name}")
            names.add(name)
        return [(name, "") for name in sorted(names)]

    @staticmethod
    def _tier(raw, dynamic=None):
        dynamic = dynamic or {}
        name = str(raw.get("seatPlanName") or "")
        price = _number(raw.get("originalPrice"))
        available = _number(dynamic.get("canBuyCount"))
        started = dynamic.get("saleStarted", raw.get("saleStarted"))
        hidden = dynamic.get("channelHideFlag", raw.get("channelHideFlag"))
        if started is False or hidden is True or raw.get("isStopSale") is True:
            status = "unknown"
        elif available is not None:
            status = "onsale" if available > 0 else "sold_out"
        else:
            status = "unknown"
        count_value = _number(raw.get("unitQty"))
        count = int(count_value) if count_value is not None and count_value > 0 and count_value.is_integer() else None
        if count is None:
            m = re.search(r"(?<![\d.])([1-9]\d*)\s*(?:张|人|位)(?=套票|联票|[)）\s]|$)", name)
            count = int(m[1]) if m else None
        if count is None and raw.get("isCombo") is False:
            count = 1
        combo = raw.get("isCombo") is True
        kind = "student" if "学生" in name else ("package" if combo or "套票" in name or (count is not None and count > 1) else ("promotion" if re.search(r"折|优惠|特惠", name) else "standard"))
        return {"sku_id": str(raw.get("seatPlanId") or ""), "name": name, "price": price,
                "original_price": price, "status": status, "salable": status == "onsale",
                "ticket_count": count, "price_kind": kind, "raw": name,
                "instruction": str(raw.get("comboDisplayTag") or ""),
                "source_record": raw, "availability_record": dynamic}

    async def enrich(self, client, item):
        d = item.raw_payload.setdefault("detail", {})
        d.update(description="", pictures=[], detail_complete=False, ticket_sessions_requested=0,
                 ticket_sessions_fetched=0, ticket_sessions_failed=[])
        errors = []
        try:
            info = await self._get(client, SHOW + f"show_static_data/{item.source_id}", {"locationCityId": "1101", "siteId": ""})
            if not isinstance(info, dict) or str(info.get("venueId") or "") != VENUE_ID:
                raise RuntimeError("通明湖详情场馆标识不符")
            d.update(source_record=info, lat=_number(info.get("venueLat")), lng=_number(info.get("venueLng")))
            item.venue_address = str(info.get("venueAddress") or "")
            item.venue_name = str(info.get("venueName") or item.venue_name)
            item.title = str(info.get("showName") or item.title)
            content_url = str(info.get("contentUrl") or "")
            if content_url:
                parsed = urlparse(content_url)
                if parsed.scheme not in {"https", "http"} or parsed.hostname not in {"cdn.ticketmars.com", "cdn.caiyicloud.com"}:
                    raise RuntimeError("unexpected tongminghu description host")
                content = await self.request(client, "GET", content_url, headers=self.site_headers)
                d.update(description=html_to_text(content.text), pictures=_Images(content.text, content_url).urls)
        except (httpx.HTTPError, ValueError, TypeError, RuntimeError) as exc:
            errors.append(f"detail: {exc}")
        try:
            static = await self._get(client, SHOW + f"show/{item.source_id}/sessions_static_data", {"showId": item.source_id})
            if not isinstance(static, dict) or not isinstance(static.get("sessionVOs"), list):
                raise RuntimeError("通明湖 sessionVOs missing")
            dynamic_result = None
            dynamic_error = ""
            try:
                dynamic_result = await self._get(client, SHOW + f"show/{item.source_id}/sessions_dynamic_data", {"showId": item.source_id})
                if not isinstance(dynamic_result, dict) or not isinstance(dynamic_result.get("sessionVOs"), list):
                    raise RuntimeError("通明湖 dynamic sessionVOs missing")
            except (httpx.HTTPError, ValueError, TypeError, KeyError, RuntimeError) as exc:
                dynamic_error = str(exc)
            dyn_rows = dynamic_result["sessionVOs"] if isinstance(dynamic_result, dict) else []
            dyn_by_id = {str(r.get("bizShowSessionId")): r for r in dyn_rows if isinstance(r, dict)}
            sessions = static["sessionVOs"]
            item.sessions_raw = []
            d["session_record"] = {"static": static, "dynamic": dynamic_result}
            d["ticket_sessions_requested"] = len(sessions)
            for record in sessions:
                failures = []
                if not isinstance(record, dict):
                    d["ticket_sessions_failed"].append({"session_id": "", "error": "invalid session record"})
                    continue
                sid = str(record.get("bizShowSessionId") or "").strip()
                start_time = _time(record.get("beginDateTime"))
                dyn_session = dyn_by_id.get(sid, {})
                if dynamic_error:
                    failures.append(f"session dynamic: {dynamic_error}")
                elif sid not in dyn_by_id:
                    failures.append("dynamic session missing")
                session_status = str(dyn_session.get("sessionStatus") or "")
                status = "sold_out" if dyn_session.get("hasSessionSoldOut") is True else ("onsale" if session_status == "ON_SALE" else ("off_sale" if session_status else "unknown"))
                session = {"id": sid, "name": str(record.get("sessionName") or ""), "start_time": start_time,
                           "end_time": _time(record.get("endDateTime")), "status": status, "ticket_tiers": []}
                item.sessions_raw.append(session)
                if not sid:
                    failures.append("session id missing")
                if not start_time:
                    failures.append("beginDateTime missing or invalid")
                plans = {}
                if sid:
                    params = {"showId": item.source_id, "sessionId": sid, "bizSessionId": sid}
                    try:
                        static_plans = await self._get(client, SHOW + f"show/{item.source_id}/show_session/{sid}/seat_plans_static_data", params)
                        dynamic_plans = await self._get(client, SHOW + f"show/{item.source_id}/show_session/{sid}/seat_plans_dynamic_data", params)
                        raw_plans = static_plans.get("seatPlans") if isinstance(static_plans, dict) else None
                        raw_dynamic = dynamic_plans.get("seatPlans") if isinstance(dynamic_plans, dict) else None
                        if not isinstance(raw_plans, list) or not raw_plans:
                            raise RuntimeError("通明湖 static seatPlans missing")
                        if not isinstance(raw_dynamic, list):
                            raise RuntimeError("通明湖 dynamic seatPlans missing")
                        plans = {str(p.get("seatPlanId")): p for p in raw_dynamic if isinstance(p, dict)}
                        session["ticket_tiers"] = [self._tier(p, plans.get(str(p.get("seatPlanId")))) for p in raw_plans if isinstance(p, dict)]
                        if len(session["ticket_tiers"]) != len(raw_plans) or any(not t["sku_id"] or t["price"] is None for t in session["ticket_tiers"]):
                            failures.append("malformed ticket tier id or price")
                        if any(str(p.get("seatPlanId")) not in plans for p in raw_plans):
                            failures.append("dynamic prices missing for one or more static tiers")
                        session["status"] = _status(session["ticket_tiers"])
                    except (httpx.HTTPError, ValueError, TypeError, KeyError, RuntimeError) as exc:
                        failures.append(str(exc))
                if failures:
                    d["ticket_sessions_failed"].append({"session_id": sid, "error": "; ".join(failures)})
                else:
                    d["ticket_sessions_fetched"] += 1
        except (httpx.HTTPError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            d["ticket_sessions_failed"].append({"session_id": "", "error": str(exc)})
        if item.sessions_raw:
            item.status_raw = _status(item.sessions_raw)
            starts = [s["start_time"] for s in item.sessions_raw if s["start_time"]]
            ends = [s["end_time"] for s in item.sessions_raw if s["end_time"]]
            if starts:
                item.start_time_raw = min(starts)
            if ends:
                item.end_time_raw = max(ends)
        d["errors"] = errors
        d["detail_complete"] = bool(item.sessions_raw) and not errors and not d["ticket_sessions_failed"] and d["ticket_sessions_fetched"] == d["ticket_sessions_requested"]
        return item
