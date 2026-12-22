"""桌面端强联网密钥授权客户端。

安全策略：
- 本地仅持久化 server_url、license_key（掩码/明文供自动重验）与 device_fingerprint，
  绝不持久化长期离线通行证；
- 每次启动或会话令牌临近过期时必须在线向中央服务校验；
- 断网、密钥被停用/吊销/过期或设备指纹不匹配时立即锁定客户端功能。
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from app import __version__
from app.core import paths
from app.core.config import load_config
from app.core.device import DeviceIdentity, get_device_identity


class LicenseLockedError(RuntimeError):
    """桌面端未通过强联网密钥校验。"""


def _state_path() -> Path:
    return paths.data_dir() / "license_state.json"


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class LicenseClient:
    def __init__(self, *, http_client: httpx.Client | None = None) -> None:
        self._lock = threading.RLock()
        self._http_client = http_client
        self._access_token: str | None = None
        self._token_expires_at: datetime | None = None
        self._license_info: dict[str, Any] | None = None
        self._last_error: str = ""
        self._verified_at: str | None = None

    def _load_persisted(self) -> dict[str, Any]:
        p = _state_path()
        if not p.exists():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _save_persisted(self, data: dict[str, Any]) -> None:
        p = _state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def effective_server_url(self) -> str:
        cfg = load_config()
        if cfg.cloud.server_url.strip():
            return cfg.cloud.server_url.strip().rstrip("/")
        persisted = self._load_persisted()
        return str(persisted.get("server_url") or "").strip().rstrip("/")

    def is_cloud_enabled(self) -> bool:
        return bool(self.effective_server_url())

    def is_license_required(self) -> bool:
        cfg = load_config()
        if cfg.cloud.license_required:
            return True
        persisted = self._load_persisted()
        return bool(str(persisted.get("server_url") or "").strip())

    def _timeout(self) -> float:
        try:
            return float(load_config().cloud.timeout_seconds)
        except Exception:
            return 20.0

    def _post(self, server_url: str, path: str, payload: dict[str, Any]) -> httpx.Response:
        url = f"{server_url.rstrip('/')}{path}"
        if self._http_client is not None:
            return self._http_client.post(url, json=payload, timeout=self._timeout())
        with httpx.Client(timeout=self._timeout()) as client:
            return client.post(url, json=payload)

    def _extract_error(self, resp: httpx.Response) -> str:
        try:
            data = resp.json()
            if isinstance(data, dict):
                return str(data.get("detail") or data.get("message") or f"HTTP {resp.status_code}")
        except Exception:
            pass
        return f"中央服务端校验失败 (HTTP {resp.status_code})"

    def _has_fresh_token(self) -> bool:
        if not self._access_token or self._token_expires_at is None:
            return False
        # 提前 2 分钟刷新，确保长采集任务不断链
        return datetime.now(UTC) + timedelta(minutes=2) < self._token_expires_at

    def invalidate_session(self, reason: str = "") -> None:
        with self._lock:
            self._access_token = None
            self._token_expires_at = None
            if reason:
                self._last_error = reason

    def activate(
        self,
        *,
        server_url: str,
        license_key: str,
        device: DeviceIdentity | None = None,
    ) -> dict[str, Any]:
        target_url = server_url.strip().rstrip("/")
        raw_key = license_key.strip()
        if not target_url:
            raise LicenseLockedError("请填写中央服务器地址")
        if not raw_key:
            raise LicenseLockedError("请输入授权密钥")

        dev = device or get_device_identity()
        try:
            resp = self._post(
                target_url,
                "/api/client/license/activate",
                {
                    "license_key": raw_key,
                    "device_fingerprint": dev.device_fingerprint,
                    "device_name": dev.device_name,
                    "device_os": dev.device_os,
                    "app_version": __version__,
                },
            )
        except httpx.HTTPError as exc:
            self.invalidate_session(f"无法连接中央授权服务器: {exc}")
            raise LicenseLockedError(f"无法连接中央授权服务器（需强联网验证）: {exc}") from exc

        if resp.status_code != 200:
            msg = self._extract_error(resp)
            self.invalidate_session(msg)
            raise LicenseLockedError(msg)

        body = resp.json()
        with self._lock:
            self._access_token = str(body["access_token"])
            self._token_expires_at = _parse_iso_utc(body.get("token_expires_at"))
            self._license_info = body.get("license") or {}
            self._last_error = ""
            self._verified_at = datetime.now(UTC).isoformat()
            self._save_persisted(
                {
                    "server_url": target_url,
                    "license_key": raw_key,
                    "key_mask": self._license_info.get("keyMask", ""),
                    "device_fingerprint": dev.device_fingerprint,
                    "device_name": dev.device_name,
                }
            )
        return self.status(auto_verify=False)

    def verify(self, *, force: bool = False) -> dict[str, Any]:
        with self._lock:
            if not force and self._has_fresh_token():
                return self.status(auto_verify=False)

            persisted = self._load_persisted()
            server_url = self.effective_server_url()
            raw_key = str(persisted.get("license_key") or "").strip()
            if not server_url or not raw_key:
                self.invalidate_session("尚未输入授权密钥激活本机")
                return self.status(auto_verify=False)

            dev = get_device_identity()
            try:
                resp = self._post(
                    server_url,
                    "/api/client/license/verify",
                    {
                        "license_key": raw_key,
                        "device_fingerprint": dev.device_fingerprint,
                        "app_version": __version__,
                    },
                )
            except httpx.HTTPError as exc:
                self.invalidate_session(f"无法连接中央授权服务器（需强联网验证）: {exc}")
                return self.status(auto_verify=False)

            if resp.status_code != 200:
                self.invalidate_session(self._extract_error(resp))
                return self.status(auto_verify=False)

            body = resp.json()
            self._access_token = str(body["access_token"])
            self._token_expires_at = _parse_iso_utc(body.get("token_expires_at"))
            self._license_info = body.get("license") or {}
            self._last_error = ""
            self._verified_at = datetime.now(UTC).isoformat()
            return self.status(auto_verify=False)

    def ensure_access_token(self, *, force_refresh: bool = False) -> tuple[str, str, str]:
        """返回 (server_url, access_token, device_fingerprint)；未通过校验直接抛 LicenseLockedError。"""
        with self._lock:
            if force_refresh or not self._has_fresh_token():
                self.verify(force=force_refresh)
            if not self._access_token:
                raise LicenseLockedError(self._last_error or "桌面端尚未通过在线授权校验")
            server_url = self.effective_server_url()
            if not server_url:
                raise LicenseLockedError("未配置中央服务器地址")
            dev = get_device_identity()
            return server_url, self._access_token, dev.device_fingerprint

    def is_unlocked(self) -> bool:
        if not self.is_license_required():
            return True
        with self._lock:
            if self._has_fresh_token():
                return True
            persisted = self._load_persisted()
            if persisted.get("license_key") and self.effective_server_url():
                self.verify(force=False)
                return self._has_fresh_token()
            return False

    def status(self, *, auto_verify: bool = True) -> dict[str, Any]:
        with self._lock:
            required = self.is_license_required()
            cloud_enabled = self.is_cloud_enabled()
            persisted = self._load_persisted()
            if (
                auto_verify
                and required
                and not self._has_fresh_token()
                and persisted.get("license_key")
                and self.effective_server_url()
            ):
                self.verify(force=False)

            dev = get_device_identity()
            unlocked = (not required) or self._has_fresh_token()
            return {
                "required": required,
                "cloud_enabled": cloud_enabled,
                "unlocked": unlocked,
                "server_url": self.effective_server_url(),
                "has_saved_key": bool(persisted.get("license_key")),
                "key_mask": (
                    (self._license_info or {}).get("keyMask")
                    or persisted.get("key_mask")
                    or ""
                ),
                "device": dev.as_dict(),
                "license": self._license_info,
                "verified_at": self._verified_at,
                "last_error": self._last_error,
            }


_license_client: LicenseClient | None = None


def get_license_client() -> LicenseClient:
    global _license_client
    if _license_client is None:
        _license_client = LicenseClient()
    return _license_client


def set_license_client(client: LicenseClient | None) -> None:
    global _license_client
    _license_client = client
