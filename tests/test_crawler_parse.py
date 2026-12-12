"""不启浏览器：只测各策略的 API 记录解析。"""

import asyncio
import json
import re
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.async_api import Error as PlaywrightError

from app.browser.captcha.base import CaptchaSolveResult
from app.core.config import AppConfig
from app.crawlers.damai import DamaiCrawler
from app.crawlers.damai.crawler import _SearchAjaxError
from app.crawlers.maoyan import MaoyanCrawler
import app.crawlers.maoyan.crawler as maoyan_crawler_module
from app.models import RawShowItem, SourcePlatform
from app.pipeline.normalize import _fallback_source_id
from app.repositories.meta_repo import MetaRepository
import app.utils.identity as identity_utils


class _DummySession:
    pass


def _api_response(
    body: str,
    *,
    status: int = 200,
    headers: dict[str, str] | None = None,
    url: str = "https://search.damai.cn/searchajax.html",
):
    return SimpleNamespace(
        ok=200 <= status < 300,
        status=status,
        headers=headers or {"content-type": "application/json"},
        url=url,
        text=AsyncMock(return_value=body),
        dispose=AsyncMock(),
    )


def _page_with_api(*responses, city="北京"):
    request_get = AsyncMock(side_effect=list(responses))
    return SimpleNamespace(
        url=f"https://search.damai.cn/search.htm?cty={city}",
        context=SimpleNamespace(request=SimpleNamespace(get=request_get)),
        evaluate=AsyncMock(
            side_effect=RuntimeError("page execution context unavailable")
        ),
        wait_for_timeout=AsyncMock(),
    )


def test_damai_record_to_raw():
    c = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    rec = {
        "projectid": "999",
        "nameNoHtml": "某音乐节",
        "venue": "上海 | 世博公园",
        "priceStr": "199-999",
        "showtime": "2026.09.01",
        "cityname": "上海",
        "categoryName": "音乐节",
        "verticalPic": "https://example.com/a.jpg",
    }
    item = c._record_to_raw(rec, city="上海", from_api=True)
    assert item is not None
    assert item.source_id == "999"
    assert item.title == "某音乐节"
    assert item.city == "上海"
    assert "detail.damai.cn" in item.url


def test_damai_skips_merchandise_mixed_into_performance_results():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    item = crawler._record_to_raw(
        {
            "projectid": "1065385649255",
            "nameNoHtml": "薛之谦-万兽之王巡回演唱会-官方荧光棒",
            "categoryid": 51,
            "categoryname": "其他",
            "venue": "演出场馆地址待定",
        },
        city="北京",
        from_api=True,
    )

    assert item is None


def test_damai_keeps_non_merchandise_other_category():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    item = crawler._record_to_raw(
        {
            "projectid": "other-event",
            "nameNoHtml": "城市文化特别活动",
            "categoryid": 51,
            "categoryname": "其他",
        },
        city="北京",
        from_api=True,
    )

    assert item is not None


def test_maoyan_record_to_raw():
    c = MaoyanCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    rec = {
        "performanceId": 888,
        "performanceName": "话剧·雷雨",
        "shopName": "天桥艺术中心",
        "cityName": "北京",
        "minPrice": 180,
        "maxPrice": 680,
        "showTime": "2026-10-01 19:30",
        "saleStatus": "在售",
    }
    item = c._record_to_raw(rec, city="北京", from_api=True)
    assert item is not None
    assert item.source_id == "888"
    assert item.title == "话剧·雷雨"
    assert "180" in item.price_raw


def test_damai_missing_platform_id_uses_shared_sha256_fallback():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    item = crawler._record_to_raw(
        {
            "nameNoHtml": "无 ID 大麦演出",
            "venue": "北京 | 稳定剧场",
            "showtime": "9月1日 19:30",
        },
        city="北京",
        from_api=True,
    )

    assert item is not None
    assert item.source_id == _fallback_source_id(item)
    assert re.fullmatch(r"unknown-[0-9a-f]{64}", item.source_id)


def test_maoyan_missing_platform_id_uses_shared_sha256_fallback():
    crawler = MaoyanCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    item = crawler._record_to_raw(
        {
            "performanceName": "无 ID 猫眼演出",
            "shopName": "稳定剧场",
            "showTime": "9月1日 19:30",
        },
        city="北京",
        from_api=True,
    )

    assert item is not None
    assert item.source_id == _fallback_source_id(item)
    assert re.fullmatch(r"unknown-[0-9a-f]{64}", item.source_id)


def test_damai_relative_api_url_matches_dom_absolute_url_fallback():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    item = crawler._record_to_raw(
        {
            "nameNoHtml": "相对链接大麦演出",
            "venue": "稳定剧场",
            "showtime": "2030-09-01 19:30",
            "projectLink": "/no-id",
        },
        city="北京",
        from_api=True,
    )

    assert item is not None
    assert item.source_id == crawler._fallback_id(
        item.title,
        item.venue_name,
        item.start_time_raw,
        "https://detail.damai.cn/no-id",
    )


def test_maoyan_relative_api_url_matches_dom_absolute_url_fallback():
    crawler = MaoyanCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    item = crawler._record_to_raw(
        {
            "performanceName": "相对链接猫眼演出",
            "shopName": "稳定剧场",
            "showTime": "2030-09-01 19:30",
            "detailUrl": "#/detail/no-id",
        },
        city="北京",
        from_api=True,
    )

    assert item is not None
    assert item.source_id == crawler._fallback_id(
        item.title,
        item.venue_name,
        item.start_time_raw,
        "https://show.maoyan.com/qqw#/detail/no-id",
    )


@pytest.mark.parametrize(
    ("source", "raw_url", "expected"),
    [
        ("damai", "//detail.damai.cn/no-id", "https://detail.damai.cn/no-id"),
        ("damai", "?item=no-id", "https://detail.damai.cn/?item=no-id"),
        ("damai", "#tickets", "https://detail.damai.cn/#tickets"),
        ("maoyan", "//show.maoyan.com/no-id", "https://show.maoyan.com/no-id"),
        ("maoyan", "?item=no-id", "https://show.maoyan.com/qqw?item=no-id"),
        (
            "maoyan",
            "#/detail/no-id",
            "https://show.maoyan.com/qqw#/detail/no-id",
        ),
        (
            "damai",
            "https://other.example/no-id?x=1#ticket",
            "https://other.example/no-id?x=1#ticket",
        ),
    ],
)
def test_identity_url_canonicalizes_basic_platform_forms(source, raw_url, expected):
    assert identity_utils.canonical_identity_url(source, raw_url) == expected


@pytest.mark.parametrize(
    ("category", "category_id"),
    [
        ("", 0),
        ("演唱会", 1),
        ("话剧音乐剧", 4),
        ("音乐节", 10),
        ("戏曲艺术", 3),
        ("沉浸剧场", 14),
        ("Livehouse", 17),
        ("其他", 8),
    ],
)
def test_maoyan_category_is_added_to_channel_payload(category, category_id):
    crawler = MaoyanCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    payload = crawler._build_channel_payload(2, crawler._category_id(category))

    assert payload["categoryId"] == category_id
    assert payload["pageNo"] == 2


def test_maoyan_channel_payload_empty_category_targets_all():
    crawler = MaoyanCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    payload = crawler._build_channel_payload(1, crawler._category_id(""))

    assert payload["categoryId"] == 0


def test_maoyan_rejects_unknown_category():
    crawler = MaoyanCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="unknown maoyan category"):
        crawler._category_id("不存在")


def test_maoyan_reads_category_from_live_response_field():
    crawler = MaoyanCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    item = crawler._record_to_raw(
        {"performanceId": 1, "name": "某演出", "cornerDisplayName": "沉浸剧场"},
        city="北京",
        from_api=True,
    )

    assert item is not None
    assert item.category == "沉浸剧场"


def test_maoyan_channel_record_extracts_full_fields():
    crawler = MaoyanCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    payload = {
        "success": True,
        "data": [
            {
                "itemType": 2,
                "itemInfo": {"rankInfo": {"title": "音乐现场热销榜"}},
            },
            {
                "itemType": 1,
                "itemInfo": {
                    "projectInfo": {
                        "projectId": 495220,
                        "name": "黎明ROBBABA演唱会2026 - 北京站",
                        "shopName": "国家体育馆",
                        "cityName": "北京",
                        "priceInfo": {
                            "minPrice": "588",
                            "maxPrice": "1688",
                            "priceDisplayText": "¥588起",
                        },
                        "showTimeRange": "2026.09.12 19:30 周六",
                        "posterUrl": "https://p1.pipi.cn/poster.jpg",
                        "celebrityList": ["黎明"],
                        "categoryId": 1,
                        "jumpDetailUrl": "https://show.maoyan.com/qqw#/detail/495220?isNewPage=true&categoryId=1",
                    }
                },
            },
        ],
        "paging": {"pageNo": 1, "pageSize": 20, "hasMore": False},
    }

    records = crawler._extract_channel_records(payload["data"])
    assert len(records) == 1

    item = crawler._record_to_raw(records[0], city="北京", from_api=True)

    assert item is not None
    assert item.source_id == "495220"
    assert item.title == "黎明ROBBABA演唱会2026 - 北京站"
    assert item.artists == ["黎明"]
    assert item.price_raw == "588-1688"
    assert item.url == "https://show.maoyan.com/qqw#/detail/495220?isNewPage=true&categoryId=1"
    assert item.category == "演唱会"


def _maoyan_detail_payload(project_id, *, sale_status=3, button="立即购票"):
    return {
        "success": True,
        "data": {
            "baseProjectVO": {
                "performanceId": int(project_id),
                "name": f"项目 {project_id}",
                "saleStatus": sale_status,
                "buttonContext": {"code": 11, "message": button},
                "lowestPrice": "588.0",
            },
            "shopVO": {
                "shopName": "国家体育馆",
                "address": "天辰东路9号",
                "lat": 39.996339,
                "lng": 116.390734,
            },
            "priceVO": {"sellPriceList": ["588", "1688"]},
            "projectParticularsVO": {"detail": "<p><img src=\"x.jpg\"></p>"},
            "contentVO": {"celebrityList": [{"celebrityName": "黎明"}]},
        },
    }


@pytest.mark.asyncio
async def test_maoyan_crawl_enriches_detail_fields(monkeypatch):
    events: list[str] = []
    _install_maoyan_channel(
        monkeypatch,
        [
            _maoyan_page(
                {"projectId": 1001, "name": "演出一"},
                {"projectId": 1002, "name": "演出二"},
                has_more=False,
            )
        ],
    )

    async def fake_detail(_self, _page, url):
        project_id = re.search(r"projectId=(\d+)", url).group(1)
        events.append(f"detail:{project_id}")
        # 7 = 未确证语义，断言按 unknown 透传
        sale_status = 3 if project_id == "1001" else 7
        button = "立即购票" if project_id == "1001" else ""
        return {
            "status": 200,
            "text": json.dumps(
                _maoyan_detail_payload(
                    project_id, sale_status=sale_status, button=button
                )
            ),
        }

    monkeypatch.setattr(MaoyanCrawler, "_fetch_detail", fake_detail)
    crawler = _maoyan_crawler()
    crawler.config.crawl.enrich_detail = True

    items = await crawler._crawl_city_keyword(object(), "北京", "", 1, "演唱会")

    assert events == ["detail:1001", "detail:1002"]
    assert [item.status_raw for item in items] == ["在售", "saleStatus7"]
    assert items[0].venue_address == "天辰东路9号"
    assert items[0].artists == ["黎明"]
    assert items[0].raw_payload["detail"]["lat"] == 39.996339
    assert items[0].raw_payload["detail"]["lng"] == 116.390734
    assert items[0].raw_payload["detail"]["detail_complete"] is True
    assert items[0].raw_payload["detail"]["price_raw"] == "588-1688"


@pytest.mark.asyncio
async def test_maoyan_detail_failure_keeps_list_fields(monkeypatch):
    _install_maoyan_channel(
        monkeypatch,
        [
            _maoyan_page(
                {"projectId": 2001, "name": "演出A", "priceRange": "80-180"},
                has_more=False,
            )
        ],
    )

    async def failing_detail(_self, _page, _url):
        raise RuntimeError("network down")

    monkeypatch.setattr(MaoyanCrawler, "_fetch_detail", failing_detail)
    crawler = _maoyan_crawler()
    crawler.config.crawl.enrich_detail = True

    items = await crawler._crawl_city_keyword(object(), "北京", "", 1, "演唱会")

    assert len(items) == 1
    assert items[0].status_raw == ""
    assert items[0].price_raw == "80-180"
    assert "detail" not in items[0].raw_payload


@pytest.mark.asyncio
async def test_maoyan_enrich_disabled_skips_detail_requests(monkeypatch):
    _install_maoyan_channel(
        monkeypatch,
        [_maoyan_page({"projectId": 3001, "name": "演出"}, has_more=False)],
    )

    async def forbidden(_self, _page, _url):
        raise AssertionError("detail must not be fetched when enrich is off")

    monkeypatch.setattr(MaoyanCrawler, "_fetch_detail", forbidden)

    items = await _maoyan_crawler()._crawl_city_keyword(object(), "北京", "", 1, "演唱会")

    assert len(items) == 1



def _maoyan_date_card_cards():
    """《城南旧事》projectId=494838 的真实 dateCard 响应形状（6 场）。"""
    return [
        {
            "day": 1792425600000,
            "minSellPrice": 40,
            "dateStatusTag": 6,
            "performances": [{"showId": 3678034, "showTime": "19:30"}],
        },
        {
            "day": 1792512000000,
            "minSellPrice": 40,
            "dateStatusTag": 6,
            "performances": [{"showId": 3680406, "showTime": "19:30"}],
        },
        {
            "day": 1792598400000,
            "minSellPrice": 40,
            "dateStatusTag": 6,
            "performances": [{"showId": 3680407, "showTime": "19:30"}],
        },
        {
            "day": 1797264000000,
            "minSellPrice": 40,
            "dateStatusTag": 6,
            "performances": [{"showId": 3680408, "showTime": "19:30"}],
        },
        {
            "day": 1797350400000,
            "minSellPrice": 40,
            "dateStatusTag": 6,
            "performances": [{"showId": 3680409, "showTime": "19:30"}],
        },
        {
            "day": 1797436800000,
            "minSellPrice": 40,
            "dateStatusTag": 6,
            "performances": [{"showId": 3680410, "showTime": "19:30"}],
        },
    ]


@pytest.mark.asyncio
async def test_maoyan_date_card_fills_six_sessions(monkeypatch):
    """多场次项目：dateCard 补出 6 个具体演出时间（客户反馈的真实场景）。"""
    _install_maoyan_channel(
        monkeypatch,
        [
            _maoyan_page(
                {"projectId": 494838, "name": "话剧·城南旧事"},
                has_more=False,
            )
        ],
    )

    async def fake_detail(_self, _page, _url):
        return {"status": 200, "text": json.dumps(_maoyan_detail_payload("494838"))}

    async def fake_date_card(_self, _page, _url, project_id):
        assert project_id == "494838"
        return {
            "status": 200,
            "text": json.dumps(
                {
                    "success": True,
                    "data": {
                        "projectId": 494838,
                        "hasMore": False,
                        "cardInfo": _maoyan_date_card_cards(),
                    },
                    "error": None,
                }
            ),
        }

    monkeypatch.setattr(MaoyanCrawler, "_fetch_detail", fake_detail)
    monkeypatch.setattr(MaoyanCrawler, "_fetch_date_card", fake_date_card)
    crawler = _maoyan_crawler()
    crawler.config.crawl.enrich_detail = True

    items = await crawler._crawl_city_keyword(object(), "北京", "", 1, "演唱会")

    assert len(items) == 1
    sessions = items[0].sessions_raw
    assert len(sessions) == 6
    assert [s["start_time"] for s in sessions] == [
        "2026-10-20 19:30",
        "2026-10-21 19:30",
        "2026-10-22 19:30",
        "2026-12-15 19:30",
        "2026-12-16 19:30",
        "2026-12-17 19:30",
    ]
    assert sessions[0]["date_key"] == "20261020"
    assert sessions[0]["session_id"] == "3678034"
    # 票档需登录态接口：刻意留空，票价保持演出级（详情 priceVO）。
    assert sessions[0]["ticket_tiers"] == []
    assert sessions[0]["min_price"] == 40.0


@pytest.mark.asyncio
async def test_maoyan_date_card_single_session_keeps_one_record(monkeypatch):
    """单场次项目 dateCard 返回 data=null，不补场次也不报错。"""
    _install_maoyan_channel(
        monkeypatch,
        [_maoyan_page({"projectId": 495220, "name": "黎明演唱会"}, has_more=False)],
    )

    async def fake_detail(_self, _page, _url):
        return {"status": 200, "text": json.dumps(_maoyan_detail_payload("495220"))}

    async def fake_date_card(_self, _page, _url, _project_id):
        return {"status": 200, "text": json.dumps({"success": True, "data": None})}

    monkeypatch.setattr(MaoyanCrawler, "_fetch_detail", fake_detail)
    monkeypatch.setattr(MaoyanCrawler, "_fetch_date_card", fake_date_card)
    crawler = _maoyan_crawler()
    crawler.config.crawl.enrich_detail = True

    items = await crawler._crawl_city_keyword(object(), "北京", "", 1, "演唱会")

    assert len(items) == 1
    assert items[0].sessions_raw == []


@pytest.mark.asyncio
async def test_maoyan_date_card_failure_does_not_block_detail(monkeypatch):
    """dateCard 抛异常时详情富化结果仍保留，场次回退为空。"""
    _install_maoyan_channel(
        monkeypatch,
        [_maoyan_page({"projectId": 5001, "name": "演出X"}, has_more=False)],
    )

    async def fake_detail(_self, _page, _url):
        return {"status": 200, "text": json.dumps(_maoyan_detail_payload("5001"))}

    async def failing_date_card(_self, _page, _url, _project_id):
        raise RuntimeError("dateCard network down")

    monkeypatch.setattr(MaoyanCrawler, "_fetch_detail", fake_detail)
    monkeypatch.setattr(MaoyanCrawler, "_fetch_date_card", failing_date_card)
    crawler = _maoyan_crawler()
    crawler.config.crawl.enrich_detail = True

    items = await crawler._crawl_city_keyword(object(), "北京", "", 1, "演唱会")

    assert len(items) == 1
    assert items[0].sessions_raw == []
    assert items[0].status_raw == "在售"
    assert items[0].raw_payload["detail"]["detail_complete"] is True


@pytest.mark.asyncio
async def test_maoyan_date_card_congestion_only_warns(monkeypatch):
    """dateCard 返回「前方拥堵」时只告警，不抛、不阻断。"""
    _install_maoyan_channel(
        monkeypatch,
        [_maoyan_page({"projectId": 5002, "name": "演出Y"}, has_more=False)],
    )

    async def fake_detail(_self, _page, _url):
        return {"status": 200, "text": json.dumps(_maoyan_detail_payload("5002"))}

    async def congested_date_card(_self, _page, _url, _project_id):
        return {
            "status": 200,
            "text": json.dumps(
                {"success": False, "data": None, "error": {"code": 500, "message": "前方拥堵 请稍后重试"}}
            ),
        }

    monkeypatch.setattr(MaoyanCrawler, "_fetch_detail", fake_detail)
    monkeypatch.setattr(MaoyanCrawler, "_fetch_date_card", congested_date_card)
    crawler = _maoyan_crawler()
    crawler.config.crawl.enrich_detail = True

    items = await crawler._crawl_city_keyword(object(), "北京", "", 1, "演唱会")

    assert len(items) == 1
    assert items[0].sessions_raw == []
    assert items[0].status_raw == "在售"


def test_maoyan_parse_date_card_shapes():
    """纯函数层：多场次 / 单天多场 / data=null / 非法输入。"""
    from app.crawlers.maoyan.detail import (
        date_card_has_more,
        parse_maoyan_date_card,
    )

    sessions = parse_maoyan_date_card({"cardInfo": _maoyan_date_card_cards()})
    assert len(sessions) == 6
    assert sessions[0]["start_time"] == "2026-10-20 19:30"
    assert sessions[-1]["start_time"] == "2026-12-17 19:30"

    # 单天多场：同一天两个 showTime
    multi = parse_maoyan_date_card(
        {
            "cardInfo": [
                {
                    "day": 1792425600000,
                    "performances": [
                        {"showId": 1, "showTime": "14:00"},
                        {"showId": 2, "showTime": "19:30"},
                    ],
                }
            ]
        }
    )
    assert [s["start_time"] for s in multi] == ["2026-10-20 14:00", "2026-10-20 19:30"]

    # data=null（单场次）/ 缺 cardInfo / 非字典 → 空
    assert parse_maoyan_date_card(None) == []
    assert parse_maoyan_date_card({"cardInfo": None}) == []
    assert parse_maoyan_date_card({"hasMore": False}) == []

    # hasMore 只做标记
    assert date_card_has_more({"hasMore": True}) is True
    assert date_card_has_more({"hasMore": False}) is False
    assert date_card_has_more(None) is False

class _MaoyanChannelResponse:
    def __init__(self, payload, *, status_code=200):
        self.status_code = status_code
        self.text = payload if isinstance(payload, str) else json.dumps(payload)


def _maoyan_page(*records, has_more=True):
    return {
        "success": True,
        "data": [
            {"itemType": 1, "itemInfo": {"projectInfo": record}}
            for record in records
        ],
        "paging": {"pageNo": None, "pageSize": 20, "hasMore": has_more},
    }


def _maoyan_error_page(code, message):
    return {
        "success": False,
        "data": None,
        "error": {"code": code, "message": message},
        "paging": None,
    }


def _install_maoyan_channel(monkeypatch, responses, events=None):
    queued = list(responses)
    calls = {"payloads": []}

    async def fake_fetch(_self, _page, _url, payload):
        calls["payloads"].append(dict(payload))
        if events is not None:
            events.append(f"request:{payload['pageNo']}")
        entry = queued.pop(0)
        if isinstance(entry, BaseException):
            raise entry
        if isinstance(entry, _MaoyanChannelResponse):
            return {"status": entry.status_code, "text": entry.text}
        return {"status": 200, "text": json.dumps(entry)}

    async def fake_ensure_channel_page(_self, _page):
        return None

    monkeypatch.setattr(MaoyanCrawler, "_fetch_channel", fake_fetch)
    monkeypatch.setattr(MaoyanCrawler, "_ensure_channel_page", fake_ensure_channel_page)
    return calls


class _MaoyanSession:
    @asynccontextmanager
    async def page(self):
        yield object()


def _maoyan_crawler():
    config = AppConfig()
    config.crawl.request_delay_seconds = 0
    config.crawl.detail_delay_seconds = 0
    config.crawl.enrich_detail = False
    return MaoyanCrawler(_MaoyanSession(), config)  # type: ignore[arg-type]


def test_maoyan_supported_cities_and_unknown_city_contract():
    cities = maoyan_crawler_module.maoyan_supported_cities()

    assert cities[:3] == ["北京", "上海", "广州"]
    assert "呼和浩特" in cities
    assert len(cities) == len(set(cities))
    with pytest.raises(ValueError, match="unknown maoyan city.*不存在"):
        maoyan_crawler_module._get_city_id(" 不存在 ")


@pytest.fixture
def maoyan_city_db(tmp_path):
    db_path = tmp_path / "meta.sqlite3"
    MetaRepository(db_path)
    with sqlite3.connect(db_path) as conn:
        platform_id = conn.execute("SELECT id FROM platforms WHERE code='maoyan'").fetchone()[0]
        conn.executemany(
            """
            INSERT INTO cities (platform_id,name,external_id,enabled) VALUES (?,?,?,?)
            ON CONFLICT(platform_id,name) DO UPDATE SET
                external_id=excluded.external_id, enabled=excluded.enabled
            """,
            [(platform_id, name, ext, enabled) for name, ext, enabled in [
                ("绵阳", "306", 1),
                ("德阳", "305", 1),
                ("北京", "100001", 1),
                ("未知城市", "0", 1),
                ("隐藏城市", "42", 0),
                ("含字母城市", "X22", 1),
            ]],
        )
    return db_path


@pytest.mark.asyncio
async def test_maoyan_crawl_resolves_synced_city_ids_once_per_run(monkeypatch, maoyan_city_db):
    calls = _install_maoyan_channel(monkeypatch, [
        _maoyan_page({"projectId": 501, "name": "绵阳演出"}, has_more=True),
        _maoyan_page(has_more=False),
        _maoyan_page({"projectId": 502, "name": "德阳演出"}, has_more=False),
        _maoyan_page({"projectId": 503, "name": "北京演出"}, has_more=False),
    ])
    urls, meta_reads = [], []
    original_fetch = MaoyanCrawler._fetch_channel
    original_cities = MetaRepository.cities

    async def fetch(self, page, url, payload):
        urls.append(parse_qs(urlparse(url).query)["cityId"][0])
        return await original_fetch(self, page, url, payload)

    def cities(repo, platform):
        meta_reads.append(platform)
        return original_cities(repo, platform)

    monkeypatch.setattr(MaoyanCrawler, "_fetch_channel", fetch)
    monkeypatch.setattr(MetaRepository, "cities", cities)
    crawler = _maoyan_crawler()
    crawler.config.storage.db_path = str(maoyan_city_db)

    items = await crawler.crawl(cities=[" 绵阳 ", "德阳", "北京"], keywords=[], max_pages=0)

    assert [item.city for item in items] == ["绵阳", "德阳", "北京"]
    assert [payload["pageNo"] for payload in calls["payloads"]] == [1, 2, 1, 1]
    assert urls == ["306", "306", "305", "1"]
    assert meta_reads == ["maoyan"]


@pytest.mark.asyncio
@pytest.mark.parametrize("city", ["不存在", "未知城市", "隐藏城市", "含字母城市"])
async def test_maoyan_rejects_unknown_disabled_or_invalid_city_before_fetch(monkeypatch, maoyan_city_db, city):
    calls = _install_maoyan_channel(monkeypatch, [])
    crawler = _maoyan_crawler()
    crawler.config.storage.db_path = str(maoyan_city_db)
    with pytest.raises(ValueError, match=f"unknown maoyan city: {city}"):
        await crawler.crawl(cities=[city], keywords=[], max_pages=1)
    assert calls["payloads"] == []


@pytest.mark.asyncio
async def test_maoyan_unlimited_pages_continue_until_empty(monkeypatch):
    responses = [
        _maoyan_page({"projectId": index, "name": f"项目 {index}"}, has_more=True)
        for index in range(1, 7)
    ] + [_maoyan_page(has_more=False)]
    calls = _install_maoyan_channel(monkeypatch, responses)

    items = await _maoyan_crawler()._crawl_city_keyword(
        object(), "北京", "", 0
    )

    assert [item.source_id for item in items] == [str(index) for index in range(1, 7)]
    assert [
        payload["pageNo"] for payload in calls["payloads"]
    ] == list(range(1, 8))


@pytest.mark.asyncio
async def test_maoyan_repeated_nonempty_page_raises_structured_error(monkeypatch):
    repeated = _maoyan_page({"projectId": 1, "name": "重复项目"})
    calls = _install_maoyan_channel(monkeypatch, [repeated, repeated])

    with pytest.raises(RuntimeError, match="maoyan repeated page.*city=北京.*page=2"):
        await _maoyan_crawler()._crawl_city_keyword(object(), "北京", "", 0)

    assert len(calls["payloads"]) == 2


@pytest.mark.asyncio
async def test_maoyan_unlimited_pages_raise_at_emergency_ceiling(
    monkeypatch,
):
    monkeypatch.setattr(
        maoyan_crawler_module,
        "_MAOYAN_EMERGENCY_PAGE_LIMIT",
        2,
        raising=False,
    )
    calls = _install_maoyan_channel(
        monkeypatch,
        [
            _maoyan_page({"projectId": 1, "name": "项目 1"}),
            _maoyan_page({"projectId": 2, "name": "项目 2"}),
        ],
    )

    with pytest.raises(RuntimeError, match="maoyan emergency page limit.*city=北京"):
        await _maoyan_crawler()._crawl_city_keyword(object(), "北京", "", 0)

    assert len(calls["payloads"]) == 2


@pytest.mark.asyncio
async def test_maoyan_keywords_any_match_without_duplicate_network_sequences(
    monkeypatch,
):
    calls = _install_maoyan_channel(
        monkeypatch,
        [
            _maoyan_page(
                {"projectId": 1, "name": "周杰伦演唱会"},
                {"projectId": 2, "name": "ROCK 音乐节"},
                {"projectId": 3, "name": "古典音乐会"},
            ),
            _maoyan_page(),
        ],
    )

    items = await _maoyan_crawler().crawl(
        cities=["北京"],
        keywords=[" 周杰伦 ", " rock ", "周杰伦"],
        max_pages=0,
        category="演唱会",
    )

    assert [item.source_id for item in items] == ["1", "2"]
    assert len(calls["payloads"]) == 2
    assert all(payload["categoryId"] == 1 for payload in calls["payloads"])


@pytest.mark.asyncio
async def test_maoyan_page_callback_runs_before_page_two_request(monkeypatch):
    events: list[str] = []
    _install_maoyan_channel(
        monkeypatch,
        [
            _maoyan_page({"performanceId": 1, "name": "第一页"}),
            _maoyan_page(),
        ],
        events,
    )

    async def on_items_discovered(items):
        events.append(f"checkpoint:{','.join(item.source_id for item in items)}")

    await _maoyan_crawler()._crawl_city_keyword(
        object(),
        "北京",
        "",
        0,
        on_items_discovered=on_items_discovered,
    )

    assert events == ["request:1", "checkpoint:1", "request:2"]


@pytest.mark.asyncio
async def test_maoyan_filtered_empty_page_callback_runs_before_next_request(
    monkeypatch,
):
    events: list[str] = []
    _install_maoyan_channel(
        monkeypatch,
        [
            _maoyan_page({"performanceId": 1, "name": "古典音乐会"}),
            _maoyan_page(),
        ],
        events,
    )

    async def on_items_discovered(items):
        events.append(f"checkpoint:{len(items)}")

    items = await _maoyan_crawler().crawl(
        cities=["北京"],
        keywords=["周杰伦"],
        max_pages=0,
        on_items_discovered=on_items_discovered,
    )

    assert items == []
    assert events == ["request:1", "checkpoint:0", "request:2"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (TimeoutError("network down"), "request failed"),
        (_MaoyanChannelResponse("bad gateway", status_code=502), "status=502"),
        (_MaoyanChannelResponse("not-json"), "invalid JSON"),
        (
            _maoyan_error_page(500, "业务失败"),
            "business error.*code=500.*业务失败",
        ),
    ],
)
async def test_maoyan_page_two_failures_propagate_after_page_one_checkpoint(
    monkeypatch,
    failure,
    message,
):
    events: list[str] = []
    calls = _install_maoyan_channel(
        monkeypatch,
        [_maoyan_page({"performanceId": 1, "name": "第一页"}), failure],
        events,
    )

    async def on_items_discovered(items):
        events.append(f"checkpoint:{','.join(item.source_id for item in items)}")

    with pytest.raises(RuntimeError, match=rf"maoyan.*page=2.*{message}"):
        await _maoyan_crawler()._crawl_city_keyword(
            object(),
            "北京",
            "",
            0,
            on_items_discovered=on_items_discovered,
        )

    assert events[:2] == ["request:1", "checkpoint:1"]
    assert len(calls["payloads"]) == 2


def test_damai_extract_records_nested():
    c = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    data = {
        "pageData": {
            "resultData": {
                "projectInfo": [
                    {"projectid": "1", "name": "A"},
                    {"projectid": "2", "name": "B"},
                ]
            }
        }
    }
    recs = c._extract_records(data)
    assert len(recs) == 2


def test_damai_category_is_added_to_search_urls():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    search_query = parse_qs(
        urlparse(crawler._build_search_url("北京", "", 2, "话剧歌剧")).query,
        keep_blank_values=True,
    )
    ajax_query = parse_qs(
        urlparse(crawler._build_ajax_url("北京", "", 2, "话剧歌剧")).query,
        keep_blank_values=True,
    )

    assert search_query["ctl"] == ["话剧歌剧"]
    assert ajax_query["ctl"] == ["话剧歌剧"]
    assert search_query["currPage"] == ["2"]
    assert ajax_query["currPage"] == ["2"]


def test_damai_empty_category_keeps_all_categories():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    query = parse_qs(
        urlparse(crawler._build_ajax_url("上海", "", 1)).query,
        keep_blank_values=True,
    )

    assert query["ctl"] == [""]


def test_damai_subcategory_maps_to_sctl_on_urls():
    """子类对应搜索接口 sctl：search.htm 与 searchajax 都要带上。"""
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    search_query = parse_qs(
        urlparse(crawler._build_search_url("北京", "", 2, "话剧歌剧", "话剧")).query,
        keep_blank_values=True,
    )
    ajax_query = parse_qs(
        urlparse(crawler._build_ajax_url("北京", "", 2, "话剧歌剧", "话剧")).query,
        keep_blank_values=True,
    )

    assert search_query["ctl"] == ["话剧歌剧"]
    assert search_query["sctl"] == ["话剧"]
    assert ajax_query["ctl"] == ["话剧歌剧"]
    assert ajax_query["sctl"] == ["话剧"]


def test_damai_subcategory_ignored_without_ctl_category():
    """「全部」与主题频道没有子类行（线上搜索页 factMap 仅在 ctl 非空时填充）。"""
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    all_query = parse_qs(
        urlparse(crawler._build_ajax_url("北京", "", 1, "", "戏曲")).query,
        keep_blank_values=True,
    )
    theme_query = parse_qs(
        urlparse(crawler._build_ajax_url("北京", "", 1, "儿童亲子", "戏曲")).query,
        keep_blank_values=True,
    )

    assert all_query["ctl"] == [""]
    assert all_query["sctl"] == [""]
    assert theme_query["tn"] == ["儿童亲子"]
    assert theme_query["sctl"] == [""]

    # 空白子类同样不透传
    blank_query = parse_qs(
        urlparse(crawler._build_ajax_url("北京", "", 1, "曲苑杂坛", "  ")).query,
        keep_blank_values=True,
    )
    assert blank_query["sctl"] == [""]


def test_each_platform_has_own_captcha_solver():
    c1 = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    c2 = MaoyanCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    assert c1.captcha.platform == "damai"
    assert c2.captcha.platform == "maoyan"
    assert type(c1.captcha) is not type(c2.captcha)


@pytest.mark.asyncio
async def test_damai_block_without_punish_runs_one_solver_batch():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler.goto = AsyncMock(return_value=None)  # type: ignore[method-assign]
    crawler._fetch_search_ajax = AsyncMock(  # type: ignore[method-assign]
        return_value={"ret": ["FAIL_SYS_USER_VALIDATE"], "data": {}}
    )
    crawler.captcha.ensure_cleared = AsyncMock(
        return_value=CaptchaSolveResult(ok=False, method="fruit", message="rejected")
    )
    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm?cty=上海",
        wait_for_timeout=AsyncMock(),
    )

    with pytest.raises(RuntimeError, match="captcha solver failed.*page=1"):
        await crawler._crawl_city_keyword(page, "上海", "", 1)

    assert crawler.goto.await_count == 1
    # 无 punish 时走 _maybe_solve_captcha → ensure_cleared
    assert crawler.captcha.ensure_cleared.await_count == 1


@pytest.mark.asyncio
async def test_damai_maybe_solve_passes_early_payload_hint():
    """风控求解必须把预挂监听截到的双图传给 ensure_cleared。"""
    from app.crawlers.damai.fruit_slider import CaptchaPayload

    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    hint = CaptchaPayload(
        encrypt_token="tok",
        image_data=b"\xff\xd8\xff" + b"\x00" * 200,
        ques=b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,
    )
    crawler._early_payloads = [hint]
    crawler.captcha.ensure_cleared = AsyncMock(
        return_value=CaptchaSolveResult(ok=True, method="fruit_slider:provider", message="ok")
    )
    page = SimpleNamespace(wait_for_timeout=AsyncMock())

    ok = await crawler._maybe_solve_captcha(page)  # type: ignore[arg-type]
    assert ok is True
    crawler.captcha.ensure_cleared.assert_awaited_once()
    kwargs = crawler.captcha.ensure_cleared.await_args.kwargs
    assert kwargs.get("payload_hint") is hint


@pytest.mark.asyncio
async def test_damai_goto_payload_interrupts_domcontentloaded_wait():
    """题面先到时不得继续卡在导航 load-state promise。"""
    from app.crawlers.damai.fruit_slider import CaptchaPayload

    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    hint = CaptchaPayload(
        encrypt_token="tok",
        image_data=b"\xff\xd8\xff" + b"\x00" * 200,
        ques=b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,
    )
    crawler._early_payloads = []
    crawler._early_payload_ready = asyncio.Event()
    load_started = asyncio.Event()

    async def wait_for_load_state(_state, **_kwargs):
        load_started.set()
        await asyncio.Future()

    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm?cty=北京",
        goto=AsyncMock(return_value=object()),
        wait_for_load_state=AsyncMock(side_effect=wait_for_load_state),
    )
    crawler.captcha.ensure_cleared = AsyncMock(
        return_value=CaptchaSolveResult(
            ok=True,
            method="fruit_slider:provider",
            message="ok",
        )
    )

    async def publish_payload():
        await load_started.wait()
        crawler._early_payloads.append(hint)
        crawler._early_payload_ready.set()

    publisher = asyncio.create_task(publish_payload())
    await asyncio.wait_for(
        crawler.goto(page, "https://search.damai.cn/search.htm"),
        timeout=1.0,
    )
    await publisher

    assert page.goto.await_args.kwargs["wait_until"] == "commit"
    page.wait_for_load_state.assert_awaited_once_with("domcontentloaded", timeout=20_000)
    crawler.captcha.ensure_cleared.assert_awaited_once_with(page, payload_hint=hint)
    assert crawler._early_payloads == []
    assert not crawler._early_payload_ready.is_set()


@pytest.mark.asyncio
async def test_damai_goto_clears_residual_payloads_after_solving():
    """goto 求解结束后清空全部残题，下一轮导航/取数从干净状态开始。"""
    from app.crawlers.damai.fruit_slider import CaptchaPayload

    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    hint = CaptchaPayload(
        encrypt_token="tok",
        image_data=b"\xff\xd8\xff" + b"\x00" * 200,
        ques=b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,
    )
    crawler._early_payloads = []
    crawler._early_payload_ready = asyncio.Event()
    load_started = asyncio.Event()

    async def wait_for_load_state(_state, **_kwargs):
        load_started.set()
        await asyncio.Future()

    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm?cty=北京",
        goto=AsyncMock(return_value=object()),
        wait_for_load_state=AsyncMock(side_effect=wait_for_load_state),
    )

    async def fake_ensure_cleared(_page, *, payload_hint=None):
        assert payload_hint is hint
        # 模拟求解期间服务端刷新出的新题面进入队列
        crawler._early_payloads.append(
            CaptchaPayload(
                encrypt_token="tok2",
                image_data=b"\xff\xd8\xff" + b"\x00" * 200,
                ques=b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,
            )
        )
        crawler._early_payload_ready.set()
        return CaptchaSolveResult(ok=True, method="fruit_slider:provider", message="ok")

    crawler.captcha.ensure_cleared = AsyncMock(side_effect=fake_ensure_cleared)

    async def publish_payload():
        await load_started.wait()
        crawler._early_payloads.append(hint)
        crawler._early_payload_ready.set()

    publisher = asyncio.create_task(publish_payload())
    await asyncio.wait_for(
        crawler.goto(page, "https://search.damai.cn/search.htm"),
        timeout=1.0,
    )
    await publisher

    assert crawler._early_payloads == []
    assert not crawler._early_payload_ready.is_set()
    assert crawler._has_early_payload() is False


@pytest.mark.asyncio
async def test_damai_goto_payload_interrupts_stuck_commit_wait():
    """即使 Playwright 的 commit promise 异常悬挂，已到达题面也必须接管。"""
    from app.crawlers.damai.fruit_slider import CaptchaPayload

    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler._early_payloads = []
    crawler._early_payload_ready = asyncio.Event()
    commit_started = asyncio.Event()
    hint = CaptchaPayload(
        encrypt_token="tok",
        image_data=b"\xff\xd8\xff" + b"\x00" * 200,
        ques=b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,
    )

    async def stuck_goto(*_args, **_kwargs):
        commit_started.set()
        await asyncio.Future()

    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm?cty=北京",
        goto=AsyncMock(side_effect=stuck_goto),
        wait_for_load_state=AsyncMock(
            side_effect=AssertionError("payload must win before load-state wait")
        ),
    )
    crawler.captcha.ensure_cleared = AsyncMock(
        return_value=CaptchaSolveResult(
            ok=True,
            method="fruit_slider:provider",
            message="ok",
        )
    )

    async def publish_payload():
        await commit_started.wait()
        crawler._early_payloads.append(hint)
        crawler._early_payload_ready.set()

    publisher = asyncio.create_task(publish_payload())
    await asyncio.wait_for(
        crawler.goto(page, "https://search.damai.cn/search.htm"),
        timeout=1.0,
    )
    await publisher

    crawler.captcha.ensure_cleared.assert_awaited_once_with(page, payload_hint=hint)
    page.wait_for_load_state.assert_not_awaited()


@pytest.mark.asyncio
async def test_damai_goto_quiesces_retained_navigation_before_solver():
    """题面先到时，停止 retained 导航必须发生在求解器开始前。"""
    import app.crawlers.damai.crawler as crawler_module
    from app.crawlers.damai.fruit_slider import CaptchaPayload

    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler._early_payloads = []
    crawler._early_payload_ready = asyncio.Event()
    nav_started = asyncio.Event()
    release_nav = asyncio.Event()
    stopped = False
    order: list[str] = []
    expected_url = "https://search.damai.cn/search.htm?cty=北京"
    hint = CaptchaPayload(
        encrypt_token="tok",
        image_data=b"\xff\xd8\xff" + b"\x00" * 200,
        ques=b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,
    )

    page = SimpleNamespace(url=expected_url)

    async def delayed_goto(*_args, **_kwargs):
        nonlocal stopped
        nav_started.set()
        await release_nav.wait()
        # A late navigation would replace the page unless Page.stopLoading won.
        if not stopped:
            page.url = "https://search.damai.cn/search.htm?cty=上海"
        return object()

    page.goto = AsyncMock(side_effect=delayed_goto)
    page.wait_for_load_state = AsyncMock(
        side_effect=AssertionError("payload must win before load-state wait")
    )
    page.wait_for_timeout = AsyncMock()

    async def stop_loading(_page):
        nonlocal stopped
        order.append("stop")
        stopped = True
        release_nav.set()

    crawler._stop_page_loading = stop_loading  # type: ignore[method-assign]

    async def solve(_page, *, payload_hint=None):
        order.append("solver")
        assert payload_hint is hint
        assert page.url == expected_url
        return CaptchaSolveResult(ok=True, method="fruit_slider:provider", message="ok")

    crawler.captcha.ensure_cleared = AsyncMock(side_effect=solve)

    async def publish_payload():
        await nav_started.wait()
        crawler._early_payloads.append(hint)
        crawler._early_payload_ready.set()

    publisher = asyncio.create_task(publish_payload())
    with patch.object(
        crawler_module,
        "wait_fruit_slider",
        AsyncMock(return_value=True),
    ):
        await asyncio.wait_for(
            crawler.goto(page, expected_url),
            timeout=1.0,
        )
    await publisher

    assert order == ["stop", "solver"]
    assert page.url == expected_url
    assert crawler.captcha.ensure_cleared.await_count == 1


def test_damai_search_entry_validation_rejects_stale_filter_page():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm?cty=上海&ctl=&keyword="
    )

    assert not crawler._is_search_entry_page(
        page,
        "https://search.damai.cn/search.htm?cty=北京&ctl=&keyword=",
    )


def test_damai_search_entry_validation_rejects_stale_category_when_expected_blank():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm?cty=北京&ctl=演唱会&tn=&keyword="
    )

    assert not crawler._is_search_entry_page(
        page,
        "https://search.damai.cn/search.htm?cty=北京&ctl=&tn=&keyword=",
    )


def test_damai_search_entry_validation_rejects_stale_theatre_when_expected_blank():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm?cty=北京&ctl=&tn=儿童亲子&keyword="
    )

    assert not crawler._is_search_entry_page(
        page,
        "https://search.damai.cn/search.htm?cty=北京&ctl=&tn=&keyword=",
    )


def test_damai_search_entry_validation_rejects_stale_keyword_when_expected_blank():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm?cty=北京&ctl=&tn=&keyword=音乐会"
    )

    assert not crawler._is_search_entry_page(
        page,
        "https://search.damai.cn/search.htm?cty=北京&ctl=&tn=&keyword=",
    )


def test_damai_search_entry_validation_accepts_omitted_empty_parameters():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    page = SimpleNamespace(url="https://search.damai.cn/search.htm?cty=北京")

    assert crawler._is_search_entry_page(
        page,
        "https://search.damai.cn/search.htm?cty=北京&ctl=&tn=&keyword=",
    )


def test_damai_search_entry_validation_accepts_query_order_and_encoding_differences():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    page = SimpleNamespace(
        url=(
            "https://search.damai.cn/search.htm?"
            "keyword=%E5%91%A8%E6%9D%B0%E4%BC%A6&currPage=7&"
            "tn=%E5%84%BF%E7%AB%A5%E4%BA%B2%E5%AD%90&"
            "ctl=%E6%BC%94%E5%94%B1%E4%BC%9A&cty=%E5%8C%97%E4%BA%AC"
        )
    )

    assert crawler._is_search_entry_page(
        page,
        (
            "https://search.damai.cn/search.htm?cty=北京&ctl=演唱会&"
            "tn=儿童亲子&keyword=周杰伦&currPage=1"
        ),
    )


@pytest.mark.asyncio
async def test_damai_page_fetch_payload_interrupts_stuck_evaluate():
    """风控销毁执行上下文时，Python 侧题面事件必须抢占卡死的 evaluate。"""
    from app.crawlers.damai.fruit_slider import CaptchaPayload

    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler._early_payloads = []
    crawler._early_payload_ready = asyncio.Event()
    evaluate_started = asyncio.Event()

    async def stuck_evaluate(*_args):
        evaluate_started.set()
        await asyncio.Future()

    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm?cty=北京",
        evaluate=AsyncMock(side_effect=stuck_evaluate),
    )

    async def publish_payload():
        await evaluate_started.wait()
        crawler._early_payloads.append(
            CaptchaPayload(encrypt_token="tok", image_data=b"image", ques=b"ques")
        )
        crawler._early_payload_ready.set()

    publisher = asyncio.create_task(publish_payload())
    result = await asyncio.wait_for(
        crawler._fetch_search_ajax_in_page(
            page,
            url="https://search.damai.cn/searchajax.html",
            timeout_ms=12_000,
        ),
        timeout=1.0,
    )
    await publisher

    assert result == {"ret": ["FAIL_SYS_USER_VALIDATE"], "data": {}}


@pytest.mark.asyncio
async def test_damai_page_fetch_has_python_side_hard_timeout():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    async def stuck_evaluate(*_args):
        await asyncio.Future()

    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm?cty=北京",
        evaluate=AsyncMock(side_effect=stuck_evaluate),
    )

    with pytest.raises(_SearchAjaxError, match="hard timeout"):
        await asyncio.wait_for(
            crawler._fetch_search_ajax_in_page(
                page,
                url="https://search.damai.cn/searchajax.html",
                timeout_ms=20,
            ),
            timeout=1.0,
        )


@pytest.mark.asyncio
async def test_damai_search_navigation_error_does_not_blindly_retry_usable_page():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler.goto = AsyncMock(side_effect=PlaywrightError("navigation promise stalled"))  # type: ignore[method-assign]
    crawler._fetch_search_ajax = AsyncMock(
        return_value={
            "pageData": {
                "totalPage": 1,
                "resultData": [
                    {"projectid": "bounded", "nameNoHtml": "有界恢复项目"}
                ],
            }
        }
    )
    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm?cty=北京",
        wait_for_timeout=AsyncMock(),
    )

    items = await crawler._crawl_city_keyword(page, "北京", "", 1)

    assert [item.source_id for item in items] == ["bounded"]
    crawler.goto.assert_awaited_once()


@pytest.mark.asyncio
async def test_damai_punish_navigation_does_not_solve_twice():
    cfg = AppConfig()
    cfg.crawl.search_captcha_retries = 1
    crawler = DamaiCrawler(_DummySession(), cfg)  # type: ignore[arg-type]
    crawler.goto = AsyncMock(return_value=None)  # type: ignore[method-assign]
    crawler._fetch_search_ajax = AsyncMock(  # type: ignore[method-assign]
        return_value={"ret": ["FAIL_SYS_USER_VALIDATE"], "data": {"url": "https://x/punish"}}
    )
    crawler._maybe_solve_captcha = AsyncMock(  # type: ignore[method-assign]
        side_effect=AssertionError("goto already owns captcha solving")
    )
    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm?cty=上海",
        wait_for_timeout=AsyncMock(),
    )

    with pytest.raises(RuntimeError, match="captcha retries exhausted.*page=1"):
        await crawler._crawl_city_keyword(page, "上海", "", 1)

    assert crawler.goto.await_count == 2
    assert crawler._maybe_solve_captcha.await_count == 0


@pytest.mark.asyncio
async def test_damai_search_recovery_rejects_a_second_cross_domain_redirect():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler.goto = AsyncMock(return_value=None)  # type: ignore[method-assign]
    page = SimpleNamespace(
        url="https://login.taobao.com/member/login.jhtml",
        wait_for_timeout=AsyncMock(),
    )

    with pytest.raises(RuntimeError, match="unexpected destination after search recovery"):
        await crawler._return_to_search(
            page,
            "https://search.damai.cn/search.htm?cty=北京",
        )


@pytest.mark.asyncio
async def test_damai_cross_domain_punish_recovers_to_search_and_replays_current_page():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm?cty=北京",
        wait_for_timeout=AsyncMock(),
    )

    async def fake_goto(_page, url, **_kwargs):
        if "punish" in url:
            page.url = "https://login.taobao.com/member/login.jhtml"
            raise RuntimeError("unexpected_page")
        page.url = "https://search.damai.cn/search.htm?cty=北京"

    crawler.goto = AsyncMock(side_effect=fake_goto)  # type: ignore[method-assign]
    crawler._fetch_search_ajax = AsyncMock(  # type: ignore[method-assign]
        side_effect=[
            {
                "ret": ["FAIL_SYS_USER_VALIDATE"],
                "data": {"url": "https://risk.damai.cn/punish?x=1"},
            },
            {
                "pageData": {
                    "totalPage": 1,
                    "resultData": [
                        {"projectid": "recovered", "nameNoHtml": "恢复后的项目"}
                    ],
                }
            },
        ]
    )

    items = await crawler._crawl_city_keyword(page, "北京", "", 1)

    assert [item.source_id for item in items] == ["recovered"]
    assert crawler.goto.await_count == 3
    assert page.url.startswith("https://search.damai.cn/")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("response_or_error", "message"),
    [
        (RuntimeError("network down"), "context request failed.*network down"),
        (_api_response("bad gateway", status=502), "http status=502"),
    ],
)
async def test_damai_searchajax_failure_without_captcha_raises(response_or_error, message):
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler.goto = AsyncMock(return_value=None)  # type: ignore[method-assign]
    crawler.captcha.detect = AsyncMock(return_value=None)  # type: ignore[method-assign]
    crawler.captcha.ensure_cleared = AsyncMock(  # type: ignore[method-assign]
        side_effect=AssertionError("ordinary API failures must not enter captcha solving")
    )
    page = _page_with_api(response_or_error, city="上海")

    with pytest.raises(RuntimeError, match=rf"searchajax failed.*page=1.*{message}"):
        await crawler._crawl_city_keyword(page, "上海", "", 1)

    assert crawler.captcha.detect.await_count == 1
    assert crawler.captcha.ensure_cleared.await_count == 0


@pytest.mark.asyncio
async def test_damai_later_searchajax_failure_does_not_return_partial_results():
    cfg = AppConfig()
    cfg.crawl.request_delay_seconds = 0
    crawler = DamaiCrawler(_DummySession(), cfg)  # type: ignore[arg-type]
    crawler.goto = AsyncMock(return_value=None)  # type: ignore[method-assign]
    crawler.captcha.detect = AsyncMock(return_value=None)  # type: ignore[method-assign]
    first_page = {
        "pageData": {
            "totalPage": 3,
            "resultData": [
                {
                    "projectid": "999",
                    "nameNoHtml": "第一页项目",
                    "cityname": "上海",
                }
            ],
        }
    }
    page = _page_with_api(
        _api_response(json.dumps(first_page, ensure_ascii=False)),
        RuntimeError("request timed out after 12000ms"),
        city="上海",
    )

    with pytest.raises(RuntimeError, match="searchajax failed.*page=2"):
        await crawler._crawl_city_keyword(page, "上海", "", 3)

    assert page.context.request.get.await_count == 2
    assert page.evaluate.await_count == 2


@pytest.mark.asyncio
async def test_damai_fetch_helper_raises_typed_error_for_non_json_payload():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    response = _api_response("null", headers={"content-type": "text/plain"})
    page = _page_with_api(response, city="北京")

    with pytest.raises(_SearchAjaxError, match="non-json response status=200"):
        await crawler._fetch_search_ajax(page, city="上海", keyword="", page_no=1)

    response.dispose.assert_awaited_once()


@pytest.mark.asyncio
async def test_damai_searchajax_prefers_page_fetch():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    payload = {
        "pageData": {
            "totalPage": 5,
            "resultData": [{"projectid": "page-5", "nameNoHtml": "赵雷演唱会"}],
        }
    }
    page = SimpleNamespace(
        evaluate=AsyncMock(
            return_value={
                "status": 200,
                "ok": True,
                "url": "https://search.damai.cn/searchajax.html",
                "parsed": True,
                "json": payload,
                "body": "",
                "contentType": "application/json",
            }
        ),
        context=SimpleNamespace(
            request=SimpleNamespace(
                get=AsyncMock(side_effect=AssertionError("fallback must stay unused"))
            )
        ),
    )

    out = await crawler._fetch_search_ajax(
        page, city="北京", keyword="", page_no=5, category="演唱会"
    )

    assert out == payload
    assert page.evaluate.await_count == 1
    assert page.context.request.get.await_count == 0
    args = page.evaluate.await_args.args[1]
    assert "currPage=5" in args["url"]
    assert "%E5%8C%97%E4%BA%AC" in args["url"]
    assert "%E6%BC%94%E5%94%B1%E4%BC%9A" in args["url"]


@pytest.mark.asyncio
async def test_damai_captcha_payload_is_consumed_once():
    from app.crawlers.damai.fruit_slider import CaptchaPayload

    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    hint = CaptchaPayload(
        encrypt_token="tok",
        image_data=b"\xff\xd8\xff" + b"\x00" * 200,
        ques=b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,
    )
    crawler._early_payloads = [hint]
    crawler.captcha.ensure_cleared = AsyncMock(
        return_value=CaptchaSolveResult(
            ok=True,
            method="fruit_slider:provider",
            message="ok",
        )
    )
    page = SimpleNamespace(wait_for_timeout=AsyncMock())

    assert await crawler._maybe_solve_captcha(page) is True  # type: ignore[arg-type]
    assert await crawler._maybe_solve_captcha(page) is True  # type: ignore[arg-type]

    calls = crawler.captcha.ensure_cleared.await_args_list
    assert calls[0].kwargs["payload_hint"] is hint
    assert calls[1].kwargs["payload_hint"] is None


@pytest.mark.asyncio
async def test_damai_maybe_solve_clears_residual_payloads_after_solving():
    """求解结束后必须清空队列残题，防止下一次取数被旧题面 0 秒假抢占。"""
    from app.crawlers.damai.fruit_slider import CaptchaPayload

    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    hint = CaptchaPayload(
        encrypt_token="tok",
        image_data=b"\xff\xd8\xff" + b"\x00" * 200,
        ques=b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,
    )
    crawler._early_payloads = [hint]
    crawler._early_payload_ready = asyncio.Event()

    async def fake_ensure_cleared(page, *, payload_hint=None):
        # 模拟求解期间服务端刷新出的新题面进入队列
        crawler._early_payloads.append(
            CaptchaPayload(
                encrypt_token="tok2",
                image_data=b"\xff\xd8\xff" + b"\x00" * 200,
                ques=b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,
            )
        )
        crawler._early_payload_ready.set()
        return CaptchaSolveResult(ok=True, method="fruit_slider:provider", message="ok")

    crawler.captcha.ensure_cleared = AsyncMock(side_effect=fake_ensure_cleared)
    page = SimpleNamespace(wait_for_timeout=AsyncMock())

    assert await crawler._maybe_solve_captcha(page) is True  # type: ignore[arg-type]

    assert crawler.captcha.ensure_cleared.await_args.kwargs["payload_hint"] is hint
    # 残题清空：下一次取数请求不会被旧题面抢占
    assert crawler._early_payloads == []
    assert not crawler._early_payload_ready.is_set()
    assert crawler._has_early_payload() is False


@pytest.mark.asyncio
async def test_damai_searchajax_falls_back_when_page_execution_context_is_unavailable():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler.goto = AsyncMock(return_value=None)  # type: ignore[method-assign]
    payload = {
        "pageData": {
            "totalPage": 1,
            "resultData": [{"projectid": "nav-1", "nameNoHtml": "导航后恢复"}],
        }
    }
    response = _api_response(json.dumps(payload, ensure_ascii=False))
    page = _page_with_api(response)

    items = await crawler._crawl_city_keyword(page, "北京", "", 1)

    assert [item.source_id for item in items] == ["nav-1"]
    assert page.evaluate.await_count == 1
    response.dispose.assert_awaited_once()
    request_kwargs = page.context.request.get.await_args.kwargs
    assert request_kwargs["max_redirects"] == 0
    assert request_kwargs["max_retries"] == 1
    assert request_kwargs["timeout"] == 12000
    assert request_kwargs["headers"]["x-requested-with"] == "XMLHttpRequest"
    assert "HeadlessChrome" not in request_kwargs["headers"]["user-agent"]


@pytest.mark.asyncio
async def test_damai_searchajax_challenge_redirect_uses_existing_solver_flow():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler.goto = AsyncMock(return_value=None)  # type: ignore[method-assign]
    challenge = _api_response(
        "",
        status=302,
        headers={"location": "https://risk.damai.cn/punish?x=1"},
    )
    success_payload = {
        "pageData": {
            "totalPage": 1,
            "resultData": [{"projectid": "after-captcha", "name": "验证后恢复"}],
        }
    }
    success = _api_response(json.dumps(success_payload, ensure_ascii=False))
    page = _page_with_api(challenge, success, city="北京")

    items = await crawler._crawl_city_keyword(page, "北京", "", 1)

    assert [item.source_id for item in items] == ["after-captcha"]
    assert crawler.goto.await_count == 2
    assert crawler.goto.await_args_list[1].args[1].startswith(
        "https://risk.damai.cn/punish"
    )
    assert page.evaluate.await_count == 2
    challenge.dispose.assert_awaited_once()
    success.dispose.assert_awaited_once()


@pytest.mark.asyncio
async def test_damai_deduplicates_projects_before_detail_fetch(monkeypatch):
    import app.crawlers.damai.crawler as crawler_module

    @asynccontextmanager
    async def page_context():
        yield object()

    session = SimpleNamespace(page=page_context)
    cfg = AppConfig()
    cfg.crawl.request_delay_seconds = 0
    crawler = DamaiCrawler(session, cfg)  # type: ignore[arg-type]
    first = crawler._record_to_raw(
        {"projectid": "same", "name": "重复项目"}, city="上海", from_api=True
    )
    duplicate = crawler._record_to_raw(
        {"projectid": "same", "name": "重复项目"}, city="北京", from_api=True
    )
    assert first is not None and duplicate is not None
    crawler._crawl_city_keyword = AsyncMock(  # type: ignore[method-assign]
        side_effect=[[first], [duplicate]]
    )

    events: list[str] = []

    async def on_items_discovered(items):
        events.append(f"checkpoint:{','.join(item.source_id for item in items)}")

    async def fake_enrich(_page, items, **kwargs):
        events.append("detail")
        assert [item.source_id for item in items] == ["same"]
        assert kwargs["punish_cooldown_min_s"] == 105
        assert kwargs["punish_cooldown_max_s"] == 135
        assert kwargs["punish_max_cooldowns"] == 2
        from app.core import paths as core_paths

        assert kwargs["checkpoint_path"] == (
            core_paths.data_dir() / "damai_detail_checkpoint.json"
        )
        return items

    monkeypatch.setattr(crawler_module, "enrich_items_detail", fake_enrich)

    items = await crawler.crawl(
        cities=["上海", "北京"],
        keywords=[],
        max_pages=1,
        category="音乐会",
        on_items_discovered=on_items_discovered,
    )

    assert [item.source_id for item in items] == ["same"]
    assert events == ["checkpoint:same", "detail"]
    assert [call.args[4] for call in crawler._crawl_city_keyword.await_args_list] == [
        "音乐会",
        "音乐会",
    ]


@pytest.mark.asyncio
async def test_damai_detail_skip_keeps_list_item_in_crawler_result(monkeypatch):
    import app.crawlers.damai.crawler as crawler_module

    @asynccontextmanager
    async def page_context():
        yield object()

    session = SimpleNamespace(page=page_context)
    cfg = AppConfig()
    cfg.crawl.request_delay_seconds = 0
    crawler = DamaiCrawler(session, cfg)  # type: ignore[arg-type]
    first = crawler._record_to_raw(
        {"projectid": "done", "name": "详情成功项目"}, city="北京", from_api=True
    )
    pending = crawler._record_to_raw(
        {"projectid": "pending", "name": "详情待补项目"}, city="北京", from_api=True
    )
    assert first is not None and pending is not None
    crawler._crawl_city_keyword = AsyncMock(  # type: ignore[method-assign]
        return_value=[first, pending]
    )

    async def fake_enrich(_page, items, **_kwargs):
        items[0].sessions_raw = [
            {
                "id": "s1",
                "start_time": "2026-09-01 19:30",
                "date_key": "20260901",
            }
        ]
        return [items[0]]

    monkeypatch.setattr(crawler_module, "enrich_items_detail", fake_enrich)

    items = await crawler.crawl(
        cities=["北京"],
        keywords=[],
        max_pages=1,
        category="演唱会",
    )

    assert [item.source_id for item in items] == ["done", "pending"]
    assert len(items[0].sessions_raw) == 1
    assert items[1].sessions_raw == []


def test_damai_city_matches_normalizes_suffix():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    assert crawler._city_matches({"cityname": "北京"}, "北京")
    assert crawler._city_matches({"cityName": "北京市"}, "北京")
    assert crawler._city_matches({"city": "上海"}, "上海市")
    assert not crawler._city_matches({"cityname": "长沙"}, "北京")
    assert not crawler._city_matches({"cityName": "桂林市"}, "北京")
    # 记录无城市字段时不拦截（回退到请求城市）
    assert crawler._city_matches({}, "北京")
    assert crawler._city_matches({"venue": "某某场馆"}, "北京")


def test_damai_parse_api_payload_drops_cross_city_records(caplog):
    import logging

    caplog.set_level(logging.INFO, logger="crawler.damai")
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    payload = {
        "data": {
            "pageData": {
                "resultData": [
                    {
                        "projectid": "1",
                        "nameNoHtml": "北京本地演出",
                        "cityname": "北京",
                    },
                    {
                        "projectid": "2",
                        "nameNoHtml": "湖南红星相声社 | 沉浸式传统茶馆相声",
                        "cityname": "长沙",
                    },
                    {
                        "projectid": "3",
                        "nameNoHtml": "无城市字段项目",
                    },
                ]
            }
        }
    }
    items = crawler._parse_api_payload(payload, city="北京")

    assert [item.source_id for item in items] == ["1", "3"]
    assert "damai skip cross-city" in caplog.text
    assert "长沙" in caplog.text


def test_damai_theme_category_goes_to_tn_not_ctl():
    """儿童亲子等主题频道必须走 tn 参数（官网首页导航实测，ctl 无效返回空）。"""
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    assert crawler._category_params("儿童亲子") == ("", "儿童亲子")
    assert crawler._category_params("二次元") == ("", "二次元")
    assert crawler._category_params("话剧歌剧") == ("话剧歌剧", "")
    assert crawler._category_params("") == ("", "")

    search_query = parse_qs(
        urlparse(crawler._build_search_url("北京", "", 2, "儿童亲子")).query,
        keep_blank_values=True,
    )
    ajax_query = parse_qs(
        urlparse(crawler._build_ajax_url("北京", "", 2, "儿童亲子")).query,
        keep_blank_values=True,
    )

    assert search_query["tn"] == ["儿童亲子"]
    assert search_query["ctl"] == [""]
    assert ajax_query["tn"] == ["儿童亲子"]
    assert ajax_query["ctl"] == [""]

    # 类目分类保持原行为：走 ctl，tn 为空
    ajax_cat = parse_qs(
        urlparse(crawler._build_ajax_url("北京", "", 2, "演唱会")).query,
        keep_blank_values=True,
    )
    assert ajax_cat["ctl"] == ["演唱会"]
    assert ajax_cat["tn"] == [""]


@pytest.mark.asyncio
async def test_maoyan_enrich_details_rate_limited_logs_congestion_and_preserves_item(monkeypatch):
    config = AppConfig()
    config.crawl.detail_delay_seconds = 0
    crawler = MaoyanCrawler(_MaoyanSession(), config)  # type: ignore[arg-type]

    async def mock_fetch_detail(page, url):
        return {
            "status": 200,
            "text": '{"code": 500, "message": "前方拥堵 请稍后重试"}',
        }

    monkeypatch.setattr(crawler, "_fetch_detail", mock_fetch_detail)

    item = RawShowItem(
        source=SourcePlatform.MAOYAN,
        source_id="12345",
        title="测试演出",
        city="北京",
        venue_name="国家大剧院",
    )

    logged_warnings = []
    monkeypatch.setattr(
        crawler.log,
        "warning",
        lambda msg, *args: logged_warnings.append(msg % args if args else msg),
    )

    async def mock_date_card(page, city_id, item):
        return None

    monkeypatch.setattr(crawler, "_enrich_date_card", mock_date_card)

    await crawler._enrich_details(object(), 1, [item])

    assert len(logged_warnings) == 1
    assert "猫眼方提示前方拥堵 请稍后重试" in logged_warnings[0]
    assert "500" not in logged_warnings[0]
    assert item.title == "测试演出"
    assert item.venue_name == "国家大剧院"


@pytest.mark.asyncio
async def test_maoyan_enrich_details_sleeps_between_min_and_max_delay(monkeypatch):
    config = AppConfig()
    config.crawl.detail_delay_seconds = 1.5
    config.crawl.maoyan_detail_delay_min = 5.0
    config.crawl.maoyan_detail_delay_max = 10.0
    crawler = MaoyanCrawler(_MaoyanSession(), config)  # type: ignore[arg-type]

    async def mock_fetch_detail(page, url):
        return {"status": 500, "text": "error"}

    monkeypatch.setattr(crawler, "_fetch_detail", mock_fetch_detail)

    sleep_calls = []

    async def mock_sleep(seconds):
        sleep_calls.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", mock_sleep)

    item = RawShowItem(
        source=SourcePlatform.MAOYAN,
        source_id="12345",
        title="测试演出",
        city="北京",
    )

    await crawler._enrich_details(object(), 1, [item])

    assert len(sleep_calls) == 1
    assert 5.0 <= sleep_calls[0] <= 10.0


