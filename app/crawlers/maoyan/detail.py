"""猫眼详情接口对接（mysh/odea/project/detail）。

与列表接口同一 WAF 约束：必须从 show.maoyan.com 页面上下文发起 GET。
实测必需参数为 detailType=1，缺失时网关统一返回
{"code": 500, "message": "前方拥堵 请稍后重试"}；buyInstructionType /
supportNewPromotion / optimus / uuid / lng / lat 均可省略。
"""

from __future__ import annotations

from typing import Any

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from app.utils.text import clean_text, html_to_text

_MAOYAN_DETAIL_API_PATH = "/mysh/odea/project/detail"
# 状态文案进 normalize 的 _STATUS_MAP（中文关键词）。
_MAOYAN_DETAIL_FETCH_JS = """
async (url) => {
    const resp = await fetch(url, { credentials: "include" });
    return { status: resp.status, text: await resp.text() };
}
"""


def build_detail_url(base_url: str | None, project_id: str | int, city_id: int) -> str:
    base = (base_url or "https://show.maoyan.com").rstrip("/")
    return (
        f"{base}{_MAOYAN_DETAIL_API_PATH}"
        f"?projectId={project_id}"
        "&detailType=1&clientPlatform=3&sellChannel=13"
        f"&cityId={city_id}"
        "&yodaReady=h5&csecplatform=4&csecversion=4.3.0"
    )


async def fetch_maoyan_detail(page: Page, url: str) -> dict[str, Any]:
    """页面上下文 GET 详情接口；返回 {status, text}，异常形状抛 PlaywrightError。"""
    raw = await page.evaluate(_MAOYAN_DETAIL_FETCH_JS, url)
    if not isinstance(raw, dict) or raw.get("status") is None or raw.get("text") is None:
        raise PlaywrightError(f"maoyan detail fetch returned {raw!r}")
    return {"status": int(raw["status"]), "text": str(raw["text"])}


def parse_maoyan_detail(payload: dict[str, Any]) -> dict[str, Any]:
    """详情 data → 补全键集合；只保留有值键，交由爬虫写回 RawShowItem。"""
    if not isinstance(payload, dict):
        return {}

    base = payload.get("baseProjectVO") or {}
    shop = payload.get("shopVO") or {}
    price = payload.get("priceVO") or {}
    particulars = payload.get("projectParticularsVO") or {}
    content = payload.get("contentVO") or {}
    button = base.get("buttonContext") or {}

    if not isinstance(base, dict) or not base.get("performanceId"):
        return {"detail_complete": False}

    detail: dict[str, Any] = {"detail_complete": True}

    status_text = map_maoyan_sale_status(base)
    if status_text:
        detail["status_raw"] = status_text
    sale_status = base.get("saleStatus")
    if isinstance(sale_status, int):
        detail["sale_status"] = sale_status
    if isinstance(button, dict) and clean_text(str(button.get("message") or "")):
        detail["button_message"] = clean_text(str(button["message"]))

    sell_prices = price.get("sellPriceList")
    if isinstance(sell_prices, list) and sell_prices:
        try:
            values = [float(v) for v in sell_prices if isinstance(v, (int, float, str)) and str(v).strip()]
        except (TypeError, ValueError):
            values = []
        if values:
            detail["price_min"] = min(values)
            detail["price_max"] = max(values)
            detail["price_raw"] = (
                f"{detail['price_min']:g}-{detail['price_max']:g}"
                if detail["price_max"] > detail["price_min"]
                else f"{detail['price_min']:g}"
            )

    lat = _to_float(shop.get("lat"))
    lng = _to_float(shop.get("lng"))
    if lat is not None:
        detail["lat"] = lat
    if lng is not None:
        detail["lng"] = lng
    address = clean_text(str(shop.get("address") or ""))
    if address:
        detail["address"] = address

    description = html_to_text(str(particulars.get("detail") or ""))
    if description:
        detail["description"] = description[:8000]

    celebrities = content.get("celebrityList")
    if isinstance(celebrities, list):
        names = [
            clean_text(str(item.get("celebrityName") or ""))
            for item in celebrities
            if isinstance(item, dict)
        ]
        names = [name for name in names if name]
        if names:
            detail["celebrities"] = names

    return {key: value for key, value in detail.items() if value is not None}


def map_maoyan_sale_status(base_project: dict[str, Any]) -> str:
    """按钮文案 / saleStatus → normalize._STATUS_MAP 认识的中文状态词。

    仅声称实测过的映射：按钮「立即购票」与数字 saleStatus=3 同义（在售）。
    其余数字语义未确证，原样透传给 unknown，原始值留在 detail blob 里溯源。
    """
    button = base_project.get("buttonContext")
    message = clean_text(str(button.get("message") or "")) if isinstance(button, dict) else ""
    if message:
        if "售罄" in message or "无票" in message or "缺货" in message:
            return "售罄"
        if "停售" in message or "下架" in message:
            return "停售"
        if "结束" in message or "回顾" in message:
            return "已结束"
        if "预" in message or "即将" in message or "预约" in message or "提醒" in message:
            return "预售"
        if "立即购" in message or "立即抢" in message or "购票" in message or "选座" in message:
            return "在售"

    sale_status = base_project.get("saleStatus", base_project.get("ticketStatus"))
    if sale_status == 3:
        return "在售"
    if sale_status is not None:
        return f"saleStatus{sale_status}"
    return ""


def _to_float(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
