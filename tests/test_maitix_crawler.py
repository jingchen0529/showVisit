"""Public response regression tests: venue identity, all sessions, and ticket semantics."""
import copy
import importlib
import json
from pathlib import Path

import httpx
import pytest

from app.core.config import AppConfig

FIXTURE = Path(__file__).parent / 'fixtures/public_sources/maitix'


def load(name):
    return json.loads((FIXTURE / name).read_text())


def crawler(cls='BeijingRenyiCrawler'):
    module = importlib.import_module('app.crawlers.maitix.crawler')
    config = AppConfig()
    config.crawl.request_delay_seconds = 0
    return getattr(module, cls)(None, config)


def test_keeps_all_sessions_student_price_and_beijing_clock():
    c = crawler()
    record = load('list.json')['data']['dataList'][0]
    item = c.parse_item(record, load('detail.json')['data'])
    assert item.source.value == 'bjry'
    assert item.city == '北京'
    assert item.venue_name == '首都剧场'
    assert len(item.sessions_raw) == 11
    session = item.sessions_raw[0]
    assert session['start_time'] == '2026-12-09 19:30:00'
    assert session['end_time'] == '2026-12-09 22:00:00'
    student, standard = session['ticket_tiers'][:2]
    assert student['price'] == 40.0
    assert student['price_kind'] == 'student'
    assert student['status'] == 'sold_out'
    assert student['salable'] is False
    assert standard['status'] == 'onsale'
    assert standard['ticket_count'] is None  # marginCount/goodCount zero are not inventory
    assert standard['original_price'] is None  # sourcePrice=0 is a sentinel
    assert item.raw_payload['detail']['ticket_sessions_fetched'] == 11
    assert item.raw_payload['detail']['detail_complete'] is True
    assert '<p>' not in item.raw_payload['detail']['description']
    assert item.raw_payload['record'] == record


def test_preserves_package_total_and_sold_out_promotion():
    c = crawler('ChinaOperaCrawler')
    d = load('opera_detail.json')['data']
    item = c.parse_item(d, d)
    tiers = item.sessions_raw[0]['ticket_tiers']
    early = next(t for t in tiers if t['name'] == '早鸟票C')
    package = next(t for t in tiers if t['name'] == '3张8折V')
    assert early['price'] == 60.0 and early['status'] == 'sold_out'
    assert early['price_kind'] == 'promotion'
    assert package['price'] == 912.0
    assert package['price_kind'] == 'package'
    assert package['ticket_count'] == 3
    assert 'https://www.chinaopera.org.cn/' in item.url


@pytest.mark.parametrize(('name', 'expected_count'), [
    ('双人套票320现价272', 2),
    ('两人套票320现价272', 2),
    ('三人套票320现价272', 3),
    ('家庭套票320现价272', None),
])
def test_package_count_comes_from_explicit_name_not_stock(name, expected_count):
    c = crawler('MeilanfangCrawler')
    detail = load('opera_detail.json')['data']
    detail['eventDetailList'][0]['priceList'] = [{
        'priceId': 'package-sku', 'priceName': name,
        'price': '272', 'sourcePrice': '320', 'sellOut': False,
        'goodCount': 0, 'marginCount': 0,
    }]
    item = c.parse_item(detail, detail)
    tier = item.sessions_raw[0]['ticket_tiers'][0]
    assert tier['price_kind'] == 'package'
    assert tier['ticket_count'] == expected_count
    assert tier['price'] == 272.0
    assert tier['original_price'] == 320.0


@pytest.mark.parametrize(('cls','host','source'), [
    ('BeijingRenyiCrawler','piao.bjry.com','bjry'),
    ('ChangAnCrawler','www.cadxy.cn','cadxy'),
    ('JixiangCrawler','bjjxxys.maitix.com','bjjxxys'),
    ('MeilanfangCrawler','www.bjmlfdjy.cn','bjmlfdjy'),
    ('ChinaOperaCrawler','www.chinaopera.org.cn','chinaopera'),
])
async def test_site_headers_select_independent_venue(cls, host, source):
    c = crawler(cls)
    async def respond(req):
        assert req.headers['Origin'] == 'https://' + host
        assert req.headers['Referer'] == 'https://' + host + '/'
        assert 'cookie' not in req.headers
        assert req.url.path == '/api/pro/customizableProjects'
        return httpx.Response(200, json=load('list.json'))
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        items = [i async for i in c.iter_list(client, cities=['北京','北京市'], keywords=[], max_pages=1, category='话剧')]
    assert len(items) == 4
    assert all(i.source.value == source for i in items)


@pytest.mark.parametrize(('max_pages','count'), [(1,4),(0,5)])
async def test_pagination_limit_and_cross_page_deduplication(max_pages, count):
    c = crawler()
    first = load('list.json')
    first['data'].update(nextPage=True,totalPage=2)
    second = copy.deepcopy(first)
    extra = copy.deepcopy(first['data']['dataList'][0]); extra['projectToken'] = 'new-project'
    second['data'].update(dataList=[first['data']['dataList'][0],extra],page=2,nextPage=False)
    async def respond(req):
        page = int(req.url.params['page'])
        assert page in (1,2)
        return httpx.Response(200,json=first if page == 1 else second)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        items = [i async for i in c.iter_list(client,cities=['all'],keywords=['','永定'],max_pages=max_pages,category='')]
    assert len(items) == count
    assert len({i.source_id for i in items}) == count


async def test_iter_list_filters_by_project_city_without_restricting_the_tenant_query():
    c = crawler()
    payload = load('list.json')
    first, second, third, fourth = payload['data']['dataList']
    second['cityName'] = ' 上海市 '
    third['cityName'] = '中国香港特别行政区'
    fourth['cityName'] = '  '

    def respond(req):
        assert req.url.params['city'] == ''
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        async def list_projects(cities):
            return [(item.source_id, item.city) async for item in
                    c.iter_list(client, cities=cities, keywords=[], max_pages=0)]

        assert await list_projects(['上海市', '香港']) == [
            (second['projectToken'], '上海'), (third['projectToken'], '香港'),
        ]
        assert await list_projects(['北京']) == [
            (first['projectToken'], '北京'), (fourth['projectToken'], '北京'),
        ]
        assert await list_projects(['深圳']) == []
        unfiltered = await list_projects([])
        assert len(unfiltered) == 4
        assert await list_projects(['全国']) == unfiltered


def test_detail_preserves_list_city_when_source_city_is_missing():
    c = crawler()
    record = load('list.json')['data']['dataList'][0]
    record['cityName'] = '上海市'
    detail = load('detail.json')['data']
    detail['cityName'] = '  '
    assert c.parse_item(record, detail).city == '上海'


async def test_category_filters_exactly():
    c = crawler()
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req:httpx.Response(200,json=load('list.json')))) as client:
        assert [i async for i in c.iter_list(client,cities=['全国'],keywords=[],max_pages=1,category='音乐会')] == []


async def test_public_project_city_dictionary_preserves_tenant_identity_and_city_ids():
    c = crawler('MeilanfangCrawler')

    def respond(req):
        assert req.url.path == '/api/region/getProjectCityList'
        assert req.headers['Origin'] == 'https://www.bjmlfdjy.cn'
        assert req.headers['Referer'] == 'https://www.bjmlfdjy.cn/'
        return httpx.Response(200, json={'code': '200', 'data': [
            {'areaId': '110100', 'areaName': '北京市'},
            {'areaId': '310100', 'areaName': '上海市'},
            {'areaId': '110100', 'areaName': '北京'},
        ]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        assert await c.list_project_cities(client) == [('北京', '110100'), ('上海', '310100')]


@pytest.mark.parametrize(('payload', 'error'), [
    ({'code': 500, 'data': []}, RuntimeError),
    ({'code': 200, 'data': {}}, ValueError),
    ({'code': 200, 'data': [{'areaName': '北京市'}]}, ValueError),
    ({'code': 200, 'data': [{'areaName': '北京市', 'areaId': '0'}]}, ValueError),
    ({'code': 200, 'data': [
        {'areaName': '北京市', 'areaId': '110100'}, {'areaName': '北京', 'areaId': '110101'},
    ]}, ValueError),
])
async def test_public_project_city_dictionary_rejects_invalid_responses(payload, error):
    c = crawler()
    async with httpx.AsyncClient(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, json=payload)
    )) as client:
        with pytest.raises(error, match='getProjectCityList'):
            await c.list_project_cities(client)


async def test_business_error_is_not_empty_success():
    c = crawler()
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req:httpx.Response(200,json={'code':'804','msg':'未登录账号，请先登录','data':None}))) as client:
        with pytest.raises(RuntimeError,match='804'):
            [i async for i in c.iter_list(client,cities=['北京'],keywords=[],max_pages=1,category='')]


async def test_detail_endpoint_returns_public_prices_without_purchase_sku():
    c = crawler()
    item = c.parse_item(load('list.json')['data']['dataList'][0])
    async def respond(req):
        assert req.url.path == '/api/pro/queryProjectDetail'
        assert req.url.params['projectToken'] == item.source_id
        return httpx.Response(200,json=load('detail.json'))
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        result = await c.enrich(client,item)
    assert result.raw_payload['detail']['detail_complete'] is True
    assert len(result.sessions_raw) == 11


def test_missing_session_prices_cannot_claim_complete():
    c = crawler()
    detail = load('detail.json')['data']
    detail['eventDetailList'][0]['priceList'] = None
    result = c.parse_item(load('list.json')['data']['dataList'][0],detail)
    assert result.raw_payload['detail']['detail_complete'] is False
    assert result.raw_payload['detail']['ticket_sessions_fetched'] == 10
    assert len(result.raw_payload['detail']['ticket_sessions_failed']) == 1


@pytest.mark.parametrize('mutation', ['empty_events', 'missing_tier_id', 'invalid_tier_price'])
def test_incomplete_detail_cannot_succeed_with_empty_or_malformed_tickets(mutation):
    c=crawler(); detail=load('detail.json')['data']
    if mutation=='empty_events':detail['eventDetailList']=[]
    elif mutation=='missing_tier_id':detail['eventDetailList'][0]['priceList'][0].pop('priceId')
    else:detail['eventDetailList'][0]['priceList'][0]['price']='NaN'
    item=c.parse_item(load('list.json')['data']['dataList'][0],detail)
    assert item.raw_payload['detail']['detail_complete'] is False


async def test_repeated_page_raises_instead_of_silent_partial_success():
    c=crawler(); payload=load('list.json');payload['data'].update(nextPage=True,totalPage=3)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req:httpx.Response(200,json=payload))) as client:
        with pytest.raises(RuntimeError,match='分页重复'):
            [i async for i in c.iter_list(client,cities=['all'],keywords=[],max_pages=0,category='')]


def test_project_sale_state_survives_detail_without_sellout_flag():
    c=crawler();detail=load('detail.json')['data'];detail.pop('sellOut',None)
    item=c.parse_item(load('list.json')['data']['dataList'][0],detail)
    assert item.status_raw == 'onsale'


@pytest.mark.parametrize(('sale_state','button_state','expected'),[(1,1,'presale'),(3,3,'off_sale'),(4,3,'cancelled')])
def test_non_selling_project_state_prevents_tier_salable(sale_state,button_state,expected):
    c=crawler();detail=load('detail.json')['data']
    detail.update(saleState=sale_state,buttonState=button_state)
    for event in detail['eventDetailList']:
        event.update(saleState=sale_state,buttonState=button_state)
    item=c.parse_item(load('list.json')['data']['dataList'][0],detail)
    assert item.status_raw == expected
    assert all(not tier['salable'] for session in item.sessions_raw for tier in session['ticket_tiers'])


def test_empty_price_list_marks_specific_session_incomplete():
    c=crawler();detail=load('detail.json')['data'];detail['eventDetailList'][0]['priceList']=[]
    item=c.parse_item(load('list.json')['data']['dataList'][0],detail)
    assert item.raw_payload['detail']['detail_complete'] is False
    assert item.raw_payload['detail']['ticket_sessions_fetched'] == 10
    assert len(item.raw_payload['detail']['ticket_sessions_failed']) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('payload', [
    {'code': 200, 'data': {'dataList': [], 'nextPage': True, 'totalPage': 2}},
    {'code': 200, 'data': {'dataList': [], 'nextPage': False, 'totalPage': 2}},
    {'code': 200, 'data': {'dataList': [], 'totalCount': 23}},
])
async def test_empty_page_with_remaining_pages_raises_pagination_error(payload):
    c = crawler()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload))
    ) as client:
        with pytest.raises(RuntimeError, match='分页异常'):
            _ = [i async for i in c.iter_list(client, cities=['all'], keywords=[], max_pages=0, category='')]
