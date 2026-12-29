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
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from server.models import LicenseEvent, LicenseKey
from server.security import (
    create_client_license_token,
    generate_license_key,
    hash_license_key,
    mask_license_key,
    normalize_license_key,
)
from server.services import release_service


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


def serialize_license(lic: LicenseKey, now: datetime | None = None) -> dict[str, Any]:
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
        "createdBy": lic.created_by,
        "createdAt": lic.created_at.isoformat(),
        "updatedAt": lic.updated_at.isoformat(),
        "unbindable": False,
    }


def batch_create_licenses(
    db: Session,
    *,
    count: int,
    label: str = "",
    remark: str = "",
    expires_at: datetime | str | None = None,
    created_by: int | None = None,
) -> list[dict[str, Any]]:
    if count < 1 or count > 200:
        raise HTTPException(status_code=400, detail="单次批量签发数量需在 1 ~ 200 之间")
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
            created_by=created_by,
        )
        db.add(lic)
        db.flush()
        item = serialize_license(lic)
        item["plaintextKey"] = raw_key
        results.append(item)
    return results


def list_licenses(
    db: Session,
    *,
    keyword: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    now = utc_now()
    stmt = select(LicenseKey)
    count_stmt = select(func.count(LicenseKey.id))
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        cond = or_(
            LicenseKey.key_mask.ilike(kw),
            LicenseKey.label.ilike(kw),
            LicenseKey.remark.ilike(kw),
            LicenseKey.bound_device_name.ilike(kw),
            LicenseKey.bound_device_fingerprint.ilike(kw),
            LicenseKey.last_ip.ilike(kw),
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
    return {
        "items": [serialize_license(r, now) for r in rows],
        "total": total,
        "page": page,
        "pageSize": page_size,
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


def update_license_meta(
    db: Session,
    *,
    license_id: int,
    label: str | None = None,
    remark: str | None = None,
    expires_at: datetime | str | None = None,
    update_expires_at: bool = False,
) -> LicenseKey:
    """仅允许修改标签、备注与到期时间；不可修改设备绑定。"""
    lic = db.get(LicenseKey, license_id)
    if lic is None:
        raise HTTPException(status_code=404, detail="密钥不存在")
    if label is not None:
        lic.label = label.strip()[:120]
    if remark is not None:
        lic.remark = remark.strip()
    if update_expires_at:
        lic.expires_at = to_naive_utc(expires_at)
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
