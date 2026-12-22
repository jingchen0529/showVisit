"""桌面端访问中央云端服务的统一 HTTP 客户端（自动附加强联网密钥令牌与硬件指纹）。"""

from __future__ import annotations

from typing import Any

import httpx

from app.core.config import load_config
from app.services.license_client import LicenseLockedError, get_license_client


class RemoteCloudError(RuntimeError):
    """中央服务端业务或通信异常。"""

    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class RemoteCloudClient:
    def _timeout(self) -> float:
        try:
            return float(load_config().cloud.timeout_seconds)
        except Exception:
            return 30.0

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | list[tuple[str, Any]] | None = None,
        json_body: Any = None,
    ) -> httpx.Response:
        lic = get_license_client()
        server_url, token, fp = lic.ensure_access_token(force_refresh=False)
        resp = self._send(
            server_url, method, path, token=token, fp=fp, params=params, json_body=json_body
        )
        if resp.status_code == 401:
            # 短期令牌过期：立即在线续签并重试一次
            server_url, token, fp = lic.ensure_access_token(force_refresh=True)
            resp = self._send(
                server_url,
                method,
                path,
                token=token,
                fp=fp,
                params=params,
                json_body=json_body,
            )

        if resp.status_code == 403:
            detail = self._detail(resp)
            lic.invalidate_session(detail)
            raise LicenseLockedError(detail)
        if resp.status_code == 401:
            detail = self._detail(resp)
            lic.invalidate_session(detail)
            raise LicenseLockedError(detail)
        if resp.status_code >= 400:
            raise RemoteCloudError(self._detail(resp), status_code=resp.status_code)
        return resp

    def request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | list[tuple[str, Any]] | None = None,
        json_body: Any = None,
    ) -> Any:
        resp = self.request(method, path, params=params, json_body=json_body)
        return resp.json()

    def _send(
        self,
        server_url: str,
        method: str,
        path: str,
        *,
        token: str,
        fp: str,
        params: Any,
        json_body: Any,
    ) -> httpx.Response:
        url = f"{server_url.rstrip('/')}{path}"
        headers = {
            "Authorization": f"Bearer {token}",
            "X-Device-Fingerprint": fp,
        }
        lic = get_license_client()
        injected = getattr(lic, "_http_client", None)
        try:
            if injected is not None:
                return injected.request(
                    method,
                    url,
                    headers=headers,
                    params=params,
                    json=json_body,
                    timeout=self._timeout(),
                )
            with httpx.Client(timeout=self._timeout()) as client:
                return client.request(
                    method,
                    url,
                    headers=headers,
                    params=params,
                    json=json_body,
                )
        except httpx.HTTPError as exc:
            raise RemoteCloudError(f"连接中央云端服务失败: {exc}", status_code=502) from exc

    @staticmethod
    def _detail(resp: httpx.Response) -> str:
        try:
            data = resp.json()
            if isinstance(data, dict):
                return str(data.get("detail") or data.get("message") or f"HTTP {resp.status_code}")
        except Exception:
            pass
        return f"中央服务端返回错误 (HTTP {resp.status_code})"


_remote_client = RemoteCloudClient()


def get_remote_client() -> RemoteCloudClient:
    return _remote_client
