"""Crawler 注册表。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.crawlers.base import BaseCrawler
from app.crawlers.damai import DamaiCrawler
from app.crawlers.maoyan import MaoyanCrawler
from app.crawlers.showstart import ShowstartCrawler
from app.crawlers.maitix.crawler import (BeijingRenyiCrawler, BeijingConcertHallCrawler,
                                         BeijingChildrenArtCrawler, BeijingRenminCrawler, ChangAnCrawler,
                                         ChinaOperaCrawler, ChinaPuppetCrawler, JixiangCrawler,
                                         MeilanfangCrawler)
from app.crawlers.ncpa.crawler import NcpaCrawler
from app.crawlers.poly import PolyCrawler, ZhongshanCrawler
from app.crawlers.daeyes import DaeyesCrawler
from app.crawlers.tqpac import TqpacCrawler
from app.crawlers.cntc import CntcCrawler
from app.crawlers.mahua import MahuaCrawler
from app.crawlers.ailehui import AilehuiCrawler
from app.crawlers.tongminghu import TongminghuCrawler
from app.models import SourcePlatform

if TYPE_CHECKING:
    from app.browser.session import BrowserSession
    from app.core.config import AppConfig

_REGISTRY: dict[SourcePlatform, type[BaseCrawler]] = {
    SourcePlatform.DAMAI: DamaiCrawler,
    SourcePlatform.MAOYAN: MaoyanCrawler,
    SourcePlatform.SHOWSTART: ShowstartCrawler,
    SourcePlatform.NCPA: NcpaCrawler,
    SourcePlatform.BJRY: BeijingRenyiCrawler,
    SourcePlatform.CADXY: ChangAnCrawler,
    SourcePlatform.BJJXXYS: JixiangCrawler,
    SourcePlatform.BJMLFDJY: MeilanfangCrawler,
    SourcePlatform.CHINAOPERA: ChinaOperaCrawler,
    SourcePlatform.POLY: PolyCrawler,
    SourcePlatform.FCCHBJ: ZhongshanCrawler,
    SourcePlatform.DAEYES: DaeyesCrawler,
    SourcePlatform.TQPAC: TqpacCrawler,
    SourcePlatform.BJYYT: BeijingConcertHallCrawler,
    SourcePlatform.ZGMOYS: ChinaPuppetCrawler,
    SourcePlatform.BJETYSJY: BeijingChildrenArtCrawler,
    SourcePlatform.CNTC: CntcCrawler,
    SourcePlatform.BJRMJC: BeijingRenminCrawler,
    SourcePlatform.MAHUA: MahuaCrawler,
    SourcePlatform.AILEHUI: AilehuiCrawler,
    SourcePlatform.TONGMINGHU: TongminghuCrawler,
}


def list_crawlers() -> list[SourcePlatform]:
    return list(_REGISTRY.keys())


def get_crawler_class(source: SourcePlatform | str) -> type[BaseCrawler]:
    if isinstance(source, str):
        source = SourcePlatform(source)
    cls = _REGISTRY.get(source)
    if cls is None:
        raise KeyError(f"unknown crawler source: {source}")
    return cls


def get_crawler(
    source: SourcePlatform | str,
    session: "BrowserSession | None",
    config: "AppConfig",
) -> BaseCrawler:
    return get_crawler_class(source)(session, config)
