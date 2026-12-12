"""Contract tests against captured anonymous Daeyes responses."""
import copy
import hashlib
import json
from datetime import datetime
from importlib import import_module
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.core.config import AppConfig
from app.crawlers.public_http import discard_reason
from app.pipeline.normalize import normalize_items

FIXTURES = Path(__file__).parent / 'fixtures/public_sources/daeyes'


def fixture(name):
    return json.loads((FIXTURES / f'{name}.json').read_text())


def crawler():
    cls = import_module('app.crawlers.daeyes.crawler').DaeyesCrawler
    config = AppConfig()
    config.crawl.request_delay_seconds = 0
    config.crawl.detail_retry_attempts = 1
    return cls(None, config)


@pytest.mark.asyncio
@pytest.mark.parametrize('max_pages,expected', [(0, 20), (1, 10)])
async def test_real_city_mapping_pagination_and_signed_search(max_pages, expected):
    seen = []
    def serve(request):
        payload = json.loads(request.content)
        if request.url.path.endswith('searchCityList'):
            return httpx.Response(200, json=fixture('cities'))
        if request.url.path.endswith('getCategoryList'):
            return httpx.Response(200, json=fixture('categories'))
        assert request.url.path.endswith('searchProject')
        assert payload['cityId'] == '110100'
        assert payload['keyword'] == '音乐'
        assert payload['categoryId'] == 2
        keys = ['cityId', 'requestSource', 'categoryId', 'current', 'size', 'keyword',
                'beginTime', 'endTime', 'minPrice', 'maxPrice', 'timestamp']
        assert payload['uuid'] == hashlib.md5(''.join(str(payload[k]) for k in keys).encode()).hexdigest()
        seen.append(payload['current'])
        page = fixture('list' if payload['current'] == 1 else 'list_page2')
        page['data']['total'] = 20
        return httpx.Response(200, json=page)
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        items = [item async for item in crawler().iter_list(
            client, cities=['北京'], keywords=['音乐'], max_pages=max_pages, category='音乐会')]
    assert len(items) == expected
    assert len(set(i.source_id for i in items)) == expected
    assert seen == ([1, 2] if max_pages == 0 else [1])
    assert all(i.category == '音乐会' for i in items)
    assert items[0].city == '北京'


@pytest.mark.asyncio
async def test_unknown_city_does_not_fall_back_to_nationwide():
    def serve(request):
        assert not request.url.path.endswith('searchProject')
        return httpx.Response(200, json=fixture('cities' if request.url.path.endswith('searchCityList') else 'categories'))
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        with pytest.raises(ValueError, match='不存在'):
            _ = [i async for i in crawler().iter_list(client, cities=['不存在'], keywords=[], max_pages=1, category='')]


@pytest.mark.asyncio
async def test_detail_keeps_full_ticket_names_prices_and_ticket_quantity_not_inventory():
    perf = fixture('theatre_performance')
    perf['data'].append(copy.deepcopy(perf['data'][0]))
    perf['data'][1].update(performanceId=999, showDate='2026-12-13 15:00')
    perf['data'][1]['ticketPriceList'] = fixture('performance')['data'][0]['ticketPriceList']
    def serve(request):
        name = 'theatre_detail' if request.url.path.endswith('getProjectDetail') else None
        return httpx.Response(200, json=fixture(name) if name else perf)
    c = crawler()
    item = c.parse_record({'projectId': 10385, 'projectName': '屁屁侦探', 'venueName': '北京市 | 未来剧院'})
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        result = await c.enrich(client, item)
    assert result is item
    assert len(result.sessions_raw) == 2
    s = result.sessions_raw[0]
    assert s['start_time'] == '2026-12-12 15:00:00'
    assert [p['price'] for p in s['ticket_tiers']] == [70, 126, 196, 266, 336]
    assert s['ticket_tiers'][0]['name'] == '70元（100*1）7折优惠'
    assert s['ticket_tiers'][0]['original_price'] == 100
    assert s['ticket_tiers'][0]['ticket_count'] == 1
    assert s['ticket_tiers'][0]['price_kind'] == 'promotion'
    assert s['ticket_tiers'][0]['salable'] is True
    assert result.sessions_raw[1]['status'] == 'sold_out'
    assert all(p['status'] == 'sold_out' for p in result.sessions_raw[1]['ticket_tiers'])
    d = result.raw_payload['detail']
    assert d['detail_complete'] is True
    assert (d['ticket_sessions_requested'], d['ticket_sessions_fetched']) == (2, 2)
    assert '<p' not in d['description'] and '屁屁侦探' in d['description']
    assert len(d['pictures']) == 9
    assert (d['lat'], d['lng']) == (39.91767, 116.322663)


@pytest.mark.asyncio
async def test_failed_session_request_retains_description_and_marks_partial():
    def serve(request):
        if request.url.path.endswith('getPerformanceDetail'):
            return httpx.Response(200, json={'code': 500, 'msg': '票档暂不可用'})
        return httpx.Response(200, json=fixture('theatre_detail'))
    c = crawler()
    item = c.parse_record({'projectId': 10385, 'projectName': '屁屁侦探'})
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        item = await c.enrich(client, item)
    d = item.raw_payload['detail']
    assert d['detail_complete'] is False
    assert d['description'] and d['pictures']
    assert d['ticket_sessions_failed']
    assert d['ticket_sessions_fetched'] == 0


@pytest.mark.asyncio
async def test_repeated_pages_fail_instead_of_looping():
    def serve(request):
        if request.url.path.endswith('searchCityList'):
            return httpx.Response(200, json=fixture('cities'))
        if request.url.path.endswith('getCategoryList'):
            return httpx.Response(200, json=fixture('categories'))
        return httpx.Response(200, json=fixture('list'))
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        with pytest.raises(RuntimeError, match='重复|repeated'):
            _ = [i async for i in crawler().iter_list(client, cities=['北京'], keywords=[], max_pages=0, category='')]


@pytest.mark.asyncio
async def test_repeated_enrich_does_not_duplicate_sessions():
    perf = fixture('theatre_performance')
    def serve(request):
        return httpx.Response(200, json=fixture('theatre_detail') if request.url.path.endswith('getProjectDetail') else perf)
    c = crawler(); item = c.parse_record({'projectId': 10385, 'projectName': '屁屁侦探'})
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        await c.enrich(client, item)
        await c.enrich(client, item)
    assert len(item.sessions_raw) == 1
    assert item.sessions_raw[0]['status'] == 'onsale'
    assert all(t['salable'] for t in item.sessions_raw[0]['ticket_tiers'])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    'show_date,project_end,expected_end,expired',
    [
        ('2026-08-27 00:00', '2027-09-30', '2027-09-30 00:00:00', False),
        ('2026-08-27 00:00', '2026-11-30', '2026-11-30 00:00:00', True),
        ('2026-08-27 19:30', '2027-09-30', None, True),
    ],
)
async def test_flexible_date_pass_is_kept_until_the_project_end(show_date, project_end, expected_end, expired):
    # Source 888888503552 provides a dated validity range and a stable
    # "超级套票" selector whose showDate is the opening day's midnight.
    def ms(date):
        return int(datetime.fromisoformat(date).replace(tzinfo=ZoneInfo('Asia/Shanghai')).timestamp() * 1000)
    record = {
        'projectId': 888888503552, 'projectName': '八奇洞・洞力场地心探险体验套票',
        'projectStatus': 0, 'venueName': '北京市 | 八奇洞',
        'startDate': ms('2026-08-27'), 'finishDate': ms(project_end),
    }
    perf = fixture('theatre_performance')
    perf['data'][0].update(performanceName='超级套票', showDate=show_date)

    def serve(request):
        return httpx.Response(200, json={'code': 200, 'data': {**record, 'projectType': 6}}
                              if request.url.path.endswith('getProjectDetail') else perf)

    c = crawler()
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        result = await c.enrich(client, c.parse_record(record))

    session = result.sessions_raw[0]
    assert session['id'] == str(perf['data'][0]['performanceId'])
    assert session['start_time'] == f'{show_date}:00'
    assert session.get('end_time') == expected_end
    assert normalize_items([result])[0].end_time == (datetime.fromisoformat(expected_end) if expected_end else None)
    assert discard_reason(result, now=datetime(2026, 12, 9)) == ('已过期项目' if expired else '')


@pytest.mark.asyncio
async def test_zero_quantity_does_not_drop_a_priced_project_during_normalization():
    # Two actual priced tiers of project 13569 returned quantity=0 with valid
    # ticket prices and an open sale status. No package size was supplied.
    perf = fixture('theatre_performance')
    raw_tier = dict(performancePriceId=447688, priceName='特惠儿童票128元',
                    priceKind=2, quantity=0, ticketPrice=128.0, priceStatus=0)
    perf['data'][0]['ticketPriceList'] = [raw_tier]

    def serve(request):
        return httpx.Response(200, json=fixture('theatre_detail')
                              if request.url.path.endswith('getProjectDetail') else perf)

    c = crawler()
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        item = await c.enrich(client, c.parse_record({'projectId': 13569, 'projectName': '迪士尼奇妙百年特展'}))

    [show] = normalize_items([item])
    [tier] = show.sessions[0].ticket_tiers
    assert (tier.price, tier.ticket_count, tier.salable) == (128, None, True)
    assert item.sessions_raw[0]['ticket_tiers'][0]['source_record']['quantity'] == 0


@pytest.mark.asyncio
async def test_list_business_error_does_not_look_like_empty_success():
    def serve(request):
        if request.url.path.endswith('searchCityList'):
            data = fixture('cities')
        elif request.url.path.endswith('getCategoryList'):
            data = fixture('categories')
        else:
            data = {'code': 503, 'msg': '暂不可用'}
        return httpx.Response(200, json=data)
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        with pytest.raises(RuntimeError, match='503'):
            _ = [i async for i in crawler().iter_list(client, cities=['北京'], keywords=[], max_pages=1, category='')]


@pytest.mark.asyncio
@pytest.mark.parametrize('sale_kind,expected', [(3, 'sold_out'), (2, 'unknown')])
async def test_session_sale_gate_overrides_an_individually_available_tier(sale_kind, expected):
    perf = fixture('theatre_performance')
    perf['data'][0]['saleKind'] = sale_kind
    def serve(request):
        return httpx.Response(200, json=fixture('theatre_detail') if request.url.path.endswith('getProjectDetail') else perf)
    c = crawler(); item = c.parse_record({'projectId': 10385, 'projectName': '屁屁侦探'})
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        item = await c.enrich(client, item)
    assert item.sessions_raw[0]['status'] == expected
    assert all(t['status'] == expected and not t['salable'] for t in item.sessions_raw[0]['ticket_tiers'])


@pytest.mark.asyncio
@pytest.mark.parametrize('mutation', ['empty_sessions', 'empty_prices', 'invalid_price', 'missing_price_id'])
async def test_zero_or_malformed_tickets_cannot_claim_complete(mutation):
    perf = fixture('theatre_performance')
    if mutation == 'empty_sessions':
        perf['data'] = []
    elif mutation == 'empty_prices':
        perf['data'][0]['ticketPriceList'] = []
    elif mutation == 'invalid_price':
        perf['data'][0]['ticketPriceList'][0]['ticketPrice'] = 'NaN'
    else:
        perf['data'][0]['ticketPriceList'][0].pop('performancePriceId')
    def serve(request):
        return httpx.Response(200, json=fixture('theatre_detail') if request.url.path.endswith('getProjectDetail') else perf)
    c = crawler(); item = c.parse_record({'projectId': 10385, 'projectName': '屁屁侦探'})
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        item = await c.enrich(client, item)
    assert item.raw_payload['detail']['detail_complete'] is False
    assert item.raw_payload['detail']['ticket_sessions_fetched'] == 0


@pytest.mark.asyncio
async def test_observed_zero_result_null_rows_is_empty_and_next_keyword_is_processed():
    # Anonymous production response for 验收不存在演出20261209XYZ on 2026-12-09:
    # {"msg":"操作成功","code":200,"data":{"total":0,"rows":null}}
    search_calls = []
    def serve(request):
        if request.url.path.endswith('searchCityList'):
            data = fixture('cities')
        elif request.url.path.endswith('getCategoryList'):
            data = fixture('categories')
        else:
            body = json.loads(request.content)
            search_calls.append((body['keyword'], body['current']))
            if body['keyword'] == '验收不存在演出20261209XYZ':
                data = {'msg': '操作成功', 'code': 200, 'data': {'total': 0, 'rows': None}}
            else:
                data = fixture('list'); data['data']['total'] = 10
        return httpx.Response(200, json=data)
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        items = [i async for i in crawler().iter_list(client, cities=['北京'],
                    keywords=['验收不存在演出20261209XYZ','演出'], max_pages=0, category='')]
    assert search_calls == [('验收不存在演出20261209XYZ', 1), ('演出', 1)]
    assert len(items) == 10


@pytest.mark.asyncio
@pytest.mark.parametrize('payload', [
    None, {}, {'total': 0}, {'rows': None}, {'total': 1, 'rows': None},
    {'total': False, 'rows': None}, {'total': '0', 'rows': None},
    {'total': 0, 'rows': {}}, {'total': 0, 'rows': ''},
])
async def test_unproven_null_or_malformed_search_response_still_fails(payload):
    def serve(request):
        if request.url.path.endswith('searchCityList'):
            data = fixture('cities')
        elif request.url.path.endswith('getCategoryList'):
            data = fixture('categories')
        else:
            data = {'msg': '操作成功', 'code': 200, 'data': payload}
        return httpx.Response(200, json=data)
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        with pytest.raises(RuntimeError, match='malformed list'):
            _ = [i async for i in crawler().iter_list(client, cities=['北京'], keywords=['空'], max_pages=1, category='')]


@pytest.mark.asyncio
async def test_missing_session_date_or_id_marks_detail_incomplete():
    perf = fixture('theatre_performance')
    perf['data'].append(copy.deepcopy(perf['data'][0]))
    perf['data'][1].update(performanceId=999, showDate='')

    def serve(request):
        name = 'theatre_detail' if request.url.path.endswith('getProjectDetail') else None
        return httpx.Response(200, json=fixture(name) if name else perf)

    c = crawler()
    item = c.parse_record({'projectId': 10385, 'projectName': '屁屁侦探', 'venueName': '北京市 | 未来剧院'})
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        result = await c.enrich(client, item)

    d = result.raw_payload['detail']
    assert d['detail_complete'] is False
    assert d['ticket_sessions_requested'] == 2
    assert d['ticket_sessions_fetched'] == 1
    assert len(d['ticket_sessions_failed']) == 1
    assert d['ticket_sessions_failed'][0]['session_id'] == '999'


@pytest.mark.asyncio
async def test_positive_total_with_empty_rows_raises_pagination_error():
    def serve(request):
        if request.url.path.endswith('searchCityList'):
            return httpx.Response(200, json=fixture('cities'))
        if request.url.path.endswith('getCategoryList'):
            return httpx.Response(200, json=fixture('categories'))
        return httpx.Response(200, json={'code': 200, 'data': {'total': 23, 'rows': []}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        with pytest.raises(RuntimeError, match='incomplete list'):
            _ = [i async for i in crawler().iter_list(client, cities=['北京'], keywords=[], max_pages=0, category='')]


@pytest.mark.asyncio
async def test_ambiguous_city_name_with_different_ids_raises_value_error():
    def serve(request):
        if request.url.path.endswith('searchCityList'):
            return httpx.Response(200, json={
                'code': 200,
                'data': [
                    {'name': '北京市', 'cityId': '1'},
                    {'name': '北京', 'cityId': '2'},
                    {'name': '上海市', 'cityId': '310100'},
                ],
            })
        pytest.fail('must fail before category/search requests on ambiguous city')

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        with pytest.raises(ValueError, match='ambiguous city'):
            _ = [i async for i in crawler().iter_list(client, cities=['北京'], keywords=[], max_pages=1, category='')]
