from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from server.db import DatabaseManager, set_db_manager
from server.main import create_app
from server.models import SystemSetting


def _client(tmp_path: Path) -> tuple[DatabaseManager, TestClient]:
    manager = DatabaseManager(f"sqlite:///{tmp_path / 'server.sqlite3'}")
    set_db_manager(manager)
    return manager, TestClient(create_app())


def _admin_headers(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/admin/auth/login",
        json={"username": "admin", "password": "Admin@123456"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


def test_admin_captcha_config_encrypts_secrets_and_hides_them(tmp_path: Path):
    manager, client = _client(tmp_path)
    with client:
        headers = _admin_headers(client)
        initial = client.get("/api/admin/system/captcha", headers=headers)
        assert initial.status_code == 200
        assert initial.json()["data"]["hasPassword"] is False

        saved = client.put(
            "/api/admin/system/captcha",
            headers=headers,
            json={
                "provider": "bingtop",
                "username": "bing-user",
                "password": "bing-password",
                "apiKey": "bing-api-key",
                "fruitCaptchaType": 1358,
                "fruitStrategy": "provider_only",
                "fruitMaxRounds": 2,
            },
        )
        assert saved.status_code == 200, saved.text
        body = saved.json()["data"]
        assert body["provider"] == "bingtop"
        assert body["username"] == "bing-user"
        assert body["hasPassword"] is True
        assert body["hasApiKey"] is True
        assert "bing-password" not in saved.text
        assert "bing-api-key" not in saved.text

        row_session = manager.session_factory()
        try:
            row = row_session.get(SystemSetting, "captcha.damai")
            assert row is not None
            assert "bing-password" not in str(row.value_json)
            assert "bing-api-key" not in str(row.value_json)
            assert row.value_json["passwordEncrypted"]
            assert row.value_json["apiKeyEncrypted"]
        finally:
            row_session.close()


def test_client_captcha_config_requires_license_and_returns_decrypted_values(tmp_path: Path):
    _manager, client = _client(tmp_path)
    with client:
        headers = _admin_headers(client)
        assert client.get("/api/client/config/captcha").status_code == 401

        client.put(
            "/api/admin/system/captcha",
            headers=headers,
            json={
                "provider": "bingtop",
                "username": "bing-user",
                "password": "bing-password",
                "apiKey": "bing-api-key",
                "softId": "soft-1",
                "auto": True,
                "allowManual": True,
                "fruitCaptchaType": 1358,
                "fruitStrategy": "provider_only",
                "fruitMaxRounds": 2,
            },
        )
        issued = client.post(
            "/api/admin/licenses/batch",
            headers=headers,
            json={"count": 1, "label": "test"},
        )
        assert issued.status_code == 200, issued.text
        key = issued.json()["data"]["items"][0]["plaintextKey"]
        activated = client.post(
            "/api/client/license/activate",
            json={
                "license_key": key,
                "device_fingerprint": "a" * 64,
                "device_name": "test",
                "device_os": "test",
            },
        )
        assert activated.status_code == 200, activated.text
        token = activated.json()["access_token"]

        response = client.get(
            "/api/client/config/captcha",
            headers={
                "Authorization": f"Bearer {token}",
                "X-Device-Fingerprint": "a" * 64,
            },
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        captcha = payload["captcha"]
        assert captcha == {
            "provider": "bingtop",
            "username": "bing-user",
            "password": "bing-password",
            "apiKey": "bing-api-key",
            "softId": "soft-1",
            "auto": True,
            "allowManual": True,
            "fruitCaptchaType": 1358,
            "fruitStrategy": "provider_only",
            "fruitMaxRounds": 2,
            "updatedAt": captcha["updatedAt"],
            "version": 1,
        }
        assert payload["version"] == 1
        assert payload["updatedAt"] == captcha["updatedAt"]
