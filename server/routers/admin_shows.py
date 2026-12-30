"""后台云端演出数据管理路由（全局共享库查询、编辑、导出与安全清除）。"""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.repositories.show_repo import ShowQuery
from app.services.migration_records import invalid_count
from app.utils.holiday import holiday_label
from app.utils.showstate import performance_status
from server.deps import (
    AdminPrincipal,
    client_ip_from,
    get_db,
    record_audit,
    require_permission,
    resolve_license_owner_id,
)
from server.models import AdminUser, LicenseKey
from server.responses import vben_ok
from server.services import migration_service, show_service

router = APIRouter(prefix="/api/admin/shows", tags=["admin-shows"])


class ClearPreviewRequest(BaseModel):
    scope: str = Field(default="filtered", pattern="^(all|filtered|selected)$")
    ids: list[str] = Field(default_factory=list)
    owner_user_id: int | None = None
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


class ClearDataRequest(ClearPreviewRequest):
    confirm: bool = False


def _query_from_body(body: ClearPreviewRequest) -> ShowQuery:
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


def _enrich_show(show: dict[str, Any]) -> dict[str, Any]:
    """注入运行时派生字段：节假日 + 演出状态（与桌面端 /api/shows 口径一致）。"""
    start = show.get("start_time")
    show["holiday"] = holiday_label(start)
    show["perf_state"] = performance_status(start, raw_status=show.get("status"))
    return show


@router.get("/stats")
def admin_show_stats(
    owner_user_id: int | None = Query(default=None),
    principal: AdminPrincipal = Depends(require_permission("ticket:show:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    scope_owner = principal.effective_owner_id(owner_user_id)
    return vben_ok(show_service.stats(db, owner_user_id=scope_owner))


@router.get("/facets")
def admin_show_facets(
    owner_user_id: int | None = Query(default=None),
    principal: AdminPrincipal = Depends(require_permission("ticket:show:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    scope_owner = principal.effective_owner_id(owner_user_id)
    return vben_ok(show_service.facets(db, owner_user_id=scope_owner))


@router.get("")
def admin_list_shows(
    owner_user_id: int | None = Query(default=None),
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
    sort_by: str = Query(default="last_confirmed_at"),
    desc: bool = Query(default=True),
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=50, ge=1, le=500),
    principal: AdminPrincipal = Depends(require_permission("ticket:show:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    scope_owner = principal.effective_owner_id(owner_user_id)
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
        limit=pageSize,
        offset=(page - 1) * pageSize,
    )
    total = show_service.count_shows(db, q, owner_user_id=scope_owner)
    channel_total = (
        show_service.count_shows(
            db,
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
            ),
            owner_user_id=scope_owner,
        )
        if dedupe
        else total
    )
    items = [
        _enrich_show(item)
        for item in show_service.list_shows(
            db, q, sort_by=sort_by, descending=desc, owner_user_id=scope_owner
        )
    ]
    return vben_ok(
        {
            "items": items,
            "total": total,
            "channel_total": channel_total,
            "page": page,
            "pageSize": pageSize,
        }
    )


@router.get("/export")
def admin_export_shows(
    format: str = Query(default="xlsx", pattern="^(csv|xlsx|json)$"),
    owner_user_id: int | None = Query(default=None),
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
    principal: AdminPrincipal = Depends(require_permission("ticket:show:export")),
    db: Session = Depends(get_db),
) -> Response:
    scope_owner = principal.effective_owner_id(owner_user_id)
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
    items = show_service.iter_for_export(db, q, ids=ids, owner_user_id=scope_owner)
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


_MAX_SQLITE_UPLOAD_BYTES = 200 * 1024 * 1024  # 200 MB


@router.post("/import-sqlite")
async def admin_import_sqlite(
    request: Request,
    file: UploadFile = File(...),
    license_id: int | None = Form(None, gt=0),
    owner_user_id: int | None = Form(None, gt=0),
    principal: AdminPrincipal = Depends(require_permission("ticket:show:edit")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """后台上传客户授权提供的 daxi.sqlite3 文件并分批导入对应账号空间。"""
    filename = (file.filename or "upload.sqlite3").strip()
    tmp_path: Path | None = None
    try:
        target_owner_id: int | None
        if license_id is not None:
            lic = db.get(LicenseKey, license_id)
            if lic is None:
                raise HTTPException(400, "未找到对应的客户授权编号")
            lic_owner = resolve_license_owner_id(db, lic)
            if not principal.can_view_all_data and lic_owner != principal.user.id:
                raise HTTPException(403, "无权使用其他账号的授权编号导入数据")
            target_owner_id = lic_owner
        else:
            if principal.can_view_all_data:
                if owner_user_id is not None and db.get(AdminUser, owner_user_id) is None:
                    raise HTTPException(400, "指定的归属账号不存在")
                target_owner_id = (
                    owner_user_id if owner_user_id is not None else principal.user.id
                )
            else:
                if owner_user_id is not None and owner_user_id != principal.user.id:
                    raise HTTPException(403, "无权向其他账号导入数据")
                target_owner_id = principal.user.id

        written = 0
        with tempfile.NamedTemporaryFile(
            prefix="daxi_import_", suffix=".sqlite3", delete=False
        ) as tmp:
            tmp_path = Path(tmp.name)
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > _MAX_SQLITE_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail="上传的 SQLite 文件超过 200MB 上限，请改用服务端 CLI `python -m server.migrate_sqlite` 导入",
                    )
                tmp.write(chunk)
        result = migration_service.import_sqlite_file(
            db,
            tmp_path,
            origin="admin",
            owner_user_id=target_owner_id,
            license_id=license_id,
        )
    except sqlite3.DatabaseError as exc:
        raise HTTPException(status_code=400, detail="旧库损坏或表结构不兼容，请检查原文件") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        await file.close()
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)

    record_audit(
        db,
        principal,
        action="ticket.show.import_sqlite",
        target_type="sqlite_import",
        target_id=filename,
        detail={
            **result["summary"],
            "job_id": result["job_id"],
            "license_id": license_id,
            "owner_user_id": target_owner_id,
        },
        ip=client_ip_from(request),
    )
    db.commit()
    invalid = invalid_count(result["summary"])
    status = f"有 {invalid} 条无效记录未导入，请检查原库" if invalid else "导入完成"
    return vben_ok(
        {"filename": filename, **result},
        message=(
            f"{status}。新增演出 {result['summary']['shows_inserted']} 条，"
            f"更新 {result['summary']['shows_updated']} 条，"
            f"跳过重复 {result['summary']['shows_unchanged']} 条，"
            f"保留云端 {result['summary']['shows_protected']} 条。"
            f"另有 {result['summary']['manual_prices']} 条人工改价，待审核 {result['summary']['conflicts']} 条"
        ),
    )


@router.get("/{show_id:path}")
def admin_get_show(
    show_id: str,
    principal: AdminPrincipal = Depends(require_permission("ticket:show:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    scope_owner = principal.effective_owner_id()
    row = show_service.find_show_row(db, show_id, owner_user_id=scope_owner)
    if row is None:
        raise HTTPException(status_code=404, detail="演出记录不存在")
    if scope_owner is not None and row.owner_user_id != scope_owner:
        raise HTTPException(status_code=403, detail="无权查看其他账号的演出记录")
    item = show_service.get_show(db, row.id, owner_user_id=scope_owner)
    if item is None:
        raise HTTPException(status_code=404, detail="演出记录不存在")
    return vben_ok(_enrich_show(item))


@router.patch("/{show_id:path}")
def admin_update_show(
    show_id: str,
    patch: dict[str, Any],
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("ticket:show:edit")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    scope_owner = principal.effective_owner_id()
    row = show_service.find_show_row(db, show_id, owner_user_id=scope_owner)
    if row is None:
        raise HTTPException(status_code=404, detail="演出记录不存在")
    if scope_owner is not None and row.owner_user_id != scope_owner:
        raise HTTPException(status_code=403, detail="无权编辑其他账号的演出记录")
    try:
        updated = show_service.update_show(db, row.id, patch, owner_user_id=scope_owner)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="演出记录不存在")
    record_audit(
        db,
        principal,
        action="ticket.show.update",
        target_type="show",
        target_id=row.id,
        detail={"fields": sorted(patch.keys())},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(_enrich_show(updated), message="演出记录已更新")


@router.post("/clear/preview")
def admin_clear_preview(
    body: ClearPreviewRequest,
    principal: AdminPrincipal = Depends(require_permission("ticket:show:delete")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    scope_owner = principal.effective_owner_id(body.owner_user_id)
    q = _query_from_body(body)
    preview = show_service.preview_clear(
        db, q, scope=body.scope, ids=body.ids, owner_user_id=scope_owner
    )
    return vben_ok({"scope": body.scope, **preview})


@router.post("/clear")
def admin_clear_shows(
    body: ClearDataRequest,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("ticket:show:delete")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not body.confirm:
        raise HTTPException(status_code=400, detail="请确认清除操作（confirm=true）")
    scope_owner = principal.effective_owner_id(body.owner_user_id)
    if body.scope == "all":
        deleted = show_service.clear_all_data(db, owner_user_id=scope_owner)
    elif body.scope == "selected":
        deleted = show_service.delete_shows(
            db, ShowQuery(), ids=body.ids, owner_user_id=scope_owner
        )
    else:
        deleted = show_service.delete_shows(
            db, _query_from_body(body), owner_user_id=scope_owner
        )

    record_audit(
        db,
        principal,
        action="ticket.show.clear",
        target_type="show",
        target_id=body.scope,
        detail={"scope": body.scope, "owner_user_id": scope_owner, "deleted": deleted},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok({"scope": body.scope, "deleted": deleted}, message="数据已清除")
