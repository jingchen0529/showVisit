"""桌面和管理端共用的只读旧库读取、分批及对账规则。"""

from __future__ import annotations

import sqlite3
from collections.abc import Container, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

import orjson

from app.models import CrawlJob, PriceRange, RawShowItem, Show, ShowSession, TicketTier, Venue

TABLES = {"raw_items": "raw", "shows": "shows", "crawl_runs": "runs"}
_DETAIL_FIELDS = frozenset("""
    detail_complete detail_enriched detail_pending ticket_sessions_requested
    ticket_sessions_fetched ticket_sessions_failed dropped_invalid_sessions
    session_count ticket_tier_count calendar_date_count calendar_dates_fetched
    status_raw start_time_raw project_price_raw project_min_price project_max_price
    price_raw price_ladder price_unavailable price_unavailable_reason price_edited
    session_price_missing has_explicit_sessions subcategory troupe organizer conductor
    program norm_venue district group_city organizer_city hk_mo_tw holiday troupe_attr
    event_group_id price_basis available_single_min_price available_single_max_price
""".split())


def _fields(data: Any, keys: Container[str]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if k in keys} if isinstance(data, dict) else {}


def _public_url(url: str) -> str:
    try:
        if url.startswith("//"):
            url = "https:" + url
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or parts.username is not None:
            return ""
        query = [(k, v) for k, v in parse_qsl(parts.query) if k.lower() in {
            "id", "itemid", "projectid", "showid", "productid", "performanceid", "cityid",
        }]
        return parts._replace(query=urlencode(query), fragment="").geturl()
    except ValueError:
        return ""


def _public_detail(data: Any) -> dict[str, Any]:
    detail = _fields(data, _DETAIL_FIELDS)
    if not isinstance(data, dict):
        return detail
    for key in ("performers", "organizers", "pictures"):
        if isinstance(data.get(key), list):
            items = [v for v in data[key] if isinstance(v, str)]
            if key == "pictures":
                items = [url for v in items if (url := _public_url(v))]
            detail[key] = items
    return detail


def migration_payload(table: str, data: Any) -> dict[str, Any] | None:
    """只提取迁移用的业务字段。原始网页、请求头、错误详情、个人路径保留在旧库。"""
    if not isinstance(data, dict):
        return None
    if table == "crawl_runs":
        record = _fields(data, {
            "started_at", "finished_at", "raw_count", "show_count", "ledger_visible_count",
            "ledger_hidden_count", "duplicate_count", "db_rows_before", "db_rows_after",
        })
        if isinstance(data.get("job"), dict):
            record["job"] = _fields(data["job"], CrawlJob.model_fields)
        return record
    if table == "shows":
        result = _fields(data, Show.model_fields)
        if isinstance(result.get("price"), dict):
            result["price"] = _fields(result["price"], PriceRange.model_fields)
        if isinstance(result.get("venue"), dict):
            result["venue"] = _fields(result["venue"], Venue.model_fields)
        result["extras"] = _public_detail(data.get("extras"))
        sessions_key = "sessions"
    else:
        result = _fields(data, RawShowItem.model_fields)
        raw = _fields(data.get("raw_payload"), {"detail"})
        result["raw_payload"] = {"detail": _public_detail(raw.get("detail"))}
        sessions_key = "sessions_raw"
    for field in ("url", "poster_url"):
        if isinstance(result.get(field), str):
            result[field] = _public_url(result[field])
    if isinstance(result.get(sessions_key), list):
        sessions = []
        for row in result[sessions_key]:
            if not isinstance(row, dict):
                return None
            session = _fields(row, ShowSession.model_fields.keys() | {"id"})
            if isinstance(row.get("ticket_tiers"), list):
                session["ticket_tiers"] = [
                    _fields(tier, TicketTier.model_fields) for tier in row["ticket_tiers"]
                ]
            sessions.append(session)
        result[sessions_key] = sessions
    return result


def open_readonly_sqlite(db_path: Path) -> sqlite3.Connection:
    with db_path.open("rb") as f:
        if f.read(16) != b"SQLite format 3\x00":
            raise ValueError("无效的 SQLite 数据库文件（文件头校验失败）")
    conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def inspect_sqlite_file(db_path: Path) -> dict[str, Any]:
    result = {
        "exists": db_path.is_file(),
        "path": str(db_path),
        "file_size_bytes": 0,
        "has_last_confirmed_at": False,
        **dict.fromkeys(TABLES, 0),
    }
    if not result["exists"]:
        return result
    with closing(open_readonly_sqlite(db_path)) as conn:
        tables = _tables(conn)
        for table in TABLES:
            if table in tables:
                result[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        result["file_size_bytes"] = db_path.stat().st_size
        result["has_last_confirmed_at"] = any(
            col[1] == "last_confirmed_at" for col in conn.execute("PRAGMA table_info(shows)")
        )
    return result


def iter_sqlite_migration_batches(
    db_path: Path, *, batch_size: int = 120
) -> Iterator[dict[str, list[dict[str, Any]]]]:
    """同项目场次不拆批。损坏行也保留一个空载荷用于计数，不发送损坏的原文。"""
    batch_size = max(10, min(int(batch_size), 500))
    with closing(open_readonly_sqlite(db_path)) as conn:
        conn.execute("BEGIN")
        tables = _tables(conn)
        for table in TABLES:
            if table not in tables:
                continue
            if table == "shows":
                columns = {r[1] for r in conn.execute("PRAGMA table_info(shows)")}
                confirmed = "last_confirmed_at" if "last_confirmed_at" in columns else "crawled_at"
                sql = (
                    f"SELECT id, source, source_id, payload, crawled_at, {confirmed} AS last_confirmed_at "
                    "FROM shows ORDER BY source, source_id, id"
                )
            else:
                stamp = "created_at" if table == "crawl_runs" else "crawled_at"
                sql = f"SELECT id, payload, {stamp} FROM {table} ORDER BY id"
            rows = []
            previous = None
            for row in conn.execute(sql):
                key = (row["source"], row["source_id"]) if table == "shows" else None
                if len(rows) >= batch_size and (key is None or key != previous):
                    yield {name: rows if name == table else [] for name in TABLES}
                    rows = []
                previous = key
                try:
                    payload = orjson.loads(row["payload"])
                except (orjson.JSONDecodeError, TypeError):
                    payload = None
                record = {"source_row": str(row["id"]), "payload": migration_payload(table, payload)}
                if table == "crawl_runs":
                    record["created_at"] = row["created_at"]
                else:
                    record["crawled_at"] = row["crawled_at"]
                    if table == "shows":
                        record["last_confirmed_at"] = row["last_confirmed_at"] or row["crawled_at"]
                rows.append(record)
            if rows:
                yield {name: rows if name == table else [] for name in TABLES}


def empty_migration_summary() -> dict[str, int]:
    return dict.fromkeys((
        "shows_received", "shows_inserted", "shows_updated", "shows_unchanged",
        "shows_protected", "shows_invalid", "raw_received", "raw_written",
        "raw_protected", "raw_invalid", "runs_received", "runs_inserted",
        "runs_skipped", "runs_invalid", "manual_prices", "conflicts",
    ), 0)


def merge_summary(total: dict[str, int], part: dict[str, int]) -> dict[str, int]:
    for key in total:
        total[key] += int(part.get(key, 0))
    return total


def invalid_count(summary: dict[str, int]) -> int:
    return sum(summary.get(f"{prefix}_invalid", 0) for prefix in TABLES.values())


def check_receipt(counts: dict[str, int], summary: dict[str, int]) -> None:
    """同一行演出可拆出多场，按源行核对接收数，再核对处理结果下限。"""
    for table, prefix in TABLES.items():
        if counts[table] != summary.get(f"{prefix}_received"):
            raise RuntimeError(f"迁移回执与本地 {table} 数量不符，请重新核对补传")
    outcomes = sum(summary.get(f"shows_{k}", 0) for k in (
        "inserted", "updated", "unchanged", "protected", "invalid",
    ))
    raw = sum(summary.get(f"raw_{k}", 0) for k in ("written", "protected", "invalid"))
    runs = sum(summary.get(f"runs_{k}", 0) for k in ("inserted", "skipped", "invalid"))
    if outcomes < counts["shows"] or counts["raw_items"] != raw or counts["crawl_runs"] != runs:
        raise RuntimeError("迁移处理结果不完整，请重新核对补传")
