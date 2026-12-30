"""FastAPI 依赖注入：数据库会话、RBAC 管理员鉴权、权限码守卫与桌面端强联网密钥鉴权。"""

from __future__ import annotations

from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import Any

import jwt
from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.clock import utc_now
from server.db import get_db_manager
from server.models import (
    AdminAuditLog,
    AdminMenu,
    AdminRole,
    AdminUser,
    LicenseEvent,
    LicenseKey,
)
from server.security import decode_jwt


def get_db() -> Generator[Session, None, None]:
    yield from get_db_manager().session()


def _extract_bearer(authorization: str | None) -> str:
    if not authorization:
        raise HTTPException(status_code=401, detail="缺少认证令牌")
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(status_code=401, detail="认证令牌格式无效")
    return parts[1].strip()


def client_ip_from(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    if forwarded:
        return forwarded[:64]
    return (request.client.host if request.client else "")[:64]


@dataclass
class AdminPrincipal:
    user: AdminUser
    role_codes: list[str]
    permission_codes: set[str]

    @property
    def can_view_all_data(self) -> bool:
        return bool(self.user.is_superuser or "super_admin" in self.role_codes)

    def effective_owner_id(self, requested_owner_id: int | None = None) -> int | None:
        """返回当前请求的数据归属范围：超管可查看全部或按指定账号筛选，普通账号强制限定为本人。"""
        if self.can_view_all_data:
            return requested_owner_id
        if requested_owner_id is not None and requested_owner_id != self.user.id:
            raise HTTPException(status_code=403, detail="无权查看其他账号的数据")
        return self.user.id


def get_default_superuser_id(db: Session) -> int | None:
    uid = db.scalar(
        select(AdminUser.id)
        .where(AdminUser.is_superuser.is_(True))
        .order_by(AdminUser.id.asc())
        .limit(1)
    )
    if uid is not None:
        return int(uid)
    fallback = db.scalar(select(AdminUser.id).order_by(AdminUser.id.asc()).limit(1))
    return int(fallback) if fallback is not None else None


def resolve_license_owner_id(db: Session, lic: LicenseKey) -> int | None:
    if lic.owner_user_id is not None:
        return lic.owner_user_id
    if lic.created_by is not None:
        return lic.created_by
    return get_default_superuser_id(db)


def load_admin_principal(db: Session, user_id: int) -> AdminPrincipal:
    stmt = (
        select(AdminUser)
        .where(AdminUser.id == user_id)
        .options(selectinload(AdminUser.roles).selectinload(AdminRole.menus))
    )
    user = db.execute(stmt).scalar_one_or_none()
    if user is None or user.status != 1:
        raise HTTPException(status_code=401, detail="管理员账号不存在或已禁用")

    active_roles = [r for r in user.roles if r.status == 1]
    role_codes = sorted({r.code for r in active_roles})
    if user.is_superuser:
        all_codes = db.execute(
            select(AdminMenu.auth_code).where(
                AdminMenu.status == 1, AdminMenu.auth_code != ""
            )
        ).scalars().all()
        permission_codes = {code for code in all_codes if code}
        if "super_admin" not in role_codes:
            role_codes.insert(0, "super_admin")
    else:
        permission_codes = {
            menu.auth_code
            for role in active_roles
            for menu in role.menus
            if menu.status == 1 and menu.auth_code
        }
    return AdminPrincipal(
        user=user,
        role_codes=role_codes,
        permission_codes=permission_codes,
    )


def get_current_admin(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> AdminPrincipal:
    token = _extract_bearer(authorization)
    try:
        payload = decode_jwt(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="登录状态已过期，请重新登录") from exc
    if payload.get("kind") != "admin_access":
        raise HTTPException(status_code=401, detail="无效的管理员令牌类型")
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="无效的管理员身份") from exc
    return load_admin_principal(db, user_id)


def require_permission(auth_code: str) -> Callable[..., AdminPrincipal]:
    def _checker(principal: AdminPrincipal = Depends(get_current_admin)) -> AdminPrincipal:
        if principal.user.is_superuser:
            return principal
        if auth_code not in principal.permission_codes:
            raise HTTPException(
                status_code=403,
                detail=f"缺少所需操作权限: {auth_code}",
            )
        return principal

    return _checker


def require_super_admin(
    principal: AdminPrincipal = Depends(get_current_admin),
) -> AdminPrincipal:
    """授权签发与生命周期变更仅允许超级管理员。"""
    if not principal.can_view_all_data:
        raise HTTPException(status_code=403, detail="仅超级管理员可操作授权密钥")
    return principal


def record_audit(
    db: Session,
    principal: AdminPrincipal | None,
    *,
    action: str,
    target_type: str = "",
    target_id: str = "",
    detail: dict[str, Any] | None = None,
    ip: str = "",
) -> None:
    db.add(
        AdminAuditLog(
            admin_id=principal.user.id if principal else None,
            username=principal.user.username if principal else "",
            action=action,
            target_type=target_type,
            target_id=str(target_id),
            detail=detail or {},
            ip=ip,
        )
    )


@dataclass
class ClientLicenseContext:
    license: LicenseKey
    device_fingerprint: str
    owner_user_id: int | None


def get_current_client_license(
    request: Request,
    authorization: str | None = Header(default=None),
    x_device_fingerprint: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> ClientLicenseContext:
    """强联网校验：每次桌面端请求云端接口时实时回查数据库密钥状态、到期时间与绑定设备。"""
    token = _extract_bearer(authorization)
    try:
        payload = decode_jwt(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="桌面授权会话已过期，请重新校验密钥") from exc
    if payload.get("kind") != "client_license":
        raise HTTPException(status_code=401, detail="无效的客户端授权令牌")

    try:
        license_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="无效的密钥标识") from exc
    token_fp = str(payload.get("device_fingerprint") or "").strip()
    header_fp = (x_device_fingerprint or "").strip()
    if not token_fp or (header_fp and header_fp != token_fp):
        raise HTTPException(status_code=403, detail="设备硬件指纹不匹配，拒绝访问")

    lic = db.get(LicenseKey, license_id)
    if lic is None:
        raise HTTPException(status_code=403, detail="授权密钥不存在")

    now = utc_now()
    ip = client_ip_from(request)
    if lic.status == "revoked":
        raise HTTPException(status_code=403, detail="该密钥已被永久吊销，请联系管理员重新签发")
    if lic.status == "disabled":
        raise HTTPException(status_code=403, detail="该密钥已被停用，请联系管理员")
    if lic.status != "bound" or not lic.bound_device_fingerprint:
        raise HTTPException(status_code=403, detail="密钥尚未完成本机绑定激活")
    if lic.bound_device_fingerprint != token_fp:
        db.add(
            LicenseEvent(
                license_id=lic.id,
                event_type="reject_other_device",
                device_fingerprint=token_fp,
                ip=ip,
                message="会话设备指纹与绑定设备不一致",
            )
        )
        db.commit()
        raise HTTPException(status_code=403, detail="该密钥已绑定其他设备，禁止跨设备使用")
    if lic.expires_at is not None and lic.expires_at <= now:
        raise HTTPException(status_code=403, detail="该密钥已过期，请联系管理员续期或重新签发")

    lic.last_seen_at = now
    if ip:
        lic.last_ip = ip
    owner_user_id = resolve_license_owner_id(db, lic)
    if lic.owner_user_id is None and owner_user_id is not None:
        lic.owner_user_id = owner_user_id
    db.commit()
    return ClientLicenseContext(
        license=lic,
        device_fingerprint=token_fp,
        owner_user_id=owner_user_id,
    )
