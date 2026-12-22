"""命令行入口。"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from app import __version__
from app.core.config import load_config
from app.models import CrawlJob, SourcePlatform
from app.repositories.storage.sqlite_store import migrate_shows_schema
from app.services.crawl import run_crawl
from app.utils.logging import setup_logging

app = typer.Typer(
    name="daxi",
    help="多平台演出数据采集工具",
    add_completion=False,
    no_args_is_help=True,
)
console = Console()


def _parse_sources(sources: str) -> list[SourcePlatform]:
    from app.core.source_catalog import parse_sources
    try:
        return parse_sources(sources.split(","))
    except ValueError as exc:
        raise typer.BadParameter(f"未知数据源: {sources}") from exc


@app.command("version")
def version() -> None:
    """显示版本。"""
    console.print(f"daxi {__version__}")


@app.command("browser-check")
def browser_check(
    headed: bool = typer.Option(True, "--headed/--headless", help="默认有头，验证窗口能弹出"),
    url: str = typer.Option("https://www.baidu.com", "--url", help="打开的测试页"),
    wait: int = typer.Option(4, "--wait", help="停留秒数，便于肉眼确认窗口"),
) -> None:
    """打包验证专用：启动 Chromium 打开一个页面，确认有头窗口能弹出。"""
    import os

    async def _run() -> int:
        from playwright.async_api import async_playwright

        from app.core.paths import setup_browser_env

        # 与生产采集一致：打包后自动指向随包 Chromium
        setup_browser_env()

        console.print(
            f"[bold]browser-check[/bold] headed={headed} "
            f"PLAYWRIGHT_BROWSERS_PATH={os.environ.get('PLAYWRIGHT_BROWSERS_PATH', '(default)')}"
        )
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=not headed,
                args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
            )
            page = await browser.new_page()
            await page.goto(url, wait_until="domcontentloaded")
            title = await page.title()
            console.print(f"[green]OK[/green] launched, title={title!r}")
            await page.wait_for_timeout(wait * 1000)
            await browser.close()
            return 0

    code = asyncio.run(_run())
    raise typer.Exit(code=code)


@app.command("crawl")
def crawl(
    sources: str = typer.Option(
        "all",
        "--sources",
        "-s",
        help="数据源代码或中文名，逗号分隔；all=全部13个平台",
    ),
    city: Optional[list[str]] = typer.Option(
        None,
        "--city",
        "-c",
        help="城市，可重复。不传则用配置文件",
    ),
    keyword: Optional[list[str]] = typer.Option(
        None,
        "--keyword",
        "-k",
        help="搜索关键词，可重复。不传则抓分类/列表",
    ),
    category: str = typer.Option(
        "",
        "--category",
        help="单平台分类（如大麦话剧歌剧、猫眼话剧音乐剧、秀动爵士）；不传则抓全部分类",
    ),
    max_pages: Optional[int] = typer.Option(
        None,
        "--max-pages",
        "-p",
        help="每个城市/关键词最多页数；0=全部（跟列表 totalPage）",
    ),
    config_path: Optional[str] = typer.Option(
        None,
        "--config",
        help="配置文件路径（默认使用用户数据目录中的配置）",
    ),
    headed: bool = typer.Option(
        False,
        "--headed",
        help="有头模式（遇到验证码可手动处理）",
    ),
    headless: bool = typer.Option(
        False,
        "--headless",
        help="强制无头（默认跟配置）",
    ),
    backend: Optional[str] = typer.Option(
        None,
        "--backend",
        help="存储：json 或 sqlite",
    ),
    captcha_provider: Optional[str] = typer.Option(
        None,
        "--captcha-provider",
        help="验证码：local_slider / capsolver / twocaptcha",
    ),
    no_auto_captcha: bool = typer.Option(
        False,
        "--no-auto-captcha",
        help="关闭自动过验证（仅人工）",
    ),
    enrich_detail: Optional[bool] = typer.Option(
        None,
        "--enrich-detail/--no-enrich-detail",
        help="是否补全详情（场次/票档/场馆）；不传则跟随配置文件",
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="调试日志"),
) -> None:
    """执行一次采集，输出统一 Show 数据。"""
    setup_logging(verbose, console)
    cfg = load_config(config_path)

    if headed:
        cfg.browser.headless = False
    elif headless:
        cfg.browser.headless = True

    if backend:
        cfg.storage.backend = backend
    if captcha_provider:
        cfg.captcha.provider = captcha_provider
    if no_auto_captcha:
        cfg.captcha.auto = False

    cities = list(city) if city else list(cfg.crawl.cities)
    keywords = list(keyword) if keyword else list(cfg.crawl.keywords)
    # CLI：显式 --max-pages 优先；0=全量；不传则跟配置文件
    if max_pages is not None:
        pages = max(0, int(max_pages))
    else:
        pages = int(cfg.crawl.max_pages)

    if enrich_detail is not None:
        cfg.crawl.enrich_detail = bool(enrich_detail)

    job = CrawlJob(
        sources=_parse_sources(sources),
        cities=cities,
        keywords=keywords,
        category=category.strip(),
        max_pages=pages,
        enrich_detail=cfg.crawl.enrich_detail,
    )

    pages_label = "全部" if pages <= 0 else str(pages)
    console.print(
        f"[bold]daxi crawl[/bold] sources={[s.value for s in job.sources]} "
        f"cities={job.cities} category={job.category or '全部'} "
        f"keywords={job.keywords or '—'} pages={pages_label} "
        f"headless={cfg.browser.headless}"
    )

    result = asyncio.run(run_crawl(job, cfg))

    table = Table(title="Crawl Result")
    table.add_column("字段")
    table.add_column("值")
    table.add_row("raw_count", str(result.raw_count))
    table.add_row("show_count", str(result.show_count))
    table.add_row("ledger_visible_count", str(result.ledger_visible_count or 0))
    table.add_row("ledger_hidden_count", str(result.ledger_hidden_count or 0))
    table.add_row("ledger_hidden_by_category", str(result.ledger_hidden_by_category))
    table.add_row("by_source", str(result.by_source))
    table.add_row("errors", str(len(result.errors)))
    table.add_row("output", result.output_path)
    console.print(table)

    if result.errors:
        console.print("[yellow]errors:[/yellow]")
        for e in result.errors:
            console.print(f"  - {e}")

    if result.show_count == 0 and result.errors:
        raise typer.Exit(code=1)


@app.command("serve")
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="监听地址；默认仅本机"),
    port: int = typer.Option(8756, "--port", help="端口；默认与前端固定端口一致"),
    reload: bool = typer.Option(False, "--reload", help="改代码自动重启（开发用）"),
    supervised: bool = typer.Option(
        False,
        "--supervised",
        help="由桌面壳监督生命周期（内部选项）",
        hidden=True,
    ),
) -> None:
    """启动本地 API 服务（前端从这里查询/导出数据）。"""
    import uvicorn

    # 服务模式下根日志也要有落盘通道：Windows 打包版控制台不可见，
    # 任务失败的真实堆栈只进 server.log 文件。
    setup_logging(verbose=False, console=console)
    if host not in ("127.0.0.1", "localhost"):
        console.print(
            f"[yellow]注意：host={host} 会对外暴露服务，本地应用建议保持 127.0.0.1[/yellow]"
        )
    console.print(f"[bold]daxi serve[/bold] http://{host}:{port}  (docs: /docs)")

    # ShowRepository 只读连接改不了表：主库迁移必须在起服务前用可写连接做（幂等）。
    cfg = load_config()
    db_path = Path(cfg.storage.db_path)
    if db_path.exists():
        conn = sqlite3.connect(db_path)
        try:
            migrate_shows_schema(conn)
        finally:
            conn.close()

    if supervised and reload:
        raise typer.BadParameter("--supervised 不能与 --reload 同时使用")

    # PyInstaller 冻结后无法用 "app.main:app" 字符串导入（uvicorn 会重新按模块路径
    # import，冻结环境里失效）。此时直接传入 app 对象。reload 依赖字符串路径与子进程，
    # 打包环境用不到，仅开发时走字符串分支。
    # log_config=None：不覆盖我们刚配好的根日志（文件+控制台），uvicorn 日志冒泡到 root。
    if supervised:
        from app.main import app as asgi_app
        from app.utils.process_supervisor import start_parent_pipe_watchdog

        config = uvicorn.Config(asgi_app, host=host, port=port, log_config=None)
        server = uvicorn.Server(config)
        start_parent_pipe_watchdog(server)
        server.run()
    elif getattr(sys, "frozen", False):
        from app.main import app as asgi_app

        uvicorn.run(asgi_app, host=host, port=port, log_config=None)
    else:
        uvicorn.run("app.main:app", host=host, port=port, reload=reload, log_config=None)


@app.command("show-config")
def show_config(
    config_path: Optional[str] = typer.Option(
        None,
        "--config",
        help="配置文件路径（默认使用用户数据目录中的配置）",
    ),
) -> None:
    """打印当前配置。"""
    cfg = load_config(config_path)
    console.print_json(cfg.model_dump_json(indent=2))


@app.command("captcha-test")
def captcha_test(
    source: str = typer.Option("damai", "--source", "-s", help="damai | maoyan"),
    config_path: Optional[str] = typer.Option(
        None,
        "--config",
        help="配置文件路径（默认使用用户数据目录中的配置）",
    ),
    headed: bool = typer.Option(True, "--headed/--headless", help="默认有头，便于观察"),
    verbose: bool = typer.Option(True, "--verbose/--quiet", "-v"),
) -> None:
    """只测验证码自动过验证（打开对应站点搜索页触发风控）。"""
    setup_logging(verbose, console)
    cfg = load_config(config_path)
    cfg.browser.headless = not headed

    async def _run() -> int:
        from app.browser.session import browser_session
        from app.crawlers.registry import get_crawler
        from app.models import SourcePlatform

        source_key = source.strip().lower()
        if source_key in ("damai", "大麦"):
            src = SourcePlatform.DAMAI
        elif source_key in ("maoyan", "猫眼"):
            src = SourcePlatform.MAOYAN
        else:
            raise typer.BadParameter(
                "captcha-test 仅支持 damai|maoyan（showstart 为纯 HTTP 无验证码）"
            )
        platform_captcha = cfg.captcha_for(src.value)
        run_cfg = cfg.model_copy(deep=True)
        run_cfg.captcha = platform_captcha

        url = (
            "https://search.damai.cn/search.htm?ctl=%E6%BC%94%E5%94%B1%E4%BC%9A&cty=%E5%8C%97%E4%BA%AC&order=1"
            if src == SourcePlatform.DAMAI
            else "https://show.maoyan.com/qqw#/list?cityName=%E5%8C%97%E4%BA%AC"
        )

        async with browser_session(run_cfg.browser, run_cfg.captcha, platform=src.value) as session:
            crawler = get_crawler(src, session, run_cfg)
            async with session.page() as page:
                # 仅在显式开启 DAXI_CAPTCHA_PROBE=1 时落盘诊断嗅探，且遵循统一用户数据目录。
                import json as _json
                import os as _os
                import time as _time
                from app.core import paths as _paths

                _sniff_f = None
                _sniff_tasks: set[asyncio.Task[object]] = set()
                if _os.environ.get("DAXI_CAPTCHA_PROBE") == "1":
                    sniff_path = _paths.captcha_probe_dir("bingtop_live") / "sniff.jsonl"
                    sniff_path.parent.mkdir(parents=True, exist_ok=True)
                    _sniff_f = sniff_path.open("a", encoding="utf-8")

                    def _rec(obj: dict) -> None:
                        if _sniff_f is None or _sniff_f.closed:
                            return
                        try:
                            _sniff_f.write(_json.dumps(obj, ensure_ascii=False) + "\n")
                            _sniff_f.flush()
                        except Exception:  # noqa: BLE001
                            pass

                    _NET_MARKERS = (
                        "captcha", "slide", "baxia", "tmd", "punish",
                        "x5sec", "validate", "scratch", "ncc",
                    )

                    async def _on_response(resp) -> None:  # type: ignore[no-untyped-def]
                        try:
                            resp_url = resp.url or ""
                            low = resp_url.lower()
                            ct = (resp.headers or {}).get("content-type", "")
                            hit = any(k in low for k in _NET_MARKERS)
                            entry: dict = {
                                "t": int(_time.time() * 1000),
                                "typ": "resp",
                                "status": resp.status,
                                "ct": ct,
                                "url": resp_url[:400],
                            }
                            if hit or "json" in ct or "javascript" in ct or "text/" in ct:
                                try:
                                    body = await resp.text()
                                    entry["len"] = len(body)
                                    if hit or "imageData" in body or "encryptToken" in body or '"ques"' in body:
                                        entry["head"] = body[:600]
                                    if "newslidecaptcha" in low:
                                        dump = sniff_path.parent / f"newslidecaptcha_full_{entry['t']}.json"
                                        dump.write_text(body, encoding="utf-8", errors="replace")
                                        entry["dumped"] = str(dump.name)
                                except Exception:  # noqa: BLE001
                                    entry["len"] = -1
                            _rec(entry)
                        except Exception:  # noqa: BLE001
                            pass

                    def _schedule_response(resp) -> None:  # type: ignore[no-untyped-def]
                        task = asyncio.create_task(_on_response(resp))
                        _sniff_tasks.add(task)
                        task.add_done_callback(_sniff_tasks.discard)

                    def _on_request(req) -> None:  # type: ignore[no-untyped-def]
                        try:
                            req_url = req.url or ""
                            if any(k in req_url.lower() for k in _NET_MARKERS):
                                _rec({
                                    "t": int(_time.time() * 1000),
                                    "typ": "req",
                                    "method": req.method,
                                    "url": req_url[:400],
                                    "post_head": (req.post_data or "")[:600],
                                })
                        except Exception:  # noqa: BLE001
                            pass

                    def _on_sw(sw) -> None:  # type: ignore[no-untyped-def]
                        _rec({"typ": "serviceworker", "url": (getattr(sw, "url", lambda: "")())[:400]})

                    page.on("request", _on_request)
                    page.on("response", _schedule_response)
                    try:
                        ctx = page.context
                        _rec({"typ": "sw_existing", "n": len(ctx.service_workers)})
                        ctx.on("serviceworker", _on_sw)
                    except Exception:  # noqa: BLE001
                        pass

                try:
                    console.print(f"[bold]captcha-test[/bold] {src.value} → {url}")
                    try:
                        await crawler.goto(page, url, wait_until="domcontentloaded")
                    except Exception as exc:  # noqa: BLE001
                        console.print(f"[yellow]goto/captcha: {exc}[/yellow]")
                    await page.wait_for_timeout(2000)
                    # 再触发一次 ajax 风控（多刷几页提高命中）。
                    # 注意：风控触发常导致页面导航到 punish 页，会让 evaluate 的
                    # 执行上下文被销毁并抛异常——这恰恰说明「已触发」，不能当失败退出。
                    if src == SourcePlatform.DAMAI:
                        for i in range(1, 8):
                            if await crawler.captcha.detect(page) is not None:
                                break
                            try:
                                await page.evaluate(
                                    "(n) => { fetch('/searchajax.html?keyword=a&cty=%E5%8C%97%E4%BA%AC"
                                    "&pageSize=30&currPage=' + n + '&order=1',"
                                    "{credentials:'include'}).catch(()=>{}); }",
                                    i + 10,
                                )
                            except Exception as exc:  # noqa: BLE001
                                # 上下文被导航销毁 = 风控已触发
                                console.print(f"[dim]trigger navigated (likely punish): {exc}[/dim]")
                            await page.wait_for_timeout(1500)

                    # 统一走完整链路：detect → ensure_cleared（会调冰拓拿距离并自动拖滑块）
                    ch = await crawler.captcha.detect(page)
                    if ch is None:
                        console.print("[yellow]未检测到验证码/风控（可能本次未触发）[/yellow]")
                        return 0
                    console.print(f"[bold]detected:[/bold] {ch.kind.value} {ch.reason}")
                    result = await crawler.captcha.ensure_cleared(page)
                    console.print(
                        f"[bold]result:[/bold] ok={result.ok} method={result.method} "
                        f"attempts={result.attempts} msg={result.message}"
                    )
                    return 0 if result.ok else 1
                finally:
                    if _sniff_tasks:
                        await asyncio.gather(*list(_sniff_tasks), return_exceptions=True)
                    if _sniff_f is not None:
                        _sniff_f.close()

    code = asyncio.run(_run())
    raise typer.Exit(code=code)


@app.command("migrate-to-cloud")
def migrate_to_cloud(
    db: Optional[str] = typer.Option(
        None,
        "--db",
        help="本地旧版 SQLite 数据库路径（默认使用用户数据目录下的 daxi.sqlite3）",
    ),
    server_url: Optional[str] = typer.Option(
        None,
        "--server",
        help="中央云端服务地址（例如 http://127.0.0.1:8800；默认读取 DAXI_SERVER_URL 或已激活配置）",
    ),
    license_key: Optional[str] = typer.Option(
        None,
        "--license-key",
        help="桌面端授权密钥（若本机已激活可省略）",
    ),
    batch_size: int = typer.Option(
        100,
        "--batch-size",
        min=10,
        max=400,
        help="每批上传条数（默认 100）",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="仅检查本地 SQLite 数据量，不实际上传",
    ),
) -> None:
    """将本机历史 daxi.sqlite3（shows/raw_items/crawl_runs）分批无损上传至中央云端库。"""
    from app.services.license_client import LicenseLockedError, get_license_client
    from app.services.local_migration import (
        inspect_local_sqlite,
        migrate_local_sqlite_to_cloud,
    )

    db_path = Path(db).expanduser() if db else None
    info = inspect_local_sqlite(db_path)
    if not info["exists"]:
        console.print(f"[red]未找到本地历史数据库:[/red] {info['path']}")
        raise typer.Exit(code=1)

    preview_tbl = Table(title="本机历史 SQLite 数据库概况")
    preview_tbl.add_column("项目")
    preview_tbl.add_column("数值", justify="right")
    preview_tbl.add_row("数据库路径", str(info["path"]))
    preview_tbl.add_row("演出场次 (shows)", str(info["shows"]))
    preview_tbl.add_row("原始详情 (raw_items)", str(info["raw_items"]))
    preview_tbl.add_row("采集记录 (crawl_runs)", str(info["crawl_runs"]))
    console.print(preview_tbl)

    if dry_run:
        console.print("[yellow]Dry-run 模式：未向云端上传数据。[/yellow]")
        return

    lic = get_license_client()
    try:
        if license_key:
            target_server = (server_url or lic.effective_server_url()).strip()
            if not target_server:
                console.print("[red]请通过 --server 或 DAXI_SERVER_URL 指定中央服务器地址[/red]")
                raise typer.Exit(code=1)
            lic.activate(server_url=target_server, license_key=license_key)
        elif server_url and not lic.is_unlocked():
            console.print("[red]本机尚未激活密钥，请同时传入 --license-key[/red]")
            raise typer.Exit(code=1)
        elif not lic.is_unlocked():
            console.print("[red]本机尚未通过云端授权校验，请先在桌面端解锁或传入 --server 与 --license-key[/red]")
            raise typer.Exit(code=1)

        def _on_batch(batch_no: int, totals: dict[str, int]) -> None:
            console.print(
                f"  批次 #{batch_no}: 已处理演出 {totals['shows_received']} "
                f"(新增 {totals['shows_inserted']} / 更新 {totals['shows_updated']} / "
                f"未变 {totals['shows_unchanged']} / 防劣化保留 {totals['shows_protected']}) | "
                f"原始详情 {totals['raw_received']} | 采集记录 {totals['runs_received']}"
            )

        res = migrate_local_sqlite_to_cloud(
            db_path, batch_size=batch_size, on_batch=_on_batch
        )
    except (LicenseLockedError, Exception) as exc:  # noqa: BLE001
        console.print(f"[red]上传失败:[/red] {exc}")
        raise typer.Exit(code=1)

    s = res["summary"]
    console.print(
        f"\n[bold green]上传完成！[/bold green] "
        f"演出 新增 {s['shows_inserted']} / 更新 {s['shows_updated']} / "
        f"未变 {s['shows_unchanged']} / 防劣化保留 {s['shows_protected']}；"
        f"原始详情 写入 {s['raw_written']} / 保留 {s['raw_protected']}；"
        f"采集记录 新增 {s['runs_inserted']} / 跳过重复 {s['runs_skipped']}。"
        f"\n本地旧库文件已原样保留作备份：{info['path']}"
    )


def main() -> None:
    try:
        app()
    except KeyboardInterrupt:
        console.print("\n[yellow]interrupted[/yellow]")
        sys.exit(130)


if __name__ == "__main__":
    main()
