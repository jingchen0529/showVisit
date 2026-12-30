"""后台认证与动态路由接口（对齐 vue-vben-admin v5 后端权限协议）。"""

from __future__ import annotations

from typing import Any

import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.clock import utc_now
from server.deps import (
    AdminPrincipal,
    client_ip_from,
    get_current_admin,
    get_db,
    load_admin_principal,
    record_audit,
)
from server.models import AdminMenu, AdminRole, AdminUser
from server.responses import vben_ok
from server.security import (
    create_admin_access_token,
    create_admin_refresh_token,
    decode_jwt,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/api/admin", tags=["admin-auth"])


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    refreshToken: str | None = None


class ChangePasswordRequest(BaseModel):
    oldPassword: str = Field(..., min_length=1, max_length=128)
    newPassword: str = Field(..., min_length=6, max_length=128)


@router.post("/auth/login")
def admin_login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    username = body.username.strip()
    user = db.execute(
        select(AdminUser)
        .where(AdminUser.username == username)
        .options(selectinload(AdminUser.roles))
    ).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    if user.status != 1:
        raise HTTPException(status_code=403, detail="该管理员账号已被禁用")

    user.last_login_at = utc_now()
    access_token = create_admin_access_token(user.id, user.username)
    refresh_token = create_admin_refresh_token(user.id, user.username)
    principal = load_admin_principal(db, user.id)
    record_audit(
        db,
        principal,
        action="admin.login",
        target_type="admin_user",
        target_id=str(user.id),
        detail={"username": user.username},
        ip=client_ip_from(request),
    )
    db.commit()

    response.set_cookie(
        key="daxi_refresh_token",
        value=refresh_token,
        httponly=True,
        samesite="lax",
        max_age=7 * 24 * 3600,
    )
    return vben_ok(
        {
            "accessToken": access_token,
            "refreshToken": refresh_token,
            "userId": str(user.id),
            "username": user.username,
            "realName": user.real_name or user.username,
            "roles": principal.role_codes,
        }
    )


@router.post("/auth/refresh")
def admin_refresh(
    body: RefreshRequest | None = None,
    daxi_refresh_token: str | None = Cookie(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    token = (body.refreshToken if body else None) or daxi_refresh_token
    if not token:
        raise HTTPException(status_code=401, detail="缺少刷新令牌")
    try:
        payload = decode_jwt(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="刷新令牌已过期，请重新登录") from exc
    if payload.get("kind") != "admin_refresh":
        raise HTTPException(status_code=401, detail="无效的刷新令牌")
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="无效的管理员身份") from exc

    principal = load_admin_principal(db, user_id)
    new_access_token = create_admin_access_token(
        principal.user.id, principal.user.username
    )
    return vben_ok({"accessToken": new_access_token, "data": new_access_token})


@router.post("/auth/logout")
def admin_logout(response: Response) -> dict[str, Any]:
    response.delete_cookie("daxi_refresh_token")
    return vben_ok(None, message="已退出登录")


@router.post("/auth/change-password")
def admin_change_password(
    body: ChangePasswordRequest,
    request: Request,
    principal: AdminPrincipal = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = principal.user
    if not verify_password(body.oldPassword, user.password_hash):
        raise HTTPException(status_code=400, detail="当前原密码输入不正确")
    if body.oldPassword == body.newPassword:
        raise HTTPException(status_code=400, detail="新密码不能与原密码相同")
    user.password_hash = hash_password(body.newPassword)
    record_audit(
        db,
        principal,
        action="admin.change_password",
        target_type="admin_user",
        target_id=str(user.id),
        detail={"username": user.username},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok({"updated": True}, message="登录密码修改成功")


@router.get("/auth/codes")
def admin_codes(
    principal: AdminPrincipal = Depends(get_current_admin),
) -> dict[str, Any]:
    return vben_ok(sorted(principal.permission_codes))


@router.get("/user/info")
def admin_user_info(
    principal: AdminPrincipal = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = principal.user
    # 默认首页取该用户可访问的第一个 menu 节点，若包含大盘则优先大盘
    accessible_menus = _collect_accessible_menus(db, principal)
    home_path = "/dashboard/overview"
    menu_paths = [m.path for m in accessible_menus if m.type == "menu" and m.path]
    if home_path not in menu_paths and menu_paths:
        home_path = menu_paths[0]
    return vben_ok(
        {
            "userId": str(user.id),
            "username": user.username,
            "realName": user.real_name or user.username,
            "avatar": user.avatar,
            "email": user.email,
            "phone": user.phone,
            "desc": user.remark,
            "homePath": home_path,
            "isSuperuser": user.is_superuser,
            "canViewAllData": principal.can_view_all_data,
            "roles": principal.role_codes,
            "roleNames": [r.name for r in user.roles if r.status == 1] or (["超级管理员"] if user.is_superuser else []),
            "permissions": sorted(principal.permission_codes),
        }
    )


def _collect_accessible_menus(
    db: Session, principal: AdminPrincipal
) -> list[AdminMenu]:
    all_active = (
        db.execute(
            select(AdminMenu)
            .where(AdminMenu.status == 1, AdminMenu.type.in_(["catalog", "menu"]))
            .order_by(AdminMenu.sort_order.asc(), AdminMenu.id.asc())
        )
        .scalars()
        .all()
    )
    if principal.user.is_superuser:
        return list(all_active)

    by_id = {m.id: m for m in all_active}
    role_menu_ids: set[int] = set()
    for role in principal.user.roles:
        if role.status != 1:
            continue
        for menu in role.menus:
            if menu.status == 1:
                role_menu_ids.add(menu.id)

    # 仅保留角色拥有的菜单节点，并向上补齐父级目录节点保证侧栏树完整
    included_ids: set[int] = set()
    for mid in role_menu_ids:
        cur = by_id.get(mid)
        while cur is not None:
            included_ids.add(cur.id)
            cur = by_id.get(cur.parent_id) if cur.parent_id else None

    # 过滤掉没有任何可见页面子节点的空目录
    children_map: dict[int | None, list[AdminMenu]] = {}
    for m in all_active:
        if m.id in included_ids:
            children_map.setdefault(m.parent_id, []).append(m)

    def _has_leaf_menu(node: AdminMenu) -> bool:
        if node.type == "menu":
            return True
        return any(_has_leaf_menu(ch) for ch in children_map.get(node.id, []))

    return [m for m in all_active if m.id in included_ids and _has_leaf_menu(m)]


def _build_vben_route_tree(menus: list[AdminMenu]) -> list[dict[str, Any]]:
    children_map: dict[int | None, list[AdminMenu]] = {}
    valid_ids = {m.id for m in menus}
    for m in menus:
        pid = m.parent_id if m.parent_id in valid_ids else None
        children_map.setdefault(pid, []).append(m)

    for items in children_map.values():
        items.sort(key=lambda item: (item.sort_order, item.id))

    def _to_route(node: AdminMenu) -> dict[str, Any]:
        meta: dict[str, Any] = {
            "title": node.title,
            "order": node.sort_order,
            "keepAlive": bool(node.keep_alive),
        }
        if node.icon:
            meta["icon"] = node.icon
        if node.hidden:
            meta["hideInMenu"] = True
        if isinstance(node.meta_json, dict):
            meta.update(node.meta_json)

        route: dict[str, Any] = {
            "name": node.name,
            "path": node.path,
            "component": node.component or ("BasicLayout" if node.type == "catalog" else ""),
            "meta": meta,
        }
        if node.redirect:
            route["redirect"] = node.redirect

        child_nodes = children_map.get(node.id, [])
        if child_nodes:
            route["children"] = [_to_route(ch) for ch in child_nodes]
            if node.type == "catalog" and not route.get("redirect"):
                route["redirect"] = child_nodes[0].path
        return route

    return [_to_route(root) for root in children_map.get(None, [])]


@router.get("/menu/all")
def admin_menu_all(
    principal: AdminPrincipal = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    menus = _collect_accessible_menus(db, principal)
    return vben_ok(_build_vben_route_tree(menus))
