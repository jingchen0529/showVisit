"""云端集中存储适配器：实现 Storage 抽象接口，将采集产物实时写入中央 PostgreSQL 服务。"""

from __future__ import annotations

from pathlib import Path

from app.core import paths
from app.models import CrawlResult, RawShowItem, Show
from app.repositories.storage.base import Storage
from app.services.remote_client import get_remote_client


class RemoteStorage(Storage):
    """桌面端云端存储实现（每次采集任务新建一个实例，以追踪 preexisting 统计）。"""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root or (paths.data_dir() / "cloud_runs")
        self._written_show_ids: set[str] = set()
        self._preexisting_show_ids: set[str] = set()

    @property
    def root(self) -> Path:
        return self._root

    def _record_ids(self, resp: dict) -> None:
        written = resp.get("written_ids") or []
        preexisting = set(resp.get("preexisting_ids") or [])
        for sid in written:
            if not sid or sid in self._written_show_ids:
                continue
            self._written_show_ids.add(sid)
            if sid in preexisting:
                self._preexisting_show_ids.add(sid)

    def save_raw(self, items: list[RawShowItem]) -> Path:
        if not items:
            return self._root
        get_remote_client().request_json(
            "POST",
            "/api/client/ingest/raw",
            json_body={"items": [item.model_dump(mode="json") for item in items]},
        )
        return self._root

    def save_shows(self, shows: list[Show]) -> Path:
        if not shows:
            return self._root
        resp = get_remote_client().request_json(
            "POST",
            "/api/client/ingest/shows",
            json_body={"shows": [show.model_dump(mode="json") for show in shows]},
        )
        if isinstance(resp, dict):
            self._record_ids(resp)
        return self._root

    def save_checkpoint(
        self,
        raw_items: list[RawShowItem],
        shows: list[Show],
    ) -> tuple[Path, Path]:
        resp = get_remote_client().request_json(
            "POST",
            "/api/client/ingest/checkpoint",
            json_body={
                "raw_items": [item.model_dump(mode="json") for item in raw_items],
                "shows": [show.model_dump(mode="json") for show in shows],
            },
        )
        if isinstance(resp, dict):
            self._record_ids(resp)
        return self._root, self._root

    def save_result(self, result: CrawlResult) -> Path:
        get_remote_client().request_json(
            "POST",
            "/api/client/ingest/run",
            json_body={"payload": result.model_dump(mode="json")},
        )
        return self._root

    def count_shows(self) -> tuple[int, int] | None:
        try:
            st = get_remote_client().request_json("GET", "/api/client/shows/stats")
            total = int(st.get("total_shows", 0))
            return total, total
        except Exception:
            return None

    def count_preexisting_rows(self, shows: list[Show]) -> int | None:
        return sum(1 for s in shows if s.id and s.id in self._preexisting_show_ids)
