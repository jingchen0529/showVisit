"""中央服务 SQLAlchemy 2 ORM 模型：RBAC + 不可解绑密钥 + 云端共享演出/城市主数据。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.core.clock import utc_now

JsonType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------------------
# 1. 后台 RBAC 权限管理（管理员 / 角色 / 菜单与按钮权限 / 审计日志）
# ---------------------------------------------------------------------------


class AdminUser(Base):
    __tablename__ = "admin_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    real_name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    email: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    phone: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    avatar: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    status: Mapped[int] = mapped_column(Integer, nullable=False, default=1)  # 1=启用, 0=禁用
    is_superuser: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    remark: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    roles: Mapped[list["AdminRole"]] = relationship(
        secondary="admin_user_roles", back_populates="users"
    )


class AdminRole(Base):
    __tablename__ = "admin_roles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[int] = mapped_column(Integer, nullable=False, default=1)  # 1=启用, 0=禁用
    remark: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    users: Mapped[list["AdminUser"]] = relationship(
        secondary="admin_user_roles", back_populates="roles"
    )
    menus: Mapped[list["AdminMenu"]] = relationship(
        secondary="admin_role_menus", back_populates="roles"
    )


class AdminMenu(Base):
    """后台动态菜单与按钮权限节点（对齐 vue-vben-admin v5 后端路由协议）。"""

    __tablename__ = "admin_menus"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    parent_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("admin_menus.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # catalog=目录 | menu=页面菜单 | button=按钮/接口权限点
    type: Mapped[str] = mapped_column(String(20), nullable=False, default="menu")
    name: Mapped[str] = mapped_column(String(100), nullable=False)  # 路由 name（唯一标识）
    title: Mapped[str] = mapped_column(String(100), nullable=False)  # 菜单显示名
    path: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    component: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    redirect: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    icon: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    auth_code: Mapped[str] = mapped_column(String(120), nullable=False, default="", index=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[int] = mapped_column(Integer, nullable=False, default=1)  # 1=启用, 0=禁用
    hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    keep_alive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    meta_json: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    roles: Mapped[list["AdminRole"]] = relationship(
        secondary="admin_role_menus", back_populates="menus"
    )


class AdminUserRole(Base):
    __tablename__ = "admin_user_roles"

    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("admin_users.id", ondelete="CASCADE"), primary_key=True
    )
    role_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("admin_roles.id", ondelete="CASCADE"), primary_key=True
    )


class AdminRoleMenu(Base):
    __tablename__ = "admin_role_menus"

    role_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("admin_roles.id", ondelete="CASCADE"), primary_key=True
    )
    menu_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("admin_menus.id", ondelete="CASCADE"), primary_key=True
    )


class AdminAuditLog(Base):
    __tablename__ = "admin_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    admin_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    target_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    detail: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False, default=dict)
    ip: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, index=True
    )


# ---------------------------------------------------------------------------
# 2. 桌面端一机一密永久绑定授权（不可解绑）
# ---------------------------------------------------------------------------


class LicenseKey(Base):
    """桌面端激活密钥：首次激活永久绑定硬件指纹，数据库触发器与应用层双重禁止解绑。"""

    __tablename__ = "license_keys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    key_mask: Mapped[str] = mapped_column(String(64), nullable=False)  # 如 DAXI-ABCD-****-WXYZ
    label: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    remark: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # unused | bound | disabled | revoked
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="unused", index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 首次激活后永久锁定，PostgreSQL 触发器 prevent_license_unbind 禁止清空或改写。
    bound_device_fingerprint: Mapped[str | None] = mapped_column(
        String(128), nullable=True, index=True
    )
    bound_device_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    bound_device_os: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    bound_app_version: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    bound_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_ip: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoke_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    owner_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )


class LicenseEvent(Base):
    __tablename__ = "license_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    license_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("license_keys.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # activate | verify | reject_other_device | reject_revoked | reject_expired | disable | enable | revoke
    event_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    device_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    device_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    ip: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, index=True
    )


# ---------------------------------------------------------------------------
# 3. 云端共享平台 / 城市 / 分类主数据
# ---------------------------------------------------------------------------


class CloudPlatform(Base):
    __tablename__ = "platforms"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    base_url: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class CloudCity(Base):
    __tablename__ = "cities"
    __table_args__ = (UniqueConstraint("platform_id", "name", name="uq_cities_platform_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    platform_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("platforms.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    external_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    pinyin: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    is_hot: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    synced_at: Mapped[str] = mapped_column(String(64), nullable=False, default="")


class CloudCategory(Base):
    __tablename__ = "categories"
    __table_args__ = (
        UniqueConstraint(
            "platform_id", "name", "parent_name", name="uq_categories_platform_name_parent"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    platform_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("platforms.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    external_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    param: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    parent_name: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    synced_at: Mapped[str] = mapped_column(String(64), nullable=False, default="")


# ---------------------------------------------------------------------------
# 4. 云端按账号隔离的演出数据（shows / raw_items / crawl_runs）
# ---------------------------------------------------------------------------


class CloudShow(Base):
    __tablename__ = "shows"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "show_id", name="uq_shows_owner_show_id"),
        Index("ix_shows_owner_source_source_id", "owner_user_id", "source", "source_id"),
        Index("ix_shows_source_source_id", "source", "source_id"),
        Index("ix_shows_event_group_id", "event_group_id"),
        Index("ix_shows_city_start_time", "city", "start_time"),
        Index("ix_shows_crawled_at", "crawled_at"),
        Index("ix_shows_last_confirmed_at", "last_confirmed_at"),
        Index("ix_shows_last_license_id", "last_license_id"),
    )

    id: Mapped[str] = mapped_column(String(240), primary_key=True)
    owner_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    show_id: Mapped[str] = mapped_column(String(200), nullable=False, default="", index=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    city: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    venue_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    category: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    status: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    min_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    start_time: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    poster_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    event_group_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    detail_pending: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    detail_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ticket_tier_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payload: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False)
    crawled_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    normalized_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_confirmed_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_license_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class CloudRawItem(Base):
    __tablename__ = "raw_items"
    __table_args__ = (
        UniqueConstraint(
            "owner_user_id",
            "source",
            "source_id",
            name="uq_raw_items_owner_source_source_id",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False)
    crawled_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )


class CloudCrawlRun(Base):
    __tablename__ = "crawl_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    license_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    device_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    payload: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, index=True
    )


# ---------------------------------------------------------------------------
# 5. 客户端版本发布管理（本地存储安装包 + latest.json + 最低版本策略）
# ---------------------------------------------------------------------------


class AppRelease(Base):
    __tablename__ = "app_releases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    tag: Mapped[str] = mapped_column(String(64), nullable=False, default="", index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # draft | published | archived | yanked
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    is_prerelease: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # github_actions | manual
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    commit_sha: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    published_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    assets: Mapped[list["ReleaseAsset"]] = relationship(
        back_populates="release",
        cascade="all, delete-orphan",
        order_by="ReleaseAsset.id.asc()",
    )


class ReleaseAsset(Base):
    __tablename__ = "release_assets"
    __table_args__ = (
        UniqueConstraint("release_id", "file_name", name="uq_release_assets_release_filename"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    release_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("app_releases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # darwin-aarch64 | darwin-x86_64 | windows-x86_64 | linux-x86_64 | other
    platform: Mapped[str] = mapped_column(String(32), nullable=False, default="other", index=True)
    # installer | updater
    asset_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="installer", index=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    content_type: Mapped[str] = mapped_column(
        String(120), nullable=False, default="application/octet-stream"
    )
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    signature: Mapped[str] = mapped_column(Text, nullable=False, default="")
    download_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    release: Mapped["AppRelease"] = relationship(back_populates="assets")


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value_json: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False, default=dict)
    updated_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )


# 历史迁移任务、批次回执和回滚记录。采集记录归属使用原有 license_id。
class MigrationJob(Base):
    __tablename__ = "migration_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    origin: Mapped[str] = mapped_column(String(20), nullable=False)
    owner_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    license_id: Mapped[int | None] = mapped_column(Integer, index=True)
    device_fingerprint: Mapped[str] = mapped_column(String(128), default="")
    counts: Mapped[dict[str, int]] = mapped_column(JsonType)
    summary: Mapped[dict[str, int]] = mapped_column(JsonType)
    batches: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(24), default="uploading")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class MigrationBatch(Base):
    __tablename__ = "migration_batches"

    job_id: Mapped[str] = mapped_column(ForeignKey("migration_jobs.id"), primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    checksum: Mapped[str] = mapped_column(String(64))
    summary: Mapped[dict[str, int]] = mapped_column(JsonType)
    issues: Mapped[list[dict[str, Any]]] = mapped_column(JsonType, default=list)
    failures: Mapped[list[dict[str, str]]] = mapped_column(JsonType, default=list)
    rollback_result: Mapped[dict[str, int] | None] = mapped_column(JsonType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class MigrationChange(Base):
    __tablename__ = "migration_changes"
    __table_args__ = (
        Index("ix_migration_changes_batch", "job_id", "number"),
        Index("ix_migration_changes_record", "entity", "record_id", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("migration_jobs.id"))
    number: Mapped[int] = mapped_column(Integer)
    entity: Mapped[str] = mapped_column(String(32))
    record_id: Mapped[str] = mapped_column(String(200))
    before: Mapped[dict[str, Any] | None] = mapped_column(JsonType, nullable=True)
    after_digest: Mapped[str] = mapped_column(String(64))
    reference_only: Mapped[bool] = mapped_column(Boolean, default=False)
    reverted: Mapped[bool] = mapped_column(Boolean, default=False)
