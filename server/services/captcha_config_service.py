"""中央服务的大麦打码配置存储与安全序列化。"""

from __future__ import annotations

import base64
import hashlib
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from server.config import get_settings
from server.models import SystemSetting

CAPTCHA_CONFIG_KEY = "captcha.damai"

_DEFAULTS: dict[str, Any] = {
    "provider": "local_slider",
    "username": "",
    "softId": "",
    "auto": True,
    "allowManual": True,
    "fruitCaptchaType": 1358,
    "fruitStrategy": "provider_first",
    "fruitMaxRounds": 3,
}


def _fernet() -> Fernet:
    settings = get_settings()
    configured = settings.config_encryption_key.strip()
    if configured:
        key = configured.encode("ascii", "ignore")
        try:
            return Fernet(key)
        except ValueError as exc:
            raise RuntimeError(
                "DAXI_SERVER_CONFIG_ENCRYPTION_KEY 必须是 Fernet 兼容密钥"
            ) from exc
    digest = hashlib.sha256(settings.jwt_secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def _decrypt(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeDecodeError, ValueError):
        raise RuntimeError("中央打码配置密文无法解密，请检查配置加密密钥") from None


def _row(db: Session) -> SystemSetting | None:
    return db.get(SystemSetting, CAPTCHA_CONFIG_KEY)


def _raw_config(db: Session) -> dict[str, Any]:
    row = _row(db)
    return dict(row.value_json or {}) if row is not None else {}


def _config_version(raw: dict[str, Any]) -> int:
    try:
        return max(0, int(raw.get("version", 0) or 0))
    except (TypeError, ValueError):
        return 0


def get_config(db: Session) -> dict[str, Any]:
    raw = _raw_config(db)
    result = dict(_DEFAULTS)
    for key in _DEFAULTS:
        if key in raw:
            result[key] = raw[key]
    result["password"] = _decrypt(raw["passwordEncrypted"]) if raw.get("passwordEncrypted") else ""
    result["apiKey"] = _decrypt(raw["apiKeyEncrypted"]) if raw.get("apiKeyEncrypted") else ""
    result["version"] = _config_version(raw)
    row = _row(db)
    result["updatedAt"] = row.updated_at.isoformat() if row is not None else None
    return result


def serialize_admin(db: Session) -> dict[str, Any]:
    value = get_config(db)
    return {
        "provider": value["provider"],
        "username": value["username"],
        "hasPassword": bool(value["password"]),
        "hasApiKey": bool(value["apiKey"]),
        "softId": value["softId"],
        "auto": bool(value["auto"]),
        "allowManual": bool(value["allowManual"]),
        "fruitCaptchaType": int(value["fruitCaptchaType"]),
        "fruitStrategy": value["fruitStrategy"],
        "fruitMaxRounds": int(value["fruitMaxRounds"]),
        "version": value["version"],
        "updatedAt": value["updatedAt"],
    }


def serialize_client(db: Session) -> dict[str, Any]:
    value = get_config(db)
    return {
        "provider": value["provider"],
        "username": value["username"],
        "password": value["password"],
        "apiKey": value["apiKey"],
        "softId": value["softId"],
        "auto": bool(value["auto"]),
        "allowManual": bool(value["allowManual"]),
        "fruitCaptchaType": int(value["fruitCaptchaType"]),
        "fruitStrategy": value["fruitStrategy"],
        "fruitMaxRounds": int(value["fruitMaxRounds"]),
        "updatedAt": value["updatedAt"],
        "version": value["version"],
    }


def update_config(
    db: Session,
    values: dict[str, Any],
    *,
    updated_by: int | None = None,
) -> dict[str, Any]:
    raw = _raw_config(db)
    for key in _DEFAULTS:
        if key in values and values[key] is not None:
            raw[key] = values[key]

    if values.get("clearPassword"):
        raw.pop("passwordEncrypted", None)
    elif values.get("password"):
        raw["passwordEncrypted"] = _encrypt(str(values["password"]))
    if values.get("clearApiKey"):
        raw.pop("apiKeyEncrypted", None)
    elif values.get("apiKey"):
        raw["apiKeyEncrypted"] = _encrypt(str(values["apiKey"]))

    raw["version"] = _config_version(raw) + 1

    row = _row(db)
    if row is None:
        row = SystemSetting(key=CAPTCHA_CONFIG_KEY, value_json=raw, updated_by=updated_by)
        db.add(row)
    else:
        row.value_json = raw
        row.updated_by = updated_by
        row.updated_at = utc_now()
    db.flush()
    return serialize_admin(db)
