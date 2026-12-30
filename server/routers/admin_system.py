"""后台 RBAC 系统管理路由：管理员、角色与权限、动态菜单树与操作审计日志。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from server.deps import (
    AdminPrincipal,
    client_ip_from,
    get_current_admin,
    get_db,
    record_audit,
    require_permission,
)
from server.models import AdminAuditLog, AdminMenu, AdminRole, AdminUser
from server.responses import vben_ok
from server.security import hash_password

router = APIRouter(prefix="/api/admin/system", tags=["admin-system"])


def _fmt_dt(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _serialize_user(user: AdminUser) -> dict[str, Any]:
    return {
        "id": user.id,
        "username": user.username,
        "realName": user.real_name,
        "email": user.email,
        "phone": user.phone,
        "avatar": user.avatar,
        "status": user.status,
        "isSuperuser": user.is_superuser,
        "remark": user.remark,
        "roleIds": [r.id for r in user.roles],
        "roleCodes": [r.code for r in user.roles],
        "roleNames": [r.name for r in user.roles],
        "lastLoginAt": _fmt_dt(user.last_login_at),
        "createdAt": _fmt_dt(user.created_at),
        "updatedAt": _fmt_dt(user.updated_at),
    }


def _serialize_role(role: AdminRole, user_count: int = 0) -> dict[str, Any]:
    return {
        "id": role.id,
        "code": role.code,
        "name": role.name,
        "status": role.status,
        "remark": role.remark,
        "menuIds": [m.id for m in role.menus],
        "userCount": user_count,
        "createdAt": _fmt_dt(role.created_at),
        "updatedAt": _fmt_dt(role.updated_at),
    }


def _serialize_menu(menu: AdminMenu) -> dict[str, Any]:
    return {
        "id": menu.id,
        "parentId": menu.parent_id,
        "type": menu.type,
        "name": menu.name,
        "title": menu.title,
        "path": menu.path,
        "component": menu.component,
        "redirect": menu.redirect,
        "icon": menu.icon,
        "authCode": menu.auth_code,
        "sortOrder": menu.sort_order,
        "status": menu.status,
        "hidden": menu.hidden,
        "keepAlive": menu.keep_alive,
        "metaJson": menu.meta_json or {},
        "createdAt": _fmt_dt(menu.created_at),
        "updatedAt": _fmt_dt(menu.updated_at),
    }


def _build_menu_tree(menus: list[AdminMenu]) -> list[dict[str, Any]]:
    by_parent: dict[int | None, list[AdminMenu]] = {}
    valid_ids = {m.id for m in menus}
    for m in menus:
        pid = m.parent_id if m.parent_id in valid_ids else None
        by_parent.setdefault(pid, []).append(m)
    for items in by_parent.values():
        items.sort(key=lambda item: (item.sort_order, item.id))

    def _visit(node: AdminMenu) -> dict[str, Any]:
        row = _serialize_menu(node)
        children = [_visit(ch) for ch in by_parent.get(node.id, [])]
        if children:
            row["children"] = children
        return row

    return [_visit(root) for root in by_parent.get(None, [])]


# ---------------------------------------------------------------------------
# 1. 管理员管理
# ---------------------------------------------------------------------------


class AdminUserCreate(BaseModel):
    username: str = Field(..., min_length=2, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)
    realName: str = Field(default="", max_length=100)
    email: str = Field(default="", max_length=120)
    phone: str = Field(default="", max_length=32)
    status: int = Field(default=1, ge=0, le=1)
    isSuperuser: bool = False
    remark: str = ""
    roleIds: list[int] = Field(default_factory=list)


class AdminUserUpdate(BaseModel):
    realName: str | None = Field(default=None, max_length=100)
    email: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    status: int | None = Field(default=None, ge=0, le=1)
    isSuperuser: bool | None = None
    remark: str | None = None
    roleIds: list[int] | None = None
    password: str | None = Field(default=None, min_length=6, max_length=128)


class ResetPasswordRequest(BaseModel):
    password: str = Field(..., min_length=6, max_length=128)


@router.get("/users/options")
def list_user_options(
    principal: AdminPrincipal = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """账号归属下拉选项：超级管理员可查看全部账号，普通账号仅返回本人。"""
    if principal.can_view_all_data:
        rows = (
            db.execute(select(AdminUser).order_by(AdminUser.id.asc()))
            .scalars()
            .all()
        )
    else:
        rows = [principal.user]
    return vben_ok(
        [
            {
                "id": u.id,
                "username": u.username,
                "realName": u.real_name,
                "status": u.status,
                "isSuperuser": u.is_superuser,
            }
            for u in rows
        ]
    )


@router.get("/users")
def list_admin_users(
    keyword: str | None = Query(default=None),
    status: int | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=20, ge=1, le=200),
    _principal: AdminPrincipal = Depends(require_permission("system:user:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(AdminUser).options(selectinload(AdminUser.roles))
    count_stmt = select(func.count(AdminUser.id))
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        cond = or_(
            AdminUser.username.ilike(kw),
            AdminUser.real_name.ilike(kw),
            AdminUser.email.ilike(kw),
            AdminUser.phone.ilike(kw),
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if status is not None:
        stmt = stmt.where(AdminUser.status == status)
        count_stmt = count_stmt.where(AdminUser.status == status)

    total = int(db.scalar(count_stmt) or 0)
    rows = (
        db.execute(
            stmt.order_by(AdminUser.id.asc())
            .offset((page - 1) * pageSize)
            .limit(pageSize)
        )
        .scalars()
        .all()
    )
    return vben_ok(
        {
            "items": [_serialize_user(u) for u in rows],
            "total": total,
            "page": page,
            "pageSize": pageSize,
        }
    )


@router.post("/users")
def create_admin_user(
    body: AdminUserCreate,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("system:user:create")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    username = body.username.strip()
    exists = db.execute(
        select(AdminUser).where(AdminUser.username == username)
    ).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(status_code=400, detail=f"管理员用户名已存在: {username}")

    if body.isSuperuser and not principal.user.is_superuser:
        raise HTTPException(status_code=403, detail="仅超级管理员可授予超级管理员身份")

    roles: list[AdminRole] = []
    if body.roleIds:
        roles = list(
            db.execute(select(AdminRole).where(AdminRole.id.in_(body.roleIds)))
            .scalars()
            .all()
        )

    user = AdminUser(
        username=username,
        password_hash=hash_password(body.password),
        real_name=body.realName.strip(),
        email=body.email.strip(),
        phone=body.phone.strip(),
        status=body.status,
        is_superuser=body.isSuperuser,
        remark=body.remark.strip(),
        roles=roles,
    )
    db.add(user)
    db.flush()
    record_audit(
        db,
        principal,
        action="system.user.create",
        target_type="admin_user",
        target_id=str(user.id),
        detail={"username": user.username, "roleIds": [r.id for r in roles]},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(_serialize_user(user), message="管理员已创建")


@router.put("/users/{user_id}")
def update_admin_user(
    user_id: int,
    body: AdminUserUpdate,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("system:user:edit")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = db.execute(
        select(AdminUser)
        .where(AdminUser.id == user_id)
        .options(selectinload(AdminUser.roles))
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="管理员不存在")

    if user.id == principal.user.id and body.status == 0:
        raise HTTPException(status_code=400, detail="不能禁用当前登录账号")
    if user.is_superuser and not principal.user.is_superuser:
        raise HTTPException(status_code=403, detail="无权修改超级管理员账号")
    if body.isSuperuser is not None and body.isSuperuser != user.is_superuser:
        if not principal.user.is_superuser:
            raise HTTPException(status_code=403, detail="仅超级管理员可变更超管标识")
        if user.id == principal.user.id and not body.isSuperuser:
            raise HTTPException(status_code=400, detail="不能取消自身的超级管理员权限")
        user.is_superuser = body.isSuperuser

    if body.realName is not None:
        user.real_name = body.realName.strip()
    if body.email is not None:
        user.email = body.email.strip()
    if body.phone is not None:
        user.phone = body.phone.strip()
    if body.status is not None:
        user.status = body.status
    if body.remark is not None:
        user.remark = body.remark.strip()
    if body.password:
        user.password_hash = hash_password(body.password)
    if body.roleIds is not None:
        roles = list(
            db.execute(select(AdminRole).where(AdminRole.id.in_(body.roleIds)))
            .scalars()
            .all()
        )
        user.roles = roles

    record_audit(
        db,
        principal,
        action="system.user.update",
        target_type="admin_user",
        target_id=str(user.id),
        detail={"username": user.username, "status": user.status, "roleIds": [r.id for r in user.roles]},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(_serialize_user(user), message="管理员信息已更新")


@router.post("/users/{user_id}/reset-password")
def reset_admin_password(
    user_id: int,
    body: ResetPasswordRequest,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("system:user:reset_password")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = db.get(AdminUser, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="管理员不存在")
    if user.is_superuser and not principal.user.is_superuser:
        raise HTTPException(status_code=403, detail="无权重置超级管理员密码")
    user.password_hash = hash_password(body.password)
    record_audit(
        db,
        principal,
        action="system.user.reset_password",
        target_type="admin_user",
        target_id=str(user.id),
        detail={"username": user.username},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok({"id": user.id}, message="密码已重置")


@router.delete("/users/{user_id}")
def delete_admin_user(
    user_id: int,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("system:user:delete")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = db.get(AdminUser, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="管理员不存在")
    if user.id == principal.user.id:
        raise HTTPException(status_code=400, detail="不能删除当前登录账号")
    if user.is_superuser:
        raise HTTPException(status_code=400, detail="超级管理员账号禁止直接删除")

    username = user.username
    db.delete(user)
    record_audit(
        db,
        principal,
        action="system.user.delete",
        target_type="admin_user",
        target_id=str(user_id),
        detail={"username": username},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok({"deleted": True, "id": user_id}, message="管理员已删除")


# ---------------------------------------------------------------------------
# 2. 角色与权限管理
# ---------------------------------------------------------------------------


class AdminRoleCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=1, max_length=100)
    status: int = Field(default=1, ge=0, le=1)
    remark: str = ""
    menuIds: list[int] = Field(default_factory=list)


class AdminRoleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    status: int | None = Field(default=None, ge=0, le=1)
    remark: str | None = None
    menuIds: list[int] | None = None


@router.get("/roles/options")
def list_role_options(
    principal: AdminPrincipal = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not principal.user.is_superuser and not (
        {"system:user:list", "system:user:create", "system:user:edit", "system:role:list"}
        & principal.permission_codes
    ):
        raise HTTPException(status_code=403, detail="缺少查看角色选项权限")
    roles = (
        db.execute(select(AdminRole).order_by(AdminRole.id.asc())).scalars().all()
    )
    return vben_ok(
        [{"id": r.id, "code": r.code, "name": r.name, "status": r.status} for r in roles]
    )


@router.get("/roles")
def list_admin_roles(
    keyword: str | None = Query(default=None),
    status: int | None = Query(default=None),
    _principal: AdminPrincipal = Depends(require_permission("system:role:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(AdminRole).options(
        selectinload(AdminRole.menus), selectinload(AdminRole.users)
    )
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        stmt = stmt.where(
            or_(AdminRole.code.ilike(kw), AdminRole.name.ilike(kw))
        )
    if status is not None:
        stmt = stmt.where(AdminRole.status == status)
    roles = db.execute(stmt.order_by(AdminRole.id.asc())).scalars().all()
    return vben_ok(
        {
            "items": [_serialize_role(r, len(r.users)) for r in roles],
            "total": len(roles),
        }
    )


@router.post("/roles")
def create_admin_role(
    body: AdminRoleCreate,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("system:role:create")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    code = body.code.strip()
    exists = db.execute(
        select(AdminRole).where(AdminRole.code == code)
    ).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(status_code=400, detail=f"角色标识已存在: {code}")

    menus: list[AdminMenu] = []
    if body.menuIds:
        menus = list(
            db.execute(select(AdminMenu).where(AdminMenu.id.in_(body.menuIds)))
            .scalars()
            .all()
        )
    role = AdminRole(
        code=code,
        name=body.name.strip(),
        status=body.status,
        remark=body.remark.strip(),
        menus=menus,
    )
    db.add(role)
    db.flush()
    record_audit(
        db,
        principal,
        action="system.role.create",
        target_type="admin_role",
        target_id=str(role.id),
        detail={"code": role.code, "menuCount": len(menus)},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(_serialize_role(role, 0), message="角色已创建")


@router.put("/roles/{role_id}")
def update_admin_role(
    role_id: int,
    body: AdminRoleUpdate,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("system:role:edit")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    role = db.execute(
        select(AdminRole)
        .where(AdminRole.id == role_id)
        .options(selectinload(AdminRole.menus), selectinload(AdminRole.users))
    ).scalar_one_or_none()
    if role is None:
        raise HTTPException(status_code=404, detail="角色不存在")
    if role.code == "super_admin" and body.status == 0:
        raise HTTPException(status_code=400, detail="内置超级管理员角色不能停用")

    if body.name is not None:
        role.name = body.name.strip()
    if body.status is not None:
        role.status = body.status
    if body.remark is not None:
        role.remark = body.remark.strip()
    if body.menuIds is not None:
        role.menus = list(
            db.execute(select(AdminMenu).where(AdminMenu.id.in_(body.menuIds)))
            .scalars()
            .all()
        )

    record_audit(
        db,
        principal,
        action="system.role.update",
        target_type="admin_role",
        target_id=str(role.id),
        detail={"code": role.code, "menuCount": len(role.menus), "status": role.status},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(_serialize_role(role, len(role.users)), message="角色已更新")


@router.delete("/roles/{role_id}")
def delete_admin_role(
    role_id: int,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("system:role:delete")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    role = db.execute(
        select(AdminRole)
        .where(AdminRole.id == role_id)
        .options(selectinload(AdminRole.users))
    ).scalar_one_or_none()
    if role is None:
        raise HTTPException(status_code=404, detail="角色不存在")
    if role.code == "super_admin":
        raise HTTPException(status_code=400, detail="内置超级管理员角色禁止删除")
    if role.users:
        raise HTTPException(
            status_code=400,
            detail=f"该角色仍绑定 {len(role.users)} 位管理员，请先调整管理员角色后再删除",
        )

    code = role.code
    db.delete(role)
    record_audit(
        db,
        principal,
        action="system.role.delete",
        target_type="admin_role",
        target_id=str(role_id),
        detail={"code": code},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok({"deleted": True, "id": role_id}, message="角色已删除")


# ---------------------------------------------------------------------------
# 3. 动态菜单与按钮权限树管理
# ---------------------------------------------------------------------------


class AdminMenuCreate(BaseModel):
    parentId: int | None = None
    type: str = Field(default="menu", pattern="^(catalog|menu|button)$")
    name: str = Field(..., min_length=1, max_length=100)
    title: str = Field(..., min_length=1, max_length=100)
    path: str = Field(default="", max_length=255)
    component: str = Field(default="", max_length=255)
    redirect: str = Field(default="", max_length=255)
    icon: str = Field(default="", max_length=100)
    authCode: str = Field(default="", max_length=120)
    sortOrder: int = 0
    status: int = Field(default=1, ge=0, le=1)
    hidden: bool = False
    keepAlive: bool = True
    metaJson: dict[str, Any] = Field(default_factory=dict)


class AdminMenuUpdate(BaseModel):
    parentId: int | None = None
    type: str | None = Field(default=None, pattern="^(catalog|menu|button)$")
    name: str | None = Field(default=None, min_length=1, max_length=100)
    title: str | None = Field(default=None, min_length=1, max_length=100)
    path: str | None = Field(default=None, max_length=255)
    component: str | None = Field(default=None, max_length=255)
    redirect: str | None = Field(default=None, max_length=255)
    icon: str | None = Field(default=None, max_length=100)
    authCode: str | None = Field(default=None, max_length=120)
    sortOrder: int | None = None
    status: int | None = Field(default=None, ge=0, le=1)
    hidden: bool | None = None
    keepAlive: bool | None = None
    metaJson: dict[str, Any] | None = None


@router.get("/menus/tree")
def list_menu_tree_for_roles(
    principal: AdminPrincipal = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not principal.user.is_superuser and not (
        {"system:menu:list", "system:role:list", "system:role:create", "system:role:edit"}
        & principal.permission_codes
    ):
        raise HTTPException(status_code=403, detail="缺少查看权限树权限")
    menus = (
        db.execute(
            select(AdminMenu).order_by(AdminMenu.sort_order.asc(), AdminMenu.id.asc())
        )
        .scalars()
        .all()
    )
    return vben_ok(_build_menu_tree(list(menus)))


@router.get("/menus")
def list_admin_menus(
    _principal: AdminPrincipal = Depends(require_permission("system:menu:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    menus = (
        db.execute(
            select(AdminMenu).order_by(AdminMenu.sort_order.asc(), AdminMenu.id.asc())
        )
        .scalars()
        .all()
    )
    return vben_ok(_build_menu_tree(list(menus)))


@router.post("/menus")
def create_admin_menu(
    body: AdminMenuCreate,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("system:menu:create")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if body.parentId is not None and db.get(AdminMenu, body.parentId) is None:
        raise HTTPException(status_code=400, detail="父级菜单不存在")
    menu = AdminMenu(
        parent_id=body.parentId,
        type=body.type,
        name=body.name.strip(),
        title=body.title.strip(),
        path=body.path.strip(),
        component=body.component.strip(),
        redirect=body.redirect.strip(),
        icon=body.icon.strip(),
        auth_code=body.authCode.strip(),
        sort_order=body.sortOrder,
        status=body.status,
        hidden=body.hidden,
        keep_alive=body.keepAlive,
        meta_json=body.metaJson,
    )
    db.add(menu)
    db.flush()

    # 自动同步赋予 super_admin 角色，确保超管角色视图与实际权限保持一致
    super_role = db.execute(
        select(AdminRole)
        .where(AdminRole.code == "super_admin")
        .options(selectinload(AdminRole.menus))
    ).scalar_one_or_none()
    if super_role is not None and menu not in super_role.menus:
        super_role.menus.append(menu)

    record_audit(
        db,
        principal,
        action="system.menu.create",
        target_type="admin_menu",
        target_id=str(menu.id),
        detail={"name": menu.name, "title": menu.title, "type": menu.type, "authCode": menu.auth_code},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(_serialize_menu(menu), message="菜单权限节点已创建")


def _is_descendant(db: Session, candidate_parent_id: int, node_id: int) -> bool:
    cur_id: int | None = candidate_parent_id
    visited: set[int] = set()
    while cur_id is not None and cur_id not in visited:
        if cur_id == node_id:
            return True
        visited.add(cur_id)
        node = db.get(AdminMenu, cur_id)
        cur_id = node.parent_id if node is not None else None
    return False


@router.put("/menus/{menu_id}")
def update_admin_menu(
    menu_id: int,
    body: AdminMenuUpdate,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("system:menu:edit")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    menu = db.get(AdminMenu, menu_id)
    if menu is None:
        raise HTTPException(status_code=404, detail="菜单节点不存在")

    data = body.model_dump(exclude_unset=True)
    if "parentId" in data:
        new_pid = data["parentId"]
        if new_pid is not None:
            if db.get(AdminMenu, new_pid) is None:
                raise HTTPException(status_code=400, detail="父级菜单不存在")
            if _is_descendant(db, new_pid, menu_id):
                raise HTTPException(status_code=400, detail="不能将菜单挂载到自身或其子菜单下")
        menu.parent_id = new_pid

    if "type" in data and data["type"] is not None:
        menu.type = data["type"]
    if "name" in data and data["name"] is not None:
        menu.name = data["name"].strip()
    if "title" in data and data["title"] is not None:
        menu.title = data["title"].strip()
    if "path" in data and data["path"] is not None:
        menu.path = data["path"].strip()
    if "component" in data and data["component"] is not None:
        menu.component = data["component"].strip()
    if "redirect" in data and data["redirect"] is not None:
        menu.redirect = data["redirect"].strip()
    if "icon" in data and data["icon"] is not None:
        menu.icon = data["icon"].strip()
    if "authCode" in data and data["authCode"] is not None:
        menu.auth_code = data["authCode"].strip()
    if "sortOrder" in data and data["sortOrder"] is not None:
        menu.sort_order = data["sortOrder"]
    if "status" in data and data["status"] is not None:
        menu.status = data["status"]
    if "hidden" in data and data["hidden"] is not None:
        menu.hidden = data["hidden"]
    if "keepAlive" in data and data["keepAlive"] is not None:
        menu.keep_alive = data["keepAlive"]
    if "metaJson" in data and data["metaJson"] is not None:
        menu.meta_json = data["metaJson"]

    record_audit(
        db,
        principal,
        action="system.menu.update",
        target_type="admin_menu",
        target_id=str(menu.id),
        detail={"name": menu.name, "title": menu.title, "status": menu.status},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(_serialize_menu(menu), message="菜单权限节点已更新")


@router.delete("/menus/{menu_id}")
def delete_admin_menu(
    menu_id: int,
    request: Request,
    principal: AdminPrincipal = Depends(require_permission("system:menu:delete")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    menu = db.get(AdminMenu, menu_id)
    if menu is None:
        raise HTTPException(status_code=404, detail="菜单节点不存在")
    title = menu.title
    db.delete(menu)
    record_audit(
        db,
        principal,
        action="system.menu.delete",
        target_type="admin_menu",
        target_id=str(menu_id),
        detail={"title": title},
        ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok({"deleted": True, "id": menu_id}, message="菜单权限节点已删除")


# ---------------------------------------------------------------------------
# 4. 操作审计日志
# ---------------------------------------------------------------------------


@router.get("/audit-logs")
def list_audit_logs(
    username: str | None = Query(default=None),
    action: str | None = Query(default=None),
    targetType: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=20, ge=1, le=200),
    principal: AdminPrincipal = Depends(require_permission("system:audit:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(AdminAuditLog)
    count_stmt = select(func.count(AdminAuditLog.id))
    if not principal.can_view_all_data:
        stmt = stmt.where(AdminAuditLog.admin_id == principal.user.id)
        count_stmt = count_stmt.where(AdminAuditLog.admin_id == principal.user.id)
    if username and username.strip():
        cond = AdminAuditLog.username.ilike(f"%{username.strip()}%")
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if action and action.strip():
        cond = AdminAuditLog.action.ilike(f"%{action.strip()}%")
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if targetType and targetType.strip():
        cond = AdminAuditLog.target_type == targetType.strip()
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = int(db.scalar(count_stmt) or 0)
    rows = (
        db.execute(
            stmt.order_by(AdminAuditLog.id.desc())
            .offset((page - 1) * pageSize)
            .limit(pageSize)
        )
        .scalars()
        .all()
    )
    return vben_ok(
        {
            "items": [
                {
                    "id": r.id,
                    "adminId": r.admin_id,
                    "username": r.username,
                    "action": r.action,
                    "targetType": r.target_type,
                    "targetId": r.target_id,
                    "detail": r.detail or {},
                    "ip": r.ip,
                    "createdAt": _fmt_dt(r.created_at),
                }
                for r in rows
            ],
            "total": total,
            "page": page,
            "pageSize": pageSize,
        }
    )
