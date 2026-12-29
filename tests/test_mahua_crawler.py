import copy
import json
from importlib import import_module
from pathlib import Path

import httpx
import pytest

from app.core.config import AppConfig
from app.models import SourcePlatform

FIXTURES = Path(__file__).parent / "fixtures/public_sources/mahua"


def fixture(name):
    path = FIXTURES / name
    return json.loads(path.read_text()) if path.suffix == ".json" else path.read_text()


def crawler():
    cls = import_module("app.crawlers.mahua.crawler").MahuaCrawler
    config = AppConfig()
    config.crawl.request_delay_seconds = 0
    config.crawl.detail_retry_attempts = 1
    return cls(None, config)


@pytest.mark.asyncio
async def test_public_city_and_list_contracts_are_anonymous():
    calls = []

    def serve(request):
        calls.append((request.url.path, dict(request.url.params)))
        assert "cookie" not in request.headers
        if request.url.path == "/home":
            return httpx.Response(200, text=fixture("home.html"))
        assert request.url.path == "/search/search_drama_list"
        return httpx.Response(200, json=fixture("list.json"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        c = crawler()
        assert await c.list_project_cities(client) == [("北京", "52"), ("上海", "321")]
        items = [i async for i in c.iter_list(client, cities=["北京"], keywords=[], max_pages=1, category="")]

    assert calls == [("/home", {}), ("/search/search_drama_list", {"city_id": "52"})]
    assert len(items) == 1
    item = items[0]
    assert item.source is SourcePlatform.MAHUA
    assert item.source_id == "52:5:389"
    assert item.city == "北京"
    assert item.title.startswith("【地质礼堂】")
    assert item.raw_payload["record"]["theater_name"] == "地质礼堂开心麻花剧场"


@pytest.mark.asyncio
async def test_detail_contract_preserves_sessions_and_derives_ticket_status():
    calls = []

    def serve(request):
        calls.append(request.url.path)
        if request.url.path.startswith("/drama/drama_cycle_detail/"):
            return httpx.Response(200, text=fixture("detail.html"))
        assert request.url.path == "/ticket/get_seat_tickets"
        return httpx.Response(200, json=fixture("seat.json"))

    record = copy.deepcopy(fixture("list.json")["data"][0])
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        item = crawler().parse_record(record, city="北京")
        item = await crawler().enrich(client, item)

    assert calls == [
        "/drama/drama_cycle_detail/5_52_389.html",
        "/ticket/get_seat_tickets",
        "/ticket/get_seat_tickets",
    ]
    assert item.venue_name == "地质礼堂开心麻花剧场"
    assert len(item.sessions_raw) == 2
    assert item.sessions_raw[0]["status"] == "onsale"
    assert item.sessions_raw[0]["ticket_tiers"][0]["price"] == 180.0
    assert item.sessions_raw[0]["ticket_tiers"][1]["status"] == "sold_out"
    assert item.raw_payload["detail"]["detail_complete"] is True


@pytest.mark.asyncio
async def test_non_beijing_city_is_supported_without_login():
    def serve(request):
        if request.url.path == "/home":
            return httpx.Response(200, text=fixture("home.html"))
        return httpx.Response(200, json={"status": "202", "data": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        items = [i async for i in crawler().iter_list(client, cities=["上海"], keywords=[], max_pages=0, category="")]
    assert items == []
