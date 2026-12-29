"""云端城市与平台主数据查询仓储：与 MetaRepository 保持逐方法接口一致。"""

from __future__ import annotations

from typing import Any

from app.services.remote_client import get_remote_client


class RemoteMetaRepository:
    def _fetch_meta(self, platform: str | None = None) -> dict[str, Any]:
        params = {"platform": platform} if platform else None
        data = get_remote_client().request_json("GET", "/api/client/meta", params=params)
        return data if isinstance(data, dict) else {}

    def get_all_meta(self, platform: str | None = None) -> dict[str, Any]:
        return self._fetch_meta(platform)

    def platforms(self) -> list[dict[str, Any]]:
        meta = self._fetch_meta()
        return [
            {
                "id": idx + 1,
                "code": code,
                "name": str((entry or {}).get("name") or code),
                "sort_order": int((entry or {}).get("sort_order") or idx),
            }
            for idx, (code, entry) in enumerate(meta.items())
        ]

    def cities(self, platform: str) -> list[dict[str, Any]]:
        meta = self._fetch_meta(platform)
        entry = meta.get(platform) or {}
        return list(entry.get("cities") or [])

    def city_snapshot(self, platform: str) -> tuple[list[dict[str, Any]], str]:
        meta = self._fetch_meta(platform)
        entry = meta.get(platform) or {}
        return list(entry.get("cities") or []), str(entry.get("cities_synced_at") or "")

    def categories(self, platform: str) -> list[dict[str, Any]]:
        meta = self._fetch_meta(platform)
        entry = meta.get(platform) or {}
        return list(entry.get("categories") or [])

    def sync_platform(self, platform: str) -> dict[str, Any]:
        return get_remote_client().request_json(
            "POST", f"/api/client/meta/sync/{platform}"
        )
