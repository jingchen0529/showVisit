"""桌面端一机一密永久绑定授权服务。

安全不变式：
1. 密钥明文仅在签发时返回一次，数据库只持久化 SHA-256 摘要与掩码。
2. 首次激活时通过行级锁（SELECT ... FOR UPDATE）原子绑定硬件指纹。
3. 绑定完成后永久不可解绑、不可迁移至其他设备（由应用层无解绑接口 + 数据库触发器双重保障）。
4. 支持停用/恢复、设置到期时间、永久吊销（换机只能吊销旧密钥并签发新密钥）。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from server.config import get_settings
from server.models import (
    AdminUser,
    CloudCrawlRun,
    CloudRawItem,
    CloudShow,
    LicenseEvent,
    LicenseKey,
    MigrationChange,
    MigrationJob,
)
from server.security import (
    create_client_license_token,
    generate_license_key,
    hash_license_key,
    mask_license_key,
    normalize_license_key,
)
from server.services import release_service
from server.services.show_service import canonical_show_id, scoped_show_key


def to_naive_utc(value: datetime | str | None) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
    else:
        dt = value
    if dt.tzinfo is not None:
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt


def effective_status(lic: LicenseKey, now: datetime | None = None) -> str:
    now = now or utc_now()
    if lic.status == "revoked":
        return "revoked"
    if lic.status == "disabled":
        return "disabled"
    if lic.expires_at is not None and lic.expires_at <= now:
        return "expired"
    return lic.status


def _format_owner_admin(user: AdminUser | None) -> dict[str, Any] | None:
    if user is None:
        return None
    return {
        "id": user.id,
        "username": user.username,
        "realName": user.real_name,
    }


def serialize_license(
    lic: LicenseKey,
    now: datetime | None = None,
    *,
    owner_admin: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = now or utc_now()
    return {
        "id": lic.id,
        "keyMask": lic.key_mask,
        "label": lic.label,
        "remark": lic.remark,
        "status": lic.status,
        "effectiveStatus": effective_status(lic, now),
        "expiresAt": lic.expires_at.isoformat() if lic.expires_at else None,
        "boundDeviceFingerprint": lic.bound_device_fingerprint,
        "boundDeviceName": lic.bound_device_name,
        "boundDeviceOs": lic.bound_device_os,
        "boundAppVersion": lic.bound_app_version,
        "boundAt": lic.bound_at.isoformat() if lic.bound_at else None,
        "lastSeenAt": lic.last_seen_at.isoformat() if lic.last_seen_at else None,
        "lastIp": lic.last_ip,
        "revokedAt": lic.revoked_at.isoformat() if lic.revoked_at else None,
        "revokeReason": lic.revoke_reason,
        "ownerUserId": lic.owner_user_id,
        "ownerAdmin": owner_admin,
        "createdBy": lic.created_by,
        "createdAt": lic.created_at.isoformat(),
        "updatedAt": lic.updated_at.isoformat(),
        "unbindable": False,
    }


def _load_owner_map(db: Session, owner_ids: set[int]) -> dict[int, dict[str, Any]]:
    if not owner_ids:
        return {}
    rows = db.execute(
        select(AdminUser).where(AdminUser.id.in_(owner_ids))
    ).scalars().all()
    return {u.id: _format_owner_admin(u) for u in rows if _format_owner_admin(u)}


def serialize_license_with_owner(
    db: Session, lic: LicenseKey, now: datetime | None = None
) -> dict[str, Any]:
    owner_admin = None
    if lic.owner_user_id is not None:
        owner_admin = _format_owner_admin(db.get(AdminUser, lic.owner_user_id))
    return serialize_license(lic, now, owner_admin=owner_admin)


def batch_create_licenses(
    db: Session,
    *,
    count: int,
    label: str = "",
    remark: str = "",
    expires_at: datetime | str | None = None,
    created_by: int | None = None,
    owner_user_id: int | None = None,
) -> list[dict[str, Any]]:
    settings = get_settings()
    batch_max = get_license_batch_max()
    owner_quota = max(1, int(settings.license_owner_quota))
    if count < 1 or count > batch_max:
        raise HTTPException(
            status_code=400,
            detail=f"单次批量签发数量需在 1 ~ {batch_max} 之间",
        )
    target_owner_id = owner_user_id if owner_user_id is not None else created_by
    owner_user: AdminUser | None = None
    if target_owner_id is not None:
        owner_user = db.execute(
            select(AdminUser)
            .where(AdminUser.id == target_owner_id)
            .with_for_update()
        ).scalar_one_or_none()
        if owner_user is None:
            raise HTTPException(status_code=400, detail="指定的归属账号不存在")
        used = int(
            db.scalar(
                select(func.count(LicenseKey.id)).where(
                    LicenseKey.owner_user_id == target_owner_id,
                    LicenseKey.status.in_(("unused", "bound", "disabled")),
                )
            )
            or 0
        )
        if used + count > owner_quota:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"归属账号当前有 {used} 把未吊销密钥，配额为 {owner_quota} 把，"
                    f"本次最多还能签发 {max(owner_quota - used, 0)} 把"
                ),
            )
    owner_admin = _format_owner_admin(owner_user)

    exp = to_naive_utc(expires_at)
    results: list[dict[str, Any]] = []
    for idx in range(count):
        for _ in range(10):
            raw_key = generate_license_key()
            key_hash = hash_license_key(raw_key)
            exists = db.execute(
                select(LicenseKey.id).where(LicenseKey.key_hash == key_hash)
            ).scalar_one_or_none()
            if exists is None:
                break
        else:
            raise HTTPException(status_code=500, detail="生成唯一密钥失败，请重试")

        row_label = label.strip()
        if row_label and count > 1:
            row_label = f"{row_label}-{idx + 1:02d}"
        lic = LicenseKey(
            key_hash=key_hash,
            key_mask=mask_license_key(raw_key),
            label=row_label,
            remark=remark.strip(),
            status="unused",
            expires_at=exp,
            owner_user_id=target_owner_id,
            created_by=created_by,
        )
        db.add(lic)
        db.flush()
        item = serialize_license(lic, owner_admin=owner_admin)
        item["plaintextKey"] = raw_key
        results.append(item)
    return results


def get_license_batch_max() -> int:
    return max(1, int(get_settings().license_batch_max))


def get_license_quota(db: Session, owner_user_id: int) -> dict[str, int]:
    settings = get_settings()
    limit = max(1, int(settings.license_owner_quota))
    used = int(
        db.scalar(
            select(func.count(LicenseKey.id)).where(
                LicenseKey.owner_user_id == owner_user_id,
                LicenseKey.status.in_(("unused", "bound", "disabled")),
            )
        )
        or 0
    )
    return {"limit": limit, "used": used, "remaining": max(limit - used, 0)}


def list_licenses(
    db: Session,
    *,
    keyword: str | None = None,
    status: str | None = None,
    owner_user_id: int | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    now = utc_now()
    stmt = select(LicenseKey).outerjoin(AdminUser, AdminUser.id == LicenseKey.owner_user_id)
    count_stmt = (
        select(func.count(LicenseKey.id))
        .select_from(LicenseKey)
        .outerjoin(AdminUser, AdminUser.id == LicenseKey.owner_user_id)
    )
    if owner_user_id is not None:
        stmt = stmt.where(LicenseKey.owner_user_id == owner_user_id)
        count_stmt = count_stmt.where(LicenseKey.owner_user_id == owner_user_id)

    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        cond = or_(
            LicenseKey.key_mask.ilike(kw),
            LicenseKey.label.ilike(kw),
            LicenseKey.remark.ilike(kw),
            LicenseKey.bound_device_name.ilike(kw),
            LicenseKey.bound_device_fingerprint.ilike(kw),
            LicenseKey.last_ip.ilike(kw),
            AdminUser.username.ilike(kw),
            AdminUser.real_name.ilike(kw),
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    if status and status.strip():
        st = status.strip()
        if st == "expired":
            cond = (
                LicenseKey.expires_at.is_not(None)
                & (LicenseKey.expires_at <= now)
                & (LicenseKey.status != "revoked")
            )
            stmt = stmt.where(cond)
            count_stmt = count_stmt.where(cond)
        else:
            stmt = stmt.where(LicenseKey.status == st)
            count_stmt = count_stmt.where(LicenseKey.status == st)

    total = int(db.scalar(count_stmt) or 0)
    rows = (
        db.execute(
            stmt.order_by(LicenseKey.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    owner_map = _load_owner_map(
        db, {r.owner_user_id for r in rows if r.owner_user_id is not None}
    )
    return {
        "items": [
            serialize_license(
                r,
                now,
                owner_admin=(
                    owner_map.get(r.owner_user_id) if r.owner_user_id is not None else None
                ),
            )
            for r in rows
        ],
        "total": total,
        "page": page,
        "pageSize": page_size,
        "batchMax": get_license_batch_max(),
        "quota": get_license_quota(db, owner_user_id) if owner_user_id is not None else None,
    }


def list_license_events(
    db: Session, *, license_id: int, limit: int = 100
) -> list[dict[str, Any]]:
    rows = (
        db.execute(
            select(LicenseEvent)
            .where(LicenseEvent.license_id == license_id)
            .order_by(LicenseEvent.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": e.id,
            "licenseId": e.license_id,
            "eventType": e.event_type,
            "deviceFingerprint": e.device_fingerprint,
            "deviceName": e.device_name,
            "ip": e.ip,
            "message": e.message,
            "createdAt": e.created_at.isoformat(),
        }
        for e in rows
    ]


def activate_license(
    db: Session,
    *,
    raw_key: str,
    device_fingerprint: str,
    device_name: str = "",
    device_os: str = "",
    app_version: str = "",
    ip: str = "",
) -> dict[str, Any]:
    """首次激活并永久绑定硬件指纹；同一设备重复激活幂等续签，其他设备一律拒绝。"""
    fp = device_fingerprint.strip()
    if len(fp) < 8:
        raise HTTPException(status_code=400, detail="设备硬件指纹无效")
    normalized = normalize_license_key(raw_key)
    key_hash = hash_license_key(normalized)

    stmt = select(LicenseKey).where(LicenseKey.key_hash == key_hash).with_for_update()
    lic = db.execute(stmt).scalar_one_or_none()
    if lic is None:
        db.add(
            LicenseEvent(
                license_id=None,
                event_type="reject_invalid",
                device_fingerprint=fp,
                device_name=device_name[:200],
                ip=ip,
                message="激活失败：密钥不存在或拼写错误",
            )
        )
        db.commit()
        raise HTTPException(status_code=403, detail="授权密钥无效，请核对后重试")

    now = utc_now()
    if lic.status == "revoked":
        db.add(
            LicenseEvent(
                license_id=lic.id,
                event_type="reject_revoked",
                device_fingerprint=fp,
                device_name=device_name[:200],
                ip=ip,
                message="尝试激活已永久吊销的密钥",
            )
        )
        db.commit()
        raise HTTPException(
            status_code=403, detail="该密钥已被永久吊销，请联系管理员签发新密钥"
        )
    if lic.status == "disabled":
        db.add(
            LicenseEvent(
                license_id=lic.id,
                event_type="reject_disabled",
                device_fingerprint=fp,
                device_name=device_name[:200],
                ip=ip,
                message="尝试激活已停用的密钥",
            )
        )
        db.commit()
        raise HTTPException(status_code=403, detail="该密钥已被管理员停用")
    if lic.expires_at is not None and lic.expires_at <= now:
        db.add(
            LicenseEvent(
                license_id=lic.id,
                event_type="reject_expired",
                device_fingerprint=fp,
                device_name=device_name[:200],
                ip=ip,
                message="尝试激活已过期密钥",
            )
        )
        db.commit()
        raise HTTPException(status_code=403, detail="该密钥已过有效期")

    ver_ok, ver_msg = release_service.check_client_version_allowed(db, app_version)
    if not ver_ok:
        db.add(
            LicenseEvent(
                license_id=lic.id,
                event_type="reject_outdated_version",
                device_fingerprint=fp,
                device_name=device_name[:200],
                ip=ip,
                message=f"版本过低拦截（上报版本 {app_version.strip()}）：{ver_msg}",
            )
        )
        db.commit()
        raise HTTPException(status_code=403, detail=ver_msg)

    if lic.bound_device_fingerprint is None:
        # 首次激活：永久绑定本机硬件指纹
        lic.bound_device_fingerprint = fp
        lic.bound_device_name = device_name.strip()[:200]
        lic.bound_device_os = device_os.strip()[:120]
        lic.bound_app_version = app_version.strip()[:64]
        lic.bound_at = now
        lic.status = "bound"
        lic.last_seen_at = now
        lic.last_ip = ip
        db.add(
            LicenseEvent(
                license_id=lic.id,
                event_type="activate",
                device_fingerprint=fp,
                device_name=lic.bound_device_name,
                ip=ip,
                message="首次激活并永久绑定至当前桌面设备",
            )
        )
    elif lic.bound_device_fingerprint == fp:
        # 同一绑定设备重新激活/重装登录：允许续签
        if device_name.strip():
            lic.bound_device_name = device_name.strip()[:200]
        if device_os.strip():
            lic.bound_device_os = device_os.strip()[:120]
        if app_version.strip():
            lic.bound_app_version = app_version.strip()[:64]
        lic.last_seen_at = now
        lic.last_ip = ip
        db.add(
            LicenseEvent(
                license_id=lic.id,
                event_type="verify",
                device_fingerprint=fp,
                device_name=lic.bound_device_name,
                ip=ip,
                message="原绑定设备重新认证通过",
            )
        )
    else:
        db.add(
            LicenseEvent(
                license_id=lic.id,
                event_type="reject_other_device",
                device_fingerprint=fp,
                device_name=device_name.strip()[:200],
                ip=ip,
                message=(
                    f"拒绝跨设备激活：已绑定设备 {lic.bound_device_name or lic.bound_device_fingerprint[:12]}"
                ),
            )
        )
        db.commit()
        raise HTTPException(
            status_code=403,
            detail="该密钥已永久绑定其他设备，不可解绑或在其他桌面端使用；如需换机请联系管理员吊销并签发新密钥",
        )

    db.commit()
    token, token_exp = create_client_license_token(lic.id, fp)
    return {
        "access_token": token,
        "token_expires_at": token_exp.isoformat(),
        "license": serialize_license(lic, now),
    }


def verify_license(
    db: Session,
    *,
    raw_key: str,
    device_fingerprint: str,
    app_version: str = "",
    ip: str = "",
) -> dict[str, Any]:
    """强联网校验：必须已绑定当前设备且处于有效状态，成功后签发新的短期会话令牌。"""
    fp = device_fingerprint.strip()
    if len(fp) < 8:
        raise HTTPException(status_code=400, detail="设备硬件指纹无效")
    key_hash = hash_license_key(normalize_license_key(raw_key))
    lic = db.execute(
        select(LicenseKey).where(LicenseKey.key_hash == key_hash)
    ).scalar_one_or_none()
    if lic is None:
        raise HTTPException(status_code=403, detail="授权密钥无效")

    now = utc_now()
    if lic.status == "revoked":
        raise HTTPException(status_code=403, detail="该密钥已被永久吊销，请联系管理员重新签发")
    if lic.status == "disabled":
        raise HTTPException(status_code=403, detail="该密钥已被停用，请联系管理员")
    if lic.expires_at is not None and lic.expires_at <= now:
        raise HTTPException(status_code=403, detail="该密钥已过期")
    if not lic.bound_device_fingerprint:
        raise HTTPException(status_code=403, detail="该密钥尚未激活绑定，请先执行激活")
    if lic.bound_device_fingerprint != fp:
        db.add(
            LicenseEvent(
                license_id=lic.id,
                event_type="reject_other_device",
                device_fingerprint=fp,
                ip=ip,
                message="在线校验拒绝：设备指纹与绑定设备不一致",
            )
        )
        db.commit()
        raise HTTPException(
            status_code=403, detail="该密钥已永久绑定其他设备，当前设备无权使用"
        )

    ver_ok, ver_msg = release_service.check_client_version_allowed(db, app_version)
    if not ver_ok:
        if app_version.strip():
            lic.bound_app_version = app_version.strip()[:64]
        db.add(
            LicenseEvent(
                license_id=lic.id,
                event_type="reject_outdated_version",
                device_fingerprint=fp,
                device_name=lic.bound_device_name,
                ip=ip,
                message=f"在线校验拦截过旧版本（{app_version.strip()}）：{ver_msg}",
            )
        )
        db.commit()
        raise HTTPException(status_code=403, detail=ver_msg)

    if app_version.strip():
        lic.bound_app_version = app_version.strip()[:64]
    lic.last_seen_at = now
    if ip:
        lic.last_ip = ip
    db.add(
        LicenseEvent(
            license_id=lic.id,
            event_type="verify",
            device_fingerprint=fp,
            device_name=lic.bound_device_name,
            ip=ip,
            message="桌面端在线续签校验通过",
        )
    )
    db.commit()
    token, token_exp = create_client_license_token(lic.id, fp)
    return {
        "access_token": token,
        "token_expires_at": token_exp.isoformat(),
        "license": serialize_license(lic, now),
    }


def set_license_enabled(
    db: Session,
    *,
    license_id: int,
    enabled: bool,
    reason: str = "",
    ip: str = "",
) -> LicenseKey:
    """停用或恢复密钥（绝不清除或修改 bound_device_fingerprint）。"""
    lic = db.get(LicenseKey, license_id)
    if lic is None:
        raise HTTPException(status_code=404, detail="密钥不存在")
    if lic.status == "revoked":
        raise HTTPException(status_code=400, detail="已吊销的密钥不可恢复或变更状态")

    if enabled:
        lic.status = "bound" if lic.bound_device_fingerprint else "unused"
        event_type = "enable"
        msg = reason.strip() or "管理员恢复启用密钥"
    else:
        lic.status = "disabled"
        event_type = "disable"
        msg = reason.strip() or "管理员停用密钥"

    db.add(
        LicenseEvent(
            license_id=lic.id,
            event_type=event_type,
            device_fingerprint=lic.bound_device_fingerprint or "",
            device_name=lic.bound_device_name,
            ip=ip,
            message=msg,
        )
    )
    return lic


def _transfer_license_ownership(
    db: Session,
    lic: LicenseKey,
    *,
    old_owner: int | None,
    new_owner: int | None,
) -> None:
    """将密钥及其历史采集/迁移记录平滑迁移到新归属账号（遇到目标账号已有同场演出时保留目标账号原记录）。"""
    lic.owner_user_id = new_owner
    db.execute(
        update(CloudCrawlRun)
        .where(CloudCrawlRun.license_id == lic.id)
        .values(owner_user_id=new_owner)
    )
    db.execute(
        update(MigrationJob)
        .where(MigrationJob.license_id == lic.id)
        .values(owner_user_id=new_owner)
    )

    if old_owner == new_owner:
        return

    owner_clause = (
        CloudShow.owner_user_id.is_(None)
        if old_owner is None
        else CloudShow.owner_user_id == old_owner
    )
    show_rows = (
        db.execute(
            select(CloudShow).where(
                CloudShow.last_license_id == lic.id,
                owner_clause,
            )
        )
        .scalars()
        .all()
    )
    if not show_rows:
        return

    moved_pairs: set[tuple[str, str]] = set()
    id_renames: list[tuple[str, str]] = []
    for row in show_rows:
        canonical = canonical_show_id(row)
        new_id = scoped_show_key(new_owner, canonical)
        if new_id == row.id:
            row.owner_user_id = new_owner
            row.show_id = canonical
            moved_pairs.add((row.source, row.source_id))
            continue
        if db.get(CloudShow, new_id) is not None:
            continue
        old_id = row.id
        db.execute(
            update(CloudShow)
            .where(CloudShow.id == old_id)
            .values(id=new_id, owner_user_id=new_owner, show_id=canonical)
        )
        id_renames.append((old_id, new_id))
        moved_pairs.add((row.source, row.source_id))

    if id_renames:
        db.flush()
        for old_id, new_id in id_renames:
            db.execute(
                update(MigrationChange)
                .where(
                    MigrationChange.entity == "shows",
                    MigrationChange.record_id == old_id,
                )
                .values(record_id=new_id)
            )
        db.expire_all()

    raw_old_clause = (
        CloudRawItem.owner_user_id.is_(None)
        if old_owner is None
        else CloudRawItem.owner_user_id == old_owner
    )
    raw_new_clause = (
        CloudRawItem.owner_user_id.is_(None)
        if new_owner is None
        else CloudRawItem.owner_user_id == new_owner
    )
    for source, source_id in moved_pairs:
        target_exists = db.execute(
            select(CloudRawItem.id).where(
                raw_new_clause,
                CloudRawItem.source == source,
                CloudRawItem.source_id == source_id,
            )
        ).first()
        if target_exists is not None:
            continue
        old_raw = db.execute(
            select(CloudRawItem).where(
                raw_old_clause,
                CloudRawItem.source == source,
                CloudRawItem.source_id == source_id,
            )
        ).scalar_one_or_none()
        if old_raw is None:
            continue
        remaining_old = db.execute(
            select(CloudShow.id).where(
                owner_clause,
                CloudShow.source == source,
                CloudShow.source_id == source_id,
            ).limit(1)
        ).first()
        if remaining_old is None:
            old_raw.owner_user_id = new_owner
        else:
            db.add(
                CloudRawItem(
                    owner_user_id=new_owner,
                    source=old_raw.source,
                    source_id=old_raw.source_id,
                    title=old_raw.title,
                    payload=dict(old_raw.payload or {}),
                    crawled_at=old_raw.crawled_at,
                )
            )


def update_license_meta(
    db: Session,
    *,
    license_id: int,
    label: str | None = None,
    remark: str | None = None,
    expires_at: datetime | str | None = None,
    update_expires_at: bool = False,
    owner_user_id: int | None = None,
    update_owner: bool = False,
) -> LicenseKey:
    """仅允许修改标签、备注、到期时间与归属账号；不可修改设备绑定。"""
    lic = db.get(LicenseKey, license_id)
    if lic is None:
        raise HTTPException(status_code=404, detail="密钥不存在")
    if label is not None:
        lic.label = label.strip()[:120]
    if remark is not None:
        lic.remark = remark.strip()
    if update_expires_at:
        lic.expires_at = to_naive_utc(expires_at)
    if update_owner:
        if owner_user_id is None:
            raise HTTPException(status_code=400, detail="必须指定有效的归属账号")
        if db.get(AdminUser, owner_user_id) is None:
            raise HTTPException(status_code=400, detail="指定的归属账号不存在")
        old_owner = lic.owner_user_id
        if old_owner != owner_user_id:
            db.flush()
            _transfer_license_ownership(
                db, lic, old_owner=old_owner, new_owner=owner_user_id
            )
            lic = db.get(LicenseKey, license_id) or lic
    return lic


def revoke_license(
    db: Session,
    *,
    license_id: int,
    reason: str = "",
    ip: str = "",
) -> LicenseKey:
    """永久吊销密钥（保留历史绑定记录审计，如需换机请另行签发新密钥）。"""
    lic = db.get(LicenseKey, license_id)
    if lic is None:
        raise HTTPException(status_code=404, detail="密钥不存在")
    if lic.status == "revoked":
        return lic
    lic.status = "revoked"
    lic.revoked_at = utc_now()
    lic.revoke_reason = reason.strip() or "管理员吊销"
    db.add(
        LicenseEvent(
            license_id=lic.id,
            event_type="revoke",
            device_fingerprint=lic.bound_device_fingerprint or "",
            device_name=lic.bound_device_name,
            ip=ip,
            message=lic.revoke_reason,
        )
    )
    return lic
