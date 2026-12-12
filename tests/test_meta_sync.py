from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import httpx
import pytest

from app.core.cities import seed_platform_metadata
from app.services import meta_sync


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "meta.sqlite3"
    conn = sqlite3.connect(path)
    seed_platform_metadata(conn)
    conn.close()
    return path


def _rows(path, sql, *params):
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as conn:
        return conn.execute(sql, params).fetchall()


def test_strip_jsonp_unwraps_callback():
    assert meta_sync._strip_jsonp('jsonp54({"a": 1})') == '{"a": 1}'
    assert meta_sync._strip_jsonp('  jsonp1({"a": 1}) ;') == '{"a": 1}'
    # 已经是纯 JSON 时原样返回
    assert meta_sync._strip_jsonp('{"a": 1}') == '{"a": 1}'


def test_dedupe_keeps_first_occurrence():
    """大麦 allCities 实测有重复项（「新竹」两次），必须保留 sort_order 更小的。"""
    rows = [
        ("damai", "新竹", "", "", False, 5),
        ("damai", "新竹", "", "", False, 300),
        ("damai", "北京", "", "", True, 0),
    ]
    out = meta_sync._dedupe(rows, lambda row: row[1])
    assert len(out) == 2
    assert ("damai", "新竹", "", "", False, 5) in out


async def test_sync_writes_cities_and_stamps_synced_at(db, monkeypatch):
    async def fake_fetch():
        return (
            [
                ("damai", "北京", "", "", True, 0),
                ("damai", "火星城", "", "", False, 1),  # 库里没有 → 新增
            ],
            [],
        )

    monkeypatch.setitem(meta_sync._FETCHERS, "damai", fake_fetch)
    outcome = await meta_sync.sync_platform("damai", db)

    assert outcome.cities_fetched == 2
    assert outcome.cities_added == 1
    assert outcome.cities_updated == 1
    assert outcome.synced_at
    # 大麦分类线上拿不到，必须明确报告 skipped 而不是假装同步了
    assert outcome.categories_skipped is True
    assert outcome.warnings

    stamped = _rows(
        db,
        "SELECT name FROM cities WHERE synced_at != '' AND platform_id = "
        "(SELECT id FROM platforms WHERE code = 'damai') ORDER BY name",
    )
    assert stamped == [("北京",), ("火星城",)]


async def test_seed_does_not_clobber_synced_rows(db, monkeypatch):
    """核心保障：客户同步后重启，seed 不能把数据按打包快照打回去。"""

    async def fake_fetch():
        return [("damai", "北京", "SYNCED", "beijing", True, 999)], []

    monkeypatch.setitem(meta_sync._FETCHERS, "damai", fake_fetch)
    await meta_sync.sync_platform("damai", db)

    query = (
        "SELECT external_id, pinyin, sort_order FROM cities WHERE name = '北京' "
        "AND platform_id = (SELECT id FROM platforms WHERE code = 'damai')"
    )
    assert _rows(db, query) == [("SYNCED", "beijing", 999)]

    conn = sqlite3.connect(db)          # 模拟应用重启再次 seed
    seed_platform_metadata(conn)
    conn.close()

    assert _rows(db, query) == [("SYNCED", "beijing", 999)]


async def test_seed_never_rewrites_existing_cities(db):
    """城市只认同步按钮：库里已有城市后，seed 不得再回写任何字段。

    打包快照对城市没有权威性——每次启动回写会把客户刚同步到的结果打回去。
    """
    conn = sqlite3.connect(db)
    conn.execute(
        "UPDATE cities SET sort_order = 12345, pinyin = 'ZZZ' WHERE platform_id = "
        "(SELECT id FROM platforms WHERE code = 'damai') AND name = '北京'"
    )
    conn.commit()
    seed_platform_metadata(conn)      # 模拟应用重启
    conn.close()

    row = _rows(
        db,
        "SELECT sort_order, pinyin FROM cities WHERE name = '北京' AND platform_id = "
        "(SELECT id FROM platforms WHERE code = 'damai')",
    )
    assert row == [(12345, "ZZZ")]


def test_seed_fills_cities_only_when_empty(tmp_path):
    """空库首次安装仍要有城市兜底，否则采集页是空的。"""
    fresh = tmp_path / "fresh.sqlite3"
    conn = sqlite3.connect(fresh)
    seed_platform_metadata(conn)
    conn.close()

    counts = dict(
        _rows(
            fresh,
            "SELECT p.code, COUNT(*) FROM cities c JOIN platforms p ON p.id = c.platform_id "
            "GROUP BY p.code",
        )
    )
    assert counts["damai"] > 0
    assert counts["maoyan"] > 0
    assert counts["showstart"] > 0


def test_seed_prunes_categories_removed_from_seed(db):
    """分类以种子为权威：种子里删掉的分类要从老库清掉。

    「旅游展览」就是这样下架的——只改 platform_meta 不清库，老客户会一直看到它。
    """
    conn = sqlite3.connect(db)
    pid = conn.execute("SELECT id FROM platforms WHERE code = 'damai'").fetchone()[0]
    conn.execute(
        "INSERT INTO categories (platform_id, name, param, parent_name, sort_order) "
        "VALUES (?, '已下架分类', 'tn', '', 99)",
        (pid,),
    )
    conn.commit()
    assert _rows(db, "SELECT COUNT(*) FROM categories WHERE name = '已下架分类'")[0][0] == 1

    seed_platform_metadata(conn)
    conn.close()

    assert _rows(db, "SELECT COUNT(*) FROM categories WHERE name = '已下架分类'")[0][0] == 0
    # 旅游展览已从种子移除，任何库里都不该再有
    assert _rows(db, "SELECT COUNT(*) FROM categories WHERE name = '旅游展览'")[0][0] == 0


async def test_seed_keeps_synced_categories(db, monkeypatch):
    """秀动分类由同步按钮维护，seed 既不回写也不当作下架分类删掉。"""

    async def fake_fetch():
        return (
            [("showstart", "北京", "10", "beijing", True, 0)],
            [("showstart", "只存在于线上的风格", "77", "showStyle", "", 0)],
        )

    monkeypatch.setitem(meta_sync._FETCHERS, "showstart", fake_fetch)
    await meta_sync.sync_platform("showstart", db)

    query = "SELECT external_id FROM categories WHERE name = '只存在于线上的风格'"
    assert _rows(db, query) == [("77",)]

    conn = sqlite3.connect(db)        # 重启：seed 不能删掉它
    seed_platform_metadata(conn)
    conn.close()

    assert _rows(db, query) == [("77",)]


async def test_sync_preserves_enabled_flag(db, monkeypatch):
    """客户手动禁用的城市，同步不能把它重新打开。"""
    conn = sqlite3.connect(db)
    conn.execute(
        "UPDATE cities SET enabled = 0 WHERE platform_id = "
        "(SELECT id FROM platforms WHERE code = 'damai') AND name = '北京'"
    )
    conn.commit()
    conn.close()

    async def fake_fetch():
        return [("damai", "北京", "", "", True, 0)], []

    monkeypatch.setitem(meta_sync._FETCHERS, "damai", fake_fetch)
    await meta_sync.sync_platform("damai", db)

    enabled = _rows(
        db,
        "SELECT enabled FROM cities WHERE name = '北京' AND platform_id = "
        "(SELECT id FROM platforms WHERE code = 'damai')",
    )
    assert enabled == [(0,)]


async def test_sync_never_deletes_rows(db, monkeypatch):
    """只增补不删除：平台不再返回的城市要留在库里。"""
    before = _rows(db, "SELECT COUNT(*) FROM cities")[0][0]

    async def fake_fetch():
        return [("damai", "北京", "", "", True, 0)], []

    monkeypatch.setitem(meta_sync._FETCHERS, "damai", fake_fetch)
    await meta_sync.sync_platform("damai", db)

    assert _rows(db, "SELECT COUNT(*) FROM cities")[0][0] == before


async def test_failed_fetch_writes_nothing(db, monkeypatch):
    """抓取失败不能留下半份数据。"""
    before = _rows(db, "SELECT COUNT(*) FROM cities WHERE synced_at != ''")[0][0]

    async def boom():
        raise ValueError("接口挂了")

    monkeypatch.setitem(meta_sync._FETCHERS, "damai", boom)
    with pytest.raises(ValueError, match="接口挂了"):
        await meta_sync.sync_platform("damai", db)

    after = _rows(db, "SELECT COUNT(*) FROM cities WHERE synced_at != ''")[0][0]
    assert after == before


async def test_showstart_categories_are_synced(db, monkeypatch):
    """秀动是唯一能真同步分类的平台，不应报 skipped。"""

    async def fake_fetch():
        return (
            [("showstart", "北京", "10", "beijing", True, 0)],
            [("showstart", "摇滚", "1", "showStyle", "", 0)],
        )

    monkeypatch.setitem(meta_sync._FETCHERS, "showstart", fake_fetch)
    outcome = await meta_sync.sync_platform("showstart", db)

    assert outcome.categories_skipped is False
    assert outcome.categories_fetched == 1
    assert not outcome.warnings
    assert _rows(
        db,
        "SELECT external_id, param FROM categories WHERE name = '摇滚' AND platform_id = "
        "(SELECT id FROM platforms WHERE code = 'showstart')",
    ) == [("1", "showStyle")]


async def test_sync_does_not_blank_existing_fields(db, monkeypatch):
    """空值不覆盖：大麦线上不给拼音，同步不能把库里的拼音清掉。

    清掉的话 MetaRepository.cities() 算出的 letter 会退化成 '#'，
    前端城市选择器的 A-Z 索引整列失效。
    """
    before = _rows(
        db,
        "SELECT pinyin FROM cities WHERE name = '北京' AND platform_id = "
        "(SELECT id FROM platforms WHERE code = 'damai')",
    )
    assert before[0][0], "前置条件：种子里大麦北京应带拼音"

    async def fake_fetch():
        # 与 _fetch_damai 一致：external_id 与 pinyin 都是空串
        return [("damai", "北京", "", "", True, 0)], []

    monkeypatch.setitem(meta_sync._FETCHERS, "damai", fake_fetch)
    await meta_sync.sync_platform("damai", db)

    after = _rows(
        db,
        "SELECT pinyin, is_hot, synced_at FROM cities WHERE name = '北京' AND platform_id = "
        "(SELECT id FROM platforms WHERE code = 'damai')",
    )
    assert after[0][0] == before[0][0]   # 拼音保住
    assert after[0][1] == 1              # 平台确实提供的 hot 仍然写入
    assert after[0][2]                   # 已打同步时间戳


async def test_unknown_platform_rejected(db):
    with pytest.raises(ValueError, match="不支持同步的平台"):
        await meta_sync.sync_platform("nosuch", db)


def _mock_transport(monkeypatch, handler):
    client = httpx.AsyncClient
    monkeypatch.setattr(
        meta_sync.httpx, "AsyncClient",
        lambda **kwargs: client(transport=httpx.MockTransport(handler), **kwargs),
    )


async def test_theatre_sync_reads_official_venue_filter_without_inventing_a_city_code(db, monkeypatch):
    from app.repositories.meta_repo import MetaRepository

    with sqlite3.connect(db) as conn:
        conn.execute(
            "UPDATE cities SET external_id = '110100' "
            "WHERE platform_id = (SELECT id FROM platforms WHERE code = 'ncpa')",
        )

    def venue_filter(request):
        assert str(request.url) == "https://m.chncpa.org/search/type.html"
        return httpx.Response(
            200, text='<div id="productVenueNav"><a type="2">北京艺术中心</a></div>',
        )

    _mock_transport(monkeypatch, venue_filter)
    result = await meta_sync.sync_platform("ncpa", db)
    cities, stamp = MetaRepository(db).city_snapshot("ncpa")
    assert result.cities_fetched == 1
    assert stamp == result.synced_at
    assert [(c["name"], c["external_id"]) for c in cities] == [("北京", "")]


async def test_poly_sync_uses_public_city_dictionary(db, monkeypatch):
    def dictionary(request):
        assert request.method == "GET"
        assert str(request.url) == "https://www.polyt.cn/platform-backend/dictionary/place/city/list"
        assert request.headers["Channel"] == "plat_pc"
        return httpx.Response(200, json={
            "state": "SUCCESS", "code": "200", "data": [
                {"cityName": "北京市", "regionCode": 110100},
                {"cityName": "上海市", "regionCode": 310100},
                {"cityName": "省直辖县级行政区划", "regionCode": 419000},
                {"cityName": "省直辖县级行政区划", "regionCode": 469000},
                {"cityName": "上海", "regionCode": "310100"},
                {"cityName": "其他", "regionCode": 0},
                {"cityName": "中国香港特别行政区", "regionCode": 810100},
            ],
        })

    _mock_transport(monkeypatch, dictionary)
    result = await meta_sync.sync_platform("poly", db)

    assert (result.cities_fetched, result.cities_added, result.cities_updated) == (3, 2, 1)
    assert result.categories_skipped
    query = ("SELECT c.name, c.external_id, c.pinyin FROM cities c "
             "JOIN platforms p ON p.id = c.platform_id WHERE p.code = ? ORDER BY c.sort_order")
    rows = _rows(db, query, "poly")
    assert rows[:2] == [
        ("北京", "110100", "beijing"),
        ("上海", "310100", "shanghai"),
    ]
    assert [(name, external_id) for name, external_id, _ in rows[2:]] == [("香港", "810100")]
    assert _rows(db, query, "daeyes") == [("北京", "110100", "beijing")]


async def test_daeyes_sync_uses_unsigned_city_endpoint_and_keeps_numeric_id(db, monkeypatch):
    fixture = Path(__file__).parent / "fixtures/public_sources/daeyes/cities.json"
    payload = json.loads(fixture.read_text(encoding="utf-8"))

    def cities(request):
        assert request.method == "POST"
        assert str(request.url) == "https://gateway.daeyes.com/api/1.0/project/searchCityList"
        assert request.headers["Origin"] == "https://show.daeyes.com"
        assert json.loads(request.content) == {}
        return httpx.Response(200, json=payload)

    _mock_transport(monkeypatch, cities)
    result = await meta_sync.sync_platform("daeyes", db)

    assert result.cities_fetched == len(payload["data"])
    assert result.cities_added == result.cities_fetched - 1
    assert result.cities_updated == 1
    assert result.categories_skipped
    assert _rows(
        db,
        "SELECT c.external_id, c.pinyin FROM cities c JOIN platforms p ON p.id = c.platform_id "
        "WHERE p.code = 'daeyes' AND c.name = '上海'",
    ) == [("310100", "shanghai")]


@pytest.mark.parametrize(("platform", "payload"), [
    ("poly", {"state": "ERROR", "data": [{"cityName": "上海", "regionCode": 310100}]}),
    ("poly", {"state": "SUCCESS", "data": [{"cityName": "上海", "regionCode": True}]}),
    ("poly", {"state": "SUCCESS", "data": [{"cityName": "上海", "regionCode": " 310100 "}]}),
    ("poly", {"state": "SUCCESS", "data": [
        {"cityName": "上海", "regionCode": 310100},
        {"cityName": "上海市", "regionCode": 310101},
    ]}),
    ("daeyes", {"code": 500, "data": [{"name": "上海", "cityId": "310100"}]}),
    ("daeyes", {"code": 200, "data": [{"name": "中国", "cityId": "310100"}]}),
    ("daeyes", {"code": 200, "data": [{"name": ["上海"], "cityId": "310100"}]}),
    ("daeyes", {"code": 200, "data": [
        {"name": "上海", "cityId": "310100"}, {"name": "杭州", "cityId": None},
    ]}),
    ("daeyes", {"code": 200, "data": []}),
])
async def test_invalid_public_city_snapshot_writes_nothing(db, monkeypatch, platform, payload):
    _mock_transport(monkeypatch, lambda req: httpx.Response(200, json=payload))
    with pytest.raises(ValueError, match="城市"):
        await meta_sync.sync_platform(platform, db)
    assert _rows(db, "SELECT COUNT(*) FROM cities WHERE synced_at != ''") == [(0,)]
