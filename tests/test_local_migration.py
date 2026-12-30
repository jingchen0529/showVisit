"""真实临时 SQLite 原库、快照与云端库之间的迁移验证。"""

import sqlite3
from contextlib import closing

import pytest

from app.core import paths
from app.services import local_migration as migration
from server.db import DatabaseManager, init_database
from server.models import CloudCrawlRun
from server.services.migration_service import ingest_migration_batch


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("DAXI_DATA_DIR", str(tmp_path))
    paths.data_dir.cache_clear()
    source = tmp_path / "legacy #1.sqlite3"
    with closing(sqlite3.connect(source)) as conn:
        conn.execute("CREATE TABLE crawl_runs (id INTEGER PRIMARY KEY, payload TEXT, created_at TEXT)")
        conn.executemany(
            "INSERT INTO crawl_runs VALUES (?, ?, ?)",
            [(n, '{"raw_count": %d}' % n, "2026-12-01T01:00:00") for n in range(23)],
        )
        conn.commit()
    mgr = DatabaseManager(f"sqlite:///{tmp_path / 'cloud.sqlite3'}")
    init_database(mgr.engine)
    with mgr.session_factory() as db:
        class Client:
            calls = []
            fail_at = None

            def request_json(self, method, path, *, json_body):
                self.calls.append(len(json_body["crawl_runs"]))
                if self.fail_at == len(self.calls):
                    raise RuntimeError("连接已中断")
                return ingest_migration_batch(db, crawl_runs=json_body["crawl_runs"])

        client = Client()
        monkeypatch.setattr(migration, "get_remote_client", lambda: client)
        try:
            yield source, client, db
        finally:
            paths.data_dir.cache_clear()
    mgr.engine.dispose()


def test_backup_and_resume_after_confirmed_batch(local):
    source, client, db = local
    original = source.read_bytes()
    client.fail_at = 2
    with pytest.raises(RuntimeError, match="连接已中断"):
        migration.migrate_local_sqlite_to_cloud(source, batch_size=10)
    assert not migration.inspect_local_sqlite(source)["already_migrated"]
    result = migration.migrate_local_sqlite_to_cloud(source, batch_size=10)
    assert client.calls == [10, 10, 10, 3]
    assert db.query(CloudCrawlRun).count() == 23
    assert result["summary"]["runs_inserted"] == 23
    assert result["source_info"]["already_migrated"]
    assert source.read_bytes() == original
    backup, = (source.parent / "migration_backups").glob("*.sqlite3")
    with closing(sqlite3.connect(backup)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM crawl_runs").fetchone()[0] == 23


def test_malformed_rows_must_not_be_marked_as_uploaded(local):
    source, client, db = local
    with closing(sqlite3.connect(source)) as conn:
        conn.execute("UPDATE crawl_runs SET payload='bad' WHERE id=0")
        conn.commit()
    result = migration.migrate_local_sqlite_to_cloud(source)
    assert not result["source_info"]["already_migrated"]
    assert result["summary"]["runs_invalid"] == 1
    assert db.query(CloudCrawlRun).count() == 22


def test_missing_receipt_is_not_success(local):
    source, client, _ = local
    client.request_json = lambda *args, **kwargs: {}
    with pytest.raises(RuntimeError, match="回执"):
        migration.migrate_local_sqlite_to_cloud(source)
    assert not migration.inspect_local_sqlite(source)["already_migrated"]


def test_changed_wal_during_upload_requires_another_pass(local):
    source, client, db = local
    with closing(sqlite3.connect(source)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")

        def write_during_upload(index, _totals):
            if index == 1:
                writer.execute("INSERT INTO crawl_runs VALUES (25, '{}', '2026-12-02')")
                writer.commit()

        result = migration.migrate_local_sqlite_to_cloud(
            source, batch_size=10, on_batch=write_during_upload
        )
        assert not result["source_info"]["already_migrated"]
        assert db.query(CloudCrawlRun).count() == 23
        assert migration.migrate_local_sqlite_to_cloud(source)["source_info"]["already_migrated"]
        assert db.query(CloudCrawlRun).count() == 24


def test_frozen_old_backend_directory_is_found_only_without_explicit_override(local, monkeypatch):
    from types import SimpleNamespace

    source, _, _ = local
    root = source.parent
    old_db = root / "Daolue" / "backend" / "data" / "daxi.sqlite3"
    old_db.parent.mkdir(parents=True)
    source.rename(old_db)
    default = root / "profile" / "daxi.sqlite3"
    monkeypatch.setattr(migration, "load_config", lambda: SimpleNamespace(
        storage=SimpleNamespace(db_path=default)
    ))
    monkeypatch.setattr(paths, "is_frozen", lambda: True)
    monkeypatch.setattr(paths, "_system_user_data_dir", lambda: default.parent)
    monkeypatch.setattr(paths, "executable_dir", lambda: root / "Daolue" / "daxi")
    assert migration.default_local_db_path() == default
    monkeypatch.delenv("DAXI_DATA_DIR")
    assert migration.default_local_db_path() == old_db
    default.parent.mkdir()
    default.write_bytes(old_db.read_bytes())
    assert migration.default_local_db_path() == default


def test_backup_modified_after_interruption_never_becomes_upload_source(local):
    source, client, db = local
    client.fail_at = 2
    with pytest.raises(RuntimeError, match="连接已中断"):
        migration.migrate_local_sqlite_to_cloud(source, batch_size=10)
    backup, = (source.parent / "migration_backups").glob("*.sqlite3")
    with closing(sqlite3.connect(backup)) as conn:
        conn.execute("UPDATE crawl_runs SET payload='{}' WHERE id=20")
        conn.commit()
    with pytest.raises(RuntimeError, match="备份"):
        migration.migrate_local_sqlite_to_cloud(source, batch_size=10)
    assert db.query(CloudCrawlRun).count() == 10


def test_changed_destination_does_not_share_resume_marker(local, monkeypatch):
    source, _, _ = local
    status = {"server_url": "https://central.test", "device": {}, "license": {"id": 1}}
    monkeypatch.setattr(migration.get_license_client(), "status", lambda **kwargs: status)
    assert migration.migrate_local_sqlite_to_cloud(source)["source_info"]["already_migrated"]
    status["license"]["id"] = 2
    assert not migration.inspect_local_sqlite(source)["already_migrated"]
    status["license"]["id"] = 1
    status["server_url"] = "https://other.test"
    assert not migration.inspect_local_sqlite(source)["already_migrated"]


def test_resume_when_first_response_lost_and_admin_rollback_resets_status(local, monkeypatch):
    from server.models import MigrationJob
    from server.services.migration_jobs import apply_batch, rollback_batch

    source, client, db = local
    monkeypatch.setattr(migration, "default_local_db_path", lambda: source)
    ids = []

    def send(method, path, *, json_body=None):
        job_id = path.split("/")[4]
        if method == "GET":
            job = db.get(MigrationJob, job_id)
            return {"status": job.status, "summary": job.summary}
        ids.append(job_id)
        receipt = apply_batch(
            db, job_id, int(path.split("/")[-1]), json_body.pop("counts"), json_body,
            origin="desktop", license_id=1,
        )
        if len(ids) == 1:
            raise RuntimeError("后台写入后连接丢失")
        return receipt

    client.request_json = send
    with pytest.raises(RuntimeError, match="连接丢失"):
        migration.migrate_local_sqlite_to_cloud(source, batch_size=10)
    assert db.query(CloudCrawlRun).count() == 10
    result = migration.migrate_local_sqlite_to_cloud(source, batch_size=10)
    assert ids == [result["job_id"]] * 4
    assert result["summary"]["runs_inserted"] == 23
    assert db.query(CloudCrawlRun).count() == 23
    assert migration.inspect_migration_status()["already_migrated"]
    rollback_batch(db, result["job_id"], 1)
    db.commit()
    assert db.query(CloudCrawlRun).count() == 13
    info = migration.inspect_migration_status()
    assert info["restart"] and not info["already_migrated"]


def test_source_changes_after_confirmation_require_new_consent(local):
    source, client, _ = local
    key = migration.inspect_local_sqlite(source)["source_key"]
    with closing(sqlite3.connect(source)) as conn:
        conn.execute("DELETE FROM crawl_runs WHERE id=1")
        conn.commit()
    with pytest.raises(RuntimeError, match="重新检测并确认"):
        migration.migrate_local_sqlite_to_cloud(source, expected_source=key)
    assert not client.calls
