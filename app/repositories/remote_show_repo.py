"""云端共享演出数据查询仓储：与 ShowRepository 保持逐方法接口一致。"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from app.repositories.show_repo import ShowQuery
from app.services.license_client import get_license_client
from app.services.remote_client import RemoteCloudError, get_remote_client


def _query_params(
    q: ShowQuery,
    *,
    sort_by: str | None = None,
    descending: bool | None = None,
    include_paging: bool = True,
) -> dict[str, Any]:
    params: dict[str, Any] = {"dedupe": q.dedupe}
    for key in (
        "source",
        "city",
        "category",
        "status",
        "perf_state",
        "keyword",
        "date",
        "date_from",
        "date_to",
        "confirmed_from",
        "confirmed_to",
    ):
        val = getattr(q, key, None)
        if val is not None and val != "":
            params[key] = val
    if q.detail_pending is not None:
        params["detail_pending"] = q.detail_pending
    if include_paging:
        params["limit"] = q.limit
        params["offset"] = q.offset
    if sort_by is not None:
        params["sort_by"] = sort_by
    if descending is not None:
        params["desc"] = descending
    return params


def _clear_body(
    q: ShowQuery, *, scope: str, ids: list[str] | None = None, confirm: bool = False
) -> dict[str, Any]:
    body: dict[str, Any] = {"scope": scope, "ids": ids or []}
    if confirm:
        body["confirm"] = True
    for key in (
        "source",
        "city",
        "category",
        "status",
        "perf_state",
        "keyword",
        "date",
        "date_from",
        "date_to",
        "confirmed_from",
        "confirmed_to",
        "detail_pending",
    ):
        val = getattr(q, key, None)
        if val is not None:
            body[key] = val
    return body


class RemoteShowRepository:
    def __init__(self, server_url: str | None = None) -> None:
        url = (server_url or get_license_client().effective_server_url()).rstrip("/")
        self._db_path = f"cloud://{url}" if url else "cloud://"

    def exists(self) -> bool:
        return True

    def stats(self) -> dict[str, int]:
        return get_remote_client().request_json("GET", "/api/client/shows/stats")

    def facets(self) -> dict[str, list[str]]:
        return get_remote_client().request_json("GET", "/api/client/shows/facets")

    def count(self, q: ShowQuery) -> int:
        params = _query_params(q, include_paging=False)
        params["limit"] = 1
        params["offset"] = 0
        data = get_remote_client().request_json("GET", "/api/client/shows", params=params)
        return int(data.get("total", 0))

    def list_shows(
        self,
        q: ShowQuery,
        sort_by: str = "start_time",
        descending: bool = False,
    ) -> list[dict[str, Any]]:
        params = _query_params(q, sort_by=sort_by, descending=descending, include_paging=True)
        data = get_remote_client().request_json("GET", "/api/client/shows", params=params)
        return list(data.get("items") or [])

    def get_show(self, show_id: str) -> dict[str, Any] | None:
        try:
            return get_remote_client().request_json(
                "GET", f"/api/client/shows/{quote(show_id, safe='')}"
            )
        except RemoteCloudError as exc:
            if exc.status_code == 404:
                return None
            raise

    def update_show(self, show_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        try:
            return get_remote_client().request_json(
                "PATCH",
                f"/api/client/shows/{quote(show_id, safe='')}",
                json_body=patch,
            )
        except RemoteCloudError as exc:
            if exc.status_code == 404:
                return None
            raise

    def iter_for_export(
        self, q: ShowQuery, ids: list[str] | None = None
    ) -> list[dict[str, Any]]:
        params_list: list[tuple[str, Any]] = [("format", "json")]
        for k, v in _query_params(q, include_paging=False).items():
            params_list.append((k, v))
        if ids:
            for item_id in ids:
                if item_id:
                    params_list.append(("ids", item_id))
        data = get_remote_client().request_json(
            "GET", "/api/client/shows/export", params=params_list
        )
        return list(data) if isinstance(data, list) else []

    def preview_clear(
        self,
        q: ShowQuery,
        *,
        scope: str,
        ids: list[str] | None = None,
    ) -> dict[str, int]:
        data = get_remote_client().request_json(
            "POST",
            "/api/client/shows/clear/preview",
            json_body=_clear_body(q, scope=scope, ids=ids, confirm=False),
        )
        return {
            "events": int(data.get("events", 0)),
            "channel_rows": int(data.get("channel_rows", 0)),
            "raw_items": int(data.get("raw_items", 0)),
        }

    def delete_shows(
        self, q: ShowQuery, ids: list[str] | None = None
    ) -> dict[str, int]:
        scope = "selected" if ids else "filtered"
        data = get_remote_client().request_json(
            "POST",
            "/api/client/shows/clear",
            json_body=_clear_body(q, scope=scope, ids=ids, confirm=True),
        )
        deleted = data.get("deleted") or {}
        return {
            "shows": int(deleted.get("shows", 0)),
            "raw_items": int(deleted.get("raw_items", 0)),
        }

    def clear_data(self) -> dict[str, int]:
        data = get_remote_client().request_json(
            "POST",
            "/api/client/shows/clear",
            json_body={"scope": "all", "confirm": True},
        )
        deleted = data.get("deleted") or {}
        return {
            "shows": int(deleted.get("shows", 0)),
            "raw_items": int(deleted.get("raw_items", 0)),
            "crawl_runs": int(deleted.get("crawl_runs", 0)),
        }
