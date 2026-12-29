"""China Children's Art Theatre box office: anonymous JSON contracts and official sale states.

States follow the official ShowDetailView chunk: a session with saleflag 2 is labelled
（演出取消）, only saleable 1 is selectable; a price chip with soldoutflag != 2 is labelled
（售罄）; the project button reads 未开票 / 已结束 / 已取消 / 已售罄 in that precedence.
"""
import copy
import json
from importlib import import_module
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from app.core.config import AppConfig
from app.models import SourcePlatform

FIXTURES = Path(__file__).parent / 'fixtures/public_sources/cntc'
FIRST, SECOND = 'F2115338229346115585', 'F2115338229409030146'
PROJECT = 'P2115338229148983298'


def fixture(name):
    return json.loads((FIXTURES / f'{name}.json').read_text())


def crawler():
    cls = import_module('app.crawlers.cntc.crawler').CntcCrawler
    config = AppConfig()
    config.crawl.request_delay_seconds = 0
    config.crawl.detail_retry_attempts = 1
    return cls(None, config)


def assert_official_context(request):
    # Request interceptor of the official site: static tenant headers, no credential.
    assert request.url.host == 'eryi.cntc.org.cn'
    assert request.headers['vchannel'] == 'pc'
    assert request.headers['version'] == '2.0.0'
    assert request.headers['groupcode'] == '7205'
    assert (request.headers['membercode'], request.headers['token'], request.headers['language']) == ('', '', 'zh')
    assert 'cookie' not in request.headers


def listed(**changes):
    row = copy.deepcopy(fixture('list')['data']['records'][0])
    row.update(changes)
    return crawler().parse_record(row)


def serve_detail(calls, **mutate):
    """Answer the three detail endpoints the way the official site does, for any listed project."""
    def serve(request):
        assert request.method == 'GET'
        assert_official_context(request)
        path = request.url.path.rsplit('/', 1)[1]
        calls.append((path, dict(request.url.params)))
        procode = request.url.params['procode']
        # Login and price-context parameters stay empty, as for an anonymous visitor.
        assert all(request.url.params[k] == '' for k in ('membercode', 'priCodeDig', 'priActId', 'date') if k in request.url.params)
        payload = copy.deepcopy(fixture({'projectInfo': 'info', 'featurelist': 'features'}.get(path, 'prices')))
        if path == 'projectInfo':
            payload['data']['project']['procode'] = procode
        if path in mutate:
            replaced = mutate[path](request.url.params.get('featurecode'), payload)
            if isinstance(replaced, httpx.Response):
                return replaced
        return httpx.Response(200, json=payload)
    return serve


async def enrich_with(calls=None, **mutate):
    calls = [] if calls is None else calls
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve_detail(calls, **mutate))) as client:
        return await crawler().enrich(client, listed())


@pytest.mark.asyncio
async def test_public_list_sends_the_official_anonymous_context_and_follows_declared_pages():
    calls = []
    records = fixture('list')['data']['records']

    def serve(request):
        assert_official_context(request)
        assert request.url.path == '/api/project/projectPage'
        assert (request.url.params['proname'], request.url.params['theatercode'], request.url.params['typename']) == ('', '', '')
        page = int(request.url.params['page'])
        calls.append(page)
        data = fixture('list')
        # total 8 counts rows the storefront filters out; pages/records are what the page shows.
        assert (data['data']['total'], data['data']['pages'], len(data['data']['records'])) == (8, 1, 6)
        if page == 1:
            data['data'].update(pages=2, records=records[:4])
        else:
            data['data'].update(current=2, records=[records[4], records[5], records[5]])
        return httpx.Response(200, json=data)

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        items = [i async for i in crawler().iter_list(client, cities=['北京'], keywords=[], max_pages=0, category='')]
    assert calls == [1, 2]
    assert [i.title for i in items] == [r['proname'] for r in records]
    first = items[0]
    assert (first.source, first.source_id) == (SourcePlatform.CNTC, PROJECT)
    assert first.url == f'https://eryi.cntc.org.cn/#/showDetail?code={PROJECT}&appselltype=1'
    assert (first.city, first.venue_name, first.category, first.price_raw) == ('北京', '中国儿童艺术剧院', '儿童剧', '150.00')
    assert first.poster_url.endswith('b7416d149c534c9e9d4e73e38f6e6ffc.jpg')
    assert first.status_raw == 'onsale'
    assert first.raw_payload['detail']['detail_complete'] is False


@pytest.mark.asyncio
async def test_page_limit_stops_after_the_requested_page_without_declaring_more():
    calls = []

    def serve(request):
        calls.append(int(request.url.params['page']))
        data = fixture('list')
        data['data']['pages'] = 3
        return httpx.Response(200, json=data)

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        items = [i async for i in crawler().iter_list(client, cities=['北京'], keywords=[], max_pages=1, category='')]
    assert calls == [1] and len(items) == 6


@pytest.mark.asyncio
async def test_non_beijing_task_skips_without_request():
    def serve(request):
        pytest.fail('Beijing-only platform must not query Shanghai')
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        items = [i async for i in crawler().iter_list(client, cities=['上海'], keywords=[], max_pages=1, category='')]
    assert items == []


@pytest.mark.asyncio
async def test_keyword_is_queried_upstream_and_category_matches_exactly():
    seen = []

    def serve(request):
        keyword = request.url.params['proname']
        seen.append(keyword)
        data = fixture('list')
        data['data']['records'] = [r for r in data['data']['records'] if keyword in r['proname']]
        return httpx.Response(200, json=data)

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        items = [i async for i in crawler().iter_list(client, cities=['全国'], keywords=['小王子'], max_pages=1, category='')]
        assert [i.title for i in items] == ['儿童剧《小王子》'] and seen == ['小王子']
        assert [i async for i in crawler().iter_list(client, cities=['全国'], keywords=[], max_pages=1, category='话剧')] == []


@pytest.mark.parametrize(('changes', 'expected'), [
    ({}, 'onsale'), ({'saleflag': '2'}, 'onsale'), ({'saleflag': '0'}, 'presale'),
    ({'saleflag': '4'}, 'ended'), ({'showSoldOutFlag': '1'}, 'sold_out'),
])
def test_listed_status_follows_the_official_button(changes, expected):
    assert listed(**changes).status_raw == expected


@pytest.mark.parametrize('changes', [{'procode': ''}, {'proname': ''}, {'cityname': '  '}])
def test_list_record_needs_identity_and_keeps_the_theatre_city(changes):
    if 'cityname' in changes:
        assert listed(**changes).city == '北京'
    else:
        with pytest.raises(ValueError, match='procode/proname'):
            listed(**changes)


@pytest.mark.asyncio
@pytest.mark.parametrize('mutate', ['empty_with_pages_left', 'repeated_page', 'missing_pages', 'missing_records'])
async def test_incomplete_or_repeated_pages_raise_instead_of_partial_success(mutate):
    def serve(request):
        data = fixture('list')
        data['data'].update(current=1, pages=2)
        if mutate == 'empty_with_pages_left':
            data['data']['records'] = []
        elif mutate == 'repeated_page':
            data['data']['pages'] = 3
        else:
            data['data'].pop(mutate.removeprefix('missing_'))
        return httpx.Response(200, json=data)

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        with pytest.raises((RuntimeError, ValueError), match='儿艺票务'):
            _ = [i async for i in crawler().iter_list(client, cities=['北京'], keywords=[], max_pages=0, category='')]


@pytest.mark.asyncio
async def test_rejected_source_is_not_an_empty_success():
    # Without the tenant headers the gateway answers code 14001 with an HTTP 200.
    def serve(request):
        return httpx.Response(200, json={'code': '14001', 'msg': '请求来源不合法', 'success': False})
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        with pytest.raises(RuntimeError, match='14001'):
            _ = [i async for i in crawler().iter_list(client, cities=['北京'], keywords=[], max_pages=1, category='')]


@pytest.mark.asyncio
async def test_project_cities_come_from_every_published_project():
    calls = []

    def serve(request):
        calls.append(int(request.url.params['page']))
        return httpx.Response(200, json=fixture('list'))

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        assert await crawler().list_project_cities(client) == [('北京', '')]
    assert calls == [1]


@pytest.mark.asyncio
async def test_project_city_must_be_published():
    def serve(request):
        data = fixture('list')
        data['data']['records'][0]['cityname'] = ''
        return httpx.Response(200, json=data)

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        with pytest.raises(RuntimeError, match='城市缺失'):
            await crawler().list_project_cities(client)


@pytest.mark.asyncio
async def test_enrich_reads_detail_sessions_and_every_price_list():
    calls = []
    item = await enrich_with(calls)
    assert [path for path, _ in calls] == ['projectInfo', 'featurelist', 'pricelist', 'pricelist']
    assert [params['featurecode'] for path, params in calls if path == 'pricelist'] == [FIRST, SECOND]
    assert (item.title, item.venue_name, item.venue_address) == (
        '益智趣味儿童剧《小卡车·变变变》', '中国儿童艺术剧院', '北京市东城区东安门大街64号')
    detail = item.raw_payload['detail']
    assert (detail['lat'], detail['lng']) == (39.921, 116.415)
    assert detail['pictures'] == ['https://oss.jucoretech.com/showmanage/pro/65f606a990f34a11827e629bae0f03b5.jpg']
    assert '入场规则' in detail['description'] and '限购规则' in detail['description']
    assert '<' not in detail['description']
    assert (detail['ticket_sessions_requested'], detail['ticket_sessions_fetched'], detail['ticket_sessions_failed']) == (2, 2, [])
    assert detail['detail_complete'] is True and detail['app_only'] is False
    assert [(s['id'], s['start_time'], s['end_time'], s['status']) for s in item.sessions_raw] == [
        (FIRST, '2026-12-26 10:30:00', '2026-12-26 11:20:00', 'onsale'),
        (SECOND, '2026-12-27 10:30:00', '2026-12-27 11:20:00', 'onsale')]
    tier = item.sessions_raw[0]['ticket_tiers'][0]
    assert {k: tier[k] for k in ('sku_id', 'name', 'price', 'original_price', 'status', 'salable', 'ticket_count',
                                 'price_kind')} == {
        'sku_id': 'E2115338229375475713', 'name': '150元(￥150.00)', 'price': 150.0, 'original_price': None,
        'status': 'onsale', 'salable': True, 'ticket_count': None, 'price_kind': 'standard'}
    assert (item.start_time_raw, item.end_time_raw, item.status_raw) == (
        '2026-12-26 10:30:00', '2026-12-27 11:20:00', 'onsale')


@pytest.mark.asyncio
async def test_policy_tiers_keep_the_face_value_and_the_whole_discount_ladder():
    item = await enrich_with(pricelist=lambda code, payload: payload['data'].update(fixture('prices_policy')['data']))
    face, discounted = item.sessions_raw[0]['ticket_tiers'][:2]
    assert (face['name'], face['price'], face['original_price'], face['price_kind'], face['status']) == (
        '100(￥100.00)', 100.0, None, 'standard', 'onsale')
    # sellprice 165 is the best rung (four tickets); two tickets cost 170 each.
    assert (discounted['name'], discounted['price'], discounted['original_price'], discounted['price_kind']) == (
        '180', 165.0, 180.0, 'promotion')
    assert discounted['instruction'] == (
        '优惠价165.00元需满足：每满4张立减60.00元（单价165.00元）；'
        '每满3张立减40.00元（单价166.66元）；每满2张立减20.00元（单价170.00元）')
    assert discounted['source_record']['pricePolicys'][0]['limitName'] == '每满4张'


@pytest.mark.asyncio
@pytest.mark.parametrize(('changes', 'status'), [
    ({}, 'onsale'), ({'soldoutflag': '1'}, 'sold_out'), ({'soldoutflag': '0'}, 'sold_out'),
    ({'saleable': '0'}, 'off_sale'), ({'saleable': '0', 'soldoutflag': '1'}, 'sold_out'),
])
async def test_tier_status_follows_the_official_price_chip(changes, status):
    def mutate(code, payload):
        payload['data']['pricelist'][0].update(changes)
    item = await enrich_with(pricelist=mutate)
    tier = item.sessions_raw[0]['ticket_tiers'][0]
    assert (tier['status'], tier['salable']) == (status, status == 'onsale')


@pytest.mark.asyncio
async def test_pack_entries_become_package_tiers_with_their_headcount():
    # No pack was on sale when this was written; fields are those the official view reads.
    pack = {'pakcode': 'K1', 'pakname': '亲子套票', 'packcnt': '2', 'paksellprice': '260.00', 'paktype': '1',
            'pricestock': '5', 'saleable': '1', 'soldoutflag': '2'}
    item = await enrich_with(pricelist=lambda code, payload: payload['data'].update(packlist=[pack]))
    tier = item.sessions_raw[0]['ticket_tiers'][1]
    assert (tier['sku_id'], tier['name'], tier['price'], tier['price_kind'], tier['ticket_count'], tier['status']) == (
        'K1', '亲子套票', 260.0, 'package', 2, 'onsale')
    assert '不折算为单人票价' in tier['instruction']


@pytest.mark.asyncio
@pytest.mark.parametrize(('changes', 'expected'), [
    ({'saleable': '1'}, 'onsale'),
    ({'saleflag': '2'}, 'cancelled'),
    ({'saleable': '0', 'closetime': '2099-01-01 11:20'}, 'unknown'),  # greyed out without an official label
    ({'saleable': '0', 'closetime': '2020-01-01 11:20'}, 'off_sale'),  # sales window closed
])
async def test_session_status_follows_the_official_session_chip(changes, expected):
    def mutate(code, payload):
        payload['data'] = [dict(payload['data'][0], **changes)]
    item = await enrich_with(featurelist=mutate)
    assert item.sessions_raw[0]['status'] == expected
    assert all(t['salable'] == (expected == 'onsale') for t in item.sessions_raw[0]['ticket_tiers'])


@pytest.mark.asyncio
@pytest.mark.parametrize(('session_changes', 'project_changes', 'expected'), [
    ({'saleflag': '2'}, {}, 'cancelled'),  # every session cancelled
    ({'saleable': '0'}, {}, 'sold_out'),  # nothing selectable
    ({}, {'saleflag': '0'}, 'presale'),
    ({}, {'saleflag': '4'}, 'ended'),
    ({}, {'showSoldOutFlag': '1'}, 'sold_out'),
])
async def test_project_status_follows_the_official_buy_button(session_changes, project_changes, expected):
    def sessions(code, payload):
        payload['data'] = [dict(f, **session_changes) for f in payload['data']]
    item = await enrich_with(
        featurelist=sessions,
        projectInfo=lambda code, payload: payload['data']['project'].update(project_changes))
    assert item.status_raw == expected


@pytest.mark.asyncio
async def test_project_without_sessions_is_not_claimed_on_sale():
    item = await enrich_with(featurelist=lambda code, payload: payload.update(data=[]))
    assert item.sessions_raw == [] and item.status_raw == 'unknown'
    assert item.raw_payload['detail']['detail_complete'] is False


@pytest.mark.asyncio
async def test_session_entry_that_is_not_an_object_is_reported_not_dropped():
    item = await enrich_with(featurelist=lambda code, payload: payload['data'].insert(1, 'broken'))
    detail = item.raw_payload['detail']
    assert len(item.sessions_raw) == 3
    assert (detail['ticket_sessions_requested'], detail['ticket_sessions_fetched']) == (3, 2)
    assert detail['ticket_sessions_failed'] == [{'session_id': '', 'error': 'invalid session record'}]
    assert detail['detail_complete'] is False


@pytest.mark.asyncio
async def test_app_only_project_is_listed_like_the_official_page_and_flagged():
    item = await enrich_with(projectInfo=lambda code, payload: payload['data']['project'].update(apponlyshow='1'))
    assert item.raw_payload['detail']['app_only'] is True
    assert item.raw_payload['detail']['detail_complete'] is True


@pytest.mark.asyncio
async def test_one_failed_price_list_keeps_other_sessions_and_reports_incomplete():
    def mutate(code, payload):
        if code == SECOND:
            return httpx.Response(500)
    item = await enrich_with(pricelist=mutate)
    detail = item.raw_payload['detail']
    assert detail['detail_complete'] is False
    assert (detail['ticket_sessions_requested'], detail['ticket_sessions_fetched']) == (2, 1)
    assert [f['session_id'] for f in detail['ticket_sessions_failed']] == [SECOND]
    assert len(item.sessions_raw) == 2 and item.sessions_raw[0]['ticket_tiers']
    assert item.status_raw == 'onsale'


@pytest.mark.asyncio
@pytest.mark.parametrize(('changes', 'reason'), [
    ({'featurecode': ''}, 'featurecode'), ({'begtime': 'not-a-date'}, 'begtime'), ({'begtime': '2099-13-40 10:30'}, 'begtime'),
])
async def test_session_without_identity_or_valid_date_marks_detail_incomplete(changes, reason):
    def mutate(code, payload):
        payload['data'][0].update(changes)
    item = await enrich_with(featurelist=mutate)
    detail = item.raw_payload['detail']
    assert detail['detail_complete'] is False
    assert reason in detail['ticket_sessions_failed'][0]['error']
    assert detail['ticket_sessions_fetched'] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('payload_data', [{}, {'pricelist': [], 'packlist': []}, {'pricelist': [{'pricename': '180'}], 'packlist': []}])
async def test_missing_or_malformed_price_list_cannot_be_complete(payload_data):
    item = await enrich_with(pricelist=lambda code, payload: payload.update(data=payload_data) if code == FIRST else None)
    detail = item.raw_payload['detail']
    assert detail['detail_complete'] is False and detail['ticket_sessions_fetched'] == 1
    assert detail['ticket_sessions_failed'][0]['session_id'] == FIRST


@pytest.mark.asyncio
async def test_detail_of_another_project_is_rejected():
    def mutate(code, payload):
        payload['data']['project']['procode'] = 'P-other'
    with pytest.raises(ValueError, match='项目标识与列表不符'):
        await enrich_with(projectInfo=mutate)


@pytest.mark.asyncio
async def test_shared_lifecycle_persists_every_complete_project(monkeypatch):
    from app.crawlers import public_http

    # Evaluate expiry at capture time so the archived sessions are still upcoming.
    captured = datetime.fromisoformat(fixture('provenance')['captured_at'])
    discard = public_http.discard_reason
    monkeypatch.setattr(public_http, 'discard_reason', lambda item: discard(item, now=captured))
    # crawl() opens its own client: route every request it makes to the fixtures.
    requested = []

    def serve(request):
        assert_official_context(request)
        requested.append(request.url.path)
        if request.url.path == '/api/project/projectPage':
            return httpx.Response(200, json=fixture('list'))
        return serve_detail([])(request)

    real_client = httpx.AsyncClient
    monkeypatch.setattr('app.crawlers.public_http.httpx.AsyncClient',
                        lambda **kwargs: real_client(transport=httpx.MockTransport(serve), **kwargs))
    items = await crawler().crawl(cities=['北京'], keywords=[], max_pages=1)
    assert len(items) == 6
    assert {i.source for i in items} == {SourcePlatform.CNTC}
    assert all(i.raw_payload['detail']['detail_complete'] for i in items)
    assert all(i.start_time_raw == '2026-12-26 10:30:00' and len(i.sessions_raw) == 2 for i in items)
    assert requested.count('/api/project/projectPage') == 1 and len(requested) == 1 + 6 * 4
