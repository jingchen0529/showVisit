"""Poly adapter regressions; fixtures are captured public responses, not a live service."""

import copy
import importlib
import json
from pathlib import Path

import httpx
import pytest

from app.core.config import AppConfig


FIXTURES = Path(__file__).parent / "fixtures/public_sources/poly"


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def crawler(name="PolyCrawler"):
    module = importlib.import_module("app.crawlers.poly.crawler")
    config = AppConfig()
    config.crawl.request_delay_seconds = 0
    config.crawl.detail_delay_seconds = 0
    config.crawl.detail_retry_delay_seconds = 0
    config.crawl.detail_retry_attempts = 1
    return getattr(module, name)(None, config)


@pytest.mark.asyncio
@pytest.mark.parametrize("limit,expected", [(0, 16), (1, 10)])
async def test_theatre_pagination_keeps_all_products_and_ids(limit, expected):
    """A one-based response assumption would skip the second page's six products."""
    def handle(request):
        body = json.loads(request.content)
        assert request.url.path == "/platform-backend/good/shop-pc/products"
        assert request.headers["Channel"] == "theatre_pc"
        assert request.headers["Theater"] == "683"
        return httpx.Response(200, json=fixture(f"fcchbj_list_p{body['page']}"))

    adapter = crawler("ZhongshanCrawler")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        items = [item async for item in adapter.iter_list(client, cities=["北京"], keywords=[], max_pages=limit, category="")]
    assert len(items) == expected
    assert len({item.source_id for item in items}) == expected
    assert items[0].source.value == "fcchbj"
    assert items[0].source_id == "10094700"
    assert items[0].venue_name == "北京中山音乐堂"
    assert items[0].city == "北京"
    assert items[0].raw_payload["record"]["theaterId"] == 683


@pytest.mark.asyncio
async def test_platform_query_filters_city_keyword_without_discarding_long_running_show():
    """Premature list-start filtering loses a show with future sessions but an old start."""
    record = fixture("polyt_beijing_p2")["data"]["records"][1]
    def handle(request):
        body = json.loads(request.content)
        assert body["city"] == "110100"
        assert body["keyword"] == "SIX"
        assert body["categoryId"] == "1099120000000000004"
        assert "startTimeStamp" not in body
        assert request.headers["City-Code"] == "110100"
        return httpx.Response(200, json={"code": "200", "state": "SUCCESS", "data": {"records": [record], "pages": 1, "total": 1, "current": 0}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        items = [item async for item in crawler().iter_list(client, cities=["北京市"], keywords=["SIX"], max_pages=0, category="音乐剧")]
    assert len(items) == 1
    assert items[0].source_id == "9672400"
    assert items[0].source.value == "poly"


# Captured shape of GET /dictionary/place/city/list (2026-12-09): data is a list,
# not the object used by product APIs. Selected rows are enough for routing tests.
CITY_DICTIONARY = {"code": "200", "state": "SUCCESS", "data": [
    {"cityName": "北京市", "regionCode": 110100},
    {"cityName": "上海市", "regionCode": 310100},
    {"cityName": "广州市", "regionCode": 440100},
]}


@pytest.mark.asyncio
async def test_unknown_city_is_explicit_before_any_product_requests():
    def handle(request):
        assert request.method == "GET"
        assert request.url.path == "/platform-backend/dictionary/place/city/list"
        return httpx.Response(200, json=CITY_DICTIONARY)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ValueError, match="不存在"):
            _ = [i async for i in crawler().iter_list(client, cities=["北京", "不存在"], keywords=[], max_pages=1, category="")]


@pytest.mark.asyncio
@pytest.mark.parametrize("cities", [["上海"], ["上海市", "广州"], ["不存在"]])
async def test_beijing_theatre_skips_non_beijing_scopes_without_network(cities):
    def handle(request):
        pytest.fail("fixed Beijing theatre must skip non-Beijing tasks")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        items = [i async for i in crawler("ZhongshanCrawler").iter_list(client, cities=cities, keywords=[], max_pages=1, category="")]
    assert items == []


@pytest.mark.asyncio
async def test_theatre_city_comes_from_own_public_shop_info():
    def handle(request):
        assert request.method == "GET"
        assert str(request.url) == "https://fcchbj.polyt.cn/platform-backend/good/shop/info"
        assert request.headers["Channel"] == "theatre_pc"
        assert request.headers["Flagship-Store"] == "true"
        assert request.headers["Theater"] == "683"
        return httpx.Response(200, json={"state": "SUCCESS", "data": {
            "theaterId": "683", "detailAddress": "北京市中山公园内 中山音乐堂",
        }})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        assert await crawler("ZhongshanCrawler").list_project_cities(client) == [("北京", "110100")]


@pytest.mark.asyncio
@pytest.mark.parametrize(("shop", "error"), [
    ({"theaterId": "40", "detailAddress": "北京市中山公园内 中山音乐堂"}, "剧院编号"),
    ({"theaterId": 683, "detailAddress": "广州市越秀区北京路"}, "北京"),
    ({"theaterId": 683}, "北京"),
])
async def test_theatre_city_rejects_unverified_shop_info(shop, error):
    def handle(request):
        return httpx.Response(200, json={"state": "SUCCESS", "data": shop})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ValueError, match=error):
            await crawler("ZhongshanCrawler").list_project_cities(client)


@pytest.mark.asyncio
async def test_multiple_cities_and_keywords_restart_pagination_and_keep_every_unique_project():
    calls = []; dictionaries = []
    def handle(request):
        if request.method == "GET":
            dictionaries.append(request.url.path)
            return httpx.Response(200, json=CITY_DICTIONARY)
        body = json.loads(request.content)
        city = body["city"]; word = body["keyword"]; page = body["page"]
        assert request.headers["City-Code"] == city
        calls.append((city, word, page))
        # Cross-city / cross-keyword overlap plus one project unique to each scope.
        records = [{"productId": "shared", "productName": "公共项目", "cityName": "北京市"},
                   {"productId": f"{city}-{word}-{page}", "productName": word,
                    "cityName": "上海市" if city == "310100" else "北京市"}]
        return httpx.Response(200, json={"state": "SUCCESS", "data": {"records": records, "pages": 2}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        items = [i async for i in crawler().iter_list(client, cities=["北京市", "北京", "上海"], keywords=["音乐", "舞剧", "音乐"], max_pages=0, category="")]
    assert len(dictionaries) == 1
    assert calls == [(city, word, page) for city in ["110100", "310100"] for word in ["音乐", "舞剧"] for page in [1, 2]]
    assert len(items) == 9
    assert len({i.source_id for i in items}) == 9
    assert next(i for i in items if i.source_id == "310100-音乐-2").city == "上海市"


@pytest.mark.asyncio
async def test_city_query_fallback_uses_requested_city_if_record_lacks_city_name():
    def handle(request):
        if request.method == "GET":
            return httpx.Response(200, json=CITY_DICTIONARY)
        assert json.loads(request.content)["city"] == "310100"
        return httpx.Response(200, json={"state": "SUCCESS", "data": {"records": [{"productId": 42, "productName": "无城市字段"}], "pages": 1}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        items = [i async for i in crawler().iter_list(client, cities=["上海"], keywords=[], max_pages=1, category="")]
    assert items[0].city == "上海"


@pytest.mark.asyncio
@pytest.mark.parametrize("cities", [[], ["全国", "上海"], ["ALL"]])
async def test_nationwide_does_not_load_dictionary_or_force_beijing(cities):
    def handle(request):
        assert request.method == "POST"
        assert "city" not in json.loads(request.content)
        assert "City-Code" not in request.headers
        return httpx.Response(200, json={"state": "SUCCESS", "data": {"records": [
            {"productId": 1, "productName": "沪上项目", "cityName": "上海市"},
            {"productId": 2, "productName": "广州项目", "cityName": "广州市"},
        ], "pages": 1}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        items = [i async for i in crawler().iter_list(client, cities=cities, keywords=[], max_pages=1, category="")]
    assert [i.city for i in items] == ["上海市", "广州市"]


@pytest.mark.asyncio
async def test_theatre_mixed_cities_queries_beijing_once_without_city_dictionary():
    calls = []
    def handle(request):
        assert request.method == "POST"
        assert request.headers["City-Code"] == "110100"
        calls.append(request.url.path)
        return httpx.Response(200, json=fixture("fcchbj_list_p1"))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        items = [i async for i in crawler("ZhongshanCrawler").iter_list(client, cities=["上海", "北京", "北京市"], keywords=[], max_pages=1, category="")]
    assert len(calls) == 1 and len(items) == 10


@pytest.mark.asyncio
@pytest.mark.parametrize("envelope", [
    {"state": "FAIL", "code": "401"},
    {"state": "SUCCESS", "data": {}},
    {"state": "SUCCESS", "data": []},
])
async def test_unusable_city_dictionary_never_falls_back_to_nationwide(envelope):
    def handle(request):
        assert request.method == "GET"
        return httpx.Response(200, json=envelope)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises((ValueError, RuntimeError)):
            _ = [i async for i in crawler().iter_list(client, cities=["上海"], keywords=[], max_pages=1, category="")]


@pytest.mark.asyncio
async def test_repeated_page_raises_instead_of_silently_marking_full_crawl_complete():
    data = fixture("fcchbj_list_p1")
    data["data"].pop("pages")
    data["data"].pop("total")
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=data))) as client:
        items = []
        with pytest.raises(RuntimeError, match="repeated"):
            async for item in crawler("ZhongshanCrawler").iter_list(client, cities=[], keywords=[], max_pages=0, category=""):
                items.append(item)
    assert len(items) == 10


async def enrich_with_responses(adapter, record, responses):
    def handle(request):
        assert request.headers["Theater"] == str(record["theaterId"])
        value = responses[request.url.path]
        if isinstance(value, Exception):
            raise value
        return httpx.Response(200, json=value)
    item = adapter.raw_item(record, city="北京")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        return await adapter.enrich(client, item)


@pytest.mark.asyncio
async def test_detail_merges_all_ticket_policies_and_price_only_sold_out_tier():
    record = fixture("fcchbj_list_p1")["data"]["records"][0]
    shows = fixture("fcchbj_shows")
    standard = copy.deepcopy(shows["data"]["showInfoDetailList"][0]["ticketPriceList"][0])
    standard["salable"] = True
    package = dict(standard, saleclassId=999, priceWay="双人套票（含节目册）", ticketCount=2, price=900, actuallyPrice=900, totalPrices=900, basisPrice=1160)
    package.pop("salable")
    shows["data"]["showInfoDetailList"][0]["ticketPriceList"] = [standard, package]
    prices = fixture("fcchbj_price")
    prices["data"]["priceDtos"] = [prices["data"]["priceDtos"][0], {"ticketPriceId": 999999, "price": 80, "priceGradeShow": "学生票", "soldOut": True}]
    result = await enrich_with_responses(crawler("ZhongshanCrawler"), record, {
        "/platform-backend/good/project/detail/10094700": fixture("fcchbj_detail"),
        "/platform-backend/good/shows/10094700": shows,
        "/platform-backend/good/show/price/17669600": prices,
    })
    detail = result.raw_payload["detail"]
    assert detail["detail_complete"] is True
    assert (detail["ticket_sessions_requested"], detail["ticket_sessions_fetched"], detail["ticket_sessions_failed"]) == (1, 1, [])
    assert detail["theater_id"] == "683"
    assert detail["lat"] == 39.910827
    assert "<p" not in detail["description"]
    assert detail["description"]
    assert len(detail["pictures"]) == 7
    assert all(url.startswith("https://") for url in detail["pictures"])
    assert result.sessions_raw[0]["start_time"] == "2027-01-16 19:30:00"
    assert result.sessions_raw[0]["status"] == "onsale"
    tiers = result.sessions_raw[0]["ticket_tiers"]
    assert len(tiers) == 3
    assert len({tier["sku_id"] for tier in tiers}) == 3
    assert tiers[0]["price"] == 580
    assert tiers[0]["salable"] is True
    assert tiers[1]["price"] == 900
    assert tiers[1]["original_price"] == 1160
    assert tiers[1]["ticket_count"] == 2
    assert tiers[1]["price_kind"] == "package"
    assert "双人套票（含节目册）" in tiers[1]["name"]
    assert tiers[1]["salable"] is False
    assert tiers[2]["status"] == "sold_out"
    assert tiers[2]["price"] == 80


@pytest.mark.asyncio
async def test_each_session_prices_fetched_and_partial_failure_keeps_other_sessions():
    record = fixture("polyt_beijing_p2")["data"]["records"][1]
    shows = fixture("polyt_shows_six")
    shows["data"]["showInfoDetailList"] = shows["data"]["showInfoDetailList"][:2]
    result = await enrich_with_responses(crawler(), record, {
        "/platform-backend/good/project/detail/9672400": fixture("polyt_detail_six"),
        "/platform-backend/good/shows/9672400": shows,
        "/platform-backend/good/show/price/16839800": {"state": "FAIL", "code": "502", "errors": ["temporary"]},
        "/platform-backend/good/show/price/17202300": fixture("polyt_price_six"),
    })
    detail = result.raw_payload["detail"]
    assert detail["detail_complete"] is False
    assert detail["ticket_sessions_requested"] == 2
    assert detail["ticket_sessions_fetched"] == 1
    assert any("16839800" in str(failure) for failure in detail["ticket_sessions_failed"])
    assert len(result.sessions_raw) == 2
    assert len(result.sessions_raw[0]["ticket_tiers"]) == len(shows["data"]["showInfoDetailList"][0]["ticketPriceList"])
    assert result.sessions_raw[1]["ticket_tiers"]
    assert not any(tier["salable"] for session in result.sessions_raw for tier in session["ticket_tiers"])


@pytest.mark.asyncio
async def test_failed_detail_does_not_erase_list_or_prevent_sessions():
    record = fixture("fcchbj_list_p1")["data"]["records"][0]
    result = await enrich_with_responses(crawler("ZhongshanCrawler"), record, {
        "/platform-backend/good/project/detail/10094700": {"state": "FAIL", "code": "500", "errors": ["temporary"]},
        "/platform-backend/good/shows/10094700": fixture("fcchbj_shows"),
        "/platform-backend/good/show/price/17669600": fixture("fcchbj_price"),
    })
    assert result.title == "蓝色多瑙河—世界童声合唱·新春音乐会"
    assert result.raw_payload["detail"]["detail_complete"] is False
    assert result.raw_payload["detail"]["errors"]
    assert len(result.sessions_raw) == 1
    assert result.sessions_raw[0]["ticket_tiers"]


@pytest.mark.asyncio
async def test_malformed_price_response_keeps_session_policy_tiers_as_partial():
    record = fixture("fcchbj_list_p1")["data"]["records"][0]
    result = await enrich_with_responses(crawler("ZhongshanCrawler"), record, {
        "/platform-backend/good/project/detail/10094700": fixture("fcchbj_detail"),
        "/platform-backend/good/shows/10094700": fixture("fcchbj_shows"),
        "/platform-backend/good/show/price/17669600": {"state": "SUCCESS", "code": "200", "data": {"priceDtos": None}},
    })
    assert result.raw_payload["detail"]["detail_complete"] is False
    assert result.sessions_raw[0]["ticket_tiers"]


def test_numeric_counts_and_incomplete_status_do_not_invent_availability():
    adapter = crawler()
    tiers = adapter.ticket_tiers({"ticketPriceList": [
        {"priceId": 1, "reservedCount": 40, "price": 100, "status": "05"},
        {"priceId": 2, "price": 80, "statusName": "在售", "salable": False},
        {"priceId": 3, "price": 80, "salable": True, "soldOut": "1"},
    ]}, {})
    assert [(tier["status"], tier["salable"]) for tier in tiers] == [
        ("unknown", False), ("unknown", False), ("sold_out", False),
    ]


def test_real_discount_policy_uses_display_price_not_actually_price():
    """Observed 70%-price records retain the full face value in actuallyPrice."""
    show = fixture("fcchbj_shows")["data"]["showInfoDetailList"][0]
    tiers = crawler().ticket_tiers(show, fixture("fcchbj_price")["data"])
    discount = next(tier for tier in tiers if "100X0.7" in tier["name"])
    assert discount["price"] == 70
    assert discount["original_price"] == 100
    assert discount["price_kind"] == "promotion"


@pytest.mark.asyncio
@pytest.mark.parametrize(("date_text", "expected"), [
    ("2023.02.17-2024.12.31", "2024-12-31"),
    ("2023.03.06-12.31", "2023-12-31"),
    ("2023.09.22-09.23", "2023-09-23"),
    ("2024.05.01-05.05", "2024-05-05"),
    ("2023.12.31-01.05", "2024-01-05"),
])
async def test_ended_empty_calendar_is_expired_without_inventing_a_session(date_text, expected):
    from datetime import datetime
    from app.crawlers.public_http import discard_reason

    record = fixture("polyt_beijing_p1")["data"]["records"][1]
    detail = fixture("polyt_detail_six")
    product_id = record["productId"]
    detail["data"].update(productId=int(product_id), showStartToEndTime=date_text)
    result = await enrich_with_responses(crawler(), record, {
        f"/platform-backend/good/project/detail/{product_id}": detail,
        f"/platform-backend/good/shows/{product_id}": {
            "state": "SUCCESS", "data": {"productStatus": "07", "showInfoDetailList": []},
        },
    })
    assert result.end_time_raw == expected
    assert result.status_raw == "ended"
    assert not result.sessions_raw
    assert result.raw_payload["detail"]["detail_complete"] is False
    assert discard_reason(result, now=datetime(2026, 12, 9)) == "已过期项目"


@pytest.mark.asyncio
async def test_long_running_exhibition_does_not_expire_at_its_only_session_start():
    from datetime import datetime
    from app.crawlers.public_http import discard_reason

    record = fixture("polyt_beijing_p1")["data"]["records"][6]
    detail = fixture("polyt_detail_six")
    product_id = record["productId"]
    detail["data"].update(productId=int(product_id), showStartToEndTime="2026.09.24-2027.03.31")
    shows = fixture("polyt_shows_six")
    session = shows["data"]["showInfoDetailList"][0]
    session.update(happenTime=None, showTime="2026.09.24 10:00", theaterId=record["theaterId"])
    shows["data"]["showInfoDetailList"] = [session]
    result = await enrich_with_responses(crawler(), record, {
        f"/platform-backend/good/project/detail/{product_id}": detail,
        f"/platform-backend/good/shows/{product_id}": shows,
        f"/platform-backend/good/show/price/{session['showId']}": fixture("polyt_price_six"),
    })
    assert result.start_time_raw == "2026-09-24 10:00:00"
    assert result.end_time_raw == "2027-03-31"
    assert "end_time" not in result.sessions_raw[0]
    assert not discard_reason(result, now=datetime(2026, 12, 9))


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["project", "session_date", "invalid_epoch", "no_sessions"])
async def test_incomplete_project_or_session_date_never_claims_complete(missing):
    record = fixture("fcchbj_list_p1")["data"]["records"][0]
    project = fixture("fcchbj_detail")
    shows = fixture("fcchbj_shows")
    if missing == "project":
        project["data"] = {}
    elif missing == "session_date":
        shows["data"]["showInfoDetailList"][0].update(happenTime=None, showTime="待定")
    elif missing == "invalid_epoch":
        shows["data"]["showInfoDetailList"][0].update(happenTime=0, showTime="待定")
    else:
        shows["data"]["showInfoDetailList"] = []
    result = await enrich_with_responses(crawler("ZhongshanCrawler"), record, {
        "/platform-backend/good/project/detail/10094700": project,
        "/platform-backend/good/shows/10094700": shows,
        "/platform-backend/good/show/price/17669600": fixture("fcchbj_price"),
    })
    assert result.raw_payload["detail"]["detail_complete"] is False
    assert result.raw_payload["detail"]["errors"]
    if missing != "no_sessions":
        assert result.sessions_raw[0]["ticket_tiers"]


@pytest.mark.asyncio
async def test_ambiguous_dictionary_name_does_not_choose_arbitrary_region():
    data = copy.deepcopy(CITY_DICTIONARY)
    data['data'] += [
        {'cityName': '省直辖县级行政区划', 'regionCode': 419000},
        {'cityName': '省直辖县级行政区划', 'regionCode': 469000},
    ]
    def handle(request):
        assert request.method == 'GET'
        return httpx.Response(200, json=data)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ValueError, match='ambiguous'):
            _ = [i async for i in crawler().iter_list(client, cities=['省直辖县级行政区划'], keywords=[], max_pages=1, category='')]


@pytest.mark.asyncio
async def test_max_pages_applies_to_each_city_not_only_first_city():
    visited = []
    def handle(request):
        if request.method == 'GET':
            return httpx.Response(200, json=CITY_DICTIONARY)
        body = json.loads(request.content)
        visited.append((body['city'], body['page']))
        return httpx.Response(200, json={'state': 'SUCCESS', 'data': {'records': [
            {'productId': body['city'], 'productName': '演出', 'cityName': '上海市' if body['city'] == '310100' else '北京市'},
        ], 'pages': 99}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        items = [i async for i in crawler().iter_list(client, cities=['北京','上海'], keywords=[], max_pages=1, category='')]
    assert visited == [('110100', 1), ('310100', 1)]
    assert len(items) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize('mutation', [
    'empty_both', 'empty_grades', 'nan_policy', 'negative_policy', 'missing_policy_id',
    'invalid_policy_row', 'nan_grade', 'missing_grade_id', 'invalid_grade_row',
])
async def test_empty_or_invalid_tiers_mark_failed_session_without_losing_other_sessions(mutation):
    record = fixture('fcchbj_list_p1')['data']['records'][0]
    shows = fixture('fcchbj_shows')
    first = shows['data']['showInfoDetailList'][0]
    second = copy.deepcopy(first)
    second['showId'] = 99999001
    shows['data']['showInfoDetailList'].append(second)
    prices = fixture('fcchbj_price')
    if mutation == 'empty_both':
        first['ticketPriceList'] = []
        prices['data']['priceDtos'] = []
    elif mutation == 'empty_grades':
        prices['data']['priceDtos'] = []
    elif mutation == 'nan_policy':
        first['ticketPriceList'][0]['price'] = 'NaN'
    elif mutation == 'negative_policy':
        first['ticketPriceList'][0]['price'] = -1
    elif mutation == 'missing_policy_id':
        first['ticketPriceList'][0].pop('priceId')
    elif mutation == 'invalid_policy_row':
        first['ticketPriceList'].append(None)
    elif mutation == 'nan_grade':
        prices['data']['priceDtos'][0]['price'] = 'NaN'
    elif mutation == 'missing_grade_id':
        prices['data']['priceDtos'][0].pop('ticketPriceId')
    else:
        prices['data']['priceDtos'].append(None)
    result = await enrich_with_responses(crawler('ZhongshanCrawler'), record, {
        '/platform-backend/good/project/detail/10094700': fixture('fcchbj_detail'),
        '/platform-backend/good/shows/10094700': shows,
        '/platform-backend/good/show/price/17669600': prices,
        '/platform-backend/good/show/price/99999001': fixture('fcchbj_price'),
    })
    detail = result.raw_payload['detail']
    assert detail['detail_complete'] is False
    assert detail['ticket_sessions_requested'] == 2
    assert detail['ticket_sessions_fetched'] == 1
    assert len(detail['ticket_sessions_failed']) == 1
    assert detail['ticket_sessions_failed'][0]['show_id'] == '17669600'
    assert len(result.sessions_raw) == 2
    assert result.sessions_raw[1]['ticket_tiers']
    assert all(t['price'] is None or t['price'] >= 0 for t in result.sessions_raw[0]['ticket_tiers'])
    if mutation != 'empty_both':
        assert result.sessions_raw[0]['ticket_tiers']


@pytest.mark.asyncio
async def test_positive_total_with_empty_records_raises_pagination_error():
    def handle(request):
        return httpx.Response(200, json={"state": "SUCCESS", "data": {"records": [], "total": 23, "pages": 3}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(RuntimeError, match="incomplete list"):
            _ = [i async for i in crawler().iter_list(client, cities=["北京"], keywords=[], max_pages=0, category="")]


def test_poly_student_zero_price_and_zero_ticket_count_survive_normalization():
    from app.pipeline.normalize import normalize_items

    adapter = crawler()
    tiers = adapter.ticket_tiers(
        {
            "ticketPriceList": [
                {
                    "priceId": 1,
                    "priceName": "学生票",
                    "price": 80,
                    "policyType": "01",
                    "packages": False,
                    "ticketCount": 1,
                    "salable": True,
                },
                {
                    "priceId": 2,
                    "priceName": "零元占位",
                    "price": 0,
                    "policyType": "01",
                    "packages": False,
                    "ticketCount": 1,
                    "salable": True,
                },
                {
                    "priceId": 3,
                    "priceName": "未知张数标准票",
                    "price": 180,
                    "policyType": "01",
                    "packages": False,
                    "ticketCount": 0,
                    "salable": True,
                },
                {
                    "priceId": 4,
                    "priceName": "标准单人票",
                    "price": 280,
                    "policyType": "01",
                    "packages": False,
                    "ticketCount": 1,
                    "salable": True,
                },
            ]
        },
        {},
    )
    by_name = {t["name"].split(" · ")[0]: t for t in tiers}
    assert by_name["学生票"]["price_kind"] == "student"
    assert by_name["零元占位"]["price_kind"] == "unknown"
    assert by_name["零元占位"]["status"] == "unknown"
    assert by_name["零元占位"]["salable"] is False
    assert by_name["未知张数标准票"]["ticket_count"] is None
    assert by_name["标准单人票"]["price_kind"] == "standard"

    raw = adapter.raw_item({"productId": "9001", "productName": "边界测试音乐会", "cityName": "北京市"})
    raw.sessions_raw = [{"id": "s1", "start_time": "2027-01-10 19:30:00", "status": "onsale", "ticket_tiers": tiers}]
    raw.raw_payload["detail"]["detail_complete"] = True
    shows = normalize_items([raw])
    assert len(shows) == 1
    assert shows[0].extras["available_single_min_price"] == 280
    assert shows[0].extras["available_single_max_price"] == 280
