"""Mutation routes must validate destructive input and persist real edits."""

from __future__ import annotations

import sqlite3
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

import app.routers.shows as shows_router
import app.services.crawl_jobs as crawl_jobs
from app.main import app
from app.models import (
    CrawlJob,
    PriceRange,
    Show,
    ShowSession,
    ShowStatus,
    SourcePlatform,
    Venue,
)
from app.repositories.show_repo import ShowRepository
from app.repositories.storage.sqlite_store import SqliteStorage
from app.services.crawl_jobs import CrawlJobManager, JobRecord, JobState


class _RecordingRepository:
    def __init__(self) -> None:
        self.query = None
        self.clear_calls = 0
        self.delete_calls = 0

    def clear_data(self) -> dict[str, int]:
        self.clear_calls += 1
        return {"shows": 0, "raw_items": 0, "crawl_runs": 0}

    def delete_shows(self, query, ids=None) -> dict[str, int]:
        self.delete_calls += 1
        self.query = query
        return {"shows": 0, "raw_items": 0}


@pytest.fixture(autouse=True)
def _isolated_job_manager(monkeypatch):
    manager = CrawlJobManager()
    monkeypatch.setattr(crawl_jobs, "_manager", manager)
    return manager


@pytest.fixture
def recording_repo(monkeypatch):
    repo = _RecordingRepository()
    monkeypatch.setattr(shows_router, "_repo", lambda: repo)
    return repo


@pytest.fixture
def persisted_repo(tmp_path, monkeypatch):
    storage = SqliteStorage(tmp_path / "run", db_path=tmp_path / "shows.sqlite3")
    show = Show(
        id="damai:edit-1",
        source=SourcePlatform.DAMAI,
        source_id="edit-1",
        title="旧标题",
        subtitle="旧副标题",
        category="话剧歌剧",
        artists=["旧艺人"],
        venue=Venue(
            name="旧场馆",
            city="北京",
            address="旧地址",
            lat=39.9,
            lng=116.4,
        ),
        price=PriceRange(currency="CNY", min_price=100, max_price=200, raw="100-200"),
        status=ShowStatus.ONSALE,
        start_time=datetime(2026, 10, 1, 19, 30),
        url="https://example.test/old",
        poster_url="https://example.test/old.jpg",
        extras={"existing": "kept", "norm_title": "旧规范名"},
    )
    storage.save_shows([show])
    storage._conn.close()
    repo = ShowRepository(storage.db_path)
    monkeypatch.setattr(shows_router, "_repo", lambda: repo)
    return repo


def test_show_routes_return_end_time_after_single_session_sqlite_round_trip(
    tmp_path, monkeypatch
):
    storage = SqliteStorage(tmp_path / "run", db_path=tmp_path / "shows.sqlite3")
    storage.save_shows(
        [
            Show(
                id="showstart:live-edit:s1",
                source=SourcePlatform.SHOWSTART,
                source_id="live-edit",
                title="浏览器验收秀动演出",
                category="摇滚",
                start_time=datetime(2026, 10, 1, 19, 30),
                end_time=datetime(2026, 10, 1, 22, 0),
                sessions=[
                    ShowSession(
                        session_id="s1",
                        start_time=datetime(2026, 10, 1, 19, 30),
                    )
                ],
            )
        ]
    )
    storage._conn.close()
    monkeypatch.setattr(
        shows_router,
        "_repo",
        lambda: ShowRepository(storage.db_path),
    )

    with TestClient(app) as client:
        list_response = client.get("/api/shows", params={"source": "showstart"})
        assert list_response.status_code == 200
        item = list_response.json()["items"][0]
        detail_response = client.get(f"/api/shows/{item['id']}")

    assert item["end_time"] == "2026-10-01T22:00:00"
    assert detail_response.status_code == 200
    assert detail_response.json()["end_time"] == "2026-10-01T22:00:00"


def test_clear_rejects_unknown_scope(recording_repo):
    with TestClient(app) as client:
        response = client.post("/api/data/clear", json={"scope": "filtred"})

    assert response.status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {"scop": "selected", "ids": "one"},
        {"scope": "selected", "ids": "one", "unexpected": True},
    ],
)
def test_clear_rejects_unknown_request_fields_without_deleting(recording_repo, payload):
    with TestClient(app) as client:
        response = client.post("/api/data/clear", json=payload)

    assert response.status_code == 422
    assert recording_repo.clear_calls == 0
    assert recording_repo.delete_calls == 0


def test_clear_rejects_filtered_scope_without_trimmed_filter(recording_repo):
    with TestClient(app) as client:
        response = client.post(
            "/api/data/clear",
            json={"scope": "filtered", "city": "  ", "keyword": "   "},
        )

    assert response.status_code == 400
    assert recording_repo.query is None


@pytest.mark.parametrize("city", ["all", "全部", "  all  "])
def test_clear_rejects_filtered_scope_with_only_nonrestricting_city(
    recording_repo, city
):
    with TestClient(app) as client:
        response = client.post(
            "/api/data/clear",
            json={"scope": "filtered", "city": city},
        )

    assert response.status_code == 400
    assert recording_repo.query is None


@pytest.mark.parametrize(
    "payload",
    [
        {"scope": "filtered", "perf_state": "future"},
        {"scope": "filtered", "date": "2026/09/07"},
        {"scope": "filtered", "date": "2026-99-99"},
    ],
)
def test_clear_rejects_filter_values_that_cannot_build_a_where_clause(
    recording_repo, payload
):
    with TestClient(app) as client:
        response = client.post("/api/data/clear", json=payload)

    assert response.status_code == 422
    assert recording_repo.query is None


@pytest.mark.parametrize(
    "payload",
    [
        {"scope": "filtered", "city": "%"},
        {"scope": "filtered", "keyword": "___"},
    ],
)
def test_clear_rejects_filtered_scope_with_only_like_wildcards(
    recording_repo, payload
):
    with TestClient(app) as client:
        response = client.post("/api/data/clear", json=payload)

    assert response.status_code == 400
    assert recording_repo.query is None


def test_clear_accepts_and_trims_a_real_filtered_value(recording_repo):
    with TestClient(app) as client:
        response = client.post(
            "/api/data/clear",
            json={"scope": "filtered", "keyword": "  音乐会  "},
        )

    assert response.status_code == 200
    assert recording_repo.query.keyword == "音乐会"


@pytest.mark.parametrize("state", [JobState.PENDING, JobState.RUNNING])
def test_clear_rejects_while_crawl_is_active(recording_repo, _isolated_job_manager, state):
    record = JobRecord(id="busy", job=CrawlJob(), state=state)
    _isolated_job_manager._jobs[record.id] = record
    _isolated_job_manager._active_id = record.id

    with TestClient(app) as client:
        response = client.post("/api/data/clear", json={"scope": "all"})

    assert response.status_code == 409


@pytest.mark.parametrize(
    "field,value",
    [("id", "other"), ("source", "maoyan"), ("source_id", "other")],
)
def test_update_rejects_immutable_identity_fields(persisted_repo, field, value):
    with TestClient(app) as client:
        response = client.post(
            "/api/shows/damai:edit-1/update",
            json={field: value},
        )

    assert response.status_code == 422


def test_update_persists_and_merges_nested_fields(persisted_repo):
    with TestClient(app) as client:
        response = client.post(
            "/api/shows/damai:edit-1/update",
            json={
                "venue": {"address": "新地址"},
                "price": {"raw": "早鸟 120-180"},
                "artists": ["新艺人甲", "新艺人乙"],
                "extras": {"norm_title": "新规范名"},
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["venue"] == {
        "name": "旧场馆",
        "city": "北京",
        "address": "新地址",
        "lat": 39.9,
        "lng": 116.4,
    }
    assert body["price"] == {
        "currency": "CNY",
        "min_price": 100.0,
        "max_price": 200.0,
        "raw": "早鸟 120-180",
    }
    assert body["artists"] == ["新艺人甲", "新艺人乙"]
    assert body["extras"]["existing"] == "kept"
    assert body["extras"]["norm_title"] == "新规范名"
    assert persisted_repo.get_show("damai:edit-1")["venue"]["address"] == "新地址"


def test_update_synchronizes_payload_and_indexed_columns(persisted_repo):
    with TestClient(app) as client:
        response = client.post(
            "/api/shows/damai:edit-1/update",
            json={
                "title": "新标题",
                "category": "音乐剧",
                "status": "sold_out",
                "start_time": "2027-01-02T20:00:00",
                "url": "https://example.test/new",
                "poster_url": "https://example.test/new.jpg",
                "venue": {"name": "新场馆", "city": "上海"},
                "price": {"min_price": 188, "max_price": 388},
            },
        )

    assert response.status_code == 200
    with sqlite3.connect(persisted_repo._db_path) as conn:
        row = conn.execute(
            "SELECT title, city, venue_name, category, status, min_price, max_price, "
            "start_time, url, poster_url, payload FROM shows WHERE id = ?",
            ("damai:edit-1",),
        ).fetchone()

    assert row[:10] == (
        "新标题",
        "上海",
        "新场馆",
        "音乐剧",
        "sold_out",
        188.0,
        388.0,
        "2027-01-02T20:00:00",
        "https://example.test/new",
        "https://example.test/new.jpg",
    )
    assert persisted_repo.get_show("damai:edit-1")["title"] == "新标题"


def test_clear_preview_and_clear_report_exact_cross_channel_scope(tmp_path, monkeypatch):
    """Spec 6：1 场演出折叠 3 个渠道时，预览接口准确报告 1 场 / 3 条渠道 / 3 条原始记录。"""
    from app.models import RawShowItem
    from app.pipeline.normalize import normalize_items

    storage = SqliteStorage(tmp_path / "run", db_path=tmp_path / "channels.sqlite3")
    raws = [
        RawShowItem(
            source=SourcePlatform(src),
            source_id=f"p-{src}",
            title="音乐会《春天》",
            city="北京市",
            venue_name="北京中山音乐堂",
            sessions_raw=[
                {
                    "id": f"s-{src}",
                    "start_time": "2027-01-01 19:30:00",
                    "status": "onsale",
                    "ticket_tiers": [{"sku_id": "1", "name": "180元", "price": 180, "status": "onsale", "salable": True}],
                }
            ],
            raw_payload={"from_api": True, "detail": {"detail_complete": True}},
        )
        for src in ("fcchbj", "poly", "daeyes")
    ]
    storage.save_checkpoint(raws, normalize_items(raws))
    storage._conn.close()
    monkeypatch.setattr(shows_router, "_repo", lambda: ShowRepository(storage.db_path))

    with TestClient(app) as client:
        listed = client.get("/api/shows", params={"keyword": "春天"})
        assert listed.status_code == 200
        assert listed.json()["total"] == 1
        assert listed.json()["channel_total"] == 3

        preview = client.post(
            "/api/data/clear/preview",
            json={"scope": "filtered", "keyword": "春天"},
        )
        assert preview.status_code == 200
        assert preview.json() == {
            "scope": "filtered",
            "events": 1,
            "channel_rows": 3,
            "raw_items": 3,
        }

        cleared = client.post(
            "/api/data/clear",
            json={"scope": "filtered", "keyword": "春天"},
        )
        assert cleared.status_code == 200
        assert cleared.json()["deleted"] == {"shows": 3, "raw_items": 3}


def test_same_time_unnamed_sessions_round_trip_through_shows_api(tmp_path, monkeypatch):
    """Spec 8：规范化 -> SQLite 入库 -> /api/shows 查询完整保留同时间 100 元和 500 元两场。"""
    from app.models import RawShowItem
    from app.pipeline.normalize import normalize_items

    storage = SqliteStorage(tmp_path / "run", db_path=tmp_path / "same_time.sqlite3")
    raw = RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id="same-time-api",
        title="同时间接口校验",
        venue_name="测试剧场",
        sessions_raw=[
            {
                "name": "同场次",
                "start_time": "2030-03-01 19:30",
                "ticket_tiers": [{"sku_id": "a", "price": 100}],
            },
            {
                "name": "同场次",
                "start_time": "2030-03-01 19:30",
                "ticket_tiers": [{"sku_id": "b", "price": 500}],
            },
        ],
        raw_payload={"detail": {"detail_complete": True}},
    )
    storage.save_checkpoint([raw], normalize_items([raw]))
    storage._conn.close()
    monkeypatch.setattr(shows_router, "_repo", lambda: ShowRepository(storage.db_path))

    with TestClient(app) as client:
        resp = client.get("/api/shows")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 2
        assert sorted(item["price"]["min_price"] for item in body["items"]) == [100.0, 500.0]
