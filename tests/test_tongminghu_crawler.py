"""通明湖中演大剧院公开 CYY API 回归。"""
import copy
import json
from importlib import import_module
from pathlib import Path

import httpx
import pytest

from app.core.config import AppConfig

FIXTURES = Path(__file__).parent / "fixtures/public_sources/tongminghu"


def fixture(name):
    path = FIXTURES / name
    if path.suffix == ".json":
        return json.loads(path.read_text())
    return path.read_text()


def crawler():
    cls = import_module("app.crawlers.tongminghu.crawler").TongminghuCrawler
    config = AppConfig()
    config.crawl.request_delay_seconds = 0
    config.crawl.detail_retry_attempts = 1
    return cls(None, config)


def _assert_headers(request):
    assert request.headers["product"] == "CYY"
    assert request.headers["terminal-src"] == "H5"
    assert request.headers["platform"] == "H5"
    assert request.headers["version"] == "4.8.0"
    assert request.headers["src"] == "H5"


@pytest.mark.asyncio
async def test_list_filters_tongminghu_venue_and_preserves_source_identity():
    def serve(request):
        _assert_headers(request)
        assert request.url.path.endswith("/show_list/search")
        assert request.url.params["keyword"] == "通明湖"
        return httpx.Response(200, json=fixture("list.json"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        items = [i async for i in crawler().iter_list(client, cities=["北京"], keywords=[], max_pages=1, category="")]
    assert len(items) == 1
    item = items[0]
    assert item.source.value == "tongminghu"
    assert item.source_id == "show-1"
    assert item.city == "北京"
    assert item.venue_name == "通明湖中演大剧院"
    assert item.category == "话剧"


@pytest.mark.asyncio
async def test_non_beijing_task_skips_without_request():
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: pytest.fail("unexpected request"))) as client:
        assert [i async for i in crawler().iter_list(client, cities=["上海"], keywords=[], max_pages=1, category="")] == []


def detail_transport(*, fail_dynamic=False):
    def serve(request):
        path = request.url.path
        if "piaoxingqiu.com" in request.url.host:
            _assert_headers(request)
        if path.endswith("show_static_data/show-1"):
            return httpx.Response(200, json=fixture("static.json"))
        if path.endswith("sessions_static_data"):
            return httpx.Response(200, json=fixture("sessions_static.json"))
        if path.endswith("sessions_dynamic_data"):
            if fail_dynamic:
                return httpx.Response(503)
            return httpx.Response(200, json=fixture("sessions_dynamic.json"))
        if path.endswith("seat_plans_static_data"):
            return httpx.Response(200, json=fixture("prices.json"))
        if path.endswith("seat_plans_dynamic_data"):
            return httpx.Response(200, json=fixture("price_dynamic.json"))
        if path.endswith("show-1.content"):
            return httpx.Response(200, text=fixture("content.content"))
        raise AssertionError(request.url)
    return httpx.MockTransport(serve)


@pytest.mark.asyncio
async def test_enriches_sessions_prices_and_content():
    c = crawler()
    item = c.parse_record(fixture("list.json")["data"]["searchData"][0])
    async with httpx.AsyncClient(transport=detail_transport()) as client:
        item = await c.enrich(client, item)
    assert item.venue_address.startswith("北京市")
    assert len(item.sessions_raw) == 1
    session = item.sessions_raw[0]
    assert session["start_time"] == "2027-01-08 19:30:00"
    tiers = {t["sku_id"]: t for t in session["ticket_tiers"]}
    assert tiers["tier-98"]["status"] == "sold_out"
    assert tiers["tier-180"]["status"] == "onsale"
    assert tiers["tier-180"]["salable"] is True
    assert item.raw_payload["detail"]["description"] == "通明湖中演大剧院公开演出介绍。"
    assert item.raw_payload["detail"]["pictures"] == ["https://cdn.ticketmars.com/content-image.jpg"]
    assert item.raw_payload["detail"]["detail_complete"] is True


@pytest.mark.asyncio
async def test_dynamic_session_failure_keeps_result_pending():
    c = crawler()
    item = c.parse_record(fixture("list.json")["data"]["searchData"][0])
    async with httpx.AsyncClient(transport=detail_transport(fail_dynamic=True)) as client:
        item = await c.enrich(client, item)
    detail = item.raw_payload["detail"]
    assert detail["detail_complete"] is False
    assert detail["ticket_sessions_failed"]


@pytest.mark.parametrize(
    ("fields", "expected_count", "expected_kind"),
    [({"unitQty": 1}, 1, "standard"), ({"isCombo": True, "unitQty": 1}, 1, "package"), ({"isCombo": True, "unitQty": 2}, 2, "package")],
)
def test_ticket_tier_kind_and_count_are_explicit(fields, expected_count, expected_kind):
    raw = {"seatPlanId": "tier", "seatPlanName": "100元", "originalPrice": 100, "isCombo": False}
    raw.update(fields)
    tier = crawler()._tier(raw, {"canBuyCount": 999999, "saleStarted": True})
    assert tier["ticket_count"] == expected_count
    assert tier["price_kind"] == expected_kind


@pytest.mark.asyncio
async def test_incomplete_list_page_is_rejected():
    data = fixture("list.json")
    data["data"]["isLastPage"] = False
    data["data"]["pagination"]["total"] = 40
    data["data"]["searchData"] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=data))) as client:
        with pytest.raises(RuntimeError, match="分页不完整"):
            _ = [i async for i in crawler().iter_list(client, cities=["北京"], keywords=[], max_pages=0, category="")]
