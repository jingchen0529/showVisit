from datetime import datetime

import pytest

from app.core.config import AppConfig
from app.models import RawShowItem, SourcePlatform
from app.pipeline.normalize import normalize_items
from app.pipeline.normalize import split_show_by_sessions
from app.repositories.show_repo import ShowQuery, ShowRepository
from app.repositories.storage.sqlite_store import SqliteStorage


def sample(source, sid, *, title='音乐会《春天》', time='2027-01-01 19:30:00', venue='北京中山音乐堂'):
    return RawShowItem(source=SourcePlatform(source), source_id=sid, title=title,
        city='北京市', venue_name=venue, sessions_raw=[{'id':sid+'s','start_time':time,
            'ticket_tiers':[
                {'sku_id':'1','name':'学生票40元','price':40,'status':'sold_out','salable':False,'price_kind':'student','ticket_count':1},
                {'sku_id':'2','name':'普通票80元','price':80,'status':'onsale','salable':True,'price_kind':'standard','ticket_count':1},
                {'sku_id':'3','name':'3张套票','price':192,'status':'onsale','salable':True,'price_kind':'package','ticket_count':3},
            ]}],raw_payload={'from_api':True,'detail':{'detail_complete':True}})


def test_new_sources_parse_via_cli_and_api_and_have_config():
    from app.cli import _parse_sources as cli_parse
    from app.routers.crawl import _parse_sources as api_parse
    expected={'ncpa','bjry','cadxy','bjjxxys','bjmlfdjy','chinaopera','poly','fcchbj','daeyes','tqpac',
              'bjyyt','zgmoys','bjetysjy','cntc','bjrmjc','mahua','ailehui','tongminghu'}
    assert expected <= {s.value for s in cli_parse('all')}
    assert expected <= {s.value for s in api_parse(['all'])}
    assert cli_parse('国家大剧院,bjry,bjry')==[SourcePlatform.NCPA,SourcePlatform.BJRY]
    assert api_parse(['天桥艺术中心'])==[SourcePlatform.TQPAC]
    assert cli_parse('开心麻花') == [SourcePlatform.MAHUA]
    assert cli_parse('爱乐汇') == [SourcePlatform.AILEHUI]
    assert cli_parse('通明湖中演大剧院小程序') == [SourcePlatform.TONGMINGHU]
    assert api_parse(['中国儿艺在线购票', '北京天桥艺术中心-小程序']) == [SourcePlatform.CNTC, SourcePlatform.TQPAC]
    assert api_parse(['#小程序://中国儿艺在线购票/YJPKbkTosD5yxLu']) == [SourcePlatform.CNTC]
    assert api_parse(['【爱乐汇】小程序', '【通明湖中演大剧院】小程序']) == [SourcePlatform.AILEHUI, SourcePlatform.TONGMINGHU]
    assert api_parse(['【中国儿童艺术剧院】#小程序://中国儿艺在线购票/YJPKbkTosD5yxLu', '【北京天桥艺术中心-小程序】https://www.tqpac.com/list']) == [SourcePlatform.CNTC, SourcePlatform.TQPAC]
    assert cli_parse('北京儿艺,北京音乐厅,中国木偶艺术剧院,中国儿艺,人民剧场')==[
        SourcePlatform.BJETYSJY,SourcePlatform.BJYYT,SourcePlatform.ZGMOYS,SourcePlatform.CNTC,SourcePlatform.BJRMJC]
    cfg=AppConfig()
    assert all(getattr(cfg.sources,s).enabled for s in expected)


def test_source_catalog_is_the_same_in_backend_desktop_and_admin():
    import re
    from pathlib import Path
    from app.core.source_catalog import PUBLIC_SOURCES
    root = Path(__file__).resolve().parents[1]
    rust = (root / 'desktop/src/domain/source_catalog.rs').read_text(encoding='utf-8').replace(' ', '')

    def rust_list(name):
        block = re.search(name + r':&\[&str\]=(&\[[^\]]*\])', rust).group(1)
        return set(re.findall(r'"([a-z0-9]+)"', block))

    backend = {s.value for s in SourcePlatform}
    assert rust_list('ALL_SOURCES') == backend
    assert rust_list('PUBLIC_SOURCES') == set(PUBLIC_SOURCES)
    labels = root / 'admin-web/apps/web-antd/src/utils/labels.ts'
    if labels.exists():
        body = re.search(r'SOURCE_LABELS[^=]*=\s*\{(.*?)\};', labels.read_text(encoding='utf-8'), re.S).group(1)
        assert set(re.findall(r'(\w+):', body)) == backend


def test_ticket_kinds_survive_normalization_and_available_price_excludes_bundles():
    row=normalize_items([sample('bjry','1')])[0]
    assert row.sessions[0].ticket_tiers[2].ticket_count==3
    assert row.sessions[0].ticket_tiers[0].price_kind=='student'
    assert row.price.min_price==40  # advertised face values remain faithful
    assert row.extras['available_single_min_price']==80
    assert row.extras['available_single_max_price']==80


def test_cross_source_dedupe_preserves_channels_and_repeat_crawl(tmp_path):
    store=SqliteStorage(tmp_path, tmp_path/'test.sqlite3')
    raw=[sample('fcchbj','100'),sample('poly','100'),sample('daeyes','other')]
    rows=normalize_items(raw)
    store.save_checkpoint(raw,rows)
    store.save_checkpoint(raw,rows)
    repo=ShowRepository(store.db_path)
    assert repo.count(ShowQuery())==1
    grouped=repo.list_shows(ShowQuery())[0]
    assert grouped['source']=='fcchbj'
    assert {x['source'] for x in grouped['channel_offers']}=={'fcchbj','poly','daeyes'}
    assert all(x['sessions'][0]['ticket_tiers'] for x in grouped['channel_offers'])
    assert repo.count(ShowQuery(source='poly'))==1
    assert repo.list_shows(ShowQuery(source='poly'))[0]['source']=='poly'
    assert len(repo.iter_for_export(ShowQuery()))==1
    assert repo.count(ShowQuery(dedupe=False))==3
    assert len(repo.get_show(grouped['id'])['channel_offers'])==3


def test_dedupe_never_merges_different_times_halls_or_versions(tmp_path):
    store=SqliteStorage(tmp_path,tmp_path/'test.sqlite3')
    raw=[sample('bjry','1'),sample('poly','2',time='2027-01-01 14:30:00'),
         sample('ncpa','3',venue='国家大剧院-小剧场'),
         sample('daeyes','4',title='音乐会《春天》儿童版')]
    store.save_checkpoint(raw,normalize_items(raw))
    repo=ShowRepository(store.db_path)
    assert repo.count(ShowQuery())==4


def test_failed_public_detail_remains_pending():
    raw=sample('tqpac','1')
    raw.raw_payload['detail']={'detail_complete':False,'ticket_sessions_failed':['s1']}
    row=normalize_items([raw])[0]
    assert row.extras['detail_pending'] is True


def test_sold_out_session_does_not_inherit_project_onsale():
    raw=sample('poly','1')
    raw.status_raw='onsale'
    raw.sessions_raw[0]['status']='sold_out'
    assert normalize_items([raw])[0].status.value=='sold_out'


@pytest.mark.parametrize('source', [
    'ncpa', 'bjry', 'cadxy', 'bjjxxys', 'bjmlfdjy', 'chinaopera',
    'fcchbj', 'poly', 'daeyes', 'tqpac', 'bjyyt', 'zgmoys', 'bjetysjy', 'cntc', 'bjrmjc', 'mahua', 'ailehui', 'tongminghu',
])
def test_public_session_does_not_use_last_project_start_as_end(source):
    raw = sample(source, 'single')
    # Public adapters may expose the final session's start as the project date bound.
    raw.end_time_raw = '2027-01-01 19:30:00'
    row = normalize_items([raw])[0]
    assert row.start_time == datetime(2027, 1, 1, 19, 30)
    assert row.end_time is None
    assert row.sessions[0].end_time is None
    assert split_show_by_sessions(row)[0].end_time is None


def test_public_explicit_session_end_survives_repeated_normalization():
    raw = sample('bjry', 'explicit-end')
    raw.end_time_raw = '2027-01-01 19:30:00'
    raw.sessions_raw[0]['end_time'] = '2027-01-01 21:45:00'
    row = normalize_items([raw])[0]
    assert row.end_time == datetime(2027, 1, 1, 21, 45)
    assert row.sessions[0].end_time == datetime(2027, 1, 1, 21, 45)
    assert split_show_by_sessions(row)[0].end_time == datetime(2027, 1, 1, 21, 45)


@pytest.mark.parametrize('source', ['damai', 'maoyan', 'showstart'])
def test_original_source_single_session_keeps_project_end_fallback(source):
    raw = sample(source, 'legacy-end')
    raw.end_time_raw = '2027-01-01 21:45:00'
    row = normalize_items([raw])[0]
    assert row.sessions[0].end_time is None
    assert row.end_time == datetime(2027, 1, 1, 21, 45)
    assert split_show_by_sessions(row)[0].end_time == datetime(2027, 1, 1, 21, 45)


def test_manual_edit_recomputes_group_and_partial_never_erases_complete(tmp_path):
    store=SqliteStorage(tmp_path,tmp_path/'test.sqlite3')
    raw=sample('bjry','1')
    raw.raw_payload['detail']['description']='完整演出介绍'
    rows=normalize_items([raw])
    store.save_checkpoint([raw],rows)
    partial=raw.model_copy(deep=True)
    partial.raw_payload['detail']={'description':'','detail_complete':False}
    store.save_checkpoint([partial],normalize_items([partial]))
    repo=ShowRepository(store.db_path)
    saved=repo.get_show(rows[0].id)
    assert saved['description']=='完整演出介绍'
    assert saved['extras']['detail_complete'] is True
    before=saved['extras']['event_group_id']
    updated=repo.update_show(rows[0].id,{'title':'另一场演出'})
    assert updated['extras']['event_group_id']!=before


def test_metadata_only_database_has_empty_stats_and_list(tmp_path):
    from app.repositories.meta_repo import MetaRepository
    path=tmp_path/'new.sqlite3'
    MetaRepository(path).platforms()
    repo=ShowRepository(path)
    assert repo.stats()=={'total_shows':0,'today_shows':0,'today_confirmed_shows':0}
    assert repo.exists() is False


def test_same_time_offer_with_published_tiers_is_the_representative(tmp_path):
    store = SqliteStorage(tmp_path, tmp_path/'test.sqlite3')
    no_tiers = sample('daeyes', '1')
    no_tiers.raw_payload['detail']['detail_complete'] = False
    no_tiers.sessions_raw[0]['ticket_tiers'] = []
    has_tiers = sample('daeyes', '2')
    has_tiers.raw_payload['detail']['detail_complete'] = False
    items = [no_tiers, has_tiers]
    store.save_checkpoint(items, normalize_items(items))
    repo = ShowRepository(store.db_path)
    row = repo.list_shows(ShowQuery())[0]
    assert row['source_id'] == '2'
    assert {offer['source_id'] for offer in row['channel_offers']} == {'1', '2'}


def test_session_without_tiers_does_not_inherit_sibling_price_or_onsale_status():
    raw = RawShowItem(
        source=SourcePlatform.DAEYES,
        source_id='split-price-isolation',
        title='跨场次价格隔离测试',
        city='北京',
        venue_name='首都剧场',
        price_raw='80-280',
        status_raw='onsale',
        sessions_raw=[
            {
                'id': 's-priced',
                'name': '12月20日',
                'start_time': '2026-12-20 19:30:00',
                'status': 'onsale',
                'ticket_tiers': [
                    {'sku_id': '1', 'name': '80元', 'price': 80, 'status': 'onsale', 'salable': True, 'price_kind': 'standard', 'ticket_count': 1},
                    {'sku_id': '2', 'name': '280元', 'price': 280, 'status': 'onsale', 'salable': True, 'price_kind': 'standard', 'ticket_count': 1},
                ],
            },
            {
                'id': 's-empty',
                'name': '12月21日',
                'start_time': '2026-12-21 19:30:00',
                'status': 'unknown',
                'ticket_tiers': [],
            },
        ],
        raw_payload={'from_api': True, 'detail': {'detail_complete': False}},
    )
    rows = normalize_items([raw])
    by_sid = {row.sessions[0].session_id: row for row in rows}
    priced = by_sid['s-priced']
    empty = by_sid['s-empty']

    assert priced.status.value == 'onsale'
    assert (priced.price.min_price, priced.price.max_price, priced.price.raw) == (80.0, 280.0, '80|280')
    assert priced.extras['session_price_missing'] is False

    assert empty.status.value == 'unknown'
    assert (empty.price.min_price, empty.price.max_price, empty.price.raw) == (None, None, '')
    assert empty.extras['session_price_missing'] is True
    assert empty.extras['price_raw'] == ''
    assert empty.extras['price_ladder'] == ''
    assert empty.extras['project_price_raw'] == '80-280'
    assert empty.extras['project_min_price'] == 80.0
    assert empty.extras['project_max_price'] == 280.0
