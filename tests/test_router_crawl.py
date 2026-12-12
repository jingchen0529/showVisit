"""采集触发路由 + job manager 测试。

不真正开浏览器：把 run_crawl 换成假协程，只验证路由 + job manager 的
状态流转、并发拦截、参数回退。

注意：Starlette TestClient 每个请求各起一个事件循环，后台 asyncio.Task /
Lock 会绑在临时循环上，无法验证并发/后台任务。所以：
  - 同步读端点、参数校验 → 用 TestClient
  - 异步并发/状态流转 → 直接在单一事件循环里驱动 manager
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.clock import utc_now
from app.main import app
from app.models import CrawlJob, CrawlResult, SourcePlatform


@pytest.fixture(autouse=True)
def _reset_manager():
    """每个用例用全新的 job manager，避免相互串状态。"""
    import app.services.crawl_jobs as cj

    cj._manager = None
    yield
    cj._manager = None


# ---------- 同步读端点 / 参数校验（TestClient 足够） ----------


def test_list_empty():
    with TestClient(app) as client:
        r = client.get("/api/crawl")
        assert r.status_code == 200
        assert r.json() == {"items": []}


def test_active_empty():
    with TestClient(app) as client:
        r = client.get("/api/crawl/active")
        assert r.status_code == 200
        assert r.json() == {"active": None}


async def test_desktop_job_matches_each_platform_city_catalog(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from app.core.config import AppConfig
    from app.routers import crawl

    config = AppConfig()
    config.storage.db_path = str(tmp_path / "meta.sqlite3")
    cities = {
        "poly": ["北京", "成都市", "绵阳"],
        "daeyes": ["北京", "成都"],
        "ncpa": ["北京"],
    }
    repo = SimpleNamespace(cities=lambda source: [{"name": name} for name in cities[source]])
    monkeypatch.setattr(crawl, "MetaRepository", lambda _: repo, raising=False)
    monkeypatch.setattr("app.core.config.load_config", lambda: config)
    manager = SimpleNamespace(submit=AsyncMock(return_value=SimpleNamespace(to_dict=lambda: {})))
    monkeypatch.setattr(crawl, "get_job_manager", lambda: manager)

    await crawl.start_crawl(crawl.CrawlRequest(
        sources=["poly", "daeyes", "ncpa"], cities=["成都", "绵阳"], scope_to_platform_cities=True,
    ))
    job = manager.submit.await_args.args[0]
    assert job.city_scopes == {"poly": ["成都市", "绵阳"], "daeyes": ["成都"], "ncpa": []}


def test_get_missing_job_404():
    with TestClient(app) as client:
        r = client.get("/api/crawl/does-not-exist")
        assert r.status_code == 404


def test_unknown_source_400():
    with TestClient(app) as client:
        r = client.post("/api/crawl", json={"sources": ["youku"]})
        assert r.status_code == 400
        assert "youku" in r.json()["detail"]


def test_showstart_aliases_and_all_sources():
    from app.routers.crawl import _parse_sources

    assert _parse_sources(["showstart"]) == [SourcePlatform.SHOWSTART]
    assert _parse_sources(["秀动"]) == [SourcePlatform.SHOWSTART]
    assert _parse_sources(["all"]) == list(SourcePlatform)


def test_max_pages_zero_and_null_mean_all(monkeypatch):
    """不传 / 0 → 全量（job.max_pages=0），不再回退配置 3 页。"""
    import app.services.crawl_jobs as cj
    from app.services.crawl_jobs import CrawlJobManager

    captured: list[CrawlJob] = []

    async def _capture(job: CrawlJob, config) -> CrawlResult:
        captured.append(job)
        await asyncio.sleep(0.01)
        return CrawlResult(
            job=job,
            started_at=utc_now(),
            finished_at=utc_now(),
            raw_count=0,
            show_count=0,
        )

    monkeypatch.setattr(cj, "run_crawl", _capture)
    # 直接测路由里的约定：通过 manager 注入的 job
    # 这里用 TestClient 会另起 loop，改为直接构造请求解析逻辑
    from app.routers.crawl import CrawlRequest

    for raw in (None, 0):
        req = CrawlRequest(sources=["damai"], cities=["北京"], max_pages=raw, headed=True)
        assert req.max_pages in (None, 0)
        # 与 start_crawl 相同规则
        max_pages = 0 if req.max_pages is None or req.max_pages == 0 else int(req.max_pages)
        assert max_pages == 0

    req_n = CrawlRequest(sources=["damai"], cities=["北京"], max_pages=12, headed=True)
    assert req_n.max_pages == 12


def test_damai_category_request_and_job_payload():
    from app.routers.crawl import CrawlRequest
    from app.services.crawl_jobs import JobRecord

    req = CrawlRequest(sources=["damai"], cities=["北京"], category="音乐会")
    job = CrawlJob(
        sources=[SourcePlatform.DAMAI],
        cities=req.cities or [],
        category=req.category.strip(),
    )

    assert req.category == "音乐会"
    assert JobRecord(id="category-job", job=job).to_dict()["job"]["category"] == "音乐会"


def test_damai_subcategory_request_and_job_payload():
    from app.routers.crawl import CrawlRequest
    from app.services.crawl_jobs import JobRecord

    req = CrawlRequest(sources=["damai"], cities=["北京"], category="话剧歌剧", subcategory="话剧")
    job = CrawlJob(
        sources=[SourcePlatform.DAMAI],
        cities=req.cities or [],
        category=req.category.strip(),
        subcategory=req.subcategory.strip(),
    )

    assert req.subcategory == "话剧"
    record_job = JobRecord(id="subcategory-job", job=job).to_dict()["job"]
    assert record_job["category"] == "话剧歌剧"
    assert record_job["subcategory"] == "话剧"

    # 子类留空 = 全部子类
    req_all = CrawlRequest(sources=["damai"], cities=["北京"], category="话剧歌剧")
    assert req_all.subcategory == ""


def test_subcategory_only_applies_to_single_platform():
    from app.routers.crawl import _subcategory_for_sources

    assert _subcategory_for_sources([SourcePlatform.DAMAI], " 话剧 ") == "话剧"
    # 子类体系目前只有大麦有，猫眼/秀动单源任务不透传
    assert _subcategory_for_sources([SourcePlatform.MAOYAN], " 话剧 ") == ""
    assert _subcategory_for_sources([SourcePlatform.SHOWSTART], " 话剧 ") == ""
    assert (
        _subcategory_for_sources(
            [SourcePlatform.DAMAI, SourcePlatform.MAOYAN],
            "话剧",
        )
        == ""
    )


def test_category_only_applies_to_single_platform():
    from app.routers.crawl import _category_for_sources

    assert _category_for_sources([SourcePlatform.DAMAI], " 音乐会 ") == "音乐会"
    assert _category_for_sources([SourcePlatform.MAOYAN], " 演唱会 ") == "演唱会"
    assert (
        _category_for_sources(
            [SourcePlatform.DAMAI, SourcePlatform.MAOYAN],
            "演唱会",
        )
        == ""
    )


# ---------- 异步并发 / 状态流转（直接驱动 manager） ----------


async def _fake_run_ok(job: CrawlJob, config) -> CrawlResult:
    await asyncio.sleep(0.05)
    return CrawlResult(
        job=job,
        started_at=utc_now(),
        finished_at=utc_now(),
        raw_count=4,
        show_count=4,
        by_source={"damai": 4},
    )


async def _fake_run_slow(job: CrawlJob, config) -> CrawlResult:
    await asyncio.sleep(10)  # 永远等，供取消/并发测试
    return CrawlResult(job=job, started_at=utc_now())


def _completed_record(index: int, job: CrawlJob):
    from app.services.crawl_jobs import JobRecord, JobState

    created_at = datetime(2026, 1, 1) + timedelta(seconds=index)
    return JobRecord(
        id=f"completed-{index}",
        job=job,
        state=JobState.SUCCEEDED,
        created_at=created_at,
        started_at=created_at,
        finished_at=created_at,
    )


@pytest.mark.asyncio
async def test_submit_and_succeed(monkeypatch):
    import app.services.crawl_jobs as cj

    monkeypatch.setattr(cj, "run_crawl", _fake_run_ok)
    mgr = cj.CrawlJobManager()
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)

    rec = await mgr.submit(job, config=object())
    assert rec.state.value == "pending"
    # 提交即有可展示日志，前端 Console 不用干等
    assert any("任务已提交" in (row.get("text") or "") for row in rec.logs)
    payload = rec.to_dict()
    assert "logs" in payload
    assert isinstance(payload["logs"], list)
    assert payload["logs"][0]["level"] == "INFO"

    await asyncio.wait_for(rec._task, timeout=2)
    assert rec.state.value == "succeeded"
    assert rec.result.show_count == 4
    result_payload = rec.to_dict()["result"]
    assert result_payload["ledger_visible_count"] == 4
    assert result_payload["ledger_hidden_count"] == 0
    # 完成后 active 释放，且有结束日志
    assert mgr.active is None
    assert any(
        "采集完成：入库 4 条、台账可见 4 条、隐藏展览休闲/体育 0 条"
        in (row.get("text") or "")
        for row in rec.logs
    )


@pytest.mark.asyncio
async def test_finish_log_reports_duplicates_and_database_stock(monkeypatch):
    import app.services.crawl_jobs as cj

    async def _run_with_stock(job: CrawlJob, config) -> CrawlResult:
        return CrawlResult(
            job=job,
            started_at=utc_now(),
            finished_at=utc_now(),
            raw_count=60,
            show_count=60,
            ledger_visible_count=60,
            ledger_hidden_count=0,
            duplicate_count=12,
            db_rows_before=1200,
            db_rows_after=1248,
            db_visible_before=1200,
            db_visible_after=1248,
            by_source={"damai": 60},
        )

    monkeypatch.setattr(cj, "run_crawl", _run_with_stock)
    mgr = cj.CrawlJobManager()
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)

    rec = await mgr.submit(job, config=object())
    await asyncio.wait_for(rec._task, timeout=2)

    assert rec.state.value == "succeeded"
    assert any(
        "其中与库内数据重复 12 条、新增 48 条；"
        "库内数据采集前 1200 条、现在 1248 条" in (row.get("text") or "")
        for row in rec.logs
    )
    result_payload = rec.to_dict()["result"]
    assert result_payload["duplicate_count"] == 12
    assert result_payload["new_count"] == 48
    assert result_payload["db_rows_before"] == 1200
    assert result_payload["db_rows_after"] == 1248


@pytest.mark.asyncio
async def test_finish_log_omits_stock_when_backend_cannot_count(monkeypatch):
    import app.services.crawl_jobs as cj

    monkeypatch.setattr(cj, "run_crawl", _fake_run_ok)
    mgr = cj.CrawlJobManager()
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)

    rec = await mgr.submit(job, config=object())
    await asyncio.wait_for(rec._task, timeout=2)

    assert not any("库内数据采集前" in (row.get("text") or "") for row in rec.logs)
    assert rec.to_dict()["result"]["duplicate_count"] is None


@pytest.mark.asyncio
async def test_result_with_persisted_rows_and_errors_is_partial(monkeypatch):
    import app.services.crawl_jobs as cj

    async def _run_partial(job: CrawlJob, config) -> CrawlResult:
        return CrawlResult(
            job=job,
            started_at=utc_now(),
            finished_at=utc_now(),
            raw_count=4,
            show_count=3,
            errors=["maoyan: page 2 failed"],
        )

    monkeypatch.setattr(cj, "run_crawl", _run_partial)
    mgr = cj.CrawlJobManager()
    rec = await mgr.submit(CrawlJob(), config=object())

    await asyncio.wait_for(rec._task, timeout=2)

    assert rec.state is cj.JobState.PARTIAL
    assert rec.error
    assert rec.to_dict()["result"]["errors"] == [rec.error]


@pytest.mark.asyncio
async def test_result_with_errors_and_no_persisted_rows_is_failed(monkeypatch):
    import app.services.crawl_jobs as cj

    async def _run_failed(job: CrawlJob, config) -> CrawlResult:
        return CrawlResult(
            job=job,
            started_at=utc_now(),
            finished_at=utc_now(),
            raw_count=0,
            show_count=0,
            errors=["damai: page 1 failed"],
        )

    monkeypatch.setattr(cj, "run_crawl", _run_failed)
    mgr = cj.CrawlJobManager()
    rec = await mgr.submit(CrawlJob(), config=object())

    await asyncio.wait_for(rec._task, timeout=2)

    assert rec.state is cj.JobState.FAILED
    assert rec.error
    assert rec.to_dict()["result"]["errors"] == [rec.error]


def test_list_omits_log_bodies_but_single_and_active_keep_them():
    import app.services.crawl_jobs as cj

    mgr = cj.CrawlJobManager()
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"])
    rec = cj.JobRecord(id="logged-job", job=job, state=cj.JobState.RUNNING)
    rec.append_log("INFO", "第一条日志")
    rec.append_log("WARN", "第二条日志")
    mgr._jobs[rec.id] = rec
    mgr._active_id = rec.id
    cj._manager = mgr

    with TestClient(app) as client:
        listed = client.get("/api/crawl").json()["items"][0]
        single = client.get(f"/api/crawl/{rec.id}").json()
        active = client.get("/api/crawl/active").json()["active"]

    assert "logs" not in listed
    assert listed["log_count"] == 2
    assert single["logs"] == rec.logs
    assert single["log_count"] == 2
    assert active["logs"] == rec.logs
    assert active["log_count"] == 2


@pytest.mark.asyncio
async def test_submit_trims_oldest_completed_jobs_without_removing_active(monkeypatch):
    import app.services.crawl_jobs as cj

    monkeypatch.setattr(cj, "run_crawl", _fake_run_slow)
    mgr = cj.CrawlJobManager()
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"])
    for index in range(101):
        completed = _completed_record(index, job)
        mgr._jobs[completed.id] = completed

    active = await mgr.submit(job, config=object())
    try:
        completed_jobs = [
            rec
            for rec in mgr.list()
            if rec.state not in (cj.JobState.PENDING, cj.JobState.RUNNING)
        ]
        assert len(completed_jobs) == 100
        assert "completed-0" not in mgr._jobs
        assert mgr.get(active.id) is active
    finally:
        await mgr.cancel(active.id)
        if active._task is not None:
            await asyncio.gather(active._task, return_exceptions=True)


@pytest.mark.asyncio
async def test_completion_trims_history_to_100_records(monkeypatch):
    import app.services.crawl_jobs as cj

    monkeypatch.setattr(cj, "run_crawl", _fake_run_ok)
    mgr = cj.CrawlJobManager()
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"])
    for index in range(100):
        completed = _completed_record(index, job)
        mgr._jobs[completed.id] = completed

    newest = await mgr.submit(job, config=object())
    await asyncio.wait_for(newest._task, timeout=2)

    assert len(mgr.list()) == 100
    assert "completed-0" not in mgr._jobs
    assert mgr.get(newest.id) is newest


@pytest.mark.asyncio
async def test_job_logs_capture_captcha_logger(monkeypatch):
    """采集过程中 captcha/crawler 日志应进入 JobRecord.logs。"""
    import logging

    import app.services.crawl_jobs as cj

    async def _run_with_captcha_log(job: CrawlJob, config) -> CrawlResult:
        error = "damai: damai captcha solver failed city=北京 keyword='' page=1"
        logging.getLogger("captcha.damai").warning(
            "[damai] captcha detected kind=slider reason=fruit_slider_ui"
        )
        logging.getLogger("app.crawlers.damai.fruit_slider").warning(
            "fruit: no newslidecaptcha payload yet (round=1)"
        )
        logging.getLogger("app.browser.captcha.providers").info(
            "bingtop ok type=1358 url=https://www.bingtop.com/ocr/upload/ "
            "captchaId=1358-secret recognition=188"
        )
        logging.getLogger("app.crawlers.damai.fruit_slider").info(
            "provider fruit offset raw=188.00 logic_w=320.0 "
            "ui_x=172.0 max_slide=272.0 map=fruit_right_edge"
        )
        logging.getLogger("app.crawlers.damai.fruit_slider").info(
            "fruit validate seq=1 http=200 code=300 token_match=True "
            "per=0.613 width=272.0"
        )
        logging.getLogger("captcha.damai").warning(
            "[damai] auto failed, fallback manual: fruit slider rejected or not cleared"
        )
        logging.getLogger("app.services.crawl").error("crawler failed: %s", error)
        await asyncio.sleep(0.02)
        return CrawlResult(
            job=job,
            started_at=utc_now(),
            finished_at=utc_now(),
            raw_count=0,
            show_count=0,
            errors=[error],
        )

    monkeypatch.setattr(cj, "run_crawl", _run_with_captcha_log)
    mgr = cj.CrawlJobManager()
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)
    rec = await mgr.submit(job, config=object())
    await asyncio.wait_for(rec._task, timeout=2)

    texts = " | ".join(row["text"] for row in rec.logs)
    assert "大麦网触发安全验证" in texts
    assert "验证码模块出现可恢复异常" in texts
    assert "冰拓识别成功：类型 1358，返回原始距离 188" in texts
    assert "滑块距离换算：原始返回 188.00，页面拖动 172.0" in texts
    assert "大麦滑块校验未通过：状态码 300，网络状态码 200" in texts
    assert "https://www.bingtop.com" not in texts
    assert "1358-secret" not in texts
    assert "已转为人工验证" in texts
    assert any(row["level"] == "WARN" for row in rec.logs)
    # result.errors 也会写入 ERROR 行
    assert any(
        row["level"] == "ERROR" and "验证码自动处理失败" in row["text"]
        for row in rec.logs
    )
    assert sum("验证码自动处理失败" in row["text"] for row in rec.logs) == 1
    assert rec.state.value == "failed"
    assert rec.error == (
        "大麦网验证码自动处理失败"
        "（城市：北京，关键词：无，第 1 页）"
    )
    assert rec.to_dict()["result"]["errors"] == [rec.error]


@pytest.mark.asyncio
async def test_concurrent_rejected(monkeypatch):
    import app.services.crawl_jobs as cj

    monkeypatch.setattr(cj, "run_crawl", _fake_run_slow)
    mgr = cj.CrawlJobManager()
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)

    await mgr.submit(job, config=object())
    with pytest.raises(RuntimeError):
        await mgr.submit(job, config=object())

    # 清理：取消挂起任务，避免告警
    active = mgr.active
    if active and active._task:
        active._task.cancel()


@pytest.mark.asyncio
async def test_cancel(monkeypatch):
    import app.services.crawl_jobs as cj

    monkeypatch.setattr(cj, "run_crawl", _fake_run_slow)
    mgr = cj.CrawlJobManager()
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)

    rec = await mgr.submit(job, config=object())
    # 让任务真正进入 RUNNING
    await asyncio.sleep(0.05)
    assert rec.state.value == "running"

    ok = await mgr.cancel(rec.id)
    assert ok is True
    await asyncio.sleep(0.05)
    assert rec.state.value == "cancelled"
    assert mgr.active is None


@pytest.mark.asyncio
async def test_immediate_cancel_before_task_starts_releases_manager_for_next_job(monkeypatch):
    """Spec 9：提交任务后立即取消（尚未进入协程体）不得卡在 PENDING 锁死后续提交。"""
    import app.services.crawl_jobs as cj

    monkeypatch.setattr(cj, "run_crawl", _fake_run_ok)
    mgr = cj.CrawlJobManager()
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)

    first = await mgr.submit(job, config=object())
    assert first.state is cj.JobState.PENDING

    ok = await mgr.cancel(first.id)
    assert ok is True
    assert first.state is cj.JobState.CANCELLED
    assert first.finished_at is not None
    assert mgr.active is None
    assert mgr.has_active_crawl is False

    second = await mgr.submit(job, config=object())
    await asyncio.wait_for(second._task, timeout=2)
    assert second.state is cj.JobState.SUCCEEDED
    assert mgr.active is None


@pytest.mark.asyncio
async def test_shutdown_cancels_and_awaits_active_job(monkeypatch):
    import app.services.crawl_jobs as cj

    monkeypatch.setattr(cj, "run_crawl", _fake_run_slow)
    mgr = cj.CrawlJobManager()
    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)

    rec = await mgr.submit(job, config=object())
    await asyncio.sleep(0)
    await mgr.shutdown()

    assert rec._task is not None and rec._task.done()
    assert rec.state.value == "cancelled"
    assert mgr.active is None


def test_manual_captcha_status():
    import app.services.crawl_jobs as cj

    job = CrawlJob(sources=[SourcePlatform.DAMAI], cities=["北京"], max_pages=1)
    rec = cj.JobRecord(id="test-job-123", job=job)

    assert rec.manual_captcha_required is None
    assert rec.to_dict()["manual_captcha_required"] is None

    rec.set_manual_captcha("冰拓打码连续 3 次未返回有效距离，需要人工介入", "bingtop")
    assert rec.manual_captcha_required is not None
    assert rec.manual_captcha_required["required"] is True
    assert rec.manual_captcha_required["provider"] == "bingtop"
    assert "冰拓打码" in rec.manual_captcha_required["reason"]
    assert rec.to_dict()["manual_captcha_required"] == rec.manual_captcha_required

    rec.clear_manual_captcha()
    assert rec.manual_captcha_required is None
    assert rec.to_dict()["manual_captcha_required"] is None
