import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.core.platform_meta import CATEGORIES as PRESET_CATEGORIES
from app.core.platform_meta import CITIES as PRESET_CITIES
from app.main import app

client = TestClient(app)


def _expected_cities(platform: str) -> int:
    """种子里该平台的去重城市数。

    不写死数字：platform_meta 每次刷新城市快照都会变，硬编码计数会让测试
    跟着挂——而它要验证的是接口形状与字段，不是快照大小。
    """
    return len({name for code, name, *_ in PRESET_CITIES if code == platform})


def _expected_categories(platform: str) -> int:
    return len(
        {(name, parent) for code, name, _, _, parent, _ in PRESET_CATEGORIES if code == platform}
    )


def test_meta_all_platforms(tmp_path, monkeypatch):
    from app.core.config import load_config
    cfg = load_config()
    cfg.storage.db_path = str(tmp_path / "meta_test.sqlite3")
    monkeypatch.setattr("app.routers.meta.load_config", lambda: cfg)

    res = client.get("/api/meta")
    assert res.status_code == 200
    data = res.json()
    assert set(data) == {"damai", "maoyan", "showstart", "ncpa", "bjry", "cadxy",
                         "bjjxxys", "bjmlfdjy", "chinaopera", "fcchbj", "poly", "daeyes", "tqpac",
                         "bjyyt", "zgmoys", "bjetysjy", "cntc", "bjrmjc", "mahua", "ailehui", "tongminghu"}
    for source in set(data) - {"damai", "maoyan", "showstart"}:
        assert any(c["name"] == "北京" for c in data[source]["cities"])

    damai = data["damai"]
    assert damai["name"] == "大麦"
    assert damai["sort_order"] == 0
    cities = damai["cities"]
    assert len(cities) == _expected_cities("damai")
    beijing = next(c for c in cities if c["name"] == "北京")
    assert beijing["hot"] is True
    assert beijing["letter"] == "B"
    assert beijing["pinyin"] == "beijing"
    assert all(c["letter"].isalpha() or c["letter"] == "#" for c in cities)

    cats = damai["categories"]
    assert len(cats) == _expected_categories("damai")
    assert any(c["name"] == "演唱会" and c["param"] == "ctl" for c in cats)
    assert any(c["param"] == "tn" for c in cats)

    maoyan = data["maoyan"]
    assert maoyan["name"] == "猫眼"
    assert maoyan["sort_order"] == 1
    assert len(maoyan["cities"]) == _expected_cities("maoyan")
    bj = next(c for c in maoyan["cities"] if c["name"] == "北京")
    assert bj["external_id"] == "1"
    mycats = {c["name"]: c["external_id"] for c in maoyan["categories"]}
    assert mycats["演唱会"] == "1"
    assert len(maoyan["categories"]) == _expected_categories("maoyan")

    showstart = data["showstart"]
    assert len(showstart["cities"]) == _expected_cities("showstart")
    assert {c["name"] for c in showstart["categories"]} >= {"摇滚", "民谣", "流行"}


def test_meta_single_platform(tmp_path, monkeypatch):
    from app.core.config import load_config
    cfg = load_config()
    cfg.storage.db_path = str(tmp_path / "meta_single.sqlite3")
    monkeypatch.setattr("app.routers.meta.load_config", lambda: cfg)

    res = client.get("/api/meta", params={"platform": "maoyan"})
    assert res.status_code == 200
    data = res.json()
    assert list(data) == ["maoyan"]
    assert len(data["maoyan"]["cities"]) == _expected_cities("maoyan")

    # 未知平台返回空对象
    res2 = client.get("/api/meta", params={"platform": "nope"})
    assert res2.status_code == 200
    assert res2.json() == {}


@pytest.mark.parametrize("platform", ["poly", "daeyes", "ncpa", "bjry", "fcchbj", "tqpac", "bjyyt", "cntc", "bjrmjc"])
def test_dynamic_cities_use_latest_successful_snapshot_and_keep_disabled_rows(
    tmp_path, monkeypatch, platform,
):
    from app.core.config import load_config
    from app.services import meta_sync

    cfg = load_config()
    path = tmp_path / "dynamic_meta.sqlite3"
    cfg.storage.db_path = str(path)
    monkeypatch.setattr("app.routers.meta.load_config", lambda: cfg)

    def get_platform():
        response = client.get("/api/meta", params={"platform": platform})
        assert response.status_code == 200
        return response.json()[platform]

    def sync():
        return client.post(f"/api/meta/sync/{platform}")

    initial = get_platform()
    assert initial["cities_synced_at"] == ""
    assert "北京" in {city["name"] for city in initial["cities"]}

    beijing = (platform, "北京", "110100", "beijing", True, 0)
    shanghai = (platform, "上海", "310100", "shanghai", False, 1)
    hangzhou = (platform, "杭州", "330100", "hangzhou", False, 2)
    next_rows = [beijing, shanghai, hangzhou]

    async def fetch():
        if isinstance(next_rows, Exception):
            raise next_rows
        return next_rows, []

    monkeypatch.setitem(meta_sync._FETCHERS, platform, fetch)
    first = sync()
    assert first.status_code == 200
    assert first.json()["cities"]["fetched"] == 3
    assert first.json()["categories"]["skipped"]
    assert get_platform()["cities_synced_at"] == first.json()["synced_at"]
    assert [c["name"] for c in get_platform()["cities"]] == ["北京", "上海", "杭州"]

    with sqlite3.connect(path) as conn:
        conn.execute(
            "UPDATE cities SET enabled = 0 WHERE name = '上海' AND platform_id = "
            "(SELECT id FROM platforms WHERE code = ?)", (platform,),
        )

    next_rows = [shanghai]
    second = sync()
    assert second.status_code == 200
    latest = get_platform()
    assert latest["cities_synced_at"] == second.json()["synced_at"]
    assert latest["cities_synced_at"] != first.json()["synced_at"]
    assert latest["cities"] == []  # 最新批全禁用，不回退过期城市
    with sqlite3.connect(path) as conn:
        rows = dict(conn.execute(
            "SELECT name, enabled FROM cities WHERE platform_id = "
            "(SELECT id FROM platforms WHERE code = ?)", (platform,),
        ))
        assert rows["北京"] == 1
        assert rows["上海"] == 0
        assert rows["杭州"] == 1

    next_rows = ValueError("城市接口不可用")
    failed = sync()
    assert failed.status_code == 502
    assert get_platform() == latest
