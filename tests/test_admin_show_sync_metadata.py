from pathlib import Path

from fastapi.testclient import TestClient

from server.db import DatabaseManager, init_database, set_db_manager
from server.main import create_app
from server.models import AdminUser, CloudShow, LicenseKey


def test_admin_shows_default_to_recent_sync_and_include_customer(tmp_path: Path):
    manager = DatabaseManager(f"sqlite:///{tmp_path / 'server.sqlite3'}")
    set_db_manager(manager)
    init_database(manager.engine)
    client = TestClient(create_app())

    with manager.session_factory() as db:
        admin = AdminUser(username="issuer", real_name="发版管理员")
        setattr(admin, "password_hash", "test-password-hash")
        db.add(admin)
        db.flush()
        license_key = LicenseKey(
            key_hash="a" * 64,
            key_mask="DAXI-TEST-****-SYNC",
            label="测试客户A",
            status="bound",
            created_by=admin.id,
        )
        db.add(license_key)
        db.flush()
        db.add_all(
            [
                CloudShow(
                    id="show-old",
                    source="damai",
                    source_id="old",
                    title="旧演出",
                    city="北京",
                    status="onsale",
                    start_time="2026-12-01T19:30:00",
                    event_group_id="event-old",
                    payload={
                        "id": "show-old",
                        "source": "damai",
                        "source_id": "old",
                        "title": "旧演出",
                        "venue": {"name": "测试剧场", "city": "北京"},
                        "price": {"min_price": 100, "max_price": 100},
                        "status": "onsale",
                        "start_time": "2026-12-01T19:30:00",
                    },
                    crawled_at="2026-11-01T00:00:00",
                    last_confirmed_at="2026-11-01T00:00:00",
                ),
                CloudShow(
                    id="show-new",
                    source="tongminghu",
                    source_id="new",
                    title="新演出",
                    city="北京",
                    status="onsale",
                    start_time="2027-01-22T19:30:00",
                    event_group_id="event-new",
                    payload={
                        "id": "show-new",
                        "source": "tongminghu",
                        "source_id": "new",
                        "title": "新演出",
                        "venue": {"name": "测试剧场", "city": "北京"},
                        "price": {"min_price": 100, "max_price": 100},
                        "status": "onsale",
                        "start_time": "2027-01-22T19:30:00",
                    },
                    crawled_at="2026-12-30T05:27:00",
                    last_confirmed_at="2026-12-30T05:27:00",
                    last_license_id=license_key.id,
                ),
            ]
        )
        db.commit()

    with client:
        login = client.post(
            "/api/admin/auth/login",
            json={"username": "admin", "password": "Admin@123456"},
        )
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}
        response = client.get("/api/admin/shows", headers=headers)

    assert response.status_code == 200, response.text
    item = response.json()["data"]["items"][0]
    assert item["id"] == "show-new"
    assert item["last_license_id"] == license_key.id
    assert item["last_license_admin"] == {
        "username": "issuer",
        "real_name": "发版管理员",
    }
