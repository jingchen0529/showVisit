"""系统设置路由：冰拓账号、主题配色等前端配置持久化。"""

from __future__ import annotations

import ssl
from pathlib import Path
from typing import Any

import certifi
import yaml
from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel, Field, ValidationError

router = APIRouter(prefix="/api/settings")


class BingtuoCredentials(BaseModel):
    """冰拓验证码平台账号密码。"""
    username: str = ""
    password: str = ""


class SettingsData(BaseModel):
    """前端可配置的系统设置。"""
    bingtuo: BingtuoCredentials = Field(default_factory=BingtuoCredentials)
    theme_color: str = "#eb4f9a"
    fruit_captcha_type: int = 1358
    # 过码模式：auto=自动过码（先本地/打码，失败人工兜底）| manual=手动过码（直接弹窗人工拖滑块）
    captcha_mode: str = "auto"


class BingtuoUpdate(BaseModel):
    """冰拓凭据的局部更新；清空密码必须显式声明。"""

    username: str | None = None
    password: str | None = None
    clear_password: bool = False


class SettingsUpdate(BaseModel):
    """系统设置局部更新。省略的字段保留当前值。"""

    bingtuo: BingtuoUpdate | None = None
    theme_color: str | None = None
    fruit_captcha_type: int | None = None
    captcha_mode: str | None = None

def _managed_mode() -> bool:
    """是否处于集中管理端下发模式（配置了 DAXI_BINGTUO_ADMIN_URL）。"""
    import os

    return bool(os.environ.get("DAXI_BINGTUO_ADMIN_URL", "").strip())


def _apply_managed_credentials() -> bool:
    """从管理端拉取冰拓凭据并写入本地设置；成功返回 True。"""
    import os

    from app.services.admin_sync import fetch_remote_credentials

    admin_url = os.environ.get("DAXI_BINGTUO_ADMIN_URL", "").strip()
    if not admin_url:
        return False
    remote = fetch_remote_credentials(
        admin_url, os.environ.get("DAXI_BINGTUO_CLIENT_TOKEN", "").strip()
    )
    if remote is None:
        return False
    settings = _load_settings()
    settings.bingtuo.username = remote.username
    settings.bingtuo.password = remote.password
    _save_settings(settings)

    # 同步写回 config.yaml 供采集引擎使用
    from app.core import paths

    cfg_path = paths.config_path()
    cfg_data: dict = {}
    if cfg_path.exists():
        with cfg_path.open("r", encoding="utf-8") as f:
            cfg_data = yaml.safe_load(f) or {}
    cfg_data.setdefault("captcha", {})
    cfg_data["captcha"]["username"] = remote.username
    cfg_data["captcha"]["password"] = remote.password
    cfg_data["captcha"]["provider"] = "bingtop"
    cfg_data["captcha"]["fruit_strategy"] = "provider_first"
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    with cfg_path.open("w", encoding="utf-8") as f:
        yaml.dump(cfg_data, f, allow_unicode=True, default_flow_style=False)
    return True


def _public_settings(settings: SettingsData) -> dict:
    """返回可安全发送给前端的设置，不构造任何密码字段。"""

    return {
        "bingtuo": {
            "username": settings.bingtuo.username,
            "has_password": bool(settings.bingtuo.password.strip()),
        },
        "managed": _managed_mode(),
        "theme_color": settings.theme_color,
        "fruit_captcha_type": settings.fruit_captcha_type,
        "captcha_mode": settings.captcha_mode,
    }


def _password_is_placeholder(password: str | None) -> bool:
    """空值及约定的前端掩码表示保留原密码。"""

    if password is None or not password.strip():
        return True
    value = password.strip()
    return value in {"••••••••", "********", "******"}


def _merge_settings(
    current: SettingsData,
    update: SettingsUpdate | SettingsData,
) -> SettingsData:
    """把局部更新合并进持久化模型，并安全处理密码占位值。"""

    merged = current.model_copy(deep=True)
    for field in ("theme_color", "fruit_captcha_type", "captcha_mode"):
        value = getattr(update, field, None)
        if value is not None:
            setattr(merged, field, value)

    bingtuo = getattr(update, "bingtuo", None)
    if bingtuo is not None:
        if bingtuo.username is not None:
            merged.bingtuo.username = bingtuo.username
        if getattr(bingtuo, "clear_password", False):
            merged.bingtuo.password = ""
        elif not _password_is_placeholder(bingtuo.password):
            merged.bingtuo.password = bingtuo.password or ""

    return merged


def _settings_path() -> Path:
    """本地设置持久化路径（用户目录）。"""
    from app.core import paths
    return paths.data_dir() / "frontend_settings.yaml"


def _load_settings() -> SettingsData:
    """从磁盘加载前端设置。"""
    path = _settings_path()
    if not path.exists():
        return SettingsData()
    try:
        with path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return SettingsData.model_validate(data)
    except Exception:
        return SettingsData()


def _save_settings(settings: SettingsData) -> None:
    """保存设置到磁盘。"""
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        yaml.dump(settings.model_dump(), f, allow_unicode=True, default_flow_style=False)


@router.get("")
def get_settings() -> dict:
    """获取当前系统设置。"""
    settings = _load_settings()
    return _public_settings(settings)


@router.post("")
def update_settings(payload: Any = Body(...)) -> dict:
    """局部更新系统设置并持久化到磁盘。"""
    try:
        req = SettingsUpdate.model_validate(payload)
    except ValidationError:
        # FastAPI 默认校验响应会附带原始 input；密码字段必须在进入
        # 框架错误序列化前由本路由截断。
        raise HTTPException(status_code=422, detail="设置格式无效") from None

    try:
        settings = _merge_settings(_load_settings(), req)
        _save_settings(settings)

        # 同步更新 config.yaml 中的冰拓配置（供后端采集引擎使用）
        from app.core import paths

        cfg_path = paths.config_path()
        if cfg_path.exists():
            with cfg_path.open("r", encoding="utf-8") as f:
                cfg_data = yaml.safe_load(f) or {}
        else:
            cfg_data = {}

        # 更新冰拓凭据到 captcha.username 和 captcha.password
        if "captcha" not in cfg_data:
            cfg_data["captcha"] = {}

        cfg_data["captcha"]["username"] = settings.bingtuo.username
        cfg_data["captcha"]["password"] = settings.bingtuo.password

        # 如果填了冰拓账号，自动切换 provider 为 bingtop
        credentials_complete = bool(
            settings.bingtuo.username.strip() and settings.bingtuo.password.strip()
        )
        if credentials_complete:
            cfg_data["captcha"]["provider"] = "bingtop"
            # 自动模式首题直接交给冰拓；冰拓未返回有效距离时再走免费的
            # 本地算法兜底，避免直接中止或再次调用付费接口。
            cfg_data["captcha"]["fruit_strategy"] = "provider_first"
            cfg_data["captcha"]["fruit_max_rounds"] = 3
        elif str(cfg_data["captcha"].get("provider") or "").lower() in {
            "bingtop",
            "冰拓",
            "bing",
        }:
            # 合并后的凭据不完整时停止选择冰拓，避免残缺持久态或局部
            # 更新留下无效的付费 provider；其他 provider 配置不动。
            cfg_data["captcha"]["provider"] = "local_slider"
            cfg_data["captcha"]["fruit_strategy"] = "local_only"

        # 同步水果滑块类型
        cfg_data["captcha"]["fruit_captcha_type"] = settings.fruit_captcha_type

        # 过码模式：manual=手动过码（关闭自动，直接人工拖滑块）；auto=自动过码
        cfg_data["captcha"]["auto"] = settings.captcha_mode != "manual"

        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        with cfg_path.open("w", encoding="utf-8") as f:
            yaml.dump(cfg_data, f, allow_unicode=True, default_flow_style=False)

        return {"success": True, "settings": _public_settings(settings)}
    except Exception:
        # 不把可能含凭据或配置片段的底层异常复制到 HTTP 响应。
        raise HTTPException(status_code=500, detail="保存设置失败") from None


@router.get("/bingtuo")
def get_bingtuo_credentials() -> dict:
    """单独获取冰拓账号配置，不返回密码或密码掩码字段。"""
    settings = _load_settings()
    return _public_settings(settings)["bingtuo"]


@router.get("/bingtuo/password")
def get_bingtuo_password() -> dict:
    """获取当前已保存的冰拓密码（供桌面客户端回显及密码显隐）。"""
    settings = _load_settings()
    return {"password": settings.bingtuo.password}



@router.get("/bingtuo/balance")
async def get_bingtuo_balance() -> dict:
    """查询冰拓剩余打码点数。

    调冰拓官方接口 POST /ocr/check_points/（username+password → data.points）。
    未配置账号时返回 configured=False，供前端提示先填账号。
    """
    import httpx

    settings = _load_settings()
    username = settings.bingtuo.username
    password = settings.bingtuo.password
    if not username.strip() or not password.strip():
        return {"configured": False, "points": None, "error": "未配置冰拓账号"}

    try:
        # 桌面应用可能继承指向不存在文件的代理/CA 环境变量。固定使用随应用
        # 打包的 certifi 证书，避免 PyInstaller 环境中出现 FileNotFoundError。
        ssl_context = ssl.create_default_context(cafile=certifi.where())
        async with httpx.AsyncClient(
            timeout=20.0,
            verify=ssl_context,
            trust_env=False,
        ) as client:
            resp = await client.post(
                "https://www.bingtop.com/ocr/check_points/",
                data={"username": username, "password": password},
            )
            resp.raise_for_status()
            body = resp.json()
    except Exception as e:  # noqa: BLE001
        return {"configured": True, "points": None, "error": f"查询失败: {e}"}

    if not isinstance(body, dict) or body.get("code") not in (0, "0"):
        msg = (body or {}).get("message") if isinstance(body, dict) else ""
        return {"configured": True, "points": None, "error": msg or "冰拓返回异常"}

    data = body.get("data") or {}
    return {"configured": True, "points": data.get("points"), "error": ""}


@router.post("/bingtuo/sync")
def sync_bingtuo_from_admin() -> dict:
    """手动从集中管理端拉取冰拓凭据并同步到本机。"""
    if not _managed_mode():
        raise HTTPException(status_code=400, detail="未配置管理端地址（DAXI_BINGTUO_ADMIN_URL）")
    try:
        ok = _apply_managed_credentials()
    except Exception:
        raise HTTPException(status_code=500, detail="同步失败") from None
    if not ok:
        raise HTTPException(status_code=502, detail="从管理端拉取冰拓凭据失败")
    settings = _load_settings()
    return {"success": True, "settings": _public_settings(settings)}
