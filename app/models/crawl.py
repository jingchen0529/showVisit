"""采集任务与结果 —— CrawlResult 对应 `crawl_runs` 表（整条记录序列化进 payload 列）。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import SourcePlatform


class CrawlJob(BaseModel):
    """一次采集任务描述。"""

    sources: list[SourcePlatform] = Field(
        default_factory=lambda: [
            SourcePlatform.DAMAI,
            SourcePlatform.MAOYAN,
            SourcePlatform.SHOWSTART,
        ]
    )
    cities: list[str] = Field(default_factory=lambda: ["北京"])
    # 桌面端按各平台城市主数据分派。同一任务中，空列表表示该来源没有匹配城市。
    city_scopes: dict[SourcePlatform, list[str]] | None = None
    keywords: list[str] = Field(default_factory=list)
    # 单平台分类；大麦映射 ctl，猫眼映射 categoryId，秀动映射 showStyle；空字符串 = 全部分类。
    # 多平台任务不共享分类体系，必须为空。
    category: str = ""
    # 大麦子类（仅单源大麦任务生效）：对应搜索接口 sctl；空字符串 = 全部子类。
    # 主题频道（儿童亲子/二次元）与「全部」分类下没有子类，保持为空。
    subcategory: str = ""
    # 秀动专有筛选（仅单源秀动任务生效）：音乐现场 siteId、演出时间 timeRange（YYYY-MM-DD）
    site_id: str = ""
    time_range: str = ""
    # 每个城市/关键词页数上限；0 = 不限制（跟列表 totalPage 采完）
    max_pages: int = 0
    # 列表拿到链接后是否再拉详情（场次/票档/场馆）；None 表示遵循配置文件 crawl.enrich_detail
    enrich_detail: bool | None = None
    # 任务模式：full=列表+详情（默认）| resume_detail=仅续跑大麦断点与库内待补详情
    mode: str = "full"
    # 增量详情跳过：True 时跳过库内近期已完整且列表摘要未变的大麦项目
    incremental_detail: bool = True
    # 增量有效期（小时）；None 表示使用配置文件 detail_fresh_hours
    detail_fresh_hours: float | None = None
    # 单批最多补全多少个大麦项目详情；0 表示遵循配置/不截断
    detail_batch_limit: int = 0
    # 单批大麦详情最大 HTTP 子请求配额；None=跟随节拍档位默认，0=不按请求数截断，>0=达标优雅停批
    detail_max_requests: int | None = None
    # 采集节拍档位：""=沿用配置 | "safe"=超稳慢采防封控 | "gentle"=稳妥 | "standard"=标准均衡
    pace_profile: str = ""
    # 续跑详情时是否忽略断点记录的冷却解除时间（默认遵守冷却时间）
    ignore_cooldown: bool = False


class CrawlResult(BaseModel):
    """一次运行的汇总结果。"""

    job: CrawlJob
    started_at: datetime
    finished_at: datetime | None = None
    raw_count: int = 0
    show_count: int = 0
    # show_count 是实际规范化入库行；台账查询固定隐藏展览休闲/体育，单独保留
    # 可见与隐藏口径，避免任务结果看起来与数据查看页不一致。
    ledger_visible_count: int | None = None
    ledger_hidden_count: int | None = None
    ledger_hidden_by_category: dict[str, int] = Field(default_factory=dict)
    # 库存对照：本批入库行里有多少在任务开始前就已经在库中（重采到的老数据），
    # 以及库内演出行数在采集前后的变化。None = 该存储后端不支持统计
    # （JSON 后端）或来自旧结果，展示层退回不显示这段。
    duplicate_count: int | None = None
    db_rows_before: int | None = None
    db_rows_after: int | None = None
    db_visible_before: int | None = None
    db_visible_after: int | None = None
    by_source: dict[str, int] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)
    output_path: str = ""
