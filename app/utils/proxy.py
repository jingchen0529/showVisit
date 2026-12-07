"""代理 URL 规范化、凭据脱敏与 Playwright / httpx 适配。"""

from __future__ import annotations

from urllib.parse import quote, unquote, urlsplit

_ALLOWED_SCHEMES = frozenset({"http", "https", "socks5", "socks5h", "socks4"})


def normalize_proxy_parts(
    server: str,
    *,
    username: str = "",
    password: str = "",
) -> tuple[str, str, str]:
    """解析代理服务器与可选认证信息。

    - 若调用方在 ``server`` 里内联写了 ``user:pass@``，自动拆出来并与显式
      ``username`` / ``password`` 合并（显式值优先），避免密码留在展示地址中。
    - 校验协议白名单与主机名，返回 ``(clean_server, username, password)``。
    """
    raw = str(server or "").strip()
    if not raw:
        return "", str(username or "").strip(), str(password or "")

    candidate = raw if "://" in raw else f"http://{raw}"
    parsed = urlsplit(candidate)
    scheme = (parsed.scheme or "").lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise ValueError(
            "代理协议仅支持 http、https、socks5 或 socks4（例如 http://127.0.0.1:7890）"
        )
    if not parsed.hostname:
        raise ValueError("代理地址缺少主机名（例如 http://127.0.0.1:7890）")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("代理端口无效，请填写 1–65535 的整数") from exc

    host = parsed.hostname
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    host_port = f"{host}:{port}" if port is not None else host
    clean_server = f"{scheme}://{host_port}"

    embedded_user = unquote(parsed.username) if parsed.username is not None else ""
    embedded_pass = unquote(parsed.password) if parsed.password is not None else ""
    final_user = str(username or "").strip() or embedded_user
    final_pass = str(password or "") if str(password or "") != "" else embedded_pass
    return clean_server, final_user, final_pass


def build_proxy_url(
    server: str,
    *,
    username: str = "",
    password: str = "",
) -> str:
    """拼装供 httpx / 配置持久化的完整代理 URL（含凭据转义）。"""
    clean_server, final_user, final_pass = normalize_proxy_parts(
        server,
        username=username,
        password=password,
    )
    if not clean_server:
        return ""
    if not final_user:
        return clean_server
    parsed = urlsplit(clean_server)
    auth = quote(final_user, safe="")
    if final_pass:
        auth = f"{auth}:{quote(final_pass, safe='')}"
    return f"{parsed.scheme}://{auth}@{parsed.netloc}"


def parse_playwright_proxy(proxy_url: str) -> dict[str, str] | None:
    """将代理 URL 拆成 Playwright Chromium 要求的 ``{server, username, password}``。

    Chromium 命令行不支持在 ``--proxy-server`` 中内联 ``user:pass@``，
    必须把认证字段拆到独立键。
    """
    raw = str(proxy_url or "").strip()
    if not raw:
        return None
    clean_server, username, password = normalize_proxy_parts(raw)
    if not clean_server:
        return None
    result: dict[str, str] = {"server": clean_server}
    if username:
        result["username"] = username
    if password:
        result["password"] = password
    return result


def redact_proxy_url(proxy_url: str) -> str:
    """脱敏代理 URL 中的密码，用于日志和错误提示。"""
    raw = str(proxy_url or "").strip()
    if not raw:
        return ""
    try:
        clean_server, username, password = normalize_proxy_parts(raw)
    except ValueError:
        return "<invalid-proxy>"
    if not username:
        return clean_server
    parsed = urlsplit(clean_server)
    auth = f"{username}:***" if password else username
    return f"{parsed.scheme}://{auth}@{parsed.netloc}"
