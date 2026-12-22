"""演出数据查询与导出路由。

只读本地固定 SQLite 库，供本地前端查询、导出 CSV/Excel。
"""

from __future__ import annotations

import os
import urllib.parse
from datetime import date as Date
from datetime import datetime
from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, ValidationError

from app import BACKEND_BUILD_ID, __version__
from app.core.config import load_config
from app.models import ShowStatus
from app.repositories.remote_show_repo import RemoteShowRepository
from app.repositories.show_repo import ShowQuery, ShowRepository
from app.services.crawl_jobs import get_job_manager
from app.services.export import to_csv, to_xlsx
from app.services.license_client import get_license_client
from app.utils.holiday import holiday_label
from app.utils.showstate import performance_status

router = APIRouter(prefix="/api")


def _enrich(show: dict) -> dict:
    """给一条 Show 注入派生展示字段：节假日 + 演出状态（按时间比较）。

    这两列都依赖运行时上下文（节假日表 / 当前日期），不落库，
    查询时即时计算，保证查询页与导出口径一致。
    """
    start = show.get("start_time")
    show["holiday"] = holiday_label(start)
    show["perf_state"] = performance_status(start, raw_status=show.get("status"))
    return show


def _repo() -> ShowRepository | RemoteShowRepository:
    lic = get_license_client()
    if lic.is_cloud_enabled():
        return RemoteShowRepository()
    cfg = load_config()
    return ShowRepository(cfg.storage.db_path)


@router.get("/health")
def health() -> dict:
    lic = get_license_client()
    cloud_enabled = lic.is_cloud_enabled()
    repo = _repo()
    parent_pid = os.environ.get("DAXI_PARENT_PID", "").strip()
    return {
        "status": "ok",
        "service_id": "com.daxi.backend",
        "api_protocol": 2,
        # 发布流水线会给 Tauri 壳写入 tag 版本，并由壳在启动随包后端时传入。
        # 源码独立运行则回退 Python 包版本，保持开发体验。
        "version": os.environ.get("DAXI_DESKTOP_VERSION") or __version__,
        "backend_version": __version__,
        "backend_build_id": BACKEND_BUILD_ID,
        "pid": os.getpid(),
        "parent_pid": int(parent_pid) if parent_pid.isdigit() else None,
        "instance_id": os.environ.get("DAXI_INSTANCE_ID", ""),
        "storage_mode": "cloud" if cloud_enabled else "local",
        "db": str(repo._db_path),
        "db_exists": True if cloud_enabled else repo.exists(),
    }


@router.get("/stats")
def get_stats() -> dict:
    repo = _repo()
    return repo.stats()


@router.get("/facets")
def facets() -> dict:
    repo = _repo()
    return repo.facets()


@router.get("/cities")
def list_cities() -> list[str]:
    repo = _repo()
    return repo.facets().get("city", [])


@router.get("/shows")
def list_shows(
    source: Optional[str] = None,
    city: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    perf_state: Optional[str] = Query(None, pattern="^(upcoming|ongoing|done|cancelled)$"),
    keyword: Optional[str] = None,
    date: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    date_from: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    date_to: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    confirmed_from: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    confirmed_to: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    detail_pending: Optional[bool] = None,
    dedupe: bool = True,
    sort_by: str = "start_time",
    descending: bool = False,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict:
    repo = _repo()
    if not repo.exists():
        return {
            "total": 0,
            "channel_total": 0,
            "items": [],
            "limit": limit,
            "offset": offset,
        }
    q = ShowQuery(
        source=source,
        city=city,
        category=category,
        status=status,
        perf_state=perf_state,
        keyword=keyword,
        date=date,
        date_from=date_from,
        date_to=date_to,
        confirmed_from=confirmed_from,
        confirmed_to=confirmed_to,
        detail_pending=detail_pending,
        dedupe=dedupe,
        limit=limit,
        offset=offset,
    )
    total = repo.count(q)
    channel_total = (
        repo.count(
            ShowQuery(
                source=source,
                city=city,
                category=category,
                status=status,
                perf_state=perf_state,
                keyword=keyword,
                date=date,
                date_from=date_from,
                date_to=date_to,
                confirmed_from=confirmed_from,
                confirmed_to=confirmed_to,
                detail_pending=detail_pending,
                dedupe=False,
            )
        )
        if dedupe
        else total
    )
    items = [_enrich(s) for s in repo.list_shows(q, sort_by=sort_by, descending=descending)]
    return {
        "total": total,
        "channel_total": channel_total,
        "items": items,
        "limit": limit,
        "offset": offset,
    }


@router.get("/shows/{show_id}")
def get_show(show_id: str) -> dict:
    repo = _repo()
    show = repo.get_show(show_id) if repo.exists() else None
    if show is None:
        raise HTTPException(status_code=404, detail="show not found")
    return _enrich(show)


class VenuePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = None
    city: Optional[str] = None
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None


class PricePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: Optional[str] = None
    min_price: Optional[float] = None
    max_price: Optional[float] = None
    raw: Optional[str] = None


class ShowPatch(BaseModel):
    """允许人工更新的 Show 字段；身份与采集时间字段不在模型中。"""

    model_config = ConfigDict(extra="forbid")

    url: Optional[str] = None
    title: Optional[str] = None
    subtitle: Optional[str] = None
    category: Optional[str] = None
    tags: Optional[list[str]] = None
    artists: Optional[list[str]] = None
    venue: Optional[VenuePatch] = None
    price: Optional[PricePatch] = None
    status: Optional[ShowStatus] = None
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    poster_url: Optional[str] = None
    description: Optional[str] = None
    extras: Optional[dict[str, Any]] = None


@router.post("/shows/{show_id}/update")
def update_show(show_id: str, req: ShowPatch) -> dict:
    repo = _repo()
    patch = req.model_dump(mode="json", exclude_unset=True)
    try:
        updated = repo.update_show(show_id, patch)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="show not found")
    return _enrich(updated)


class ClearRequest(BaseModel):
    """清除数据请求。scope 决定范围，与导出的三态语义对齐：

    - all：整库清空（shows / raw_items / crawl_runs），保留城市预设与设置。
    - selected：只删勾选的 ids（忽略筛选条件）。
    - filtered：删全部匹配筛选条件的记录。
    """

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    scope: Literal["all", "selected", "filtered"] = "all"
    ids: Optional[str] = None
    source: Optional[str] = None
    city: Optional[str] = None
    category: Optional[str] = None
    status: Optional[str] = None
    perf_state: Optional[Literal["upcoming", "ongoing", "done", "cancelled"]] = None
    keyword: Optional[str] = None
    date: Optional[Date] = None
    date_from: Optional[Date] = None
    date_to: Optional[Date] = None
    confirmed_from: Optional[Date] = None
    confirmed_to: Optional[Date] = None
    detail_pending: Optional[bool] = None


def _resolve_filtered_clear_query(req: ClearRequest) -> ShowQuery:
    filter_names = (
        "source", "city", "category", "status", "perf_state", "keyword",
        "date", "date_from", "date_to", "confirmed_from", "confirmed_to",
        "detail_pending",
    )
    filters: dict[str, Any] = {}
    for name in filter_names:
        value = getattr(req, name)
        if value is None:
            continue
        if isinstance(value, bool):
            filters[name] = value
            continue
        normalized = value.strip() if isinstance(value, str) else value.isoformat()
        if normalized:
            filters[name] = normalized
    if filters.get("city", "").lower() in ("all", "全部"):
        filters.pop("city")
    for name in ("city", "keyword"):
        value = filters.get(name)
        if value is not None and not value.replace("%", "").replace("_", ""):
            filters.pop(name)
    if not filters:
        raise HTTPException(
            status_code=400,
            detail="filtered 清除至少需要一个有效筛选条件",
        )
    return ShowQuery(**filters)


@router.post("/data/clear/preview")
def preview_clear_data(req: ClearRequest | None = None) -> dict:
    """预览清除操作的实际影响范围（去重演出场次、渠道记录数与原始记录数）。"""
    req = req or ClearRequest()
    repo = _repo()
    if req.scope == "all":
        counts = repo.preview_clear(ShowQuery(), scope="all")
    elif req.scope == "selected":
        id_list = [i.strip() for i in req.ids.split(",") if i.strip()] if req.ids else None
        if not id_list:
            raise HTTPException(status_code=400, detail="未指定要清除的记录")
        counts = repo.preview_clear(ShowQuery(), scope="selected", ids=id_list)
    else:
        q = _resolve_filtered_clear_query(req)
        counts = repo.preview_clear(q, scope="filtered")
    return {"scope": req.scope, **counts}


@router.post("/data/clear")
def clear_data(req: ClearRequest | None = None) -> dict:
    """按范围清除采集数据。

    保留预设城市与设置，只删采集产物，并回收磁盘空间。
    用 POST 而非 DELETE：本地 CORS 只放开 GET/POST（见 main.py）。
    不传 body 时默认整库清空，兼容旧前端调用。
    """
    req = req or ClearRequest()
    if get_job_manager().has_active_crawl:
        raise HTTPException(status_code=409, detail="采集任务运行中，不能清除数据")

    repo = _repo()
    if req.scope == "all":
        deleted = repo.clear_data()
        return {"success": True, "deleted": deleted}

    if req.scope == "selected":
        id_list = [i.strip() for i in req.ids.split(",") if i.strip()] if req.ids else None
        if not id_list:
            raise HTTPException(status_code=400, detail="未指定要清除的记录")
        deleted = repo.delete_shows(ShowQuery(), ids=id_list)
    else:  # filtered
        q = _resolve_filtered_clear_query(req)
        deleted = repo.delete_shows(q)
    return {"success": True, "deleted": deleted}


@router.get("/export")
def export(
    fmt: str = Query("csv", pattern="^(csv|xlsx)$"),
    source: Optional[str] = None,
    city: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    perf_state: Optional[str] = Query(None, pattern="^(upcoming|ongoing|done|cancelled)$"),
    keyword: Optional[str] = None,
    date: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    date_from: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    date_to: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    confirmed_from: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    confirmed_to: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    detail_pending: Optional[bool] = None,
    ids: Optional[str] = None,
) -> Response:
    repo = _repo()
    if not repo.exists():
        raise HTTPException(status_code=404, detail="数据库不存在，请先运行采集")
    # ids 非空（前端勾选导出）时只导这些行，忽略筛选条件
    id_list = [i for i in ids.split(",") if i] if ids else None
    q = ShowQuery(
        source=source, city=city, category=category, status=status,
        perf_state=perf_state, keyword=keyword, date=date,
        date_from=date_from, date_to=date_to,
        confirmed_from=confirmed_from, confirmed_to=confirmed_to,
        detail_pending=detail_pending,
    )
    shows = repo.iter_for_export(q, ids=id_list)

    if fmt == "csv":
        data = to_csv(shows)
        media = "text/csv; charset=utf-8"
        filename = "shows.csv"
    else:
        data = to_xlsx(shows)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        filename = "shows.xlsx"

    # RFC 5987：文件名支持中文/非 ASCII（这里是固定名，保持一致做法）
    disp = f"attachment; filename*=UTF-8''{urllib.parse.quote(filename)}"
    return Response(content=data, media_type=media, headers={"Content-Disposition": disp})
