"""P0+P1 回归测试：取消结算、日志翻译、增量跳过、断点续采、待补筛选与防风控节拍。"""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.core.clock import utc_now
from app.core.config import AppConfig, CrawlConfig, resolve_damai_detail_pacing
from app.crawlers.damai.crawler import DamaiCrawler
from app.crawlers.damai.detail import _SubpageRequestPacer, enrich_items_detail
from app.main import app
from app.models import CrawlJob, RawShowItem, SourcePlatform
from app.pipeline.normalize import normalize_items
from app.repositories.show_repo import ShowQuery, ShowRepository
from app.repositories.storage.sqlite_store import SqliteStorage
from app.services import crawl as crawl_service
from app.services import crawl_jobs as cj
from app.services.damai_backfill import (
    filter_incremental_damai_items,
    load_checkpoint_snapshot,
    summarize_pending_damai,
)
from app.utils.task_log_translation import translate_task_log


def _damai_list_raw(
    source_id: str,
    *,
    title: str = "测试演出",
    city: str = "北京",
    showtime: str = "2026.10.01-10.03",
    price_str: str = "180-580",
    status: str = "售票中",
    venue: str = "国家大剧院",
) -> RawShowItem:
    return RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id=source_id,
        url=f"https://detail.damai.cn/item.htm?id={source_id}",
        title=title,
        city=city,
        venue_name=venue,
        price_raw=f"{price_str}元",
        status_raw=status,
        start_time_raw=showtime,
        raw_payload={
            "from_api": True,
            "record": {
                "projectid": source_id,
                "nameNoHtml": title,
                "cityname": city,
                "venue": venue,
                "showtime": showtime,
                "priceStr": price_str,
                "showStatus": status,
            },
        },
        crawled_at=utc_now(),
    )


def _damai_complete_raw(
    source_id: str,
    *,
    title: str = "测试演出",
    city: str = "北京",
    showtime: str = "2026.10.01-10.03",
    price_str: str = "180-580",
    status: str = "售票中",
    venue: str = "国家大剧院",
    enriched_at: datetime | None = None,
    detail_source: str = "damai_pc_subpage",
) -> RawShowItem:
    item = _damai_list_raw(
        source_id,
        title=title,
        city=city,
        showtime=showtime,
        price_str=price_str,
        status=status,
        venue=venue,
    )
    item.price_raw = "180|380|580"
    item.sessions_raw = [
        {
            "id": f"perf-{source_id}",
            "start_time": "2026-10-01 19:30",
            "date_key": "20261001",
            "ticket_tiers": [{"sku_id": "1", "name": "180元", "price": 180.0}],
        }
    ]
    ts = (enriched_at or datetime.now(timezone.utc)).isoformat()
    item.raw_payload["detail"] = {
        "detail_complete": True,
        "detail_source": detail_source,
        "enriched_at": ts,
    }
    return item


# ---------- P0-1: 取消任务保留结果与日志 ----------


@pytest.mark.asyncio
async def test_cancelled_job_records_persisted_result_in_job_manager(monkeypatch, tmp_path):
    config = AppConfig()
    config.storage.backend = "sqlite"
    config.storage.db_path = str(tmp_path / "cancel.sqlite3")
    config.storage.output_dir = str(tmp_path)
    config.storage.run_subdir = False

    listed = [_damai_list_raw("c1", title="取消前项目1"), _damai_list_raw("c2", title="取消前项目2")]
    session = SimpleNamespace(save_platform_cookies=AsyncMock())

    @asynccontextmanager
    async def fake_browser_session(*_args, **_kwargs):
        yield session

    class CancelledCrawler:
        async def crawl(self, *, on_items_discovered, **_kwargs):
            await on_items_discovered(listed)
            raise asyncio.CancelledError()

    monkeypatch.setattr(crawl_service, "browser_session", fake_browser_session)
    monkeypatch.setattr(crawl_service, "get_crawler", lambda *_a, **_kw: CancelledCrawler())

    mgr = cj.CrawlJobManager()
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)
    record = await mgr.submit(job, config=config)
    await asyncio.gather(record._task, return_exceptions=True)

    assert record.state is cj.JobState.CANCELLED
    assert record.result is not None
    assert record.result.raw_count == 2
    assert record.result.show_count == 2
    assert record.result.db_rows_after == 2
    assert any("已保留落库数据" in row["text"] for row in record.logs)


# ---------- P0-2: 日志翻译回归 ----------


@pytest.mark.parametrize(
    ("raw", "expected_fragment"),
    [
        (
            "source damai list checkpoint persisted projects=22 pending_rows=22",
            "大麦网列表已落库保存：项目 22 个（写入待补详情 22 条）",
        ),
        (
            "damai crawl city=北京 category='话剧歌剧' subcategory='话剧' keyword='' pages=10",
            "分类 话剧歌剧/话剧",
        ),
        (
            "damai detail incremental skip total=202 skipped=180 fetch=22 ttl_hours=24",
            "跳过库内近期完整项目 180 个，本次需补全详情 22 个",
        ),
        (
            "damai detail batch capped queued=120 limit=50 deferred=70",
            "本批处理 50 个，其余 70 个已保留断点",
        ),
        (
            "damai detail stage cooldown wait=8.0s items=22",
            "缓冲等待 8.0 秒后开始补全 22 个项目详情",
        ),
        (
            "damai detail batch rest requests=25 wait=30.5s",
            "已连续请求 25 次，暂停 30.5 秒",
        ),
        (
            "damai detail enrich done success=15 pending=7 with_sessions=15",
            "成功 15 个，待续补 7 个，含场次 15 个",
        ),
        (
            "damai backfill start pending=80 checkpoint=50 batch_limit=50",
            "开始大麦网详情断点续采：待补全 80 个项目",
        ),
        (
            "crawl cancelled persisted raw=202 shows=202",
            "原始 202 条，入库 202 条",
        ),
    ],
)
def test_p0_p1_task_logs_translate_accurately(raw, expected_fragment):
    translated = translate_task_log(raw)
    assert expected_fragment in translated
    assert "正在处理任务" not in translated


# ---------- P0-3: 增量详情跳过 ----------


def test_filter_incremental_skips_only_fresh_unchanged_complete_items(tmp_path):
    db_path = tmp_path / "inc.sqlite3"
    storage = SqliteStorage(tmp_path, db_path=db_path)
    now = datetime.now(timezone.utc)

    fresh_same = _damai_complete_raw("same", enriched_at=now - timedelta(hours=2))
    stale = _damai_complete_raw("stale", enriched_at=now - timedelta(hours=30))
    changed = _damai_complete_raw("changed", price_str="180-580", enriched_at=now - timedelta(hours=1))
    incomplete = _damai_list_raw("incomplete")

    storage.save_raw([fresh_same, stale, changed, incomplete])

    incoming = [
        _damai_list_raw("same"),
        _damai_list_raw("stale"),
        _damai_list_raw("changed", price_str="280-880"),
        _damai_list_raw("incomplete"),
        _damai_list_raw("brand-new"),
    ]

    to_fetch, skipped = filter_incremental_damai_items(
        incoming,
        db_path,
        fresh_hours=24.0,
        now=now,
    )

    assert set(skipped.keys()) == {"same"}
    assert len(skipped["same"].sessions_raw) == 1
    assert [i.source_id for i in to_fetch] == ["stale", "changed", "incomplete", "brand-new"]


@pytest.mark.asyncio
async def test_damai_crawler_incremental_and_batch_limit_and_stage_cooldown(monkeypatch, tmp_path):
    import app.crawlers.damai.crawler as crawler_module

    db_path = tmp_path / "crawler.sqlite3"
    storage = SqliteStorage(tmp_path, db_path=db_path)
    storage.save_raw([_damai_complete_raw("old-fresh")])

    cfg = AppConfig()
    cfg.storage.backend = "sqlite"
    cfg.storage.db_path = str(db_path)
    cfg.crawl.request_delay_seconds = 1.0
    cfg.crawl.detail_delay_seconds = 1.5
    cfg.crawl.detail_stage_cooldown_seconds = 6.0

    @asynccontextmanager
    async def page_context():
        yield object()

    session = SimpleNamespace(page=page_context)
    crawler = DamaiCrawler(session, cfg)  # type: ignore[arg-type]

    discovered = [
        _damai_list_raw("old-fresh"),
        _damai_list_raw("new-1"),
        _damai_list_raw("new-2"),
        _damai_list_raw("new-3"),
    ]
    crawler._crawl_city_keyword = AsyncMock(return_value=discovered)  # type: ignore[method-assign]
    crawler._delay = AsyncMock()  # type: ignore[method-assign]

    checkpoint_file = tmp_path / "damai_detail_checkpoint.json"
    monkeypatch.setattr(crawler_module.paths, "data_dir", lambda: tmp_path)

    sleeps: list[float] = []

    async def fake_sleep(seconds: float):
        sleeps.append(seconds)

    monkeypatch.setattr(crawler_module.asyncio, "sleep", fake_sleep)

    captured_enrich_ids: list[str] = []
    captured_kwargs: dict = {}

    async def fake_enrich(_page, items, **kwargs):
        captured_enrich_ids.extend(item.source_id for item in items)
        captured_kwargs.update(kwargs)
        for item in items:
            item.sessions_raw = [{"id": "s1", "start_time": "2026-10-01 19:30", "date_key": "20261001"}]
        return list(items)

    monkeypatch.setattr(crawler_module, "enrich_items_detail", fake_enrich)

    out = await crawler.crawl(
        cities=["北京"],
        keywords=[],
        max_pages=1,
        incremental_detail=True,
        detail_batch_limit=2,
        pace_profile="gentle",
    )

    # old-fresh 被增量跳过；剩余 3 个受单批上限 2 截断，只抓取 new-1、new-2，new-3 写入断点
    assert captured_enrich_ids == ["new-1", "new-2"]
    assert captured_kwargs["delay_s"] >= 3.5
    assert captured_kwargs["batch_rest_every"] == 20
    assert captured_kwargs["max_requests"] == 50
    assert sleeps == [10.0]  # gentle 档位列表→详情缓冲 10s

    # 返回结果里 old-fresh 保留了库里已有场次，new-1/new-2 有新场次，new-3 保留列表态
    by_id = {item.source_id: item for item in out}
    assert len(by_id["old-fresh"].sessions_raw) == 1
    assert len(by_id["new-1"].sessions_raw) == 1
    assert len(by_id["new-2"].sessions_raw) == 1
    assert by_id["new-3"].sessions_raw == []

    # new-3 已自动写入断点文件，方便用户稍后一键续采
    snap = load_checkpoint_snapshot(checkpoint_file)
    assert [i.source_id for i in snap.items] == ["new-3"]


# ---------- P0-4: 待补详情汇总与断点续采 ----------


def test_summarize_pending_excludes_complete_and_keeps_deferred_count(tmp_path):
    db_path = tmp_path / "pending.sqlite3"
    checkpoint_path = tmp_path / "damai_detail_checkpoint.json"
    storage = SqliteStorage(tmp_path, db_path=db_path)

    storage.save_raw(
        [
            _damai_list_raw("p1", city="北京"),
            _damai_complete_raw("done-pc", city="上海", detail_source="damai_pc_subpage"),
            _damai_complete_raw("done-mobile", city="广州", detail_source="damai_mobile_mtop"),
        ]
    )
    future = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
    checkpoint_path.write_text(
        json.dumps(
            {
                "version": 1,
                "source": "damai",
                "state": "cooling_down",
                "resume_after": future,
                "pending_items": [
                    _damai_list_raw("p1", city="北京").model_dump(mode="json"),
                    _damai_list_raw("done-pc", city="上海").model_dump(mode="json"),
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    summary = summarize_pending_damai(db_path, checkpoint_path)

    assert summary["pending_count"] == 1
    assert summary["checkpoint_count"] == 1
    assert summary["db_pending_count"] == 1
    assert summary["deferred"] is True
    assert summary["resume_after"] == future
    assert summary["cities"] == ["北京"]


@pytest.mark.asyncio
async def test_run_crawl_resume_detail_advances_batches_and_clears_checkpoint(monkeypatch, tmp_path):
    db_path = tmp_path / "resume.sqlite3"
    checkpoint_path = tmp_path / "damai_detail_checkpoint.json"
    storage = SqliteStorage(tmp_path, db_path=db_path)
    pending_items = [
        _damai_list_raw("r1", city="北京"),
        _damai_list_raw("r2", city="北京"),
        _damai_list_raw("r3", city="上海"),
    ]
    storage.save_checkpoint(pending_items, normalize_items(pending_items))

    config = AppConfig()
    config.storage.backend = "sqlite"
    config.storage.db_path = str(db_path)
    config.storage.output_dir = str(tmp_path)
    config.storage.run_subdir = False

    @asynccontextmanager
    async def fake_page():
        yield object()

    session = SimpleNamespace(
        save_platform_cookies=AsyncMock(),
        page=fake_page,
    )

    @asynccontextmanager
    async def fake_browser_session(*_args, **_kwargs):
        yield session

    monkeypatch.setattr(crawl_service, "browser_session", fake_browser_session)
    monkeypatch.setattr(crawl_service, "checkpoint_path_for", lambda: checkpoint_path)

    async def fake_enrich(_page, items, *, on_item, **_kwargs):
        enriched_list = []
        for item in items:
            completed = _damai_complete_raw(item.source_id, city=item.city)
            await on_item(completed)
            enriched_list.append(completed)
        return enriched_list

    monkeypatch.setattr(crawl_service, "enrich_items_detail", fake_enrich)

    # 第一批限 2 个
    job1 = CrawlJob(
        sources=[SourcePlatform.DAMAI],
        cities=[],
        mode="resume_detail",
        detail_batch_limit=2,
        pace_profile="gentle",
    )
    res1 = await crawl_service.run_crawl(job1, config)
    assert res1.errors == []
    assert res1.raw_count == 2
    summary_after_1 = summarize_pending_damai(db_path, checkpoint_path)
    assert summary_after_1["pending_count"] == 1

    # 第二批补完剩余 1 个，断点文件应被清空
    job2 = CrawlJob(
        sources=[SourcePlatform.DAMAI],
        cities=[],
        mode="resume_detail",
        detail_batch_limit=50,
    )
    res2 = await crawl_service.run_crawl(job2, config)
    assert res2.errors == []
    assert res2.raw_count == 1
    assert not checkpoint_path.exists()
    assert summarize_pending_damai(db_path, checkpoint_path)["pending_count"] == 0


def test_pending_and_resume_router_endpoints(monkeypatch, tmp_path):
    db_path = tmp_path / "router_pending.sqlite3"
    checkpoint_path = tmp_path / "damai_detail_checkpoint.json"
    cfg = AppConfig()
    cfg.storage.backend = "sqlite"
    cfg.storage.db_path = str(db_path)

    import app.core.config as cfg_mod
    import app.routers.crawl as crawl_router

    monkeypatch.setattr(cfg_mod, "load_config", lambda *_a, **_kw: cfg)
    monkeypatch.setattr(crawl_router, "checkpoint_path_for", lambda: checkpoint_path)
    cj._manager = None

    with TestClient(app) as client:
        # 空库时返回 0，触发续采返回 400
        r0 = client.get("/api/crawl/pending")
        assert r0.status_code == 200
        assert r0.json()["damai"]["pending_count"] == 0

        r_empty = client.post("/api/crawl/resume-pending", json={"batch_limit": 30})
        assert r_empty.status_code == 400

        # 写入 1 条待补详情
        storage = SqliteStorage(tmp_path, db_path=db_path)
        item = _damai_list_raw("rp-1", city="北京")
        storage.save_checkpoint([item], normalize_items([item]))

        r1 = client.get("/api/crawl/pending")
        assert r1.status_code == 200
        assert r1.json()["damai"]["pending_count"] == 1

        # 冷却期内触发续采返回 409
        future = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
        checkpoint_path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "source": "damai",
                    "state": "cooling_down",
                    "resume_after": future,
                    "pending_items": [item.model_dump(mode="json")],
                }
            ),
            encoding="utf-8",
        )
        r_cool = client.post("/api/crawl/resume-pending", json={"batch_limit": 30})
        assert r_cool.status_code == 409


# ---------- P0-5: 台账 detail_pending 筛选 ----------


def test_show_repo_filters_by_detail_pending(tmp_path):
    db_path = tmp_path / "shows_pending.sqlite3"
    storage = SqliteStorage(tmp_path, db_path=db_path)
    pending_raw = _damai_list_raw("only-list", title="仅列表项目")
    complete_raw = _damai_complete_raw("full-detail", title="完整详情项目")
    storage.save_checkpoint(
        [pending_raw, complete_raw],
        normalize_items([pending_raw, complete_raw]),
    )

    repo = ShowRepository(db_path)
    pending_rows = repo.list_shows(ShowQuery(detail_pending=True))
    complete_rows = repo.list_shows(ShowQuery(detail_pending=False))
    all_rows = repo.list_shows(ShowQuery())

    assert [r["source_id"] for r in pending_rows] == ["only-list"]
    assert [r["source_id"] for r in complete_rows] == ["full-detail"]
    assert len(all_rows) == 2


# ---------- P1: 防风控节拍与取消保存断点 ----------


def test_resolve_damai_detail_pacing_profiles():
    from app.core.config import resolve_damai_batch_policy

    cfg = CrawlConfig()
    safe = resolve_damai_batch_policy(cfg, "safe")
    assert safe.delay_s >= 5.5
    assert safe.stage_cooldown_s >= 15.0
    assert safe.list_delay_s >= 3.0
    assert safe.rest_every == 15
    assert safe.rest_min_s >= 60.0 and safe.rest_max_s >= 90.0
    assert safe.max_requests == 45
    assert safe.punish_max_cooldowns == 0

    gentle = resolve_damai_detail_pacing(cfg, "gentle")
    assert gentle[0] >= 3.5
    assert gentle[1] >= 10.0
    assert gentle[2] == 20
    assert gentle[3] >= 35.0 and gentle[4] >= 55.0

    standard = resolve_damai_detail_pacing(cfg, "standard")
    assert standard[0] >= 2.0
    assert standard[1] >= 5.0
    assert standard[2] == 30

    zero_cfg = CrawlConfig(detail_delay_seconds=0)
    assert resolve_damai_detail_pacing(zero_cfg, "") == (0.0, 0.0, 0, 0.0, 0.0)


def test_summarize_bixi_payload_extracts_non_sensitive_markers():
    from app.crawlers.damai.detail import summarize_bixi_payload

    html = (
        "<html><head><title>访问受限</title></head>"
        "<script>window._config_ = {action: 'deny', rgv587_flag: 'sm', "
        "x5secdata: 'SECRET_TOKEN_SHOULD_NOT_LEAK'};</script>"
        "<script src='https://bixi.alicdn.com/punish/index.js'></script></html>"
    )
    summary = summarize_bixi_payload(html, "https://detail.damai.cn/subpage")
    assert "action=deny" in summary
    assert "bixi_punish" in summary
    assert "title=访问受限" in summary
    assert "SECRET_TOKEN" not in summary


@pytest.mark.asyncio
async def test_enrich_items_detail_pauses_cleanly_at_request_budget(monkeypatch, tmp_path):
    import app.crawlers.damai.detail as detail_mod

    checkpoint_path = tmp_path / "damai_detail_checkpoint.json"
    items = [
        _damai_list_raw("r1"),
        _damai_list_raw("r2"),
        _damai_list_raw("r3"),
        _damai_list_raw("r4"),
    ]
    persisted: list[str] = []

    async def fake_enrich_one(_page, item, *, pacer=None, **_kwargs):
        # 模拟每个项目发出 3 次 subpage 请求（逐场精确不半截截断）
        for _ in range(3):
            await pacer.wait_turn()
        return _damai_complete_raw(item.source_id)

    monkeypatch.setattr(detail_mod, "enrich_item_detail", fake_enrich_one)

    out = await enrich_items_detail(
        object(),
        items,
        delay_s=0,
        max_requests=5,
        checkpoint_path=checkpoint_path,
        on_item=lambda it: persisted.append(it.source_id),
    )

    # 第 1 项 3 次请求 (<5)，第 2 项补完后累计 6 次 (>=5)，在项目间优雅停批！
    assert [i.source_id for i in out] == ["r1", "r2"]
    assert persisted == ["r1", "r2"]

    snap = load_checkpoint_snapshot(checkpoint_path)
    assert snap.state == "batch_paused"
    assert snap.deferred is False
    assert [i.source_id for i in snap.items] == ["r3", "r4"]


def test_task_log_translation_for_request_budget_and_bixi_summary():
    from app.utils.task_log_translation import translate_task_log

    budget_msg = translate_task_log(
        "damai detail request budget reached completed=8 requests=46/45 remaining=291"
    )
    assert "安全请求配额" in budget_msg
    assert "已完成 8 个项目" in budget_msg
    assert "46/45" in budget_msg
    assert "剩余 291 个" in budget_msg

    bixi_msg = translate_task_log(
        "subpage bixi punish item=1098407656450 dataType=2 dataId=292529231 "
        "status=200 content_type=text/html chars=2929 summary=action=deny,bixi_punish"
    )
    assert "action=deny,bixi_punish" in bixi_msg
    assert "1098407656450" in bixi_msg


@pytest.mark.asyncio
async def test_subpage_pacer_triggers_periodic_batch_rest(monkeypatch):
    import app.crawlers.damai.detail as detail_mod

    sleeps: list[float] = []

    async def fake_sleep(seconds: float):
        sleeps.append(seconds)

    monkeypatch.setattr(detail_mod.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(detail_mod.random, "uniform", lambda low, _high: low)

    pacer = _SubpageRequestPacer(0.0, rest_every=2, rest_min_s=20.0, rest_max_s=30.0)
    for _ in range(5):
        await pacer.wait_turn()

    # 第 2 次后（第 3 次前）和第 4 次后（第 5 次前）各休眠一次
    assert sleeps == [20.0, 20.0]


@pytest.mark.asyncio
async def test_enrich_items_detail_saves_checkpoint_on_cancel(monkeypatch, tmp_path):
    import app.crawlers.damai.detail as detail_mod

    checkpoint_path = tmp_path / "damai_detail_checkpoint.json"
    items = [_damai_list_raw("k1"), _damai_list_raw("k2"), _damai_list_raw("k3")]

    calls = 0

    async def fake_enrich_one(_page, item, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise asyncio.CancelledError()
        return _damai_complete_raw(item.source_id)

    monkeypatch.setattr(detail_mod, "enrich_item_detail", fake_enrich_one)

    with pytest.raises(asyncio.CancelledError):
        await enrich_items_detail(
            object(),
            items,
            delay_s=0,
            checkpoint_path=checkpoint_path,
        )

    snap = load_checkpoint_snapshot(checkpoint_path)
    assert snap.state == "cancelled"
    assert [i.source_id for i in snap.items] == ["k2", "k3"]
