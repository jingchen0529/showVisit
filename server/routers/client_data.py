"""桌面端云端数据与城市主数据路由（全部接口受强联网密钥鉴权保护）。"""

from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.models import RawShowItem, Show
from app.repositories.show_repo import ShowQuery
from server.deps import ClientLicenseContext, get_current_client_license, get_db
from server.services import meta_service, migration_jobs, show_service

router = APIRouter(prefix="/api/client", tags=["client-data"])
_client_sync_lock = asyncio.Lock()


class IngestRawRequest(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)


class IngestShowsRequest(BaseModel):
    shows: list[dict[str, Any]] = Field(default_factory=list)


class IngestCheckpointRequest(BaseModel):
    raw_items: list[dict[str, Any]] = Field(default_factory=list)
    shows: list[dict[str, Any]] = Field(default_factory=list)


class IngestRunRequest(BaseModel):
    payload: dict[str, Any] = Field(default_factory=dict)


class IngestMigrationBatchRequest(BaseModel):
    raw_items: list[dict[str, Any]] = Field(default_factory=list)
    shows: list[dict[str, Any]] = Field(default_factory=list)
    crawl_runs: list[dict[str, Any]] = Field(default_factory=list)


class ClientClearPreviewRequest(BaseModel):
    scope: str = Field(default="filtered", pattern="^(all|filtered|selected)$")
    ids: list[str] = Field(default_factory=list)
    source: str | None = None
    city: str | None = None
    category: str | None = None
    status: str | None = None
    perf_state: str | None = None
    keyword: str | None = None
    date: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    confirmed_from: str | None = None
    confirmed_to: str | None = None
    detail_pending: bool | None = None


class ClientClearRequest(ClientClearPreviewRequest):
    confirm: bool = False


def _query_from_body(body: ClientClearPreviewRequest) -> ShowQuery:
    return ShowQuery(
        source=body.source,
        city=body.city,
        category=body.category,
        status=body.status,
        perf_state=body.perf_state,
        keyword=body.keyword,
        date=body.date,
        date_from=body.date_from,
        date_to=body.date_to,
        confirmed_from=body.confirmed_from,
        confirmed_to=body.confirmed_to,
        detail_pending=body.detail_pending,
    )


# ---------------------------------------------------------------------------
# 1. 云端采集数据写入
# ---------------------------------------------------------------------------


@router.post("/ingest/raw")
def client_ingest_raw(
    body: IngestRawRequest,
    ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    items = [RawShowItem.model_validate(x) for x in body.items]
    return show_service.ingest_raw_items(db, items, owner_user_id=ctx.owner_user_id)


@router.post("/ingest/shows")
def client_ingest_shows(
    body: IngestShowsRequest,
    ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    shows = [Show.model_validate(x) for x in body.shows]
    return show_service.ingest_shows(
        db, shows, owner_user_id=ctx.owner_user_id, license_id=ctx.license.id
    )


@router.post("/ingest/checkpoint")
def client_ingest_checkpoint(
    body: IngestCheckpointRequest,
    ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    raw_items = [RawShowItem.model_validate(x) for x in body.raw_items]
    shows = [Show.model_validate(x) for x in body.shows]
    return show_service.ingest_checkpoint(
        db,
        raw_items,
        shows,
        owner_user_id=ctx.owner_user_id,
        license_id=ctx.license.id,
    )


@router.post("/ingest/run")
def client_ingest_run(
    body: IngestRunRequest,
    ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run_id = show_service.record_crawl_run(
        db,
        body.payload,
        owner_user_id=ctx.owner_user_id,
        license_id=ctx.license.id,
        device_fingerprint=ctx.device_fingerprint,
    )
    return {"id": run_id}


@router.post("/ingest/migrate-batch")
def client_ingest_migration_batch(
    body: IngestMigrationBatchRequest,
    ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """桌面端历史 SQLite 分批迁云接口：保留首采/确认时间、防劣化合并与幂等去重。"""
    # v1.0.37 没有任务号，每次请求保留一条独立批次，仍使用同一套审核与回滚。
    batch = body.model_dump()
    return migration_jobs.apply_batch(
        db,
        uuid4().hex,
        1,
        {k: len(v) for k, v in batch.items()},
        batch,
        origin="legacy",
        owner_user_id=ctx.owner_user_id,
        license_id=ctx.license.id,
        device_fingerprint=ctx.device_fingerprint,
    )


# ---------------------------------------------------------------------------
# 2. 云端按账号隔离的演出查询、统计、编辑、导出与安全清除
# ---------------------------------------------------------------------------


@router.get("/shows/stats")
def client_show_stats(
    ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    return show_service.stats(db, owner_user_id=ctx.owner_user_id)


@router.get("/shows/facets")
def client_show_facets(
    ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> dict[str, list[str]]:
    return show_service.facets(db, owner_user_id=ctx.owner_user_id)


@router.get("/shows/export")
def client_export_shows(
    format: str = Query(default="xlsx", pattern="^(csv|xlsx|json)$"),
    source: str | None = Query(default=None),
    city: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    perf_state: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    date: str | None = Query(default=None),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    confirmed_from: str | None = Query(default=None),
    confirmed_to: str | None = Query(default=None),
    detail_pending: bool | None = Query(default=None),
    dedupe: bool = Query(default=True),
    ids: list[str] | None = Query(default=None),
    ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> Response:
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
    )
    items = show_service.iter_for_export(
        db, q, ids=ids, owner_user_id=ctx.owner_user_id
    )
    content, media_type, filename = show_service.render_export(items, format)
    encoded = quote(filename)
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f'attachment; filename="shows.{format}"; filename*=UTF-8\'\'{encoded}'
            )
        },
    )


@router.post("/shows/clear/preview")
def client_clear_preview(
    body: ClientClearPreviewRequest,
    ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    preview = show_service.preview_clear(
        db,
        _query_from_body(body),
        scope=body.scope,
        ids=body.ids,
        owner_user_id=ctx.owner_user_id,
    )
    return {"scope": body.scope, **preview}


@router.post("/shows/clear")
def client_clear_shows(
    body: ClientClearRequest,
    ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not body.confirm:
        raise HTTPException(status_code=400, detail="请确认清除操作（confirm=true）")
    if body.scope == "all":
        deleted = show_service.clear_all_data(db, owner_user_id=ctx.owner_user_id)
    elif body.scope == "selected":
        deleted = show_service.delete_shows(
            db, ShowQuery(), ids=body.ids, owner_user_id=ctx.owner_user_id
        )
    else:
        deleted = show_service.delete_shows(
            db, _query_from_body(body), owner_user_id=ctx.owner_user_id
        )
    return {"scope": body.scope, "deleted": deleted}


@router.get("/shows")
def client_list_shows(
    source: str | None = Query(default=None),
    city: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    perf_state: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    date: str | None = Query(default=None),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    confirmed_from: str | None = Query(default=None),
    confirmed_to: str | None = Query(default=None),
    detail_pending: bool | None = Query(default=None),
    dedupe: bool = Query(default=True),
    sort_by: str = Query(default="start_time"),
    desc: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
    ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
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
    total = show_service.count_shows(db, q, owner_user_id=ctx.owner_user_id)
    items = show_service.list_shows(
        db,
        q,
        sort_by=sort_by,
        descending=desc,
        owner_user_id=ctx.owner_user_id,
        canonical_id=True,
    )
    return {"total": total, "limit": limit, "offset": offset, "items": items}


@router.get("/shows/{show_id:path}")
def client_get_show(
    show_id: str,
    ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    item = show_service.get_show(
        db, show_id, owner_user_id=ctx.owner_user_id, canonical_id=True
    )
    if item is None:
        raise HTTPException(status_code=404, detail="演出记录不存在")
    return item


@router.patch("/shows/{show_id:path}")
def client_update_show(
    show_id: str,
    patch: dict[str, Any],
    ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        updated = show_service.update_show(
            db, show_id, patch, owner_user_id=ctx.owner_user_id, canonical_id=True
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="演出记录不存在")
    return updated


# ---------------------------------------------------------------------------
# 3. 云端城市与平台主数据
# ---------------------------------------------------------------------------


@router.get("/meta")
def client_get_meta(
    platform: str | None = Query(default=None),
    _ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return meta_service.get_desktop_meta(db, platform=platform)


@router.post("/meta/sync/{platform}")
async def client_sync_meta(
    platform: str,
    _ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if _client_sync_lock.locked():
        raise HTTPException(status_code=409, detail="已有同步任务在进行，请稍候")
    async with _client_sync_lock:
        return await meta_service.sync_platform_to_cloud(db, platform)
