"""P2 回归测试：代理 URL 解析、系统设置同步、连通性检测与移动端详情代理透传。"""

from __future__ import annotations

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from app.crawlers.damai.mobile_detail import DamaiMobileDetailClient
from app.main import app
from app.routers import settings
from app.utils.proxy import (
    build_proxy_url,
    normalize_proxy_parts,
    parse_playwright_proxy,
    redact_proxy_url,
)


def test_proxy_utils_parse_build_and_redact():
    server, user, pwd = normalize_proxy_parts("http://alice:s3cr%40t@127.0.0.1:7890")
    assert server == "http://127.0.0.1:7890"
    assert user == "alice"
    assert pwd == "s3cr@t"

    built = build_proxy_url("socks5://proxy.example.com:1080", username="bob", password="p@w")
    assert built == "socks5://bob:p%40w@proxy.example.com:1080"

    pw = parse_playwright_proxy(built)
    assert pw == {
        "server": "socks5://proxy.example.com:1080",
        "username": "bob",
        "password": "p@w",
    }

    assert redact_proxy_url(built) == "socks5://bob:***@proxy.example.com:1080"
    assert "p@w" not in redact_proxy_url(built)

    with pytest.raises(ValueError, match="仅支持"):
        normalize_proxy_parts("ftp://127.0.0.1:21")


def test_proxy_settings_save_sync_and_secret_safety(monkeypatch, tmp_path):
    frontend_path = tmp_path / "frontend_settings.yaml"
    config_path = tmp_path / "configs" / "default.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        yaml.safe_dump({"browser": {"headless": True}}, allow_unicode=True),
        encoding="utf-8",
    )

    monkeypatch.setattr(settings, "_settings_path", lambda: frontend_path)
    from app.core import paths

    monkeypatch.setattr(paths, "config_path", lambda: config_path)

    with TestClient(app) as client:
        # 1. 保存启用状态的认证代理：同步到 browser.proxy 且响应绝不泄露密码
        r1 = client.post(
            "/api/settings",
            json={
                "proxy": {
                    "enabled": True,
                    "server": "http://127.0.0.1:7890",
                    "username": "corp-user",
                    "password": "proxy-secret-999",
                }
            },
        )
        assert r1.status_code == 200
        assert "proxy-secret-999" not in r1.text
        proxy_pub = r1.json()["settings"]["proxy"]
        assert proxy_pub == {
            "enabled": True,
            "server": "http://127.0.0.1:7890",
            "username": "corp-user",
            "has_password": True,
        }
        cfg = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        assert cfg["browser"]["proxy"] == "http://corp-user:proxy-secret-999@127.0.0.1:7890"

        # 2. 关闭代理开关：保留地址和凭据，但 browser.proxy 置空回退直连
        r2 = client.post("/api/settings", json={"proxy": {"enabled": False}})
        assert r2.status_code == 200
        assert r2.json()["settings"]["proxy"]["has_password"] is True
        cfg2 = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        assert cfg2["browser"]["proxy"] == ""

        # 3. 非法协议被 422 拒绝
        r_bad = client.post(
            "/api/settings",
            json={"proxy": {"enabled": True, "server": "ftp://127.0.0.1:21"}},
        )
        assert r_bad.status_code == 422


@pytest.mark.asyncio
async def test_proxy_connectivity_endpoint_uses_proxy_and_redacts_errors(monkeypatch, tmp_path):
    frontend_path = tmp_path / "frontend_settings.yaml"
    monkeypatch.setattr(settings, "_settings_path", lambda: frontend_path)

    captured: dict = {}

    class OkResp:
        status_code = 200

    class FakeClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return None

        async def get(self, url, **_kwargs):
            captured["url"] = url
            return OkResp()

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)

    res = await settings.test_proxy_connectivity(
        {
            "enabled": True,
            "server": "socks5://127.0.0.1:1080",
            "username": "u",
            "password": "secret-password",
        }
    )
    assert res["ok"] is True
    assert res["status_code"] == 200
    assert captured["proxy"] == "socks5://u:secret-password@127.0.0.1:1080"
    assert captured["trust_env"] is False
    assert "secret-password" not in str(res)


def test_mobile_detail_client_passes_proxy_and_disables_env(monkeypatch):
    captured: dict = {}

    class FakeClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    DamaiMobileDetailClient(proxy="http://127.0.0.1:7890")
    assert captured["proxy"] == "http://127.0.0.1:7890"
    assert captured["trust_env"] is False
