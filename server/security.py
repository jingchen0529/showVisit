"""密码哈希、JWT 签发与校验、桌面端密钥生成/摘要/掩码。"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt

from server.config import get_settings

# 去掉易混淆字符（0/O/1/I/L）便于人工抄录与客服核对
_KEY_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def normalize_license_key(raw_key: str) -> str:
    cleaned = "".join(ch for ch in raw_key.strip().upper() if ch.isalnum())
    if cleaned.startswith("DAXI"):
        cleaned = cleaned[4:]
    if len(cleaned) != 16:
        return raw_key.strip().upper()
    return f"DAXI-{cleaned[0:4]}-{cleaned[4:8]}-{cleaned[8:12]}-{cleaned[12:16]}"


def generate_license_key() -> str:
    groups = [
        "".join(secrets.choice(_KEY_ALPHABET) for _ in range(4))
        for _ in range(4)
    ]
    return "DAXI-" + "-".join(groups)


def hash_license_key(raw_key: str) -> str:
    normalized = normalize_license_key(raw_key)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def mask_license_key(raw_key: str) -> str:
    normalized = normalize_license_key(raw_key)
    parts = normalized.split("-")
    if len(parts) == 5 and parts[0] == "DAXI":
        return f"DAXI-{parts[1]}-****-****-{parts[4]}"
    if len(normalized) <= 8:
        return "****"
    return f"{normalized[:4]}****{normalized[-4:]}"


def _encode_jwt(payload: dict[str, Any], expires_delta: timedelta) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    body = {
        **payload,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    return jwt.encode(body, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_jwt(token: str) -> dict[str, Any]:
    settings = get_settings()
    return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])


def create_admin_access_token(user_id: int, username: str) -> str:
    settings = get_settings()
    return _encode_jwt(
        {"sub": str(user_id), "username": username, "kind": "admin_access"},
        timedelta(minutes=settings.admin_access_token_minutes),
    )


def create_admin_refresh_token(user_id: int, username: str) -> str:
    settings = get_settings()
    return _encode_jwt(
        {"sub": str(user_id), "username": username, "kind": "admin_refresh"},
        timedelta(days=settings.admin_refresh_token_days),
    )


def create_client_license_token(license_id: int, device_fingerprint: str) -> tuple[str, datetime]:
    settings = get_settings()
    delta = timedelta(minutes=settings.client_token_minutes)
    expires_at = datetime.now(timezone.utc) + delta
    token = _encode_jwt(
        {
            "sub": str(license_id),
            "device_fingerprint": device_fingerprint,
            "kind": "client_license",
        },
        delta,
    )
    return token, expires_at
