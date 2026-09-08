"""统一时钟 —— 全库时间戳的唯一来源。

落库契约：`crawled_at` / `normalized_at` / `started_at` 等时间列在 SQLite 里是 TEXT，
存的是 **naive UTC** 的 ISO 串（形如 `2026-08-12T08:00:20.085697`，没有时区后缀）。
查询侧靠字典序做范围比较与排序（见 app/repositories/show_repo.py 的
`_local_day_start_utc` / `_crawled_at_range`），依赖的正是这个无后缀格式。

所以这里刻意 `.replace(tzinfo=None)`，而不是直接返回 `datetime.now(UTC)`：
带上 `+00:00` 后缀后，`'+'`(0x2B) 会排在 `'.'`(0x2E) 之前，新写入的行与库里既有的
naive 串混排就会错乱，`crawled_at >= ?` 的区间统计也跟着失真。

`utc_now()` 与 Python 3.12 起废弃的 `datetime.utcnow()` 逐位等价，只是不触发
DeprecationWarning。真要迁到 tz-aware，得连查询侧比较串与历史数据一起迁移。
"""

from __future__ import annotations

from datetime import UTC, datetime


def utc_now() -> datetime:
    """当前 UTC 时间，naive（tzinfo 为 None）—— 等价于废弃的 `datetime.utcnow()`。"""
    return datetime.now(UTC).replace(tzinfo=None)
