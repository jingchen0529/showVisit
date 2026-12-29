"""平台主数据 API：GET /api/meta 读取，POST /api/meta/sync/{platform} 同步。

同步把 data/city_meta 那份打包时固化的快照变成客户可自助刷新的功能：
支持同步的平台都走纯 HTTP（见 app/services/meta_sync），同步过的行会带上 synced_at，
之后每次启动的 seed 不再覆盖它们，否则客户刚同步到的城市会被旧快照打回去。
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

from app.core.cities import DYNAMIC_CITY_PLATFORMS
from app.core.config import load_config
from app.repositories.meta_repo import MetaRepository
from app.repositories.remote_meta_repo import RemoteMetaRepository
from app.services.license_client import get_license_client
from app.services.meta_sync import SUPPORTED_PLATFORMS, sync_platform

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")

# 同步串行化：不同平台写同一个库，也便于前端用统一 loading 状态
_sync_lock = asyncio.Lock()


def _repo() -> MetaRepository | RemoteMetaRepository:
    if get_license_client().is_cloud_enabled():
        return RemoteMetaRepository()
    cfg = load_config()
    return MetaRepository(Path(cfg.storage.db_path))


@router.get("/meta")
def get_meta(platform: str | None = Query(None)) -> dict:
    """平台主数据。

    不传 platform 时返回全部平台；传单个如 ?platform=damai 时返回对应
    城市（含 hot / letter，供热门与 A-Z 索引）与分类（含 external_id / param）。
    """
    repo = _repo()
    if isinstance(repo, RemoteMetaRepository):
        return repo.get_all_meta(platform=platform)
    platform_rows = repo.platforms()
    platform_info = {p["code"]: p for p in platform_rows}
    known = set(platform_info)
    platforms = [platform] if platform else [p["code"] for p in platform_rows]
    platforms = [p for p in platforms if p in known]
    result = {}
    for code in platforms:
        categories = repo.categories(code)
        base = {
            "name": platform_info[code].get("name") or code,
            "sort_order": platform_info[code].get("sort_order", 0),
        }
        if code in DYNAMIC_CITY_PLATFORMS:
            cities, stamp = repo.city_snapshot(code)
            result[code] = base | {
                "cities": cities, "categories": categories, "cities_synced_at": stamp,
            }
        else:
            result[code] = base | {"cities": repo.cities(code), "categories": categories}
    return result


@router.post("/meta/sync/{platform}")
async def sync_meta(platform: str) -> dict:
    """从平台线上接口同步城市 / 分类到云端或本地库。"""
    if platform not in SUPPORTED_PLATFORMS:
        raise HTTPException(
            status_code=404,
            detail=f"不支持同步的平台: {platform}"
            f"（可选 {', '.join(SUPPORTED_PLATFORMS)}）",
        )
    if _sync_lock.locked():
        raise HTTPException(status_code=409, detail="已有同步任务在进行，请稍候再试")

    repo = _repo()
    if isinstance(repo, RemoteMetaRepository):
        async with _sync_lock:
            return await asyncio.to_thread(repo.sync_platform, platform)

    cfg = load_config()
    async with _sync_lock:
        try:
            outcome = await sync_platform(platform, Path(cfg.storage.db_path))
        except (TimeoutError, asyncio.TimeoutError) as exc:
            logger.warning("meta sync timeout platform=%s", platform)
            raise HTTPException(
                status_code=504, detail=f"{platform} 同步超时，请稍后重试"
            ) from exc
        except Exception as exc:  # noqa: BLE001
            logger.exception("meta sync failed platform=%s", platform)
            raise HTTPException(
                status_code=502, detail=f"{platform} 同步失败: {exc}"
            ) from exc
    return outcome.as_dict()
