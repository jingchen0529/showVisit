"""配置加载。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class BrowserConfig(BaseModel):
    headless: bool = True
    slow_mo_ms: int = 0
    timeout_ms: int = 30_000
    navigation_timeout_ms: int = 45_000
    user_agent: str = ""
    proxy: str = ""


class CaptchaConfig(BaseModel):
    """全局验证码配置；各平台可在 sources.*.captcha 覆盖。"""

    # 是否自动过验证（本地水果滑块 / NC 滑块）
    auto: bool = True
    # 自动失败后是否允许有头人工兜底
    allow_manual: bool = True
    manual_wait_seconds: int = 120
    # local_slider（默认，纯本地）|
    # bingtop（冰拓，国内推荐）| chaojiying（超级鹰）| yunma（云码）|
    # capsolver / twocaptcha（海外）| none
    provider: str = "local_slider"
    # 通用 token/key；冰拓可填用户名，超级鹰可填 softid，云码填 token
    api_key: str = ""
    # 国内平台账号（冰拓 / 超级鹰）
    username: str = ""
    password: str = ""
    # 超级鹰 softid（也可写在 api_key）
    soft_id: str = ""
    # 打码类型覆盖（冰拓水果默认 1358 主图+标题；可改 1357/1359）
    fruit_captcha_type: int | None = None
    # 策略：local_first | provider_first | local_only | provider_only
    # provider_first：配置了打码平台就首题提交，平台不可用时回退本地。
    # 避免 local_first + 多轮预算造成前几题固定本地失败、最后才调用打码平台。
    fruit_strategy: str = "provider_first"
    # 水果滑块扫描步长（像素），越小越准越慢
    fruit_scan_step: float = 4.0
    # 单次自动求解最多提交多少道新题，限制付费识别预算
    fruit_max_rounds: int = Field(default=3, ge=1, le=5)
    # 通过验证后保存 cookie，下次少弹验证码
    persist_cookies: bool = True
    cookie_dir: str = "data/cookies"


class PlatformCaptchaOverride(BaseModel):
    """单平台覆盖全局 captcha 配置。"""

    auto: bool | None = None
    allow_manual: bool | None = None
    provider: str | None = None
    api_key: str | None = None
    username: str | None = None
    password: str | None = None
    soft_id: str | None = None
    fruit_captcha_type: int | None = None
    fruit_strategy: str | None = None
    fruit_max_rounds: int | None = Field(default=None, ge=1, le=5)


class CrawlConfig(BaseModel):
    cities: list[str] = Field(default_factory=lambda: ["北京", "上海"])
    keywords: list[str] = Field(default_factory=list)
    # 0 = follow each source's reported total pages; a positive value is a hard cap.
    max_pages: int = 0
    request_delay_seconds: float = 1.5
    scroll_pause_ms: int = 800
    # 单页 searchajax 命中验证后允许重新验证并重放当前页的次数。
    search_captcha_retries: int = Field(default=3, ge=1, le=8)
    # 列表后是否补全详情（场次/票档/场馆）
    enrich_detail: bool = True
    # subpage 全局最小请求间隔；带 0～25% 抖动，避免长档期形成突发流量。
    detail_delay_seconds: float = Field(default=1.5, ge=0.0, le=30.0)
    # 列表阶段结束到详情阶段开始前的缓冲等待（秒），避免翻页后 1 秒内连击详情接口。
    detail_stage_cooldown_seconds: float = Field(default=6.0, ge=0.0, le=120.0)
    # 每累计发出多少次大麦 PC 详情请求后插入一次短休眠（0 = 关闭）。
    detail_batch_rest_every_requests: int = Field(default=30, ge=0, le=500)
    detail_batch_rest_min_seconds: float = Field(default=20.0, ge=0.0, le=300.0)
    detail_batch_rest_max_seconds: float = Field(default=35.0, ge=0.0, le=300.0)
    # 增量详情跳过：库内近期已完整且列表摘要未变的大麦项目直接跳过详情请求。
    detail_incremental_enabled: bool = True
    detail_fresh_hours: float = Field(default=24.0, ge=0.0, le=720.0)
    # 单次任务大麦详情补全上限（0 = 不截断；正整数时超出部分保留断点待续采）。
    detail_batch_limit: int = Field(default=0, ge=0, le=5000)
    # 单次任务大麦详情最大 HTTP 子请求配额（0 = 不按请求数截断；>0 时在项目间达标即优雅停批保断点）。
    detail_batch_max_requests: int = Field(default=0, ge=0, le=5000)
    # 采集节拍档位：""=沿用上方数值 | "safe"=超稳慢采防封控（推荐）| "gentle"=稳妥 | "standard"=标准均衡
    pace_profile: str = ""
    # 猫眼详情接口频控严格（易触发 500 前方拥堵），单条详情抓取间隔拉长至 5~10 秒
    maoyan_detail_delay_min: float = Field(default=5.0, ge=0.0, le=60.0)
    maoyan_detail_delay_max: float = Field(default=10.0, ge=0.0, le=60.0)
    # 每个项目最多按日历拉多少个日期；0 = 不截断，保证详情完整。
    detail_date_limit: int = Field(default=0, ge=0, le=366)
    # 单个详情子请求最多 3 次，失败间隔固定 2 秒。
    detail_retry_attempts: int = Field(default=3, ge=1, le=10)
    detail_retry_delay_seconds: float = Field(default=2.0, ge=0.0, le=30.0)
    # 旧字段保留用于配置兼容；固定间隔策略不再使用退避上限。
    detail_retry_max_backoff_seconds: float = Field(default=2.0, ge=0.0, le=300.0)
    # 旧字段保留用于配置兼容；整项目重试已取消，失败后继续下一个项目。
    detail_project_attempts: int = Field(default=1, ge=1, le=5)
    detail_project_cooldown_seconds: float = Field(default=0.0, ge=0.0, le=600.0)
    # detail.damai.cn/subpage 明确返回 bixi action=deny 时使用独立熔断，
    # 不执行普通 2 秒三连，也不立即降级成移动端区间价。
    detail_punish_cooldown_min_seconds: float = Field(default=105.0, ge=0.0, le=3600.0)
    detail_punish_cooldown_max_seconds: float = Field(default=135.0, ge=0.0, le=3600.0)
    detail_punish_retry_cooldown_min_seconds: float = Field(
        default=240.0, ge=0.0, le=7200.0
    )
    detail_punish_retry_cooldown_max_seconds: float = Field(
        default=360.0, ge=0.0, le=7200.0
    )
    detail_punish_max_cooldowns: int = Field(default=2, ge=0, le=5)


@dataclass(frozen=True)
class DamaiBatchPolicy:
    """大麦详情批次运行策略（节拍、请求配额、熔断容忍度）。"""

    delay_s: float
    stage_cooldown_s: float
    list_delay_s: float
    rest_every: int
    rest_min_s: float
    rest_max_s: float
    max_requests: int
    punish_max_cooldowns: int


def resolve_damai_batch_policy(
    crawl_cfg: CrawlConfig,
    pace_profile: str = "",
    detail_max_requests: int | None = None,
) -> DamaiBatchPolicy:
    """解析大麦采集与详情批次的完整运行策略。

    - ``safe``（超稳慢采，推荐）：保证 100% 逐场精确的同时大幅放缓频率
      （~5.5s/请求 + 每 15 次休眠 60~90s + 默认 45 次请求安全停批 + 遇风控立停保断点），
      把 5 分钟内请求量严格压在 ~26 次，远离 detail.damai.cn ~75~80 次的风控红线。
    - ``gentle``（稳妥）：~3.5s/请求 + 每 20 次休眠 35~55s + 默认 50 次请求停批 + 最多 1 轮冷却。
    - ``standard``（标准）：沿用配置或轻度节流，适合自有代理/少量项目。
    - ``""`` 且 ``detail_delay_seconds <= 0``（如单元测试）：所有休眠与自动配额归零。
    """
    profile = str(
        pace_profile or getattr(crawl_cfg, "pace_profile", "") or ""
    ).strip().lower()
    raw_delay = getattr(crawl_cfg, "detail_delay_seconds", 1.5)
    delay_s = float(raw_delay) if raw_delay is not None else 1.5
    request_delay_s = float(
        getattr(crawl_cfg, "request_delay_seconds", 1.5) or 0.0
    )
    stage_cooldown_s = float(
        getattr(crawl_cfg, "detail_stage_cooldown_seconds", 6.0) or 0.0
    )
    rest_every = int(
        getattr(crawl_cfg, "detail_batch_rest_every_requests", 30) or 0
    )
    rest_min_s = float(
        getattr(crawl_cfg, "detail_batch_rest_min_seconds", 20.0) or 0.0
    )
    rest_max_s = float(
        getattr(crawl_cfg, "detail_batch_rest_max_seconds", 35.0) or 0.0
    )
    cfg_max_requests = int(
        getattr(crawl_cfg, "detail_batch_max_requests", 0) or 0
    )
    punish_max_cooldowns = int(
        getattr(crawl_cfg, "detail_punish_max_cooldowns", 2)
    )

    if delay_s <= 0 and not pace_profile:
        explicit_cap = (
            max(0, int(detail_max_requests))
            if detail_max_requests is not None
            else max(0, cfg_max_requests)
        )
        return DamaiBatchPolicy(
            delay_s=0.0,
            stage_cooldown_s=0.0,
            list_delay_s=max(0.0, request_delay_s),
            rest_every=0,
            rest_min_s=0.0,
            rest_max_s=0.0,
            max_requests=explicit_cap,
            punish_max_cooldowns=max(0, punish_max_cooldowns),
        )

    list_delay_s = max(0.0, request_delay_s)
    default_profile_max_requests = cfg_max_requests

    if profile == "safe":
        delay_s = max(delay_s, 5.5)
        stage_cooldown_s = max(stage_cooldown_s, 15.0)
        if list_delay_s > 0:
            list_delay_s = max(list_delay_s, 3.0)
        rest_every = min(rest_every, 15) if rest_every > 0 else 15
        rest_min_s = max(rest_min_s, 60.0)
        rest_max_s = max(rest_max_s, 90.0)
        default_profile_max_requests = cfg_max_requests if cfg_max_requests > 0 else 45
        # 实测 bixi 触发后 2 分钟+5 分钟冷却均难以自动解除，超稳模式命中即立刻保断点停批。
        punish_max_cooldowns = 0
    elif profile == "gentle":
        delay_s = max(delay_s, 3.5)
        stage_cooldown_s = max(stage_cooldown_s, 10.0)
        if list_delay_s > 0:
            list_delay_s = max(list_delay_s, 2.0)
        rest_every = min(rest_every, 20) if rest_every > 0 else 20
        rest_min_s = max(rest_min_s, 35.0)
        rest_max_s = max(rest_max_s, 55.0)
        default_profile_max_requests = cfg_max_requests if cfg_max_requests > 0 else 50
        punish_max_cooldowns = min(max(0, punish_max_cooldowns), 1)
    elif profile == "standard":
        delay_s = max(delay_s, 2.0)
        stage_cooldown_s = max(stage_cooldown_s, 5.0)
        rest_every = rest_every if rest_every > 0 else 30
        rest_min_s = max(rest_min_s, 20.0)
        rest_max_s = max(rest_max_s, 35.0)

    if detail_max_requests is not None:
        max_requests = max(0, int(detail_max_requests))
    else:
        max_requests = max(0, int(default_profile_max_requests))

    low, high = sorted((max(0.0, rest_min_s), max(0.0, rest_max_s)))
    return DamaiBatchPolicy(
        delay_s=max(0.0, delay_s),
        stage_cooldown_s=max(0.0, stage_cooldown_s),
        list_delay_s=list_delay_s,
        rest_every=max(0, rest_every),
        rest_min_s=low,
        rest_max_s=high,
        max_requests=max_requests,
        punish_max_cooldowns=max(0, punish_max_cooldowns),
    )


def resolve_damai_detail_pacing(
    crawl_cfg: CrawlConfig,
    pace_profile: str = "",
) -> tuple[float, float, int, float, float]:
    """解析大麦详情阶段的有效节拍参数（兼容旧调用方 5 元组签名）。

    返回 ``(delay_s, stage_cooldown_s, rest_every, rest_min_s, rest_max_s)``。
    """
    policy = resolve_damai_batch_policy(crawl_cfg, pace_profile)
    return (
        policy.delay_s,
        policy.stage_cooldown_s,
        policy.rest_every,
        policy.rest_min_s,
        policy.rest_max_s,
    )


class SourceEndpointConfig(BaseModel):
    enabled: bool = True
    base_url: str = ""
    search_url: str = ""
    list_url: str = ""
    captcha: PlatformCaptchaOverride = Field(default_factory=PlatformCaptchaOverride)


class SourcesConfig(BaseModel):
    damai: SourceEndpointConfig = Field(
        default_factory=lambda: SourceEndpointConfig(
            base_url="https://www.damai.cn",
            search_url="https://search.damai.cn/search.htm",
        )
    )
    maoyan: SourceEndpointConfig = Field(
        default_factory=lambda: SourceEndpointConfig(
            base_url="https://show.maoyan.com",
            list_url="https://show.maoyan.com/qqw#/list",
        )
    )
    showstart: SourceEndpointConfig = Field(
        default_factory=lambda: SourceEndpointConfig(
            base_url="https://www.showstart.com",
            list_url="https://www.showstart.com/event/list",
        )
    )

    ncpa: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://www.chncpa.org"))
    bjry: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://piao.bjry.com"))
    cadxy: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://www.cadxy.cn"))
    bjjxxys: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://bjjxxys.maitix.com"))
    bjmlfdjy: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://www.bjmlfdjy.cn"))
    chinaopera: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://www.chinaopera.org.cn"))
    fcchbj: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://fcchbj.polyt.cn"))
    poly: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://www.polyt.cn"))
    daeyes: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://show.daeyes.com"))
    tqpac: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://www.tqpac.com"))
    bjyyt: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://bjyyt.maitix.com"))
    zgmoys: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://zgmoys.maitix.com"))
    bjetysjy: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://bjetysjy.maitix.com"))
    cntc: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://eryi.cntc.org.cn"))
    bjrmjc: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://bjrmjc.maitix.com"))
    mahua: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="http://h5.kaixinguopiao.com"))
    ailehui: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="http://ayhyskj.goupiaotong.cn"))
    tongminghu: SourceEndpointConfig = Field(default_factory=lambda: SourceEndpointConfig(base_url="https://m.piaoxingqiu.com"))


class StorageConfig(BaseModel):
    backend: str = "json"  # json | sqlite
    output_dir: str = "data"
    run_subdir: bool = True
    # 本地固定 SQLite 库路径（供前端/API 持久查询）。
    # backend=sqlite 且 run_subdir=false 时，直接写到这个库并 upsert 累积。
    db_path: str = "data/daxi.sqlite3"


class PipelineConfig(BaseModel):
    drop_invalid: bool = True
    dedupe: bool = True


class CloudConfig(BaseModel):
    """中央云端服务与桌面端一机一密授权配置。"""

    server_url: str = ""
    # 默认必须完成密钥激活。测试和明确的本地开发配置可显式关闭门禁。
    require_license: bool = True
    timeout_seconds: float = Field(default=30.0, ge=3.0, le=300.0)

    @property
    def enabled(self) -> bool:
        return bool(self.server_url.strip())

    @property
    def license_required(self) -> bool:
        return bool(self.require_license or self.server_url.strip())


class AppConfig(BaseModel):
    browser: BrowserConfig = Field(default_factory=BrowserConfig)
    captcha: CaptchaConfig = Field(default_factory=CaptchaConfig)
    crawl: CrawlConfig = Field(default_factory=CrawlConfig)
    sources: SourcesConfig = Field(default_factory=SourcesConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    pipeline: PipelineConfig = Field(default_factory=PipelineConfig)
    cloud: CloudConfig = Field(default_factory=CloudConfig)

    def captcha_for(self, platform: str) -> CaptchaConfig:
        """合并全局 captcha + 平台覆盖。"""
        base = self.captcha.model_copy()
        src = getattr(self.sources, platform, None)
        if src is None or not getattr(src, "captcha", None):
            return base
        ov: PlatformCaptchaOverride = src.captcha
        data = base.model_dump()
        for key in (
            "auto",
            "allow_manual",
            "provider",
            "api_key",
            "username",
            "password",
            "soft_id",
            "fruit_captcha_type",
            "fruit_strategy",
            "fruit_max_rounds",
        ):
            val = getattr(ov, key, None)
            if val is not None and val != "":
                data[key] = val
        return CaptchaConfig.model_validate(data)


class EnvSettings(BaseSettings):
    """环境变量覆盖（可选）。"""

    model_config = SettingsConfigDict(env_prefix="DAXI_", env_nested_delimiter="__")

    headless: bool | None = None
    proxy: str | None = None
    output_dir: str | None = None
    captcha_api_key: str | None = None
    captcha_provider: str | None = None
    captcha_auto: bool | None = None
    captcha_username: str | None = None
    captcha_password: str | None = None
    captcha_soft_id: str | None = None
    captcha_fruit_strategy: str | None = None
    captcha_fruit_max_rounds: int | None = None
    server_url: str | None = None
    require_license: bool | None = None


def load_config(path: str | Path | None = None) -> AppConfig:
    from app.core import paths

    cfg_path = Path(path) if path else paths.config_path()
    data: dict[str, Any] = {}
    if cfg_path.exists():
        with cfg_path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}

    app = AppConfig.model_validate(data)

    # 打包后 CWD 不可控：把相对的 DB / cookie 路径落到统一用户数据目录。
    # 绝对路径（客户显式配置）保持不动。
    db_p = Path(app.storage.db_path)
    if not db_p.is_absolute():
        app.storage.db_path = str(paths.db_path())
    cookie_p = Path(app.captcha.cookie_dir)
    if not cookie_p.is_absolute():
        app.captcha.cookie_dir = str(paths.cookie_dir())

    env = EnvSettings()
    if env.headless is not None:
        app.browser.headless = env.headless
    if env.proxy:
        app.browser.proxy = env.proxy
    if env.output_dir:
        app.storage.output_dir = env.output_dir
    if env.captcha_api_key:
        app.captcha.api_key = env.captcha_api_key
    if env.captcha_provider:
        app.captcha.provider = env.captcha_provider
    if env.captcha_auto is not None:
        app.captcha.auto = env.captcha_auto
    if env.captcha_username:
        app.captcha.username = env.captcha_username
    if env.captcha_password:
        app.captcha.password = env.captcha_password
    if env.captcha_soft_id:
        app.captcha.soft_id = env.captcha_soft_id
    if env.captcha_fruit_strategy:
        app.captcha.fruit_strategy = env.captcha_fruit_strategy
    if env.captcha_fruit_max_rounds is not None:
        app.captcha.fruit_max_rounds = env.captcha_fruit_max_rounds
    if env.server_url is not None:
        app.cloud.server_url = env.server_url.strip().rstrip("/")
    if env.require_license is not None:
        app.cloud.require_license = env.require_license

    return app
