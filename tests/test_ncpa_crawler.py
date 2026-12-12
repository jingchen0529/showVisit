"""NCPA snapshots exercise HTML pagination and calendar ticket semantics."""
import importlib
import json
from pathlib import Path

import httpx
import pytest
from app.core.config import AppConfig

FIXTURE = Path(__file__).parent / 'fixtures/public_sources/ncpa'


def load(name):
    return json.loads((FIXTURE / name).read_text())


def crawler():
    cls = importlib.import_module('app.crawlers.ncpa.crawler').NcpaCrawler
    config = AppConfig(); config.crawl.request_delay_seconds = 0
    return cls(None,config)


def test_html_list_keeps_real_venues_and_pagination():
    c = crawler()
    items,total_pages = c.parse_list((FIXTURE/'list_page1.html').read_text())
    assert total_pages == 11
    assert len(items) == 10
    assert items[0].source_id == '10003070'
    assert items[0].title == '“演绎经典”北京民族乐团音乐会'
    assert items[0].city == '北京'
    assert items[0].url == 'https://wticket.chncpa.org/product.html?id=10003070'
    assert any('台湖' in i.venue_name for i in items)
    assert any('北京艺术中心' in i.venue_name for i in items)


@pytest.mark.parametrize('venue,expected', [('台湖舞美艺术中心', [('北京', '')]), ('新增异地场馆', None)])
async def test_ncpa_cities_are_derived_from_the_official_venue_filter(venue, expected):
    html = (
        '<div id="productVenueNav">'
        '<a type="">全部</a><a type="1">国家大剧院</a>'
        f'<a type="2">北京艺术中心</a><a type="3">{venue}</a></div>'
    )

    def respond(req):
        assert str(req.url) == 'https://m.chncpa.org/search/type.html'
        return httpx.Response(200, text=html)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        if expected is None:
            with pytest.raises(ValueError, match='场馆'):
                await crawler().list_project_cities(client)
        else:
            assert await crawler().list_project_cities(client) == expected


def test_calendar_keeps_both_dates_without_turning_stock_sentinel_into_quantity():
    c = crawler()
    items,_ = c.parse_list((FIXTURE/'list_page1.html').read_text())
    item = c.apply_detail(items[1],load('multi_detail.json')['data'])
    assert len(item.sessions_raw) == 2
    assert [s['start_time'] for s in item.sessions_raw] == ['2026-12-10 19:30:00','2026-12-11 19:30:00']
    assert item.venue_address == '北京市西城区西长安街2号'
    assert item.venue_name == '国家大剧院 - 小剧场'
    assert item.artists == ['太原市晋剧艺术研究院青年团']
    first = item.sessions_raw[0]['ticket_tiers'][0]
    assert first['price'] == 240.0
    assert first['status'] == 'sold_out'
    assert first['ticket_count'] is None
    assert item.sessions_raw[1]['ticket_tiers'][0]['status'] == 'onsale'
    assert item.raw_payload['detail']['ticket_sessions_fetched'] == 2
    assert item.raw_payload['detail']['detail_complete'] is True


def test_null_price_parses_face_value_and_preserves_discount_label():
    c = crawler(); items,_=c.parse_list((FIXTURE/'list_page1.html').read_text())
    item=c.apply_detail(items[0],load('detail.json')['data'])
    tier=item.sessions_raw[0]['ticket_tiers'][0]
    assert tier['name'] == '480(早鸟7折)'
    assert tier['price'] == 480.0
    assert tier['original_price'] == 480.0
    assert tier['price_kind'] == 'promotion'
    assert '早鸟7折' in tier['instruction']
    assert '结算' in tier['instruction']
    assert item.raw_payload['detail']['pictures']
    assert '<div' not in item.raw_payload['detail']['description']


@pytest.mark.parametrize(('max_pages','count'),[(1,10),(0,20)])
async def test_html_paging_is_bounded_or_exhaustive_without_duplicate_city_scans(max_pages,count):
    c = crawler()
    async def respond(req):
        assert req.method == 'POST' and req.content == b''
        assert req.url.path == '/was5/web/search'
        page=int(req.url.params['page']);assert page in (1,2)
        text=(FIXTURE/f'list_page{page}.html').read_text().replace('id="pagenum_per" value="11"','id="pagenum_per" value="2"')
        return httpx.Response(200,text=text)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        items=[i async for i in c.iter_list(client,cities=['北京','北京市','all'],keywords=[],max_pages=max_pages,category='')]
    assert len(items)==count
    assert len({i.source_id for i in items})==count


async def test_keyword_union_filters_results_and_deduplicates():
    c=crawler()
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req:httpx.Response(200,text=(FIXTURE/'list_page1.html').read_text()))) as client:
        items=[i async for i in c.iter_list(client,cities=['all'],keywords=['晋剧','晋剧'],max_pages=1,category='')]
    assert len(items)==1 and items[0].source_id=='10003062'


async def test_unsupported_category_is_explicit_and_non_beijing_is_empty():
    c=crawler()
    def fail(req):raise AssertionError('must not request')
    async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
        with pytest.raises(ValueError,match='分类'):
            [i async for i in c.iter_list(client,cities=['北京'],keywords=[],max_pages=1,category='话剧')]
        assert [i async for i in c.iter_list(client,cities=['上海'],keywords=[],max_pages=1,category='')] == []


async def test_detail_business_error_is_not_success():
    c=crawler();items,_=c.parse_list((FIXTURE/'list_page1.html').read_text())
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req:httpx.Response(200,json={'code':'401','message':'error'}))) as client:
        with pytest.raises(RuntimeError,match='401'):
            await c.enrich(client,items[0])


def test_challenge_html_is_not_an_empty_list():
    with pytest.raises(ValueError):
        crawler().parse_list('<html><title>访问验证</title></html>')


def test_missing_calendar_cannot_claim_complete():
    c=crawler();items,_=c.parse_list((FIXTURE/'list_page1.html').read_text())
    data=load('detail.json')['data']; data.pop('calendar')
    result=c.apply_detail(items[0],data)
    assert result.raw_payload['detail']['detail_complete'] is False


@pytest.mark.parametrize('mutation', ['empty_calendar', 'missing_tier_id', 'invalid_tier_price'])
def test_empty_calendar_or_invalid_ticket_is_incomplete(mutation):
    c=crawler();items,_=c.parse_list((FIXTURE/'list_page1.html').read_text());d=load('detail.json')['data']
    if mutation=='empty_calendar':d['calendar']=[]
    elif mutation=='missing_tier_id':d['calendar'][0]['sessionPrices'][0].pop('id')
    else:d['calendar'][0]['sessionPrices'][0]['name']='待定票价'
    item=c.apply_detail(items[0],d)
    assert item.raw_payload['detail']['detail_complete'] is False


async def test_repeat_html_page_is_error_not_successful_truncation():
    c=crawler()
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req:httpx.Response(200,text=(FIXTURE/'list_page1.html').read_text()))) as client:
        with pytest.raises(RuntimeError,match='分页重复'):
            [i async for i in c.iter_list(client,cities=['all'],keywords=[],max_pages=0,category='')]


def test_empty_session_prices_marks_session_incomplete():
    c=crawler();items,_=c.parse_list((FIXTURE/'list_page1.html').read_text());data=load('detail.json')['data']
    data['calendar'][0]['sessionPrices']=[]
    result=c.apply_detail(items[0],data)
    assert result.raw_payload['detail']['detail_complete'] is False
    assert result.raw_payload['detail']['ticket_sessions_fetched'] == 0
    assert len(result.raw_payload['detail']['ticket_sessions_failed']) == 1


async def test_unpublished_listing_keeps_following_pages_without_requesting_fake_id():
    c = crawler()
    calls = []

    def respond(req):
        calls.append(req.url.path)
        page = int(req.url.params['page'])
        html = (
            f'<input id="recordnum_per" value="3"><input id="pagenum_per" value="2">'
            + ('<div class="con"><h3><a href="//wticket.chncpa.org/product.html?id=">'
               '未开票音乐会</a></h3><ul><li>演出日期：2099.03.28</li>'
               '<li>演出票价：待定</li><li>演出剧场：小剧场</li></ul></div>' if page == 1 else '')
            + f'<div class="con"><h3><a href="//wticket.chncpa.org/product.html?id={page}">'
              f'可购票演出{page}</a></h3></div>'
        )
        return httpx.Response(200, text=html)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        items = [i async for i in c.iter_list(client, cities=['北京'], keywords=[], max_pages=0)]
        pending = await c.enrich(client, items[0])
    assert [i.source_id for i in items[1:]] == ['1', '2']
    assert pending.source_id.startswith('unknown-')
    assert pending.url == ''
    assert pending.start_time_raw == '2099-03-28 00:00:00'
    assert pending.raw_payload['detail']['detail_complete'] is False
    assert '未提供产品' in pending.raw_payload['detail']['error']
    assert len(calls) == 2


def test_presale_project_without_calendar_does_not_invent_zero_price():
    c = crawler()
    items, _ = c.parse_list((FIXTURE/'list_page1.html').read_text())
    data = load('detail.json')['data']
    data.update(calendar=None, productSaleStatus='即将开票', minSessionPrice='0', maxSessionPrice='0')
    result = c.apply_detail(items[0], data)
    assert result.price_raw == items[0].price_raw
    assert not result.sessions_raw
    assert '未发布' in result.raw_payload['detail']['error']
