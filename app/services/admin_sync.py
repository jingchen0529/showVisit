"""从集中管理端拉取冰拓打码凭据。

客户端（桌面端）启动时调用 fetch_remote_credentials()，从管理端
GET /client/bingtuo 拉取明文凭据。网络异常时返回 None，由调用方回退本机配置。
"""

from __future__ import annotations

import logging
import ssl
from dataclasses import dataclass

import certifi
import httpx

logger = logging.getLogger(__name__)


@dataclass
class RemoteBingtuoCredentials:
    username: str
    password: str


def fetch_remote_credentials(admin_url: str, client_token: str = "", timeout: float = 10.0) -> RemoteBingtuoCredentials | None:
    """从管理端拉取冰拓凭据；失败返回 None（调用方回退本机配置）。"""
    base = (admin_url or "").strip().rstrip("/")
    if not base:
        return None
    headers = {}
    if client_token:
        headers["Authorization"] = f"Bearer {client_token}"
    try:
        ssl_context = ssl.create_default_context(cafile=certifi.where())
        with httpx.Client(timeout=timeout, verify=ssl_context, trust_env=False) as client:
            resp = client.get(f"{base}/client/bingtuo", headers=headers)
            resp.raise_for_status()
            body = resp.json()
    except Exception as e:  # noqa: BLE001
        logger.warning("从管理端拉取冰拓凭据失败: %s", e)
        return None

    if not isinstance(body, dict):
        logger.warning("管理端返回格式异常，忽略")
        return None
    username = str(body.get("username") or "")
    password = str(body.get("password") or "")
    if not username or not password:
        logger.warning("管理端未配置完整冰拓凭据，忽略")
        return None
    return RemoteBingtuoCredentials(username=username, password=password)
