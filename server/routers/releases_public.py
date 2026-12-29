"""GitHub Actions 自动上传入口与公开版本分发/下载路由。"""

from __future__ import annotations

import hmac
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from server.config import get_settings
from server.deps import client_ip_from, get_db, record_audit
from server.services import release_service

router = APIRouter(tags=["releases-public-ci"])


def _require_ci_token(
    x_ci_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> None:
    expected = get_settings().ci_upload_token.strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="服务端未配置 DAXI_SERVER_CI_UPLOAD_TOKEN，CI 上传入口未启用",
        )
    candidate = (x_ci_token or "").strip()
    if not candidate and authorization:
        parts = authorization.strip().split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            candidate = parts[1].strip()
    if not candidate or not hmac.compare_digest(candidate, expected):
        raise HTTPException(status_code=401, detail="CI 上传令牌无效")


class CiCreateReleaseRequest(BaseModel):
    version: str = Field(..., min_length=1, max_length=64)
    tag: str | None = Field(default=None, max_length=64)
    title: str = Field(default="", max_length=200)
    notes: str = ""
    isPrerelease: bool = False
    commitSha: str = Field(default="", max_length=64)


@router.post("/api/ci/releases")
def ci_upsert_release(
    body: CiCreateReleaseRequest,
    request: Request,
    _auth: None = Depends(_require_ci_token),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rel, created = release_service.create_or_upsert_release(
        db,
        version=body.version,
        tag=body.tag,
        title=body.title,
        notes=body.notes,
        is_prerelease=body.isPrerelease,
        source="github_actions",
        commit_sha=body.commitSha,
        created_by=None,
        upsert=True,
    )
    record_audit(
        db,
        None,
        action="release.ci.upsert",
        target_type="app_release",
        target_id=str(rel.id),
        detail={"version": rel.version, "tag": rel.tag, "created": created},
        ip=client_ip_from(request),
    )
    db.commit()
    base_url = release_service.resolve_public_base_url(str(request.base_url))
    return {
        "created": created,
        "release": release_service.serialize_release(rel, base_url=base_url),
    }


@router.post("/api/ci/releases/{version}/assets")
async def ci_upload_release_asset(
    version: str,
    request: Request,
    file: UploadFile = File(...),
    platform: str | None = Form(default=None),
    assetKind: str | None = Form(default=None),
    signature: str = Form(default=""),
    _auth: None = Depends(_require_ci_token),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rel = release_service.get_release_by_version(db, version)
    if rel is None:
        rel, _ = release_service.create_or_upsert_release(
            db,
            version=version,
            source="github_actions",
            upsert=True,
        )
    elif rel.status == "published":
        raise HTTPException(
            status_code=409,
            detail=f"版本 {rel.version} 已发布上线，禁止 CI 覆盖其产物",
        )

    asset = await release_service.save_uploaded_asset(
        db,
        rel,
        upload=file,
        platform=platform,
        asset_kind=assetKind,
        signature=signature,
    )
    record_audit(
        db,
        None,
        action="release.ci.upload_asset",
        target_type="app_release",
        target_id=str(rel.id),
        detail={
            "version": rel.version,
            "fileName": asset.file_name,
            "platform": asset.platform,
            "assetKind": asset.asset_kind,
            "fileSize": asset.file_size,
        },
        ip=client_ip_from(request),
    )
    db.commit()
    base_url = release_service.resolve_public_base_url(str(request.base_url))
    return release_service.serialize_asset(asset, base_url=base_url)


@router.get("/api/releases/latest.json")
def public_latest_manifest(
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """输出与 desktop/src/updater.rs UpdateManifest 100% 兼容的更新清单。"""
    rel = release_service.get_published_release(db)
    if rel is None:
        raise HTTPException(status_code=404, detail="当前尚未发布可用客户端版本")
    base_url = release_service.resolve_public_base_url(str(request.base_url))
    return release_service.build_manifest_for_release(rel, base_url=base_url)


@router.get("/api/releases/public")
def public_published_release(
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rel = release_service.get_published_release(db)
    if rel is None:
        return {"published": False, "release": None}
    base_url = release_service.resolve_public_base_url(str(request.base_url))
    return {
        "published": True,
        "release": release_service.serialize_release(rel, base_url=base_url),
    }


@router.get("/api/releases/download/{asset_id}/{file_name}")
def public_download_asset(
    asset_id: int,
    file_name: str,
    db: Session = Depends(get_db),
) -> FileResponse:
    del file_name  # 仅用于友好下载链接，实际文件以数据库校验后的受控路径为准
    asset, path = release_service.get_asset_for_download(db, asset_id)
    encoded = quote(asset.file_name)
    return FileResponse(
        path=path,
        media_type=asset.content_type or "application/octet-stream",
        filename=asset.file_name,
        headers={
            "Content-Disposition": (
                f'attachment; filename="{asset.file_name}"; filename*=UTF-8\'\'{encoded}'
            ),
            "X-Content-SHA256": asset.sha256,
        },
    )
