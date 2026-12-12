"""票价值对象 —— PriceRange 投影到 shows.min_price / shows.max_price，TicketTier 挂在场次下。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class PriceRange(BaseModel):
    currency: str = "CNY"
    min_price: float | None = None
    max_price: float | None = None
    # 原始展示文案，如 "280-1280" / "票价待定"
    raw: str = ""


class TicketTier(BaseModel):
    """票档（某一场次下的价格档）。"""

    sku_id: str = ""
    name: str = ""  # 如 N（80元）/ 180.0元
    price: float | None = None
    # 原价（划线价）；仅秀动详情提供，等于 price 时说明没打折
    original_price: float | None = None
    status: str = ""  # onsale / sold_out / presale / unknown
    salable: bool = False
    # 售票窗口（秀动票档独有）
    sale_start_time: datetime | None = None
    sale_end_time: datetime | None = None
    instruction: str = ""  # 购票说明，如「限1人入场使用」
    raw: str = ""

    # Ticket quantity is an admission/package size, never remaining inventory.
    ticket_count: int | None = Field(default=None, ge=1)
    price_kind: str = "unknown"
