"""场次值对象 —— 随 Show 序列化进 shows.payload 的 sessions 数组。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import ShowStatus
from app.models.price import TicketTier


class ShowSession(BaseModel):
    """场次信息（一场演出可能有多场次）。"""

    session_id: str = ""
    name: str = ""  # 场次展示名，如 2026-08-14 星期五 19:30【…】
    start_time: datetime | None = None
    end_time: datetime | None = None
    status: ShowStatus = ShowStatus.UNKNOWN
    raw_time: str = ""
    ticket_tiers: list[TicketTier] = Field(default_factory=list)
