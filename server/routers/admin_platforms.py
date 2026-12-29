"""后台票务平台主数据管理路由。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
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

router = APIRouter(prefix="/api/admin/platforms", tags=["admin-platforms"])


class PlatformUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    baseUrl: str | None = Field(default=None, max_length=255)
    enabled: bool | None = None
    sortOrder: int | None = None


@router.get("")
def list_platforms(
    _principal: AdminPrincipal = Depends(require_permission("ticket:platform:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return vben_ok(meta_service.list_platforms_summary(db))


@router.put("/{platform_id}")
def update_platform(
    platform_id: int,
    body: PlatformUpdateRequest,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("ticket:platform:edit")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    platform = meta_service.update_platform(
        db,
        platform_id,
        name=body.name,
        base_url=body.baseUrl,
        enabled=body.enabled,
        sort_order=body.sortOrder,
    )
    record_audit(
        db,
        principal,
        action="ticket.platform.update",
        target_type="platform",
        target_id=platform["code"],
        detail={
            "name": platform["name"],
            "enabled": platform["enabled"],
            "sortOrder": platform["sortOrder"],
        },
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(platform, message="平台信息已更新")
