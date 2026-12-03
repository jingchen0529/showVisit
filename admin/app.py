"""集中管理端：冰拓打码凭据统一配置与下发。

独立 FastAPI 服务，部署在管理机上。桌面客户端启动时调
GET /client/bingtuo 拉取凭据，管理员通过 /admin/* 配置。

环境变量：
- ADMIN_USERNAME / ADMIN_PASSWORD  管理员登录账号（默认 admin / admin）
- CLIENT_TOKEN                     客户端拉取凭据的 Bearer token（默认未启用鉴权）
- ADMIN_DATA_DIR                   凭据存储目录（默认 admin/data）
"""

from __future__ import annotations

import logging
import os
import secrets
import ssl
from pathlib import Path

import certifi
import httpx
import yaml
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

logger = logging.getLogger("admin")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(title="Daolue 管理端", version="1.0.0")

# ----------------------------------------------------------------------
# 简单 token 存储（管理员登录后签发，进程内有效；重启后需重新登录）
# ----------------------------------------------------------------------

_admin_tokens: set[str] = set()


def _admin_username() -> str:
    return os.environ.get("ADMIN_USERNAME", "admin")


def _admin_password() -> str:
    return os.environ.get("ADMIN_PASSWORD", "admin")


def _client_token() -> str:
    return os.environ.get("CLIENT_TOKEN", "").strip()


def _credentials_path() -> Path:
    data_dir = Path(os.environ.get("ADMIN_DATA_DIR", Path(__file__).parent / "data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "credentials.yaml"


def _load_credentials() -> dict:
    path = _credentials_path()
    if not path.exists():
        return {"bingtuo": {"username": "", "password": ""}}
    try:
        with path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except Exception:
        return {"bingtuo": {"username": "", "password": ""}}
    bt = data.get("bingtuo") or {}

    return {"bingtuo": {"username": str(bt.get("username") or ""), "password": str(bt.get("password") or "")}}

def _load_settings() -> dict:
    """管理端可配置的系统设置（应用名称、logo 等）。"""
    path = _credentials_path().parent / "settings.yaml"
    if not path.exists():
        return {"app_name": "Daolue 管理端", "logo_url": ""}
    try:
        with path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except Exception:
        return {"app_name": "Daolue 管理端", "logo_url": ""}
    return {
        "app_name": str(data.get("app_name") or "Daolue 管理端"),
        "logo_url": str(data.get("logo_url") or ""),
    }


def _save_settings(data: dict) -> None:
    path = _credentials_path().parent / "settings.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        yaml.dump(data, f, allow_unicode=True, default_flow_style=False)


def _save_credentials(creds: dict) -> None:
    path = _credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        yaml.dump(creds, f, allow_unicode=True, default_flow_style=False)


def _mask(value: str) -> str:
    if not value:
        return ""
    return "••••••••"


def require_admin_token(authorization: str = Header(default="")) -> None:
    token = authorization.removeprefix("Bearer ").strip()
    if not token or token not in _admin_tokens:
        raise HTTPException(status_code=401, detail="未登录或 token 无效")


def require_client_token(authorization: str = Header(default="")) -> None:
    expected = _client_token()
    if not expected:
        return  # 未配置 CLIENT_TOKEN 时不启用鉴权（内网部署）
    token = authorization.removeprefix("Bearer ").strip()
    if not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="客户端 token 无效")


# ----------------------------------------------------------------------
# 请求模型
# ----------------------------------------------------------------------


class AdminLoginRequest(BaseModel):
    username: str = ""
    password: str = ""


class BingtuoCredentialsUpdate(BaseModel):
    username: str = ""
    password: str = ""
    clear_password: bool = False


# ----------------------------------------------------------------------
# 管理端接口
# ----------------------------------------------------------------------


@app.post("/admin/login")
def admin_login(payload: AdminLoginRequest) -> dict:
    if payload.username != _admin_username() or payload.password != _admin_password():
        raise HTTPException(status_code=401, detail="账号或密码错误")
    token = secrets.token_urlsafe(32)
    _admin_tokens.add(token)
    return {"token": token}


@app.get("/admin/bingtuo")
def admin_get_bingtuo(_: None = Depends(require_admin_token)) -> dict:
    creds = _load_credentials()["bingtuo"]
    return {
        "username": creds["username"],
        "has_password": bool(creds["password"]),
        "password_masked": _mask(creds["password"]),
    }


@app.put("/admin/bingtuo")
def admin_update_bingtuo(payload: BingtuoCredentialsUpdate, _: None = Depends(require_admin_token)) -> dict:
    creds = _load_credentials()
    creds["bingtuo"]["username"] = payload.username.strip()
    if payload.clear_password:
        creds["bingtuo"]["password"] = ""
    elif payload.password.strip():
        creds["bingtuo"]["password"] = payload.password
    _save_credentials(creds)
    return {"success": True}


@app.get("/client/bingtuo")
def client_get_bingtuo(_: None = Depends(require_client_token)) -> dict:
    """客户端拉取冰拓凭据（明文）。"""
    creds = _load_credentials()["bingtuo"]
    return {"username": creds["username"], "password": creds["password"]}


@app.get("/client/bingtuo/balance")
async def client_get_bingtuo_balance(_: None = Depends(require_client_token)) -> dict:
    """客户端代查冰拓剩余点数。"""
    creds = _load_credentials()["bingtuo"]
    username = creds["username"]
    password = creds["password"]
    if not username or not password:
        return {"configured": False, "points": None, "error": "管理端未配置冰拓账号"}
    try:
        ssl_context = ssl.create_default_context(cafile=certifi.where())
        async with httpx.AsyncClient(timeout=20.0, verify=ssl_context, trust_env=False) as client:
            resp = await client.post(
                "https://www.bingtop.com/ocr/check_points/",
                data={"username": username, "password": password},
            )
            resp.raise_for_status()
            body = resp.json()
    except Exception as e:  # noqa: BLE001
        return {"configured": True, "points": None, "error": f"查询失败: {e}"}
    if not isinstance(body, dict) or body.get("code") not in (0, "0"):
        msg = body.get("message") if isinstance(body, dict) else ""
        return {"configured": True, "points": None, "error": msg or "冰拓返回异常"}
    return {"configured": True, "points": (body.get("data") or {}).get("points"), "error": ""}


class SystemSettingsUpdate(BaseModel):
    app_name: str = ""
    logo_url: str = ""


@app.get("/admin/system")
def admin_get_system(_: None = Depends(require_admin_token)) -> dict:
    """系统管理：应用名称、logo、冰拓凭据（密码掩码）。"""
    settings = _load_settings()
    creds = _load_credentials()["bingtuo"]
    return {
        "app_name": settings["app_name"],
        "logo_url": settings["logo_url"],
        "bingtuo": {
            "username": creds["username"],
            "has_password": bool(creds["password"]),
        },
    }


@app.put("/admin/system")
def admin_update_system(payload: SystemSettingsUpdate, _: None = Depends(require_admin_token)) -> dict:
    settings = _load_settings()
    if payload.app_name.strip():
        settings["app_name"] = payload.app_name.strip()
    settings["logo_url"] = payload.logo_url.strip()
    _save_settings(settings)
    return {"success": True}


@app.get("/")
def admin_index():
    """系统管理页面。"""
    from fastapi.responses import HTMLResponse

    return HTMLResponse((Path(__file__).parent / "index.html").read_text(encoding="utf-8"))
