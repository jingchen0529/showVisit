"""系统设置路由：冰拓账号、主题配色等前端配置持久化。"""

from __future__ import annotations

import ssl
import time
from pathlib import Path
from typing import Any

import certifi
import yaml
from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel, Field, ValidationError

from app.utils.proxy import build_proxy_url, normalize_proxy_parts

router = APIRouter(prefix="/api/settings")


class BingtuoCredentials(BaseModel):
    """冰拓验证码平台账号密码。"""
    username: str = ""
    password: str = ""


class ProxySettings(BaseModel):
    """可选的网络代理出口配置（HTTP/HTTPS/SOCKS5）。"""

    enabled: bool = False
    server: str = ""
    username: str = ""
    password: str = ""


class SettingsData(BaseModel):
    """前端可配置的系统设置。"""
    bingtuo: BingtuoCredentials = Field(default_factory=BingtuoCredentials)
    theme_color: str = "#eb4f9a"
    fruit_captcha_type: int = 1358
    # 过码模式：auto=自动过码（先本地/打码，失败人工兜底）| manual=手动过码（直接弹窗人工拖滑块）
    captcha_mode: str = "auto"
    # 网络代理出口（未配置时保持 None，避免影响已有配置结构）
    proxy: ProxySettings | None = None


class BingtuoUpdate(BaseModel):
    """冰拓凭据的局部更新；清空密码必须显式声明。"""

    username: str | None = None
    password: str | None = None
    clear_password: bool = False


class ProxyUpdate(BaseModel):
    """网络代理配置的局部更新；清空密码必须显式声明。"""

    enabled: bool | None = None
    server: str | None = None
    username: str | None = None
    password: str | None = None
    clear_password: bool = False


class SettingsUpdate(BaseModel):
    """系统设置局部更新。省略的字段保留当前值。"""

    bingtuo: BingtuoUpdate | None = None
    theme_color: str | None = None
    fruit_captcha_type: int | None = None
    captcha_mode: str | None = None
    proxy: ProxyUpdate | None = None


def _public_settings(settings: SettingsData) -> dict:
    """返回可安全发送给前端的设置，不构造任何密码字段。"""
    proxy = settings.proxy or ProxySettings()
    return {
        "bingtuo": {
            "username": settings.bingtuo.username,
            "has_password": bool(settings.bingtuo.password.strip()),
        },
        "theme_color": settings.theme_color,
        "fruit_captcha_type": settings.fruit_captcha_type,
        "captcha_mode": settings.captcha_mode,
        "proxy": {
            "enabled": bool(proxy.enabled),
            "server": proxy.server,
            "username": proxy.username,
            "has_password": bool(proxy.password.strip()),
        },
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

    proxy_update = getattr(update, "proxy", None)
    if proxy_update is not None:
        current_proxy = (
            merged.proxy.model_copy(deep=True)
            if merged.proxy is not None
            else ProxySettings()
        )
        if proxy_update.enabled is not None:
            current_proxy.enabled = bool(proxy_update.enabled)
        if proxy_update.username is not None:
            current_proxy.username = proxy_update.username.strip()
        if getattr(proxy_update, "clear_password", False):
            current_proxy.password = ""
        elif not _password_is_placeholder(proxy_update.password):
            current_proxy.password = proxy_update.password or ""
        if proxy_update.server is not None:
            raw_server = proxy_update.server.strip()
            if raw_server:
                clean_server, norm_user, norm_pass = normalize_proxy_parts(
                    raw_server,
                    username=current_proxy.username,
                    password=current_proxy.password,
                )
                current_proxy.server = clean_server
                current_proxy.username = norm_user
                current_proxy.password = norm_pass
            else:
                current_proxy.server = ""
        merged.proxy = current_proxy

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
        yaml.dump(
            settings.model_dump(exclude_none=True),
            f,
            allow_unicode=True,
            default_flow_style=False,
        )


def _sync_remote_config_for_read() -> None:
    """读取桌面设置前刷新已激活设备的中央打码配置。"""

    try:
        from app.services.remote_config import sync_remote_captcha_config

        sync_remote_captcha_config()
    except Exception:
        # 设置页仍可查看上一次本地缓存，采集开始前会再次严格同步。
        pass


def _captcha_is_cloud_managed() -> bool:
    """判断大麦打码配置是否已经切换为中央后台托管。"""

    from app.services.license_client import get_license_client

    return get_license_client().is_cloud_enabled()


@router.get("")
def get_settings() -> dict:
    """获取当前系统设置。"""
    _sync_remote_config_for_read()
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

    cloud_managed = _captcha_is_cloud_managed()
    if cloud_managed and any(
        field in payload for field in ("bingtuo", "fruit_captcha_type", "captcha_mode")
    ):
        raise HTTPException(
            status_code=409,
            detail="大麦打码配置由中央后台托管，请在后台配置并下发",
        )
    if cloud_managed:
        _sync_remote_config_for_read()

    try:
        settings = _merge_settings(_load_settings(), req)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    try:
        _save_settings(settings)

        # 同步更新 config.yaml 中的冰拓配置（供后端采集引擎使用）
        from app.core import paths

        cfg_path = paths.config_path()
        if cfg_path.exists():
            with cfg_path.open("r", encoding="utf-8") as f:
                cfg_data = yaml.safe_load(f) or {}
        else:
            cfg_data = {}

        if not cloud_managed:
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

        # 仅当用户配置了代理设置时同步 browser.proxy，避免无关设置改动污染原有 browser 字段。
        if settings.proxy is not None:
            if "browser" not in cfg_data or not isinstance(cfg_data["browser"], dict):
                cfg_data["browser"] = {}
            if settings.proxy.enabled and settings.proxy.server.strip():
                cfg_data["browser"]["proxy"] = build_proxy_url(
                    settings.proxy.server,
                    username=settings.proxy.username,
                    password=settings.proxy.password,
                )
            else:
                cfg_data["browser"]["proxy"] = ""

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
    _sync_remote_config_for_read()
    settings = _load_settings()
    return _public_settings(settings)["bingtuo"]


@router.get("/bingtuo/password")
def get_bingtuo_password() -> dict:
    """获取当前已保存的冰拓密码（供桌面客户端回显及密码显隐）。"""
    _sync_remote_config_for_read()
    settings = _load_settings()
    return {"password": settings.bingtuo.password}



@router.get("/bingtuo/balance")
async def get_bingtuo_balance() -> dict:
    """查询冰拓剩余打码点数。

    调冰拓官方接口 POST /ocr/check_points/（username+password → data.points）。
    未配置账号时返回 configured=False，供前端提示先填账号。
    """
    import httpx

    _sync_remote_config_for_read()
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


@router.post("/proxy/test")
async def test_proxy_connectivity(payload: Any = Body(default=None)) -> dict:
    """测试当前或待保存的网络代理是否能连通大麦站点。"""
    import httpx

    try:
        proxy_req = (
            ProxyUpdate.model_validate(payload) if payload is not None else ProxyUpdate()
        )
    except ValidationError:
        raise HTTPException(status_code=422, detail="代理配置格式无效") from None

    current = _load_settings()
    try:
        merged = _merge_settings(current, SettingsUpdate(proxy=proxy_req))
    except ValueError as exc:
        return {
            "ok": False,
            "latency_ms": None,
            "status_code": None,
            "message": str(exc),
        }

    proxy_cfg = merged.proxy or ProxySettings()
    if not proxy_cfg.server.strip():
        return {
            "ok": False,
            "latency_ms": None,
            "status_code": None,
            "message": "请先填写代理服务器地址（如 http://127.0.0.1:7890 或 socks5://127.0.0.1:1080）",
        }

    try:
        proxy_url = build_proxy_url(
            proxy_cfg.server,
            username=proxy_cfg.username,
            password=proxy_cfg.password,
        )
    except ValueError as exc:
        return {
            "ok": False,
            "latency_ms": None,
            "status_code": None,
            "message": str(exc),
        }

    started = time.monotonic()
    try:
        ssl_context = ssl.create_default_context(cafile=certifi.where())
        async with httpx.AsyncClient(
            proxy=proxy_url,
            timeout=10.0,
            verify=ssl_context,
            trust_env=False,
            follow_redirects=False,
        ) as client:
            resp = await client.get(
                "https://www.damai.cn/",
                headers={
                    "user-agent": (
                        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/126.0.0.0 Safari/537.36"
                    )
                },
            )
        latency_ms = int((time.monotonic() - started) * 1000)
        status = int(resp.status_code)
        if status == 407:
            return {
                "ok": False,
                "latency_ms": latency_ms,
                "status_code": status,
                "message": "代理鉴权失败（HTTP 407），请核对代理用户名与密码",
            }
        ok = status < 500
        return {
            "ok": ok,
            "latency_ms": latency_ms,
            "status_code": status,
            "message": (
                f"代理连通正常（耗时 {latency_ms} ms，状态码 {status}）"
                if ok
                else f"目标站点返回异常状态码 {status}（耗时 {latency_ms} ms）"
            ),
        }
    except ImportError:
        return {
            "ok": False,
            "latency_ms": None,
            "status_code": None,
            "message": "当前运行环境缺少 SOCKS 代理依赖（socksio），请使用 HTTP 代理或升级客户端",
        }
    except httpx.ProxyError:
        latency_ms = int((time.monotonic() - started) * 1000)
        return {
            "ok": False,
            "latency_ms": latency_ms,
            "status_code": None,
            "message": "代理服务器拒绝连接或认证失败，请检查地址、端口及账号密码",
        }
    except httpx.TimeoutException:
        latency_ms = int((time.monotonic() - started) * 1000)
        return {
            "ok": False,
            "latency_ms": latency_ms,
            "status_code": None,
            "message": f"代理连接超时（{latency_ms} ms），请确认代理服务可用",
        }
    except Exception:  # noqa: BLE001 - 不向响应透传可能包含代理凭据的底层异常文本
        latency_ms = int((time.monotonic() - started) * 1000)
        return {
            "ok": False,
            "latency_ms": latency_ms,
            "status_code": None,
            "message": "代理连接失败，请检查代理地址、协议类型或本地防火墙设置",
        }
