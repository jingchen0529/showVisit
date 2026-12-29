"""未激活桌面端的强制授权门禁验收。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core import paths
from app.main import app
from app.services.license_client import LicenseClient, set_license_client


@pytest.fixture
def unactivated_desktop(tmp_path, monkeypatch):
    """隔离本地状态，确保测试中没有历史密钥或服务器地址。"""
    monkeypatch.setenv("DAXI_DATA_DIR", str(tmp_path / "desktop-data"))
    monkeypatch.delenv("DAXI_SERVER_URL", raising=False)
    monkeypatch.delenv("DAXI_REQUIRE_LICENSE", raising=False)
    paths.data_dir.cache_clear()
    set_license_client(LicenseClient())
    try:
        with TestClient(app) as client:
            yield client
    finally:
        set_license_client(None)
        paths.data_dir.cache_clear()


def test_default_mode_requires_activation(unactivated_desktop):
    status = unactivated_desktop.get("/api/license/status")

    assert status.status_code == 200
    body = status.json()
    assert body["required"] is True
    assert body["unlocked"] is False
    assert body["has_saved_key"] is False


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("get", "/api/shows", {}),
        ("get", "/api/meta", {}),
        ("get", "/api/settings", {}),
        ("get", "/api/sources/showstart/options", {}),
        ("post", "/api/crawl", {"json": {"sources": ["damai"]}}),
        ("post", "/api/data/clear", {"json": {"scope": "all"}}),
        ("get", "/api/license/local-data", {}),
        ("post", "/api/license/migrate-local", {}),
    ],
)
def test_every_business_endpoint_is_blocked_without_activation(
    unactivated_desktop, method, path, kwargs
):
    response = getattr(unactivated_desktop, method)(path, **kwargs)

    assert response.status_code == 403, response.text
    assert response.json()["code"] == "LICENSE_REQUIRED"


def test_health_and_license_status_remain_available_for_activation(unactivated_desktop):
    assert unactivated_desktop.get("/api/health").status_code == 200
    assert unactivated_desktop.get("/api/license/status").status_code == 200
