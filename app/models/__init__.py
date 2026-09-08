"""统一演出数据模型。

各平台 crawler 产出 `RawShowItem`，经 pipeline 规范化为 `Show`。
对外只暴露 `Show`，保证下游存储/分析字段一致。

模型按数据库表拆到子模块，本文件只做 re-export，
调用方一律 `from app.models import X`，不必关心落在哪个文件：

    enums.py     SourcePlatform / ShowStatus    共享枚举，无对应表
    venue.py     Venue                          值对象，嵌入 shows.payload
    price.py     PriceRange / TicketTier         值对象，嵌入 shows.payload
    session.py   ShowSession                     值对象，嵌入 shows.payload
    show.py      Show                            → shows 表
    raw_item.py  RawShowItem                     → raw_items 表
    crawl.py     CrawlJob / CrawlResult          → crawl_runs 表
    city.py      Platform / City / Category      → platforms / cities / categories 表
"""

from __future__ import annotations

from app.models.city import Category, City, Platform
from app.models.crawl import CrawlJob, CrawlResult
from app.models.enums import ShowStatus, SourcePlatform
from app.models.price import PriceRange, TicketTier
from app.models.raw_item import RawShowItem
from app.models.session import ShowSession
from app.models.show import Show
from app.models.venue import Venue

__all__ = [
    "Category",
    "City",
    "CrawlJob",
    "CrawlResult",
    "Platform",
    "PriceRange",
    "RawShowItem",
    "Show",
    "ShowSession",
    "ShowStatus",
    "SourcePlatform",
    "TicketTier",
    "Venue",
]
