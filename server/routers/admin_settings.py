"""统一系统配置管理接口。

系统配置按分组返回，具体分组仍复用各自的安全序列化和加密存储逻辑。
当前已接入大麦打码配置，后续统一配置可在此接口继续扩展。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from server.deps import (
    AdminPrincipal,
    client_ip_from,
    get_current_admin,
    get_db,
    record_audit,
)
from server.responses import vben_ok
from server.routers.admin_captcha import CaptchaConfigUpdate
from server.services import captcha_config_service

router = APIRouter(prefix="/api/admin/system/settings", tags=["admin-settings"])


class SystemSettingsUpdate(BaseModel):
    """系统配置分组更新请求。"""

    captcha: CaptchaConfigUpdate | None = None


def _require_system_settings_permission(principal: AdminPrincipal) -> AdminPrincipal:
    if principal.user.is_superuser:
        return principal
    if not (
        "system:config:manage" in principal.permission_codes
        or "system:captcha:manage" in principal.permission_codes
    ):
        raise HTTPException(status_code=403, detail="缺少所需操作权限: system:config:manage")
    return principal


@router.get("")
def get_system_settings(
    principal: AdminPrincipal = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_system_settings_permission(principal)
    return vben_ok({"captcha": captcha_config_service.serialize_admin(db)})


@router.put("")
def update_system_settings(
    body: SystemSettingsUpdate,
    request: Request,
    principal: AdminPrincipal = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    principal = _require_system_settings_permission(principal)
    if body.captcha is None:
        raise HTTPException(status_code=422, detail="至少需要提交一个系统配置分组")

    values = body.captcha.model_dump(by_alias=True, exclude_unset=True)
    captcha = captcha_config_service.update_config(
        db,
        values,
        updated_by=principal.user.id,
    )
    record_audit(
        db,
        principal,
        action="system.settings.update",
        target_type="system_setting",
        target_id=captcha_config_service.CAPTCHA_CONFIG_KEY,
        detail={
            "groups": ["captcha"],
            "provider": captcha["provider"],
            "username": captcha["username"],
            "hasPassword": captcha["hasPassword"],
            "hasApiKey": captcha["hasApiKey"],
        },
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok({"captcha": captcha}, message="系统配置已保存并下发")
