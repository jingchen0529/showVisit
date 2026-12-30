"""桌面端本地授权状态与在线激活接口。"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.device import DeviceIdentity, get_device_identity
from app.services.license_client import LicenseLockedError, get_license_client
from app.services.local_migration import (
    inspect_migration_status,
    migrate_local_sqlite_to_cloud,
)
from app.services.remote_config import sync_remote_captcha_config

router = APIRouter(prefix="/api/license", tags=["license"])


class ActivateDesktopLicenseRequest(BaseModel):
    server_url: str = Field(..., min_length=4, max_length=500)
    license_key: str = Field(..., min_length=6, max_length=64)
    device_fingerprint: str | None = None
    device_name: str | None = None
    device_os: str | None = None


@router.get("/status")
def get_license_status() -> dict[str, Any]:
    return get_license_client().status(auto_verify=True)


@router.post("/activate")
def activate_desktop_license(body: ActivateDesktopLicenseRequest) -> dict[str, Any]:
    local_dev = get_device_identity()
    # 硬件指纹以本机原生采集为主，防止前端篡改；仅当后端处于无 Tauri 环境变量且前端显式提供时补充名称
    dev = DeviceIdentity(
        device_fingerprint=local_dev.device_fingerprint,
        device_name=(body.device_name or local_dev.device_name).strip(),
        device_os=(body.device_os or local_dev.device_os).strip(),
        device_arch=local_dev.device_arch,
        hardware_source=local_dev.hardware_source,
    )
    try:
        result = get_license_client().activate(
            server_url=body.server_url,
            license_key=body.license_key,
            device=dev,
        )
        try:
            sync_remote_captcha_config()
        except Exception as exc:
            result["config_sync_error"] = str(exc)
        return result
    except LicenseLockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/verify")
def verify_desktop_license() -> dict[str, Any]:
    status = get_license_client().verify(force=True)
    if status["required"] and not status["unlocked"]:
        raise HTTPException(
            status_code=403,
            detail=status.get("last_error") or "桌面端强联网授权校验未通过",
        )
    try:
        sync_remote_captcha_config()
    except Exception as exc:
        status["config_sync_error"] = str(exc)
    return status


@router.get("/local-data")
def inspect_local_data() -> dict[str, Any]:
    """只读检查本机旧库，并核对已上传任务的审核与回滚状态。"""
    return inspect_migration_status()


class MigrationChoice(BaseModel):
    source_key: str = Field(min_length=64, max_length=64)
    restart: bool = False


@router.post("/migrate-local")
async def migrate_local_data(body: MigrationChoice | None = None) -> dict[str, Any]:
    """将客户本机历史 daxi.sqlite3 中的演出/原始详情/采集记录一键分批上传至云端库。"""
    lic = get_license_client()
    if not lic.is_cloud_enabled():
        raise HTTPException(status_code=400, detail="当前未连接中央云端服务，无法执行上云迁移")
    if not lic.is_unlocked():
        raise HTTPException(status_code=403, detail="请先完成授权密钥解锁后再上传历史数据")
    try:
        return await asyncio.to_thread(
            migrate_local_sqlite_to_cloud,
            expected_source=body.source_key if body else None,
            restart=bool(body and body.restart),
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LicenseLockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
