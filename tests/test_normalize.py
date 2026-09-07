import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import app.pipeline.normalize as normalize_module
import app.utils.timeparse as timeparse_module
from app.models import RawShowItem, Show, ShowSession, SourcePlatform, ShowStatus, Venue
from app.pipeline.normalize import (
    map_status,
    normalize_items,
    normalize_one,
    split_show_by_sessions,
)
from app.utils.timeparse import parse_price_range, parse_chinese_datetime


def test_map_status():
    assert map_status("在售") == ShowStatus.ONSALE
    assert map_status("已售罄") == ShowStatus.SOLD_OUT
    assert map_status("预售中") == ShowStatus.PRESALE
    assert map_status("") == ShowStatus.UNKNOWN


def test_parse_price_range():
    p = parse_price_range("280-1280元")
    assert p.min_price == 280
    assert p.max_price == 1280

    p2 = parse_price_range("￥580")
    assert p2.min_price == 580
    assert p2.max_price == 580

    p3 = parse_price_range("票价待定")
    assert p3.min_price is None


def test_parse_datetime():
    dt = parse_chinese_datetime("2026.07.18 19:30")
    assert dt is not None
    assert dt.year == 2026
    assert dt.month == 7
    assert dt.day == 18
    assert dt.tzinfo is None


def test_price_ladder_from_ticket_tiers():
    from app.pipeline.normalize import format_price_ladder, build_price_range

    assert format_price_ladder([280, 80, 180, 80]) == "80|180|280"
    pr = build_price_range(tier_prices=[1080, 80, 180], price_raw="旧")
    assert pr.raw == "80|180|1080"
    assert pr.min_price == 80
    assert pr.max_price == 1080

    raw = RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id="p1",
        title="票档测试",
        sessions_raw=[
            {
                "id": "s1",
                "name": "场1",
                "start_time": "2026-08-01 19:30",
                "ticket_tiers": [
                    {"name": "A", "price": 90},
                    {"name": "B", "price": 180},
                    {"name": "C", "price": 280},
                ],
            }
        ],
    )
    show = normalize_one(raw)
    assert show is not None
    assert show.price.raw == "90|180|280"


def test_parse_datetime_date_range_uses_start_and_stays_naive():
    """大麦区间时间不得被 dateutil 误解析成非法时区 offset。"""
    dt = parse_chinese_datetime("2026.07.18-2026.07.20")
    assert dt is not None
    assert (dt.year, dt.month, dt.day) == (2026, 7, 18)
    assert dt.tzinfo is None

    # 曾触发: offset must be a timedelta strictly between ±24h
    dt2 = parse_chinese_datetime("2026.01.01-12.31")
    assert dt2 is not None
    assert (dt2.year, dt2.month, dt2.day) == (2026, 1, 1)
    assert dt2.tzinfo is None

    dt3 = parse_chinese_datetime("2026.07.18 19:30-21:30")
    assert dt3 is not None
    assert (dt3.hour, dt3.minute) == (19, 30)
    assert dt3.tzinfo is None


def test_normalize_date_range_does_not_raise():
    raw = RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id="range-1",
        title="区间时间演出",
        city="北京",
        start_time_raw="2026.01.01-12.31",
    )
    show = normalize_one(raw)
    assert show is not None
    assert show.start_time is not None
    # 可 JSON 序列化（曾在 model_dump 时炸 offset）
    payload = show.model_dump(mode="json")
    assert "2026-01-01" in (payload.get("start_time") or "")


def test_date_range_is_not_counted_as_a_concrete_session():
    raw = RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id="range-summary",
        title="长档期演出",
        city="北京",
        start_time_raw="2026.08.07-08.23",
    )

    aggregate = normalize_one(raw)
    assert aggregate is not None
    assert aggregate.sessions == []

    split = normalize_items([raw])
    assert len(split) == 1
    assert split[0].start_time is None
    assert split[0].sessions == []


def test_normalize_damai_raw():
    raw = RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id="12345",
        title="周杰伦演唱会",
        city="北京",
        venue_name="北京 | 国家体育场",
        price_raw="380-1680",
        status_raw="在售",
        start_time_raw="2026-08-01 19:30",
        url="https://detail.damai.cn/item.htm?id=12345",
    )
    show = normalize_one(raw)
    assert show is not None
    assert show.id == "damai:12345"
    assert show.source == SourcePlatform.DAMAI
    assert show.venue.city == "北京"
    assert show.price.min_price == 380
    assert show.status == ShowStatus.ONSALE
    assert show.start_time is not None


@pytest.mark.parametrize(
    "detail",
    [
        {},
        {"tickets": [{}]},
        {"performers": [{}]},
        {"performers": [{"name": "  "}]},
        {"site": {}},
        {"site": {"name": "", "address": "  ", "latitude": 0}},
        {"site": {"latitude": True}},
        {"site": {"latitude": float("nan")}},
        {"site": {"longitude": float("inf")}},
        {"site": {"longitude": float("-inf")}},
        {"picture": ["", None]},
        {"picture": [1]},
        {"content": "<p> </p>"},
    ],
)
def test_showstart_value_less_detail_is_pending_after_normalize(detail):
    """空或嵌套字段无有效值的详情不能伪装成已富化完成。"""
    from app.crawlers.showstart.crawler import ShowstartCrawler

    raw = ShowstartCrawler._raw_item(
        {
            "id": 501,
            "title": "秀动空详情测试",
            "cityName": "北京",
            "showTime": "2099/01/01 20:00",
        },
        detail,
    )
    show = normalize_one(raw)

    assert raw.raw_payload["detail"] == {}
    assert raw.sessions_raw == []
    assert show is not None
    assert show.extras["detail_enriched"] is False
    assert show.extras["detail_complete"] is False
    assert show.extras["detail_pending"] is True


@pytest.mark.parametrize(
    "detail",
    [
        {"picture": ["https://img.example/real.jpg"]},
        {"site": {"latitude": 39.9}},
        {"site": {"longitude": "116.4"}},
    ],
)
def test_showstart_real_picture_or_finite_coordinate_is_complete(detail):
    """真实图片与有限坐标仍是可消费的详情数据。"""
    from app.crawlers.showstart.crawler import ShowstartCrawler

    raw = ShowstartCrawler._raw_item(
        {
            "id": 503,
            "title": "秀动有效详情测试",
            "cityName": "北京",
            "showTime": "2099/01/01 20:00",
        },
        detail,
    )
    show = normalize_one(raw)

    assert raw.raw_payload["detail"]["detail_complete"] is True
    assert len(raw.sessions_raw) == 1
    assert show is not None
    assert show.extras["detail_complete"] is True
    assert show.extras["detail_pending"] is False


def test_showstart_ticket_status_and_complete_detail_survive_normalize():
    """可用详情的项目、场次及票档状态必须完整进入统一模型。"""
    from app.crawlers.showstart.crawler import ShowstartCrawler

    now = datetime.now()
    raw = ShowstartCrawler._raw_item(
        {
            "id": 502,
            "title": "秀动在售测试",
            "cityName": "北京",
            "showTime": (now + timedelta(days=30)).strftime("%Y/%m/%d 20:00"),
        },
        {
            "tickets": [
                {
                    "id": 77,
                    "ticketName": "现场票",
                    "sellPriceStr": "180",
                    "startTime": (now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),
                    "endTime": (now + timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),
                }
            ]
        },
    )
    show = normalize_one(raw)

    assert show is not None
    assert show.status == ShowStatus.ONSALE
    assert show.sessions[0].status == ShowStatus.ONSALE
    assert show.sessions[0].ticket_tiers[0].status == "onsale"
    assert show.sessions[0].ticket_tiers[0].salable is True
    assert show.extras["detail_complete"] is True
    assert show.extras["detail_pending"] is False


def test_normalize_dedupe():
    raws = [
        RawShowItem(source=SourcePlatform.MAOYAN, source_id="1", title="A"),
        RawShowItem(source=SourcePlatform.MAOYAN, source_id="1", title="A"),
        RawShowItem(source=SourcePlatform.DAMAI, source_id="1", title="A"),
    ]
    shows = normalize_items(raws)
    assert len(shows) == 2
    # 拆分后无有效日期的兜底条 id 带 :1 后缀
    ids = {s.id for s in shows}
    assert ids == {"maoyan:1:1", "damai:1:1"}


def test_fallback_source_id_is_stable_across_python_hash_seeds():
    script = """
from app.models import RawShowItem, SourcePlatform
from app.pipeline.normalize import normalize_one

raw = RawShowItem(
    source=SourcePlatform.DAMAI,
    source_id="",
    url="https://example.test/show/unknown",
    title="无平台 ID 演出",
    venue_name="稳定场馆",
    start_time_raw="2030-01-02 19:30",
)
show = normalize_one(raw)
assert show is not None
print(show.source_id)
"""
    source_ids = []
    for seed in ("1", "2"):
        env = {
            **os.environ,
            "PYTHONHASHSEED": seed,
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        source_ids.append(
            subprocess.check_output(
                [sys.executable, "-B", "-c", script],
                cwd=Path(__file__).resolve().parents[1],
                env=env,
                text=True,
            ).strip()
        )

    assert source_ids[0] == source_ids[1]
    assert re.fullmatch(r"unknown-[0-9a-f]{64}", source_ids[0])


def _freeze_timeparse_year(monkeypatch, year: int) -> None:
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(year, 1, 1, tzinfo=tz)

    monkeypatch.setattr(timeparse_module, "datetime", FrozenDateTime)


def test_fallback_source_id_without_explicit_year_is_stable_across_years(
    monkeypatch,
):
    raw = RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id="",
        url="https://example.test/show/yearless",
        title="跨年稳定项目",
        venue_name="稳定剧场",
        start_time_raw="9月1日 19:30",
        end_time_raw="9月1日 21:30",
    )

    _freeze_timeparse_year(monkeypatch, 2026)
    first = normalize_module._fallback_source_id(raw)
    _freeze_timeparse_year(monkeypatch, 2027)
    second = normalize_module._fallback_source_id(raw)

    assert second == first


def test_session_identity_without_explicit_year_is_stable_across_years(
    monkeypatch,
):
    show = Show(
        id="damai:yearless-session",
        source=SourcePlatform.DAMAI,
        source_id="yearless-session",
        title="跨年稳定场次",
        venue=Venue(name="稳定剧场"),
    )

    def identity_at(year: int) -> str:
        _freeze_timeparse_year(monkeypatch, year)
        session = ShowSession(
            name="晚场",
            start_time=timeparse_module.parse_chinese_datetime("9月1日 19:30"),
            end_time=timeparse_module.parse_chinese_datetime("9月1日 21:30"),
            raw_time="9月1日 19:30-21:30",
        )
        return normalize_module._session_identity(show, session)

    assert identity_at(2026) == identity_at(2027)


def test_session_identity_with_explicit_year_uses_canonical_datetime():
    show = Show(
        id="damai:explicit-year",
        source=SourcePlatform.DAMAI,
        source_id="explicit-year",
        title="显式年份场次",
        venue=Venue(name="稳定剧场"),
    )
    first = ShowSession(
        name="晚场",
        start_time=datetime(2030, 9, 1, 19, 30),
        end_time=datetime(2030, 9, 1, 21, 30),
        raw_time="2030.09.01 19:30-21:30",
    )
    second = first.model_copy(update={"raw_time": "2030-09-01 19:30 至 21:30"})

    assert normalize_module._session_identity(
        show, first
    ) == normalize_module._session_identity(show, second)


def _raw_with_session_records(source_id: str, sessions: list[dict]) -> RawShowItem:
    return RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id=source_id,
        title="稳定场次 ID 测试",
        venue_name="测试剧场",
        sessions_raw=sessions,
    )


def _ids_by_platform_session(raw: RawShowItem) -> dict[str, str]:
    return {
        show.sessions[0].session_id: show.id
        for show in normalize_items([raw])
        if show.sessions
    }


def test_inserting_an_earlier_session_keeps_existing_session_ids():
    original = _raw_with_session_records(
        "insert-earlier",
        [
            {"id": "a", "name": "A", "start_time": "2030-01-02 19:30"},
            {"id": "b", "name": "B", "start_time": "2030-01-03 19:30"},
        ],
    )
    inserted = _raw_with_session_records(
        "insert-earlier",
        [
            {"id": "new", "name": "更早场", "start_time": "2030-01-01 19:30"},
            *original.sessions_raw,
        ],
    )

    before = _ids_by_platform_session(original)
    after = _ids_by_platform_session(inserted)

    assert after["a"] == before["a"]
    assert after["b"] == before["b"]


def test_deleting_a_middle_session_keeps_remaining_session_ids():
    original = _raw_with_session_records(
        "delete-middle",
        [
            {"id": "a", "name": "A", "start_time": "2030-02-01 19:30"},
            {"id": "b", "name": "B", "start_time": "2030-02-02 19:30"},
            {"id": "c", "name": "C", "start_time": "2030-02-03 19:30"},
        ],
    )
    deleted = _raw_with_session_records(
        "delete-middle", [original.sessions_raw[0], original.sessions_raw[2]]
    )

    before = _ids_by_platform_session(original)
    after = _ids_by_platform_session(deleted)

    assert after["a"] == before["a"]
    assert after["c"] == before["c"]


def test_equal_time_collision_suffixes_are_deterministic_after_reorder():
    sessions = [
        {
            "name": "同名场次",
            "start_time": "2030-03-01 19:30",
            "ticket_tiers": [{"sku_id": "cheap", "price": 100}],
        },
        {
            "name": "同名场次",
            "start_time": "2030-03-01 19:30",
            "ticket_tiers": [{"sku_id": "vip", "price": 500}],
        },
    ]

    def ids_by_price(raw_sessions: list[dict]) -> dict[float, str]:
        return {
            show.sessions[0].ticket_tiers[0].price: show.id
            for show in normalize_items(
                [_raw_with_session_records("collision", raw_sessions)]
            )
        }

    before = ids_by_price(sessions)
    after = ids_by_price(list(reversed(sessions)))

    assert after == before
    assert len(set(before.values())) == 2
    assert all(
        re.fullmatch(r"damai:collision:s:[0-9a-f]{16}(?::\d+)?", show_id)
        for show_id in before.values()
    )


def test_session_id_survives_single_to_multiple_transition():
    stable = {"id": "stable", "name": "稳定场", "start_time": "2030-04-02 19:30"}
    single = _raw_with_session_records("single-multi", [stable])
    multiple = _raw_with_session_records(
        "single-multi",
        [
            {"id": "earlier", "name": "新增场", "start_time": "2030-04-01 19:30"},
            stable,
        ],
    )

    single_id = _ids_by_platform_session(single)["stable"]
    multiple_id = _ids_by_platform_session(multiple)["stable"]

    assert single_id == multiple_id
    assert re.fullmatch(r"damai:single-multi:s:[0-9a-f]{16}", single_id)


def _raw_with_sessions(source_id: str, session_times: list[str], title: str = "拆分测试"):
    return RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id=source_id,
        title=title,
        sessions_raw=[
            {"id": f"s{i}", "name": t, "start_time": t}
            for i, t in enumerate(session_times, start=1)
        ],
    )


def test_split_multi_day_into_multiple_rows():
    """跨多日的演出按场次拆成稳定 ID 的多条记录并按时间升序。"""
    raw = _raw_with_sessions(
        "978489769120",
        ["2026-07-28 15:00", "2026-07-26 15:00", "2026-07-27 11:00"],
    )
    shows = normalize_items([raw])
    assert len(shows) == 3
    ids = [s.id for s in shows]
    assert len(set(ids)) == 3
    assert all(
        re.fullmatch(r"damai:978489769120:s:[0-9a-f]{16}", show_id)
        for show_id in ids
    )
    starts = [s.start_time.strftime("%Y-%m-%d") for s in shows]
    assert starts == ["2026-07-26", "2026-07-27", "2026-07-28"]
    # 每条只保留自身一个场次
    assert all(len(s.sessions) == 1 for s in shows)


def test_split_same_day_multiple_sessions_each_row():
    """同一天多个场次也各拆一条（每场次一条）。"""
    raw = _raw_with_sessions(
        "950252691257",
        ["2026-07-26 15:00", "2026-07-26 17:00", "2026-07-26 19:00"],
    )
    shows = normalize_items([raw])
    assert len(shows) == 3
    assert len({s.id for s in shows}) == 3
    assert all(
        re.fullmatch(r"damai:950252691257:s:[0-9a-f]{16}", show.id)
        for show in shows
    )
    hours = sorted(s.start_time.hour for s in shows)
    assert hours == [15, 17, 19]


def test_split_uses_date_key_when_session_name_contains_other_numbers():
    """dateKey 应覆盖场次名称里的生日/曲目数字，不能误解析成 0520 年。"""
    raw = RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id="date-key-1",
        title="日期键测试",
        sessions_raw=[
            {
                "id": "p1",
                "name": "2026-07-26 周日(陈粒生日) 16:00，歌曲专题",
                "start_time": "2026-07-26 周日(陈粒生日) 16:00，歌曲专题",
                "date_key": "20260726",
            },
            {
                "id": "p2",
                "name": "7.26周日22:00～打烊，R&B/民谣",
                "start_time": "7.26周日22:00～打烊，R&B/民谣",
                "date_key": "20260726",
            },
        ],
    )

    shows = normalize_items([raw])

    assert len(shows) == 2
    assert [(s.start_time.year, s.start_time.hour) for s in shows] == [
        (2026, 16),
        (2026, 22),
    ]


def test_split_skips_invalid_year_sessions():
    """年份越界（如 0520/2820）的场次视为无效日期被跳过。"""
    raw = _raw_with_sessions(
        "844032523185",
        ["0520-08-01 16:00", "2026-07-26 16:00", "2820-07-01 20:00"],
    )
    shows = normalize_items([raw])
    # 只有 2026-07-26 那条有效
    assert len(shows) == 1
    assert re.fullmatch(r"damai:844032523185:s:[0-9a-f]{16}", shows[0].id)
    assert shows[0].start_time.year == 2026


def test_split_does_not_inherit_parent_end_time_when_original_has_multiple_sessions():
    show = Show(
        id="showstart:mixed-validity",
        source=SourcePlatform.SHOWSTART,
        source_id="mixed-validity",
        title="原始多场仅一场日期有效",
        start_time=datetime(2026, 10, 1, 19, 30),
        end_time=datetime(2026, 10, 1, 22, 0),
        sessions=[
            ShowSession(
                session_id="valid",
                start_time=datetime(2026, 10, 1, 19, 30),
            ),
            ShowSession(
                session_id="invalid",
                start_time=datetime(1999, 10, 2, 19, 30),
            ),
        ],
    )

    split = split_show_by_sessions(show)

    assert len(split) == 1
    assert split[0].sessions[0].session_id == "valid"
    assert split[0].end_time is None


def test_split_all_invalid_dates_keeps_one_fallback():
    """整条演出所有场次都无有效日期时保留一条兜底，start_time 置 None。"""
    raw = _raw_with_sessions("999", ["0520-08-01 16:00", "2820-07-01 20:00"])
    shows = normalize_items([raw])
    assert len(shows) == 1
    assert shows[0].id == "damai:999:1"
    assert shows[0].start_time is None
    assert split_show_by_sessions(shows[0])[0].id == shows[0].id


def test_split_recomputes_price_per_session():
    """拆分后价格按各自场次的票档重算。"""
    raw = RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id="price-split",
        title="分场价格",
        sessions_raw=[
            {
                "id": "s1",
                "name": "早场",
                "start_time": "2026-08-01 15:00",
                "ticket_tiers": [{"name": "A", "price": 80}, {"name": "B", "price": 180}],
            },
            {
                "id": "s2",
                "name": "晚场",
                "start_time": "2026-08-02 19:30",
                "ticket_tiers": [{"name": "C", "price": 280}, {"name": "D", "price": 580}],
            },
        ],
    )
    shows = normalize_items([raw])
    assert len(shows) == 2
    by_name = {s.sessions[0].name: s for s in shows}
    assert by_name["早场"].price.raw == "80|180"
    assert by_name["晚场"].price.raw == "280|580"
