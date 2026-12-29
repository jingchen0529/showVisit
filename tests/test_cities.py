import sqlite3
from collections import Counter

from fastapi.testclient import TestClient

from app.main import app
from app.core.cities import seed_platform_metadata
from app.core.platform_meta import CATEGORIES as PRESET_CATEGORIES
from app.core.platform_meta import CITIES as PRESET_CITIES

client = TestClient(app)


def test_facets_and_cities_endpoint(tmp_path, monkeypatch):
    test_db = tmp_path / "test_daxi.sqlite3"
    from app.core.config import load_config
    cfg = load_config()
    cfg.storage.db_path = str(test_db)
    monkeypatch.setattr("app.routers.shows.load_config", lambda: cfg)

    # 1. 验证 GET /api/facets 返回包含全量城市（三平台种子城市去重后数量）
    res_facets = client.get("/api/facets")
    assert res_facets.status_code == 200
    facets_data = res_facets.json()
    assert "city" in facets_data
    assert len(facets_data["city"]) >= 350
    assert "北京" in facets_data["city"]
    assert "和田" in facets_data["city"]

    # 2. 验证 GET /api/cities 返回数据库城市列表
    res_cities = client.get("/api/cities")
    assert res_cities.status_code == 200
    cities_data = res_cities.json()
    assert isinstance(cities_data, list)
    assert len(cities_data) >= 350
    assert "成都" in cities_data


def test_platform_city_category_schema(tmp_path):
    db = tmp_path / "meta.sqlite3"
    conn = sqlite3.connect(db)
    seed_platform_metadata(conn)

    platforms = conn.execute("SELECT code, name FROM platforms").fetchall()
    assert (("damai", "大麦") in platforms and
            ("maoyan", "猫眼") in platforms and
            ("showstart", "秀动") in platforms)

    # 期望值从种子数据算出来，而不是写死数字——platform_meta 每次刷新
    # 城市快照都会变，硬编码计数会让测试跟着挂。
    expected = Counter()
    for platform, name, *_ in PRESET_CITIES:
        expected[(platform, name)] = 1
    expected_counts = Counter(platform for platform, _ in expected)

    counts = dict(conn.execute(
        "SELECT p.code, COUNT(*) FROM cities c JOIN platforms p ON p.id = c.platform_id "
        "GROUP BY p.code"
    ).fetchall())
    assert counts == dict(expected_counts)

    miao = conn.execute(
        "SELECT external_id, pinyin FROM cities WHERE platform_id = "
        "(SELECT id FROM platforms WHERE code = 'maoyan') AND name = '北京'"
    ).fetchone()
    assert miao == ("1", "beijing")

    cats = conn.execute(
        "SELECT name, external_id, param FROM categories "
        "WHERE platform_id = (SELECT id FROM platforms WHERE code = ?) ORDER BY sort_order",
        ("damai",),
    ).fetchall()
    assert len(cats) == sum(1 for c in PRESET_CATEGORIES if c[0] == "damai")
    assert ("演唱会", "", "ctl") in cats
    assert ("二次元", "", "tn") in cats

    # 幂等：重复 seed 不产生重复行
    seed_platform_metadata(conn)
    total = conn.execute("SELECT COUNT(*) FROM cities").fetchone()[0]
    assert total == sum(expected_counts.values())
    conn.close()


def test_legacy_cities_table_migration(tmp_path):
    # 旧版 cities(name, sort_order) 表存在时应被重建为新结构
    db = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS cities ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, "
        "sort_order INTEGER DEFAULT 0)"
    )
    conn.execute("INSERT INTO cities (name, sort_order) VALUES ('北京', 0)")
    conn.commit()

    seed_platform_metadata(conn)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(cities)")}
    assert "platform_id" in cols
    stats = conn.execute(
        "SELECT COUNT(*) FROM cities WHERE platform_id = "
        "(SELECT id FROM platforms WHERE code = 'damai')"
    ).fetchone()[0]
    assert stats == len({c[1] for c in PRESET_CITIES if c[0] == "damai"})
    conn.close()


def test_legacy_platforms_table_migration_adds_sort_order(tmp_path):
    db = tmp_path / "legacy-platforms.sqlite3"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE platforms ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE NOT NULL, "
        "name TEXT NOT NULL)"
    )
    conn.execute("INSERT INTO platforms (code, name) VALUES ('maoyan', '旧猫眼')")
    conn.commit()

    seed_platform_metadata(conn)

    cols = {row[1] for row in conn.execute("PRAGMA table_info(platforms)")}
    assert "sort_order" in cols
    rows = dict(conn.execute("SELECT code, sort_order FROM platforms"))
    assert rows["damai"] == 0
    assert rows["maoyan"] == 1
    assert rows["showstart"] == 2
    conn.close()
