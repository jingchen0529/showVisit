from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import orjson
import pytest

from app.models import RawShowItem, Show, ShowSession, SourcePlatform
from app.pipeline.normalize import normalize_items, normalize_one
from app.repositories.show_repo import ShowQuery, ShowRepository
from app.repositories.storage.base import Storage
from app.repositories.storage.json_store import JsonStorage
from app.repositories.storage.sqlite_store import SqliteStorage


class _TracingRepository(ShowRepository):
    def __init__(self, db_path):
        super().__init__(db_path)
        self.statements: list[str] = []

    def _get_db_conn_rw(self):
        conn = super()._get_db_conn_rw()
        conn.set_trace_callback(self.statements.append)
        return conn


def _raw(source_id: str, *, title: str = "测试演出") -> RawShowItem:
    return RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id=source_id,
        title=title,
    )


def test_save_raw_deduplicates_repeated_project_inside_one_batch(tmp_path):
    storage = SqliteStorage(tmp_path)

    storage.save_raw([_raw("1", title="旧标题"), _raw("1", title="新标题")])

    with sqlite3.connect(storage.db_path) as conn:
        rows = conn.execute(
            "SELECT title, payload FROM raw_items WHERE source = ? AND source_id = ?",
            ("damai", "1"),
        ).fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "新标题"
    assert orjson.loads(rows[0][1])["title"] == "新标题"


def test_save_shows_defensively_splits_aggregate_sessions(tmp_path):
    storage = SqliteStorage(tmp_path)
    raw = _raw("multi")
    raw.sessions_raw = [
        {"id": "s1", "start_time": "2026-08-01 15:00", "date_key": "20260801"},
        {"id": "s2", "start_time": "2026-08-01 19:30", "date_key": "20260801"},
    ]
    aggregate = normalize_one(raw)
    assert aggregate is not None
    assert len(aggregate.sessions) == 2

    storage.save_shows([aggregate])

    with sqlite3.connect(storage.db_path) as conn:
        rows = conn.execute(
            "SELECT id, payload FROM shows WHERE source = ? AND source_id = ? ORDER BY start_time",
            ("damai", "multi"),
        ).fetchall()
    assert len({row[0] for row in rows}) == 2
    assert all(
        re.fullmatch(r"damai:multi:s:[0-9a-f]{16}", row[0]) for row in rows
    )
    assert all(len(orjson.loads(row[1])["sessions"]) == 1 for row in rows)


def test_save_shows_one_session_uses_stable_session_identity(tmp_path):
    storage = SqliteStorage(tmp_path)
    raw = _raw("single")
    raw.sessions_raw = [
        {"id": "only", "start_time": "2030-01-01 19:30", "date_key": "20300101"}
    ]
    aggregate = normalize_one(raw)
    assert aggregate is not None
    assert len(aggregate.sessions) == 1

    storage.save_shows([aggregate])

    with sqlite3.connect(storage.db_path) as conn:
        row = conn.execute(
            "SELECT id, payload FROM shows WHERE source = ? AND source_id = ?",
            ("damai", "single"),
        ).fetchone()
    assert row is not None
    assert re.fullmatch(r"damai:single:s:[0-9a-f]{16}", row[0])
    assert len(orjson.loads(row[1])["sessions"]) == 1


def test_save_shows_splits_manual_unsuffixed_single_session_aggregate(tmp_path):
    storage = SqliteStorage(tmp_path)
    aggregate = Show(
        id="damai:manual-single",
        source=SourcePlatform.DAMAI,
        source_id="manual-single",
        title="手工单场聚合",
        sessions=[
            ShowSession(
                session_id="only",
                name="唯一场",
                start_time=datetime(2030, 1, 1, 19, 30),
            )
        ],
    )

    storage.save_shows([aggregate])

    with sqlite3.connect(storage.db_path) as conn:
        rows = conn.execute(
            "SELECT id, payload FROM shows WHERE source = ? AND source_id = ?",
            ("damai", "manual-single"),
        ).fetchall()
    assert len(rows) == 1
    assert re.fullmatch(r"damai:manual-single:s:[0-9a-f]{16}", rows[0][0])
    assert len(orjson.loads(rows[0][1])["sessions"]) == 1


def test_save_shows_preserves_parent_end_time_for_single_session_without_end_time(
    tmp_path,
):
    storage = SqliteStorage(tmp_path)
    show = Show(
        id="showstart:live-edit:s1",
        source=SourcePlatform.SHOWSTART,
        source_id="live-edit",
        title="浏览器验收秀动演出",
        start_time=datetime(2026, 10, 1, 19, 30),
        end_time=datetime(2026, 10, 1, 22, 0),
        sessions=[
            ShowSession(
                session_id="s1",
                start_time=datetime(2026, 10, 1, 19, 30),
            )
        ],
    )

    storage.save_shows([show])
    storage._conn.close()

    persisted = ShowRepository(storage.db_path).list_shows(ShowQuery())
    assert len(persisted) == 1
    assert persisted[0]["end_time"] == "2026-10-01T22:00:00"
    assert Show.model_validate(persisted[0]).end_time == datetime(2026, 10, 1, 22, 0)


def test_repeated_save_of_already_split_sessions_keeps_ids(tmp_path):
    storage = SqliteStorage(tmp_path)
    raw = _raw("repeat-split")
    raw.sessions_raw = [
        {"id": "first", "start_time": "2030-01-01 15:00"},
        {"id": "second", "start_time": "2030-01-01 19:30"},
    ]
    split = normalize_items([raw])

    storage.save_shows(split)
    with sqlite3.connect(storage.db_path) as conn:
        before = conn.execute(
            "SELECT id FROM shows WHERE source_id = ? ORDER BY id", ("repeat-split",)
        ).fetchall()

    storage.save_shows(split)
    with sqlite3.connect(storage.db_path) as conn:
        after = conn.execute(
            "SELECT id FROM shows WHERE source_id = ? ORDER BY id", ("repeat-split",)
        ).fetchall()

    assert after == before
    assert len(after) == 2
    assert all(
        re.fullmatch(r"damai:repeat-split:s:[0-9a-f]{16}", row[0])
        for row in after
    )


def test_repeated_save_of_all_invalid_session_fallback_keeps_id(tmp_path):
    storage = SqliteStorage(tmp_path)
    raw = _raw("repeat-invalid")
    raw.sessions_raw = [{"id": "invalid", "start_time": "0520-08-01 16:00"}]
    fallback = normalize_items([raw])
    assert [show.id for show in fallback] == ["damai:repeat-invalid:1"]

    storage.save_shows(fallback)
    storage.save_shows(fallback)

    with sqlite3.connect(storage.db_path) as conn:
        rows = conn.execute(
            "SELECT id FROM shows WHERE source_id = ?", ("repeat-invalid",)
        ).fetchall()
    assert rows == [("damai:repeat-invalid:1",)]


def test_incomplete_recrawl_does_not_replace_existing_session_detail(tmp_path):
    storage = SqliteStorage(tmp_path)
    complete = _raw("protected", title="多场演出")
    complete.start_time_raw = "2026-08-01 15:00"
    complete.sessions_raw = [
        {
            "id": "s1",
            "start_time": "2026-08-01 15:00",
            "date_key": "20260801",
            "ticket_tiers": [{"sku_id": "a", "price": 180}],
        },
        {
            "id": "s2",
            "start_time": "2026-08-01 19:30",
            "date_key": "20260801",
            "ticket_tiers": [{"sku_id": "b", "price": 680}],
        },
    ]
    complete.raw_payload = {
        "detail": {"session_count": 2, "detail_complete": True}
    }
    complete_show = normalize_one(complete)
    assert complete_show is not None
    storage.save_raw([complete])
    storage.save_shows([complete_show])

    fallback = _raw("protected", title="多场演出")
    fallback.start_time_raw = "2026.08.01-08.02"
    fallback.raw_payload = {
        "from_api": True,
        "detail_fetch": {"success": False, "reason": "subpage unavailable"},
    }
    fallback_show = normalize_one(fallback)
    assert fallback_show is not None
    storage.save_raw([fallback])
    storage.save_shows([fallback_show])

    with sqlite3.connect(storage.db_path) as conn:
        show_rows = conn.execute(
            "SELECT payload FROM shows WHERE source = ? AND source_id = ? ORDER BY start_time",
            ("damai", "protected"),
        ).fetchall()
        raw_payload = conn.execute(
            "SELECT payload FROM raw_items WHERE source = ? AND source_id = ?",
            ("damai", "protected"),
        ).fetchone()[0]

    assert len(show_rows) == 2
    assert [
        orjson.loads(row[0])["sessions"][0]["session_id"] for row in show_rows
    ] == ["s1", "s2"]
    assert len(orjson.loads(raw_payload)["sessions_raw"]) == 2


def test_incomplete_recrawl_with_same_sessions_cannot_drop_ticket_tiers(tmp_path):
    storage = SqliteStorage(tmp_path)
    complete = _raw("tickets", title="票档保护")
    complete.sessions_raw = [
        {
            "id": "s1",
            "start_time": "2026-08-01 19:30",
            "ticket_tiers": [
                {"sku_id": "a", "price": 180},
                {"sku_id": "b", "price": 680},
            ],
        }
    ]
    complete.raw_payload = {"detail": {"detail_complete": True}}
    complete_show = normalize_one(complete)
    assert complete_show is not None
    storage.save_raw([complete])
    storage.save_shows([complete_show])

    partial = _raw("tickets", title="票档保护")
    partial.sessions_raw = [
        {"id": "s1", "start_time": "2026-08-01 19:30", "ticket_tiers": []}
    ]
    partial.raw_payload = {
        "detail": {
            "detail_complete": False,
            "ticket_sessions_failed": ["s1"],
        }
    }
    partial_show = normalize_one(partial)
    assert partial_show is not None
    storage.save_raw([partial])
    storage.save_shows([partial_show])

    with sqlite3.connect(storage.db_path) as conn:
        show_payload = conn.execute(
            "SELECT payload FROM shows WHERE source = ? AND source_id = ?",
            ("damai", "tickets"),
        ).fetchone()[0]
        raw_payload = conn.execute(
            "SELECT payload FROM raw_items WHERE source = ? AND source_id = ?",
            ("damai", "tickets"),
        ).fetchone()[0]

    assert len(orjson.loads(show_payload)["sessions"][0]["ticket_tiers"]) == 2
    assert len(orjson.loads(raw_payload)["sessions_raw"][0]["ticket_tiers"]) == 2


def test_recrawl_keeps_first_crawled_at_but_updates_content(tmp_path):
    """重采同一演出时保留首次采集时间 crawled_at，内容更新为新值。"""
    from datetime import datetime, timezone

    storage = SqliteStorage(tmp_path)

    first = _raw("keep-ts", title="首次标题")
    first.crawled_at = datetime(2026, 8, 17, 4, 0, 0, tzinfo=timezone.utc)
    first_show = normalize_one(first)
    assert first_show is not None
    storage.save_shows([first_show])

    second = _raw("keep-ts", title="重采标题")
    second.crawled_at = datetime(2026, 8, 21, 4, 0, 0, tzinfo=timezone.utc)
    second_show = normalize_one(second)
    assert second_show is not None
    storage.save_shows([second_show])

    with sqlite3.connect(storage.db_path) as conn:
        row = conn.execute(
            "SELECT title, crawled_at, normalized_at FROM shows WHERE source_id = ?",
            ("keep-ts",),
        ).fetchone()

    assert row is not None
    assert row[0] == "重采标题"  # 内容已更新
    assert row[1].startswith("2026-08-17")  # 首次采集时间保留
    assert row[2] > row[1]  # 最近规范化时间晚于首次采集时间


def test_recrawl_removes_orphan_split_rows_when_sessions_shrink(tmp_path):
    """场次变少时清理已消失的拆分行，保留场次继续使用稳定 ID。"""
    storage = SqliteStorage(tmp_path)

    full = _raw("shrink", title="多场变少场")
    full.sessions_raw = [
        {"id": "s1", "start_time": "2026-08-01 15:00", "date_key": "20260801"},
        {"id": "s2", "start_time": "2026-08-02 19:30", "date_key": "20260802"},
        {"id": "s3", "start_time": "2026-08-03 19:30", "date_key": "20260803"},
    ]
    full.raw_payload = {"detail": {"detail_complete": True}}
    full_show = normalize_one(full)
    assert full_show is not None
    storage.save_shows([full_show])

    with sqlite3.connect(storage.db_path) as conn:
        before = conn.execute(
            "SELECT id, payload FROM shows WHERE source_id = ? ORDER BY id",
            ("shrink",),
        ).fetchall()
    assert len(before) == 3
    before_by_session = {
        orjson.loads(payload)["sessions"][0]["session_id"]: show_id
        for show_id, payload in before
    }

    shrink = _raw("shrink", title="多场变少场")
    shrink.sessions_raw = [
        {"id": "s1", "start_time": "2026-08-01 15:00", "date_key": "20260801"},
    ]
    shrink.raw_payload = {"detail": {"detail_complete": True}}
    shrink_show = normalize_one(shrink)
    assert shrink_show is not None
    storage.save_shows([shrink_show])

    with sqlite3.connect(storage.db_path) as conn:
        after = conn.execute(
            "SELECT id FROM shows WHERE source_id = ? ORDER BY id",
            ("shrink",),
        ).fetchall()
    assert len(after) == 1
    assert after[0][0] == before_by_session["s1"]
    assert re.fullmatch(r"damai:shrink:s:[0-9a-f]{16}", after[0][0])


def test_identical_recrawl_skips_write_entirely(tmp_path):
    """完全重复（仅时间戳不同）的采集不产生任何写入：内容、时间戳全部保持原样。"""
    from datetime import datetime, timezone

    storage = SqliteStorage(tmp_path)

    first = _raw("noop", title="重复演出")
    first.start_time_raw = "2026-09-01 19:30"
    first.sessions_raw = [
        {"id": "s1", "start_time": "2026-09-01 19:30", "date_key": "20260901"}
    ]
    first.crawled_at = datetime(2026, 8, 17, 4, 0, 0, tzinfo=timezone.utc)
    first_show = normalize_one(first)
    assert first_show is not None
    storage.save_shows([first_show])

    with sqlite3.connect(storage.db_path) as conn:
        before = conn.execute(
            "SELECT title, crawled_at, normalized_at FROM shows WHERE source_id = ?",
            ("noop",),
        ).fetchone()

    # 21 号完全重复采集：内容不变，仅 crawled_at/normalized_at 不同
    dup = _raw("noop", title="重复演出")
    dup.start_time_raw = "2026-09-01 19:30"
    dup.sessions_raw = [
        {"id": "s1", "start_time": "2026-09-01 19:30", "date_key": "20260901"}
    ]
    dup.crawled_at = datetime(2026, 8, 21, 4, 0, 0, tzinfo=timezone.utc)
    dup_show = normalize_one(dup)
    assert dup_show is not None
    storage.save_shows([dup_show])

    with sqlite3.connect(storage.db_path) as conn:
        after = conn.execute(
            "SELECT title, crawled_at, normalized_at FROM shows WHERE source_id = ?",
            ("noop",),
        ).fetchone()

    assert after == before  # 完全重复：行一个字节都没变（含 normalized_at）


def test_unchanged_recrawl_refreshes_last_confirmed_at(tmp_path):
    """完全重复的重采：crawled_at 保留首采，last_confirmed_at 刷新为本次抓取。"""
    from datetime import datetime, timezone

    storage = SqliteStorage(tmp_path)

    first = _raw("confirm-ts", title="重复演出")
    first.start_time_raw = "2026-09-01 19:30"
    first.sessions_raw = [
        {"id": "s1", "start_time": "2026-09-01 19:30", "date_key": "20260901"}
    ]
    first.crawled_at = datetime(2026, 8, 17, 4, 0, 0, tzinfo=timezone.utc)
    first_show = normalize_one(first)
    assert first_show is not None
    storage.save_shows([first_show])

    dup = _raw("confirm-ts", title="重复演出")
    dup.start_time_raw = "2026-09-01 19:30"
    dup.sessions_raw = [
        {"id": "s1", "start_time": "2026-09-01 19:30", "date_key": "20260901"}
    ]
    dup.crawled_at = datetime(2026, 8, 21, 4, 0, 0, tzinfo=timezone.utc)
    dup_show = normalize_one(dup)
    assert dup_show is not None
    storage.save_shows([dup_show])

    with sqlite3.connect(storage.db_path) as conn:
        row = conn.execute(
            "SELECT crawled_at, last_confirmed_at FROM shows WHERE source_id = ?",
            ("confirm-ts",),
        ).fetchone()

    assert row is not None
    assert row[0].startswith("2026-08-17")  # 首采时间保留
    assert row[1].startswith("2026-08-21")  # 确认时间刷新为本次抓取


def test_changed_recrawl_updates_content_keeps_first_crawled_at(tmp_path):
    """有内容变化（如价格/状态）的重采：只更新内容，首次采集时间保留。"""
    from datetime import datetime, timezone

    storage = SqliteStorage(tmp_path)

    first = _raw("chg", title="价格变化演出")
    first.start_time_raw = "2026-09-01 19:30"
    first.sessions_raw = [
        {
            "id": "s1",
            "start_time": "2026-09-01 19:30",
            "date_key": "20260901",
            "ticket_tiers": [{"sku_id": "a", "price": 100}],
        }
    ]
    first.crawled_at = datetime(2026, 8, 17, 4, 0, 0, tzinfo=timezone.utc)
    first_show = normalize_one(first)
    assert first_show is not None
    storage.save_shows([first_show])

    changed = _raw("chg", title="价格变化演出")
    changed.start_time_raw = "2026-09-01 19:30"
    changed.sessions_raw = [
        {
            "id": "s1",
            "start_time": "2026-09-01 19:30",
            "date_key": "20260901",
            "ticket_tiers": [{"sku_id": "a", "price": 180}],
        }
    ]
    changed.crawled_at = datetime(2026, 8, 21, 4, 0, 0, tzinfo=timezone.utc)
    changed_show = normalize_one(changed)
    assert changed_show is not None
    storage.save_shows([changed_show])

    with sqlite3.connect(storage.db_path) as conn:
        row = conn.execute(
            "SELECT min_price, crawled_at FROM shows WHERE source_id = ?",
            ("chg",),
        ).fetchone()

    assert row[0] == 180.0  # 内容已更新为新价格
    assert row[1].startswith("2026-08-17")  # 首次采集时间保留


def test_selected_delete_keeps_raw_until_last_sibling_show_is_deleted(tmp_path):
    storage = SqliteStorage(tmp_path)
    raw = _raw("siblings", title="多场演出")
    first = normalize_one(raw)
    assert first is not None
    first.id = "damai:siblings:s:first"
    second = first.model_copy(deep=True)
    second.id = "damai:siblings:s:second"
    storage.save_raw([raw])
    storage.save_shows([first, second])
    storage._conn.close()
    repo = ShowRepository(storage.db_path)

    first_deleted = repo.delete_shows(ShowQuery(), ids=[first.id])

    with sqlite3.connect(storage.db_path) as conn:
        remaining_shows = conn.execute(
            "SELECT id FROM shows WHERE source = ? AND source_id = ?",
            ("damai", "siblings"),
        ).fetchall()
        remaining_raw = conn.execute(
            "SELECT COUNT(*) FROM raw_items WHERE source = ? AND source_id = ?",
            ("damai", "siblings"),
        ).fetchone()[0]
    assert first_deleted == {"shows": 1, "raw_items": 0}
    assert remaining_shows == [(second.id,)]
    assert remaining_raw == 1

    last_deleted = repo.delete_shows(ShowQuery(), ids=[second.id])

    with sqlite3.connect(storage.db_path) as conn:
        remaining_raw = conn.execute(
            "SELECT COUNT(*) FROM raw_items WHERE source = ? AND source_id = ?",
            ("damai", "siblings"),
        ).fetchone()[0]
    assert last_deleted == {"shows": 1, "raw_items": 1}
    assert remaining_raw == 0


def test_selected_delete_chunks_ids_below_sqlite_parameter_limit(tmp_path):
    storage = SqliteStorage(tmp_path)
    storage._conn.close()
    ids = [f"damai:bulk:{index}" for index in range(1200)]
    with sqlite3.connect(storage.db_path) as conn:
        conn.executemany(
            "INSERT INTO shows (id, source, source_id, title, payload) VALUES (?, ?, ?, ?, ?)",
            [
                (show_id, "damai", f"bulk-{index}", "批量演出", "{}")
                for index, show_id in enumerate(ids)
            ],
        )

    class _LimitedRepository(ShowRepository):
        def _get_db_conn_rw(self):
            conn = super()._get_db_conn_rw()
            conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 999)
            return conn

    deleted = _LimitedRepository(storage.db_path).delete_shows(ShowQuery(), ids=ids)

    assert deleted == {"shows": 1200, "raw_items": 0}
    with sqlite3.connect(storage.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM shows").fetchone()[0] == 0


def test_update_missing_show_explicitly_rolls_back_transaction(tmp_path):
    storage = SqliteStorage(tmp_path)
    storage._conn.close()
    repo = _TracingRepository(storage.db_path)

    assert repo.update_show("damai:missing", {"title": "新标题"}) is None

    statements = [statement.strip().upper() for statement in repo.statements]
    assert "BEGIN IMMEDIATE" in statements
    assert "ROLLBACK" in statements
    assert "COMMIT" not in statements


def test_update_failure_rolls_back_payload_and_indexed_columns(tmp_path):
    storage = SqliteStorage(tmp_path)
    raw = _raw("update-failure", title="旧标题")
    show = normalize_one(raw)
    assert show is not None
    storage.save_shows([show])
    storage._conn.close()

    with sqlite3.connect(storage.db_path) as conn:
        before = conn.execute(
            "SELECT title, payload FROM shows WHERE id = ?", (show.id,)
        ).fetchone()
        conn.execute(
            """
            CREATE TRIGGER reject_show_update
            BEFORE UPDATE ON shows
            BEGIN
                SELECT RAISE(ABORT, 'injected update failure');
            END
            """
        )

    repo = _TracingRepository(storage.db_path)
    with pytest.raises(sqlite3.IntegrityError, match="injected update failure"):
        repo.update_show(show.id, {"title": "新标题"})

    with sqlite3.connect(storage.db_path) as conn:
        after = conn.execute(
            "SELECT title, payload FROM shows WHERE id = ?", (show.id,)
        ).fetchone()

    assert after == before
    statements = [statement.strip().upper() for statement in repo.statements]
    assert "ROLLBACK" in statements
    assert "COMMIT" not in statements


def test_storage_checkpoint_default_keeps_legacy_storage_compatible(tmp_path):
    calls: list[tuple[str, list[str]]] = []

    class LegacyStorage(Storage):
        @property
        def root(self):
            return tmp_path

        def save_raw(self, items):
            calls.append(("raw", [item.source_id for item in items]))
            return tmp_path / "legacy-raw.json"

        def save_shows(self, shows):
            calls.append(("shows", [show.source_id for show in shows]))
            return tmp_path / "legacy-shows.json"

        def save_result(self, result):
            raise AssertionError("save_result is unrelated to a checkpoint")

    raw = _raw("legacy")
    show = normalize_one(raw)
    assert show is not None

    paths = LegacyStorage().save_checkpoint([raw], [show])

    assert paths == (tmp_path / "legacy-raw.json", tmp_path / "legacy-shows.json")
    assert calls == [("raw", ["legacy"]), ("shows", ["legacy"])]


@pytest.mark.parametrize("count", [998, 999, 1000, 2000])
def test_save_checkpoint_handles_large_project_batches(tmp_path, count):
    storage = SqliteStorage(tmp_path)
    raws = [_raw(str(index), title=f"演出 {index}") for index in range(count)]
    shows = normalize_items(raws)
    assert len(shows) == count

    raw_path, show_path = storage.save_checkpoint(raws, shows)

    assert (
        storage._conn.execute("SELECT COUNT(*) FROM raw_items").fetchone()[0]
        == count
    )
    assert storage._conn.execute("SELECT COUNT(*) FROM shows").fetchone()[0] == count
    assert len(orjson.loads(raw_path.read_bytes())) == count
    assert len(orjson.loads(show_path.read_bytes())) == count
    assert storage._conn.in_transaction is False


def test_save_checkpoint_chunks_project_preloads_at_most_300(tmp_path):
    storage = SqliteStorage(tmp_path)
    raws = [_raw(str(index), title=f"演出 {index}") for index in range(601)]
    shows = normalize_items(raws)
    statements: list[str] = []
    storage._conn.set_trace_callback(statements.append)

    storage.save_checkpoint(raws, shows)

    raw_preloads = [
        statement
        for statement in statements
        if "SELECT" in statement.upper()
        and "FROM RAW_ITEMS" in statement.upper()
        and "SOURCE_ID" in statement.upper()
    ]
    show_preloads = [
        statement
        for statement in statements
        if "SELECT" in statement.upper()
        and "FROM SHOWS" in statement.upper()
        and "SOURCE_ID" in statement.upper()
    ]
    assert len(raw_preloads) == 3
    assert len(show_preloads) == 3
    assert all(
        statement.upper().count("SOURCE =") <= 300 for statement in raw_preloads
    )
    assert all(
        statement.upper().count("SOURCE =") <= 300 for statement in show_preloads
    )


def _checkpoint_rows(storage: SqliteStorage) -> tuple[list[tuple], list[tuple]]:
    with sqlite3.connect(storage.db_path) as conn:
        raw_rows = conn.execute(
            "SELECT source, source_id, title, payload FROM raw_items ORDER BY source, source_id"
        ).fetchall()
        show_rows = conn.execute(
            "SELECT id, source, source_id, title, payload FROM shows ORDER BY id"
        ).fetchall()
    return raw_rows, show_rows


def test_save_checkpoint_rolls_back_raw_db_and_both_jsons_when_show_write_fails(
    tmp_path,
):
    storage = SqliteStorage(tmp_path)
    old_raw = _raw("atomic", title="旧标题")
    old_show = normalize_one(old_raw)
    assert old_show is not None
    raw_path, show_path = storage.save_checkpoint([old_raw], [old_show])
    old_rows = _checkpoint_rows(storage)
    old_raw_json = raw_path.read_bytes()
    old_show_json = show_path.read_bytes()
    storage._conn.execute(
        """
        CREATE TRIGGER reject_checkpoint_show
        BEFORE UPDATE ON shows
        BEGIN
            SELECT RAISE(ABORT, 'injected show failure');
        END
        """
    )
    storage._conn.commit()
    statements: list[str] = []
    storage._conn.set_trace_callback(statements.append)
    new_raw = _raw("atomic", title="新标题")
    new_show = normalize_one(new_raw)
    assert new_show is not None

    with pytest.raises(sqlite3.IntegrityError, match="injected show failure"):
        storage.save_checkpoint([new_raw], [new_show])

    assert _checkpoint_rows(storage) == old_rows
    assert raw_path.read_bytes() == old_raw_json
    assert show_path.read_bytes() == old_show_json
    assert storage._conn.in_transaction is False
    normalized = [statement.strip().upper() for statement in statements]
    assert normalized.count("BEGIN IMMEDIATE") == 1
    assert normalized.count("ROLLBACK") == 1
    assert "COMMIT" not in normalized
    assert not [path for path in tmp_path.iterdir() if path.name.endswith(".tmp")]


def test_save_checkpoint_commits_once_before_atomic_json_replace(monkeypatch, tmp_path):
    storage = SqliteStorage(tmp_path)
    raw = _raw("ordered", title="有序提交")
    show = normalize_one(raw)
    assert show is not None
    events: list[tuple[str, object, object]] = []
    storage._conn.set_trace_callback(
        lambda statement: events.append(("sql", statement.strip().upper(), None))
    )
    original_write_bytes = Path.write_bytes
    original_replace = Path.replace

    def traced_write_bytes(path, data):
        events.append(("write", path, storage._conn.in_transaction))
        return original_write_bytes(path, data)

    def traced_replace(path, target):
        events.append(("replace", (path, Path(target)), storage._conn.in_transaction))
        return original_replace(path, target)

    monkeypatch.setattr(Path, "write_bytes", traced_write_bytes)
    monkeypatch.setattr(Path, "replace", traced_replace)

    raw_path, show_path = storage.save_checkpoint([raw], [show])

    sql = [event[1] for event in events if event[0] == "sql"]
    assert sql.count("BEGIN IMMEDIATE") == 1
    assert sql.count("COMMIT") == 1
    writes = [event for event in events if event[0] == "write"]
    replaces = [event for event in events if event[0] == "replace"]
    assert len(writes) == 2
    assert len(replaces) == 2
    assert all(in_transaction is True for _, _, in_transaction in writes)
    assert all(in_transaction is False for _, _, in_transaction in replaces)
    assert all(path.parent == tmp_path for _, path, _ in writes)
    assert all(path.name.endswith(".tmp") for _, path, _ in writes)
    assert {target.name for _, (_, target), _ in replaces} == {
        "raw_items.json",
        "shows.json",
    }
    commit_index = next(
        index
        for index, event in enumerate(events)
        if event[0] == "sql" and event[1] == "COMMIT"
    )
    assert all(
        index > commit_index
        for index, event in enumerate(events)
        if event[0] == "replace"
    )
    assert (raw_path, show_path) == (
        tmp_path / "raw_items.json",
        tmp_path / "shows.json",
    )
    assert not [path for path in tmp_path.iterdir() if path.name.endswith(".tmp")]


def test_sqlite_checkpoint_temp_write_failure_rolls_back_db_and_json(
    monkeypatch,
    tmp_path,
):
    storage = SqliteStorage(tmp_path)
    old_raw = _raw("temp-failure", title="旧标题")
    old_show = normalize_one(old_raw)
    assert old_show is not None
    raw_path, show_path = storage.save_checkpoint([old_raw], [old_show])
    old_rows = _checkpoint_rows(storage)
    old_raw_json = raw_path.read_bytes()
    old_show_json = show_path.read_bytes()
    original_write_bytes = Path.write_bytes
    temp_writes = 0

    def fail_second_temp_write(path, data):
        nonlocal temp_writes
        if path.parent == tmp_path and path.name.endswith(".tmp"):
            temp_writes += 1
            if temp_writes == 2:
                raise OSError("injected temp write failure")
        return original_write_bytes(path, data)

    monkeypatch.setattr(Path, "write_bytes", fail_second_temp_write)
    new_raw = _raw("temp-failure", title="新标题")
    new_show = normalize_one(new_raw)
    assert new_show is not None

    with pytest.raises(OSError, match="injected temp write failure"):
        storage.save_checkpoint([new_raw], [new_show])

    assert _checkpoint_rows(storage) == old_rows
    assert raw_path.read_bytes() == old_raw_json
    assert show_path.read_bytes() == old_show_json
    assert storage._conn.in_transaction is False
    assert not [path for path in tmp_path.iterdir() if path.name.endswith(".tmp")]


def test_json_checkpoint_is_atomic_snapshot_and_splits_one_session(
    monkeypatch,
    tmp_path,
):
    storage = JsonStorage(tmp_path)
    first = _raw("first", title="首个项目")
    second = _raw("second", title="单场项目")
    second.sessions_raw = [
        {"id": "only", "start_time": "2030-01-01 19:30", "date_key": "20300101"}
    ]
    first_show = normalize_one(first)
    second_show = normalize_one(second)
    assert first_show is not None
    assert second_show is not None
    replace_calls: list[tuple[Path, Path]] = []
    original_replace = Path.replace

    def traced_replace(path, target):
        replace_calls.append((path, Path(target)))
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", traced_replace)

    storage.save_checkpoint([first, second], [first_show, second_show])
    raw_path, show_path = storage.save_checkpoint([second], [second_show])

    raw_payload = orjson.loads(raw_path.read_bytes())
    show_payload = orjson.loads(show_path.read_bytes())
    assert [item["source_id"] for item in raw_payload] == ["second"]
    assert [show["source_id"] for show in show_payload] == ["second"]
    assert len(show_payload[0]["sessions"]) == 1
    assert re.fullmatch(r"damai:second:s:[0-9a-f]{16}", show_payload[0]["id"])
    assert len(replace_calls) == 4
    assert all(
        source.parent == target.parent == tmp_path
        for source, target in replace_calls
    )
    assert not [path for path in tmp_path.iterdir() if path.name.endswith(".tmp")]


def test_json_checkpoint_temp_write_failure_preserves_old_snapshot(
    monkeypatch,
    tmp_path,
):
    storage = JsonStorage(tmp_path)
    old_raw = _raw("json-failure", title="旧标题")
    old_show = normalize_one(old_raw)
    assert old_show is not None
    raw_path, show_path = storage.save_checkpoint([old_raw], [old_show])
    old_raw_json = raw_path.read_bytes()
    old_show_json = show_path.read_bytes()
    original_write_bytes = Path.write_bytes
    temp_writes = 0

    def fail_second_temp_write(path, data):
        nonlocal temp_writes
        if path.parent == tmp_path and path.name.endswith(".tmp"):
            temp_writes += 1
            if temp_writes == 2:
                raise OSError("injected JSON temp write failure")
        return original_write_bytes(path, data)

    monkeypatch.setattr(Path, "write_bytes", fail_second_temp_write)
    new_raw = _raw("json-failure", title="新标题")
    new_show = normalize_one(new_raw)
    assert new_show is not None

    with pytest.raises(OSError, match="injected JSON temp write failure"):
        storage.save_checkpoint([new_raw], [new_show])

    assert raw_path.read_bytes() == old_raw_json
    assert show_path.read_bytes() == old_show_json
    assert not [path for path in tmp_path.iterdir() if path.name.endswith(".tmp")]


def test_checkpoint_downgrade_keeps_both_old_payloads_and_json_matches_db(tmp_path):
    storage = SqliteStorage(tmp_path)
    complete = _raw("shared-quality", title="完整旧项目")
    complete.sessions_raw = [
        {
            "id": "stable-session",
            "start_time": "2030-01-01 19:30",
            "ticket_tiers": [{"sku_id": "tier", "price": 180}],
        }
    ]
    complete.raw_payload = {"detail": {"detail_complete": True}}
    complete_show = normalize_one(complete)
    assert complete_show is not None
    raw_path, show_path = storage.save_checkpoint([complete], [complete_show])
    old_raw_rows, old_show_rows = _checkpoint_rows(storage)

    partial = _raw("shared-quality", title="失败重采项目")
    partial.raw_payload = {"detail": {"detail_complete": False}}
    partial_show = normalize_one(partial)
    assert partial_show is not None

    storage.save_checkpoint([partial], [partial_show])

    current_raw_rows, current_show_rows = _checkpoint_rows(storage)
    assert current_raw_rows == old_raw_rows
    assert current_show_rows == old_show_rows
    assert len(current_show_rows) == 1
    assert re.fullmatch(
        r"damai:shared-quality:s:[0-9a-f]{16}",
        current_show_rows[0][0],
    )
    assert orjson.loads(raw_path.read_bytes()) == [
        orjson.loads(current_raw_rows[0][3])
    ]
    assert orjson.loads(show_path.read_bytes()) == [
        orjson.loads(current_show_rows[0][4])
    ]


def test_checkpoint_show_quality_rejection_also_keeps_old_raw(tmp_path):
    storage = SqliteStorage(tmp_path)
    old_raw = _raw("show-only-quality", title="旧 raw")
    old_show = normalize_one(old_raw)
    assert old_show is not None
    old_show.extras["detail_enriched"] = True
    old_show.extras["detail_complete"] = True
    raw_path, show_path = storage.save_checkpoint([old_raw], [old_show])
    old_rows = _checkpoint_rows(storage)

    new_raw = _raw("show-only-quality", title="新 raw 不应前进")
    new_show = normalize_one(new_raw)
    assert new_show is not None
    new_show.extras["detail_enriched"] = False
    new_show.extras["detail_complete"] = False

    storage.save_checkpoint([new_raw], [new_show])

    current_raw_rows, current_show_rows = _checkpoint_rows(storage)
    assert (current_raw_rows, current_show_rows) == old_rows
    assert orjson.loads(raw_path.read_bytes()) == [
        orjson.loads(current_raw_rows[0][3])
    ]
    assert orjson.loads(show_path.read_bytes()) == [
        orjson.loads(current_show_rows[0][4])
    ]


def test_checkpoint_unchanged_show_json_uses_actual_old_database_payload(tmp_path):
    storage = SqliteStorage(tmp_path)
    old_raw = _raw("unchanged-mirror", title="内容不变")
    old_raw.sessions_raw = [
        {"id": "only", "start_time": "2030-01-01 19:30"}
    ]
    old_raw.crawled_at = datetime(2026, 8, 1, tzinfo=timezone.utc)
    old_show = normalize_one(old_raw)
    assert old_show is not None
    old_show.normalized_at = datetime(2026, 8, 1, 1, tzinfo=timezone.utc)
    _, show_path = storage.save_checkpoint([old_raw], [old_show])
    with sqlite3.connect(storage.db_path) as conn:
        before = conn.execute(
            "SELECT crawled_at, normalized_at, payload FROM shows WHERE source_id = ?",
            ("unchanged-mirror",),
        ).fetchone()
    assert before is not None

    new_raw = old_raw.model_copy(deep=True)
    new_raw.crawled_at = datetime(2026, 8, 2, tzinfo=timezone.utc)
    new_show = normalize_one(new_raw)
    assert new_show is not None
    new_show.normalized_at = datetime(2026, 8, 2, 1, tzinfo=timezone.utc)

    storage.save_checkpoint([new_raw], [new_show])

    with sqlite3.connect(storage.db_path) as conn:
        after = conn.execute(
            "SELECT crawled_at, normalized_at, payload FROM shows WHERE source_id = ?",
            ("unchanged-mirror",),
        ).fetchone()
    assert after == before
    assert orjson.loads(show_path.read_bytes()) == [orjson.loads(before[2])]


def test_count_shows_reports_total_and_ledger_visible_rows(tmp_path):
    storage = SqliteStorage(tmp_path)
    hidden_raw = _raw("hidden")
    hidden_raw.category = "体育"
    shows = normalize_items([_raw("visible"), hidden_raw])

    storage.save_shows(shows)

    assert storage.count_shows() == (2, 1)


def test_count_preexisting_rows_counts_only_rows_from_earlier_runs(tmp_path):
    first_run = SqliteStorage(tmp_path)
    raw = _raw("repeat")
    raw.sessions_raw = [
        {"id": "s1", "start_time": "2030-01-01 19:30", "date_key": "20300101"},
        {"id": "s2", "start_time": "2030-01-02 19:30", "date_key": "20300102"},
    ]
    shows = normalize_items([raw])
    assert len(shows) == 2

    first_run.save_shows(shows)

    # 首次采集：这两行都是本次新增，不算与库内重复
    assert first_run.count_preexisting_rows(shows) == 0

    # 下一次采集是新的 Storage 实例：重采到的老行算重复，新项目不算
    second_run = SqliteStorage(tmp_path)
    repeated = _raw("repeat")
    repeated.sessions_raw = list(raw.sessions_raw)
    later_shows = normalize_items([repeated, _raw("brand-new")])
    second_run.save_shows(later_shows)

    assert second_run.count_preexisting_rows(later_shows) == 2
    assert second_run.count_shows() == (3, 3)


def test_count_preexisting_rows_ignores_this_runs_own_checkpoints(tmp_path):
    storage = SqliteStorage(tmp_path)
    raw = _raw("streamed")
    storage.save_checkpoint([raw], normalize_items([raw]))

    # 详情回来后同一项目按场次改写，收尾再落一次全量快照
    raw.sessions_raw = [
        {"id": "s1", "start_time": "2030-02-01 19:30", "date_key": "20300201"}
    ]
    enriched = normalize_items([raw])
    storage.save_checkpoint([raw], enriched)
    storage.save_checkpoint([raw], enriched)

    assert storage.count_preexisting_rows(enriched) == 0


def test_recrawl_missing_session_date_does_not_delete_historical_session(tmp_path):
    """Spec 1：第一次采到完整两场，第二次第二场缺日期（即使误标完整）也不得删除历史场次 999。"""
    storage = SqliteStorage(tmp_path)
    first = RawShowItem(
        source=SourcePlatform.DAEYES,
        source_id="10385",
        title="双场保护测试",
        sessions_raw=[
            {
                "id": "100",
                "name": "第一场",
                "start_time": "2026-12-20 19:30:00",
                "status": "onsale",
                "ticket_tiers": [{"sku_id": "a", "name": "80元", "price": 80}],
            },
            {
                "id": "999",
                "name": "第二场",
                "start_time": "2026-12-21 19:30:00",
                "status": "onsale",
                "ticket_tiers": [{"sku_id": "b", "name": "180元", "price": 180}],
            },
        ],
        raw_payload={
            "detail": {
                "detail_complete": True,
                "ticket_sessions_requested": 2,
                "ticket_sessions_fetched": 2,
                "ticket_sessions_failed": [],
            }
        },
    )
    first_shows = normalize_items([first])
    assert len(first_shows) == 2
    storage.save_checkpoint([first], first_shows)

    second = first.model_copy(deep=True)
    second.sessions_raw[1]["start_time"] = ""
    # 即使上游或采集器误将 detail_complete 标为 True，规范化与入库也必须拦截降级。
    second_shows = normalize_items([second])
    assert len(second_shows) == 1
    assert second_shows[0].extras["detail_complete"] is False
    assert second_shows[0].extras["detail_pending"] is True

    storage.save_checkpoint([second], second_shows)

    repo = ShowRepository(storage.db_path)
    persisted = repo.list_shows(ShowQuery(dedupe=False))
    session_ids = sorted(row["sessions"][0]["session_id"] for row in persisted)
    assert session_ids == ["100", "999"]


def test_same_time_unnamed_sessions_survive_normalize_and_sqlite_storage(tmp_path):
    """Spec 8：无平台场次 ID 且时间名称完全相同的 100 元和 500 元场次入库不得互相覆盖。"""
    storage = SqliteStorage(tmp_path)
    raw = RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id="same-time-two",
        title="同时间双场演出",
        venue_name="测试剧场",
        sessions_raw=[
            {
                "name": "同名场次",
                "start_time": "2030-03-01 19:30",
                "ticket_tiers": [{"sku_id": "cheap", "name": "普通区", "price": 100}],
            },
            {
                "name": "同名场次",
                "start_time": "2030-03-01 19:30",
                "ticket_tiers": [{"sku_id": "vip", "name": "VIP区", "price": 500}],
            },
        ],
        raw_payload={"detail": {"detail_complete": True}},
    )
    shows = normalize_items([raw])
    assert len(shows) == 2
    assert len({s.id for s in shows}) == 2

    storage.save_checkpoint([raw], shows)
    storage.save_checkpoint([raw], shows)

    repo = ShowRepository(storage.db_path)
    persisted = repo.list_shows(ShowQuery(dedupe=False))
    assert len(persisted) == 2
    prices = sorted(row["price"]["min_price"] for row in persisted)
    assert prices == [100.0, 500.0]
