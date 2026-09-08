"""平台 / 城市 / 分类模型 —— 对应 platforms / cities / categories 表。"""

from __future__ import annotations

from pydantic import BaseModel


class Platform(BaseModel):
    # 自增主键，未落库时为 None
    id: int | None = None
    # 平台标识：damai / maoyan / showstart
    code: str
    # 展示名称：大麦 / 猫眼 / 秀动
    name: str


class City(BaseModel):
    # 自增主键，未落库时为 None
    id: int | None = None
    platform_id: int
    name: str
    # 平台侧城市标识：猫眼 cityId / 秀动 cityCode / 大麦为空（按中文名搜索）
    external_id: str = ""
    # 拼音或英文标识（猫眼拼音 / 秀动 nameEn）
    pinyin: str = ""
    is_hot: bool = False
    sort_order: int = 0
    enabled: bool = True


class Category(BaseModel):
    # 自增主键，未落库时为 None
    id: int | None = None
    platform_id: int
    name: str
    # 平台侧分类标识：猫眼 categoryId / 秀动 showStyle key
    external_id: str = ""
    # 平台接口参数形态：大麦 ctl/tn，猫眼 categoryId，秀动 showStyle
    param: str = ""
    # 子类时对应的一级分类名（大麦「子类」筛选行），一级分类为空
    parent_name: str = ""
    sort_order: int = 0
    enabled: bool = True
