"""Anonymous Poly platform and theatre APIs; no purchase or seat-lock operations."""

from __future__ import annotations

import math
import re
from datetime import datetime
from html.parser import HTMLParser
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from app.crawlers.public_http import PublicHttpCrawler, city_key
from app.models import RawShowItem, SourcePlatform
from app.utils.text import clean_text, html_to_text


BEIJING = ZoneInfo("Asia/Shanghai")
CATEGORIES = {"音乐会": "1099120000000000001", "音乐剧": "1099120000000000004"}
_PROJECT_DATE_RANGE = re.compile(
    r"(\d{4})\.(\d{1,2})\.(\d{1,2})\s*[-~—至]\s*"
    r"(?:(\d{4})\.)?(\d{1,2})\.(\d{1,2})"
)


def number(value: Any) -> float | None:
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def text(value: Any) -> str:
    return clean_text(str(value)) if value is not None else ""


def timestamp(value: Any, fallback: str = "") -> str:
    millis = number(value)
    if millis is not None:
        try:
            parsed = datetime.fromtimestamp(millis / 1000, BEIJING)
            if 2000 <= parsed.year <= datetime.now(BEIJING).year + 10:
                return parsed.strftime("%Y-%m-%d %H:%M:%S")
        except (ValueError, OverflowError, OSError):
            pass
    match = re.search(r"(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2}).*?(\d{1,2}):(\d{2})", fallback)
    if match:
        try:
            parsed = datetime(*map(int, match.groups()))
            if 2000 <= parsed.year <= datetime.now(BEIJING).year + 10:
                return parsed.strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            pass
    return ""


def project_range_end(value: Any) -> str:
    """Read the public project period; this is not the end of an individual session."""
    match = _PROJECT_DATE_RANGE.fullmatch(text(value))
    if not match:
        return ""
    year, month, day, end_year, end_month, end_day = match.groups()
    try:
        start = datetime(int(year), int(month), int(day)).date()
        end = datetime(int(end_year or year), int(end_month), int(end_day)).date()
        if end < start and end_year is None:
            end = end.replace(year=end.year + 1)
    except ValueError:
        return ""
    if end < start or not 2000 <= start.year <= end.year <= datetime.now(BEIJING).year + 10:
        return ""
    return end.isoformat()


def explicit_status(record: dict) -> str:
    """Only named statuses/explicit availability are meaningful; counts aren't proof."""
    label = text(record.get("showStatusName") or record.get("statusName") or record.get("status")).casefold()
    if record.get("soldOut") in (True, "true", "1") or record.get("isSellOut") in (True, "true", "1") or label in {"售罄", "已售罄", "sold_out"}:
        return "sold_out"
    if record.get("salable") is False:
        return "unknown"
    if label in {"售票中", "在售", "onsale"} or record.get("salable") is True:
        return "onsale"
    return "unknown"


class DescriptionImages(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag != "img":
            return
        attributes = dict(attrs)
        url = attributes.get("src") or attributes.get("data-src") or ""
        if url.startswith("//"):
            url = "https:" + url
        if url.startswith(("https://", "http://")):
            self.urls.append(url)


class PolyCrawler(PublicHttpCrawler):
    source = SourcePlatform.POLY
    origin = "https://www.polyt.cn"
    theatre_id = ""
    theatre_city: tuple[str, str] | None = None
    page_size = 10

    def headers(self, *, city: str = "", theater: str = "") -> dict[str, str]:
        result = {
            "Referer": self.origin + "/",
            "Channel": "theatre_pc" if self.theatre_id else "plat_pc",
            "Flagship-Store": "true" if self.theatre_id else "false",
            "Theater": theater or self.theatre_id or "40",
        }
        if city:
            result["City-Code"] = city
        return result

    async def api(self, client, method: str, path: str, *, city="", theater="", **kwargs) -> dict:
        response = await self.request(client, method, self.origin + "/platform-backend" + path,
                                      headers=self.headers(city=city, theater=theater), **kwargs)
        envelope = response.json()
        if not isinstance(envelope, dict) or envelope.get("state") != "SUCCESS":
            raise RuntimeError(f"poly API {path}: {str(envelope)[:300]}")
        data = envelope.get("data")
        if not isinstance(data, dict):
            raise ValueError(f"poly API {path}: missing object data")
        return data

    @classmethod
    def raw_item(cls, record: dict, *, city: str = "") -> RawShowItem:
        source_id = text(record.get("productId"))
        minimum, maximum = number(record.get("minPrice")), number(record.get("maxPrice"))
        price = text(record.get("productPrice"))
        if not price and minimum is not None and maximum is not None:
            price = f"{minimum:g}-{maximum:g}"
        return RawShowItem(
            source=cls.source, source_id=source_id,
            url=f"{cls.origin}/#/detail?productId={source_id}",
            title=text(record.get("productNameShort") or record.get("productName")),
            city=text(record.get("cityName")) or city,
            venue_name=text(record.get("placeCname")), venue_address=text(record.get("placeAddress")),
            category=text(record.get("categoryName")),
            poster_url=text(record.get("verticalPictureUrl") or record.get("productImg")),
            price_raw=price, status_raw="unknown", start_time_raw=text(record.get("productShowTime")),
            raw_payload={"from_api": True, "record": record, "detail": {"detail_complete": False, "theater_id": text(record.get("theaterId"))}},
        )

    async def _city_scopes(self, client, cities) -> list[tuple[str, str]]:
        requested = list(dict.fromkeys(city_key(text(city)) for city in cities if text(city)))
        all_cities = not requested or any(city.casefold() in {"全部", "全国", "all"} for city in requested)
        if self.theatre_city:
            # Theatre search is scoped to its own catalog even for "全国".
            return [self.theatre_city] if all_cities or self.theatre_city[0] in requested else []
        if all_cities:
            return [("", "")]
        mapping = {"北京": "110100"}
        if any(city not in mapping for city in requested):
            path = "/dictionary/place/city/list"
            response = await self.request(client, "GET", self.origin + "/platform-backend" + path,
                                          headers=self.headers())
            payload = response.json()
            if not isinstance(payload, dict) or payload.get("state") != "SUCCESS":
                raise RuntimeError(f"poly city dictionary failed: {str(payload)[:300]}")
            records = payload.get("data")
            if not isinstance(records, list) or not records:
                raise ValueError("poly city dictionary missing city list")
            # Duplicate display names exist for provincial administrative regions.
            # Do not arbitrarily choose one code for an ambiguous city name.
            ambiguous = set()
            for row in records:
                if not isinstance(row, dict) or not row.get("cityName") or row.get("regionCode") is None:
                    raise ValueError("poly city dictionary missing cityName/regionCode")
                name, code = city_key(text(row["cityName"])), text(row["regionCode"])
                if name in mapping and mapping[name] != code:
                    ambiguous.add(name)
                mapping[name] = code
            unknown = [city for city in requested if city not in mapping or city in ambiguous]
            if unknown:
                raise ValueError("poly unsupported or ambiguous city: " + ", ".join(unknown))
        return [(city, mapping[city]) for city in requested]

    async def iter_list(self, client, *, cities, keywords, max_pages, category):
        if max_pages < 0:
            raise ValueError("max_pages cannot be negative")
        scopes = await self._city_scopes(client, cities)
        query_words = list(dict.fromkeys(text(word) for word in keywords if text(word))) or [""]
        seen_items = set()
        for city_name, city_code in scopes:
            for keyword in query_words:
                page = 1
                seen_pages = set()
                while not max_pages or page <= max_pages:
                    body: dict[str, Any] = {"page": page, "size": self.page_size, "orderType": "BY_START_DATE"}
                    if keyword:
                        body["keyword"] = keyword
                    if category in CATEGORIES:
                        body["categoryId"] = CATEGORIES[category]
                    if self.theatre_id:
                        body.update(calendar=False, timeSort=False, priceSort=False)
                        path = "/good/shop-pc/products"
                    else:
                        body.update(showType="BY_PLAT", tour=False)
                        if city_code:
                            body["city"] = city_code
                        path = "/good/search-products"
                    data = await self.api(client, "POST", path, city=city_code, json=body)
                    records = data.get("records")
                    if not isinstance(records, list):
                        raise ValueError("poly list response missing records")
                    pages, total = number(data.get("pages")), number(data.get("total"))
                    if not records:
                        if (pages is not None and pages > 0 and page <= pages) or (
                            total is not None and (page - 1) * self.page_size < total
                        ):
                            raise RuntimeError(
                                f"poly incomplete list at page {page}: empty records while pages={pages} total={total}"
                            )
                        break
                    page_ids = tuple(sorted(text(row.get("productId")) for row in records if isinstance(row, dict)))
                    if page_ids in seen_pages:
                        raise RuntimeError(f"poly repeated page {page} city={city_name!r} keyword={keyword!r}")
                    seen_pages.add(page_ids)
                    for record in records:
                        if not isinstance(record, dict) or not record.get("productId"):
                            self.log.warning("poly malformed list record page=%s", page)
                            continue
                        item = self.raw_item(record, city=city_name)
                        if item.source_id in seen_items:
                            continue
                        seen_items.add(item.source_id)
                        yield item
                    if pages is not None and page >= pages:
                        if total is not None and (page - 1) * self.page_size + len(records) < total:
                            raise RuntimeError(
                                f"poly incomplete list at page {page}: declared pages={pages} but total={total}"
                            )
                        break
                    if total is not None and page * self.page_size >= total:
                        break
                    if pages is None and total is None and len(records) < self.page_size:
                        break
                    page += 1

    @staticmethod
    def ticket_tiers(show: dict, prices: dict) -> list[dict]:
        """Merge grade metadata without collapsing multiple policies for the same grade."""
        policy_rows = show.get("ticketPriceList")
        grade_rows = prices.get("priceDtos")
        rows = [row for row in policy_rows if isinstance(row, dict)] if isinstance(policy_rows, list) else []
        grades = [row for row in grade_rows if isinstance(row, dict)] if isinstance(grade_rows, list) else []
        grade_map = {text(row.get("ticketPriceId")): row for row in grades}
        represented = {text(row.get("priceId")) for row in rows}
        combined = [(row, grade_map.get(text(row.get("priceId")), {})) for row in rows]
        combined.extend(({}, grade) for grade in grades if text(grade.get("ticketPriceId")) not in represented)
        result, seen = [], set()
        for index, (policy, grade) in enumerate(combined):
            row = {**grade, **policy}
            price_id = text(row.get("priceId") or row.get("ticketPriceId"))
            identity = [price_id, text(row.get("saleclassId")), text(row.get("saleclassLevelId"))]
            # Price IDs can repeat across promotional policies. Keep every distinct row.
            fingerprint = repr(sorted(row.items()))
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            count = number(row.get("ticketCount"))
            ticket_count = (
                int(count)
                if count is not None and count > 0 and count.is_integer()
                else None
            )
            # The website renders price. In real discounted records actuallyPrice
            # still contains the undiscounted face value (100 vs displayed 70).
            price = number(row.get("price"))
            if price is not None and price < 0:
                price = None
            original = number(row.get("basisPrice"))
            if original is not None and original < 0:
                original = None
            names = [text(row.get(key)) for key in ("priceName", "ticketName", "priceWay", "priceGradeShow", "priceGrade", "discountDescribe")]
            names = list(dict.fromkeys(name for name in names if name))
            if price is not None:
                names.append(f"{price:g}元")
            if ticket_count is not None and ticket_count > 1:
                names.append(f"{ticket_count}人套票")
            name = " · ".join(names)
            instruction = "；".join(
                text(row.get(key))
                for key in ("discountDescribe", "giveAwayTicket", "instruction", "sign")
                if text(row.get(key))
            )
            discount_value = number(row.get("discount"))
            descriptor = f"{name} {instruction}"
            kind = "unknown"
            if "学生" in descriptor:
                kind = "student"
            elif (
                row.get("packages") is True
                or (ticket_count is not None and ticket_count > 1)
                or any(token in name for token in ("套票", "联票", "家庭票", "亲子票"))
            ):
                kind = "package"
            elif (
                (original is not None and price is not None and price < original)
                or (discount_value is not None and 0 < discount_value < 100)
                or bool(re.search(r"折|优惠|特惠|早鸟|惠民|公益|会员", descriptor))
            ):
                kind = "promotion"
            elif price is not None and price > 0 and (
                text(row.get("policyType")) == "01"
                or (grade and grade.get("packages") is False)
                or row.get("packages") is False
            ):
                kind = "standard"
            # Zero or missing prices must not be advertised as purchasable prices.
            status = (
                explicit_status(row)
                if price is not None and price > 0 and price_id
                else "unknown"
            )
            sku = ":".join(identity).rstrip(":") or f"row-{index}"
            if any(tier["sku_id"] == sku for tier in result):
                sku += f":{index}"
            result.append({
                "sku_id": sku, "name": name or "未命名票档", "price": price,
                "original_price": original, "status": status, "salable": status == "onsale",
                "ticket_count": ticket_count,
                "price_kind": kind, "raw": {"policy": policy, "grade": grade},
                "instruction": instruction,
            })
        return result

    async def enrich(self, client: httpx.AsyncClient, item: RawShowItem) -> RawShowItem:
        result = item.model_copy(deep=True)
        record = result.raw_payload.get("record", {})
        theater = text(record.get("theaterId")) or self.theatre_id
        metadata = {"description": "", "pictures": [], "detail_complete": False,
                    "ticket_sessions_requested": 0, "ticket_sessions_fetched": 0,
                    "ticket_sessions_failed": [], "theater_id": theater, "errors": []}
        result.raw_payload["detail"] = metadata
        detail, shows = {}, {}
        params = {"distributionSeriesId": "", "distributionChannelId": ""}
        for stage, path, query in [
            ("project", f"/good/project/detail/{item.source_id}", {**params, "source": "true"}),
            ("shows", f"/good/shows/{item.source_id}", params),
        ]:
            try:
                data = await self.api(client, "GET", path, theater=theater, params=query)
                if stage == "project":
                    if not data.get("productId") or text(data["productId"]) != item.source_id:
                        raise ValueError("missing or mismatched project productId")
                    detail = data
                else:
                    shows = data
            except (httpx.HTTPError, ValueError, RuntimeError, TypeError) as exc:
                metadata["errors"].append(f"{stage}: {exc}")
        if detail:
            result.title = text(detail.get("productName")) or result.title
            result.city = text(detail.get("cityName")) or result.city
            result.venue_name = text(detail.get("showPlaceName")) or result.venue_name
            result.venue_address = text(detail.get("showPlaceAddress")) or result.venue_address
            result.category = text(detail.get("productTypeName")) or result.category
            result.poster_url = text(detail.get("img")) or result.poster_url
            description_html = str(detail.get("projectDesp") or "")
            metadata["description"] = html_to_text(description_html)
            pictures = detail.get("projectImgs") or []
            images = DescriptionImages()
            images.feed(description_html)
            if isinstance(pictures, list):
                metadata["pictures"] = list(dict.fromkeys([text(p) for p in pictures if isinstance(p, str) and p] + images.urls))
            metadata.update(lat=number(detail.get("placeLatitudePoint")), lng=number(detail.get("placeLongitudePoint")),
                            theater_id=text(detail.get("theaterId")) or theater,
                            project=detail)
        sessions = shows.get("showInfoDetailList")
        if not isinstance(sessions, list):
            metadata["errors"].append("shows: missing showInfoDetailList")
            sessions = []
        elif not sessions:
            metadata["errors"].append("shows: no session dates or ticket tiers provided")
        result.sessions_raw = []
        for show in sessions:
            if not isinstance(show, dict):
                metadata["ticket_sessions_failed"].append({"show_id": "", "error": "invalid show record"})
                continue
            show_id = text(show.get("showId"))
            metadata["ticket_sessions_requested"] += 1
            prices = {}
            session_errors = []
            try:
                if not show_id:
                    raise ValueError("missing showId")
                prices = await self.api(client, "GET", f"/good/show/price/{show_id}", theater=text(show.get("theaterId")) or theater)
                if not isinstance(prices.get("priceDtos"), list) or not prices["priceDtos"]:
                    raise ValueError("missing or empty priceDtos")
            except (httpx.HTTPError, ValueError, RuntimeError, TypeError) as exc:
                session_errors.append(str(exc))
            # Validate both wire lists before merging: a valid policy must not hide a
            # malformed grade, and generated display IDs must not mask absent source IDs.
            for key, rows, id_key in [
                ("ticketPriceList", show.get("ticketPriceList"), "priceId"),
                ("priceDtos", prices.get("priceDtos"), "ticketPriceId"),
            ]:
                if rows is None and key == "ticketPriceList":
                    continue  # Grade-only tickets remain valid when no policy is supplied.
                if not isinstance(rows, list):
                    session_errors.append(f"{key}: expected array")
                    continue
                for index, row in enumerate(rows):
                    amount = number(row.get("price")) if isinstance(row, dict) else None
                    if not isinstance(row, dict) or not text(row.get(id_key)) or amount is None or amount < 0:
                        session_errors.append(f"{key}[{index}]: invalid ticket ID or price")
            tiers = self.ticket_tiers(show, prices)
            if not tiers:
                session_errors.append("no ticket tiers provided")
            start_time = timestamp(show.get("happenTime"), text(show.get("showTime")))
            if not start_time:
                metadata["errors"].append(f"show {show_id}: missing reliable session date")
                session_errors.append("missing reliable session date")
            if session_errors:
                metadata["ticket_sessions_failed"].append({"show_id": show_id, "error": "; ".join(session_errors)})
            else:
                metadata["ticket_sessions_fetched"] += 1
            result.sessions_raw.append({
                "id": show_id, "name": text(show.get("showTime") or show.get("showNameLabel")),
                "start_time": start_time,
                "status": explicit_status(show), "ticket_tiers": tiers,
                "raw": show,
            })
        dates = [session["start_time"] for session in result.sessions_raw if session["start_time"]]
        if dates:
            result.start_time_raw = min(dates)
            if len(dates) == len(result.sessions_raw) and not metadata["errors"]:
                result.end_time_raw = max(dates)
        ended = str(shows.get("productStatus")) == "07"
        period_end = project_range_end(detail.get("showStartToEndTime"))
        if period_end and (ended or result.end_time_raw):
            result.end_time_raw = max(result.end_time_raw, period_end)
        states = [session["status"] for session in result.sessions_raw]
        result.status_raw = "ended" if ended else "onsale" if "onsale" in states else "sold_out" if states and all(state == "sold_out" for state in states) else "unknown"
        metadata["detail_complete"] = not metadata["errors"] and not metadata["ticket_sessions_failed"]
        return result


class ZhongshanCrawler(PolyCrawler):
    source = SourcePlatform.FCCHBJ
    origin = "https://fcchbj.polyt.cn"
    theatre_id = "683"
    theatre_city = ("北京", "110100")

    async def list_project_cities(self, client: httpx.AsyncClient) -> list[tuple[str, str]]:
        """Verify the theatre's city through its own public shop details."""
        info = await self.api(client, "GET", "/good/shop/info")
        if text(info.get("theaterId")) != self.theatre_id:
            raise ValueError("中山公园音乐堂官网返回了不匹配的剧院编号")
        address = info.get("detailAddress")
        if not isinstance(address, str) or not text(address).startswith("北京市"):
            raise ValueError("中山公园音乐堂官网未确认北京市地址")
        return [self.theatre_city]
