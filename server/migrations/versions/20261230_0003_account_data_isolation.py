"""按账号彻底隔离密钥、演出、原始详情、采集记录和迁移任务，并回填存量归属。

Revision ID: 20261230_0003
Revises: 20261230_0002
Create Date: 2026-12-30 15:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from server.schema_upgrade import ensure_account_isolation_schema

revision = "20261230_0003"
down_revision = "20261230_0002"
branch_labels = None
depends_on = None


def _col_names(insp: sa.Inspector, table: str) -> set[str]:
    return {col["name"] for col in insp.get_columns(table)}


def _index_names(insp: sa.Inspector, table: str) -> set[str]:
    return {idx["name"] for idx in insp.get_indexes(table) if idx.get("name")}


def _uq_names(insp: sa.Inspector, table: str) -> set[str]:
    return {uq["name"] for uq in insp.get_unique_constraints(table) if uq.get("name")}


def _drop_col_safe(table: str, col: str, dialect: str, index_name: str | None = None) -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if table not in insp.get_table_names() or col not in _col_names(insp, table):
        return
    if dialect == "sqlite":
        with op.batch_alter_table(table, recreate="always") as batch_op:
            if index_name and index_name in _index_names(insp, table):
                batch_op.drop_index(index_name)
            batch_op.drop_column(col)
    else:
        if index_name and index_name in _index_names(insp, table):
            op.drop_index(index_name, table_name=table)
        op.drop_column(table, col)


def upgrade() -> None:
    ensure_account_isolation_schema(op.get_bind())


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    _drop_col_safe("migration_jobs", "owner_user_id", dialect, "ix_migration_jobs_owner_user_id")
    _drop_col_safe("crawl_runs", "owner_user_id", dialect, "ix_crawl_runs_owner_user_id")

    insp = sa.inspect(bind)
    if "raw_items" in insp.get_table_names():
        raw_uqs = _uq_names(insp, "raw_items")
        raw_cols = _col_names(insp, "raw_items")
        if dialect == "sqlite":
            with op.batch_alter_table("raw_items", recreate="always") as batch_op:
                if "uq_raw_items_owner_source_source_id" in raw_uqs:
                    batch_op.drop_constraint(
                        "uq_raw_items_owner_source_source_id", type_="unique"
                    )
                if "ix_raw_items_owner_user_id" in _index_names(insp, "raw_items"):
                    batch_op.drop_index("ix_raw_items_owner_user_id")
                if "owner_user_id" in raw_cols:
                    batch_op.drop_column("owner_user_id")
                if "uq_raw_items_source_source_id" not in raw_uqs:
                    batch_op.create_unique_constraint(
                        "uq_raw_items_source_source_id", ["source", "source_id"]
                    )
        else:
            if "uq_raw_items_owner_source_source_id" in raw_uqs:
                op.drop_constraint(
                    "uq_raw_items_owner_source_source_id", "raw_items", type_="unique"
                )
            if "ix_raw_items_owner_user_id" in _index_names(insp, "raw_items"):
                op.drop_index("ix_raw_items_owner_user_id", table_name="raw_items")
            if "owner_user_id" in raw_cols:
                op.drop_column("raw_items", "owner_user_id")
            if "uq_raw_items_source_source_id" not in raw_uqs:
                op.create_unique_constraint(
                    "uq_raw_items_source_source_id", "raw_items", ["source", "source_id"]
                )

    insp = sa.inspect(bind)
    if "shows" in insp.get_table_names():
        show_uqs = _uq_names(insp, "shows")
        show_idxs = _index_names(insp, "shows")
        show_cols = _col_names(insp, "shows")
        if dialect == "sqlite":
            with op.batch_alter_table("shows", recreate="always") as batch_op:
                if "uq_shows_owner_show_id" in show_uqs:
                    batch_op.drop_constraint("uq_shows_owner_show_id", type_="unique")
                elif "uq_shows_owner_show_id" in show_idxs:
                    batch_op.drop_index("uq_shows_owner_show_id")
                for idx_name in (
                    "ix_shows_owner_source_source_id",
                    "ix_shows_last_license_id",
                    "ix_shows_show_id",
                    "ix_shows_owner_user_id",
                ):
                    if idx_name in show_idxs:
                        batch_op.drop_index(idx_name)
                for col_name in ("show_id", "owner_user_id"):
                    if col_name in show_cols:
                        batch_op.drop_column(col_name)
        else:
            if "uq_shows_owner_show_id" in show_uqs:
                op.drop_constraint("uq_shows_owner_show_id", "shows", type_="unique")
            elif "uq_shows_owner_show_id" in show_idxs:
                op.drop_index("uq_shows_owner_show_id", table_name="shows")
            for idx_name in (
                "ix_shows_owner_source_source_id",
                "ix_shows_last_license_id",
                "ix_shows_show_id",
                "ix_shows_owner_user_id",
            ):
                if idx_name in show_idxs:
                    op.drop_index(idx_name, table_name="shows")
            for col_name in ("show_id", "owner_user_id"):
                if col_name in show_cols:
                    op.drop_column("shows", col_name)

    _drop_col_safe("license_keys", "owner_user_id", dialect, "ix_license_keys_owner_user_id")
