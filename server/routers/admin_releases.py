"""后台客户端版本发布管理路由（版本列表、上传产物、发布/回滚、强更策略与终端版本分布）。"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from server.deps import (
    AdminPrincipal,
    client_ip_from,
    get_db,
    record_audit,
    require_permission,
)
from server.responses import vben_ok
from server.services import release_service

router = APIRouter(prefix="/api/admin/releases", tags=["admin-releases"])
logger = logging.getLogger(__name__)


def _base_url(request: Request) -> str:
    return release_service.resolve_public_base_url(str(request.base_url))


class CreateReleaseRequest(BaseModel):
    version: str = Field(..., min_length=1, max_length=64)
    tag: str | None = Field(default=None, max_length=64)
    title: str = Field(default="", max_length=200)
    notes: str = ""
    isPrerelease: bool = False
    commitSha: str = Field(default="", max_length=64)


class UpdateReleaseRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    notes: str | None = None
    isPrerelease: bool | None = None
    commitSha: str | None = Field(default=None, max_length=64)


class UpdateReleasePolicyRequest(BaseModel):
    minSupportedVersion: str = Field(default="", max_length=64)
    minVersionMessage: str = Field(default="", max_length=500)


@router.get("/policy")
def get_policy(
    _principal: AdminPrincipal = Depends(require_permission("release:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return vben_ok(release_service.get_release_policy(db))


@router.put("/policy")
def update_policy(
    body: UpdateReleasePolicyRequest,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("release:policy")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    policy = release_service.update_release_policy(
        db,
        min_supported_version=body.minSupportedVersion,
        min_version_message=body.minVersionMessage,
        updated_by=principal.user.id,
    )
    record_audit(
        db,
        principal,
        action="release.policy.update",
        target_type="release_policy",
        target_id="release_policy",
        detail=policy,
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(policy, message="最低版本兼容策略已保存")


@router.get("/devices")
def get_device_versions(
    owner_user_id: int | None = Query(default=None),
    principal: AdminPrincipal = Depends(require_permission("release:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    scope_owner = principal.effective_owner_id(owner_user_id)
    return vben_ok(
        release_service.client_version_distribution(db, owner_user_id=scope_owner)
    )


@router.get("/manifest/preview")
def preview_latest_manifest(
    request: Request,
    releaseId: int | None = Query(default=None),
    _principal: AdminPrincipal = Depends(require_permission("release:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    base_url = _base_url(request)
    if releaseId is not None:
        rel = release_service.get_release_or_404(db, releaseId)
    else:
        rel = release_service.get_published_release(db)
        if rel is None:
            return vben_ok({"published": False, "manifest": None, "latestUrl": f"{base_url}/api/releases/latest.json"})
    return vben_ok(
        {
            "published": rel.status == "published",
            "releaseId": rel.id,
            "version": rel.version,
            "latestUrl": f"{base_url}/api/releases/latest.json",
            "manifest": release_service.build_manifest_for_release(rel, base_url=base_url),
        }
    )


@router.get("")
def list_releases(
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=20, ge=1, le=200),
    _principal: AdminPrincipal = Depends(require_permission("release:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return vben_ok(
        release_service.list_releases(
            db,
            keyword=keyword,
            status=status,
            page=page,
            page_size=pageSize,
            base_url=_base_url(request),
        )
    )


@router.post("")
def create_release(
    body: CreateReleaseRequest,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("release:create")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rel, _created = release_service.create_or_upsert_release(
        db,
        version=body.version,
        tag=body.tag,
        title=body.title,
        notes=body.notes,
        is_prerelease=body.isPrerelease,
        source="manual",
        commit_sha=body.commitSha,
        created_by=principal.user.id,
        upsert=False,
    )
    record_audit(
        db,
        principal,
        action="release.create",
        target_type="app_release",
        target_id=str(rel.id),
        detail={"version": rel.version, "tag": rel.tag, "source": rel.source},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(
        release_service.serialize_release(rel, base_url=_base_url(request)),
        message=f"版本 {rel.tag} 草稿已创建",
    )


@router.get("/{release_id}")
def get_release(
    release_id: int,
    request: Request,
    _principal: AdminPrincipal = Depends(require_permission("release:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rel = release_service.get_release_or_404(db, release_id)
    base_url = _base_url(request)
    data = release_service.serialize_release(rel, base_url=base_url)
    data["manifest"] = release_service.build_manifest_for_release(rel, base_url=base_url)
    return vben_ok(data)


@router.put("/{release_id}")
def update_release(
    release_id: int,
    body: UpdateReleaseRequest,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("release:edit")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rel = release_service.update_release(
        db,
        release_id,
        title=body.title,
        notes=body.notes,
        is_prerelease=body.isPrerelease,
        commit_sha=body.commitSha,
    )
    record_audit(
        db,
        principal,
        action="release.update",
        target_type="app_release",
        target_id=str(rel.id),
        detail={"version": rel.version, "title": rel.title},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(
        release_service.serialize_release(rel, base_url=_base_url(request)),
        message="版本信息已更新",
    )


@router.post("/{release_id}/assets")
async def upload_release_asset(
    release_id: int,
    request: Request,
    file: UploadFile = File(...),
    platform: str | None = Form(default=None),
    assetKind: str | None = Form(default=None),
    signature: str = Form(default=""),
    principal: AdminPrincipal = Depends(require_permission("release:upload")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rel = release_service.get_release_or_404(db, release_id)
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
        principal,
        action="release.asset.upload",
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
    return vben_ok(
        release_service.serialize_asset(asset, base_url=_base_url(request)),
        message=f"产物 {asset.file_name} 上传成功",
    )


@router.delete("/{release_id}/assets/{asset_id}")
def delete_release_asset(
    release_id: int,
    asset_id: int,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("release:delete")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    file_name = release_service.delete_asset(db, release_id, asset_id)
    record_audit(
        db,
        principal,
        action="release.asset.delete",
        target_type="app_release",
        target_id=str(release_id),
        detail={"assetId": asset_id, "fileName": file_name},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok({"deleted": True, "id": asset_id}, message=f"产物 {file_name} 已删除")


@router.post("/{release_id}/publish")
def publish_release(
    release_id: int,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("release:publish")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rel = release_service.get_release_or_404(db, release_id)
    was_archived = rel.status in {"archived", "yanked"}
    if rel.status == "published":
        return vben_ok(
            release_service.serialize_release(rel, base_url=_base_url(request)),
            message=f"版本 {rel.tag} 已在线上",
        )
    rel = release_service.publish_release(db, release_id, published_by=principal.user.id)
    record_audit(
        db,
        principal,
        action="release.rollback" if was_archived else "release.publish",
        target_type="app_release",
        target_id=str(rel.id),
        detail={"version": rel.version, "tag": rel.tag},
        ip=client_ip_from(request),
    )
    db.commit()
    data = release_service.serialize_release(rel, base_url=_base_url(request))
    message = f"版本 {rel.tag} 已发布上线"
    # 文件删除不可回滚。必须在发布事务提交后执行，清理失败也不能误报发布失败。
    try:
        result = release_service.purge_superseded_files(db, release_id)
        if result["removedFiles"] or result["failedFiles"]:
            record_audit(
                db, principal, action="release.purge_files", target_type="app_release",
                target_id=str(release_id), detail={"afterPublish": rel.version, **result},
                ip=client_ip_from(request),
            )
        db.commit()
        if result["removedFiles"]:
            freed_mb = result["freedBytes"] / 1024**2
            message += f"，已清理 {result['removedFiles']} 个旧文件，释放 {freed_mb:.1f} MB"
        if result["failedFiles"]:
            message += f"。{result['failedFiles']} 个旧文件清理失败，请在历史版本中重试"
    except (SQLAlchemyError, OSError):
        db.rollback()
        logger.exception("发布后清理历史安装包失败，版本 ID %s", release_id)
        message += "。旧文件清理失败，请检查历史版本并重试"
    return vben_ok(data, message=message)


@router.post("/{release_id}/yank")
def yank_release(
    release_id: int,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("release:publish")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rel = release_service.yank_release(db, release_id)
    record_audit(
        db,
        principal,
        action="release.yank",
        target_type="app_release",
        target_id=str(rel.id),
        detail={"version": rel.version, "tag": rel.tag},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(
        release_service.serialize_release(rel, base_url=_base_url(request)),
        message=f"版本 {rel.tag} 已撤回下线",
    )


@router.post("/{release_id}/purge-files")
def purge_release_files(
    release_id: int,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("release:delete")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    result = release_service.purge_release_files(db, release_id)
    record_audit(
        db,
        principal,
        action="release.purge_files",
        target_type="app_release",
        target_id=str(release_id),
        detail=result,
        ip=client_ip_from(request),
    )
    db.commit()
    message = f"已清理 {result['removedFiles']} 个本地安装包文件"
    if result["failedFiles"]:
        message += f"，{result['failedFiles']} 个文件清理失败"
    return vben_ok(result, message=message)


@router.delete("/{release_id}")
def delete_release(
    release_id: int,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("release:delete")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    version = release_service.delete_release(db, release_id)
    record_audit(
        db,
        principal,
        action="release.delete",
        target_type="app_release",
        target_id=str(release_id),
        detail={"version": version},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok({"deleted": True, "id": release_id}, message=f"版本 v{version} 已删除")
