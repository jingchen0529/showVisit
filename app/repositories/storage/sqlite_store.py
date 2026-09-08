"""SQLite 存储（统一 Show + 原始 JSON）。"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any

import orjson

from app.core.cities import seed_platform_metadata
from app.models import CrawlResult, RawShowItem, Show
from app.pipeline.normalize import split_show_by_sessions
from app.repositories.storage.base import Storage, cleanup_staged, stage_bytes
from app.utils.show_visibility import LEDGER_HIDDEN_CATEGORIES

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS shows (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    title TEXT NOT NULL,
    city TEXT,
    venue_name TEXT,
    category TEXT,
    status TEXT,
    min_price REAL,
    max_price REAL,
    start_time TEXT,
    url TEXT,
    poster_url TEXT,
    payload TEXT NOT NULL,
    crawled_at TEXT,
    normalized_at TEXT,
    last_confirmed_at TEXT
);

CREATE TABLE IF NOT EXISTS raw_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    source_id TEXT,
    title TEXT,
    payload TEXT NOT NULL,
    crawled_at TEXT
);

CREATE TABLE IF NOT EXISTS crawl_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    payload TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

"""

_PROJECT_KEY_CHUNK_SIZE = 300


def _project_key_chunks(
    keys: list[tuple[str, str]],
) -> list[list[tuple[str, str]]]:
    return [
        keys[index : index + _PROJECT_KEY_CHUNK_SIZE]
        for index in range(0, len(keys), _PROJECT_KEY_CHUNK_SIZE)
    ]


def migrate_shows_schema(conn: sqlite3.Connection) -> None:
    """shows 表存量迁移：补 last_confirmed_at 列并回填。

    回填口径：优先取 raw_items 里该项目最近一次被抓到的时间（最近确认）；
    raw_items 未覆盖的行退回首采 crawled_at。幂等：无表或列已存在直接跳过。
    """
    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    if "shows" not in tables:
        return
    columns = {row[1] for row in conn.execute("PRAGMA table_info(shows)")}
    if "last_confirmed_at" in columns:
        return
    conn.execute("ALTER TABLE shows ADD COLUMN last_confirmed_at TEXT")
    conn.execute(
        """
        UPDATE shows SET last_confirmed_at = COALESCE(
            (SELECT MAX(r.crawled_at) FROM raw_items r
              WHERE r.source = shows.source AND r.source_id = shows.source_id),
            crawled_at
        )
        """
    )
    conn.commit()
    logger.info("sqlite schema migrated: shows.last_confirmed_at added and backfilled")


class SqliteStorage(Storage):
    def __init__(self, root: Path, db_path: Path | None = None) -> None:
        self._root = root
        self._root.mkdir(parents=True, exist_ok=True)
        # db_path 显式指定时用固定库（前端/API 持久查询），否则落在 run 目录里
        self._db_path = Path(db_path) if db_path else self._root / "daxi.sqlite3"
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._db_path)
        self._conn.executescript(_SCHEMA)
        self._conn.commit()
        migrate_shows_schema(self._conn)
        seed_platform_metadata(self._conn)
        # 本实例（= 一次采集任务）写过的演出行，以及其中写入前库里就已有的那些。
        # 供 count_preexisting_rows 区分"重采到的老数据"与"本次新增"。
        self._written_show_ids: set[str] = set()
        self._preexisting_show_ids: set[str] = set()
        self._pending_written: set[str] = set()
        self._pending_preexisting: set[str] = set()

    @property
    def db_path(self) -> Path:
        return self._db_path

    @property
    def root(self) -> Path:
        return self._root

    @staticmethod
    def _raw_session_quality(payload: str | bytes | dict) -> tuple[int, bool, int]:
        try:
            data = orjson.loads(payload) if not isinstance(payload, dict) else payload
        except (orjson.JSONDecodeError, TypeError):
            return (0, False, 0)
        sessions = data.get("sessions_raw") if isinstance(data, dict) else []
        sessions = sessions if isinstance(sessions, list) else []
        tier_count = 0
        for session in sessions:
            tiers = session.get("ticket_tiers") if isinstance(session, dict) else []
            tier_count += len(tiers) if isinstance(tiers, list) else 0
        detail = (data.get("raw_payload") or {}).get("detail") if isinstance(data, dict) else {}
        detail = detail if isinstance(detail, dict) else {}
        complete = bool(detail.get("detail_complete", bool(sessions)))
        return (len(sessions), complete, tier_count)

    @staticmethod
    def _show_payload_quality(payloads: list[str]) -> tuple[int, bool, bool, int]:
        enriched = False
        complete = False
        tier_count = 0
        for payload in payloads:
            try:
                data = orjson.loads(payload)
            except (orjson.JSONDecodeError, TypeError):
                continue
            extras = data.get("extras") if isinstance(data, dict) else {}
            extras = extras if isinstance(extras, dict) else {}
            enriched = enriched or bool(extras.get("detail_enriched"))
            complete = complete or bool(extras.get("detail_complete"))
            sessions = data.get("sessions") if isinstance(data, dict) else []
            for session in sessions if isinstance(sessions, list) else []:
                tiers = session.get("ticket_tiers") if isinstance(session, dict) else []
                tier_count += len(tiers) if isinstance(tiers, list) else 0
        return (len(payloads), enriched, complete, tier_count)

    def _prepare_raw_db(
        self,
        conn: sqlite3.Connection,
        items: list[RawShowItem],
    ) -> tuple[
        list[RawShowItem],
        dict[tuple[str, str], str],
        set[tuple[str, str]],
    ]:
        # 同一批内也先去重。旧实现只先 DELETE 再批量 INSERT；若批次本身含
        # 4 个相同项目，仍会一次插入 4 行。
        seen: set[tuple[str, str]] = set()
        unique_reversed: list[RawShowItem] = []
        for item in reversed(items):
            if item.source_id:
                key = (item.source.value, item.source_id)
                if key in seen:
                    continue
                seen.add(key)
            unique_reversed.append(item)
        unique_items = list(reversed(unique_reversed))
        existing_raw: dict[tuple[str, str], str] = {}
        keys = [
            (item.source.value, item.source_id)
            for item in unique_items
            if item.source_id
        ]
        for chunk in _project_key_chunks(keys):
            conditions = " OR ".join(
                "(source = ? AND source_id = ?)" for _ in chunk
            )
            params = [value for key in chunk for value in key]
            rows = conn.execute(
                "SELECT id, source, source_id, payload FROM raw_items "
                f"WHERE {conditions} ORDER BY id DESC",
                params,
            )
            for _row_id, source, source_id, payload in rows:
                existing_raw.setdefault((str(source), str(source_id)), str(payload))

        protected_keys: set[tuple[str, str]] = set()
        for item in unique_items:
            key = (item.source.value, item.source_id)
            old_payload = existing_raw.get(key)
            if old_payload:
                old_count, _old_complete, old_tiers = self._raw_session_quality(old_payload)
                new_payload = item.model_dump(mode="json")
                new_count, new_complete, new_tiers = self._raw_session_quality(new_payload)
                if old_count > 0 and new_count == 0:
                    logger.warning(
                        "keep existing raw detail source=%s source_id=%s old_sessions=%s "
                        "new_sessions=0",
                        item.source.value,
                        item.source_id,
                        old_count,
                    )
                    protected_keys.add(key)
                    continue
                if old_count > new_count and not new_complete:
                    logger.warning(
                        "keep existing raw detail source=%s source_id=%s old_sessions=%s "
                        "new_sessions=%s new_complete=false",
                        item.source.value,
                        item.source_id,
                        old_count,
                        new_count,
                    )
                    protected_keys.add(key)
                    continue
                if old_tiers > new_tiers and not new_complete:
                    logger.warning(
                        "keep existing raw detail source=%s source_id=%s old_tiers=%s "
                        "new_tiers=%s new_complete=false",
                        item.source.value,
                        item.source_id,
                        old_tiers,
                        new_tiers,
                    )
                    protected_keys.add(key)
                    continue
        return unique_items, existing_raw, protected_keys

    def _apply_raw_db(
        self,
        conn: sqlite3.Connection,
        items: list[RawShowItem],
        existing_raw: dict[tuple[str, str], str],
        blocked_keys: set[tuple[str, str]],
    ) -> list[RawShowItem]:
        accepted_items: list[RawShowItem] = []
        actual_items: list[RawShowItem] = []
        for item in items:
            key = (item.source.value, item.source_id)
            if key in blocked_keys:
                old_payload = existing_raw.get(key)
                if old_payload is not None:
                    actual_items.append(
                        RawShowItem.model_validate(orjson.loads(old_payload))
                    )
                continue
            accepted_items.append(item)
            actual_items.append(item)
        rows = [
            (
                i.source.value,
                i.source_id,
                i.title,
                orjson.dumps(i.model_dump(mode="json")).decode(),
                i.crawled_at.isoformat() if i.crawled_at else None,
            )
            for i in accepted_items
        ]
        # 去重：raw_items 原来是纯 INSERT，每次采集无脑追加，同一 (source, source_id)
        # 会重复堆积、库无限膨胀。改为「先删同键旧行再插」，与 shows 的 upsert 口径一致。
        # source_id 为空的条目无法判重，保持原样直接插入。
        keyed = [(s, sid) for s, sid, *_ in rows if sid]
        if keyed:
            conn.executemany(
                "DELETE FROM raw_items WHERE source = ? AND source_id = ?",
                keyed,
            )
        conn.executemany(
            "INSERT INTO raw_items (source, source_id, title, payload, crawled_at) VALUES (?,?,?,?,?)",
            rows,
        )
        return actual_items

    def _prepare_shows_db(
        self,
        conn: sqlite3.Connection,
        shows: list[Show],
    ) -> tuple[
        list[Show],
        dict[str, str],
        dict[tuple[str, str], list[str]],
        set[tuple[str, str]],
    ]:
        # 存储边界再兜底一次：调用方即使传入尚未拆分的聚合 Show，也必须按
        # sessions 展开，不能把“接口返回一次”误当成“一条展示记录”。
        split_shows: list[Show] = []
        for show in shows:
            if show.sessions:
                split_shows.extend(split_show_by_sessions(show))
            else:
                split_shows.append(show)
        shows = split_shows
        incoming_by_key: dict[tuple[str, str], list[Show]] = {}
        for show in shows:
            if show.source_id:
                incoming_by_key.setdefault((show.source.value, show.source_id), []).append(show)

        # 预读本批涉及演出的现有行（含旧拆分行）：同时服务「防劣化保护」
        # 与「完全重复跳过写入」。比较时剔除 crawled_at/normalized_at——
        # 重采必然带新时间戳，业务内容完全相同的行不应产生任何写入动作。
        existing_by_id: dict[str, str] = {}
        existing_by_key: dict[tuple[str, str], list[str]] = {}
        if incoming_by_key:
            keys = list(incoming_by_key)
            for chunk in _project_key_chunks(keys):
                conditions = " OR ".join(
                    "(source = ? AND source_id = ?)" for _ in chunk
                )
                params = [value for key in chunk for value in key]
                for row_id, source, source_id, payload in conn.execute(
                    "SELECT id, source, source_id, payload FROM shows "
                    f"WHERE {conditions} ORDER BY id",
                    params,
                ):
                    existing_by_id[str(row_id)] = str(payload)
                    existing_by_key.setdefault(
                        (str(source), str(source_id)), []
                    ).append(str(payload))

        protected_keys: set[tuple[str, str]] = set()
        for key, incoming in incoming_by_key.items():
            existing_payloads = existing_by_key.get(key) or []
            if not existing_payloads:
                continue
            old_quality = self._show_payload_quality(existing_payloads)
            new_quality = self._show_payload_quality(
                [orjson.dumps(show.model_dump(mode="json")).decode() for show in incoming]
            )
            old_count, old_enriched, old_complete, old_tiers = old_quality
            new_count, new_enriched, new_complete, new_tiers = new_quality
            if old_enriched and not new_enriched:
                protected_keys.add(key)
            elif old_count > new_count and not new_complete:
                protected_keys.add(key)
            elif old_tiers > new_tiers and not new_complete:
                protected_keys.add(key)

        for source, source_id in protected_keys:
            logger.warning(
                "keep existing show detail source=%s source_id=%s because incoming detail "
                "is missing or incomplete",
                source,
                source_id,
            )
        return shows, existing_by_id, existing_by_key, protected_keys

    @staticmethod
    def _show_content_key(payload: str) -> dict[str, Any]:
        data = orjson.loads(payload)
        data.pop("crawled_at", None)
        data.pop("normalized_at", None)
        return data

    def _track_preexisting(self, show_id: str, *, existed: bool) -> None:
        """只在本实例第一次写这一行时判定它是库内老数据还是本次新增。

        判定先暂存，等事务 commit 成功再并入；写库失败回滚时一起丢弃，
        免得没落库的行占掉"已写过"名额、让后续重试的判定失真。
        """
        if not show_id:
            return
        if show_id in self._written_show_ids or show_id in self._pending_written:
            return
        self._pending_written.add(show_id)
        if existed:
            self._pending_preexisting.add(show_id)

    def _commit_preexisting(self) -> None:
        self._written_show_ids |= self._pending_written
        self._preexisting_show_ids |= self._pending_preexisting
        self._pending_written.clear()
        self._pending_preexisting.clear()

    def _apply_shows_db(
        self,
        conn: sqlite3.Connection,
        shows: list[Show],
        existing_by_id: dict[str, str],
        existing_by_key: dict[tuple[str, str], list[str]],
        blocked_keys: set[tuple[str, str]],
    ) -> list[Show]:
        accepted_shows: list[Show] = []
        actual_shows: list[Show] = []
        emitted_blocked: set[tuple[str, str]] = set()
        rows = []
        skipped_unchanged = 0
        confirm_touches: list[tuple[str | None, str]] = []
        for s in shows:
            key = (s.source.value, s.source_id)
            if key in blocked_keys:
                # 库内已有更完整的数据、本批被防劣化拦下 → 这一行算重采到的老数据
                self._track_preexisting(s.id, existed=True)
                if key not in emitted_blocked:
                    existing_shows = [
                        Show.model_validate(orjson.loads(payload))
                        for payload in existing_by_key.get(key, [])
                    ]
                    actual_shows.extend(existing_shows)
                    blocked_ids = [
                        show.id for show in existing_shows if show.id
                    ]
                    confirm_touches.extend(
                        (s.crawled_at.isoformat() if s.crawled_at else None, show_id)
                        for show_id in blocked_ids
                    )
                    emitted_blocked.add(key)
                continue
            accepted_shows.append(s)
            payload = orjson.dumps(s.model_dump(mode="json")).decode()
            old = existing_by_id.get(s.id)
            self._track_preexisting(s.id, existed=old is not None)
            if old is not None and self._show_content_key(old) == self._show_content_key(
                payload
            ):
                # 与库中内容完全一致（仅时间戳不同）→ 不重写行，保持原行原样；
                # 但「最近确认时间」要刷新为本次抓取时间。
                skipped_unchanged += 1
                confirm_touches.append(
                    (s.crawled_at.isoformat() if s.crawled_at else None, s.id)
                )
                actual_shows.append(Show.model_validate(orjson.loads(old)))
                continue
            actual_shows.append(s)
            rows.append(
                (
                    s.id,
                    s.source.value,
                    s.source_id,
                    s.title,
                    s.venue.city,
                    s.venue.name,
                    s.category,
                    s.status.value,
                    s.price.min_price,
                    s.price.max_price,
                    s.start_time.isoformat() if s.start_time else None,
                    s.url,
                    s.poster_url,
                    payload,
                    s.crawled_at.isoformat() if s.crawled_at else None,
                    s.normalized_at.isoformat() if s.normalized_at else None,
                    s.crawled_at.isoformat() if s.crawled_at else None,
                )
            )
        if skipped_unchanged:
            logger.info("sqlite save_shows skipped %s unchanged rows", skipped_unchanged)
        # 一条演出会按场次拆成稳定 ID 的多行。重采时若场次变少，纯 upsert
        # 会让已消失场次的拆分行残留成孤儿：只删除本批不再出现的
        # 拆分行，仍存在的行保留（ON CONFLICT 不覆盖 crawled_at，保住首次采集
        # 时间；否则重采会把历史数据全部归到今天，按采集日期查询/导出失真）。
        ids_by_key: dict[tuple[str, str], list[str]] = {}
        for s in accepted_shows:
            if s.source_id:
                ids_by_key.setdefault((s.source.value, s.source_id), []).append(s.id)
        for (source, source_id), ids in ids_by_key.items():
            if not ids:
                continue
            placeholders = ",".join("?" for _ in ids)
            conn.execute(
                f"DELETE FROM shows WHERE source = ? AND source_id = ? "
                f"AND id NOT IN ({placeholders})",
                (source, source_id, *ids),
            )
        conn.executemany(
            """
            INSERT INTO shows (
                id, source, source_id, title, city, venue_name, category, status,
                min_price, max_price, start_time, url, poster_url, payload,
                crawled_at, normalized_at, last_confirmed_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,
                city=excluded.city,
                venue_name=excluded.venue_name,
                category=excluded.category,
                status=excluded.status,
                min_price=excluded.min_price,
                max_price=excluded.max_price,
                start_time=excluded.start_time,
                url=excluded.url,
                poster_url=excluded.poster_url,
                payload=excluded.payload,
                normalized_at=excluded.normalized_at,
                last_confirmed_at=excluded.last_confirmed_at
            """,
            rows,
        )
        if confirm_touches:
            conn.executemany(
                "UPDATE shows SET last_confirmed_at = ? WHERE id = ?",
                confirm_touches,
            )
        return actual_shows

    @staticmethod
    def _raw_json(items: list[RawShowItem]) -> bytes:
        return orjson.dumps(
            [item.model_dump(mode="json") for item in items],
            option=orjson.OPT_INDENT_2,
        )

    @staticmethod
    def _shows_json(shows: list[Show]) -> bytes:
        return orjson.dumps(
            [show.model_dump(mode="json") for show in shows],
            option=orjson.OPT_INDENT_2,
        )

    def _rollback_after_failure(self) -> None:
        # 未落库的行不能占掉"已写过"名额，否则重试时的老数据/新增判定会失真
        self._pending_written.clear()
        self._pending_preexisting.clear()
        if not self._conn.in_transaction:
            return
        try:
            self._conn.rollback()
        except Exception:  # noqa: BLE001
            logger.exception("sqlite rollback failed")

    def save_raw(self, items: list[RawShowItem]) -> Path:
        json_path = self._root / "raw_items.json"
        temp_path: Path | None = None
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            prepared, existing, protected = self._prepare_raw_db(self._conn, items)
            actual = self._apply_raw_db(
                self._conn,
                prepared,
                existing,
                protected,
            )
            temp_path = stage_bytes(json_path, self._raw_json(actual))
            self._conn.commit()
            temp_path.replace(json_path)
            return json_path
        except Exception:
            self._rollback_after_failure()
            raise
        finally:
            cleanup_staged(temp_path)

    def save_shows(self, shows: list[Show]) -> Path:
        json_path = self._root / "shows.json"
        temp_path: Path | None = None
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            prepared, existing_by_id, existing_by_key, protected = (
                self._prepare_shows_db(self._conn, shows)
            )
            actual = self._apply_shows_db(
                self._conn,
                prepared,
                existing_by_id,
                existing_by_key,
                protected,
            )
            temp_path = stage_bytes(json_path, self._shows_json(actual))
            self._conn.commit()
            self._commit_preexisting()
            temp_path.replace(json_path)
            return json_path
        except Exception:
            self._rollback_after_failure()
            raise
        finally:
            cleanup_staged(temp_path)

    def save_checkpoint(
        self,
        raw_items: list[RawShowItem],
        shows: list[Show],
    ) -> tuple[Path, Path]:
        raw_path = self._root / "raw_items.json"
        show_path = self._root / "shows.json"
        raw_temp: Path | None = None
        show_temp: Path | None = None
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            prepared_raw, existing_raw, protected_raw = self._prepare_raw_db(
                self._conn,
                raw_items,
            )
            (
                prepared_shows,
                existing_shows_by_id,
                existing_shows_by_key,
                protected_shows,
            ) = self._prepare_shows_db(self._conn, shows)
            protected_keys = protected_raw | protected_shows
            actual_raw = self._apply_raw_db(
                self._conn,
                prepared_raw,
                existing_raw,
                protected_keys,
            )
            actual_shows = self._apply_shows_db(
                self._conn,
                prepared_shows,
                existing_shows_by_id,
                existing_shows_by_key,
                protected_keys,
            )
            raw_payload = self._raw_json(actual_raw)
            show_payload = self._shows_json(actual_shows)
            raw_temp = stage_bytes(raw_path, raw_payload)
            show_temp = stage_bytes(show_path, show_payload)
            self._conn.commit()
            self._commit_preexisting()
            raw_temp.replace(raw_path)
            show_temp.replace(show_path)
            return raw_path, show_path
        except Exception:
            self._rollback_after_failure()
            raise
        finally:
            cleanup_staged(raw_temp, show_temp)

    def count_shows(self) -> tuple[int, int]:
        """（库内演出行总数，其中台账可见行数）。可见口径与 show_repo 查询一致。"""
        total_row = self._conn.execute("SELECT COUNT(*) FROM shows").fetchone()
        total = int(total_row[0]) if total_row else 0
        if not LEDGER_HIDDEN_CATEGORIES:
            return total, total
        placeholders = ",".join("?" for _ in LEDGER_HIDDEN_CATEGORIES)
        hidden_row = self._conn.execute(
            f"SELECT COUNT(*) FROM shows WHERE category IN ({placeholders})",
            LEDGER_HIDDEN_CATEGORIES,
        ).fetchone()
        hidden = int(hidden_row[0]) if hidden_row else 0
        return total, max(0, total - hidden)

    def count_preexisting_rows(self, shows: list[Show]) -> int:
        """这批行里有多少是本次采集之前库里就已有的（重采确认到的老数据）。

        判定在 `_apply_shows_db` 写入时逐行累积（见 `_track_preexisting`），
        所以任务中途的增量 checkpoint 不会把自己刚写进去的行算成老数据。
        """
        ids: set[str] = set()
        for show in shows:
            for row in (split_show_by_sessions(show) if show.sessions else [show]):
                if row.id:
                    ids.add(row.id)
        return len(ids & self._preexisting_show_ids)

    def save_result(self, result: CrawlResult) -> Path:
        payload = orjson.dumps(result.model_dump(mode="json")).decode()
        self._conn.execute("INSERT INTO crawl_runs (payload) VALUES (?)", (payload,))
        self._conn.commit()
        path = self._root / "result.json"
        path.write_bytes(orjson.dumps(result.model_dump(mode="json"), option=orjson.OPT_INDENT_2))
        return path
