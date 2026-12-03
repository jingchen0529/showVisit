"""集中管理端接口测试（admin/app.py）。"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

admin = importlib.import_module("admin.app")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("CLIENT_TOKEN", raising=False)
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "secret")
    admin._admin_tokens.clear()
    with TestClient(admin.app) as tc:
        yield tc


def _login(client: TestClient) -> dict:
    resp = client.post("/admin/login", json={"username": "admin", "password": "secret"})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def test_admin_login_wrong_password(client):
    resp = client.post("/admin/login", json={"username": "admin", "password": "bad"})
    assert resp.status_code == 401


def test_admin_bingtuo_requires_token(client):
    resp = client.get("/admin/bingtuo")
    assert resp.status_code == 401


def test_update_and_fetch_credentials(client):
    headers = _login(client)
    resp = client.put(
        "/admin/bingtuo",
        json={"username": "demo@example.com", "password": "pw123"},
        headers=headers,
    )
    assert resp.status_code == 200

    # 管理端查看：密码只回掩码
    resp = client.get("/admin/bingtuo", headers=headers)
    body = resp.json()
    assert body["username"] == "demo@example.com"
    assert body["has_password"] is True
    assert body["password_masked"] == "••••••••"

    # 客户端拉取：返回明文（未配 CLIENT_TOKEN，无鉴权）
    resp = client.get("/client/bingtuo")
    assert resp.json() == {"username": "demo@example.com", "password": "pw123"}


def test_client_token_auth(client, monkeypatch):
    monkeypatch.setenv("CLIENT_TOKEN", "shared-secret")
    headers = _login(client)
    client.put(
        "/admin/bingtuo",
        json={"username": "u", "password": "p"},
        headers=headers,
    )
    # 无 token / 错 token 被拒
    assert client.get("/client/bingtuo").status_code == 401
    bad = {"Authorization": "Bearer wrong"}
    assert client.get("/client/bingtuo", headers=bad).status_code == 401
    # 正确 token 通过
    ok = {"Authorization": "Bearer shared-secret"}
    resp = client.get("/client/bingtuo", headers=ok)
    assert resp.json() == {"username": "u", "password": "p"}


def test_clear_password(client):
    headers = _login(client)
    client.put("/admin/bingtuo", json={"username": "u", "password": "p"}, headers=headers)
    resp = client.put(
        "/admin/bingtuo",
        json={"username": "u", "password": "", "clear_password": True},
        headers=headers,
    )
    assert resp.status_code == 200
    resp = client.get("/client/bingtuo")
    assert resp.json()["password"] == ""


def test_system_settings_roundtrip(client):
    headers = _login(client)
    resp = client.put(
        "/admin/system",
        json={"app_name": "我的采集平台", "logo_url": "https://example.com/logo.png"},
        headers=headers,
    )
    assert resp.status_code == 200
    resp = client.get("/admin/system", headers=headers)
    body = resp.json()
    assert body["app_name"] == "我的采集平台"
    assert body["logo_url"] == "https://example.com/logo.png"
    assert "username" in body["bingtuo"]


def test_admin_system_requires_token(client):
    assert client.get("/admin/system").status_code == 401
    assert client.put("/admin/system", json={"app_name": "x"}).status_code == 401


def test_index_page(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "系统管理" in resp.text
