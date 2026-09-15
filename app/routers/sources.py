"""秀动元数据接口：动态城市/风格选项与音乐现场搜索。

前端切换到秀动平台时真实调用秀动 API 获取可选城市与分类（不硬编码），
并与大麦/猫眼共用一套采集参数入口（site_id / time_range 走 crawl 提交）。

城市 / 分类的落库式同步在 app/routers/meta.py（POST /api/meta/sync/{platform}）。
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.crawlers.maoyan.crawler import maoyan_supported_cities
from app.crawlers.showstart.client import ShowstartClient

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/sources/showstart", tags=["showstart"])

# options 结果短缓存：秀动城市/风格字典变动频率极低，10 分钟内复用
_CACHE_TTL_SECONDS = 600
_cache: dict[str, Any] = {"ts": 0.0, "data": None}


def _get_cached() -> dict[str, Any] | None:
    if _cache["data"] is not None and time.time() - _cache["ts"] < _CACHE_TTL_SECONDS:
        return _cache["data"]
    return None


def _with_maoyan_cities(data: dict[str, Any]) -> dict[str, Any]:
    return {**data, "maoyan_cities": maoyan_supported_cities()}


async def _fetch_options() -> dict[str, Any]:
    client = ShowstartClient()
    try:
        params, all_cities = await asyncio.gather(
            client.list_params(), client.all_city()
        )
    finally:
        await client.aclose()

    # allCity 提供展示元信息（热门/拼音首字母），params 提供可采集城市+风格
    city_meta: dict[str, dict[str, Any]] = {}
    for city in all_cities:
        name = str(city.get("name") or "")
        if not name:
            continue
        name_en = str(city.get("nameEn") or "")
        city_meta[name] = {
            "hot": city.get("isHot") == 1,
            "letter": (name_en[:1].upper() if name_en else "#"),
        }

    city_set: dict[str, str] = {}
    site_map: dict[str, list[dict[str, str]]] = {}
    style_set: dict[str, str] = {}
    for city in params:
        name = str(city.get("cityName") or "")
        code = str(city.get("cityCode") or "")
        if name and code:
            city_set.setdefault(name, code)
        sites: list[dict[str, str]] = []
        seen_sites: set[str] = set()
        for site in city.get("sites") or []:
            site_id = str(site.get("id") or "")
            site_name = str(site.get("filterName") or "").strip()
            if not site_id or not site_name or site_id in seen_sites:
                continue
            seen_sites.add(site_id)
            sites.append({"id": site_id, "name": site_name})
        if sites:
            site_map.setdefault(name, sites)
        for style in city.get("styles") or []:
            key = str(style.get("key") or "")
            show_name = str(style.get("showName") or "")
            if key and show_name:
                style_set.setdefault(show_name, key)

    cities = [
        {
            "code": code,
            "name": name,
            "hot": bool(city_meta.get(name, {}).get("hot")),
            "letter": str(city_meta.get(name, {}).get("letter") or "#"),
            "sites": site_map.get(name, []),
        }
        for name, code in sorted(city_set.items())
    ]
    styles = [{"key": key, "name": name} for name, key in sorted(style_set.items())]
    return {"cities": cities, "styles": styles}


@router.get("/options")
async def showstart_options() -> dict[str, Any]:
    """秀动可选城市与演出风格（真实调用秀动 API，带 10 分钟缓存）。"""
    cached = _get_cached()
    if cached is not None:
        return _with_maoyan_cities(cached)
    try:
        data = await asyncio.wait_for(_fetch_options(), timeout=20)
    except Exception as exc:  # noqa: BLE001
        logger.exception("showstart options fetch failed")
        raise HTTPException(status_code=502, detail=f"秀动接口获取失败: {exc}") from exc
    _cache["ts"] = time.time()
    _cache["data"] = data
    return _with_maoyan_cities(data)


@router.get("/sites")
async def showstart_sites(
    keyword: str = Query(..., min_length=1, max_length=30),
    city_code: str = Query(default="", max_length=10),
) -> dict[str, Any]:
    """按关键词搜索秀动音乐现场（场地），可选按城市代码过滤。"""
    client = ShowstartClient()
    try:
        sites = await client.site_search(keyword, city_code)
    except Exception as exc:  # noqa: BLE001
        logger.exception("showstart site search failed")
        raise HTTPException(status_code=502, detail=f"秀动场地搜索失败: {exc}") from exc
    finally:
        await client.aclose()
    items = [
        {
            "id": str(site.get("id") or ""),
            "name": str(site.get("name") or ""),
            "city": str(site.get("cityName") or ""),
        }
        for site in sites
        if site.get("id")
    ]
    return {"items": items}
