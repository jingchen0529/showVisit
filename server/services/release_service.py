"""客户端版本发布管理服务：本地大文件流式落盘、版本生命周期、latest.json 与最低版本门禁。"""

from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.clock import utc_now
from server.config import get_settings
from server.models import AppRelease, LicenseKey, ReleaseAsset, SystemSetting

RELEASE_POLICY_KEY = "release_policy"

VALID_PLATFORMS = frozenset(
    {"darwin-aarch64", "darwin-x86_64", "windows-x86_64", "linux-x86_64", "other"}
)
VALID_ASSET_KINDS = frozenset({"installer", "updater"})
VALID_RELEASE_STATUSES = frozenset({"draft", "published", "archived", "yanked"})

_SEMVER_RE = re.compile(
    r"^v?(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<pre>[0-9A-Za-z.-]+))?(?:\+(?P<build>[0-9A-Za-z.-]+))?$"
)
_SAFE_FILENAME_RE = re.compile(r"[^0-9A-Za-z._-]+")


def normalize_version(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith(("v", "V")):
        cleaned = cleaned[1:]
    cleaned = cleaned.strip()
    if not cleaned or not _SEMVER_RE.match(cleaned):
        raise HTTPException(
            status_code=400,
            detail=f"版本号格式不合法（需符合 SemVer，如 1.0.37 或 1.0.37-beta.1）：{raw}",
        )
    return cleaned


def normalize_tag(version: str, raw_tag: str | None = None) -> str:
    tag = (raw_tag or "").strip()
    if not tag:
        return f"v{version}"
    return tag[:64]


def parse_semver(raw: str) -> tuple[int, int, int, tuple[tuple[int, int | str], ...]] | None:
    m = _SEMVER_RE.match((raw or "").strip())
    if not m:
        return None
    major = int(m.group("major"))
    minor = int(m.group("minor"))
    patch = int(m.group("patch"))
    pre_raw = m.group("pre")
    if not pre_raw:
        # 正式版高于任意预发布版
        pre_key: tuple[tuple[int, int | str], ...] = ((2, 0),)
    else:
        parts: list[tuple[int, int | str]] = []
        for token in pre_raw.split("."):
            if token.isdigit():
                parts.append((0, int(token)))
            else:
                parts.append((1, token))
        pre_key = tuple(parts)
    return (major, minor, patch, pre_key)


def is_version_below(current: str, minimum: str) -> bool:
    cur = parse_semver(current)
    req = parse_semver(minimum)
    if cur is None or req is None:
        return False
    return cur < req


def sanitize_filename(raw_name: str) -> str:
    base = Path(raw_name or "").name.strip()
    if not base or base in {".", ".."}:
        raise HTTPException(status_code=400, detail="文件名无效")
    cleaned = _SAFE_FILENAME_RE.sub("_", base)
    if not cleaned or cleaned.startswith("."):
        raise HTTPException(status_code=400, detail=f"文件名不合法: {raw_name}")
    return cleaned[:240]


def infer_platform_and_kind(
    file_name: str,
    *,
    platform: str | None = None,
    asset_kind: str | None = None,
    has_signature: bool = False,
) -> tuple[str, str]:
    lower = file_name.lower()
    inferred_platform = "other"
    if "macos-aarch64" in lower or "darwin-aarch64" in lower or "arm64" in lower:
        inferred_platform = "darwin-aarch64"
    elif "macos-x86_64" in lower or "darwin-x86_64" in lower or "macos-intel" in lower:
        inferred_platform = "darwin-x86_64"
    elif "windows" in lower or lower.endswith((".exe", ".msi")):
        inferred_platform = "windows-x86_64"
    elif "linux" in lower or lower.endswith((".deb", ".appimage", ".rpm")):
        inferred_platform = "linux-x86_64"
    elif lower.endswith((".dmg", ".app.tar.gz")):
        inferred_platform = "darwin-aarch64"

    if lower.endswith(".app.tar.gz"):
        inferred_kind = "updater"
    elif lower.endswith(".exe") and has_signature:
        inferred_kind = "updater"
    else:
        inferred_kind = "installer"

    final_platform = (platform or "").strip() or inferred_platform
    if final_platform not in VALID_PLATFORMS:
        raise HTTPException(status_code=400, detail=f"不支持的平台标识: {final_platform}")

    final_kind = (asset_kind or "").strip() or inferred_kind
    if final_kind not in VALID_ASSET_KINDS:
        raise HTTPException(status_code=400, detail=f"不支持的产物类型: {final_kind}")
    return final_platform, final_kind


def releases_root_dir() -> Path:
    root = Path(get_settings().releases_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def resolve_safe_asset_path(storage_path: str) -> Path:
    root = releases_root_dir()
    candidate = (root / storage_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="非法的产物存储路径") from exc
    return candidate


def resolve_public_base_url(request_base_url: str = "") -> str:
    configured = get_settings().public_base_url.strip().rstrip("/")
    if configured:
        return configured
    return request_base_url.strip().rstrip("/")


def asset_download_url(asset: ReleaseAsset, base_url: str = "") -> str:
    path = f"/api/releases/download/{asset.id}/{quote(asset.file_name)}"
    return f"{base_url}{path}" if base_url else path


def _asset_exists(asset: ReleaseAsset) -> bool:
    try:
        return resolve_safe_asset_path(asset.storage_path).is_file()
    except (HTTPException, OSError):
        return False


def serialize_asset(asset: ReleaseAsset, *, base_url: str = "") -> dict[str, Any]:
    return {
        "id": asset.id,
        "releaseId": asset.release_id,
        "platform": asset.platform,
        "assetKind": asset.asset_kind,
        "fileName": asset.file_name,
        "storagePath": asset.storage_path,
        "contentType": asset.content_type,
        "fileSize": int(asset.file_size or 0),
        "sha256": asset.sha256,
        "signature": asset.signature,
        "hasSignature": bool((asset.signature or "").strip()),
        "downloadCount": int(asset.download_count or 0),
        "fileExists": _asset_exists(asset),
        "downloadUrl": asset_download_url(asset, base_url),
        "createdAt": asset.created_at.isoformat(),
        "updatedAt": asset.updated_at.isoformat(),
    }


def _collect_manifest_platforms(
    release: AppRelease, *, base_url: str = ""
) -> dict[str, dict[str, str]]:
    """按 desktop/src/updater.rs UpdateManifest 协议收集各平台自动更新条目。"""
    platforms: dict[str, dict[str, str]] = {}
    # 优先选择 asset_kind == "updater" 且带签名的产物
    ordered = sorted(
        release.assets,
        key=lambda a: (0 if a.asset_kind == "updater" else 1, a.id),
    )
    for asset in ordered:
        sig = (asset.signature or "").strip()
        if not sig or asset.platform == "other":
            continue
        if asset.platform in platforms or not _asset_exists(asset):
            continue
        # 仅将 updater 产物或带签名的 Windows .exe 纳入自动更新清单
        if asset.asset_kind == "updater" or (
            asset.platform == "windows-x86_64" and asset.file_name.lower().endswith(".exe")
        ):
            platforms[asset.platform] = {
                "url": asset_download_url(asset, base_url),
                "signature": sig,
            }
    return platforms


def build_manifest_for_release(
    release: AppRelease, *, base_url: str = ""
) -> dict[str, Any]:
    pub_dt = release.published_at or release.updated_at or release.created_at
    pub_date = pub_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "version": release.version,
        "notes": release.notes or release.title or f"Release {release.tag}",
        "pub_date": pub_date,
        "platforms": _collect_manifest_platforms(release, base_url=base_url),
    }


def serialize_release(
    release: AppRelease, *, base_url: str = "", include_assets: bool = True
) -> dict[str, Any]:
    assets = list(release.assets or [])
    manifest_platforms = _collect_manifest_platforms(release, base_url=base_url)
    files = [serialize_asset(a, base_url=base_url) for a in assets]
    available = [a for a in files if a["fileExists"]]
    total_downloads = sum(int(a.download_count or 0) for a in assets)
    data: dict[str, Any] = {
        "id": release.id,
        "version": release.version,
        "tag": release.tag,
        "title": release.title,
        "notes": release.notes,
        "status": release.status,
        "isPrerelease": bool(release.is_prerelease),
        "source": release.source,
        "commitSha": release.commit_sha,
        "assetCount": len(available),
        "totalSize": sum(a["fileSize"] for a in available),
        "totalDownloads": total_downloads,
        "manifestPlatforms": sorted(manifest_platforms.keys()),
        "updaterReady": len(manifest_platforms) > 0,
        "publishedAt": release.published_at.isoformat() if release.published_at else None,
        "publishedBy": release.published_by,
        "createdBy": release.created_by,
        "createdAt": release.created_at.isoformat(),
        "updatedAt": release.updated_at.isoformat(),
    }
    if include_assets:
        data["assets"] = files
    return data


def list_releases(
    db: Session,
    *,
    keyword: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
    base_url: str = "",
) -> dict[str, Any]:
    stmt = select(AppRelease).options(selectinload(AppRelease.assets))
    count_stmt = select(func.count(AppRelease.id))
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        cond = (
            AppRelease.version.ilike(kw)
            | AppRelease.tag.ilike(kw)
            | AppRelease.title.ilike(kw)
            | AppRelease.notes.ilike(kw)
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if status and status.strip():
        st = status.strip()
        stmt = stmt.where(AppRelease.status == st)
        count_stmt = count_stmt.where(AppRelease.status == st)

    total = int(db.scalar(count_stmt) or 0)
    rows = (
        db.execute(
            stmt.order_by(AppRelease.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return {
        "items": [serialize_release(r, base_url=base_url) for r in rows],
        "total": total,
        "page": page,
        "pageSize": page_size,
    }


def get_release_or_404(db: Session, release_id: int) -> AppRelease:
    rel = db.execute(
        select(AppRelease)
        .where(AppRelease.id == release_id)
        .options(selectinload(AppRelease.assets))
    ).scalar_one_or_none()
    if rel is None:
        raise HTTPException(status_code=404, detail="版本记录不存在")
    return rel


def get_release_by_version(db: Session, raw_version: str) -> AppRelease | None:
    version = normalize_version(raw_version)
    return db.execute(
        select(AppRelease)
        .where(AppRelease.version == version)
        .options(selectinload(AppRelease.assets))
    ).scalar_one_or_none()


def create_or_upsert_release(
    db: Session,
    *,
    version: str,
    tag: str | None = None,
    title: str = "",
    notes: str = "",
    is_prerelease: bool = False,
    source: str = "manual",
    commit_sha: str = "",
    created_by: int | None = None,
    upsert: bool = False,
) -> tuple[AppRelease, bool]:
    norm_ver = normalize_version(version)
    norm_tag = normalize_tag(norm_ver, tag)
    existing = db.execute(
        select(AppRelease)
        .where(AppRelease.version == norm_ver)
        .options(selectinload(AppRelease.assets))
    ).scalar_one_or_none()

    if existing is not None:
        if not upsert:
            raise HTTPException(status_code=400, detail=f"版本号已存在: {norm_ver}")
        if existing.status == "published":
            raise HTTPException(
                status_code=409,
                detail=f"版本 {norm_ver} 已上线发布，禁止通过 CI 覆盖；如需修补请升级版本号",
            )
        existing.tag = norm_tag
        if title.strip():
            existing.title = title.strip()[:200]
        if notes.strip():
            existing.notes = notes
        existing.is_prerelease = bool(is_prerelease)
        if commit_sha.strip():
            existing.commit_sha = commit_sha.strip()[:64]
        db.flush()
        return existing, False

    rel = AppRelease(
        version=norm_ver,
        tag=norm_tag,
        title=title.strip()[:200] or f"Daolue {norm_tag}",
        notes=notes,
        status="draft",
        is_prerelease=bool(is_prerelease),
        source=source if source in {"github_actions", "manual"} else "manual",
        commit_sha=commit_sha.strip()[:64],
        created_by=created_by,
    )
    db.add(rel)
    db.flush()
    return rel, True


def update_release(
    db: Session,
    release_id: int,
    *,
    title: str | None = None,
    notes: str | None = None,
    is_prerelease: bool | None = None,
    commit_sha: str | None = None,
) -> AppRelease:
    rel = get_release_or_404(db, release_id)
    if title is not None:
        rel.title = title.strip()[:200]
    if notes is not None:
        rel.notes = notes
    if is_prerelease is not None:
        rel.is_prerelease = bool(is_prerelease)
    if commit_sha is not None:
        rel.commit_sha = commit_sha.strip()[:64]
    db.flush()
    return rel


async def save_uploaded_asset(
    db: Session,
    release: AppRelease,
    *,
    upload: UploadFile,
    platform: str | None = None,
    asset_kind: str | None = None,
    signature: str = "",
) -> ReleaseAsset:
    """流式保存上传的安装包/更新包，边写边计算 SHA-256 并原子替换落盘。"""
    file_name = sanitize_filename(upload.filename or "")
    sig_clean = (signature or "").strip()
    final_platform, final_kind = infer_platform_and_kind(
        file_name,
        platform=platform,
        asset_kind=asset_kind,
        has_signature=bool(sig_clean),
    )

    rel_dir_name = sanitize_filename(release.tag or f"v{release.version}")
    root = releases_root_dir()
    target_dir = (root / rel_dir_name).resolve()
    target_dir.relative_to(root)
    target_dir.mkdir(parents=True, exist_ok=True)
    final_path = (target_dir / file_name).resolve()
    final_path.relative_to(root)
    storage_path = f"{rel_dir_name}/{file_name}"

    max_bytes = int(get_settings().max_release_asset_bytes)
    hasher = hashlib.sha256()
    written = 0
    tmp_path: Path | None = None

    try:
        with tempfile.NamedTemporaryFile(
            prefix=".upload_", suffix=".part", dir=target_dir, delete=False
        ) as tmp:
            tmp_path = Path(tmp.name)
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"安装包超过大小限制（最大 {max_bytes // (1024 * 1024)} MB）",
                    )
                hasher.update(chunk)
                tmp.write(chunk)
        if written == 0:
            raise HTTPException(status_code=400, detail="上传文件为空")
        os.replace(tmp_path, final_path)
        tmp_path = None
    finally:
        await upload.close()
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)

    sha256 = hasher.hexdigest()
    guessed_ct = upload.content_type or mimetypes.guess_type(file_name)[0] or "application/octet-stream"

    existing = db.execute(
        select(ReleaseAsset).where(
            ReleaseAsset.release_id == release.id,
            ReleaseAsset.file_name == file_name,
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.platform = final_platform
        existing.asset_kind = final_kind
        existing.storage_path = storage_path
        existing.content_type = guessed_ct[:120]
        existing.file_size = written
        if sig_clean or existing.sha256 != sha256:
            existing.signature = sig_clean
        existing.sha256 = sha256
        db.flush()
        return existing

    asset = ReleaseAsset(
        release_id=release.id,
        platform=final_platform,
        asset_kind=final_kind,
        file_name=file_name,
        storage_path=storage_path,
        content_type=guessed_ct[:120],
        file_size=written,
        sha256=sha256,
        signature=sig_clean,
    )
    db.add(asset)
    db.flush()
    return asset


def delete_asset(db: Session, release_id: int, asset_id: int) -> str:
    rel = get_release_or_404(db, release_id)
    asset = db.execute(
        select(ReleaseAsset).where(
            ReleaseAsset.id == asset_id, ReleaseAsset.release_id == rel.id
        )
    ).scalar_one_or_none()
    if asset is None:
        raise HTTPException(status_code=404, detail="版本产物不存在")
    if rel.status == "published" and len(rel.assets) <= 1:
        raise HTTPException(status_code=400, detail="当前线上版本的最后一个产物禁止删除，请先撤回或切换版本")

    file_name = asset.file_name
    try:
        path = resolve_safe_asset_path(asset.storage_path)
        path.unlink(missing_ok=True)
    except HTTPException:
        pass
    db.delete(asset)
    db.flush()
    return file_name


def publish_release(
    db: Session,
    release_id: int,
    *,
    published_by: int | None = None,
) -> AppRelease:
    """先完成版本切换，提交成功后再由发布入口清理历史安装包。"""
    # 发布与清理按相同顺序锁定版本，避免清理期间旧版又被切回线上。
    db.execute(select(AppRelease.id).order_by(AppRelease.id).with_for_update()).all()
    rel = get_release_or_404(db, release_id)
    if not rel.assets:
        raise HTTPException(status_code=400, detail="该版本尚未上传任何安装包产物，无法发布")

    # CI 按文件逐个上传，刚创建的草稿可能还在传输中。
    if rel.source == "github_actions":
        required = (
            ("windows-x86_64", ".exe"),
            ("darwin-aarch64", ".dmg"),
            ("darwin-aarch64", ".app.tar.gz"),
            ("linux-x86_64", ".deb"),
            ("linux-x86_64", ".appimage"),
        )
        complete = all(
            any(a.platform == platform and a.file_name.lower().endswith(suffix) for a in rel.assets)
            for platform, suffix in required
        )
        signed = _collect_manifest_platforms(rel)
        if not complete or not {"windows-x86_64", "darwin-aarch64"}.issubset(signed):
            raise HTTPException(status_code=400, detail="请等待三端五个安装包和两份更新签名上传完整后再发布")

    # 校验所有已登记产物仍在本地磁盘存在
    missing = []
    for asset in rel.assets:
        path = resolve_safe_asset_path(asset.storage_path)
        if not path.is_file() or path.stat().st_size != asset.file_size:
            missing.append(asset.file_name)
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"以下安装包缺失或大小不符，请重新上传后再发布：{', '.join(missing[:5])}",
        )

    other_published = (
        db.execute(
            select(AppRelease).where(
                AppRelease.status == "published", AppRelease.id != rel.id
            )
        )
        .scalars()
        .all()
    )
    for prev in other_published:
        prev.status = "archived"

    rel.status = "published"
    rel.published_at = utc_now()
    rel.published_by = published_by
    db.flush()
    return rel


def yank_release(db: Session, release_id: int) -> AppRelease:
    rel = get_release_or_404(db, release_id)
    rel.status = "yanked"
    db.flush()
    return rel


def _purge_files(db: Session, releases: list[AppRelease]) -> dict[str, int]:
    # 自定义 tag 可能共用目录。只删已登记且没有被其他版本引用的文件。
    protected = set(db.scalars(
        select(ReleaseAsset.storage_path).where(
            ReleaseAsset.release_id.not_in([rel.id for rel in releases])
        )
    ))
    root = releases_root_dir()
    removed_files = 0
    freed_bytes = 0
    failed_files = 0
    for rel in releases:
        for asset in rel.assets:
            if asset.storage_path in protected:
                continue
            try:
                path = resolve_safe_asset_path(asset.storage_path)
                if path != root / asset.storage_path:
                    raise OSError("不清理符号链接指向的文件")
                size = path.stat().st_size
                path.unlink()
            except FileNotFoundError:
                continue
            except (HTTPException, OSError):
                failed_files += 1
                continue
            removed_files += 1
            freed_bytes += size
            if path.parent != root:
                try:
                    path.parent.rmdir()  # 仅移除空目录
                except OSError:
                    pass
    return {"removedFiles": removed_files, "freedBytes": freed_bytes, "failedFiles": failed_files}


def purge_superseded_files(db: Session, published_id: int) -> dict[str, int]:
    """仅处理曾上线的历史版本，保留所有草稿和文件元数据。"""
    previous = db.scalars(
        select(AppRelease)
        .where(
            AppRelease.id != published_id,
            AppRelease.status.in_(("archived", "yanked")),
            AppRelease.published_at.is_not(None),
        )
        .options(selectinload(AppRelease.assets))
        .order_by(AppRelease.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    return _purge_files(db, list(previous))


def purge_release_files(db: Session, release_id: int) -> dict[str, int]:
    rel = get_release_or_404(db, release_id)
    if rel.status == "published":
        raise HTTPException(status_code=400, detail="当前线上已发布版本禁止清理本地安装包文件")
    return _purge_files(db, [rel])


def delete_release(db: Session, release_id: int) -> str:
    rel = get_release_or_404(db, release_id)
    if rel.status == "published":
        raise HTTPException(status_code=400, detail="当前线上已发布版本禁止删除，请先切换版本或撤回")
    version = rel.version
    for asset in rel.assets:
        try:
            resolve_safe_asset_path(asset.storage_path).unlink(missing_ok=True)
        except HTTPException:
            pass
    rel_dir = releases_root_dir() / sanitize_filename(rel.tag or f"v{rel.version}")
    if rel_dir.is_dir():
        shutil.rmtree(rel_dir, ignore_errors=True)
    db.delete(rel)
    db.flush()
    return version


def get_published_release(db: Session) -> AppRelease | None:
    return db.execute(
        select(AppRelease)
        .where(AppRelease.status == "published")
        .options(selectinload(AppRelease.assets))
        .order_by(AppRelease.published_at.desc(), AppRelease.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def get_asset_for_download(db: Session, asset_id: int) -> tuple[ReleaseAsset, Path]:
    asset = db.execute(
        select(ReleaseAsset)
        .where(ReleaseAsset.id == asset_id)
        .options(selectinload(ReleaseAsset.release))
    ).scalar_one_or_none()
    if asset is None:
        raise HTTPException(status_code=404, detail="安装包不存在")
    path = resolve_safe_asset_path(asset.storage_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="安装包文件已从服务器本地清理")
    asset.download_count = int(asset.download_count or 0) + 1
    db.commit()
    return asset, path


def get_release_policy(db: Session) -> dict[str, Any]:
    row = db.get(SystemSetting, RELEASE_POLICY_KEY)
    data = dict(row.value_json or {}) if row is not None else {}
    return {
        "minSupportedVersion": str(data.get("minSupportedVersion") or "").strip(),
        "minVersionMessage": str(data.get("minVersionMessage") or "").strip(),
        "updatedAt": row.updated_at.isoformat() if row is not None else None,
    }


def update_release_policy(
    db: Session,
    *,
    min_supported_version: str = "",
    min_version_message: str = "",
    updated_by: int | None = None,
) -> dict[str, Any]:
    min_ver = min_supported_version.strip()
    if min_ver:
        min_ver = normalize_version(min_ver)
    payload = {
        "minSupportedVersion": min_ver,
        "minVersionMessage": min_version_message.strip()[:500],
    }
    row = db.get(SystemSetting, RELEASE_POLICY_KEY)
    if row is None:
        row = SystemSetting(
            key=RELEASE_POLICY_KEY,
            value_json=payload,
            updated_by=updated_by,
        )
        db.add(row)
    else:
        row.value_json = payload
        row.updated_by = updated_by
    db.flush()
    return get_release_policy(db)


def check_client_version_allowed(db: Session, app_version: str) -> tuple[bool, str]:
    policy = get_release_policy(db)
    min_ver = policy["minSupportedVersion"]
    if not min_ver:
        return True, ""
    reported = (app_version or "").strip()
    if not reported:
        return True, ""
    if is_version_below(reported, min_ver):
        custom = policy["minVersionMessage"]
        if custom:
            return False, custom
        return (
            False,
            f"当前客户端版本（{reported}）已低于最低支持版本（{min_ver}），请升级后再使用",
        )
    return True, ""


def client_version_distribution(
    db: Session, *, owner_user_id: int | None = None
) -> dict[str, Any]:
    policy = get_release_policy(db)
    min_ver = policy["minSupportedVersion"]
    stmt = select(LicenseKey).where(LicenseKey.bound_device_fingerprint.is_not(None))
    if owner_user_id is not None:
        stmt = stmt.where(LicenseKey.owner_user_id == owner_user_id)
    rows = (
        db.execute(
            stmt.order_by(LicenseKey.last_seen_at.desc().nullslast(), LicenseKey.id.desc())
        )
        .scalars()
        .all()
    )
    by_version: dict[str, int] = {}
    by_os: dict[str, int] = {}
    devices: list[dict[str, Any]] = []
    outdated_count = 0

    for lic in rows:
        ver = (lic.bound_app_version or "").strip() or "未知版本"
        os_name = (lic.bound_device_os or "").strip() or "未知系统"
        by_version[ver] = by_version.get(ver, 0) + 1
        by_os[os_name] = by_os.get(os_name, 0) + 1
        outdated = bool(min_ver and ver != "未知版本" and is_version_below(ver, min_ver))
        if outdated:
            outdated_count += 1
        devices.append(
            {
                "licenseId": lic.id,
                "keyMask": lic.key_mask,
                "label": lic.label,
                "status": lic.status,
                "deviceName": lic.bound_device_name,
                "deviceOs": os_name,
                "appVersion": ver,
                "outdated": outdated,
                "lastSeenAt": lic.last_seen_at.isoformat() if lic.last_seen_at else None,
                "lastIp": lic.last_ip,
            }
        )

    version_items = [
        {"version": v, "count": c}
        for v, c in sorted(by_version.items(), key=lambda x: (-x[1], x[0]))
    ]
    os_items = [
        {"os": k, "count": c}
        for k, c in sorted(by_os.items(), key=lambda x: (-x[1], x[0]))
    ]
    return {
        "totalBoundDevices": len(rows),
        "outdatedCount": outdated_count,
        "minSupportedVersion": min_ver,
        "byVersion": version_items,
        "byOs": os_items,
        "devices": devices,
    }


def release_overview_summary(
    db: Session, *, owner_user_id: int | None = None
) -> dict[str, Any]:
    published = get_published_release(db)
    total_releases = int(db.scalar(select(func.count(AppRelease.id))) or 0)
    total_downloads = int(
        db.scalar(select(func.coalesce(func.sum(ReleaseAsset.download_count), 0))) or 0
    )
    total_disk_bytes = int(
        db.scalar(select(func.coalesce(func.sum(ReleaseAsset.file_size), 0))) or 0
    )
    policy = get_release_policy(db)
    dist = client_version_distribution(db, owner_user_id=owner_user_id)
    return {
        "totalReleases": total_releases,
        "totalDownloads": total_downloads,
        "totalDiskBytes": total_disk_bytes,
        "publishedVersion": published.version if published else None,
        "publishedTag": published.tag if published else None,
        "publishedAt": (
            published.published_at.isoformat()
            if published and published.published_at
            else None
        ),
        "minSupportedVersion": policy["minSupportedVersion"],
        "byVersion": dist["byVersion"],
        "outdatedDevices": dist["outdatedCount"],
    }
