from __future__ import annotations

import abc
from pathlib import Path
from uuid import uuid4

from app.models import CrawlResult, RawShowItem, Show


def stage_bytes(path: Path, payload: bytes) -> Path:
    """Write payload beside its target so the later replace stays atomic."""
    temp_path = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temp_path.write_bytes(payload)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    return temp_path


def cleanup_staged(*paths: Path | None) -> None:
    for path in paths:
        if path is not None:
            path.unlink(missing_ok=True)


class Storage(abc.ABC):
    @abc.abstractmethod
    def save_raw(self, items: list[RawShowItem]) -> Path:
        ...

    @abc.abstractmethod
    def save_shows(self, shows: list[Show]) -> Path:
        ...

    def save_checkpoint(
        self,
        raw_items: list[RawShowItem],
        shows: list[Show],
    ) -> tuple[Path, Path]:
        """Persist a compatible raw/show pair using the backend's public writes."""
        return self.save_raw(raw_items), self.save_shows(shows)

    @abc.abstractmethod
    def save_result(self, result: CrawlResult) -> Path:
        ...

    @property
    @abc.abstractmethod
    def root(self) -> Path:
        ...
