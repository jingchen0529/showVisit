"""平台与状态枚举 —— 被各模型共享，不对应单独的表。"""

from __future__ import annotations

from enum import Enum


class SourcePlatform(str, Enum):
    DAMAI = "damai"
    MAOYAN = "maoyan"
    SHOWSTART = "showstart"
    NCPA = "ncpa"
    BJRY = "bjry"
    CADXY = "cadxy"
    BJJXXYS = "bjjxxys"
    BJMLFDJY = "bjmlfdjy"
    CHINAOPERA = "chinaopera"
    FCCHBJ = "fcchbj"
    POLY = "poly"
    DAEYES = "daeyes"
    TQPAC = "tqpac"
    BJYYT = "bjyyt"
    ZGMOYS = "zgmoys"
    BJETYSJY = "bjetysjy"
    CNTC = "cntc"
    BJRMJC = "bjrmjc"
    MAHUA = "mahua"
    AILEHUI = "ailehui"
    TONGMINGHU = "tongminghu"


class ShowStatus(str, Enum):
    """票务状态（尽量映射到统一枚举，未知则 UNKNOWN）。"""

    ONSALE = "onsale"  # 在售
    PRESALE = "presale"  # 预售（未到开售时间）
    OFF_SALE = "off_sale"  # 停售（售票窗口已关，但演出未开演；不等于售罄）
    SOLD_OUT = "sold_out"  # 售罄
    DELAYED = "delayed"  # 延期
    CANCELLED = "cancelled"  # 取消
    ENDED = "ended"  # 已结束
    UNKNOWN = "unknown"
