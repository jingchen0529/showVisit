"""后台管理的大麦打码配置。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from server.deps import AdminPrincipal, client_ip_from, get_db, record_audit, require_permission
from server.responses import vben_ok
from server.services import captcha_config_service

router = APIRouter(prefix="/api/admin/system/captcha", tags=["admin-captcha"])


class CaptchaConfigUpdate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    provider: str | None = Field(default=None, max_length=40)
    username: str | None = Field(default=None, max_length=200)
    password: str | None = Field(default=None, max_length=500)
    api_key: str | None = Field(default=None, alias="apiKey", max_length=500)
    soft_id: str | None = Field(default=None, alias="softId", max_length=100)
    auto: bool | None = None
    allow_manual: bool | None = Field(default=None, alias="allowManual")
    fruit_captcha_type: int | None = Field(default=None, alias="fruitCaptchaType", ge=1, le=9999)
    fruit_strategy: str | None = Field(default=None, alias="fruitStrategy", max_length=40)
    fruit_max_rounds: int | None = Field(default=None, alias="fruitMaxRounds", ge=1, le=5)
    clear_password: bool = Field(default=False, alias="clearPassword")
    clear_api_key: bool = Field(default=False, alias="clearApiKey")


@router.get("")
def get_captcha_config(
    _principal: AdminPrincipal = Depends(require_permission("system:captcha:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return vben_ok(captcha_config_service.serialize_admin(db))


@router.put("")
def update_captcha_config(
    body: CaptchaConfigUpdate,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("system:captcha:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    values = body.model_dump(by_alias=True, exclude_unset=True)
    result = captcha_config_service.update_config(db, values, updated_by=principal.user.id)
    record_audit(
        db,
        principal,
        action="system.captcha.update",
        target_type="system_setting",
        target_id=captcha_config_service.CAPTCHA_CONFIG_KEY,
        detail={
            "provider": result["provider"],
            "username": result["username"],
            "hasPassword": result["hasPassword"],
            "hasApiKey": result["hasApiKey"],
        },
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(result, message="大麦打码配置已保存")
