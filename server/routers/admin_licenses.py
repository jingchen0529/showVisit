"""后台桌面端密钥管理路由（一机一密永久绑定，严格不提供任何解绑接口）。"""

from __future__ import annotations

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
    require_super_admin,
)
from server.models import LicenseKey
from server.responses import vben_ok
from server.services import license_service

router = APIRouter(prefix="/api/admin/licenses", tags=["admin-licenses"])


class BatchCreateLicensesRequest(BaseModel):
    count: int = Field(default=1, ge=1, le=200)
    label: str = Field(default="", max_length=120)
    remark: str = ""
    expiresAt: str | None = None
    ownerUserId: int | None = Field(default=None, gt=0)


class UpdateLicenseMetaRequest(BaseModel):
    label: str | None = Field(default=None, max_length=120)
    remark: str | None = None
    expiresAt: str | None = None
    ownerUserId: int | None = Field(default=None, gt=0)


class ToggleLicenseStatusRequest(BaseModel):
    enabled: bool
    reason: str = ""


class RevokeLicenseRequest(BaseModel):
    reason: str = ""


def _ensure_license_access(
    db: Session, principal: AdminPrincipal, license_id: int
) -> LicenseKey:
    lic = db.get(LicenseKey, license_id)
    if lic is None:
        raise HTTPException(status_code=404, detail="密钥不存在")
    if not principal.can_view_all_data and lic.owner_user_id != principal.user.id:
        raise HTTPException(status_code=403, detail="无权操作其他账号的授权密钥")
    return lic


@router.get("")
def list_licenses(
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    ownerUserId: int | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=20, ge=1, le=200),
    principal: AdminPrincipal = Depends(require_permission("license:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    scope_owner = principal.effective_owner_id(ownerUserId)
    return vben_ok(
        license_service.list_licenses(
            db,
            keyword=keyword,
            status=status,
            owner_user_id=scope_owner,
            page=page,
            page_size=pageSize,
        )
    )


@router.post("/batch")
def batch_create_licenses(
    body: BatchCreateLicensesRequest,
    request: Request,
    principal: AdminPrincipal = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if principal.can_view_all_data:
        target_owner_id = (
            body.ownerUserId if body.ownerUserId is not None else principal.user.id
        )
    else:
        if body.ownerUserId is not None and body.ownerUserId != principal.user.id:
            raise HTTPException(status_code=403, detail="普通账号只能为自己签发授权密钥")
        target_owner_id = principal.user.id

    quota_before = license_service.get_license_quota(db, target_owner_id)
    try:
        created = license_service.batch_create_licenses(
            db,
            count=body.count,
            label=body.label,
            remark=body.remark,
            expires_at=body.expiresAt,
            created_by=principal.user.id,
            owner_user_id=target_owner_id,
        )
    except HTTPException as exc:
        record_audit(
            db,
            principal,
            action="license.batch_create_rejected",
            target_type="license_key",
            target_id="",
            detail={
                "count": body.count,
                "label": body.label,
                "ownerUserId": target_owner_id,
                "statusCode": exc.status_code,
                "reason": str(exc.detail),
                "quota": quota_before,
            },
            ip=client_ip_from(request),
        )
        db.commit()
        raise
    quota_after = license_service.get_license_quota(db, target_owner_id)
    record_audit(
        db,
        principal,
        action="license.batch_create",
        target_type="license_key",
        target_id=",".join(str(x["id"]) for x in created[:20]),
        detail={
            "count": len(created),
            "label": body.label,
            "expiresAt": body.expiresAt,
            "ownerUserId": target_owner_id,
            "quota": quota_after,
        },
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(
        {
            "items": created,
            "count": len(created),
            "quota": quota_after,
        },
        message=f"已签发 {len(created)} 个密钥，请立即保存明文（后续仅显示掩码）",
    )


@router.get("/{license_id}/events")
def get_license_events(
    license_id: int,
    limit: int = Query(default=100, ge=1, le=500),
    principal: AdminPrincipal = Depends(require_permission("license:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _ensure_license_access(db, principal, license_id)
    return vben_ok(
        license_service.list_license_events(db, license_id=license_id, limit=limit)
    )


@router.put("/{license_id}")
def update_license_meta(
    license_id: int,
    body: UpdateLicenseMetaRequest,
    request: Request,
    principal: AdminPrincipal = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _ensure_license_access(db, principal, license_id)
    data = body.model_dump(exclude_unset=True)
    update_owner = "ownerUserId" in data
    if update_owner and not principal.can_view_all_data:
        if body.ownerUserId != principal.user.id:
            raise HTTPException(status_code=403, detail="仅超级管理员可调整密钥归属账号")
        update_owner = False

    lic = license_service.update_license_meta(
        db,
        license_id=license_id,
        label=body.label if "label" in data else None,
        remark=body.remark if "remark" in data else None,
        expires_at=body.expiresAt if "expiresAt" in data else None,
        update_expires_at="expiresAt" in data,
        owner_user_id=body.ownerUserId if update_owner else None,
        update_owner=update_owner,
    )
    record_audit(
        db,
        principal,
        action="license.update_meta",
        target_type="license_key",
        target_id=str(lic.id),
        detail={
            "keyMask": lic.key_mask,
            "label": lic.label,
            "expiresAt": data.get("expiresAt"),
            "ownerUserId": lic.owner_user_id,
        },
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(
        license_service.serialize_license_with_owner(db, lic),
        message="密钥信息已更新",
    )


@router.post("/{license_id}/status")
def toggle_license_status(
    license_id: int,
    body: ToggleLicenseStatusRequest,
    request: Request,
    principal: AdminPrincipal = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _ensure_license_access(db, principal, license_id)
    ip = client_ip_from(request)
    lic = license_service.set_license_enabled(
        db,
        license_id=license_id,
        enabled=body.enabled,
        reason=body.reason,
        ip=ip,
    )
    record_audit(
        db,
        principal,
        action="license.enable" if body.enabled else "license.disable",
        target_type="license_key",
        target_id=str(lic.id),
        detail={"keyMask": lic.key_mask, "enabled": body.enabled, "reason": body.reason},
        ip=ip,
    )
    db.commit()
    return vben_ok(
        license_service.serialize_license_with_owner(db, lic),
        message="密钥已恢复启用" if body.enabled else "密钥已停用（设备绑定保持锁定）",
    )


@router.post("/{license_id}/revoke")
def revoke_license(
    license_id: int,
    body: RevokeLicenseRequest,
    request: Request,
    principal: AdminPrincipal = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _ensure_license_access(db, principal, license_id)
    ip = client_ip_from(request)
    lic = license_service.revoke_license(
        db, license_id=license_id, reason=body.reason, ip=ip
    )
    record_audit(
        db,
        principal,
        action="license.revoke",
        target_type="license_key",
        target_id=str(lic.id),
        detail={"keyMask": lic.key_mask, "reason": body.reason},
        ip=ip,
    )
    db.commit()
    return vben_ok(
        license_service.serialize_license_with_owner(db, lic),
        message="密钥已永久吊销，如需换机请签发新密钥",
    )
