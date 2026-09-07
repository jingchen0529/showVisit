"""跨采集器共享的稳定项目身份规则。"""

from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import urljoin, urlparse

from app.utils.text import clean_text
from app.utils.timeparse import parse_chinese_datetime

_EXPLICIT_YEAR_RE = re.compile(r"(?<!\d)\d{4}(?!\d)")


def has_explicit_year(raw_time: str | None) -> bool:
    return bool(_EXPLICIT_YEAR_RE.search(clean_text(raw_time)))


def canonical_identity_time(raw_time: str | None) -> str:
    """显式年份按日期规范化；缺少年份时保留稳定原文。"""
    text = clean_text(raw_time)
    if not text or not has_explicit_year(text):
        return text
    parsed = parse_chinese_datetime(text)
    return parsed.isoformat(timespec="seconds") if parsed is not None else text


def canonical_identity_url(source: str, raw_url: str | None) -> str:
    """将平台相对链接规范为与 DOM 回退一致的绝对身份 URL。"""
    url = clean_text(raw_url)
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return url

    platform = clean_text(source).lower()
    if platform == "damai":
        return urljoin("https://detail.damai.cn/", url)
    if platform == "maoyan":
        if url.startswith(("#", "?")):
            return f"https://show.maoyan.com/qqw{url}"
        return urljoin("https://show.maoyan.com/", url)
    return url


def stable_fallback_source_id(
    *,
    source: str,
    url: str = "",
    title: str = "",
    venue: str = "",
    start_time: str = "",
    end_time: str = "",
) -> str:
    """由平台与展示字段生成完整 SHA-256 fallback source ID。"""
    canonical = [
        clean_text(source),
        canonical_identity_url(source, url),
        clean_text(title),
        clean_text(venue),
        canonical_identity_time(start_time),
        canonical_identity_time(end_time),
    ]
    payload = json.dumps(canonical, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f"unknown-{digest}"
