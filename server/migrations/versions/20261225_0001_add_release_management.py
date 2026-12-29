"""初始全量基线表结构与版本发布管理表（幂等兼容既有库）。

Revision ID: 20261225_0001
Revises:
Create Date: 2026-12-25 10:10:00
"""

from __future__ import annotations

from alembic import op

from server.models import Base

revision = "20261225_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    # 使用 checkfirst=True 幂等建表，既兼容全新空库，也兼容此前由 create_all 建好的老库补建新表
    Base.metadata.create_all(bind=bind, checkfirst=True)


def downgrade() -> None:
    op.drop_table("system_settings")
    op.drop_table("release_assets")
    op.drop_table("app_releases")
