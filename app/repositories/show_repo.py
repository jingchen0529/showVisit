"""只读数据访问：从固定 SQLite 库查询已清洗的 Show 数据。

采集侧用 SqliteStorage 累积写入固定库（upsert），API 侧只读。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import orjson

from app.models import Show
from app.utils.show_visibility import LEDGER_HIDDEN_CATEGORIES


@dataclass
class ShowQuery:
    """列表查询条件。"""

    source: str | None = None
    city: str | None = None
    category: str | None = None
    status: str | None = None
    perf_state: str | None = None  # 演出状态: upcoming/ongoing/done/cancelled
    keyword: str | None = None  # 标题模糊
    date: str | None = None  # 采集日期单日（本地日历日 YYYY-MM-DD），按 crawled_at 过滤
    date_from: str | None = None  # 采集日期区间起（含当日），本地日历日
    date_to: str | None = None  # 采集日期区间止（含当日），本地日历日
    # 最近确认日期区间（含端点，本地日历日）：按 last_confirmed_at 过滤，
    # 与采集日期是两个独立维度，同传时取交集。
    confirmed_from: str | None = None
    confirmed_to: str | None = None
    # 是否仅筛选待补详情（True=仅待补详情，False=仅详情完整，None=不限）
    detail_pending: bool | None = None
    dedupe: bool = True  # collapse verified same-session channels; raw rows remain stored
    limit: int = 50
    offset: int = 0


# 允许排序的白名单列，避免 SQL 注入
_SORTABLE = {
    "start_time",
    "min_price",
    "max_price",
    "crawled_at",
    "normalized_at",
    "last_confirmed_at",
    "title",
}

# 演出状态 → 与今天（按日）比较的 SQL 运算符。
# 口径与 utils.showstate.performance_status 一致：
# cancelled 优先于时间判定；start_time 解析不出日期的记录不归入任何时间态。
_PERF_STATE_TIME_OP = {"upcoming": ">", "ongoing": "=", "done": "<"}

# 不对外展示的演出大类：这两类不属于台账口径，查询/导出/筛选项一律排除。
# 库里仍保留原始记录，只是查询层过滤，改动可逆。
_EXCLUDED_CATEGORIES = LEDGER_HIDDEN_CATEGORIES

_SQLITE_ID_CHUNK_SIZE = 300
_SHOW_UPDATE_FIELDS = {
    "url",
    "title",
    "subtitle",
    "category",
    "tags",
    "artists",
    "venue",
    "price",
    "status",
    "start_time",
    "end_time",
    "poster_url",
    "description",
    "extras",
}
_SHOW_UPDATE_NESTED_FIELDS = {"venue", "price", "extras"}


def _local_day_start_utc(day: str) -> str | None:
    """本地日历日的 00:00 → UTC naive ISO 串（与落库格式对齐）。解析失败返回 None。"""
    try:
        local_midnight = datetime.strptime(day, "%Y-%m-%d").astimezone()
    except ValueError:
        return None
    return local_midnight.astimezone(UTC).replace(tzinfo=None).isoformat()


def _local_day_range(
    day_from: str | None, day_to: str | None
) -> tuple[str | None, str | None]:
    """本地日历日区间（含端点）→ 时间列的 UTC 半开区间 [start, end)。

    时间列落库是 UTC，直接拿本地日期串比较会在 CST 的 00:00-08:00 漏计当天数据，
    所以两端都先按本地墙钟日界换算成 UTC。单侧留空即该侧无界；
    起止倒挂时自动交换，避免前端传反后查不出任何数据。
    """
    if day_from and day_to and day_from > day_to:
        day_from, day_to = day_to, day_from
    start = _local_day_start_utc(day_from) if day_from else None
    end = None
    if day_to:
        try:
            # 含右端点：取「次日 00:00」作为开区间上界。加天数用本地日历日再换算，
            # 而非在带时区的时间戳上加 24h，避免夏令时地区偏移一小时。
            next_day = (
                datetime.strptime(day_to, "%Y-%m-%d") + timedelta(days=1)
            ).strftime("%Y-%m-%d")
        except ValueError:
            next_day = None
        if next_day:
            end = _local_day_start_utc(next_day)
    return start, end


class ShowRepository:
    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        # 只读打开：库不存在时给出清晰错误
        if not self._db_path.exists():
            raise FileNotFoundError(
                f"数据库不存在: {self._db_path}，请先运行采集写入固定库"
            )
        conn = sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def exists(self) -> bool:
        if not self._db_path.exists():
            return False
        with self._connect() as conn:
            return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shows'").fetchone() is not None

    def stats(self) -> dict[str, int]:
        """统计数据：库内演出总数、今日新采集数、今日确认数。

        时间列在 SQLite 里是 naive UTC 的 ISO 串，而「今日」对客户来说是本地
        日历日，所以把本地当天的起止换算成 UTC 再按区间比较；直接拿本地日期
        串去比 UTC 日期串会在 CST 的 00:00-08:00 漏计当天数据。

        两个口径分开，别混：
        - today_shows 按 crawled_at，今天首次入库的行，与台账「采集日期=今天」一致；
        - today_confirmed_shows 按 last_confirmed_at，今天被抓到确认过的行（含历史
          行的重采确认），反映今天实际采了多少活，不影响台账归属。
        """
        if not self.exists():
            return {
                "total_shows": 0,
                "today_shows": 0,
                "today_confirmed_shows": 0,
            }

        start_local = datetime.now().astimezone().replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        # ISO 字符串按字典序比较即等价于时间序，去掉 tzinfo 与落库格式对齐
        start_utc = start_local.astimezone(UTC).replace(tzinfo=None).isoformat()
        end_utc = (
            (start_local + timedelta(days=1)).astimezone(UTC).replace(tzinfo=None).isoformat()
        )

        with self._connect() as conn:
            row_total = conn.execute("SELECT COUNT(*) AS n FROM shows").fetchone()
            total_shows = int(row_total["n"]) if row_total else 0

            row_today = conn.execute(
                "SELECT COUNT(*) AS n FROM shows "
                "WHERE crawled_at >= ? AND crawled_at < ?",
                (start_utc, end_utc),
            ).fetchone()
            today_shows = int(row_today["n"]) if row_today else 0

            # 迁移前的老行 last_confirmed_at 可能为 NULL，退回 crawled_at 判断
            row_confirmed = conn.execute(
                "SELECT COUNT(*) AS n FROM shows "
                "WHERE COALESCE(last_confirmed_at, crawled_at) >= ? "
                "AND COALESCE(last_confirmed_at, crawled_at) < ?",
                (start_utc, end_utc),
            ).fetchone()
            today_confirmed_shows = int(row_confirmed["n"]) if row_confirmed else 0

            return {
                "total_shows": total_shows,
                "today_shows": today_shows,
                "today_confirmed_shows": today_confirmed_shows,
            }

    def _build_where(self, q: ShowQuery) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if q.source:
            clauses.append("source = ?")
            params.append(q.source)
        if q.city and q.city.lower() not in ("all", "全部", ""):
            c = q.city.strip()
            c_clean = c.replace("中国", "").replace("市", "").replace("特别行政区", "").strip()
            if c_clean and c_clean != c:
                clauses.append("(city = ? OR city = ? OR city LIKE ?)")
                params.extend([c, c_clean, f"%{c_clean}%"])
            else:
                clauses.append("(city = ? OR city LIKE ?)")
                params.extend([c, f"%{c}%"])
        if q.category:
            clauses.append("category = ?")
            params.append(q.category)
        if q.status:
            clauses.append("status = ?")
            params.append(q.status)
        if q.perf_state:
            if q.perf_state == "cancelled":
                clauses.append("status = 'cancelled'")
            elif q.perf_state in _PERF_STATE_TIME_OP:
                op = _PERF_STATE_TIME_OP[q.perf_state]
                clauses.append(
                    "(status IS NULL OR status != 'cancelled') "
                    f"AND date(start_time) {op} date(?)"
                )
                params.append(datetime.now().strftime("%Y-%m-%d"))
        if q.keyword:
            clauses.append("title LIKE ?")
            params.append(f"%{q.keyword}%")
        # 采集日期过滤：支持单日（date）与区间（date_from / date_to，含端点）。
        # date 等价于 date_from == date_to == date；区间参数在同传时优先。
        # 口径固定为 crawled_at（首次采集时间）：一条演出永远只归属首采那一天，
        # 重采确认不会把历史行挪到今天，台账按日查询结果稳定。
        # 「今天确认过哪些」是另一个维度，走 confirmed_from / confirmed_to。
        start_utc, end_utc = _local_day_range(
            q.date_from or q.date, q.date_to or q.date
        )
        if start_utc:
            clauses.append("crawled_at >= ?")
            params.append(start_utc)
        if end_utc:
            clauses.append("crawled_at < ?")
            params.append(end_utc)
        # 最近确认日期过滤：独立维度，NULL（迁移前的老行）不落入任何确认区间。
        confirmed_start, confirmed_end = _local_day_range(
            q.confirmed_from, q.confirmed_to
        )
        if confirmed_start:
            clauses.append("last_confirmed_at >= ?")
            params.append(confirmed_start)
        if confirmed_end:
            clauses.append("last_confirmed_at < ?")
            params.append(confirmed_end)
        if q.detail_pending is True:
            clauses.append("json_extract(payload, '$.extras.detail_pending') = 1")
        elif q.detail_pending is False:
            clauses.append("COALESCE(json_extract(payload, '$.extras.detail_pending'), 0) != 1")
        # 排除不对外展示的大类（展览休闲 / 体育）；NULL 分类保留
        if _EXCLUDED_CATEGORIES:
            placeholders = ",".join("?" for _ in _EXCLUDED_CATEGORIES)
            clauses.append(
                f"(category IS NULL OR category NOT IN ({placeholders}))"
            )
            params.extend(_EXCLUDED_CATEGORIES)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        return where, params

    def count(self, q: ShowQuery) -> int:
        where, params = self._build_where(q)
        with self._connect() as conn:
            count = f"COUNT(DISTINCT {self._group_expr()})" if q.dedupe else "COUNT(*)"
            row = conn.execute(f"SELECT {count} AS n FROM shows{where}", params).fetchone()
            return int(row["n"])

    @staticmethod
    def _group_expr() -> str:
        return "COALESCE(NULLIF(json_extract(payload, '$.extras.event_group_id'), ''), id)"

    def _with_channels(self, conn: sqlite3.Connection, items: list[dict]) -> list[dict]:
        group_ids = list({s.get("extras", {}).get("event_group_id") for s in items} - {None, ""})
        groups: dict[str, list[dict]] = {}
        for start in range(0, len(group_ids), 300):
            chunk = group_ids[start:start + 300]
            marks = ",".join("?" for _ in chunk)
            for row in conn.execute(
                f"SELECT payload,crawled_at,last_confirmed_at FROM shows WHERE {self._group_expr()} IN ({marks}) ORDER BY source,id", chunk
            ):
                show = self._with_time_columns(row)
                key = show["extras"]["event_group_id"]
                groups.setdefault(key, []).append({k: show.get(k) for k in
                    ("id", "source", "source_id", "url", "title", "sessions", "price", "status", "crawled_at", "last_confirmed_at")})
        for item in items:
            offers = groups.get(item.get("extras", {}).get("event_group_id"), [])
            item["channel_offers"] = offers if len(offers) > 1 else []
        return items

    @staticmethod
    def _with_time_columns(row: sqlite3.Row) -> dict[str, Any]:
        """payload → dict，并用表列覆盖两个采集时间戳。

        payload 里的 crawled_at 是写入那一刻序列化进去的，重采改写内容时会被
        新抓取时间覆盖，和 shows.crawled_at 列（首采时间，upsert 刻意不覆盖）
        对不上；last_confirmed_at 更是只有列、payload 里没有。展示与导出都以
        列为准，避免台账上的采集时间跟按日期筛选的结果自相矛盾。
        """
        show = orjson.loads(row["payload"])
        show["crawled_at"] = row["crawled_at"]
        show["last_confirmed_at"] = row["last_confirmed_at"]
        return show

    def list_shows(
        self,
        q: ShowQuery,
        sort_by: str = "start_time",
        descending: bool = False,
    ) -> list[dict[str, Any]]:
        where, params = self._build_where(q)
        col = sort_by if sort_by in _SORTABLE else "start_time"
        order = "DESC" if descending else "ASC"
        if q.dedupe:
            sql = (
                "WITH ranked AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY "
                f"{self._group_expr()} ORDER BY "
                "CASE WHEN COALESCE(json_extract(payload,'$.extras.ticket_tier_count'),0)>0 "
                "THEN 0 ELSE 1 END, "
                "CASE WHEN source IN ('poly','daeyes') THEN 1 ELSE 0 END, "
                "COALESCE(json_extract(payload,'$.extras.detail_complete'),0) DESC, source,id) AS rn "
                f"FROM shows{where}) SELECT payload,crawled_at,last_confirmed_at FROM ranked WHERE rn=1 "
                f"ORDER BY {col} {order} NULLS LAST, id LIMIT ? OFFSET ?"
            )
        else:
            sql = (
                f"SELECT payload, crawled_at, last_confirmed_at FROM shows{where} "
                f"ORDER BY {col} {order} NULLS LAST, id LIMIT ? OFFSET ?"
            )
        params = [*params, q.limit, q.offset]
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return self._with_channels(conn, [self._with_time_columns(r) for r in rows])

    def iter_for_export(
        self, q: ShowQuery, ids: list[str] | None = None
    ) -> list[dict[str, Any]]:
        """导出用：不分页。

        - ids 非空时：只导出这些 id（前端勾选导出），忽略筛选条件。
        - ids 为空/None 时：导出全部匹配筛选条件的记录。
        """
        if ids:
            # 用占位符批量 IN 查询，保序：按前端勾选顺序返回
            placeholders = ",".join("?" for _ in ids)
            sql = (
                "SELECT id, payload, crawled_at, last_confirmed_at FROM shows "
                f"WHERE id IN ({placeholders})"
            )
            with self._connect() as conn:
                rows = conn.execute(sql, list(ids)).fetchall()
            by_id = {r["id"]: self._with_time_columns(r) for r in rows}
            selected = [by_id[i] for i in ids if i in by_id]
            if q.dedupe:
                unique = {}
                for item in selected:
                    key = item.get("extras", {}).get("event_group_id") or item["id"]
                    unique.setdefault(key, item)
                selected = list(unique.values())
            with self._connect() as conn:
                return self._with_channels(conn, selected)

        if q.dedupe:
            from dataclasses import replace
            return self.list_shows(replace(q, limit=2_147_483_647, offset=0))
        where, params = self._build_where(q)
        sql = (
            f"SELECT payload, crawled_at, last_confirmed_at FROM shows{where} "
            "ORDER BY start_time ASC NULLS LAST"
        )
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._with_time_columns(r) for r in rows]

    def preview_clear(
        self,
        q: ShowQuery,
        *,
        scope: str,
        ids: list[str] | None = None,
    ) -> dict[str, int]:
        """计算清除操作真实影响范围（去重场次数、渠道演出行数、连带原始记录数）。

        与 delete_shows / clear_data 共用同一过滤条件和 raw_items 回收判定，
        确保前端确认弹窗展示的删除范围与执行结果完全一致。
        """
        counts = {"events": 0, "channel_rows": 0, "raw_items": 0}
        if not self.exists():
            return counts
        with self._connect() as conn:
            group_expr = self._group_expr()
            if scope == "all":
                row = conn.execute(
                    f"SELECT COUNT(DISTINCT {group_expr}) AS events, COUNT(*) AS rows FROM shows"
                ).fetchone()
                counts["events"] = int(row["events"]) if row else 0
                counts["channel_rows"] = int(row["rows"]) if row else 0
                try:
                    raw_row = conn.execute("SELECT COUNT(*) AS n FROM raw_items").fetchone()
                    counts["raw_items"] = int(raw_row["n"]) if raw_row else 0
                except sqlite3.OperationalError:
                    counts["raw_items"] = 0
                return counts

            if scope == "selected":
                selected_ids = list(dict.fromkeys(i for i in (ids or []) if i))
                if not selected_ids:
                    return counts
                matched_ids: set[str] = set()
                matched_groups: set[str] = set()
                pairs: set[tuple[str, str]] = set()
                for start in range(0, len(selected_ids), _SQLITE_ID_CHUNK_SIZE):
                    chunk = selected_ids[start : start + _SQLITE_ID_CHUNK_SIZE]
                    placeholders = ",".join("?" for _ in chunk)
                    rows = conn.execute(
                        f"SELECT id, source, source_id, {group_expr} AS grp "
                        f"FROM shows WHERE id IN ({placeholders})",
                        chunk,
                    ).fetchall()
                    for r in rows:
                        matched_ids.add(str(r["id"]))
                        matched_groups.add(str(r["grp"]))
                        pairs.add((str(r["source"]), str(r["source_id"])))
                counts["events"] = len(matched_groups)
                counts["channel_rows"] = len(matched_ids)
                for source, source_id in pairs:
                    siblings = conn.execute(
                        "SELECT id FROM shows WHERE source = ? AND source_id = ?",
                        (source, source_id),
                    ).fetchall()
                    if any(str(s["id"]) not in matched_ids for s in siblings):
                        continue
                    try:
                        raw_row = conn.execute(
                            "SELECT COUNT(*) AS n FROM raw_items "
                            "WHERE source = ? AND source_id = ?",
                            (source, source_id),
                        ).fetchone()
                        counts["raw_items"] += int(raw_row["n"]) if raw_row else 0
                    except sqlite3.OperationalError:
                        pass
                return counts

            where, params = self._build_where(q)
            rows = conn.execute(
                f"SELECT id, source, source_id, {group_expr} AS grp FROM shows{where}",
                params,
            ).fetchall()
            matched_ids = {str(r["id"]) for r in rows}
            counts["events"] = len({str(r["grp"]) for r in rows})
            counts["channel_rows"] = len(rows)
            pairs = {(str(r["source"]), str(r["source_id"])) for r in rows}
            for source, source_id in pairs:
                siblings = conn.execute(
                    "SELECT id FROM shows WHERE source = ? AND source_id = ?",
                    (source, source_id),
                ).fetchall()
                if any(str(s["id"]) not in matched_ids for s in siblings):
                    continue
                try:
                    raw_row = conn.execute(
                        "SELECT COUNT(*) AS n FROM raw_items "
                        "WHERE source = ? AND source_id = ?",
                        (source, source_id),
                    ).fetchone()
                    counts["raw_items"] += int(raw_row["n"]) if raw_row else 0
                except sqlite3.OperationalError:
                    pass
            return counts

    def delete_shows(
        self, q: ShowQuery, ids: list[str] | None = None
    ) -> dict[str, int]:
        """按范围删除演出（勾选的 ids 或筛选条件），并连带删除对应的 raw_items。

        - ids 非空：只删这些 id（前端勾选清除），忽略筛选条件。
        - ids 为空：删全部匹配筛选条件的记录。
        crawl_runs 采集历史属全局记录、非单条演出产物，此处保留（整库清空走 clear_data）。
        返回 {"shows": n, "raw_items": m}。库不存在时返回全 0。
        """
        counts = {"shows": 0, "raw_items": 0}
        if not self._db_path.exists():
            return counts
        with self._get_db_conn_rw() as conn:
            # 先定位目标演出的 (source, source_id)，用于连带清对应 raw_items
            if ids:
                selected_ids = list(dict.fromkeys(i for i in ids if i))
                rows = []
                for start in range(0, len(selected_ids), _SQLITE_ID_CHUNK_SIZE):
                    chunk = selected_ids[start : start + _SQLITE_ID_CHUNK_SIZE]
                    placeholders = ",".join("?" for _ in chunk)
                    rows.extend(
                        conn.execute(
                            f"SELECT source, source_id FROM shows "
                            f"WHERE id IN ({placeholders})",
                            chunk,
                        ).fetchall()
                    )
                    conn.execute(
                        f"DELETE FROM shows WHERE id IN ({placeholders})",
                        chunk,
                    )
            else:
                where, params = self._build_where(q)
                rows = conn.execute(
                    f"SELECT source, source_id FROM shows{where}", params
                ).fetchall()
                conn.execute(f"DELETE FROM shows{where}", params)
            pairs = {(r["source"], r["source_id"]) for r in rows}
            counts["shows"] = len(rows)
            # 仅当同一项目已无任何场次行时，才连带删除 source + source_id 对应 raw。
            for source, source_id in pairs:
                sibling = conn.execute(
                    "SELECT 1 FROM shows WHERE source = ? AND source_id = ? LIMIT 1",
                    (source, source_id),
                ).fetchone()
                if sibling is not None:
                    continue
                cur = conn.execute(
                    "DELETE FROM raw_items WHERE source = ? AND source_id = ?",
                    (source, source_id),
                )
                if cur.rowcount and cur.rowcount > 0:
                    counts["raw_items"] += cur.rowcount
            conn.commit()
            # 释放已删除数据占用的磁盘空间
            conn.execute("VACUUM")
        return counts

    def update_show(
        self, show_id: str, patch: dict[str, Any]
    ) -> dict[str, Any] | None:
        """合并并校验一条演出更新，同时同步 payload 与查询索引列。"""
        unknown = set(patch) - _SHOW_UPDATE_FIELDS
        if unknown:
            raise ValueError(f"不可修改字段: {', '.join(sorted(unknown))}")
        if not self._db_path.exists():
            return None

        conn = self._get_db_conn_rw()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT payload FROM shows WHERE id = ?", (show_id,)
            ).fetchone()
            if row is None:
                conn.rollback()
                return None

            merged = orjson.loads(row["payload"])
            for key, value in patch.items():
                if key in _SHOW_UPDATE_NESTED_FIELDS and isinstance(value, dict):
                    current = merged.get(key)
                    current = current if isinstance(current, dict) else {}
                    merged[key] = {**current, **value}
                else:
                    merged[key] = value

            show = Show.model_validate(merged)
            if "price" in patch:
                show.extras["price_edited"] = True
                show.extras["session_price_missing"] = False
            from app.pipeline.dedupe import event_group_id, available_single_prices
            show.extras["event_group_id"] = event_group_id(show)
            show.extras.update(available_single_prices(show))
            payload = show.model_dump(mode="json")
            conn.execute(
                """
                UPDATE shows SET
                    title = ?, city = ?, venue_name = ?, category = ?, status = ?,
                    min_price = ?, max_price = ?, start_time = ?, url = ?,
                    poster_url = ?, payload = ?, normalized_at = ?
                WHERE id = ?
                """,
                (
                    show.title,
                    show.venue.city,
                    show.venue.name,
                    show.category,
                    show.status.value,
                    show.price.min_price,
                    show.price.max_price,
                    show.start_time.isoformat() if show.start_time else None,
                    show.url,
                    show.poster_url,
                    orjson.dumps(payload).decode(),
                    show.normalized_at.isoformat(),
                    show_id,
                ),
            )
            conn.commit()
            return payload
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def clear_data(self) -> dict[str, int]:
        """清空采集数据：shows / raw_items / crawl_runs 三张表。

        保留 cities 主表（预设城市）与设置，只删采集产物。
        返回各表删除前的行数，供前端提示。库不存在时返回全 0。
        """
        counts = {"shows": 0, "raw_items": 0, "crawl_runs": 0}
        if not self._db_path.exists():
            return counts
        with self._get_db_conn_rw() as conn:
            for table in counts:
                try:
                    row = conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
                    counts[table] = int(row["n"])
                    conn.execute(f"DELETE FROM {table}")
                except sqlite3.OperationalError:
                    # 表不存在（老库）时跳过
                    pass
            # 回收 autoincrement 计数，避免 id 无限增长
            try:
                conn.execute(
                    "DELETE FROM sqlite_sequence WHERE name IN ('raw_items','crawl_runs')"
                )
            except sqlite3.OperationalError:
                pass
            conn.commit()
            # 释放已删除数据占用的磁盘空间
            conn.execute("VACUUM")
        return counts

    def get_show(self, show_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload, crawled_at, last_confirmed_at FROM shows WHERE id = ?",
                (show_id,),
            ).fetchone()
            return self._with_channels(conn, [self._with_time_columns(row)])[0] if row else None

    def _get_db_conn_rw(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        from app.repositories.storage.sqlite_store import _SCHEMA
        conn.executescript(_SCHEMA)
        conn.commit()
        return conn

    def facets(self) -> dict[str, list[str]]:
        """筛选项：从数据库获取 cities 基础主数据以及可用的 source / category / status 取值。"""
        out: dict[str, list[str]] = {"source": [], "city": [], "category": [], "status": []}
        # 确保数据库文件与 cities 主表建表与数据 seed 成功
        try:
            with self._get_db_conn_rw() as rw_conn:
                from app.core.cities import seed_platform_metadata
                seed_platform_metadata(rw_conn)
        except Exception:
            pass

        if not self._db_path.exists():
            return out

        with self._connect() as conn:
            for field in ("source", "category", "status"):
                try:
                    rows = conn.execute(
                        f"SELECT DISTINCT {field} AS v FROM shows "
                        f"WHERE {field} IS NOT NULL AND {field} != '' ORDER BY {field}"
                    ).fetchall()
                    out[field] = [r["v"] for r in rows]
                except Exception:
                    out[field] = []

            # 预设平台：大麦、猫眼、秀动即使暂时无数据也可筛选。
            from app.core.source_catalog import SOURCE_LABELS
            for s in SOURCE_LABELS:
                if s not in out["source"]:
                    out["source"].append(s)

            # 分类下拉同样排除不对外的大类，与查询/导出口径一致
            out["category"] = [
                c for c in out["category"] if c not in _EXCLUDED_CATEGORIES
            ]

            # 核心：从数据库 cities 表读取全量预设城市
            cities_list: list[str] = []
            try:
                c_rows = conn.execute(
                    "SELECT MIN(sort_order) AS so, name FROM cities GROUP BY name ORDER BY so, name"
                ).fetchall()
                cities_list = [r["name"] for r in c_rows]
            except Exception:
                pass

            # 动态补齐 shows 数据中真实存在但不在预设表里的城市
            try:
                d_rows = conn.execute(
                    "SELECT DISTINCT city AS v FROM shows WHERE city IS NOT NULL AND city != ''"
                ).fetchall()
                existing = set(cities_list)
                for r in d_rows:
                    v = r["v"]
                    if v and v not in existing:
                        cities_list.append(v)
                        existing.add(v)
            except Exception:
                pass

            out["city"] = cities_list
        return out
