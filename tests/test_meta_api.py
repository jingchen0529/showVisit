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
    assert set(data) == {"damai", "maoyan", "showstart"}

    damai = data["damai"]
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
