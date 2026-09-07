"""文本清洗工具。"""

from __future__ import annotations

import html
import re


_WS_RE = re.compile(r"\s+")


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    return _WS_RE.sub(" ", value).strip()


def html_to_text(raw: str | None) -> str:
    """演出介绍 HTML → 纯文本，保留段落换行。

    与 clean_text 的区别：这里必须保留 \\n，介绍正文的分段是有意义的。
    实体（&nbsp; &middot; &ldquo;）一并还原，否则入库全是转义串。
    """
    if not raw:
        return ""
    s = re.sub(r"<(?:script|style)[^>]*>.*?</(?:script|style)>", "", str(raw), flags=re.I | re.S)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</(?:p|div|li|h\d|tr|section)>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = s.replace("\xa0", " ").replace(" ", " ").replace("　", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def split_artists(raw: str | None) -> list[str]:
    """把「周杰伦/林俊杰」「A、B、C」等拆成列表。"""
    if not raw:
        return []
    text = clean_text(raw)
    parts = re.split(r"[/|、,，&＋+]+", text)
    return [p.strip() for p in parts if p.strip()]


def clean_poster_url(value: str | None) -> str:
    """清洗海报 URL。

    大麦 API 的 verticalPic 常是「双拼」脏数据，形如
    `https://img.alicdn.com/bao/uploaded/https://img.alicdn.com/imgextra/...jpg`
    —— 前缀又接了一个完整 URL。取最后一个 http(s) 段即真实地址。
    """
    if not value:
        return ""
    s = str(value).strip()
    if not s:
        return ""
    # 找最后一个 http:// 或 https:// 的位置，从那里截断
    idx = max(s.rfind("http://"), s.rfind("https://"))
    if idx > 0:
        s = s[idx:]
    # 协议相对地址补 https:
    if s.startswith("//"):
        s = "https:" + s
    return s
