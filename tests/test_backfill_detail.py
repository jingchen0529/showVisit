"""详情断点补跑入口。"""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.core.config import AppConfig
from app.models import RawShowItem, SourcePlatform
from app.repositories.storage.sqlite_store import SqliteStorage
import scripts.backfill_detail as backfill
from scripts.backfill_detail import load_pending_items


def _raw(item_id: str, detail: dict | None = None) -> RawShowItem:
    return RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id=item_id,
        title=f"项目 {item_id}",
        raw_payload={"detail": detail} if detail is not None else {"from_api": True},
    )


def _write_checkpoint(path, items, **fields):
    payload = {
        "version": 1,
        "source": "damai",
        "state": "suspended",
        "resume_after": None,
        "pending_items": [item.model_dump(mode="json") for item in items],
    }
    payload.update(fields)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _configure_backfill(monkeypatch, tmp_path, enrich):
    config = AppConfig()
    config.storage.db_path = str(tmp_path / "daxi.sqlite3")
    checkpoint_saves = []

    class FakeStorage:
        def __init__(self, **_kwargs):
            pass

        def save_raw(self, _items):
            raise AssertionError("backfill must use atomic save_checkpoint")

        def save_shows(self, _shows):
            raise AssertionError("backfill must use atomic save_checkpoint")

        def save_checkpoint(self, raw_items, shows):
            checkpoint_saves.append((list(raw_items), list(shows)))
            return tmp_path / "raw_items.json", tmp_path / "shows.json"

    class FakeSession:
        @asynccontextmanager
        async def page(self):
            yield object()

    @asynccontextmanager
    async def fake_browser_session(*_args, **_kwargs):
        yield FakeSession()

    monkeypatch.setattr(backfill, "load_config", lambda: config)
    monkeypatch.setattr(backfill.paths, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(backfill, "SqliteStorage", FakeStorage)
    monkeypatch.setattr(backfill, "normalize_items", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(backfill, "browser_session", fake_browser_session)
    monkeypatch.setattr(backfill, "enrich_items_detail", enrich)
    return checkpoint_saves


def test_load_pending_items_reads_checkpoint_and_incomplete_raw_rows(tmp_path):
    db_path = tmp_path / "daxi.sqlite3"
    storage = SqliteStorage(tmp_path, db_path=db_path)
    storage.save_raw(
        [
            _raw("list-only"),
            _raw(
                "mobile-range",
                {
                    "detail_complete": True,
                    "detail_source": "damai_mobile_mtop",
                },
            ),
            _raw(
                "pc-complete",
                {
                    "detail_complete": True,
                    "detail_source": "damai_pc_subpage",
                },
            ),
        ]
    )
    checkpoint_item = _raw("checkpoint-first")
    checkpoint_path = tmp_path / "damai_detail_checkpoint.json"
    checkpoint_path.write_text(
        json.dumps(
            {
                "state": "suspended",
                "pending_items": [checkpoint_item.model_dump(mode="json")],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    items, checkpoint_ids = load_pending_items(db_path, checkpoint_path)

    assert checkpoint_ids == {"checkpoint-first"}
    assert [item.source_id for item in items] == [
        "checkpoint-first",
        "mobile-range",
        "list-only",
    ]
    assert "pc-complete" not in {item.source_id for item in items}


def test_future_cooldown_is_not_bypassed_by_database_fallback(tmp_path):
    db_path = tmp_path / "daxi.sqlite3"
    item = _raw("cooling")
    SqliteStorage(tmp_path, db_path=db_path).save_raw([item])
    checkpoint_path = tmp_path / "damai_detail_checkpoint.json"
    _write_checkpoint(
        checkpoint_path,
        [item],
        state="cooling_down",
        resume_after=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
    )
    original = checkpoint_path.read_bytes()

    items, checkpoint_ids = load_pending_items(db_path, checkpoint_path)

    assert items == []
    assert checkpoint_ids == {"cooling"}
    assert checkpoint_path.read_bytes() == original


def test_future_cooldown_with_malformed_pending_item_still_blocks_database(tmp_path):
    db_path = tmp_path / "daxi.sqlite3"
    item = _raw("cooling")
    SqliteStorage(tmp_path, db_path=db_path).save_raw([item])
    checkpoint_path = tmp_path / "damai_detail_checkpoint.json"
    checkpoint_path.write_text(
        json.dumps(
            {
                "version": 1,
                "source": "damai",
                "state": "cooling_down",
                "resume_after": (
                    datetime.now(timezone.utc) + timedelta(hours=1)
                ).isoformat(),
                "pending_items": [item.model_dump(mode="json"), 42],
            }
        ),
        encoding="utf-8",
    )
    original = checkpoint_path.read_bytes()

    items, checkpoint_ids = load_pending_items(db_path, checkpoint_path)

    assert items == []
    assert checkpoint_ids == {"cooling"}
    assert checkpoint_path.read_bytes() == original


@pytest.mark.parametrize(
    "checkpoint_fields",
    [
        {"state": "cooling_down", "resume_after": "2000-01-01T00:00:00Z"},
        {"state": None, "resume_after": None},
    ],
)
def test_expired_and_legacy_checkpoints_remain_loadable(tmp_path, checkpoint_fields):
    checkpoint_path = tmp_path / "damai_detail_checkpoint.json"
    _write_checkpoint(checkpoint_path, [_raw("resume")], **checkpoint_fields)

    items, checkpoint_ids = load_pending_items(
        tmp_path / "missing.sqlite3",
        checkpoint_path,
    )

    assert [item.source_id for item in items] == ["resume"]
    assert checkpoint_ids == {"resume"}


@pytest.mark.asyncio
async def test_backfill_advances_1001_checkpoint_items_across_two_batches(
    monkeypatch,
    tmp_path,
):
    checkpoint_path = tmp_path / "damai_detail_checkpoint.json"
    _write_checkpoint(checkpoint_path, [_raw(str(index)) for index in range(1, 1002)])
    batches: list[list[str]] = []
    persisted_queues: list[list[str]] = []

    async def enrich(_page, items, *, on_item, **_kwargs):
        persisted = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        persisted_queues.append(
            [str(item["source_id"]) for item in persisted["pending_items"]]
        )
        batches.append([str(item.source_id) for item in items])
        for item in items:
            await on_item(item)
        return list(items)

    checkpoint_saves = _configure_backfill(monkeypatch, tmp_path, enrich)

    await backfill.backfill_detail()

    assert [len(batch) for batch in batches] == [1000, 1]
    assert batches[1] == ["1001"]
    assert persisted_queues[1] == ["1001"]
    assert len(checkpoint_saves) == 1001
    assert all(len(raw_items) == 1 for raw_items, _shows in checkpoint_saves)
    assert not checkpoint_path.exists()


@pytest.mark.asyncio
async def test_backfill_preserves_new_checkpoint_when_enrichment_raises(
    monkeypatch,
    tmp_path,
):
    checkpoint_path = tmp_path / "damai_detail_checkpoint.json"
    _write_checkpoint(checkpoint_path, [_raw("first"), _raw("unfinished")])
    replacement = {
        "version": 1,
        "source": "damai",
        "state": "cooling_down",
        "resume_after": "2099-01-01T00:00:00+00:00",
        "pending_items": [_raw("unfinished").model_dump(mode="json")],
    }

    async def enrich(_page, _items, **_kwargs):
        checkpoint_path.write_text(
            json.dumps(replacement, ensure_ascii=False),
            encoding="utf-8",
        )
        raise RuntimeError("detail interrupted")

    _configure_backfill(monkeypatch, tmp_path, enrich)

    with pytest.raises(RuntimeError, match="detail interrupted"):
        await backfill.backfill_detail()

    assert json.loads(checkpoint_path.read_text(encoding="utf-8")) == replacement


@pytest.mark.asyncio
async def test_backfill_stops_after_a_batch_makes_no_progress(monkeypatch, tmp_path):
    checkpoint_path = tmp_path / "damai_detail_checkpoint.json"
    _write_checkpoint(checkpoint_path, [_raw("unfinished")])
    calls = 0

    async def enrich(_page, _items, **_kwargs):
        nonlocal calls
        calls += 1
        return []

    _configure_backfill(monkeypatch, tmp_path, enrich)

    await asyncio.wait_for(backfill.backfill_detail(), timeout=1)

    assert calls == 1
    remaining = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    assert [item["source_id"] for item in remaining["pending_items"]] == ["unfinished"]


def test_remaining_queue_deduplicates_unidentified_items_by_canonical_payload():
    item = RawShowItem(
        source=SourcePlatform.DAMAI,
        source_id="",
        url="",
        title="无身份项目",
        raw_payload={"nested": {"value": 1}},
    )
    later_copy = item.model_copy(
        update={"crawled_at": item.crawled_at + timedelta(seconds=1)}
    )

    remaining = backfill._remaining_items([item], [later_copy], set())

    assert len(remaining) == 1
    assert remaining[0].title == "无身份项目"


def test_remaining_queue_keeps_middle_failure_before_unprocessed_tail():
    checkpoint_items = [_raw(str(index)) for index in range(1, 5)]

    remaining = backfill._remaining_items(
        checkpoint_items,
        checkpoint_items[:3],
        {"1", "3"},
    )

    assert [item.source_id for item in remaining] == ["2", "4"]


@pytest.mark.parametrize("failure_stage", ["write", "replace"])
def test_checkpoint_temp_is_cleaned_when_atomic_write_fails(
    monkeypatch,
    tmp_path,
    failure_stage,
):
    checkpoint_path = tmp_path / "damai_detail_checkpoint.json"
    _write_checkpoint(checkpoint_path, [_raw("old")])
    original = checkpoint_path.read_bytes()
    snapshot = backfill._load_checkpoint_snapshot(checkpoint_path)
    temp_path = checkpoint_path.with_suffix(checkpoint_path.suffix + ".tmp")

    if failure_stage == "write":
        original_write_bytes = Path.write_bytes

        def broken_write(path, data):
            if path == temp_path:
                original_write_bytes(path, b"partial")
                raise OSError("temp write failed")
            return original_write_bytes(path, data)

        monkeypatch.setattr(Path, "write_bytes", broken_write)
    else:
        original_replace = Path.replace

        def broken_replace(path, target):
            if path == temp_path:
                raise OSError("replace failed")
            return original_replace(path, target)

        monkeypatch.setattr(Path, "replace", broken_replace)

    with pytest.raises(OSError, match="failed"):
        backfill._save_remaining_checkpoint(
            checkpoint_path,
            snapshot,
            [_raw("remaining")],
        )

    assert checkpoint_path.read_bytes() == original
    assert not temp_path.exists()
