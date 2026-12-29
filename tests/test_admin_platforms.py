from pathlib import Path

from fastapi.testclient import TestClient

from server.db import DatabaseManager, set_db_manager
from server.main import create_app


def _client(tmp_path: Path) -> TestClient:
    set_db_manager(DatabaseManager(f"sqlite:///{tmp_path / 'server.sqlite3'}"))
    return TestClient(create_app())


def _admin_headers(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/admin/auth/login",
        json={"username": "admin", "password": "Admin@123456"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


def test_platform_list_has_city_stats_and_sync_capability(tmp_path: Path):
    with _client(tmp_path) as client:
        headers = _admin_headers(client)
        response = client.get("/api/admin/platforms", headers=headers)

    assert response.status_code == 200, response.text
    rows = response.json()["data"]
    mahua = next(row for row in rows if row["code"] == "mahua")
    assert mahua["name"] == "开心麻花"
    assert mahua["cityTotal"] >= 2
    assert mahua["cityEnabled"] >= 2
    assert mahua["syncSupported"] is True
    assert "lastSyncedAt" in mahua


def test_platform_update_preserves_code_and_returns_city_stats(tmp_path: Path):
    with _client(tmp_path) as client:
        headers = _admin_headers(client)
        rows = client.get("/api/admin/platforms", headers=headers).json()["data"]
        mahua = next(row for row in rows if row["code"] == "mahua")
        response = client.put(
            f"/api/admin/platforms/{mahua['id']}",
            headers=headers,
            json={"name": "开心麻花（公开入口）", "enabled": False, "sortOrder": 99},
        )
        assert response.status_code == 200, response.text
        updated = response.json()["data"]
        assert updated["code"] == "mahua"
        assert updated["name"] == "开心麻花（公开入口）"
        assert updated["enabled"] is False
        assert updated["sortOrder"] == 99
        assert updated["cityTotal"] >= 2
        assert updated["syncSupported"] is True

        rows = client.get("/api/admin/platforms", headers=headers).json()["data"]
        assert (
            next(row for row in rows if row["id"] == mahua["id"])["name"]
            == "开心麻花（公开入口）"
        )
