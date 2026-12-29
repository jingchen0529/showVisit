from __future__ import annotations

import ssl

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from app.routers import settings
from app.main import app


@pytest.fixture
def settings_files(monkeypatch, tmp_path):
    frontend_path = tmp_path / "frontend_settings.yaml"
    config_path = tmp_path / "configs" / "default.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        yaml.safe_dump(
            {
                "captcha": {
                    "provider": "bingtop",
                    "username": "stored-user",
                    "password": "stored-secret",
                    "fruit_strategy": "provider_first",
                    "fruit_max_rounds": 3,
                    "fruit_captcha_type": 1358,
                    "auto": False,
                },
                "browser": {"headless": True},
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    frontend_path.write_text(
        yaml.safe_dump(
            {
                "bingtuo": {
                    "username": "stored-user",
                    "password": "stored-secret",
                },
                "theme_color": "#abcdef",
                "fruit_captcha_type": 1358,
                "captcha_mode": "manual",
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "_settings_path", lambda: frontend_path)
    from app.core import paths

    monkeypatch.setattr(paths, "config_path", lambda: config_path)
    return frontend_path, config_path


def _read_yaml(path):
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _assert_public_bingtuo(payload, *, has_password):
    assert payload["bingtuo"]["username"] == "stored-user"
    assert payload["bingtuo"]["has_password"] is has_password
    assert "password" not in payload["bingtuo"]
    assert "stored-secret" not in str(payload)


def test_get_settings_omits_stored_password_and_reports_has_password(settings_files):
    with TestClient(app) as client:
        response = client.get("/api/settings")

    assert response.status_code == 200
    _assert_public_bingtuo(response.json(), has_password=True)


def test_get_bingtuo_omits_password_and_reports_has_password(settings_files):
    with TestClient(app) as client:
        response = client.get("/api/settings/bingtuo")

    assert response.status_code == 200
    body = response.json()
    assert body == {"username": "stored-user", "has_password": True}
    assert "stored-secret" not in response.text


def test_get_bingtuo_password_returns_configured_secret(settings_files):
    with TestClient(app) as client:
        response = client.get("/api/settings/bingtuo/password")

    assert response.status_code == 200
    assert response.json() == {"password": "stored-secret"}


def test_whitespace_only_stored_password_is_reported_as_unconfigured(settings_files):
    frontend_path, _ = settings_files
    frontend = _read_yaml(frontend_path)
    frontend["bingtuo"]["password"] = "   "
    frontend_path.write_text(
        yaml.safe_dump(frontend, allow_unicode=True), encoding="utf-8"
    )

    with TestClient(app) as client:
        settings_response = client.get("/api/settings")
        bingtuo_response = client.get("/api/settings/bingtuo")
        update_response = client.post(
            "/api/settings", json={"theme_color": "#123456"}
        )
        balance_response = client.get("/api/settings/bingtuo/balance")

    assert settings_response.json()["bingtuo"]["has_password"] is False
    assert bingtuo_response.json()["has_password"] is False
    assert update_response.json()["settings"]["bingtuo"]["has_password"] is False
    assert balance_response.json()["configured"] is False


def test_update_with_new_secret_persists_but_never_returns_it(settings_files):
    frontend_path, config_path = settings_files
    with TestClient(app) as client:
        response = client.post(
            "/api/settings",
            json={"bingtuo": {"username": "new-user", "password": "new-secret"}},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["settings"]["bingtuo"] == {
        "username": "new-user",
        "has_password": True,
    }
    assert "new-secret" not in response.text
    assert _read_yaml(frontend_path)["bingtuo"]["password"] == "new-secret"
    assert _read_yaml(config_path)["captcha"]["password"] == "new-secret"


def test_partial_noncredential_update_preserves_omitted_values(settings_files):
    frontend_path, config_path = settings_files
    with TestClient(app) as client:
        response = client.post("/api/settings", json={"theme_color": "#123456"})

    assert response.status_code == 200
    frontend = _read_yaml(frontend_path)
    config = _read_yaml(config_path)
    assert frontend == {
        "bingtuo": {"username": "stored-user", "password": "stored-secret"},
        "theme_color": "#123456",
        "fruit_captcha_type": 1358,
        "captcha_mode": "manual",
    }
    assert config["captcha"]["username"] == "stored-user"
    assert config["captcha"]["password"] == "stored-secret"
    assert config["captcha"]["fruit_captcha_type"] == 1358
    assert config["captcha"]["auto"] is False
    assert config["browser"] == {"headless": True}


@pytest.mark.parametrize("password", [None, "", "   ", "••••••••", "********", "******"])
def test_blank_omitted_or_masked_password_preserves_existing_secret(
    settings_files, password
):
    frontend_path, config_path = settings_files
    bingtuo = {"username": "stored-user"}
    if password is not None:
        bingtuo["password"] = password

    with TestClient(app) as client:
        response = client.post("/api/settings", json={"bingtuo": bingtuo})

    assert response.status_code == 200
    assert "stored-secret" not in response.text
    assert _read_yaml(frontend_path)["bingtuo"]["password"] == "stored-secret"
    assert _read_yaml(config_path)["captcha"]["password"] == "stored-secret"


def test_explicit_clear_password_removes_secret_from_both_stores(settings_files):
    frontend_path, config_path = settings_files
    with TestClient(app) as client:
        response = client.post(
            "/api/settings", json={"bingtuo": {"clear_password": True}}
        )

    assert response.status_code == 200
    body = response.json()
    assert body["settings"]["bingtuo"] == {
        "username": "stored-user",
        "has_password": False,
    }
    assert _read_yaml(frontend_path)["bingtuo"]["password"] == ""
    captcha = _read_yaml(config_path)["captcha"]
    assert captcha["password"] == ""
    assert captcha["provider"] == "local_slider"
    assert captcha["fruit_strategy"] == "local_only"


def test_clear_password_takes_precedence_over_supplied_password(settings_files):
    frontend_path, config_path = settings_files
    with TestClient(app) as client:
        response = client.post(
            "/api/settings",
            json={
                "bingtuo": {
                    "password": "replacement-secret",
                    "clear_password": True,
                }
            },
        )

    assert response.status_code == 200
    assert "replacement-secret" not in response.text
    assert _read_yaml(frontend_path)["bingtuo"]["password"] == ""
    assert _read_yaml(config_path)["captcha"]["password"] == ""


def test_nonplaceholder_asterisk_password_is_stored_as_new_secret(settings_files):
    frontend_path, config_path = settings_files
    with TestClient(app) as client:
        response = client.post(
            "/api/settings", json={"bingtuo": {"password": "***"}}
        )

    assert response.status_code == 200
    assert "***" not in response.text
    assert _read_yaml(frontend_path)["bingtuo"]["password"] == "***"
    assert _read_yaml(config_path)["captcha"]["password"] == "***"


@pytest.mark.parametrize("username", ["", "   "])
def test_incomplete_merged_credentials_fall_back_from_bingtop(
    settings_files, username
):
    frontend_path, config_path = settings_files
    with TestClient(app) as client:
        response = client.post(
            "/api/settings", json={"bingtuo": {"username": username}}
        )

    assert response.status_code == 200
    assert _read_yaml(frontend_path)["bingtuo"]["password"] == "stored-secret"
    captcha = _read_yaml(config_path)["captcha"]
    assert captcha["provider"] == "local_slider"
    assert captcha["fruit_strategy"] == "local_only"


def test_incomplete_persisted_credentials_fall_back_on_unrelated_update(settings_files):
    frontend_path, config_path = settings_files
    frontend = _read_yaml(frontend_path)
    frontend["bingtuo"]["password"] = "   "
    frontend_path.write_text(
        yaml.safe_dump(frontend, allow_unicode=True), encoding="utf-8"
    )

    with TestClient(app) as client:
        response = client.post("/api/settings", json={"theme_color": "#123456"})

    assert response.status_code == 200
    captcha = _read_yaml(config_path)["captcha"]
    assert captcha["provider"] == "local_slider"
    assert captcha["fruit_strategy"] == "local_only"


def test_malformed_password_validation_never_echoes_secret(settings_files):
    frontend_path, config_path = settings_files
    secret = "distinct-malformed-secret-314159"

    with TestClient(app) as client:
        response = client.post(
            "/api/settings",
            json={"bingtuo": {"password": {"raw": secret}}},
        )

    assert response.status_code == 422
    assert response.json() == {"detail": "设置格式无效"}
    assert secret not in response.text
    assert _read_yaml(frontend_path)["bingtuo"]["password"] == "stored-secret"
    assert _read_yaml(config_path)["captcha"]["password"] == "stored-secret"


def test_cloud_managed_captcha_update_is_rejected(settings_files, monkeypatch):
    frontend_path, config_path = settings_files

    class ManagedLicense:
        @staticmethod
        def is_cloud_enabled():
            return True

    monkeypatch.setattr(
        "app.services.license_client.get_license_client",
        lambda: ManagedLicense(),
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/settings",
            json={"bingtuo": {"username": "desktop-edit", "password": "new-secret"}},
        )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "大麦打码配置由中央后台托管，请在后台配置并下发"
    }
    assert _read_yaml(frontend_path)["bingtuo"]["username"] == "stored-user"
    assert _read_yaml(config_path)["captcha"]["username"] == "stored-user"


def test_cloud_managed_unrelated_settings_do_not_rewrite_captcha(settings_files, monkeypatch):
    frontend_path, config_path = settings_files

    class ManagedLicense:
        @staticmethod
        def is_cloud_enabled():
            return True

    monkeypatch.setattr(
        "app.services.license_client.get_license_client",
        lambda: ManagedLicense(),
    )

    before = _read_yaml(config_path)["captcha"].copy()
    with TestClient(app) as client:
        response = client.post("/api/settings", json={"theme_color": "#123456"})

    assert response.status_code == 200
    assert _read_yaml(frontend_path)["theme_color"] == "#123456"
    assert _read_yaml(config_path)["captcha"] == before


def test_update_failure_never_echoes_exception_material(settings_files, monkeypatch):
    secret = "distinct-storage-error-secret-271828"

    def fail_save(_settings):
        raise RuntimeError(secret)

    monkeypatch.setattr(settings, "_save_settings", fail_save)
    with TestClient(app) as client:
        response = client.post(
            "/api/settings", json={"bingtuo": {"password": "replacement"}}
        )

    assert response.status_code == 500
    assert response.json() == {"detail": "保存设置失败"}
    assert secret not in response.text


def test_saving_bingtop_credentials_enables_provider_first(monkeypatch, tmp_path):
    frontend_path = tmp_path / "frontend_settings.yaml"
    config_path = tmp_path / "configs" / "default.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        yaml.safe_dump(
            {
                "captcha": {
                    "provider": "bingtop",
                    "fruit_strategy": "local_first",
                    "fruit_max_rounds": 2,
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "_settings_path", lambda: frontend_path)

    from app.core import paths

    monkeypatch.setattr(paths, "config_path", lambda: config_path)
    req = settings.SettingsUpdate(
        bingtuo=settings.BingtuoUpdate(username="demo", password="secret"),
        captcha_mode="auto",
    )

    result = settings.update_settings(req)
    saved = yaml.safe_load(config_path.read_text(encoding="utf-8"))

    assert result["success"] is True
    assert saved["captcha"]["fruit_strategy"] == "provider_first"
    assert saved["captcha"]["fruit_max_rounds"] == 3


async def test_bingtop_balance_uses_bundled_ca_without_environment(monkeypatch):
    captured: dict = {}

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"code": 0, "data": {"points": 321}}

    class AsyncClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, *, data):
            captured["url"] = url
            captured["data"] = data
            return Response()

    monkeypatch.setattr(
        settings,
        "_load_settings",
        lambda: settings.SettingsData(
            bingtuo=settings.BingtuoCredentials(username="demo", password="secret")
        ),
    )
    monkeypatch.setattr(httpx, "AsyncClient", AsyncClient)
    monkeypatch.setenv("SSL_CERT_FILE", "/missing/cert.pem")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")

    result = await settings.get_bingtuo_balance()

    assert result == {"configured": True, "points": 321, "error": ""}
    assert isinstance(captured["verify"], ssl.SSLContext)
    assert captured["trust_env"] is False
    assert captured["data"] == {"username": "demo", "password": "secret"}


@pytest.mark.parametrize(
    ("username", "password"),
    [
        ("", ""),
        ("demo", ""),
        ("", "secret"),
        ("   ", "\t"),
    ],
)
async def test_bingtop_balance_requires_complete_credentials(
    monkeypatch, username, password
):
    class UnexpectedClient:
        def __init__(self, **kwargs):
            raise AssertionError("未配置完整凭据时不应请求冰拓")

    monkeypatch.setattr(
        settings,
        "_load_settings",
        lambda: settings.SettingsData(
            bingtuo=settings.BingtuoCredentials(
                username=username,
                password=password,
            )
        ),
    )
    monkeypatch.setattr(httpx, "AsyncClient", UnexpectedClient)

    result = await settings.get_bingtuo_balance()

    assert result == {
        "configured": False,
        "points": None,
        "error": "未配置冰拓账号",
    }


async def test_bingtop_balance_returns_transport_error(monkeypatch):
    class AsyncClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            raise httpx.ConnectError("连接超时")

        async def __aexit__(self, exc_type, exc, traceback):
            return None

    monkeypatch.setattr(
        settings,
        "_load_settings",
        lambda: settings.SettingsData(
            bingtuo=settings.BingtuoCredentials(username="demo", password="secret")
        ),
    )
    monkeypatch.setattr(httpx, "AsyncClient", AsyncClient)

    result = await settings.get_bingtuo_balance()

    assert result == {"configured": True, "points": None, "error": "查询失败: 连接超时"}
