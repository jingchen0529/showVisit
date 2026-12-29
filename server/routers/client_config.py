"""授权桌面端可读取的中央采集配置。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from server.deps import ClientLicenseContext, get_current_client_license, get_db
from server.services import captcha_config_service

router = APIRouter(prefix="/api/client/config", tags=["client-config"])


@router.get("/captcha")
def get_captcha_config(
    _ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    captcha = captcha_config_service.serialize_client(db)
    return {
        "captcha": captcha,
        "version": captcha["version"],
        "updatedAt": captcha["updatedAt"],
    }
