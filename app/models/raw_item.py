"""平台原始抓取结果 —— 对应 `raw_items` 表（整条记录序列化进 payload 列）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.core.clock import utc_now
from app.models.enums import SourcePlatform


class RawShowItem(BaseModel):
    """平台原始抓取结果，字段尽量宽松，不做强校验。"""

    source: SourcePlatform
    source_id: str = ""
    url: str = ""
    title: str = ""
    city: str = ""
    venue_name: str = ""
    venue_address: str = ""
    category: str = ""
    artists: list[str] = Field(default_factory=list)
    poster_url: str = ""
    price_raw: str = ""
    status_raw: str = ""
    start_time_raw: str = ""
    end_time_raw: str = ""
    sessions_raw: list[dict[str, Any]] = Field(default_factory=list)
    # 原始 HTML/JSON 片段，便于排错与二次解析
    raw_payload: dict[str, Any] = Field(default_factory=dict)
    crawled_at: datetime = Field(default_factory=utc_now)
