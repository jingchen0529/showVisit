"""数据源选项路由测试。"""

from __future__ import annotations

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
