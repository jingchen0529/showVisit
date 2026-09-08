"""统一演出实体 —— 对应 `shows` 表，是系统最终产物。

表里除 payload 列存整份 JSON 外，另有 city / venue_name / min_price / max_price 等
投影列用于查询过滤，来源见 Venue、PriceRange。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.core.clock import utc_now
from app.models.enums import ShowStatus, SourcePlatform
from app.models.price import PriceRange
from app.models.session import ShowSession
from app.models.venue import Venue


class Show(BaseModel):
    """统一后的演出实体 —— 系统最终产物。"""

    # 稳定主键：{source}:{source_id}
    id: str
    source: SourcePlatform
    source_id: str
    url: str = ""

    title: str
    subtitle: str = ""
    category: str = ""
    tags: list[str] = Field(default_factory=list)
    artists: list[str] = Field(default_factory=list)

    venue: Venue = Field(default_factory=Venue)
    price: PriceRange = Field(default_factory=PriceRange)
    status: ShowStatus = ShowStatus.UNKNOWN

    # 主时间：取首场/列表展示时间
    start_time: datetime | None = None
    end_time: datetime | None = None
    sessions: list[ShowSession] = Field(default_factory=list)

    poster_url: str = ""
    description: str = ""

    crawled_at: datetime = Field(default_factory=utc_now)
    normalized_at: datetime = Field(default_factory=utc_now)

    # 溯源：保留部分原始字段
    extras: dict[str, Any] = Field(default_factory=dict)

    @field_validator("title")
    @classmethod
    def title_not_empty(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("title is required")
        return v

    @classmethod
    def make_id(cls, source: SourcePlatform, source_id: str) -> str:
        return f"{source.value}:{source_id}"
