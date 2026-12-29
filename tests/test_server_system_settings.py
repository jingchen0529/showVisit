from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from server.db import DatabaseManager, set_db_manager
from server.main import create_app


def _client(tmp_path: Path) -> TestClient:
    set_db_manager(DatabaseManager(f"sqlite:///{tmp_path / 'server.sqlite3'}"))
    return TestClient(create_app())


def test_system_settings_groups_captcha_and_preserves_secret_contract(tmp_path: Path):
    with _client(tmp_path) as client:
        login = client.post(
            "/api/admin/auth/login",
            json={"username": "admin", "password": "Admin@123456"},
        )
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}

        current = client.get("/api/admin/system/settings", headers=headers)
        assert current.status_code == 200, current.text
        assert current.json()["data"]["captcha"]["provider"] == "local_slider"

        saved = client.put(
            "/api/admin/system/settings",
            headers=headers,
            json={
                "captcha": {
                    "provider": "bingtop",
                    "username": "system-user",
                    "password": "system-password",
                    "apiKey": "system-api-key",
                    "auto": True,
                    "allowManual": True,
                    "fruitCaptchaType": 1358,
                    "fruitStrategy": "provider_first",
                    "fruitMaxRounds": 3,
                }
            },
        )
        assert saved.status_code == 200, saved.text
        body = saved.json()["data"]["captcha"]
        assert body["provider"] == "bingtop"
        assert body["username"] == "system-user"
        assert body["hasPassword"] is True
        assert body["hasApiKey"] is True
        assert "system-password" not in saved.text
        assert "system-api-key" not in saved.text
