from __future__ import annotations

from pathlib import Path

import yaml

from app.core import paths
from app.services import remote_config


class _License:
    def __init__(self, *, cloud: bool, unlocked: bool) -> None:
        self.cloud = cloud
        self.unlocked = unlocked

    def is_cloud_enabled(self) -> bool:
        return self.cloud

    def is_unlocked(self) -> bool:
        return self.unlocked


class _Remote:
    def __init__(self, payload):
        self.payload = payload

    def request_json(self, method: str, path: str):
        assert method == "GET"
        assert path == "/api/client/config/captcha"
        return self.payload


def test_sync_remote_captcha_config_caches_user_and_frontend_config(monkeypatch, tmp_path: Path):
    data_dir = tmp_path / "data"
    bundled = tmp_path / "bundled.yaml"
    bundled.write_text(
        yaml.safe_dump({"captcha": {"provider": "local_slider"}, "browser": {"headless": True}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(paths, "data_dir", lambda: data_dir)
    monkeypatch.setattr(paths, "config_path", lambda: bundled)
    monkeypatch.setattr(
        remote_config,
        "get_license_client",
        lambda: _License(cloud=True, unlocked=True),
    )
    monkeypatch.setattr(
        remote_config,
        "get_remote_client",
        lambda: _Remote(
            {
                "captcha": {
                    "provider": "bingtop",
                    "username": "remote-user",
                    "password": "remote-pass",
                    "auto": True,
                    "fruitCaptchaType": 1358,
                    "fruitStrategy": "provider_only",
                    "fruitMaxRounds": 1,
                }
            }
        ),
    )

    result = remote_config.sync_remote_captcha_config()

    assert result is not None
    cached_config = yaml.safe_load(
        (data_dir / "configs" / "default.yaml").read_text(encoding="utf-8")
    )
    assert cached_config["captcha"] == {
        "provider": "bingtop",
        "username": "remote-user",
        "password": "remote-pass",
        "auto": True,
        "fruit_captcha_type": 1358,
        "fruit_strategy": "provider_only",
        "fruit_max_rounds": 1,
    }
    frontend = yaml.safe_load(
        (data_dir / "frontend_settings.yaml").read_text(encoding="utf-8")
    )
    assert frontend["bingtuo"] == {"username": "remote-user", "password": "remote-pass"}
    assert frontend["fruit_captcha_type"] == 1358
    assert frontend["captcha_mode"] == "auto"


def test_sync_remote_captcha_config_keeps_local_mode_without_cloud(monkeypatch):
    called = False

    def fail_remote():
        nonlocal called
        called = True
        raise AssertionError("remote client should not be used in local mode")

    monkeypatch.setattr(
        remote_config,
        "get_license_client",
        lambda: _License(cloud=False, unlocked=True),
    )
    monkeypatch.setattr(remote_config, "get_remote_client", fail_remote)

    assert remote_config.sync_remote_captcha_config() is None
    assert called is False
