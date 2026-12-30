"""初始化种子数据：默认超级管理员、RBAC 角色/菜单树与平台/城市/分类主数据。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.platform_meta import CATEGORIES, CITIES, PLATFORMS
from app.core.source_catalog import SOURCE_URLS
from server.config import get_settings

_PLATFORM_URLS: dict[str, str] = {
    "damai": "https://www.damai.cn",
    "maoyan": "https://show.maoyan.com",
    "showstart": "https://www.showstart.com",
    **SOURCE_URLS,
}
from server.models import (
    AdminMenu,
    AdminRole,
    AdminUser,
    CloudCategory,
    CloudCity,
    CloudPlatform,
)
from server.security import hash_password

# 菜单与按钮权限树（严格遵循 vue-vben-admin v5 后端动态路由结构）
_MENU_SEED: list[dict] = [
    {
        "type": "catalog",
        "name": "Dashboard",
        "title": "数据总览",
        "path": "/dashboard",
        "component": "BasicLayout",
        "redirect": "/dashboard/overview",
        "icon": "lucide:layout-dashboard",
        "auth_code": "dashboard:view",
        "sort_order": 1,
        "meta_json": {"hideChildrenInMenu": True},
        "children": [
            {
                "type": "menu",
                "name": "DashboardOverview",
                "title": "数据总览",
                "path": "/dashboard/overview",
                "component": "/dashboard/overview/index",
                "icon": "lucide:activity",
                "auth_code": "dashboard:overview",
                "sort_order": 1,
                "meta_json": {"affixTab": True},
            },
        ],
    },
    {
        "type": "catalog",
        "name": "TicketData",
        "title": "数据中心",
        "path": "/ticket",
        "component": "BasicLayout",
        "redirect": "/ticket/shows",
        "icon": "lucide:ticket",
        "auth_code": "ticket:manage",
        "sort_order": 2,
        "children": [
            {
                "type": "menu",
                "name": "TicketShows",
                "title": "演出数据",
                "path": "/ticket/shows",
                "component": "/ticket/shows/index",
                "icon": "lucide:database",
                "auth_code": "ticket:show:list",
                "sort_order": 1,
                "children": [
                    {"type": "button", "name": "TicketShowEdit", "title": "编辑与导入演出", "auth_code": "ticket:show:edit", "sort_order": 1},
                    {"type": "button", "name": "TicketShowDelete", "title": "清除演出数据", "auth_code": "ticket:show:delete", "sort_order": 2},
                    {"type": "button", "name": "TicketShowExport", "title": "导出演出台账", "auth_code": "ticket:show:export", "sort_order": 3},
                ],
            },
            {
                "type": "menu",
                "name": "TicketCrawlRuns",
                "title": "采集记录",
                "path": "/ticket/crawl-runs",
                "component": "/ticket/crawl-runs/index",
                "icon": "lucide:history",
                "auth_code": "ticket:crawl_run:list",
                "sort_order": 2,
            },
            {
                "type": "menu",
                "name": "TicketPlatforms",
                "title": "平台管理",
                "path": "/ticket/platforms",
                "component": "/ticket/platforms/index",
                "icon": "lucide:layers-3",
                "auth_code": "ticket:platform:list",
                "sort_order": 3,
                "children": [
                    {"type": "button", "name": "TicketPlatformEdit", "title": "编辑票务平台", "auth_code": "ticket:platform:edit", "sort_order": 1},
                ],
            },
            {
                "type": "menu",
                "name": "TicketCities",
                "title": "城市管理",
                "path": "/ticket/cities",
                "component": "/ticket/cities/index",
                "icon": "lucide:map-pin",
                "auth_code": "ticket:city:list",
                "sort_order": 4,
                "children": [
                    {"type": "button", "name": "TicketCityEdit", "title": "编辑与启停城市", "auth_code": "ticket:city:edit", "sort_order": 1},
                    {"type": "button", "name": "TicketCitySync", "title": "同步平台城市", "auth_code": "ticket:city:sync", "sort_order": 2},
                ],
            },
        ],
    },
    {
        "type": "catalog",
        "name": "LicenseCenter",
        "title": "授权管理",
        "path": "/license",
        "component": "BasicLayout",
        "redirect": "/license/list",
        "icon": "lucide:key-round",
        "auth_code": "license:manage",
        "sort_order": 3,
        "meta_json": {"hideChildrenInMenu": True},
        "children": [
            {
                "type": "menu",
                "name": "LicenseList",
                "title": "授权管理",
                "path": "/license/list",
                "component": "/license/list/index",
                "icon": "lucide:shield-check",
                "auth_code": "license:list",
                "sort_order": 1,
                "children": [
                    {"type": "button", "name": "LicenseCreate", "title": "签发密钥", "auth_code": "license:create", "sort_order": 1},
                    {"type": "button", "name": "LicenseToggle", "title": "启停与编辑密钥", "auth_code": "license:toggle", "sort_order": 2},
                    {"type": "button", "name": "LicenseRevoke", "title": "吊销密钥", "auth_code": "license:revoke", "sort_order": 3},
                ],
            },
        ],
    },
    {
        "type": "catalog",
        "name": "ReleaseCenter",
        "title": "版本发布",
        "path": "/release",
        "component": "BasicLayout",
        "redirect": "/release/list",
        "icon": "lucide:package-check",
        "auth_code": "release:manage",
        "sort_order": 4,
        "meta_json": {"hideChildrenInMenu": True},
        "children": [
            {
                "type": "menu",
                "name": "ReleaseList",
                "title": "版本发布",
                "path": "/release/list",
                "component": "/release/list/index",
                "icon": "lucide:rocket",
                "auth_code": "release:list",
                "sort_order": 1,
                "children": [
                    {"type": "button", "name": "ReleaseCreate", "title": "新建版本草稿", "auth_code": "release:create", "sort_order": 1},
                    {"type": "button", "name": "ReleaseEdit", "title": "编辑版本说明", "auth_code": "release:edit", "sort_order": 2},
                    {"type": "button", "name": "ReleaseUpload", "title": "上传安装包", "auth_code": "release:upload", "sort_order": 3},
                    {"type": "button", "name": "ReleasePublish", "title": "发布与回滚版本", "auth_code": "release:publish", "sort_order": 4},
                    {"type": "button", "name": "ReleaseDelete", "title": "删除版本与清理包", "auth_code": "release:delete", "sort_order": 5},
                    {"type": "button", "name": "ReleasePolicy", "title": "配置最低版本门禁", "auth_code": "release:policy", "sort_order": 6},
                ],
            },
        ],
    },
    {
        "type": "catalog",
        "name": "System",
        "title": "系统管理",
        "path": "/system",
        "component": "BasicLayout",
        "redirect": "/system/captcha",
        "icon": "lucide:settings",
        "auth_code": "system:manage",
        "sort_order": 5,
        "children": [
            {
                "type": "menu",
                "name": "SystemCaptcha",
                "title": "系统配置",
                "path": "/system/captcha",
                "component": "/system/captcha/index",
                "icon": "lucide:badge-check",
                "auth_code": "system:captcha:manage",
                "sort_order": 1,
            },
            {
                "type": "menu",
                "name": "SystemUser",
                "title": "账号管理",
                "path": "/system/user",
                "component": "/system/user/index",
                "icon": "lucide:users",
                "auth_code": "system:user:list",
                "sort_order": 2,
                "children": [
                    {"type": "button", "name": "SystemUserCreate", "title": "新增管理员", "auth_code": "system:user:create", "sort_order": 1},
                    {"type": "button", "name": "SystemUserEdit", "title": "编辑管理员", "auth_code": "system:user:edit", "sort_order": 2},
                    {"type": "button", "name": "SystemUserDelete", "title": "删除管理员", "auth_code": "system:user:delete", "sort_order": 3},
                    {"type": "button", "name": "SystemUserResetPwd", "title": "重置密码", "auth_code": "system:user:reset_password", "sort_order": 4},
                ],
            },
            {
                "type": "menu",
                "name": "SystemRole",
                "title": "角色权限",
                "path": "/system/role",
                "component": "/system/role/index",
                "icon": "lucide:shield",
                "auth_code": "system:role:list",
                "sort_order": 3,
                "children": [
                    {"type": "button", "name": "SystemRoleCreate", "title": "新增角色", "auth_code": "system:role:create", "sort_order": 1},
                    {"type": "button", "name": "SystemRoleEdit", "title": "分配权限", "auth_code": "system:role:edit", "sort_order": 2},
                    {"type": "button", "name": "SystemRoleDelete", "title": "删除角色", "auth_code": "system:role:delete", "sort_order": 3},
                ],
            },
            {
                "type": "menu",
                "name": "SystemMenu",
                "title": "菜单管理",
                "path": "/system/menu",
                "component": "/system/menu/index",
                "icon": "lucide:list-tree",
                "auth_code": "system:menu:list",
                "sort_order": 4,
                "children": [
                    {"type": "button", "name": "SystemMenuCreate", "title": "新增菜单", "auth_code": "system:menu:create", "sort_order": 1},
                    {"type": "button", "name": "SystemMenuEdit", "title": "编辑菜单", "auth_code": "system:menu:edit", "sort_order": 2},
                    {"type": "button", "name": "SystemMenuDelete", "title": "删除菜单", "auth_code": "system:menu:delete", "sort_order": 3},
                ],
            },
            {
                "type": "menu",
                "name": "SystemAudit",
                "title": "操作日志",
                "path": "/system/audit",
                "component": "/system/audit/index",
                "icon": "lucide:file-clock",
                "auth_code": "system:audit:list",
                "sort_order": 5,
            },
        ],
    },
]

# 旧版种子标题升级映射（仅升级未人工改动过的旧默认值）
_LEGACY_MENU_TITLES: dict[str, set[str]] = {
    "Dashboard": {"运行总览"},
    "DashboardOverview": {"数据大盘"},
    "TicketData": {"演出与城市数据"},
    "TicketShows": {"演出数据管理", "演出管理"},
    "TicketCities": {"城市主数据管理"},
    "LicenseCenter": {"桌面端授权管理"},
    "LicenseList": {"密钥与设备绑定"},
    "System": {"系统与权限管理"},
    "SystemUser": {"管理员管理", "管理员"},
    "SystemRole": {"角色与权限管理"},
    "SystemAudit": {"操作审计日志"},
    "SystemCaptcha": {"大麦打码"},
}

# 旧版默认排序升级映射（仅升级仍处于历史默认排序值的菜单，不覆盖人工自定义排序）
_LEGACY_MENU_SORT_ORDERS: dict[str, set[int]] = {
    "TicketPlatforms": {2},
    "TicketCities": {2, 3},
    "LicenseCenter": {4},
    "ReleaseCenter": {3},
    "System": {4},
    "SystemCaptcha": {5},
    "SystemUser": {1},
    "SystemRole": {2},
    "SystemMenu": {3},
    "SystemAudit": {4},
}


def _seed_menus(db: Session) -> tuple[list[AdminMenu], list[AdminMenu]]:
    existing_by_name = {
        menu.name: menu for menu in db.execute(select(AdminMenu)).scalars().all()
    }
    all_menus: list[AdminMenu] = list(existing_by_name.values())
    created_menus: list[AdminMenu] = []

    def _upsert_tree(nodes: list[dict], parent_id: int | None) -> None:
        for node in nodes:
            menu = existing_by_name.get(node["name"])
            if menu is None:
                menu = AdminMenu(
                    parent_id=parent_id,
                    type=node.get("type", "menu"),
                    name=node["name"],
                    title=node["title"],
                    path=node.get("path", ""),
                    component=node.get("component", ""),
                    redirect=node.get("redirect", ""),
                    icon=node.get("icon", ""),
                    auth_code=node.get("auth_code", ""),
                    sort_order=int(node.get("sort_order", 0)),
                    status=1,
                    hidden=bool(node.get("hidden", False)),
                    keep_alive=bool(node.get("keep_alive", True)),
                    meta_json=dict(node.get("meta_json") or {}),
                )
                db.add(menu)
                db.flush()
                existing_by_name[menu.name] = menu
                all_menus.append(menu)
                created_menus.append(menu)
            else:
                if menu.title in _LEGACY_MENU_TITLES.get(menu.name, set()):
                    menu.title = node["title"]
                target_order = int(node.get("sort_order", 0))
                if menu.sort_order in _LEGACY_MENU_SORT_ORDERS.get(menu.name, set()):
                    menu.sort_order = target_order
                if node["name"] == "System" and menu.redirect == "/system/user":
                    menu.redirect = node.get("redirect", menu.redirect)
                seed_meta = dict(node.get("meta_json") or {})
                if seed_meta.get("hideChildrenInMenu") and not (menu.meta_json or {}).get("hideChildrenInMenu"):
                    menu.meta_json = {**(menu.meta_json or {}), **seed_meta}
            children = node.get("children") or []
            if children:
                _upsert_tree(children, menu.id)

    _upsert_tree(_MENU_SEED, None)
    return all_menus, created_menus


_VIEWER_AUTH_CODES = {
    "dashboard:view",
    "dashboard:overview",
    "ticket:manage",
    "ticket:show:list",
    "ticket:show:export",
    "ticket:crawl_run:list",
    "ticket:city:list",
    "ticket:platform:list",
    "license:list",
}

_LICENSE_MUTATION_AUTH_CODES = {"license:create", "license:toggle", "license:revoke"}


def seed_rbac(db: Session) -> None:
    all_menus, created_menus = _seed_menus(db)
    settings = get_settings()

    role_defs = [
        ("super_admin", "超级管理员", "拥有全部菜单、权限、密钥与数据管理能力"),
        ("operator", "数据运营员", "管理演出数据、城市主数据与桌面端密钥"),
        ("viewer", "只读审核员", "仅可查看大盘、演出数据与城市主数据"),
    ]
    roles: dict[str, AdminRole] = {}
    for code, name, remark in role_defs:
        role = db.execute(select(AdminRole).where(AdminRole.code == code)).scalar_one_or_none()
        if role is None:
            role = AdminRole(code=code, name=name, remark=remark, status=1)
            db.add(role)
            db.flush()
            if code == "super_admin":
                role.menus = list(all_menus)
            elif code == "operator":
                role.menus = [
                    m
                    for m in role.menus
                    if m.auth_code not in _LICENSE_MUTATION_AUTH_CODES
                ]
                existing_ids = {m.id for m in role.menus}
                role.menus.extend(
                    m
                    for m in all_menus
                    if m.id not in existing_ids
                    and m.auth_code.startswith(("dashboard:", "ticket:", "license:", "release:"))
                    and m.auth_code not in _LICENSE_MUTATION_AUTH_CODES
                )
            elif code == "viewer":
                existing_ids = {m.id for m in role.menus}
                role.menus.extend(
                    m for m in all_menus if m.id not in existing_ids and m.auth_code in _VIEWER_AUTH_CODES
                )
        elif created_menus:
            existing_ids = {m.id for m in role.menus}
            if code == "operator":
                for m in created_menus:
                    if m.id not in existing_ids and m.auth_code.startswith(
                        ("dashboard:", "ticket:", "license:", "release:")
                    ):
                        role.menus.append(m)
            elif code == "viewer":
                for m in created_menus:
                    if m.id not in existing_ids and m.auth_code in _VIEWER_AUTH_CODES:
                        role.menus.append(m)
        roles[code] = role

    # 确保超级管理员角色涵盖全部新增种子菜单
    if len(roles["super_admin"].menus) < len(all_menus):
        roles["super_admin"].menus = list(all_menus)

    admin = db.execute(
        select(AdminUser).where(AdminUser.username == settings.bootstrap_admin_user)
    ).scalar_one_or_none()
    if admin is None:
        admin = AdminUser(
            username=settings.bootstrap_admin_user,
            password_hash=hash_password(settings.bootstrap_admin_password),
            real_name=settings.bootstrap_admin_name,
            status=1,
            is_superuser=True,
            remark="系统初始化默认超级管理员",
        )
        admin.roles = [roles["super_admin"]]
        db.add(admin)
        db.flush()


def seed_platform_metadata(db: Session) -> None:
    """幂等写入全部 13 个票务平台、城市种子与分类映射，不覆盖已同步或人工调整过的城市。"""
    existing_platforms = {
        p.code: p for p in db.execute(select(CloudPlatform)).scalars().all()
    }
    for sort_order, (code, name) in enumerate(PLATFORMS):
        plat = existing_platforms.get(code)
        if plat is None:
            plat = CloudPlatform(
                code=code,
                name=name,
                base_url=_PLATFORM_URLS.get(code, ""),
                enabled=True,
                sort_order=sort_order,
            )
            db.add(plat)
            db.flush()
            existing_platforms[code] = plat

    existing_cities = {
        (c.platform_id, c.name)
        for c in db.execute(select(CloudCity.platform_id, CloudCity.name)).all()
    }
    for pcode, name, ext_id, pinyin, is_hot, sort_order in CITIES:
        plat = existing_platforms.get(pcode)
        if plat is None or (plat.id, name) in existing_cities:
            continue
        db.add(
            CloudCity(
                platform_id=plat.id,
                name=name,
                external_id=ext_id,
                pinyin=pinyin,
                is_hot=bool(is_hot),
                enabled=True,
                sort_order=int(sort_order),
                synced_at="",
            )
        )
        existing_cities.add((plat.id, name))

    existing_cats = {
        (c.platform_id, c.name, c.parent_name)
        for c in db.execute(
            select(CloudCategory.platform_id, CloudCategory.name, CloudCategory.parent_name)
        ).all()
    }
    for pcode, name, ext_id, param, parent, sort_order in CATEGORIES:
        plat = existing_platforms.get(pcode)
        if plat is None or (plat.id, name, parent) in existing_cats:
            continue
        db.add(
            CloudCategory(
                platform_id=plat.id,
                name=name,
                external_id=ext_id,
                param=param,
                parent_name=parent,
                enabled=True,
                sort_order=int(sort_order),
                synced_at="",
            )
        )
        existing_cats.add((plat.id, name, parent))


def seed_all(db: Session) -> None:
    seed_rbac(db)
    seed_platform_metadata(db)
