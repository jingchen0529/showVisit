"""不启浏览器：只测各策略的 API 记录解析。"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.async_api import Error as PlaywrightError

from app.browser.captcha.base import CaptchaSolveResult
from app.core.config import AppConfig
from app.crawlers.damai import DamaiCrawler
from app.crawlers.damai.crawler import _SearchAjaxError
from app.crawlers.maoyan import MaoyanCrawler


class _DummySession:
    pass


def _api_response(
    body: str,
    *,
    status: int = 200,
    headers: dict[str, str] | None = None,
    url: str = "https://search.damai.cn/searchajax.html",
):
    return SimpleNamespace(
        ok=200 <= status < 300,
        status=status,
        headers=headers or {"content-type": "application/json"},
        url=url,
        text=AsyncMock(return_value=body),
        dispose=AsyncMock(),
    )


def _page_with_api(*responses):
    request_get = AsyncMock(side_effect=list(responses))
    return SimpleNamespace(
        url="https://search.damai.cn/search.htm",
        context=SimpleNamespace(request=SimpleNamespace(get=request_get)),
        evaluate=AsyncMock(
            side_effect=RuntimeError("page execution context unavailable")
        ),
        wait_for_timeout=AsyncMock(),
    )


def test_damai_record_to_raw():
    c = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    rec = {
        "projectid": "999",
        "nameNoHtml": "某音乐节",
        "venue": "上海 | 世博公园",
        "priceStr": "199-999",
        "showtime": "2026.09.01",
        "cityname": "上海",
        "categoryName": "音乐节",
        "verticalPic": "https://example.com/a.jpg",
    }
    item = c._record_to_raw(rec, city="上海", from_api=True)
    assert item is not None
    assert item.source_id == "999"
    assert item.title == "某音乐节"
    assert item.city == "上海"
    assert "detail.damai.cn" in item.url


def test_damai_skips_merchandise_mixed_into_performance_results():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    item = crawler._record_to_raw(
        {
            "projectid": "1065385649255",
            "nameNoHtml": "薛之谦-万兽之王巡回演唱会-官方荧光棒",
            "categoryid": 51,
            "categoryname": "其他",
            "venue": "演出场馆地址待定",
        },
        city="北京",
        from_api=True,
    )

    assert item is None


def test_damai_keeps_non_merchandise_other_category():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    item = crawler._record_to_raw(
        {
            "projectid": "other-event",
            "nameNoHtml": "城市文化特别活动",
            "categoryid": 51,
            "categoryname": "其他",
        },
        city="北京",
        from_api=True,
    )

    assert item is not None


def test_maoyan_record_to_raw():
    c = MaoyanCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    rec = {
        "performanceId": 888,
        "performanceName": "话剧·雷雨",
        "shopName": "天桥艺术中心",
        "cityName": "北京",
        "minPrice": 180,
        "maxPrice": 680,
        "showTime": "2026-10-01 19:30",
        "saleStatus": "在售",
    }
    item = c._record_to_raw(rec, city="北京", from_api=True)
    assert item is not None
    assert item.source_id == "888"
    assert item.title == "话剧·雷雨"
    assert "180" in item.price_raw


@pytest.mark.parametrize(
    ("category", "category_id"),
    [
        ("", 0),
        ("演唱会", 1),
        ("话剧音乐剧", 4),
        ("音乐节", 10),
        ("戏曲艺术", 3),
        ("沉浸剧场", 14),
        ("Livehouse", 17),
        ("其他", 8),
    ],
)
def test_maoyan_category_is_added_to_api_path(category, category_id):
    crawler = MaoyanCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    url = crawler._build_api_url(city_id=1, page_no=2, category=category)

    assert f"/performances/{category_id};st=0;p=2;" in url
    assert "cityId=1" in url


def test_maoyan_rejects_unknown_category():
    crawler = MaoyanCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="unknown maoyan category"):
        crawler._build_api_url(city_id=1, page_no=1, category="不存在")


def test_maoyan_reads_category_from_live_response_field():
    crawler = MaoyanCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    item = crawler._record_to_raw(
        {"performanceId": 1, "name": "某演出", "cornerDisplayName": "沉浸剧场"},
        city="北京",
        from_api=True,
    )

    assert item is not None
    assert item.category == "沉浸剧场"


def test_damai_extract_records_nested():
    c = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    data = {
        "pageData": {
            "resultData": {
                "projectInfo": [
                    {"projectid": "1", "name": "A"},
                    {"projectid": "2", "name": "B"},
                ]
            }
        }
    }
    recs = c._extract_records(data)
    assert len(recs) == 2


def test_damai_category_is_added_to_search_urls():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    search_query = parse_qs(
        urlparse(crawler._build_search_url("北京", "", 2, "话剧歌剧")).query,
        keep_blank_values=True,
    )
    ajax_query = parse_qs(
        urlparse(crawler._build_ajax_url("北京", "", 2, "话剧歌剧")).query,
        keep_blank_values=True,
    )

    assert search_query["ctl"] == ["话剧歌剧"]
    assert ajax_query["ctl"] == ["话剧歌剧"]
    assert search_query["currPage"] == ["2"]
    assert ajax_query["currPage"] == ["2"]


def test_damai_empty_category_keeps_all_categories():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    query = parse_qs(
        urlparse(crawler._build_ajax_url("上海", "", 1)).query,
        keep_blank_values=True,
    )

    assert query["ctl"] == [""]


def test_each_platform_has_own_captcha_solver():
    c1 = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    c2 = MaoyanCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    assert c1.captcha.platform == "damai"
    assert c2.captcha.platform == "maoyan"
    assert type(c1.captcha) is not type(c2.captcha)


@pytest.mark.asyncio
async def test_damai_block_without_punish_runs_one_solver_batch():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler.goto = AsyncMock(return_value=None)  # type: ignore[method-assign]
    crawler._fetch_search_ajax = AsyncMock(  # type: ignore[method-assign]
        return_value={"ret": ["FAIL_SYS_USER_VALIDATE"], "data": {}}
    )
    crawler.captcha.ensure_cleared = AsyncMock(
        return_value=CaptchaSolveResult(ok=False, method="fruit", message="rejected")
    )
    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm",
        wait_for_timeout=AsyncMock(),
    )

    with pytest.raises(RuntimeError, match="captcha solver failed.*page=1"):
        await crawler._crawl_city_keyword(page, "上海", "", 1)

    assert crawler.goto.await_count == 1
    # 无 punish 时走 _maybe_solve_captcha → ensure_cleared
    assert crawler.captcha.ensure_cleared.await_count == 1


@pytest.mark.asyncio
async def test_damai_maybe_solve_passes_early_payload_hint():
    """风控求解必须把预挂监听截到的双图传给 ensure_cleared。"""
    from app.crawlers.damai.fruit_slider import CaptchaPayload

    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    hint = CaptchaPayload(
        encrypt_token="tok",
        image_data=b"\xff\xd8\xff" + b"\x00" * 200,
        ques=b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,
    )
    crawler._early_payloads = [hint]
    crawler.captcha.ensure_cleared = AsyncMock(
        return_value=CaptchaSolveResult(ok=True, method="fruit_slider:provider", message="ok")
    )
    page = SimpleNamespace(wait_for_timeout=AsyncMock())

    ok = await crawler._maybe_solve_captcha(page)  # type: ignore[arg-type]
    assert ok is True
    crawler.captcha.ensure_cleared.assert_awaited_once()
    kwargs = crawler.captcha.ensure_cleared.await_args.kwargs
    assert kwargs.get("payload_hint") is hint


@pytest.mark.asyncio
async def test_damai_goto_payload_interrupts_domcontentloaded_wait():
    """题面先到时不得继续卡在导航 load-state promise。"""
    from app.crawlers.damai.fruit_slider import CaptchaPayload

    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    hint = CaptchaPayload(
        encrypt_token="tok",
        image_data=b"\xff\xd8\xff" + b"\x00" * 200,
        ques=b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,
    )
    crawler._early_payloads = []
    crawler._early_payload_ready = asyncio.Event()
    load_started = asyncio.Event()

    async def wait_for_load_state(_state):
        load_started.set()
        await asyncio.Future()

    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm",
        goto=AsyncMock(return_value=object()),
        wait_for_load_state=AsyncMock(side_effect=wait_for_load_state),
    )
    crawler.captcha.ensure_cleared = AsyncMock(
        return_value=CaptchaSolveResult(
            ok=True,
            method="fruit_slider:provider",
            message="ok",
        )
    )

    async def publish_payload():
        await load_started.wait()
        crawler._early_payloads.append(hint)
        crawler._early_payload_ready.set()

    publisher = asyncio.create_task(publish_payload())
    await asyncio.wait_for(
        crawler.goto(page, "https://search.damai.cn/search.htm"),
        timeout=1.0,
    )
    await publisher

    assert page.goto.await_args.kwargs["wait_until"] == "commit"
    page.wait_for_load_state.assert_awaited_once_with("domcontentloaded")
    crawler.captcha.ensure_cleared.assert_awaited_once_with(page, payload_hint=hint)
    assert crawler._early_payloads == []
    assert not crawler._early_payload_ready.is_set()


@pytest.mark.asyncio
async def test_damai_goto_payload_interrupts_stuck_commit_wait():
    """即使 Playwright 的 commit promise 异常悬挂，已到达题面也必须接管。"""
    from app.crawlers.damai.fruit_slider import CaptchaPayload

    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler._early_payloads = []
    crawler._early_payload_ready = asyncio.Event()
    commit_started = asyncio.Event()
    hint = CaptchaPayload(
        encrypt_token="tok",
        image_data=b"\xff\xd8\xff" + b"\x00" * 200,
        ques=b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,
    )

    async def stuck_goto(*_args, **_kwargs):
        commit_started.set()
        await asyncio.Future()

    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm",
        goto=AsyncMock(side_effect=stuck_goto),
        wait_for_load_state=AsyncMock(
            side_effect=AssertionError("payload must win before load-state wait")
        ),
    )
    crawler.captcha.ensure_cleared = AsyncMock(
        return_value=CaptchaSolveResult(
            ok=True,
            method="fruit_slider:provider",
            message="ok",
        )
    )

    async def publish_payload():
        await commit_started.wait()
        crawler._early_payloads.append(hint)
        crawler._early_payload_ready.set()

    publisher = asyncio.create_task(publish_payload())
    await asyncio.wait_for(
        crawler.goto(page, "https://search.damai.cn/search.htm"),
        timeout=1.0,
    )
    await publisher

    crawler.captcha.ensure_cleared.assert_awaited_once_with(page, payload_hint=hint)
    page.wait_for_load_state.assert_not_awaited()


@pytest.mark.asyncio
async def test_damai_page_fetch_payload_interrupts_stuck_evaluate():
    """风控销毁执行上下文时，Python 侧题面事件必须抢占卡死的 evaluate。"""
    from app.crawlers.damai.fruit_slider import CaptchaPayload

    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler._early_payloads = []
    crawler._early_payload_ready = asyncio.Event()
    evaluate_started = asyncio.Event()

    async def stuck_evaluate(*_args):
        evaluate_started.set()
        await asyncio.Future()

    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm",
        evaluate=AsyncMock(side_effect=stuck_evaluate),
    )

    async def publish_payload():
        await evaluate_started.wait()
        crawler._early_payloads.append(
            CaptchaPayload(encrypt_token="tok", image_data=b"image", ques=b"ques")
        )
        crawler._early_payload_ready.set()

    publisher = asyncio.create_task(publish_payload())
    result = await asyncio.wait_for(
        crawler._fetch_search_ajax_in_page(
            page,
            url="https://search.damai.cn/searchajax.html",
            timeout_ms=12_000,
        ),
        timeout=1.0,
    )
    await publisher

    assert result == {"ret": ["FAIL_SYS_USER_VALIDATE"], "data": {}}


@pytest.mark.asyncio
async def test_damai_page_fetch_has_python_side_hard_timeout():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    async def stuck_evaluate(*_args):
        await asyncio.Future()

    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm",
        evaluate=AsyncMock(side_effect=stuck_evaluate),
    )

    with pytest.raises(_SearchAjaxError, match="hard timeout"):
        await asyncio.wait_for(
            crawler._fetch_search_ajax_in_page(
                page,
                url="https://search.damai.cn/searchajax.html",
                timeout_ms=20,
            ),
            timeout=1.0,
        )


@pytest.mark.asyncio
async def test_damai_search_navigation_error_does_not_blindly_retry_usable_page():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler.goto = AsyncMock(side_effect=PlaywrightError("navigation promise stalled"))  # type: ignore[method-assign]
    crawler._fetch_search_ajax = AsyncMock(
        return_value={
            "pageData": {
                "totalPage": 1,
                "resultData": [
                    {"projectid": "bounded", "nameNoHtml": "有界恢复项目"}
                ],
            }
        }
    )
    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm",
        wait_for_timeout=AsyncMock(),
    )

    items = await crawler._crawl_city_keyword(page, "北京", "", 1)

    assert [item.source_id for item in items] == ["bounded"]
    crawler.goto.assert_awaited_once()


@pytest.mark.asyncio
async def test_damai_punish_navigation_does_not_solve_twice():
    cfg = AppConfig()
    cfg.crawl.search_captcha_retries = 1
    crawler = DamaiCrawler(_DummySession(), cfg)  # type: ignore[arg-type]
    crawler.goto = AsyncMock(return_value=None)  # type: ignore[method-assign]
    crawler._fetch_search_ajax = AsyncMock(  # type: ignore[method-assign]
        return_value={"ret": ["FAIL_SYS_USER_VALIDATE"], "data": {"url": "https://x/punish"}}
    )
    crawler._maybe_solve_captcha = AsyncMock(  # type: ignore[method-assign]
        side_effect=AssertionError("goto already owns captcha solving")
    )
    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm",
        wait_for_timeout=AsyncMock(),
    )

    with pytest.raises(RuntimeError, match="captcha retries exhausted.*page=1"):
        await crawler._crawl_city_keyword(page, "上海", "", 1)

    assert crawler.goto.await_count == 2
    assert crawler._maybe_solve_captcha.await_count == 0


@pytest.mark.asyncio
async def test_damai_search_recovery_rejects_a_second_cross_domain_redirect():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler.goto = AsyncMock(return_value=None)  # type: ignore[method-assign]
    page = SimpleNamespace(
        url="https://login.taobao.com/member/login.jhtml",
        wait_for_timeout=AsyncMock(),
    )

    with pytest.raises(RuntimeError, match="unexpected destination after search recovery"):
        await crawler._return_to_search(
            page,
            "https://search.damai.cn/search.htm?cty=北京",
        )


@pytest.mark.asyncio
async def test_damai_cross_domain_punish_recovers_to_search_and_replays_current_page():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    page = SimpleNamespace(
        url="https://search.damai.cn/search.htm",
        wait_for_timeout=AsyncMock(),
    )

    async def fake_goto(_page, url, **_kwargs):
        if "punish" in url:
            page.url = "https://login.taobao.com/member/login.jhtml"
            raise RuntimeError("unexpected_page")
        page.url = "https://search.damai.cn/search.htm"

    crawler.goto = AsyncMock(side_effect=fake_goto)  # type: ignore[method-assign]
    crawler._fetch_search_ajax = AsyncMock(  # type: ignore[method-assign]
        side_effect=[
            {
                "ret": ["FAIL_SYS_USER_VALIDATE"],
                "data": {"url": "https://risk.damai.cn/punish?x=1"},
            },
            {
                "pageData": {
                    "totalPage": 1,
                    "resultData": [
                        {"projectid": "recovered", "nameNoHtml": "恢复后的项目"}
                    ],
                }
            },
        ]
    )

    items = await crawler._crawl_city_keyword(page, "北京", "", 1)

    assert [item.source_id for item in items] == ["recovered"]
    assert crawler.goto.await_count == 3
    assert page.url.startswith("https://search.damai.cn/")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("response_or_error", "message"),
    [
        (RuntimeError("network down"), "context request failed.*network down"),
        (_api_response("bad gateway", status=502), "http status=502"),
    ],
)
async def test_damai_searchajax_failure_without_captcha_raises(response_or_error, message):
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler.goto = AsyncMock(return_value=None)  # type: ignore[method-assign]
    crawler.captcha.detect = AsyncMock(return_value=None)  # type: ignore[method-assign]
    crawler.captcha.ensure_cleared = AsyncMock(  # type: ignore[method-assign]
        side_effect=AssertionError("ordinary API failures must not enter captcha solving")
    )
    page = _page_with_api(response_or_error)

    with pytest.raises(RuntimeError, match=rf"searchajax failed.*page=1.*{message}"):
        await crawler._crawl_city_keyword(page, "上海", "", 1)

    assert crawler.captcha.detect.await_count == 1
    assert crawler.captcha.ensure_cleared.await_count == 0


@pytest.mark.asyncio
async def test_damai_later_searchajax_failure_does_not_return_partial_results():
    cfg = AppConfig()
    cfg.crawl.request_delay_seconds = 0
    crawler = DamaiCrawler(_DummySession(), cfg)  # type: ignore[arg-type]
    crawler.goto = AsyncMock(return_value=None)  # type: ignore[method-assign]
    crawler.captcha.detect = AsyncMock(return_value=None)  # type: ignore[method-assign]
    first_page = {
        "pageData": {
            "totalPage": 3,
            "resultData": [
                {
                    "projectid": "999",
                    "nameNoHtml": "第一页项目",
                    "cityname": "上海",
                }
            ],
        }
    }
    page = _page_with_api(
        _api_response(json.dumps(first_page, ensure_ascii=False)),
        RuntimeError("request timed out after 12000ms"),
    )

    with pytest.raises(RuntimeError, match="searchajax failed.*page=2"):
        await crawler._crawl_city_keyword(page, "上海", "", 3)

    assert page.context.request.get.await_count == 2
    assert page.evaluate.await_count == 2


@pytest.mark.asyncio
async def test_damai_fetch_helper_raises_typed_error_for_non_json_payload():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    response = _api_response("null", headers={"content-type": "text/plain"})
    page = _page_with_api(response)

    with pytest.raises(_SearchAjaxError, match="non-json response status=200"):
        await crawler._fetch_search_ajax(page, city="上海", keyword="", page_no=1)

    response.dispose.assert_awaited_once()


@pytest.mark.asyncio
async def test_damai_searchajax_prefers_page_fetch():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    payload = {
        "pageData": {
            "totalPage": 5,
            "resultData": [{"projectid": "page-5", "nameNoHtml": "赵雷演唱会"}],
        }
    }
    page = SimpleNamespace(
        evaluate=AsyncMock(
            return_value={
                "status": 200,
                "ok": True,
                "url": "https://search.damai.cn/searchajax.html",
                "parsed": True,
                "json": payload,
                "body": "",
                "contentType": "application/json",
            }
        ),
        context=SimpleNamespace(
            request=SimpleNamespace(
                get=AsyncMock(side_effect=AssertionError("fallback must stay unused"))
            )
        ),
    )

    out = await crawler._fetch_search_ajax(
        page, city="北京", keyword="", page_no=5, category="演唱会"
    )

    assert out == payload
    assert page.evaluate.await_count == 1
    assert page.context.request.get.await_count == 0
    args = page.evaluate.await_args.args[1]
    assert "currPage=5" in args["url"]
    assert "%E5%8C%97%E4%BA%AC" in args["url"]
    assert "%E6%BC%94%E5%94%B1%E4%BC%9A" in args["url"]


@pytest.mark.asyncio
async def test_damai_captcha_payload_is_consumed_once():
    from app.crawlers.damai.fruit_slider import CaptchaPayload

    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    hint = CaptchaPayload(
        encrypt_token="tok",
        image_data=b"\xff\xd8\xff" + b"\x00" * 200,
        ques=b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,
    )
    crawler._early_payloads = [hint]
    crawler.captcha.ensure_cleared = AsyncMock(
        return_value=CaptchaSolveResult(
            ok=True,
            method="fruit_slider:provider",
            message="ok",
        )
    )
    page = SimpleNamespace(wait_for_timeout=AsyncMock())

    assert await crawler._maybe_solve_captcha(page) is True  # type: ignore[arg-type]
    assert await crawler._maybe_solve_captcha(page) is True  # type: ignore[arg-type]

    calls = crawler.captcha.ensure_cleared.await_args_list
    assert calls[0].kwargs["payload_hint"] is hint
    assert calls[1].kwargs["payload_hint"] is None


@pytest.mark.asyncio
async def test_damai_searchajax_falls_back_when_page_execution_context_is_unavailable():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler.goto = AsyncMock(return_value=None)  # type: ignore[method-assign]
    payload = {
        "pageData": {
            "totalPage": 1,
            "resultData": [{"projectid": "nav-1", "nameNoHtml": "导航后恢复"}],
        }
    }
    response = _api_response(json.dumps(payload, ensure_ascii=False))
    page = _page_with_api(response)

    items = await crawler._crawl_city_keyword(page, "北京", "", 1)

    assert [item.source_id for item in items] == ["nav-1"]
    assert page.evaluate.await_count == 1
    response.dispose.assert_awaited_once()
    request_kwargs = page.context.request.get.await_args.kwargs
    assert request_kwargs["max_redirects"] == 0
    assert request_kwargs["max_retries"] == 1
    assert request_kwargs["timeout"] == 12000
    assert request_kwargs["headers"]["x-requested-with"] == "XMLHttpRequest"
    assert "HeadlessChrome" not in request_kwargs["headers"]["user-agent"]


@pytest.mark.asyncio
async def test_damai_searchajax_challenge_redirect_uses_existing_solver_flow():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    crawler.goto = AsyncMock(return_value=None)  # type: ignore[method-assign]
    challenge = _api_response(
        "",
        status=302,
        headers={"location": "https://risk.damai.cn/punish?x=1"},
    )
    success_payload = {
        "pageData": {
            "totalPage": 1,
            "resultData": [{"projectid": "after-captcha", "name": "验证后恢复"}],
        }
    }
    success = _api_response(json.dumps(success_payload, ensure_ascii=False))
    page = _page_with_api(challenge, success)

    items = await crawler._crawl_city_keyword(page, "北京", "", 1)

    assert [item.source_id for item in items] == ["after-captcha"]
    assert crawler.goto.await_count == 2
    assert crawler.goto.await_args_list[1].args[1].startswith(
        "https://risk.damai.cn/punish"
    )
    assert page.evaluate.await_count == 2
    challenge.dispose.assert_awaited_once()
    success.dispose.assert_awaited_once()


@pytest.mark.asyncio
async def test_damai_deduplicates_projects_before_detail_fetch(monkeypatch):
    import app.crawlers.damai.crawler as crawler_module

    @asynccontextmanager
    async def page_context():
        yield object()

    session = SimpleNamespace(page=page_context)
    cfg = AppConfig()
    cfg.crawl.request_delay_seconds = 0
    crawler = DamaiCrawler(session, cfg)  # type: ignore[arg-type]
    first = crawler._record_to_raw(
        {"projectid": "same", "name": "重复项目"}, city="上海", from_api=True
    )
    duplicate = crawler._record_to_raw(
        {"projectid": "same", "name": "重复项目"}, city="北京", from_api=True
    )
    assert first is not None and duplicate is not None
    crawler._crawl_city_keyword = AsyncMock(  # type: ignore[method-assign]
        side_effect=[[first], [duplicate]]
    )

    events: list[str] = []

    async def on_items_discovered(items):
        events.append(f"checkpoint:{','.join(item.source_id for item in items)}")

    async def fake_enrich(_page, items, **kwargs):
        events.append("detail")
        assert [item.source_id for item in items] == ["same"]
        assert kwargs["punish_cooldown_min_s"] == 105
        assert kwargs["punish_cooldown_max_s"] == 135
        assert kwargs["punish_max_cooldowns"] == 2
        assert str(kwargs["checkpoint_path"]).endswith(
            "data/damai_detail_checkpoint.json"
        )
        return items

    monkeypatch.setattr(crawler_module, "enrich_items_detail", fake_enrich)

    items = await crawler.crawl(
        cities=["上海", "北京"],
        keywords=[],
        max_pages=1,
        category="音乐会",
        on_items_discovered=on_items_discovered,
    )

    assert [item.source_id for item in items] == ["same"]
    assert events == ["checkpoint:same", "detail"]
    assert [call.args[4] for call in crawler._crawl_city_keyword.await_args_list] == [
        "音乐会",
        "音乐会",
    ]


@pytest.mark.asyncio
async def test_damai_detail_skip_keeps_list_item_in_crawler_result(monkeypatch):
    import app.crawlers.damai.crawler as crawler_module

    @asynccontextmanager
    async def page_context():
        yield object()

    session = SimpleNamespace(page=page_context)
    cfg = AppConfig()
    cfg.crawl.request_delay_seconds = 0
    crawler = DamaiCrawler(session, cfg)  # type: ignore[arg-type]
    first = crawler._record_to_raw(
        {"projectid": "done", "name": "详情成功项目"}, city="北京", from_api=True
    )
    pending = crawler._record_to_raw(
        {"projectid": "pending", "name": "详情待补项目"}, city="北京", from_api=True
    )
    assert first is not None and pending is not None
    crawler._crawl_city_keyword = AsyncMock(  # type: ignore[method-assign]
        return_value=[first, pending]
    )

    async def fake_enrich(_page, items, **_kwargs):
        items[0].sessions_raw = [
            {
                "id": "s1",
                "start_time": "2026-09-01 19:30",
                "date_key": "20260901",
            }
        ]
        return [items[0]]

    monkeypatch.setattr(crawler_module, "enrich_items_detail", fake_enrich)

    items = await crawler.crawl(
        cities=["北京"],
        keywords=[],
        max_pages=1,
        category="演唱会",
    )

    assert [item.source_id for item in items] == ["done", "pending"]
    assert len(items[0].sessions_raw) == 1
    assert items[1].sessions_raw == []


def test_damai_city_matches_normalizes_suffix():
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    assert crawler._city_matches({"cityname": "北京"}, "北京")
    assert crawler._city_matches({"cityName": "北京市"}, "北京")
    assert crawler._city_matches({"city": "上海"}, "上海市")
    assert not crawler._city_matches({"cityname": "长沙"}, "北京")
    assert not crawler._city_matches({"cityName": "桂林市"}, "北京")
    # 记录无城市字段时不拦截（回退到请求城市）
    assert crawler._city_matches({}, "北京")
    assert crawler._city_matches({"venue": "某某场馆"}, "北京")


def test_damai_parse_api_payload_drops_cross_city_records(caplog):
    import logging

    caplog.set_level(logging.INFO, logger="crawler.damai")
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]
    payload = {
        "data": {
            "pageData": {
                "resultData": [
                    {
                        "projectid": "1",
                        "nameNoHtml": "北京本地演出",
                        "cityname": "北京",
                    },
                    {
                        "projectid": "2",
                        "nameNoHtml": "湖南红星相声社 | 沉浸式传统茶馆相声",
                        "cityname": "长沙",
                    },
                    {
                        "projectid": "3",
                        "nameNoHtml": "无城市字段项目",
                    },
                ]
            }
        }
    }
    items = crawler._parse_api_payload(payload, city="北京")

    assert [item.source_id for item in items] == ["1", "3"]
    assert "damai skip cross-city" in caplog.text
    assert "长沙" in caplog.text


def test_damai_theme_category_goes_to_tn_not_ctl():
    """儿童亲子等主题频道必须走 tn 参数（官网首页导航实测，ctl 无效返回空）。"""
    crawler = DamaiCrawler(_DummySession(), AppConfig())  # type: ignore[arg-type]

    assert crawler._category_params("儿童亲子") == ("", "儿童亲子")
    assert crawler._category_params("二次元") == ("", "二次元")
    assert crawler._category_params("话剧歌剧") == ("话剧歌剧", "")
    assert crawler._category_params("") == ("", "")

    search_query = parse_qs(
        urlparse(crawler._build_search_url("北京", "", 2, "儿童亲子")).query,
        keep_blank_values=True,
    )
    ajax_query = parse_qs(
        urlparse(crawler._build_ajax_url("北京", "", 2, "儿童亲子")).query,
        keep_blank_values=True,
    )

    assert search_query["tn"] == ["儿童亲子"]
    assert search_query["ctl"] == [""]
    assert ajax_query["tn"] == ["儿童亲子"]
    assert ajax_query["ctl"] == [""]

    # 类目分类保持原行为：走 ctl，tn 为空
    ajax_cat = parse_qs(
        urlparse(crawler._build_ajax_url("北京", "", 2, "演唱会")).query,
        keep_blank_values=True,
    )
    assert ajax_cat["ctl"] == ["演唱会"]
    assert ajax_cat["tn"] == [""]
