import asyncio
from datetime import datetime

import httpx
import pytest

from app.core.config import AppConfig
from app.models import RawShowItem, SourcePlatform


def test_new_sources_are_real_enum_values():
    expected = {'ncpa', 'bjry', 'cadxy', 'bjjxxys', 'bjmlfdjy', 'chinaopera',
                'fcchbj', 'poly', 'daeyes', 'tqpac', 'bjyyt', 'zgmoys', 'bjetysjy', 'cntc', 'bjrmjc', 'mahua', 'ailehui', 'tongminghu'}
    assert expected <= {s.value for s in SourcePlatform}


def test_cleaning_drops_test_and_membership_but_not_named_drama():
    from app.crawlers.public_http import discard_reason
    def item(title, end=''):
        return RawShowItem(source=SourcePlatform.SHOWSTART, title=title, end_time_raw=end)
    assert discard_reason(item('ZGCS 测试项目请勿购买'))
    assert discard_reason(item('2027保利剧院金卡年费（499/年）'))
    assert not discard_reason(item('话剧《会员的一天》'))
    assert discard_reason(item('旧演出', '2020-01-01'), now=datetime(2026, 12, 9))
    assert not discard_reason(item('未来演出', '2027-01-01'), now=datetime(2026, 12, 9))


@pytest.mark.asyncio
async def test_http_crawl_dedupes_and_preserves_failed_detail_callbacks():
    from app.crawlers.public_http import PublicHttpCrawler

    class Example(PublicHttpCrawler):
        source = SourcePlatform.SHOWSTART
        async def iter_list(self, client, **kwargs):
            for sid in ['1', '1', '2']:
                yield RawShowItem(source=self.source, source_id=sid, title='演出'+sid, city='北京')
        async def enrich(self, client, item):
            if item.source_id == '2':
                raise ValueError('upstream business error')
            item.sessions_raw = [{'id':'s1','start_time':'2099-01-01 19:30:00', 'ticket_tiers':[]}]
            item.raw_payload['detail'] = {'detail_complete':True}
            return item

    cfg = AppConfig()
    cfg.crawl.request_delay_seconds = 0
    got, discovered = [], []
    crawler = Example(None, cfg)
    with pytest.raises(RuntimeError, match='详情'):
        await crawler.crawl(cities=['北京'], keywords=[], max_pages=1,
                            on_item=got.append, on_items_discovered=lambda items: discovered.extend(items))
    assert [x.source_id for x in discovered] == ['1', '2']
    assert [x.source_id for x in got] == ['1', '2']
    assert got[0].raw_payload['detail']['detail_complete'] is True
    assert got[1].raw_payload['detail']['detail_complete'] is False


@pytest.mark.asyncio
async def test_http_retries_transport_failures_but_not_forbidden():
    from app.crawlers.public_http import PublicHttpCrawler
    class Example(PublicHttpCrawler):
        source=SourcePlatform.SHOWSTART
        async def iter_list(self, client, **kwargs):
            if False: yield
        async def enrich(self, client, item): return item
    calls = []
    def transport(req):
        calls.append(req.url.path)
        if req.url.path == '/retry' and calls.count('/retry') == 1:
            return httpx.Response(503)
        return httpx.Response(403 if req.url.path == '/forbidden' else 200, json={'ok':True})
    cfg=AppConfig()
    cfg.crawl.request_delay_seconds=0
    cfg.crawl.detail_retry_delay_seconds=0
    crawler=Example(None,cfg)
    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        assert (await crawler.request(client,'GET','https://example.test/retry')).json()=={'ok':True}
        with pytest.raises(httpx.HTTPStatusError):
            await crawler.request(client,'GET','https://example.test/forbidden')
    assert calls==['/retry','/retry','/forbidden']


@pytest.mark.asyncio
async def test_cancellation_is_not_swallowed():
    from app.crawlers.public_http import PublicHttpCrawler
    class Example(PublicHttpCrawler):
        source=SourcePlatform.SHOWSTART
        async def iter_list(self,client,**kwargs):
            yield RawShowItem(source=self.source,source_id='1',title='演出')
        async def enrich(self,client,item):raise asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        await Example(None,AppConfig()).crawl(cities=[],keywords=[],max_pages=1)


async def test_expired_project_with_empty_detail_is_excluded_without_failure():
    from app.crawlers.public_http import PublicHttpCrawler

    class Example(PublicHttpCrawler):
        source = SourcePlatform.POLY

        async def iter_list(self, client, **kwargs):
            yield RawShowItem(source=self.source, source_id='old', title='已结束项目', city='北京')

        async def enrich(self, client, item):
            item.end_time_raw = '2020-01-01'
            item.raw_payload['detail'] = {'detail_complete': False, 'error': '已结束，未发布场次'}
            return item

    saved = []
    assert await Example(None, AppConfig()).crawl(cities=['北京'], keywords=[], max_pages=0,
                                                  on_item=saved.append) == []
    assert saved == []


async def test_public_listing_finishes_before_details_and_keeps_prefix_on_list_error():
    from app.crawlers.public_http import PublicHttpCrawler

    class Example(PublicHttpCrawler):
        source = SourcePlatform.POLY

        async def iter_list(self, client, **kwargs):
            for source_id in ('1', '2'):
                operations.append(f'list:{source_id}')
                yield RawShowItem(source=self.source, source_id=source_id, title='演出', city='北京')
            raise RuntimeError('第三页失败')

        async def enrich(self, client, item):
            operations.append(f'detail:{item.source_id}')
            item.raw_payload['detail'] = {'detail_complete': True}
            return item

    operations, saved = [], []
    with pytest.raises(RuntimeError, match='第三页失败'):
        await Example(None, AppConfig()).crawl(cities=['北京'], keywords=[], max_pages=0,
                                               on_item=saved.append)
    assert operations == ['list:1', 'list:2', 'detail:1', 'detail:2']
    assert [i.source_id for i in saved] == ['1', '2']
