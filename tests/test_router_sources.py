"""数据源选项路由测试。"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.main import app
import app.crawlers.maoyan.crawler as maoyan_crawler_module
import app.routers.sources as sources_router


@pytest.fixture(autouse=True)
def _reset_sources_cache():
    sources_router._cache = {"ts": 0.0, "data": None}
    yield
    sources_router._cache = {"ts": 0.0, "data": None}


def test_source_options_include_maoyan_cities_in_fresh_and_cached_responses(
    monkeypatch,
):
    fetches = 0

    async def fake_fetch_options():
        nonlocal fetches
        fetches += 1
        return {
            "cities": [{"code": "10", "name": "北京", "hot": True, "letter": "B"}],
            "styles": [{"key": "1", "name": "摇滚"}],
        }

    monkeypatch.setattr(sources_router, "_fetch_options", fake_fetch_options)

    with TestClient(app) as client:
        fresh = client.get("/api/sources/showstart/options")
        cached = client.get("/api/sources/showstart/options")

    assert fresh.status_code == 200
    assert fresh.json()["cities"][0]["name"] == "北京"
    assert fresh.json()["styles"] == [{"key": "1", "name": "摇滚"}]
    assert fresh.json()["maoyan_cities"] == (
        maoyan_crawler_module.maoyan_supported_cities()
    )
    assert cached.json()["maoyan_cities"] == fresh.json()["maoyan_cities"]
    assert fetches == 1


def test_fetch_options_parses_sites_from_list_params(monkeypatch):
    async def fake_list_params():
        return [
            {
                "cityCode": 10,
                "cityName": "北京",
                "sites": [
                    {"id": 113676, "filterName": "疆进酒·OMNI SPACE（北京）"},
                    {"id": 113676, "filterName": "重复场地"},
                    {"id": 1956106, "filterName": " 枫蓝熙剧场 "},
                    {"id": "", "filterName": "无ID场地"},
                    {"id": 23000, "filterName": ""},
                ],
                "styles": [{"key": 2, "showName": "摇滚"}],
            }
        ]

    async def fake_all_city():
        return []

    class FakeClient:
        async def list_params(self):
            return await fake_list_params()

        async def all_city(self):
            return await fake_all_city()

        async def aclose(self):
            return None

    monkeypatch.setattr(sources_router, "ShowstartClient", FakeClient)

    data = asyncio.run(sources_router._fetch_options())

    beijing = next(c for c in data["cities"] if c["name"] == "北京")
    assert beijing["sites"] == [
        {"id": "113676", "name": "疆进酒·OMNI SPACE（北京）"},
        {"id": "1956106", "name": "枫蓝熙剧场"},
    ]
    assert data["styles"] == [{"key": "2", "name": "摇滚"}]


def test_fetch_options_city_without_sites_gets_empty_sites(monkeypatch):
    async def fake_list_params():
        return [{"cityCode": 21, "cityName": "上海", "styles": []}]

    class FakeClient:
        async def list_params(self):
            return await fake_list_params()

        async def all_city(self):
            return []

        async def aclose(self):
            return None

    monkeypatch.setattr(sources_router, "ShowstartClient", FakeClient)

    data = asyncio.run(sources_router._fetch_options())

    shanghai = next(c for c in data["cities"] if c["name"] == "上海")
    assert shanghai["sites"] == []
