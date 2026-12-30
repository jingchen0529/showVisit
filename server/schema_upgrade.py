"""幂等的增量表结构升级与存量归属回填（兼容 PostgreSQL 与 SQLite）。

供 Alembic 迁移 `20261230_0003` 与 `server/db.py::init_database` 共同调用，
确保老库在首次启动或执行 `alembic upgrade head` 时都能安全补列、迁移约束并回填归属。
"""

from __future__ import annotations

import json
from typing import Any

import sqlalchemy as sa


def _col_names(insp: sa.Inspector, table: str) -> set[str]:
    return {col["name"] for col in insp.get_columns(table)}


def _index_names(insp: sa.Inspector, table: str) -> set[str]:
    return {idx["name"] for idx in insp.get_indexes(table) if idx.get("name")}


def _uq_names(insp: sa.Inspector, table: str) -> set[str]:
    return {uq["name"] for uq in insp.get_unique_constraints(table) if uq.get("name")}


def _default_owner_id(conn: sa.Connection) -> int | None:
    tables = set(sa.inspect(conn).get_table_names())
    if "admin_users" not in tables:
        return None
    uid = conn.execute(
        sa.text(
            "SELECT id FROM admin_users WHERE is_superuser = :flag ORDER BY id ASC LIMIT 1"
        ),
        {"flag": True},
    ).scalar()
    if uid is not None:
        return int(uid)
    fallback = conn.execute(
        sa.text("SELECT id FROM admin_users ORDER BY id ASC LIMIT 1")
    ).scalar()
    return int(fallback) if fallback is not None else None


def _decode_json(raw: Any) -> Any:
    if isinstance(raw, (list, dict)):
        return raw
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return None
    return None


def _ensure_owner_col(conn: sa.Connection, table: str, dialect: str) -> bool:
    insp = sa.inspect(conn)
    if table not in insp.get_table_names():
        return False
    added = False
    if "owner_user_id" not in _col_names(insp, table):
        if dialect == "postgresql":
            conn.execute(
                sa.text(
                    f"ALTER TABLE {table} ADD COLUMN owner_user_id INTEGER "
                    "REFERENCES admin_users(id) ON DELETE SET NULL"
                )
            )
        else:
            conn.execute(sa.text(f"ALTER TABLE {table} ADD COLUMN owner_user_id INTEGER"))
        added = True
    idx_name = f"ix_{table}_owner_user_id"
    conn.execute(
        sa.text(f"CREATE INDEX IF NOT EXISTS {idx_name} ON {table} (owner_user_id)")
    )
    return added


def _rebuild_sqlite_raw_items_with_owner_uq(conn: sa.Connection) -> None:
    """SQLite 不支持直接 DROP CONSTRAINT，安全重建 raw_items 表以替换旧唯一约束。"""
    conn.execute(
        sa.text(
            """
            CREATE TABLE raw_items__new (
                id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                owner_user_id INTEGER REFERENCES admin_users(id) ON DELETE SET NULL,
                source VARCHAR(32) NOT NULL,
                source_id VARCHAR(128) NOT NULL,
                title TEXT NOT NULL,
                payload JSON NOT NULL,
                crawled_at VARCHAR(64),
                updated_at DATETIME NOT NULL,
                CONSTRAINT uq_raw_items_owner_source_source_id
                    UNIQUE (owner_user_id, source, source_id)
            )
            """
        )
    )
    conn.execute(
        sa.text(
            """
            INSERT INTO raw_items__new
                (id, owner_user_id, source, source_id, title, payload, crawled_at, updated_at)
            SELECT
                id, owner_user_id, source, source_id, title, payload, crawled_at, updated_at
            FROM raw_items
            """
        )
    )
    conn.execute(sa.text("DROP TABLE raw_items"))
    conn.execute(sa.text("ALTER TABLE raw_items__new RENAME TO raw_items"))
    conn.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_raw_items_owner_user_id ON raw_items (owner_user_id)"
        )
    )
    conn.execute(
        sa.text("CREATE INDEX IF NOT EXISTS ix_raw_items_source ON raw_items (source)")
    )


def ensure_account_isolation_schema(conn: sa.Connection) -> None:
    """幂等升级账号隔离所需的列、索引、唯一约束并回填存量归属。"""
    dialect = conn.dialect.name
    tables = set(sa.inspect(conn).get_table_names())
    if not tables:
        return
    default_owner = _default_owner_id(conn)

    # 1. license_keys
    if "license_keys" in tables:
        _ensure_owner_col(conn, "license_keys", dialect)
        conn.execute(
            sa.text(
                "UPDATE license_keys SET owner_user_id = created_by "
                "WHERE owner_user_id IS NULL AND created_by IS NOT NULL"
            )
        )
        if default_owner is not None:
            conn.execute(
                sa.text(
                    "UPDATE license_keys SET owner_user_id = :owner WHERE owner_user_id IS NULL"
                ),
                {"owner": default_owner},
            )

    # 2. shows
    if "shows" in tables:
        _ensure_owner_col(conn, "shows", dialect)
        insp = sa.inspect(conn)
        show_cols = {col["name"]: col for col in insp.get_columns("shows")}
        if "show_id" not in show_cols:
            conn.execute(
                sa.text("ALTER TABLE shows ADD COLUMN show_id VARCHAR(200) NOT NULL DEFAULT ''")
            )
        if dialect == "postgresql":
            id_type = show_cols.get("id", {}).get("type")
            cur_len = getattr(id_type, "length", None)
            if cur_len is not None and cur_len < 240:
                conn.execute(sa.text("ALTER TABLE shows ALTER COLUMN id TYPE VARCHAR(240)"))

        conn.execute(
            sa.text("UPDATE shows SET show_id = id WHERE show_id = '' OR show_id IS NULL")
        )
        if "license_keys" in tables:
            conn.execute(
                sa.text(
                    "UPDATE shows SET owner_user_id = ("
                    "  SELECT COALESCE(lk.owner_user_id, lk.created_by) "
                    "  FROM license_keys lk WHERE lk.id = shows.last_license_id"
                    ") "
                    "WHERE owner_user_id IS NULL AND last_license_id IS NOT NULL"
                )
            )
        if default_owner is not None:
            conn.execute(
                sa.text("UPDATE shows SET owner_user_id = :owner WHERE owner_user_id IS NULL"),
                {"owner": default_owner},
            )

        # 将存量未带账号前缀的 shows.id 升级为 u{owner_user_id}::{show_id}，并同步迁移表记录引用
        id_map: dict[str, str] = {}
        rows = conn.execute(
            sa.text("SELECT id, show_id, owner_user_id FROM shows")
        ).fetchall()
        for old_id, raw_show_id, owner_id in rows:
            if owner_id is None:
                continue
            prefix = f"u{owner_id}::"
            canonical = (raw_show_id or old_id or "").strip()
            if canonical.startswith(prefix):
                canonical = canonical[len(prefix) :]
            new_id = f"{prefix}{canonical}"
            if old_id != new_id or raw_show_id != canonical:
                conn.execute(
                    sa.text(
                        "UPDATE shows SET id = :new_id, show_id = :canonical WHERE id = :old_id"
                    ),
                    {"new_id": new_id, "canonical": canonical, "old_id": old_id},
                )
                if old_id != new_id:
                    id_map[old_id] = new_id

        if id_map:
            if "migration_changes" in tables:
                for old_id, new_id in id_map.items():
                    conn.execute(
                        sa.text(
                            "UPDATE migration_changes SET record_id = :new_id "
                            "WHERE entity = 'shows' AND record_id = :old_id"
                        ),
                        {"new_id": new_id, "old_id": old_id},
                    )
            if "migration_batches" in tables:
                batch_rows = conn.execute(
                    sa.text("SELECT job_id, number, issues FROM migration_batches")
                ).fetchall()
                for job_id, number, raw_issues in batch_rows:
                    issues = _decode_json(raw_issues)
                    if not isinstance(issues, list):
                        continue
                    changed = False
                    for issue in issues:
                        if isinstance(issue, dict) and issue.get("id") in id_map:
                            issue["id"] = id_map[issue["id"]]
                            changed = True
                    if changed:
                        serialized = json.dumps(issues, ensure_ascii=False)
                        if dialect == "postgresql":
                            conn.execute(
                                sa.text(
                                    "UPDATE migration_batches SET issues = CAST(:issues AS jsonb) "
                                    "WHERE job_id = :job_id AND number = :number"
                                ),
                                {"issues": serialized, "job_id": job_id, "number": number},
                            )
                        else:
                            conn.execute(
                                sa.text(
                                    "UPDATE migration_batches SET issues = :issues "
                                    "WHERE job_id = :job_id AND number = :number"
                                ),
                                {"issues": serialized, "job_id": job_id, "number": number},
                            )

        conn.execute(
            sa.text("CREATE INDEX IF NOT EXISTS ix_shows_show_id ON shows (show_id)")
        )
        conn.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_shows_owner_source_source_id "
                "ON shows (owner_user_id, source, source_id)"
            )
        )
        conn.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_shows_last_license_id ON shows (last_license_id)"
            )
        )
        insp = sa.inspect(conn)
        if (
            "uq_shows_owner_show_id" not in _uq_names(insp, "shows")
            and "uq_shows_owner_show_id" not in _index_names(insp, "shows")
        ):
            conn.execute(
                sa.text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_shows_owner_show_id "
                    "ON shows (owner_user_id, show_id)"
                )
            )

    # 3. raw_items
    if "raw_items" in tables:
        _ensure_owner_col(conn, "raw_items", dialect)
        if "shows" in tables:
            conn.execute(
                sa.text(
                    "UPDATE raw_items SET owner_user_id = ("
                    "  SELECT s.owner_user_id FROM shows s "
                    "  WHERE s.source = raw_items.source AND s.source_id = raw_items.source_id "
                    "    AND s.owner_user_id IS NOT NULL "
                    "  ORDER BY s.last_confirmed_at DESC LIMIT 1"
                    ") "
                    "WHERE owner_user_id IS NULL"
                )
            )
        if default_owner is not None:
            conn.execute(
                sa.text(
                    "UPDATE raw_items SET owner_user_id = :owner WHERE owner_user_id IS NULL"
                ),
                {"owner": default_owner},
            )

        insp = sa.inspect(conn)
        raw_uqs = _uq_names(insp, "raw_items")
        if dialect == "sqlite":
            table_sql = str(
                conn.execute(
                    sa.text(
                        "SELECT sql FROM sqlite_master WHERE type='table' AND name='raw_items'"
                    )
                ).scalar()
                or ""
            )
            if (
                "uq_raw_items_source_source_id" in raw_uqs
                or "uq_raw_items_source_source_id" in table_sql
                or (
                    "uq_raw_items_owner_source_source_id" not in raw_uqs
                    and "uq_raw_items_owner_source_source_id" not in table_sql
                )
            ):
                _rebuild_sqlite_raw_items_with_owner_uq(conn)
        else:
            if "uq_raw_items_source_source_id" in raw_uqs:
                conn.execute(
                    sa.text(
                        "ALTER TABLE raw_items DROP CONSTRAINT IF EXISTS uq_raw_items_source_source_id"
                    )
                )
            if (
                "uq_raw_items_owner_source_source_id" not in raw_uqs
                and "uq_raw_items_owner_source_source_id" not in _index_names(insp, "raw_items")
            ):
                conn.execute(
                    sa.text(
                        "ALTER TABLE raw_items "
                        "ADD CONSTRAINT uq_raw_items_owner_source_source_id "
                        "UNIQUE (owner_user_id, source, source_id)"
                    )
                )

    # 4. crawl_runs
    if "crawl_runs" in tables:
        _ensure_owner_col(conn, "crawl_runs", dialect)
        if "license_keys" in tables:
            conn.execute(
                sa.text(
                    "UPDATE crawl_runs SET owner_user_id = ("
                    "  SELECT COALESCE(lk.owner_user_id, lk.created_by) "
                    "  FROM license_keys lk WHERE lk.id = crawl_runs.license_id"
                    ") "
                    "WHERE owner_user_id IS NULL AND license_id IS NOT NULL"
                )
            )
        if default_owner is not None:
            conn.execute(
                sa.text(
                    "UPDATE crawl_runs SET owner_user_id = :owner WHERE owner_user_id IS NULL"
                ),
                {"owner": default_owner},
            )

    # 5. migration_jobs
    if "migration_jobs" in tables:
        _ensure_owner_col(conn, "migration_jobs", dialect)
        if "license_keys" in tables:
            conn.execute(
                sa.text(
                    "UPDATE migration_jobs SET owner_user_id = ("
                    "  SELECT COALESCE(lk.owner_user_id, lk.created_by) "
                    "  FROM license_keys lk WHERE lk.id = migration_jobs.license_id"
                    ") "
                    "WHERE owner_user_id IS NULL AND license_id IS NOT NULL"
                )
            )
        if default_owner is not None:
            conn.execute(
                sa.text(
                    "UPDATE migration_jobs SET owner_user_id = :owner WHERE owner_user_id IS NULL"
                ),
                {"owner": default_owner},
            )
