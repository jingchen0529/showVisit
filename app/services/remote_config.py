"""中央服务配置同步到桌面本地采集配置。"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import yaml

from app.core import paths
from app.services.license_client import get_license_client
from app.services.remote_client import get_remote_client

_SYNC_LOCK = threading.RLock()
_CAPTCHA_FIELDS = {
    "provider": "provider",
    "apiKey": "api_key",
    "username": "username",
    "password": "password",
    "softId": "soft_id",
    "auto": "auto",
    "allowManual": "allow_manual",
    "fruitCaptchaType": "fruit_captcha_type",
    "fruitStrategy": "fruit_strategy",
    "fruitMaxRounds": "fruit_max_rounds",
}


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
        return data if isinstance(data, dict) else {}
    except (OSError, yaml.YAMLError):
        return {}


def _write_yaml(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(
        yaml.safe_dump(data, allow_unicode=True, default_flow_style=False, sort_keys=False),
        encoding="utf-8",
    )
    temp.replace(path)


def _apply_captcha_config(captcha: dict[str, Any], remote: dict[str, Any]) -> None:
    for remote_key, local_key in _CAPTCHA_FIELDS.items():
        if remote_key in remote:
            captcha[local_key] = remote[remote_key]


def _cache_frontend_settings(remote: dict[str, Any]) -> None:
    settings_path = paths.data_dir() / "frontend_settings.yaml"
    settings = _read_yaml(settings_path)
    bingtuo = settings.setdefault("bingtuo", {})
    if not isinstance(bingtuo, dict):
        bingtuo = {}
        settings["bingtuo"] = bingtuo
    if "username" in remote:
        bingtuo["username"] = remote["username"]
    if "password" in remote:
        bingtuo["password"] = remote["password"]
    if "fruitCaptchaType" in remote:
        settings["fruit_captcha_type"] = remote["fruitCaptchaType"]
    if "auto" in remote:
        settings["captcha_mode"] = "auto" if remote["auto"] else "manual"
    _write_yaml(settings_path, settings)


def _local_config_path() -> Path:
    """返回可写的用户配置路径，避免覆盖随包只读模板。"""

    configured = paths.config_path()
    data_root = paths.data_dir().resolve()
    try:
        if configured.resolve().is_relative_to(data_root):
            return configured
    except OSError:
        pass

    user_path = data_root / "configs" / "default.yaml"
    if not user_path.exists() and configured.exists():
        user_path.parent.mkdir(parents=True, exist_ok=True)
        user_path.write_text(configured.read_text(encoding="utf-8"), encoding="utf-8")
    return user_path


def sync_remote_captcha_config() -> dict[str, Any] | None:
    """拉取授权设备可用的中央大麦打码配置并覆盖本地缓存。

    未配置中央服务或未完成激活时返回 ``None``，保留本地开发模式。
    """

    license_client = get_license_client()
    if not license_client.is_cloud_enabled() or not license_client.is_unlocked():
        return None

    with _SYNC_LOCK:
        payload = get_remote_client().request_json("GET", "/api/client/config/captcha")
        remote = payload.get("captcha") if isinstance(payload, dict) else None
        if not isinstance(remote, dict):
            raise RuntimeError("中央服务未返回有效的大麦打码配置")

        config_path = _local_config_path()
        config = _read_yaml(config_path)
        captcha = config.setdefault("captcha", {})
        if not isinstance(captcha, dict):
            captcha = {}
            config["captcha"] = captcha
        _apply_captcha_config(captcha, remote)
        _write_yaml(config_path, config)
        _cache_frontend_settings(remote)
        return remote
