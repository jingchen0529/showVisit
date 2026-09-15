"""猫眼详情接口对接（mysh/odea/project/detail + shows/dateCard）。

与列表接口同一 WAF 约束：必须从 show.maoyan.com 页面上下文发起请求。
实测必需参数为 detailType=1，缺失时网关统一返回
{"code": 500, "message": "前方拥堵 请稍后重试"}；buyInstructionType /
supportNewPromotion / optimus / uuid / lng / lat 均可省略。

多场次演出的具体演出时间只在 dateCard 里：详情主体的 showTimeRange 只是档期
范围（如「2026.10.20 - 12.17 19:30」），normalize 会判定为日期范围而拒绝
伪造场次，导致只入库 1 条无具体时间的记录。dateCard 为 POST，projectId 放
请求体；单场次项目返回 data=null。
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from app.utils.text import clean_text, html_to_text

_MAOYAN_DETAIL_API_PATH = "/mysh/odea/project/detail"
_MAOYAN_DATE_CARD_API_PATH = "/mysh/odea/project/shows/dateCard"
# 状态文案进 normalize 的 _STATUS_MAP（中文关键词）。
_MAOYAN_DETAIL_FETCH_JS = """
async (url) => {
    const resp = await fetch(url, { credentials: "include" });
    return { status: resp.status, text: await resp.text() };
}
"""

_MAOYAN_DATE_CARD_FETCH_JS = """
async ({ url, body }) => {
    const resp = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        credentials: "include",
    });
    return { status: resp.status, text: await resp.text() };
}
"""

# dateCard 的 day 字段是东八区零点的 epoch 毫秒（实测 1792425600000
# = 2026-10-20 00:00 +08:00）。固定 +08:00 换算，不依赖宿主机时区，
# 否则在非东八区机器上日期会整体错一天。
_CHINA_TZ_OFFSET_SECONDS = 8 * 3600

def build_detail_url(base_url: str | None, project_id: str | int, city_id: int) -> str:
    base = (base_url or "https://show.maoyan.com").rstrip("/")
    return (
        f"{base}{_MAOYAN_DETAIL_API_PATH}"
        f"?projectId={project_id}"
        "&detailType=1&clientPlatform=3&sellChannel=13"
        f"&cityId={city_id}"
        "&yodaReady=h5&csecplatform=4&csecversion=4.3.0"
    )

def build_date_card_url(base_url: str | None, city_id: int) -> str:
    """dateCard POST 端点；projectId 走请求体，URL 里不带。"""
    base = (base_url or "https://show.maoyan.com").rstrip("/")
    return (
        f"{base}{_MAOYAN_DATE_CARD_API_PATH}"
        "?optimus_risk_level=71&optimus_code=10"
        "&clientPlatform=3&sellChannel=13"
        f"&cityId={city_id}"
        "&yodaReady=h5&csecplatform=4&csecversion=4.3.0"
    )


async def fetch_maoyan_date_card(
    page: Page, url: str, project_id: str | int
) -> dict[str, Any]:
    """页面上下文 POST dateCard；返回 {status, text}，异常形状抛 PlaywrightError。"""
    raw = await page.evaluate(
        _MAOYAN_DATE_CARD_FETCH_JS,
        {
            "url": url,
            "body": {
                "projectId": int(project_id),
                "supportNewPromotion": True,
            },
        },
    )
    if not isinstance(raw, dict) or raw.get("status") is None or raw.get("text") is None:
        raise PlaywrightError(f"maoyan dateCard fetch returned {raw!r}")
    return {"status": int(raw["status"]), "text": str(raw["text"])}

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


def _day_to_date_string(day: Any) -> str:
    """dateCard 的 day（epoch 毫秒，东八区零点）→ 'YYYY-MM-DD'；无法解析返回 ''。"""
    if isinstance(day, bool) or not isinstance(day, (int, float)):
        return ""
    try:
        seconds = float(day) / 1000.0 + _CHINA_TZ_OFFSET_SECONDS
    except (TypeError, ValueError, OverflowError):
        return ""
    try:
        return (
            datetime.fromtimestamp(seconds, tz=UTC)
            .replace(tzinfo=None)
            .strftime("%Y-%m-%d")
        )
    except (OverflowError, ValueError, OSError):
        return ""


def _compose_session_start(date_part: str, show_time: str) -> str:
    """'2026-10-20' + '19:30' → '2026-10-20 19:30'。

    showTime 实测只给时分；个别项目可能直接给完整时间，带 4 位年份时原样采用。
    """
    if not show_time:
        return date_part
    if re.search(r"\d{4}", show_time):
        return show_time
    if not date_part:
        return show_time
    return f"{date_part} {show_time}"


def parse_maoyan_date_card(payload: Any) -> list[dict[str, Any]]:
    """dateCard 的 data → sessions_raw 列表。

    data 为 null（单场次项目）或缺少 cardInfo 时返回 []，由上层回退到
    详情/列表档期逻辑。票档（ticket_tiers）需要登录态的
    /my/odea/show/tickets 才有（匿名访问返回「请先登录」/「前方拥堵」），
    这里刻意留空：票价档位仍取详情 priceVO.sellPriceList（演出级），
    避免把单场最低价冒充该场完整票档，导致拆分后票价被压成单一值。
    """
    if not isinstance(payload, dict):
        return []
    cards = payload.get("cardInfo")
    if not isinstance(cards, list):
        return []

    sessions: list[dict[str, Any]] = []
    for card in cards:
        if not isinstance(card, dict):
            continue
        date_part = _day_to_date_string(card.get("day"))
        date_key = date_part.replace("-", "") if date_part else ""
        min_sell_price = _to_float(card.get("minSellPrice"))
        performances = card.get("performances")
        if not isinstance(performances, list):
            performances = []
        for performance in performances:
            if not isinstance(performance, dict):
                continue
            show_id = str(performance.get("showId") or "")
            show_time = clean_text(str(performance.get("showTime") or ""))
            start_time = _compose_session_start(date_part, show_time)
            session: dict[str, Any] = {
                "id": show_id,
                "session_id": show_id,
                "name": start_time or show_time,
                "start_time": start_time,
                "time": start_time,
                "showTime": start_time,
                "date_key": date_key,
                # dateStatusTag 数字语义未确证，不映射状态；场次状态回退演出级。
                "status": "",
                "ticket_tiers": [],
            }
            if min_sell_price is not None:
                # 仅供排错；不进 ticket_tiers，避免拆分后单条票价被压成最低价。
                session["min_price"] = min_sell_price
            sessions.append(session)

    sessions.sort(key=lambda value: str(value.get("start_time") or ""))
    return sessions


def date_card_has_more(payload: Any) -> bool:
    """dateCard 是否还有未返回的日期（长档期可能分页，分页参数未知）。"""
    return bool(isinstance(payload, dict) and payload.get("hasMore") is True)
