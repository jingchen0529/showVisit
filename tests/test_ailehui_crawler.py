import copy
import json
from importlib import import_module
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

from app.core.config import AppConfig
from app.models import SourcePlatform

FIXTURES = Path(__file__).parent / "fixtures/public_sources/ailehui"


def fixture(name):
    path = FIXTURES / name
    return json.loads(path.read_text()) if path.suffix == ".json" else path.read_text()


def crawler():
    cls = import_module("app.crawlers.ailehui.crawler").AilehuiCrawler
    config = AppConfig()
    config.crawl.request_delay_seconds = 0
    config.crawl.detail_retry_attempts = 1
    config.sources.ailehui.base_url = "http://ayhyskj.goupiaotong.cn"
    return cls(None, config)


@pytest.mark.asyncio
async def test_list_reads_only_upcoming_events_and_filters_city_and_keyword():
    calls = []

    def serve(request):
        calls.append((request.url.path, dict(request.url.params)))
        assert "cookie" not in request.headers
        if request.url.params.get("page") == "2":
            return httpx.Response(200, text=fixture("list_page2.html"))
        return httpx.Response(200, text=fixture("list.html"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        items = [
            item
            async for item in crawler().iter_list(
                client, cities=["北京"], keywords=["新年"], max_pages=0, category=""
            )
        ]

    assert calls == [
        ("/index.html", {"Venueid": "1181", "page": "1"}),
        ("/index.html", {"Venueid": "1181", "page": "2"}),
    ]
    assert len(items) == 1
    assert items[0].source is SourcePlatform.AILEHUI
    assert items[0].source_id == "90001"
    assert items[0].city == "北京"
    assert items[0].venue_name == "三里屯·爱乐汇艺术空间-时空剧场"
    assert items[0].price_raw == "180.00元起"
    assert items[0].url == "https://www.goupiaotong.cn/Product/90001.shtml"


@pytest.mark.asyncio
async def test_detail_reads_all_sessions_and_public_price_tiers():
    calls = []
    prices = fixture("prices.json")

    def serve(request):
        calls.append((request.method, str(request.url)))
        if request.method == "GET":
            assert request.url.host == "www.goupiaotong.cn"
            return httpx.Response(200, text=fixture("detail.html"))
        assert request.url.path == "/Product/getPricList"
        values = parse_qs(request.content.decode())
        start = values["producttime"][0]
        return httpx.Response(200, json=prices[start])

    record = {
        "source_id": "90001",
        "url": "https://www.goupiaotong.cn/Product/90001.shtml",
        "title": "【北京】爱乐汇新年音乐会",
        "poster": "https://img.example.test/ailehui-1.jpg",
        "text": "场馆：三里屯·爱乐汇艺术空间-时空剧场 票价：¥180.00 起",
    }
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        item = crawler().parse_record(copy.deepcopy(record))
        item = await crawler().enrich(client, item)

    assert [method for method, _ in calls] == ["GET", "POST", "POST"]
    assert item.venue_name == "三里屯·爱乐汇艺术空间-时空剧场"
    assert item.poster_url == "https://img.example.test/detail-poster.jpg"
    assert len(item.sessions_raw) == 2
    assert item.sessions_raw[0]["start_time"] == "2099-01-01 19:30"
    assert item.sessions_raw[0]["status"] == "onsale"
    assert item.sessions_raw[0]["ticket_tiers"][1]["price_kind"] == "promotion"
    assert item.sessions_raw[1]["ticket_tiers"][0]["price_kind"] == "student"
    assert item.status_raw == "onsale"
    assert item.price_raw == "180-380元"
    assert item.raw_payload["detail"]["detail_complete"] is True


@pytest.mark.asyncio
async def test_missing_price_response_keeps_item_pending():
    def serve(request):
        if request.method == "GET":
            return httpx.Response(200, text=fixture("detail.html"))
        return httpx.Response(200, json={"code": 1, "list": []})

    record = {"source_id": "90001", "title": "【北京】爱乐汇新年音乐会", "text": "场馆：时空剧场"}
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        item = await crawler().enrich(client, crawler().parse_record(record))

    detail = item.raw_payload["detail"]
    assert detail["detail_complete"] is False
    assert detail["ticket_sessions_fetched"] == 0
    assert len(detail["ticket_sessions_failed"]) == 2
    assert len(item.sessions_raw) == 2
