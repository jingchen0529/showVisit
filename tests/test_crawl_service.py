"""Crawl orchestration must surface crawler failures in its public result."""

from contextlib import asynccontextmanager
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.config import AppConfig
from app.models import CrawlJob, RawShowItem, SourcePlatform
from app.repositories.storage.base import Storage
from app.services import crawl as crawl_service


async def test_scoped_crawl_passes_native_city_names_and_skips_incompatible_sources(monkeypatch, tmp_path):
    config = AppConfig()
    config.storage.backend = "json"
    config.storage.output_dir = str(tmp_path)
    config.storage.run_subdir = False
    job = CrawlJob(
        sources=[SourcePlatform.POLY, SourcePlatform.DAEYES, SourcePlatform.NCPA],
        cities=["上海", "绵阳"],
        city_scopes={SourcePlatform.POLY: ["上海", "绵阳"], SourcePlatform.DAEYES: ["上海"], SourcePlatform.NCPA: []},
        max_pages=1,
    )
    calls = {}

    def get_crawler(source, session, config):
        assert session is None
        assert source is not SourcePlatform.NCPA
        crawler = SimpleNamespace(crawl=AsyncMock(return_value=[]))
        calls[source] = crawler.crawl
        return crawler

    monkeypatch.setattr(crawl_service, "get_crawler", get_crawler)
    result = await crawl_service.run_crawl(job, config)

    assert not result.errors
    assert calls[SourcePlatform.POLY].await_args.kwargs["cities"] == ["上海", "绵阳"]
    assert calls[SourcePlatform.DAEYES].await_args.kwargs["cities"] == ["上海"]
    assert result.by_source == {"poly": 0, "daeyes": 0, "ncpa": 0}


@pytest.mark.asyncio
async def test_run_crawl_records_crawler_error(monkeypatch, tmp_path):
    config = AppConfig()
    config.storage.backend = "json"
    config.storage.output_dir = str(tmp_path)
    config.storage.run_subdir = False
    job = CrawlJob(
        sources=[SourcePlatform.DAMAI],
        cities=["上海"],
        category="演唱会",
        max_pages=1,
    )

    session = SimpleNamespace(save_platform_cookies=AsyncMock())

    @asynccontextmanager
    async def fake_browser_session(*args, **kwargs):
        yield session

    crawler = SimpleNamespace(crawl=AsyncMock(side_effect=RuntimeError("searchajax down")))
    monkeypatch.setattr(crawl_service, "browser_session", fake_browser_session)
    monkeypatch.setattr(crawl_service, "get_crawler", lambda *args, **kwargs: crawler)

    result = await crawl_service.run_crawl(job, config)

    assert result.errors == ["damai: searchajax down"]
    assert result.raw_count == 0
    assert result.show_count == 0
    assert result.by_source == {}
    assert crawler.crawl.await_args.kwargs["category"] == "演唱会"


@pytest.mark.asyncio
async def test_run_crawl_keeps_legacy_crawler_callback_signature(monkeypatch, tmp_path):
    config = AppConfig()
    config.storage.backend = "json"
    config.storage.output_dir = str(tmp_path)
    config.storage.run_subdir = False
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)
    session = SimpleNamespace(save_platform_cookies=AsyncMock())

    @asynccontextmanager
    async def fake_browser_session(*args, **kwargs):
        yield session

    class LegacyCrawler:
        async def crawl(
            self,
            *,
            cities,
            keywords,
            max_pages,
            category,
            on_item,
        ):
            _ = (cities, keywords, max_pages, category, on_item)
            return []

    monkeypatch.setattr(crawl_service, "browser_session", fake_browser_session)
    monkeypatch.setattr(crawl_service, "get_crawler", lambda *args: LegacyCrawler())

    result = await crawl_service.run_crawl(job, config)

    assert result.errors == []


@pytest.mark.asyncio
async def test_run_crawl_showstart_skips_browser_session(monkeypatch, tmp_path):
    config = AppConfig()
    config.storage.backend = "sqlite"
    config.storage.db_path = str(tmp_path / "showstart.sqlite3")
    config.storage.output_dir = str(tmp_path)
    config.storage.run_subdir = False
    job = CrawlJob(sources=[SourcePlatform.SHOWSTART], cities=["北京"], max_pages=1)
    raw = RawShowItem(
        source=SourcePlatform.SHOWSTART,
        source_id="showstart-1",
        title="秀动现场",
        start_time_raw="2026/09/03 20:00",
    )

    class StubCrawler:
        requires_browser = False

        async def crawl(self, **_kwargs):
            return [raw]

    def forbidden_browser_session(*_args, **_kwargs):
        raise AssertionError("showstart must not start Playwright")

    monkeypatch.setattr(crawl_service, "browser_session", forbidden_browser_session)
    monkeypatch.setattr(crawl_service, "get_crawler_class", lambda _src: StubCrawler)
    monkeypatch.setattr(crawl_service, "get_crawler", lambda *_args: StubCrawler())

    result = await crawl_service.run_crawl(job, config)

    assert result.errors == []
    assert result.raw_count == 1
    assert result.by_source == {"showstart": 1}


@pytest.mark.asyncio
async def test_run_crawl_persists_split_rows_before_crawler_finishes(monkeypatch, tmp_path):
    config = AppConfig()
    config.storage.backend = "sqlite"
    config.storage.db_path = str(tmp_path / "stream.sqlite3")
    config.storage.output_dir = str(tmp_path)
    config.storage.run_subdir = False
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["上海"], max_pages=1)
    raw = RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id="stream-1",
        title="即时拆分",
        category="体育",
        sessions_raw=[
            {"id": "a", "start_time": "2026-08-01 15:00", "date_key": "20260801"},
            {"id": "b", "start_time": "2026-08-01 19:30", "date_key": "20260801"},
        ],
    )
    session = SimpleNamespace(save_platform_cookies=AsyncMock())

    @asynccontextmanager
    async def fake_browser_session(*args, **kwargs):
        yield session

    class StreamingCrawler:
        async def crawl(self, *, on_item, **_kwargs):
            await on_item(raw)
            with sqlite3.connect(config.storage.db_path) as conn:
                assert conn.execute("SELECT COUNT(*) FROM shows").fetchone()[0] == 2
            return [raw]

    monkeypatch.setattr(crawl_service, "browser_session", fake_browser_session)
    monkeypatch.setattr(crawl_service, "get_crawler", lambda *args, **kwargs: StreamingCrawler())

    result = await crawl_service.run_crawl(job, config)

    assert result.raw_count == 1
    assert result.show_count == 2
    assert result.ledger_visible_count == 0
    assert result.ledger_hidden_count == 2
    assert result.ledger_hidden_by_category == {"体育": 2}


@pytest.mark.asyncio
async def test_run_crawl_keeps_discovered_list_checkpoint_when_detail_stops(
    monkeypatch,
    tmp_path,
):
    config = AppConfig()
    config.storage.backend = "sqlite"
    config.storage.db_path = str(tmp_path / "checkpoint.sqlite3")
    config.storage.output_dir = str(tmp_path)
    config.storage.run_subdir = False
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)
    listed = [
        RawShowItem(
            source=SourcePlatform.DAMAI,
            source_id="1007108168970",
            title="待恢复项目",
            price_raw="39-360",
        ),
        RawShowItem(
            source=SourcePlatform.DAMAI,
            source_id="2",
            title="后续待处理项目",
        ),
    ]
    session = SimpleNamespace(save_platform_cookies=AsyncMock())

    @asynccontextmanager
    async def fake_browser_session(*args, **kwargs):
        yield session

    class InterruptedCrawler:
        async def crawl(self, *, on_items_discovered, on_item, **_kwargs):
            await on_items_discovered(listed)
            listed[0].sessions_raw = [
                {
                    "id": "complete-session",
                    "start_time": "2026-08-20 19:30",
                    "date_key": "20260820",
                }
            ]
            await on_item(listed[0])
            raise RuntimeError("PC detail circuit open")

    monkeypatch.setattr(crawl_service, "browser_session", fake_browser_session)
    monkeypatch.setattr(
        crawl_service,
        "get_crawler",
        lambda *args, **kwargs: InterruptedCrawler(),
    )

    result = await crawl_service.run_crawl(job, config)

    assert result.errors == ["damai: PC detail circuit open"]
    assert result.raw_count == 2
    assert result.show_count == 2
    assert result.by_source == {"damai": 2}
    with sqlite3.connect(config.storage.db_path) as conn:
        rows = conn.execute(
            "SELECT source_id, payload FROM raw_items ORDER BY source_id"
        ).fetchall()
        assert [row[0] for row in rows] == ["1007108168970", "2"]
        show_rows = conn.execute(
            "SELECT source_id, payload FROM shows ORDER BY source_id"
        ).fetchall()
        assert [row[0] for row in show_rows] == ["1007108168970", "2"]
        pending = {
            row[0]: bool(__import__("json").loads(row[1])["extras"]["detail_pending"])
            for row in show_rows
        }
        assert pending == {"1007108168970": False, "2": True}


@pytest.mark.asyncio
async def test_json_snapshots_survive_cancellation_during_detail(monkeypatch, tmp_path):
    import asyncio
    import json

    config = AppConfig()
    config.storage.backend = "json"
    config.storage.output_dir = str(tmp_path)
    config.storage.run_subdir = False
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)
    listed = [
        RawShowItem(
            source=SourcePlatform.DAMAI,
            source_id="done",
            title="已完成详情",
        ),
        RawShowItem(
            source=SourcePlatform.DAMAI,
            source_id="pending",
            title="待处理详情",
        ),
    ]
    session = SimpleNamespace(save_platform_cookies=AsyncMock())

    @asynccontextmanager
    async def fake_browser_session(*args, **kwargs):
        yield session

    class CancelledCrawler:
        async def crawl(self, *, on_items_discovered, on_item, **_kwargs):
            await on_items_discovered(listed)
            listed[0].sessions_raw = [
                {
                    "id": "done-session",
                    "start_time": "2026-08-20 19:30",
                    "date_key": "20260820",
                }
            ]
            await on_item(listed[0])
            raise asyncio.CancelledError()

    monkeypatch.setattr(crawl_service, "browser_session", fake_browser_session)
    monkeypatch.setattr(
        crawl_service,
        "get_crawler",
        lambda *args, **kwargs: CancelledCrawler(),
    )

    with pytest.raises(asyncio.CancelledError):
        await crawl_service.run_crawl(job, config)

    raw_payload = json.loads((tmp_path / "raw_items.json").read_text(encoding="utf-8"))
    show_payload = json.loads((tmp_path / "shows.json").read_text(encoding="utf-8"))
    assert {item["source_id"] for item in raw_payload} == {"done", "pending"}
    assert {show["source_id"] for show in show_payload} == {"done", "pending"}
    pending_by_id = {
        show["source_id"]: bool(show["extras"]["detail_pending"])
        for show in show_payload
    }
    assert pending_by_id == {"done": False, "pending": True}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("backend", "detail_raw_ids", "detail_show_ids"),
    [
        ("sqlite", ["done"], ["done"]),
        ("json", ["done", "pending"], ["done", "pending"]),
    ],
)
async def test_run_crawl_uses_checkpoint_for_discovered_detail_and_final_writes(
    monkeypatch,
    tmp_path,
    backend,
    detail_raw_ids,
    detail_show_ids,
):
    config = AppConfig()
    config.storage.backend = backend
    config.storage.output_dir = str(tmp_path)
    config.storage.run_subdir = False
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)
    listed = [
        RawShowItem(
            source=SourcePlatform.DAMAI,
            source_id="done",
            title="待补详情",
        ),
        RawShowItem(
            source=SourcePlatform.DAMAI,
            source_id="pending",
            title="后续项目",
        ),
    ]

    class RecordingStorage(Storage):
        root = tmp_path

        def __init__(self):
            self.checkpoints: list[tuple[list[str], list[str]]] = []
            self.results = 0

        def save_raw(self, _items):
            raise AssertionError("crawl writes must use save_checkpoint")

        def save_shows(self, _shows):
            raise AssertionError("crawl writes must use save_checkpoint")

        def save_checkpoint(self, raw_items, shows):
            self.checkpoints.append(
                (
                    [item.source_id for item in raw_items],
                    [show.source_id for show in shows],
                )
            )
            return tmp_path / "raw_items.json", tmp_path / "shows.json"

        def save_result(self, _result):
            self.results += 1
            return tmp_path / "result.json"

    class CheckpointCrawler:
        requires_browser = False

        async def crawl(self, *, on_items_discovered, on_item, **_kwargs):
            await on_items_discovered(listed)
            completed = listed[0].model_copy(deep=True)
            completed.sessions_raw = [
                {
                    "id": "done-session",
                    "start_time": "2030-01-01 19:30",
                    "date_key": "20300101",
                }
            ]
            await on_item(completed)
            return [completed, listed[1]]

    storage = RecordingStorage()
    monkeypatch.setattr(crawl_service, "create_storage", lambda _config: storage)
    monkeypatch.setattr(
        crawl_service,
        "get_crawler_class",
        lambda _src: CheckpointCrawler,
    )
    monkeypatch.setattr(crawl_service, "get_crawler", lambda *_args: CheckpointCrawler())

    result = await crawl_service.run_crawl(job, config)

    assert result.errors == []
    assert len(storage.checkpoints) == 3
    assert storage.checkpoints[0] == (
        ["done", "pending"],
        ["done", "pending"],
    )
    assert storage.checkpoints[1] == (detail_raw_ids, detail_show_ids)
    assert storage.checkpoints[2] == (
        ["done", "pending"],
        ["done", "pending"],
    )
    assert storage.results == 1


@pytest.mark.asyncio
async def test_run_crawl_reports_duplicates_and_database_stock(monkeypatch, tmp_path):
    """连采两次同一批数据：第二次全部算与库内重复，库存量不再增长。"""
    config = AppConfig()
    config.storage.backend = "sqlite"
    config.storage.db_path = str(tmp_path / "stock.sqlite3")
    config.storage.output_dir = str(tmp_path)
    config.storage.run_subdir = False
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)
    session = SimpleNamespace(save_platform_cookies=AsyncMock())

    @asynccontextmanager
    async def fake_browser_session(*args, **kwargs):
        yield session

    def _listed() -> list[RawShowItem]:
        return [
            RawShowItem(
                source=SourcePlatform.DAMAI,
                source_id="stock-1",
                title="库存对照 A",
                sessions_raw=[
                    {"id": "s1", "start_time": "2030-01-01 19:30", "date_key": "20300101"},
                    {"id": "s2", "start_time": "2030-01-02 19:30", "date_key": "20300102"},
                ],
            ),
            RawShowItem(
                source=SourcePlatform.DAMAI,
                source_id="stock-2",
                title="库存对照 B",
            ),
        ]

    class StreamingCrawler:
        async def crawl(self, *, on_items_discovered, on_item, **_kwargs):
            items = _listed()
            await on_items_discovered(items)
            for item in items:
                await on_item(item)
            return items

    monkeypatch.setattr(crawl_service, "browser_session", fake_browser_session)
    monkeypatch.setattr(
        crawl_service, "get_crawler", lambda *args, **kwargs: StreamingCrawler()
    )

    first = await crawl_service.run_crawl(job, config)

    assert first.show_count == 3
    # 空库起步：本次全是新增，采集前 0 条
    assert first.duplicate_count == 0
    assert first.db_rows_before == 0
    assert first.db_rows_after == 3
    assert first.db_visible_after == 3

    second = await crawl_service.run_crawl(job, config)

    assert second.show_count == 3
    assert second.duplicate_count == 3
    assert second.db_rows_before == 3
    assert second.db_rows_after == 3


@pytest.mark.asyncio
async def test_run_crawl_leaves_stock_unset_for_json_backend(monkeypatch, tmp_path):
    config = AppConfig()
    config.storage.backend = "json"
    config.storage.output_dir = str(tmp_path)
    config.storage.run_subdir = False
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)
    session = SimpleNamespace(save_platform_cookies=AsyncMock())

    @asynccontextmanager
    async def fake_browser_session(*args, **kwargs):
        yield session

    crawler = SimpleNamespace(crawl=AsyncMock(return_value=[]))
    monkeypatch.setattr(crawl_service, "browser_session", fake_browser_session)
    monkeypatch.setattr(crawl_service, "get_crawler", lambda *args, **kwargs: crawler)

    result = await crawl_service.run_crawl(job, config)

    assert result.duplicate_count is None
    assert result.db_rows_before is None
    assert result.db_rows_after is None


@pytest.mark.asyncio
async def test_run_crawl_honors_config_enrich_detail_false_when_job_unset(monkeypatch, tmp_path):
    """Spec 10：CrawlJob 未显式传 enrich_detail 时遵循 config.crawl.enrich_detail=False。"""
    config = AppConfig()
    config.crawl.enrich_detail = False
    config.storage.backend = "json"
    config.storage.output_dir = str(tmp_path)
    config.storage.run_subdir = False
    job = CrawlJob(sources=[SourcePlatform.DAEYES], cities=["北京"], max_pages=1)
    assert job.enrich_detail is None

    observed_enrich: list[bool] = []

    class StubCrawler:
        requires_browser = False

        def __init__(self, cfg):
            self.cfg = cfg

        async def crawl(self, **_kwargs):
            observed_enrich.append(self.cfg.crawl.enrich_detail)
            return []

    monkeypatch.setattr(crawl_service, "get_crawler_class", lambda _src: StubCrawler)
    monkeypatch.setattr(crawl_service, "get_crawler", lambda _src, _sess, cfg: StubCrawler(cfg))

    result = await crawl_service.run_crawl(job, config)
    assert result.errors == []
    assert observed_enrich == [False]
