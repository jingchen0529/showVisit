"""Showstart crawler behavior."""

import asyncio
from datetime import datetime, timedelta
from importlib import import_module

import pytest

from app.core.config import AppConfig
from app.models import SourcePlatform


# 场次时间决定 status_raw，写死日期会随时间过期，一律相对今天取未来。
_SHOW_START = datetime.now() + timedelta(days=30)
_SHOW_TIME = _SHOW_START.strftime("%Y/%m/%d 20:00")
_DETAIL_SHOW_TIME = "{0}-{1}".format(
    _SHOW_START.strftime("%m月%d日 20:00"),
    _SHOW_START.strftime("%m月%d日 22:00"),
)
_EXPECTED_END_TIME = _SHOW_START.strftime("%Y-%m-%d 22:00")
_SALE_START = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
_SALE_END = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")


def _list_record(activity_id: int = 101, *, sold_out: int = 0) -> dict:
    return {
        "id": activity_id,
        "title": "北京爵士夜",
        "poster": "https://img.example/poster.jpg",
        "price": "120-380",
        "showTime": _SHOW_TIME,
        "siteName": "Blue Note",
        "cityName": "北京",
        "performers": "列表串场艺人",
        "soldOut": sold_out,
    }


def _detail_record() -> dict:
    return {
        "styles": "爵士",
        "showTime": _DETAIL_SHOW_TIME,
        "performers": [{"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob"}],
        "site": {
            "id": 9,
            "name": "Blue Note",
            "address": "前门东大街 23 号",
            "cityName": "北京",
            "latitude": 39.9,
            "longitude": 116.4,
            "contact": "010-12345678",
        },
        "picture": ["https://img.example/1.jpg"],
        "tickets": [
            {
                "id": 11,
                "ticketName": "预售票",
                "sellPriceStr": "180.00",
                "originalPriceStr": "220.00",
                "startTime": _SALE_START,
                "endTime": _SALE_END,
                "instruction": "限1人入场使用",
                "status": 0,
            },
            {
                "id": 12,
                "ticketName": "停售票",
                "sellPriceStr": "待定",
                "originalPriceStr": "",
                "status": 1,
            },
        ],
        "content": "<p>爵士之夜&nbsp;演出介绍</p><p>第二段</p>",
    }


@pytest.mark.asyncio
async def test_crawler_maps_list_and_detail_and_emits_callbacks(monkeypatch):
    module = import_module("app.crawlers.showstart.crawler")
    calls: list[dict] = []

    class FakeClient:
        async def list_params(self):
            return [
                {
                    "cityName": "北京",
                    "cityCode": 10,
                    "styles": [{"key": 10, "showName": "爵士"}],
                }
            ]

        async def activity_list(self, **kwargs):
            calls.append(kwargs)
            return {"pageNo": 1, "totalPage": 1, "result": [_list_record()]}

        async def activity_info(self, activity_id):
            assert activity_id == "101"
            return _detail_record()

        async def aclose(self):
            return None

    monkeypatch.setattr(module, "ShowstartClient", FakeClient)
    config = AppConfig()
    config.crawl.request_delay_seconds = 0
    config.crawl.detail_delay_seconds = 0
    emitted = []
    discovered = []
    crawler = module.ShowstartCrawler(None, config)

    items = await crawler.crawl(
        cities=["北京"],
        keywords=["爵士"],
        max_pages=1,
        category="爵士",
        on_item=emitted.append,
        on_items_discovered=discovered.extend,
    )

    assert calls == [
        {
            "page_no": 1,
            "city_code": "10",
            "show_style": "10",
            "keyword": "爵士",
            "site_id": "",
        }
    ]
    assert emitted == items
    assert [item.source_id for item in discovered] == ["101"]
    item = items[0]
    assert (item.source, item.url, item.city) == (
        SourcePlatform.SHOWSTART,
        "https://www.showstart.com/event/101",
        "北京",
    )
    assert (item.venue_name, item.venue_address) == ("Blue Note", "前门东大街 23 号")
    assert (item.price_raw, item.status_raw, item.start_time_raw) == (
        "120-380",
        "在售",
        _SHOW_TIME,
    )
    # 详情 showTime 末段补出结束时间；列表只有开始时间
    assert item.end_time_raw == _EXPECTED_END_TIME
    assert item.artists == ["Alice", "Bob"]
    assert item.category == "爵士"
    assert item.sessions_raw[0]["end_time"] == _EXPECTED_END_TIME
    assert item.sessions_raw[0]["ticket_tiers"] == [
        {
            "sku_id": "11",
            "name": "预售票",
            "price": 180.0,
            "original_price": 220.0,
            "status": "onsale",
            "salable": True,
            "sale_start_time": _SALE_START,
            "sale_end_time": _SALE_END,
            "instruction": "限1人入场使用",
            "raw": "预售票 180.00",
        },
        {
            "sku_id": "12",
            "name": "停售票",
            "price": None,
            "original_price": None,
            "status": "",
            "salable": False,
            "sale_start_time": "",
            "sale_end_time": "",
            "instruction": "",
            "raw": "停售票 待定",
        },
    ]
    detail = item.raw_payload["detail"]
    assert detail["performers"] == ["Alice", "Bob"]
    # 演出介绍：HTML 转纯文本、实体还原、分段保留
    assert detail["description"] == "爵士之夜 演出介绍\n第二段"
    assert (detail["lat"], detail["lng"]) == (39.9, 116.4)
    assert detail["venue_contact"] == "010-12345678"
    assert detail["pictures"] == ["https://img.example/1.jpg"]


@pytest.mark.asyncio
async def test_list_performers_used_when_detail_missing(monkeypatch):
    """详情失败时，列表 performers 串仍要拆成艺人列表，不能整条丢掉。"""
    module = import_module("app.crawlers.showstart.crawler")

    class FakeClient:
        async def list_params(self):
            return [{"cityName": "北京", "cityCode": 10, "styles": []}]

        async def activity_list(self, **_kwargs):
            record = _list_record()
            record["performers"] = "犬儒/A姓神秘乐队"
            return {"totalPage": 1, "result": [record]}

        async def activity_info(self, _activity_id):
            raise RuntimeError("detail unavailable")

        async def aclose(self):
            return None

    monkeypatch.setattr(module, "ShowstartClient", FakeClient)
    config = AppConfig()
    config.crawl.detail_delay_seconds = 0

    items = await module.ShowstartCrawler(None, config).crawl(
        cities=["北京"], keywords=[], max_pages=1
    )

    assert items[0].artists == ["犬儒", "A姓神秘乐队"]


@pytest.mark.parametrize(
    ("detail_show_time", "start_time_raw", "expected"),
    [
        ("09月25日 20:00-09月25日 22:00", "2026/09/25 20:00", "2026-09-25 22:00"),
        # 跨天场次：结束时间落在次年 1 月 → 年份 +1
        ("12月31日 22:00-01月01日 02:00", "2026/12/31 22:00", "2027-01-01 02:00"),
        # 末段只给时刻：按开始日期补，跨零点则 +1 天
        ("09月25日 20:00-23:30", "2026/09/25 20:00", "2026-09-25 23:30"),
        ("09月25日 23:00-01:00", "2026/09/25 23:00", "2026-09-26 01:00"),
        # 只有单个时间点，给不出结束时间
        ("09月25日 20:00", "2026/09/25 20:00", ""),
        ("", "2026/09/25 20:00", ""),
        # 列表开始时间不可解析时无法补年份
        ("09月25日 20:00-09月25日 22:00", "not-a-date", ""),
    ],
)
def test_detail_end_time(detail_show_time, start_time_raw, expected):
    module = import_module("app.crawlers.showstart.crawler")
    assert (
        module.ShowstartCrawler._detail_end_time(detail_show_time, start_time_raw) == expected
    )


@pytest.mark.asyncio
async def test_detail_failure_keeps_list_item(monkeypatch):
    module = import_module("app.crawlers.showstart.crawler")

    class FakeClient:
        async def list_params(self):
            return [{"cityName": "北京", "cityCode": 10, "styles": []}]

        async def activity_list(self, **_kwargs):
            return {"totalPage": 1, "result": [_list_record()]}

        async def activity_info(self, _activity_id):
            raise RuntimeError("detail unavailable")

        async def aclose(self):
            return None

    monkeypatch.setattr(module, "ShowstartClient", FakeClient)
    config = AppConfig()
    config.crawl.detail_delay_seconds = 0
    emitted = []

    items = await module.ShowstartCrawler(None, config).crawl(
        cities=["北京"], keywords=[], max_pages=0, on_item=emitted.append
    )

    assert emitted == items
    assert items[0].status_raw == "在售"
    assert items[0].sessions_raw == []
    assert items[0].raw_payload["detail"] == {}


@pytest.mark.parametrize(
    ("show_time", "expected_status"),
    [
        ("2099/01/01 20:00", "在售"),  # 未来场次（列表 soldOut 恒为 1，不可信）
        ("2020/01/01 20:00", "已结束"),  # 历史场次
        ("not-a-date", "在售"),  # 无法解析按在售处理
        ("", "在售"),
    ],
)
def test_status_derived_from_show_time(show_time, expected_status):
    module = import_module("app.crawlers.showstart.crawler")
    assert module.ShowstartCrawler._status_from_show_time(show_time) == expected_status


def test_ticket_window_helpers_accept_an_explicit_reference_time():
    """票档分类必须可注入同一个时点，避免逐票读取墙钟造成边界不一致。"""
    module = import_module("app.crawlers.showstart.crawler")
    now = datetime(2030, 1, 15, 12, 0)
    ticket = {
        "startTime": "2030-01-15 11:00:00",
        "endTime": "2030-01-15 13:00:00",
    }

    assert module.ShowstartCrawler._ticket_window_status(ticket, now) == ("onsale", True)
    assert module.ShowstartCrawler._status_from_tickets([ticket], now=now) == "在售"


@pytest.mark.parametrize(
    ("tickets", "expected_status", "expected_tiers"),
    [
        (
            [{"startTime": "2030-01-15 11:00:00", "endTime": "2030-01-15 13:00:00"}],
            "在售",
            [("onsale", True)],
        ),
        (
            [{"startTime": "2030-01-16 11:00:00", "endTime": "2030-01-17 13:00:00"}],
            "预售",
            [("presale", False)],
        ),
        (
            [{"startTime": "2030-01-13 11:00:00", "endTime": "2030-01-14 13:00:00"}],
            "停售",
            [("off_sale", False)],
        ),
        (
            [
                {"startTime": "2030-01-13 11:00:00", "endTime": "2030-01-14 13:00:00"},
                {"startTime": "2030-01-15 11:00:00", "endTime": "2030-01-15 13:00:00"},
                {"startTime": "2030-01-16 11:00:00", "endTime": "2030-01-17 13:00:00"},
            ],
            "在售",
            [("off_sale", False), ("onsale", True), ("presale", False)],
        ),
        (
            [{"status": 0}],
            "在售",
            [("", False)],
        ),
        (
            [{"startTime": "2030-01-16 11:00:00", "endTime": "2030-01-14 13:00:00"}],
            "在售",
            [("", False)],
        ),
    ],
    ids=["active", "future", "expired", "mixed-active-wins", "missing-window", "contradictory"],
)
def test_raw_item_uses_ticket_windows_for_project_session_and_tiers(
    monkeypatch,
    tickets,
    expected_status,
    expected_tiers,
):
    """项目、场次和票档必须由同一参考时点下的窗口决策生成。"""
    module = import_module("app.crawlers.showstart.crawler")

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2030, 1, 15, 12, 0, tzinfo=tz)

    monkeypatch.setattr(module, "datetime", FrozenDateTime)
    detail_tickets = [
        {"id": index, "ticketName": f"票档{index}", "sellPriceStr": "100", **ticket}
        for index, ticket in enumerate(tickets, start=1)
    ]
    raw = module.ShowstartCrawler._raw_item(
        {"id": 901, "title": "窗口状态测试", "showTime": "2030/02/01 20:00"},
        {
            "showTime": "02月01日 20:00-02月01日 22:00",
            "tickets": detail_tickets,
        },
    )

    assert raw.status_raw == expected_status
    assert raw.sessions_raw[0]["status"] == expected_status
    assert [
        (tier["status"], tier["salable"])
        for tier in raw.sessions_raw[0]["ticket_tiers"]
    ] == expected_tiers


def test_performance_end_overrides_project_and_session_but_not_ticket_window(monkeypatch):
    """演出结束优先；票档仍忠实保留自身窗口的分类，便于排查矛盾数据。"""
    module = import_module("app.crawlers.showstart.crawler")

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2030, 1, 15, 12, 0, tzinfo=tz)

    monkeypatch.setattr(module, "datetime", FrozenDateTime)
    raw = module.ShowstartCrawler._raw_item(
        {"id": 902, "title": "已结束窗口测试", "showTime": "2030/01/01 20:00"},
        {
            "showTime": "01月01日 20:00-01月01日 22:00",
            "tickets": [
                {
                    "id": 1,
                    "ticketName": "异常仍开放票档",
                    "startTime": "2030-01-15 11:00:00",
                    "endTime": "2030-01-15 13:00:00",
                }
            ],
        },
    )

    assert raw.status_raw == "已结束"
    assert raw.sessions_raw[0]["status"] == "已结束"
    assert raw.sessions_raw[0]["ticket_tiers"][0]["status"] == "onsale"
    assert raw.sessions_raw[0]["ticket_tiers"][0]["salable"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("max_pages", "total_page", "empty_page", "expected_pages"),
    [
        (2, 9, 0, [1, 2]),
        (0, 2, 0, [1, 2]),
        (0, 9, 2, [1, 2]),
    ],
)
async def test_pagination_stop_conditions(
    monkeypatch,
    max_pages,
    total_page,
    empty_page,
    expected_pages,
):
    module = import_module("app.crawlers.showstart.crawler")
    requested_pages = []

    class FakeClient:
        async def list_params(self):
            return [{"cityName": "北京", "cityCode": 10, "styles": []}]

        async def activity_list(self, **kwargs):
            page_no = kwargs["page_no"]
            requested_pages.append(page_no)
            records = [] if page_no == empty_page else [_list_record(page_no)]
            return {"totalPage": total_page, "result": records}

        async def aclose(self):
            return None

    monkeypatch.setattr(module, "ShowstartClient", FakeClient)
    config = AppConfig()
    config.crawl.enrich_detail = False
    config.crawl.request_delay_seconds = 0

    await module.ShowstartCrawler(None, config).crawl(
        cities=["北京"], keywords=[], max_pages=max_pages
    )

    assert requested_pages == expected_pages


@pytest.mark.asyncio
async def test_unknown_filters_and_dedupe_across_keywords(monkeypatch, caplog):
    module = import_module("app.crawlers.showstart.crawler")
    list_calls = []
    discovered_sizes = []

    class FakeClient:
        async def list_params(self):
            return [{"cityName": "北京", "cityCode": 10, "styles": []}]

        async def activity_list(self, **kwargs):
            list_calls.append(kwargs)
            return {"totalPage": 1, "result": [_list_record()]}

        async def aclose(self):
            return None

    monkeypatch.setattr(module, "ShowstartClient", FakeClient)
    config = AppConfig()
    config.crawl.enrich_detail = False

    items = await module.ShowstartCrawler(None, config).crawl(
        cities=["不存在", "北京"],
        keywords=["A", "B"],
        max_pages=1,
        category="未知风格",
        on_items_discovered=lambda batch: discovered_sizes.append(len(batch)),
    )

    assert len(items) == 1
    assert [call["show_style"] for call in list_calls] == ["", ""]
    assert discovered_sizes == [1, 0]
    assert "unknown showstart category" in caplog.text
    assert "unknown showstart city" in caplog.text


@pytest.mark.asyncio
async def test_page_callback_completes_before_later_page_failure(monkeypatch):
    module = import_module("app.crawlers.showstart.crawler")
    requested_pages: list[int] = []
    discovered_batches: list[list[str]] = []
    callback_completed = False
    client_closed = False
    page_error = RuntimeError("page two unavailable")

    class FakeClient:
        async def list_params(self):
            return [{"cityName": "北京", "cityCode": 10, "styles": []}]

        async def activity_list(self, **kwargs):
            page_no = kwargs["page_no"]
            requested_pages.append(page_no)
            if page_no == 2:
                assert callback_completed is True
                assert discovered_batches == [["101", "102"]]
                raise page_error
            return {
                "totalPage": 3,
                "result": [_list_record(101), _list_record(102)],
            }

        async def aclose(self):
            nonlocal client_closed
            client_closed = True

    async def record_discovered(items):
        nonlocal callback_completed
        await asyncio.sleep(0)
        discovered_batches.append([item.source_id for item in items])
        callback_completed = True

    monkeypatch.setattr(module, "ShowstartClient", FakeClient)
    config = AppConfig()
    config.crawl.enrich_detail = False
    config.crawl.request_delay_seconds = 0

    with pytest.raises(RuntimeError) as exc_info:
        await module.ShowstartCrawler(None, config).crawl(
            cities=["北京"],
            keywords=[],
            max_pages=0,
            on_items_discovered=record_discovered,
        )

    assert exc_info.value is page_error
    assert requested_pages == [1, 2]
    assert discovered_batches == [["101", "102"]]
    assert client_closed is True


@pytest.mark.asyncio
async def test_missing_total_page_repeated_source_ids_raise_after_first_page(
    monkeypatch,
):
    module = import_module("app.crawlers.showstart.crawler")
    requested_pages: list[int] = []
    discovered_batches: list[list[str]] = []

    class FakeClient:
        async def list_params(self):
            return [{"cityName": "北京", "cityCode": 10, "styles": []}]

        async def activity_list(self, **kwargs):
            page_no = kwargs["page_no"]
            requested_pages.append(page_no)
            if page_no > 2:
                raise RuntimeError("unexpected request for page 3")
            return {"result": [_list_record(101), _list_record(102)]}

        async def aclose(self):
            return None

    monkeypatch.setattr(module, "ShowstartClient", FakeClient)
    config = AppConfig()
    config.crawl.enrich_detail = False
    config.crawl.request_delay_seconds = 0

    with pytest.raises(
        RuntimeError,
        match=r"showstart repeated page city='北京' keyword='' page=2 source_ids=101,102",
    ):
        await module.ShowstartCrawler(None, config).crawl(
            cities=["北京"],
            keywords=[],
            max_pages=0,
            on_items_discovered=lambda batch: discovered_batches.append(
                [item.source_id for item in batch]
            ),
        )

    assert requested_pages == [1, 2]
    assert discovered_batches == [["101", "102"]]


@pytest.mark.asyncio
async def test_malformed_list_record_is_logged_and_valid_records_continue(
    monkeypatch,
    caplog,
):
    module = import_module("app.crawlers.showstart.crawler")
    discovered_batches: list[list[str]] = []
    emitted = []

    class FakeClient:
        async def list_params(self):
            return [{"cityName": "北京", "cityCode": 10, "styles": []}]

        async def activity_list(self, **_kwargs):
            return {
                "totalPage": 1,
                "result": [
                    _list_record(101),
                    {"title": "missing id"},
                    _list_record(102),
                ],
            }

        async def aclose(self):
            return None

    monkeypatch.setattr(module, "ShowstartClient", FakeClient)
    config = AppConfig()
    config.crawl.enrich_detail = False
    config.crawl.request_delay_seconds = 0
    caplog.set_level("WARNING")

    items = await module.ShowstartCrawler(None, config).crawl(
        cities=["北京"],
        keywords=[],
        max_pages=0,
        on_item=emitted.append,
        on_items_discovered=lambda batch: discovered_batches.append(
            [item.source_id for item in batch]
        ),
    )

    assert [item.source_id for item in items] == ["101", "102"]
    assert discovered_batches == [["101", "102"]]
    assert [item.source_id for item in emitted] == ["101", "102"]
    assert "showstart malformed list record skipped" in caplog.text
    assert "city=北京" in caplog.text
    assert "keyword=''" in caplog.text
    assert "page=1" in caplog.text
    assert "record=2" in caplog.text


@pytest.mark.asyncio
async def test_all_requested_cities_unsupported_raise_source_error(monkeypatch):
    module = import_module("app.crawlers.showstart.crawler")
    list_calls: list[dict] = []
    discovered_batches: list[list[str]] = []
    client_closed = False

    class FakeClient:
        async def list_params(self):
            return [{"cityName": "北京", "cityCode": 10, "styles": []}]

        async def activity_list(self, **kwargs):
            list_calls.append(kwargs)
            return {"totalPage": 1, "result": []}

        async def aclose(self):
            nonlocal client_closed
            client_closed = True

    monkeypatch.setattr(module, "ShowstartClient", FakeClient)
    config = AppConfig()
    config.crawl.enrich_detail = False

    with pytest.raises(
        RuntimeError,
        match=r"showstart all requested cities unsupported cities=火星,月球",
    ):
        await module.ShowstartCrawler(None, config).crawl(
            cities=["火星", "月球"],
            keywords=[],
            max_pages=0,
            on_items_discovered=lambda batch: discovered_batches.append(
                [item.source_id for item in batch]
            ),
        )

    assert list_calls == []
    assert discovered_batches == []
    assert client_closed is True


@pytest.mark.asyncio
async def test_discovered_callback_error_propagates_before_next_page(monkeypatch):
    module = import_module("app.crawlers.showstart.crawler")
    requested_pages: list[int] = []
    callback_error = RuntimeError("checkpoint unavailable")
    client_closed = False

    class FakeClient:
        async def list_params(self):
            return [{"cityName": "北京", "cityCode": 10, "styles": []}]

        async def activity_list(self, **kwargs):
            requested_pages.append(kwargs["page_no"])
            return {"totalPage": 2, "result": [_list_record(101)]}

        async def aclose(self):
            nonlocal client_closed
            client_closed = True

    async def fail_checkpoint(_items):
        await asyncio.sleep(0)
        raise callback_error

    monkeypatch.setattr(module, "ShowstartClient", FakeClient)
    config = AppConfig()
    config.crawl.enrich_detail = False
    config.crawl.request_delay_seconds = 0

    with pytest.raises(RuntimeError) as exc_info:
        await module.ShowstartCrawler(None, config).crawl(
            cities=["北京"],
            keywords=[],
            max_pages=0,
            on_items_discovered=fail_checkpoint,
        )

    assert exc_info.value is callback_error
    assert requested_pages == [1]
    assert client_closed is True


@pytest.mark.asyncio
async def test_empty_first_page_ends_normally_without_callback(monkeypatch):
    module = import_module("app.crawlers.showstart.crawler")
    requested_pages: list[int] = []
    discovered_batches: list[list[str]] = []

    class FakeClient:
        async def list_params(self):
            return [{"cityName": "北京", "cityCode": 10, "styles": []}]

        async def activity_list(self, **kwargs):
            requested_pages.append(kwargs["page_no"])
            return {"result": []}

        async def aclose(self):
            return None

    monkeypatch.setattr(module, "ShowstartClient", FakeClient)
    config = AppConfig()
    config.crawl.enrich_detail = False

    items = await module.ShowstartCrawler(None, config).crawl(
        cities=["北京"],
        keywords=[],
        max_pages=0,
        on_items_discovered=lambda batch: discovered_batches.append(
            [item.source_id for item in batch]
        ),
    )

    assert items == []
    assert requested_pages == [1]
    assert discovered_batches == []
