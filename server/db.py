"""数据库连接、建表与 PostgreSQL 密钥不可解绑触发器初始化。"""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from server.config import get_settings
from server.models import Base

_PG_IMMUTABLE_LICENSE_TRIGGER = """
CREATE OR REPLACE FUNCTION prevent_license_unbind()
RETURNS TRIGGER AS $$
BEGIN
    IF OLD.bound_device_fingerprint IS NOT NULL THEN
        IF NEW.bound_device_fingerprint IS NULL
           OR NEW.bound_device_fingerprint <> OLD.bound_device_fingerprint THEN
            RAISE EXCEPTION 'License key % is permanently bound to a device and cannot be unbound or transferred', OLD.id;
        END IF;
        IF NEW.status = 'unused' THEN
            RAISE EXCEPTION 'Bound license key % cannot revert to unused status', OLD.id;
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_prevent_license_unbind ON license_keys;
CREATE TRIGGER trg_prevent_license_unbind
BEFORE UPDATE ON license_keys
FOR EACH ROW
EXECUTE FUNCTION prevent_license_unbind();
"""

_SQLITE_IMMUTABLE_LICENSE_TRIGGER = """
CREATE TRIGGER IF NOT EXISTS trg_prevent_license_unbind
BEFORE UPDATE ON license_keys
FOR EACH ROW
WHEN OLD.bound_device_fingerprint IS NOT NULL AND (
    NEW.bound_device_fingerprint IS NULL
    OR NEW.bound_device_fingerprint != OLD.bound_device_fingerprint
    OR NEW.status = 'unused'
)
BEGIN
    SELECT RAISE(ABORT, 'License key is permanently bound to a device and cannot be unbound');
END;
"""


def build_engine(database_url: str | None = None) -> Engine:
    url = database_url or get_settings().database_url
    connect_args: dict[str, object] = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    engine = create_engine(url, future=True, pool_pre_ping=True, connect_args=connect_args)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _enable_sqlite_fk(dbapi_conn, _conn_record):  # type: ignore[no-untyped-def]
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    return engine


def ensure_immutable_license_trigger(engine: Engine) -> None:
    dialect = engine.dialect.name
    with engine.begin() as conn:
        if dialect == "postgresql":
            conn.execute(text(_PG_IMMUTABLE_LICENSE_TRIGGER))
        elif dialect == "sqlite":
            conn.execute(text(_SQLITE_IMMUTABLE_LICENSE_TRIGGER))


def init_database(engine: Engine) -> None:
    from server.schema_upgrade import ensure_account_isolation_schema

    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        ensure_account_isolation_schema(conn)
    ensure_immutable_license_trigger(engine)


class DatabaseManager:
    """支持运行时和单测注入独立 PostgreSQL/SQLite Engine。"""

    def __init__(self, database_url: str | None = None) -> None:
        self.engine = build_engine(database_url)
        self.session_factory = sessionmaker(
            bind=self.engine, autoflush=False, autocommit=False, expire_on_commit=False
        )

    def init_and_seed(self) -> None:
        from server.seed import seed_all

        init_database(self.engine)
        with self.session_factory() as db:
            seed_all(db)
            db.commit()

    def session(self) -> Generator[Session, None, None]:
        db = self.session_factory()
        try:
            yield db
        finally:
            db.close()


_db_manager: DatabaseManager | None = None


def get_db_manager() -> DatabaseManager:
    global _db_manager
    if _db_manager is None:
        _db_manager = DatabaseManager()
    return _db_manager


def set_db_manager(manager: DatabaseManager | None) -> None:
    global _db_manager
    _db_manager = manager
