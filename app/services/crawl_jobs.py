"""采集任务管理器（单客户，内存态）。

采集是长任务：要开真实浏览器、可能弹窗等客户手动过验证码几分钟，
不能在 HTTP 请求里同步等。所以：

- POST 触发后立即返回 job_id，任务在 asyncio 后台跑
- GET 轮询状态 / 进度 / 结果 / 引擎日志（含验证码阶段）
- **同时只允许一个采集任务**：有头浏览器和 cookie 是全局资源，
  并发跑多个会互相抢窗口、cookie 打架。第二个请求直接拒绝。

单客户场景不需要持久化队列，进程重启后未完成任务即丢弃（符合预期：
浏览器窗口也随进程消失了）。
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Optional

from app.core.clock import utc_now
from app.core.config import AppConfig, load_config
from app.models import CrawlJob, CrawlResult
from app.services.crawl import _partial_result_sink, run_crawl
from app.utils.logging import get_logger
from app.utils.task_log_translation import translate_task_error, translate_task_log

# logger 名必须保持 "app." 前缀：_JobLogHandler 按前缀捕获进前端 Console
logger = get_logger(__name__)

# 前端 Console 只关心采集/验证码相关 logger，避免 uvicorn access 刷屏
_LOG_NAME_PREFIXES = (
    "captcha",
    "crawler",
    "app",
    "damai",
    "maoyan",
    "showstart",
)
_MAX_JOB_LOGS = 10000
_MAX_COMPLETED_JOBS = 100
_LEDGER_HIDDEN_LABEL = "展览休闲/体育"


def _result_ledger_counts(result: CrawlResult) -> tuple[int, int]:
    """兼容旧/测试结果：未携带新字段时按全部可见处理。"""
    hidden = result.ledger_hidden_count
    if hidden is None:
        hidden = sum(result.ledger_hidden_by_category.values())
    visible = result.ledger_visible_count
    if visible is None:
        visible = max(0, result.show_count - hidden)
    return int(visible), int(hidden)


def _result_stock_counts(
    result: CrawlResult,
) -> tuple[int, int, int, int, int, int] | None:
    """（重复、新增、采集前总行、采集后总行、采集前可见、采集后可见）。

    JSON 后端与旧结果不带库存统计，此时返回 None，展示层跳过这一段。
    """
    if (
        result.duplicate_count is None
        or result.db_rows_before is None
        or result.db_rows_after is None
    ):
        return None
    duplicate = max(0, min(int(result.duplicate_count), int(result.show_count)))
    added = max(0, int(result.show_count) - duplicate)
    before = int(result.db_rows_before)
    after = int(result.db_rows_after)
    visible_before = int(
        result.db_visible_before if result.db_visible_before is not None else before
    )
    visible_after = int(
        result.db_visible_after if result.db_visible_after is not None else after
    )
    return duplicate, added, before, after, visible_before, visible_after


def _stock_summary(result: CrawlResult) -> str:
    """库存对照短语：重复/新增 + 采集前后库内数量。统计缺失时返回空串。"""
    counts = _result_stock_counts(result)
    if counts is None:
        return ""
    duplicate, added, before, after, visible_before, visible_after = counts
    text = (
        f"其中与库内数据重复 {duplicate} 条、新增 {added} 条；"
        f"库内数据采集前 {before} 条、现在 {after} 条"
    )
    # 库里存着隐藏大类时两个口径不一致，补一段台账口径，避免与数据查看页对不上
    if (visible_before, visible_after) != (before, after):
        text += f"（台账可见 {visible_before} → {visible_after} 条）"
    return text


class JobState(str, Enum):
    PENDING = "pending"       # 已创建，尚未开始
    RUNNING = "running"       # 采集中（浏览器已启动）
    SUCCEEDED = "succeeded"   # 正常完成
    PARTIAL = "partial"       # 有结果入库，但部分来源/页面失败
    FAILED = "failed"         # 抛异常中断
    CANCELLED = "cancelled"   # 被主动取消


def _level_name(levelno: int) -> str:
    if levelno >= logging.ERROR:
        return "ERROR"
    if levelno >= logging.WARNING:
        return "WARN"
    if levelno >= logging.INFO:
        return "INFO"
    return "DEBUG"


class _JobLogHandler(logging.Handler):
    """把采集相关日志写入 JobRecord.logs，供前端轮询展示。"""

    def __init__(self, record: "JobRecord") -> None:
        super().__init__(level=logging.INFO)
        self._record = record

    def emit(self, log_record: logging.LogRecord) -> None:
        try:
            name = log_record.name or ""
            if not any(name == p or name.startswith(p) for p in _LOG_NAME_PREFIXES):
                return
            msg = log_record.getMessage()
            if not msg or not str(msg).strip():
                return
            raw_text = str(msg).strip()
            # 如果日志包含多行（如堆栈或多行摘要），逐行解开追加，完整保留所有输出
            lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
            for line in lines:
                level = _level_name(log_record.levelno)
                translated = translate_task_log(
                    line,
                    level=level,
                    logger_name=name,
                )
                if not translated:
                    continue
                if len(translated) > 2000:
                    translated = translated[:1997] + "..."
                self._record.append_log(level, translated)
        except Exception:  # noqa: BLE001
            self.handleError(log_record)


@dataclass
class JobRecord:
    """一次采集任务的运行态快照。"""

    id: str
    job: CrawlJob
    state: JobState = JobState.PENDING
    created_at: datetime = field(default_factory=utc_now)
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    result: Optional[CrawlResult] = None
    error: str = ""
    # 引擎/验证码阶段日志（前端 Console 轮询展示）
    logs: list[dict[str, str]] = field(default_factory=list)
    # 人工介入过验证提示状态（自动求解耗尽后触发）
    manual_captcha_required: Optional[dict[str, Any]] = None
    # 后台 asyncio 任务句柄，用于取消
    _task: Optional[asyncio.Task] = field(default=None, repr=False)

    def set_manual_captcha(self, reason: str = "", provider: str = "") -> None:
        """设置需要人工介入验证的状态"""
        self.manual_captcha_required = {
            "required": True,
            "reason": reason or "验证码自动破解失败，请在浏览器中手动拖动滑块",
            "provider": provider,
            "updated_at": utc_now().isoformat() + "Z",
        }

    def clear_manual_captcha(self) -> None:
        """清除人工介入验证状态"""
        self.manual_captcha_required = None

    def append_log(self, level: str, text: str) -> None:
        """追加一条可展示日志；超出上限丢弃最旧条目。"""
        entry = {
            "ts": utc_now().isoformat() + "Z",
            "level": (level or "INFO").upper(),
            "text": text,
        }
        self.logs.append(entry)
        if len(self.logs) > _MAX_JOB_LOGS:
            del self.logs[: len(self.logs) - _MAX_JOB_LOGS]

    def to_dict(self, include_logs: bool = True) -> dict[str, Any]:
        payload = {
            "id": self.id,
            "state": self.state.value,
            "job": {
                "sources": [s.value for s in self.job.sources],
                "cities": self.job.cities,
                "keywords": self.job.keywords,
                "category": self.job.category,
                "subcategory": getattr(self.job, "subcategory", ""),
                "max_pages": self.job.max_pages,
                "enrich_detail": (
                    True
                    if getattr(self.job, "enrich_detail", None) is None
                    else bool(self.job.enrich_detail)
                ),
                "mode": getattr(self.job, "mode", "full"),
                "incremental_detail": bool(getattr(self.job, "incremental_detail", True)),
                "detail_batch_limit": int(getattr(self.job, "detail_batch_limit", 0) or 0),
                "detail_max_requests": getattr(self.job, "detail_max_requests", None),
                "pace_profile": getattr(self.job, "pace_profile", ""),
            },
            "created_at": self.created_at.isoformat() + "Z",
            "started_at": (self.started_at.isoformat() + "Z") if self.started_at else None,
            "finished_at": (self.finished_at.isoformat() + "Z") if self.finished_at else None,
            "error": self.error,
            "result": self._result_summary(),
            "log_count": len(self.logs),
            "manual_captcha_required": self.manual_captcha_required,
        }
        if include_logs:
            payload["logs"] = list(self.logs)
        if self.job.city_scopes is not None:
            payload["job"]["city_scopes"] = {
                source.value: cities for source, cities in self.job.city_scopes.items()
            }
        return payload

    def _result_summary(self) -> Optional[dict[str, Any]]:
        r = self.result
        if r is None:
            return None
        visible, hidden = _result_ledger_counts(r)
        stock = _result_stock_counts(r)
        return {
            "raw_count": r.raw_count,
            "show_count": r.show_count,
            "ledger_visible_count": visible,
            "ledger_hidden_count": hidden,
            "ledger_hidden_by_category": dict(r.ledger_hidden_by_category),
            "duplicate_count": stock[0] if stock else None,
            "new_count": stock[1] if stock else None,
            "db_rows_before": stock[2] if stock else None,
            "db_rows_after": stock[3] if stock else None,
            "db_visible_before": stock[4] if stock else None,
            "db_visible_after": stock[5] if stock else None,
            "by_source": r.by_source,
            "errors": [translate_task_error(err) for err in r.errors],
            "output_path": r.output_path,
        }


class CrawlJobManager:
    """进程内单例，串行执行采集任务。"""

    def __init__(self) -> None:
        self._jobs: dict[str, JobRecord] = {}
        self._active_id: Optional[str] = None
        self._lock = asyncio.Lock()

    def get(self, job_id: str) -> Optional[JobRecord]:
        return self._jobs.get(job_id)

    def list(self) -> list[JobRecord]:
        # 新任务在前
        return sorted(self._jobs.values(), key=lambda r: r.created_at, reverse=True)

    def _trim_completed_history(self) -> None:
        completed = sorted(
            (
                record
                for record in self._jobs.values()
                if record.id != self._active_id
                and record.state not in (JobState.PENDING, JobState.RUNNING)
            ),
            key=lambda record: record.created_at,
        )
        for record in completed[: max(0, len(completed) - _MAX_COMPLETED_JOBS)]:
            self._jobs.pop(record.id, None)

    @property
    def active(self) -> Optional[JobRecord]:
        if self._active_id is None:
            return None
        return self._jobs.get(self._active_id)

    @property
    def has_active_crawl(self) -> bool:
        active = self.active
        return active is not None and active.state in (
            JobState.PENDING,
            JobState.RUNNING,
        )

    async def submit(self, job: CrawlJob, config: Optional[AppConfig] = None) -> JobRecord:
        """提交一个采集任务。已有任务在跑时抛 RuntimeError。"""
        async with self._lock:
            active = self.active
            if active is not None and active.state in (JobState.PENDING, JobState.RUNNING):
                raise RuntimeError("已有采集任务在运行，请等待其完成或先取消")

            cfg = config or load_config()
            record = JobRecord(id=uuid.uuid4().hex, job=job)
            mode = str(getattr(job, "mode", "full") or "full").strip().lower()
            if mode == "resume_detail":
                batch_limit = int(getattr(job, "detail_batch_limit", 0) or 0)
                max_requests = getattr(job, "detail_max_requests", None)
                limit_parts = []
                if max_requests is not None and int(max_requests) > 0:
                    limit_parts.append(f"请求配额 {int(max_requests)} 次")
                elif max_requests == 0:
                    limit_parts.append("请求配额 不限")
                if batch_limit > 0:
                    limit_parts.append(f"最多 {batch_limit} 个项目")
                limit_text = " / ".join(limit_parts) if limit_parts else "按档位默认配额"
                pace_val = str(getattr(job, "pace_profile", "") or "safe")
                pace_labels = {
                    "safe": "超稳防封控",
                    "gentle": "稳妥",
                    "standard": "标准",
                }
                pace_label = pace_labels.get(pace_val, pace_val)
                record.append_log(
                    "INFO",
                    f"断点续采任务已提交：任务编号 {record.id[:8]}，大麦网待补详情续跑，"
                    f"{limit_text}，采集节拍 {pace_label}",
                )
            else:
                cities = "、".join(job.cities) if job.cities else "-"
                pages_label = "全部" if not job.max_pages or job.max_pages <= 0 else str(job.max_pages)
                category_label = job.category or "全部分类"
                subcategory_label = getattr(job, "subcategory", "") or ""
                category_label = (
                    f"{category_label}/{subcategory_label}" if subcategory_label else category_label
                )
                effective_enrich = (
                    bool(job.enrich_detail)
                    if getattr(job, "enrich_detail", None) is not None
                    else bool(getattr(getattr(cfg, "crawl", None), "enrich_detail", True))
                )
                detail_label = "开" if effective_enrich else "关"
                record.append_log(
                    "INFO",
                    f"任务已提交：任务编号 {record.id[:8]}，城市 {cities}，"
                    f"分类 {category_label}，页数 {pages_label}，详情补全 {detail_label}",
                )
            self._jobs[record.id] = record
            self._active_id = record.id
            self._trim_completed_history()
            task = asyncio.create_task(self._run(record, cfg))
            record._task = task
            task.add_done_callback(
                lambda done_task, rec=record: self._finalize_task(rec, done_task)
            )
            logger.info("crawl job submitted id=%s", record.id)
            return record

    def _mark_cancelled(self, record: JobRecord) -> None:
        if record.state in (JobState.PENDING, JobState.RUNNING):
            record.state = JobState.CANCELLED
            record.error = "任务已取消"
            if not any(
                (row.get("text") or "").startswith("任务已取消")
                for row in record.logs
            ):
                record.append_log("WARN", "任务已取消")
        if record.finished_at is None:
            record.finished_at = utc_now()
        if self._active_id == record.id:
            self._active_id = None
        self._trim_completed_history()

    def _finalize_task(self, record: JobRecord, task: asyncio.Task[Any]) -> None:
        """统一收尾：覆盖任务在进入 _run 协程体前即被取消或异常退出的情形。"""
        if record.state in (JobState.PENDING, JobState.RUNNING):
            if task.cancelled():
                self._mark_cancelled(record)
                logger.info("crawl job cancelled before start id=%s", record.id)
                return
            exc = task.exception()
            if exc is not None:
                record.state = JobState.FAILED
                record.error = translate_task_error(str(exc))
                record.append_log("ERROR", f"任务异常中断：{record.error}")
            else:
                record.state = JobState.FAILED
                record.error = "任务异常结束"
        if record.finished_at is None:
            record.finished_at = utc_now()
        if self._active_id == record.id:
            self._active_id = None
        self._trim_completed_history()

    async def cancel(self, job_id: str) -> bool:
        """取消一个进行中的任务。返回是否确实发起了取消。"""
        record = self._jobs.get(job_id)
        if record is None:
            return False
        if record.state not in (JobState.PENDING, JobState.RUNNING):
            return False
        record.append_log("WARN", "收到取消请求，正在停止采集…")
        task = record._task
        if task is None:
            self._mark_cancelled(record)
            return True
        was_pending = record.state is JobState.PENDING
        if not task.done():
            task.cancel()
            if was_pending:
                # 尚未进入 _run 协程体的任务取消后会立刻结束，无需等待浏览器清理，
                # 立即回收状态可防止后续提交被悬空的 PENDING 任务锁死。
                await asyncio.gather(task, return_exceptions=True)
        if task.done():
            self._finalize_task(record, task)
        return True

    async def shutdown(self) -> None:
        """服务退出前取消并等待活动任务，让 Playwright 的 finally 完成清理。"""
        record = self.active
        if record is None or record._task is None:
            return
        task = record._task

        if not task.done():
            record.append_log("WARN", "应用正在更新或退出，当前采集任务已停止")
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        self._finalize_task(record, task)

    async def _run(self, record: JobRecord, config: AppConfig) -> None:
        record.state = JobState.RUNNING
        record.started_at = utc_now()
        record.append_log("INFO", "开始采集：正在启动采集环境…")

        handler = _JobLogHandler(record)
        root = logging.getLogger()
        # 保证 captcha/crawler 的 INFO 能冒泡到 root（默认可能是 WARNING）
        touched: list[tuple[logging.Logger, int]] = []
        for name in (
            "captcha",
            "crawler",
            "app.services.crawl",
            "app.browser",
            "app.crawlers",
            "app.services.crawl_jobs",
        ):
            lg = logging.getLogger(name)
            touched.append((lg, lg.level))
            if lg.level == logging.NOTSET or lg.level > logging.INFO:
                lg.setLevel(logging.INFO)
        root.addHandler(handler)
        partial_sink: list[CrawlResult] = []
        sink_token = _partial_result_sink.set(partial_sink)
        try:
            result = await run_crawl(record.job, config)
            record.result = result
            visible_count, hidden_count = _result_ledger_counts(result)
            stock_counts = _result_stock_counts(result)
            stock_text = _stock_summary(result)
            stock_suffix = f"；{stock_text}" if stock_text else ""
            result_summary = (
                f"入库 {result.show_count} 条、台账可见 {visible_count} 条、"
                f"隐藏{_LEDGER_HIDDEN_LABEL} {hidden_count} 条"
            )
            if result.errors:
                has_persisted_results = result.raw_count > 0 or result.show_count > 0
                record.state = (
                    JobState.PARTIAL if has_persisted_results else JobState.FAILED
                )
                translated_errors = [translate_task_error(err) for err in result.errors]
                record.error = "；".join(translated_errors)
                for err in translated_errors:
                    # run_crawl normally logged "crawler failed: <err>" already. Only
                    # synthesize a row for alternate implementations that returned an
                    # error without logging it, so the console does not show duplicates.
                    if not any(
                        row.get("level") == "ERROR" and err in (row.get("text") or "")
                        for row in record.logs
                    ):
                        record.append_log("ERROR", err)
                if record.state is JobState.PARTIAL:
                    record.append_log(
                        "WARN",
                        f"采集部分完成：{result_summary} / 原始 {result.raw_count} 条"
                        f"{stock_suffix}",
                    )
                else:
                    record.append_log(
                        "ERROR",
                        f"采集失败：{result_summary} / 原始 {result.raw_count} 条"
                        f"{stock_suffix}",
                    )
            else:
                record.state = JobState.SUCCEEDED
                record.append_log(
                    "INFO",
                    f"采集完成：{result_summary} / 原始 {result.raw_count} 条"
                    f"{stock_suffix}",
                )
            if stock_counts is None:
                logger.info(
                    "crawl job done id=%s shows=%s ledger_visible=%s "
                    "ledger_hidden=%s errors=%s",
                    record.id,
                    result.show_count,
                    visible_count,
                    hidden_count,
                    len(result.errors),
                )
            else:
                logger.info(
                    "crawl job done id=%s shows=%s ledger_visible=%s "
                    "ledger_hidden=%s errors=%s duplicates=%s new=%s "
                    "db_before=%s db_after=%s "
                    "db_visible_before=%s db_visible_after=%s",
                    record.id,
                    result.show_count,
                    visible_count,
                    hidden_count,
                    len(result.errors),
                    *stock_counts,
                )
        except asyncio.CancelledError:
            record.state = JobState.CANCELLED
            record.error = "任务已取消"
            if partial_sink:
                cancelled_result = partial_sink[-1]
                record.result = cancelled_result
                visible_count, hidden_count = _result_ledger_counts(cancelled_result)
                stock_text = _stock_summary(cancelled_result)
                stock_suffix = f"；{stock_text}" if stock_text else ""
                if cancelled_result.raw_count > 0 or cancelled_result.show_count > 0:
                    record.append_log(
                        "WARN",
                        f"任务已取消（已保留落库数据：入库 {cancelled_result.show_count} 条、"
                        f"台账可见 {visible_count} 条、隐藏{_LEDGER_HIDDEN_LABEL} {hidden_count} 条 / "
                        f"原始 {cancelled_result.raw_count} 条{stock_suffix}）",
                    )
                else:
                    record.append_log("WARN", "任务已取消")
            else:
                record.append_log("WARN", "任务已取消")
            logger.info("crawl job cancelled id=%s", record.id)
            raise
        except Exception as exc:  # noqa: BLE001
            record.state = JobState.FAILED
            record.error = translate_task_error(str(exc))
            record.append_log("ERROR", f"任务异常中断：{record.error}")
            logger.exception("crawl job failed id=%s: %s", record.id, exc)
        finally:
            _partial_result_sink.reset(sink_token)
            root.removeHandler(handler)
            for lg, prev in touched:
                lg.setLevel(prev)
            record.finished_at = utc_now()
            if self._active_id == record.id:
                self._active_id = None
            self._trim_completed_history()


# 进程内单例
_manager: Optional[CrawlJobManager] = None


def get_job_manager() -> CrawlJobManager:
    global _manager
    if _manager is None:
        _manager = CrawlJobManager()
    return _manager


async def shutdown_job_manager() -> None:
    """FastAPI lifespan 使用；未创建管理器时不为关机额外创建实例。"""
    if _manager is not None:
        await _manager.shutdown()
