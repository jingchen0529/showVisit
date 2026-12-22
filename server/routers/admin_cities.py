"""后台云端城市与平台主数据管理路由。"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from server.deps import (
    AdminPrincipal,
    client_ip_from,
    get_db,
    record_audit,
    require_permission,
)
from server.responses import vben_ok
from server.services import meta_service

router = APIRouter(prefix="/api/admin/cities", tags=["admin-cities"])
_cloud_sync_lock = asyncio.Lock()


class CityCreateRequest(BaseModel):
    platformCode: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=1, max_length=64)
    externalId: str = Field(default="", max_length=64)
    pinyin: str = Field(default="", max_length=128)
    isHot: bool = False
    enabled: bool = True
    sortOrder: int = 999


class CityUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    externalId: str | None = Field(default=None, max_length=64)
    pinyin: str | None = Field(default=None, max_length=128)
    isHot: bool | None = None
    enabled: bool | None = None
    sortOrder: int | None = None


@router.get("/platforms")
def list_platforms(
    _principal: AdminPrincipal = Depends(require_permission("ticket:city:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return vben_ok(meta_service.list_platforms_summary(db))


@router.get("")
def list_cities(
    platform: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    enabled: bool | None = Query(default=None),
    isHot: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=50, ge=1, le=200),
    _principal: AdminPrincipal = Depends(require_permission("ticket:city:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return vben_ok(
        meta_service.list_cities(
            db,
            platform=platform,
            keyword=keyword,
            enabled=enabled,
            is_hot=isHot,
            page=page,
            page_size=pageSize,
        )
    )


@router.post("")
def create_city(
    body: CityCreateRequest,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("ticket:city:edit")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    city = meta_service.create_city(
        db,
        platform_code=body.platformCode,
        name=body.name,
        external_id=body.externalId,
        pinyin=body.pinyin,
        is_hot=body.isHot,
        enabled=body.enabled,
        sort_order=body.sortOrder,
    )
    record_audit(
        db,
        principal,
        action="ticket.city.create",
        target_type="city",
        target_id=str(city["id"]),
        detail={"platform": body.platformCode, "name": body.name},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(city, message="城市已新增")


@router.put("/{city_id}")
def update_city(
    city_id: int,
    body: CityUpdateRequest,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("ticket:city:edit")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    city = meta_service.update_city(
        db,
        city_id,
        name=body.name,
        external_id=body.externalId,
        pinyin=body.pinyin,
        is_hot=body.isHot,
        enabled=body.enabled,
        sort_order=body.sortOrder,
    )
    record_audit(
        db,
        principal,
        action="ticket.city.update",
        target_type="city",
        target_id=str(city_id),
        detail={"name": city["name"], "enabled": city["enabled"]},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(city, message="城市信息已更新")


@router.delete("/{city_id}")
def delete_city(
    city_id: int,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("ticket:city:edit")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    meta_service.delete_city(db, city_id)
    record_audit(
        db,
        principal,
        action="ticket.city.delete",
        target_type="city",
        target_id=str(city_id),
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok({"deleted": True, "id": city_id}, message="城市已删除")


@router.post("/sync/{platform}")
async def sync_platform_cities(
    platform: str,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("ticket:city:sync")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if _cloud_sync_lock.locked():
        raise HTTPException(status_code=409, detail="已有平台同步任务在进行，请稍候")
    async with _cloud_sync_lock:
        try:
            outcome = await meta_service.sync_platform_to_cloud(db, platform)
        except HTTPException:
            raise
        except (TimeoutError, asyncio.TimeoutError) as exc:
            raise HTTPException(status_code=504, detail=f"{platform} 同步超时") from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"{platform} 同步失败: {exc}") from exc
    record_audit(
        db,
        principal,
        action="ticket.city.sync",
        target_type="platform",
        target_id=platform,
        detail=outcome,
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(outcome, message=f"{platform} 城市主数据同步完成")
