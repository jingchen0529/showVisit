"""采集触发与进度查询路由。

只读查询在 shows.py；这里负责"触发一次采集"这一写操作。
采集是长任务（开浏览器、可能人工过验证码），所以：
  POST /api/crawl        提交任务，立即返回 job_id（不阻塞）
  GET  /api/crawl        列出历史任务
  GET  /api/crawl/active 当前正在跑的任务（前端轮询用）
  GET  /api/crawl/{id}   单个任务状态
  POST /api/crawl/{id}/cancel  取消

单客户 + 有头浏览器：同时只允许一个采集任务在跑。
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.crawlers.public_http import city_key
from app.models import CrawlJob, SourcePlatform
from app.repositories.meta_repo import MetaRepository
from app.repositories.remote_meta_repo import RemoteMetaRepository
from app.services.license_client import get_license_client
from app.services.remote_config import sync_remote_captcha_config
from app.services.crawl_jobs import get_job_manager
from app.services.damai_backfill import checkpoint_path_for, summarize_pending_damai

router = APIRouter(prefix="/api/crawl")


class CrawlRequest(BaseModel):
    """前端提交的采集参数。不传的字段回退配置文件默认值。"""

    sources: list[str] = Field(default_factory=lambda: ["damai", "maoyan", "showstart"])
    cities: Optional[list[str]] = None
    scope_to_platform_cities: bool = False
    keywords: Optional[list[str]] = None
    # 单平台分类；大麦对应 ctl，猫眼对应 categoryId，秀动对应 showStyle；空值表示全部分类。
    category: str = Field(default="", max_length=50)
    # 大麦子类（仅单源大麦任务生效）：对应搜索接口 sctl；空值表示全部子类。
    subcategory: str = Field(default="", max_length=50)
    # 秀动专有筛选（仅单源秀动任务生效）：音乐现场 siteId、演出时间 timeRange（YYYY-MM-DD）
    site_id: str = Field(default="", max_length=30)
    time_range: str = Field(default="", max_length=20)
    # 每个城市/关键词最多翻页数。
    # None / 0 = 不限制，跟大麦 totalPage 采完全部；正整数 = 硬上限。
    max_pages: Optional[int] = Field(default=None, ge=0, le=9999)
    # 详情补全（场次/票档/场馆）由后端固定开启，不接受前端控制，故此处无字段。
    # 增量跳过：True 时跳过库内近期已完整且列表摘要未变的大麦项目，显著降低风控概率。
    incremental_detail: bool = True
    # 增量有效期（小时）；None 表示沿用配置文件默认值（默认 24 小时）。
    detail_fresh_hours: Optional[float] = Field(default=None, ge=0.0, le=720.0)
    # 单批最多补全多少个大麦项目详情；0 = 不截断（沿用配置）。
    detail_batch_limit: int = Field(default=0, ge=0, le=5000)
    # 单批大麦详情最大 HTTP 子请求配额；None=跟随节拍档位默认，0=不按请求数截断。
    detail_max_requests: Optional[int] = Field(default=None, ge=0, le=5000)
    # 采集节拍档位：""=沿用配置 | "safe"=超稳慢采防封控 | "gentle"=稳妥 | "standard"=标准均衡
    pace_profile: Literal["", "safe", "gentle", "standard"] = ""
    # 默认有头：大麦几乎必弹验证码，需要弹窗让客户手动拖滑块。
    # 设 false 走无头（仅适合已有 cookie、确信不触发验证码时）。
    headed: bool = True


class ResumePendingRequest(BaseModel):
    """断点续采大麦待补详情请求参数。"""

    batch_limit: int = Field(default=0, ge=0, le=5000)
    max_requests: Optional[int] = Field(default=None, ge=0, le=5000)
    pace_profile: Literal["", "safe", "gentle", "standard"] = "safe"
    headed: bool = True
    ignore_cooldown: bool = False


def _parse_sources(sources: list[str]) -> list[SourcePlatform]:
    from app.core.source_catalog import parse_sources
    try:
        return parse_sources(sources)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"未知数据源: {sources}") from exc


def _category_for_sources(sources: list[SourcePlatform], category: str) -> str:
    """分类体系不跨平台共享，多平台任务强制按全部分类执行。"""
    return category.strip() if len(sources) == 1 else ""


def _subcategory_for_sources(sources: list[SourcePlatform], subcategory: str) -> str:
    """子类目前仅大麦有（sctl）；单源大麦任务才透传，其余一律按全部子类执行。"""
    return (
        subcategory.strip()
        if len(sources) == 1 and sources[0] is SourcePlatform.DAMAI
        else ""
    )


def _platform_city_scopes(
    repo: MetaRepository, sources: list[SourcePlatform], cities: list[str],
) -> dict[SourcePlatform, list[str]]:
    scopes = {}
    for source in sources:
        available = [row["name"] for row in repo.cities(source.value)]
        if any(city.strip().lower() in {"全部", "全国", "all"} for city in cities):
            scopes[source] = available
            continue
        accepted = set(available)
        aliases: dict[str, list[str]] = {}
        for name in available:
            aliases.setdefault(city_key(name), []).append(name)
        matches = []
        for city in cities:
            name = city.strip()
            if name in accepted:
                matches.append(name)
            elif len(candidates := aliases.get(city_key(name), [])) == 1:
                matches.append(candidates[0])
        scopes[source] = list(dict.fromkeys(matches))
    return scopes


@router.post("")
async def start_crawl(req: CrawlRequest) -> dict:
    """提交一次采集任务。已有任务在跑时返回 409。"""
    from app.core.config import load_config

    cfg = load_config()
    if get_license_client().is_cloud_enabled():
        try:
            sync_remote_captcha_config()
            cfg = load_config()
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"后台采集配置同步失败: {exc}") from exc
    sources = _parse_sources(req.sources)
    cities = req.cities if req.cities else list(cfg.crawl.cities)
    city_scopes = None
    if req.scope_to_platform_cities:
        meta_repo = (
            RemoteMetaRepository()
            if get_license_client().is_cloud_enabled()
            else MetaRepository(Path(cfg.storage.db_path))
        )
        city_scopes = _platform_city_scopes(meta_repo, sources, cities)
        if not any(city_scopes.values()):
            raise HTTPException(status_code=400, detail="所选平台没有匹配的城市，请重新选择")
    keywords = req.keywords if req.keywords is not None else list(cfg.crawl.keywords)
    # 多平台任务不共享分类体系；仅单平台任务接受分类筛选。
    category = _category_for_sources(sources, req.category)
    # 前端约定：不传 / null / 0 → 全量（job.max_pages=0）；正整数 → 上限
    # 不再回退配置文件的 max_pages:3，避免「留空却只采 3 页」
    if req.max_pages is None or req.max_pages == 0:
        max_pages = 0
    else:
        max_pages = int(req.max_pages)

    # 覆盖 browser.headless：前端 headed=true → headless=false（弹窗手动拖滑块）
    cfg.browser.headless = not req.headed

    job = CrawlJob(
        sources=sources,
        cities=cities,
        city_scopes=city_scopes,
        keywords=keywords,
        category=category,
        # 子类目前仅大麦有（sctl）；与 site_id/time_range 一样只在单源任务时随 job 传递
        subcategory=_subcategory_for_sources(sources, req.subcategory),
        max_pages=max_pages,
        enrich_detail=True,  # 详情补全固定开启，不由前端控制
        incremental_detail=bool(req.incremental_detail),
        detail_fresh_hours=req.detail_fresh_hours,
        detail_batch_limit=int(req.detail_batch_limit or 0),
        detail_max_requests=req.detail_max_requests,
        pace_profile=req.pace_profile,
        # 秀动专有筛选仅在单源秀动任务时随 job 传递，多平台任务由 crawler 忽略
        site_id=req.site_id.strip() if len(sources) == 1 else "",
        time_range=req.time_range.strip() if len(sources) == 1 else "",
    )

    manager = get_job_manager()
    try:
        record = await manager.submit(job, cfg)
    except RuntimeError as exc:
        # 已有任务在跑
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return record.to_dict()


@router.get("")
def list_crawls() -> dict:
    manager = get_job_manager()
    return {"items": [r.to_dict(include_logs=False) for r in manager.list()]}


@router.get("/active")
def active_crawl() -> dict:
    """当前正在跑的任务；无则 active=null。前端轮询这个刷新进度。"""
    manager = get_job_manager()
    active = manager.active
    return {"active": active.to_dict() if active else None}


@router.get("/pending")
def pending_crawl() -> dict:
    """查询待补全详情的断点与库存概况（目前覆盖大麦网）。"""
    from app.core.config import load_config

    cfg = load_config()
    summary = summarize_pending_damai(
        Path(cfg.storage.db_path),
        checkpoint_path_for(),
    )
    return {"damai": summary}


@router.post("/resume-pending")
async def resume_pending_crawl(req: ResumePendingRequest | None = None) -> dict:
    """一键续跑大麦网待补全详情项目，跳过列表阶段并按节拍逐项落盘。"""
    from app.core.config import load_config

    req = req or ResumePendingRequest()
    cfg = load_config()
    if get_license_client().is_cloud_enabled():
        try:
            sync_remote_captcha_config()
            cfg = load_config()
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"后台采集配置同步失败: {exc}") from exc
    summary = summarize_pending_damai(
        Path(cfg.storage.db_path),
        checkpoint_path_for(),
    )
    if summary["pending_count"] <= 0:
        raise HTTPException(status_code=400, detail="当前没有待补全详情的大麦项目")
    if summary["deferred"] and not req.ignore_cooldown:
        raise HTTPException(
            status_code=409,
            detail="大麦网仍在风控冷却期内，请等待冷却结束后再继续补跑",
        )

    cfg.browser.headless = not req.headed
    job = CrawlJob(
        sources=[SourcePlatform.DAMAI],
        cities=list(summary.get("cities") or []),
        keywords=[],
        max_pages=0,
        enrich_detail=True,
        mode="resume_detail",
        detail_batch_limit=int(req.batch_limit or 0),
        detail_max_requests=req.max_requests,
        pace_profile=req.pace_profile,
        ignore_cooldown=bool(req.ignore_cooldown),
    )

    manager = get_job_manager()
    try:
        record = await manager.submit(job, cfg)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return record.to_dict()


@router.get("/{job_id}")
def get_crawl(job_id: str) -> dict:
    manager = get_job_manager()
    record = manager.get(job_id)
    if record is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return record.to_dict()


@router.post("/{job_id}/cancel")
async def cancel_crawl(job_id: str) -> dict:
    manager = get_job_manager()
    record = manager.get(job_id)
    if record is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    ok = await manager.cancel(job_id)
    return {"cancelled": ok, "job": record.to_dict()}
