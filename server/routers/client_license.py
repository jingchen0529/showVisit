"""桌面端密钥激活与强联网校验路由。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from server.deps import client_ip_from, get_db
from server.services import license_service

router = APIRouter(prefix="/api/client/license", tags=["client-license"])


class ActivateLicenseRequest(BaseModel):
    license_key: str = Field(..., min_length=6, max_length=64)
    device_fingerprint: str = Field(..., min_length=8, max_length=128)
    device_name: str = Field(default="", max_length=200)
    device_os: str = Field(default="", max_length=120)
    app_version: str = Field(default="", max_length=64)


class VerifyLicenseRequest(BaseModel):
    license_key: str = Field(..., min_length=6, max_length=64)
    device_fingerprint: str = Field(..., min_length=8, max_length=128)
    app_version: str = Field(default="", max_length=64)


@router.post("/activate")
def activate_client_license(
    body: ActivateLicenseRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return license_service.activate_license(
        db,
        raw_key=body.license_key,
        device_fingerprint=body.device_fingerprint,
        device_name=body.device_name,
        device_os=body.device_os,
        app_version=body.app_version,
        ip=client_ip_from(request),
    )


@router.post("/verify")
def verify_client_license(
    body: VerifyLicenseRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return license_service.verify_license(
        db,
        raw_key=body.license_key,
        device_fingerprint=body.device_fingerprint,
        app_version=body.app_version,
        ip=client_ip_from(request),
    )
