"""Tianqiao desktop discovery and complete public H5 ticket detail contracts."""
import copy
import json
from importlib import import_module
from pathlib import Path

import httpx
import pytest

from app.core.config import AppConfig

FIXTURES = Path(__file__).parent / 'fixtures/public_sources/tqpac'


def fixture(name):
    return json.loads((FIXTURES / f'{name}.json').read_text())


def crawler():
    cls = import_module('app.crawlers.tqpac.crawler').TqpacCrawler
    config = AppConfig()
    config.crawl.request_delay_seconds = 0
    config.crawl.detail_retry_attempts = 1
    return cls(None, config)


@pytest.mark.asyncio
async def test_desktop_public_list_paginates_and_uses_keyword():
    calls = []
    def serve(request):
        assert request.method == 'GET'
        assert request.url.params['keyword'] == '音乐剧'
        # 3101 is the site's own default, NOT Shanghai's city filter.
        assert request.url.params['cityId'] == '3101'
        offset = int(request.url.params['offset']); calls.append(offset)
        data = fixture('list')
        data['data']['isLastPage'] = offset > 0
        data['data']['pagination']['total'] = 21
        if offset:
            row = copy.deepcopy(data['data']['searchData'][0])
            row['showId'] = 'extra-page-show'
            data['data']['searchData'] = [row]
        return httpx.Response(200, json=data)
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        items = [i async for i in crawler().iter_list(client, cities=['北京'], keywords=['音乐剧'], max_pages=0, category='')]
    assert calls == [0, 20]
    assert len(items) == 21
    assert items[0].city == '北京'
    assert items[0].category == '音乐剧'
    assert items[0].url == 'https://c.tqpac.com/content/6a8e9f3d11b64c0001fe372f'


@pytest.mark.asyncio
async def test_non_beijing_task_skips_without_request():
    def serve(request):
        pytest.fail('Beijing-only platform must not query Shanghai')
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        items = [i async for i in crawler().iter_list(client, cities=['上海'], keywords=[], max_pages=1, category='')]
    assert items == []


@pytest.mark.asyncio
async def test_project_cities_reads_every_page_of_the_tianqiao_store_without_city_filter():
    calls = []

    def serve(request):
        assert request.url.host == 'www.tqpac.com'
        assert request.url.path.endswith('show_list/search_by_front')
        assert 'cityId' not in request.url.params
        offset = int(request.url.params['offset'])
        calls.append(offset)
        data = fixture('list')
        data['data']['isLastPage'] = offset == 20
        data['data']['pagination']['total'] = 21
        if offset:
            row = copy.deepcopy(data['data']['searchData'][0])
            row.update(showId='second-page-show', cityName='北京', cityId='1101')
            data['data']['searchData'] = [row]
        return httpx.Response(200, json=data)

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        cities = await crawler().list_project_cities(client)
    assert cities == [('北京', '')]
    assert calls == [0, 20]


@pytest.mark.asyncio
@pytest.mark.parametrize('city,expected_error', [
    ('上海市', 'unexpected tqpac city: 上海'),
    (None, 'tqpac project city missing'),
])
async def test_city_discovery_reports_unverified_scope_instead_of_importing_it(city, expected_error):
    data = fixture('list')
    data['data']['searchData'][0]['cityName'] = city
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=data))) as client:
        with pytest.raises(RuntimeError, match=expected_error):
            await crawler().list_project_cities(client)


@pytest.mark.asyncio
async def test_city_discovery_rejects_a_partial_pagination_snapshot():
    def serve(request):
        data = fixture('list')
        data['data']['isLastPage'] = False
        data['data']['pagination']['total'] = 21
        if request.url.params['offset'] == '20':
            data['data']['searchData'] = []
        return httpx.Response(200, json=data)

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        with pytest.raises(RuntimeError, match='tqpac incomplete list'):
            await crawler().list_project_cities(client)


def detail_transport(*, fail_second=False):
    original = fixture('sessions')
    ids = [r['bizShowSessionId'] for r in original['data']['sessionVOs']]
    def serve(request):
        path = request.url.path
        if 'show_static_data/' in path:
            data = fixture('static')
        elif path.endswith('sessions_static_data'):
            data = original
        elif path.endswith('seat_plans_static_data') or path.endswith('seat_plans_dynamic_data'):
            session_id = path.split('/show_session/')[1].split('/')[0]
            if fail_second and session_id == ids[1] and path.endswith('seat_plans_dynamic_data'):
                return httpx.Response(503)
            data = fixture('prices' if path.endswith('seat_plans_static_data') else 'price_dynamic')
            data['data']['bizShowSessionId'] = session_id
        elif '.content' in path:
            return httpx.Response(200, text=(FIXTURES / 'content.json').read_text())
        else:
            pytest.fail(f'unexpected endpoint: {request.url}')
        return httpx.Response(200, json=data)
    return httpx.MockTransport(serve)


@pytest.mark.asyncio
async def test_all_sessions_and_tiers_preserved_with_dynamic_availability_and_pictures():
    c = crawler(); item = c.parse_record(fixture('list')['data']['searchData'][0])
    async with httpx.AsyncClient(transport=detail_transport()) as client:
        item = await c.enrich(client, item)
    assert len(item.sessions_raw) == 14
    s = item.sessions_raw[0]
    assert s['start_time'] == '2027-01-14 19:30:00'
    tiers = {t['price']: t for t in s['ticket_tiers']}
    assert set(tiers) == {180, 380, 480, 680, 880, 1080}
    assert tiers[180]['status'] == 'sold_out' and tiers[180]['salable'] is False
    assert tiers[480]['status'] == 'onsale' and tiers[480]['salable'] is True
    assert all(t['ticket_count'] == 1 for t in tiers.values())
    assert not any('stock' in t or 'remaining' in t for t in tiers.values())
    assert tiers[880]['price'] == tiers[880]['original_price'] == 880
    d = item.raw_payload['detail']
    assert d['detail_complete'] is True
    assert (d['ticket_sessions_requested'], d['ticket_sessions_fetched']) == (14, 14)
    assert d['ticket_sessions_failed'] == []
    assert len(d['pictures']) == 11
    assert d['description'] == ''  # image-only public introduction, no OCR
    assert (d['lat'], d['lng']) == (39.882369, 116.397684)


@pytest.mark.asyncio
async def test_dynamic_failure_keeps_static_tiers_unknown_and_continues_remaining_sessions():
    c = crawler(); item = c.parse_record(fixture('list')['data']['searchData'][0])
    async with httpx.AsyncClient(transport=detail_transport(fail_second=True)) as client:
        item = await c.enrich(client, item)
    assert len(item.sessions_raw) == 14
    assert len(item.sessions_raw[1]['ticket_tiers']) == 6
    assert all(t['status'] == 'unknown' and t['salable'] is False for t in item.sessions_raw[1]['ticket_tiers'])
    assert item.sessions_raw[-1]['status'] == 'onsale'
    d = item.raw_payload['detail']
    assert d['detail_complete'] is False
    assert d['ticket_sessions_requested'] == 14 and d['ticket_sessions_fetched'] == 13
    assert len(d['ticket_sessions_failed']) == 1


@pytest.mark.asyncio
async def test_page_limit_and_business_failure():
    calls = []
    def serve(request):
        calls.append(request.url.params['offset'])
        data = fixture('list'); data['data']['isLastPage'] = False
        data['data']['pagination']['total'] = 999
        return httpx.Response(200, json=data)
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        items = [i async for i in crawler().iter_list(client, cities=['北京'], keywords=[], max_pages=1, category='')]
    assert len(items) == 20 and calls == ['0']
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={'statusCode': 401, 'comments': 'login required'}))) as client:
        with pytest.raises(RuntimeError, match='401'):
            _ = [i async for i in crawler().iter_list(client, cities=['北京'], keywords=[], max_pages=1, category='')]


@pytest.mark.asyncio
async def test_repeated_page_detected():
    def serve(request):
        data = fixture('list'); data['data']['isLastPage'] = False
        data['data']['pagination']['total'] = 999
        return httpx.Response(200, json=data)
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        with pytest.raises(RuntimeError, match='repeated'):
            _ = [i async for i in crawler().iter_list(client, cities=['北京'], keywords=[], max_pages=0, category='')]


@pytest.mark.asyncio
@pytest.mark.parametrize('mutation', ['empty_sessions', 'empty_prices', 'invalid_price', 'missing_price_id'])
async def test_zero_or_malformed_tickets_cannot_claim_complete(mutation):
    base_transport = detail_transport()
    async def serve(request):
        response = await base_transport.handle_async_request(request)
        path = request.url.path
        if path.endswith('sessions_static_data') and mutation == 'empty_sessions':
            data = response.json(); data['data']['sessionVOs'] = []
            return httpx.Response(200, json=data)
        if path.endswith('seat_plans_static_data'):
            data = response.json()
            if mutation == 'empty_prices':
                data['data']['seatPlans'] = []
            elif mutation == 'invalid_price':
                data['data']['seatPlans'][0]['originalPrice'] = 'NaN'
            elif mutation == 'missing_price_id':
                data['data']['seatPlans'][0].pop('seatPlanId')
            return httpx.Response(200, json=data)
        return response
    c = crawler(); item = c.parse_record(fixture('list')['data']['searchData'][0])
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        item = await c.enrich(client, item)
    assert item.raw_payload['detail']['detail_complete'] is False
    assert item.raw_payload['detail']['ticket_sessions_fetched'] == 0


@pytest.mark.parametrize(('fields', 'expected_count', 'expected_kind'), [
    ({}, None, 'standard'),
    ({'isCombo': None}, None, 'standard'),
    ({'isCombo': 0}, None, 'standard'),
    ({'isCombo': 'false'}, None, 'standard'),
    ({'isCombo': False}, 1, 'standard'),
    ({'isCombo': True}, None, 'package'),
    ({'isCombo': True, 'seatPlanName': '380元（2人套票）'}, 2, 'package'),
    ({'isCombo': True, 'seatPlanName': '双人套票'}, 2, 'package'),
    ({'seatPlanName': '3张套票'}, 3, 'package'),
    ({'isCombo': True, 'ticketCount': 3}, 3, 'package'),
    ({'isCombo': True, 'ticketCount': '2'}, 2, 'package'),
    ({'isCombo': True, 'ticketCount': 0}, None, 'package'),
    ({'isCombo': True, 'ticketCount': 1.5}, None, 'package'),
    ({'isCombo': True, 'ticketCount': True}, None, 'package'),
])
def test_ticket_count_requires_explicit_single_or_package_evidence(fields, expected_count, expected_kind):
    # Real fixture has isCombo=False. Remove it to exercise omitted/ambiguous fields.
    row = fixture('prices')['data']['seatPlans'][0]
    row.pop('isCombo')
    row.update(fields)
    tier = crawler()._tier(row, {'canBuyCount': 999999, 'saleStarted': True})
    assert tier['ticket_count'] == expected_count
    assert tier['price_kind'] == expected_kind
    assert tier['price'] == 1080  # A package price is never divided into a unit price.
    assert tier['salable'] is True


@pytest.mark.asyncio
@pytest.mark.parametrize('bad_begin', [None, 0, 'invalid'])
async def test_missing_or_invalid_session_date_marks_tqpac_detail_incomplete(bad_begin):
    original = fixture('sessions')
    sessions = copy.deepcopy(original)
    sessions['data']['sessionVOs'][0]['beginDateTime'] = bad_begin

    def serve(request):
        path = request.url.path
        if 'show_static_data/' in path:
            return httpx.Response(200, json=fixture('static'))
        if 'cdn.' in request.url.host:
            return httpx.Response(200, text='<p>介绍</p>')
        if 'sessions_static_data' in path:
            return httpx.Response(200, json=sessions)
        if 'seat_plans_static_data' in path:
            return httpx.Response(200, json=fixture('prices'))
        if 'seat_plans_dynamic_data' in path:
            return httpx.Response(200, json=fixture('price_dynamic'))
        raise AssertionError(path)

    c = crawler()
    item = c.parse_record(fixture('list')['data']['searchData'][0])
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        enriched = await c.enrich(client, item)

    d = enriched.raw_payload['detail']
    assert d['detail_complete'] is False
    assert d['ticket_sessions_requested'] == len(sessions['data']['sessionVOs'])
    assert d['ticket_sessions_fetched'] == len(sessions['data']['sessionVOs']) - 1
    assert len(d['ticket_sessions_failed']) == 1
