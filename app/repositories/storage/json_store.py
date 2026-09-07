"""JSON 文件存储。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import orjson

from app.models import CrawlResult, RawShowItem, Show
from app.pipeline.normalize import split_show_by_sessions
from app.repositories.storage.base import Storage, cleanup_staged, stage_bytes


def _dump(obj: object) -> bytes:
    return orjson.dumps(obj, option=orjson.OPT_INDENT_2 | orjson.OPT_APPEND_NEWLINE)


def _split_shows(shows: list[Show]) -> list[Show]:
    return [
        part
        for show in shows
        for part in (split_show_by_sessions(show) if show.sessions else [show])
    ]


def _replace_snapshot(path: Path, payload: bytes) -> Path:
    temp_path = stage_bytes(path, payload)
    try:
        temp_path.replace(path)
    finally:
        cleanup_staged(temp_path)
    return path


class JsonStorage(Storage):
    def __init__(self, root: Path) -> None:
        self._root = root
        self._root.mkdir(parents=True, exist_ok=True)

    @property
    def root(self) -> Path:
        return self._root

    def save_raw(self, items: list[RawShowItem]) -> Path:
        path = self._root / "raw_items.json"
        data = [i.model_dump(mode="json") for i in items]
        return _replace_snapshot(path, _dump(data))

    def save_shows(self, shows: list[Show]) -> Path:
        path = self._root / "shows.json"
        split_shows = _split_shows(shows)
        data = [s.model_dump(mode="json") for s in split_shows]
        return _replace_snapshot(path, _dump(data))

    def save_checkpoint(
        self,
        raw_items: list[RawShowItem],
        shows: list[Show],
    ) -> tuple[Path, Path]:
        raw_path = self._root / "raw_items.json"
        show_path = self._root / "shows.json"
        raw_payload = _dump([item.model_dump(mode="json") for item in raw_items])
        split_shows = _split_shows(shows)
        show_payload = _dump([show.model_dump(mode="json") for show in split_shows])
        raw_temp: Path | None = None
        show_temp: Path | None = None
        try:
            raw_temp = stage_bytes(raw_path, raw_payload)
            show_temp = stage_bytes(show_path, show_payload)
            raw_temp.replace(raw_path)
            show_temp.replace(show_path)
        finally:
            cleanup_staged(raw_temp, show_temp)
        return raw_path, show_path

    def save_result(self, result: CrawlResult) -> Path:
        path = self._root / "result.json"
        path.write_bytes(_dump(result.model_dump(mode="json")))
        return path


def make_run_dir(base: str | Path, run_subdir: bool = True) -> Path:
    root = Path(base)
    if run_subdir:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        root = root / "runs" / stamp
    root.mkdir(parents=True, exist_ok=True)
    return root
