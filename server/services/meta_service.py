"""云端平台、城市与分类主数据服务（支持桌面端读取、后台维护与线上实时同步）。"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.cities import DYNAMIC_CITY_PLATFORMS, THEATRE_CITY_PLATFORMS
from app.core.clock import utc_now
from app.services.meta_sync import (
    _CATEGORY_SYNCABLE,
    _FETCHERS,
    _TIMEOUT_SECONDS,
    SyncOutcome,
    _dedupe,
)
from server.models import CloudCategory, CloudCity, CloudPlatform


def _format_city_for_desktop(city: CloudCity) -> dict[str, Any]:
    letter = (city.pinyin or "")[:1].upper()
    if not letter.isalpha():
        letter = "#"
    return {
        "name": city.name,
        "external_id": city.external_id,
        "pinyin": city.pinyin,
        "letter": letter,
        "hot": bool(city.is_hot),
        "sort_order": city.sort_order,
    }


def _city_snapshot(db: Session, platform: CloudPlatform) -> tuple[list[dict[str, Any]], str]:
    stamp = (
        db.scalar(
            select(func.coalesce(func.max(CloudCity.synced_at), "")).where(
                CloudCity.platform_id == platform.id
            )
        )
        or ""
    )
    rows = (
        db.execute(
            select(CloudCity)
            .where(
                CloudCity.platform_id == platform.id,
                CloudCity.enabled.is_(True),
                func.coalesce(CloudCity.synced_at, "") == stamp,
            )
            .order_by(CloudCity.sort_order.asc(), CloudCity.name.asc())
        )
        .scalars()
        .all()
    )
    return [_format_city_for_desktop(c) for c in rows], str(stamp)


def get_desktop_meta(
    db: Session, *, platform: str | None = None
) -> dict[str, Any]:
    """返回与本地 /api/meta 完全一致的平台城市与分类主数据结构。"""
    stmt = select(CloudPlatform).where(CloudPlatform.enabled.is_(True))
    if platform:
        stmt = stmt.where(CloudPlatform.code == platform)
    platforms = db.execute(stmt.order_by(CloudPlatform.sort_order.asc())).scalars().all()

    result: dict[str, Any] = {}
    for plat in platforms:
        cats = (
            db.execute(
                select(CloudCategory)
                .where(
                    CloudCategory.platform_id == plat.id,
                    CloudCategory.enabled.is_(True),
                )
                .order_by(CloudCategory.sort_order.asc(), CloudCategory.name.asc())
            )
            .scalars()
            .all()
        )
        cat_list = [
            {
                "name": c.name,
                "external_id": c.external_id,
                "param": c.param,
                "parent": c.parent_name,
                "sort_order": c.sort_order,
            }
            for c in cats
        ]
        if plat.code in DYNAMIC_CITY_PLATFORMS:
            cities, stamp = _city_snapshot(db, plat)
            result[plat.code] = {
                "name": plat.name,
                "sort_order": plat.sort_order,
                "cities": cities,
                "categories": cat_list,
                "cities_synced_at": stamp,
            }
        else:
            city_rows = (
                db.execute(
                    select(CloudCity)
                    .where(
                        CloudCity.platform_id == plat.id,
                        CloudCity.enabled.is_(True),
                    )
                    .order_by(CloudCity.sort_order.asc(), CloudCity.name.asc())
                )
                .scalars()
                .all()
            )
            result[plat.code] = {
                "name": plat.name,
                "sort_order": plat.sort_order,
                "cities": [_format_city_for_desktop(c) for c in city_rows],
                "categories": cat_list,
            }
    return result


def list_platforms_summary(db: Session) -> list[dict[str, Any]]:
    platforms = (
        db.execute(select(CloudPlatform).order_by(CloudPlatform.sort_order.asc()))
        .scalars()
        .all()
    )
    city_counts = dict(
        db.execute(
            select(CloudCity.platform_id, func.count(CloudCity.id)).group_by(
                CloudCity.platform_id
            )
        ).all()
    )
    enabled_counts = dict(
        db.execute(
            select(CloudCity.platform_id, func.count(CloudCity.id))
            .where(CloudCity.enabled.is_(True))
            .group_by(CloudCity.platform_id)
        ).all()
    )
    synced_map = dict(
        db.execute(
            select(
                CloudCity.platform_id, func.coalesce(func.max(CloudCity.synced_at), "")
            ).group_by(CloudCity.platform_id)
        ).all()
    )
    return [
        {
            "id": p.id,
            "code": p.code,
            "name": p.name,
            "baseUrl": p.base_url,
            "enabled": p.enabled,
            "sortOrder": p.sort_order,
            "cityTotal": int(city_counts.get(p.id, 0)),
            "cityEnabled": int(enabled_counts.get(p.id, 0)),
            "lastSyncedAt": str(synced_map.get(p.id, "") or ""),
            "syncSupported": p.code in _FETCHERS,
        }
        for p in platforms
    ]


def update_platform(
    db: Session,
    platform_id: int,
    *,
    name: str | None = None,
    base_url: str | None = None,
    enabled: bool | None = None,
    sort_order: int | None = None,
) -> dict[str, Any]:
    """更新平台主数据，不修改平台 code，避免破坏演出来源关联。"""
    platform = db.get(CloudPlatform, platform_id)
    if platform is None:
        raise HTTPException(status_code=404, detail="平台记录不存在")
    if name is not None:
        normalized_name = name.strip()
        if not normalized_name:
            raise HTTPException(status_code=422, detail="平台名称不能为空")
        platform.name = normalized_name
    if base_url is not None:
        platform.base_url = base_url.strip()
    if enabled is not None:
        platform.enabled = enabled
    if sort_order is not None:
        platform.sort_order = sort_order
    db.flush()
    return next(
        item for item in list_platforms_summary(db) if item["id"] == platform_id
    )


def serialize_city(city: CloudCity, platform_code: str, platform_name: str) -> dict[str, Any]:
    return {
        "id": city.id,
        "platformId": city.platform_id,
        "platformCode": platform_code,
        "platformName": platform_name,
        "name": city.name,
        "externalId": city.external_id,
        "pinyin": city.pinyin,
        "isHot": city.is_hot,
        "enabled": city.enabled,
        "sortOrder": city.sort_order,
        "syncedAt": city.synced_at,
    }


def list_cities(
    db: Session,
    *,
    platform: str | None = None,
    keyword: str | None = None,
    enabled: bool | None = None,
    is_hot: bool | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    stmt = select(CloudCity, CloudPlatform.code, CloudPlatform.name).join(
        CloudPlatform, CloudPlatform.id == CloudCity.platform_id
    )
    count_stmt = (
        select(func.count(CloudCity.id))
        .select_from(CloudCity)
        .join(CloudPlatform, CloudPlatform.id == CloudCity.platform_id)
    )
    if platform and platform.strip():
        cond = CloudPlatform.code == platform.strip()
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        cond = or_(
            CloudCity.name.ilike(kw),
            CloudCity.pinyin.ilike(kw),
            CloudCity.external_id.ilike(kw),
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if enabled is not None:
        stmt = stmt.where(CloudCity.enabled.is_(enabled))
        count_stmt = count_stmt.where(CloudCity.enabled.is_(enabled))
    if is_hot is not None:
        stmt = stmt.where(CloudCity.is_hot.is_(is_hot))
        count_stmt = count_stmt.where(CloudCity.is_hot.is_(is_hot))

    total = int(db.scalar(count_stmt) or 0)
    rows = db.execute(
        stmt.order_by(
            CloudPlatform.sort_order.asc(),
            CloudCity.sort_order.asc(),
            CloudCity.name.asc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [serialize_city(c, pcode, pname) for c, pcode, pname in rows],
        "total": total,
        "page": page,
        "pageSize": page_size,
    }


def create_city(
    db: Session,
    *,
    platform_code: str,
    name: str,
    external_id: str = "",
    pinyin: str = "",
    is_hot: bool = False,
    enabled: bool = True,
    sort_order: int = 999,
) -> dict[str, Any]:
    plat = db.execute(
        select(CloudPlatform).where(CloudPlatform.code == platform_code)
    ).scalar_one_or_none()
    if plat is None:
        raise HTTPException(status_code=404, detail=f"平台不存在: {platform_code}")
    city_name = name.strip()
    exists = db.execute(
        select(CloudCity).where(
            CloudCity.platform_id == plat.id, CloudCity.name == city_name
        )
    ).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(status_code=400, detail=f"该平台已存在城市: {city_name}")
    city = CloudCity(
        platform_id=plat.id,
        name=city_name,
        external_id=external_id.strip(),
        pinyin=pinyin.strip(),
        is_hot=is_hot,
        enabled=enabled,
        sort_order=sort_order,
        synced_at="",
    )
    db.add(city)
    db.flush()
    return serialize_city(city, plat.code, plat.name)


def update_city(
    db: Session,
    city_id: int,
    *,
    name: str | None = None,
    external_id: str | None = None,
    pinyin: str | None = None,
    is_hot: bool | None = None,
    enabled: bool | None = None,
    sort_order: int | None = None,
) -> dict[str, Any]:
    city = db.get(CloudCity, city_id)
    if city is None:
        raise HTTPException(status_code=404, detail="城市记录不存在")
    plat = db.get(CloudPlatform, city.platform_id)
    if name is not None:
        city.name = name.strip()
    if external_id is not None:
        city.external_id = external_id.strip()
    if pinyin is not None:
        city.pinyin = pinyin.strip()
    if is_hot is not None:
        city.is_hot = is_hot
    if enabled is not None:
        city.enabled = enabled
    if sort_order is not None:
        city.sort_order = sort_order
    db.flush()
    return serialize_city(city, plat.code if plat else "", plat.name if plat else "")


def delete_city(db: Session, city_id: int) -> None:
    city = db.get(CloudCity, city_id)
    if city is None:
        raise HTTPException(status_code=404, detail="城市记录不存在")
    db.delete(city)


async def sync_platform_to_cloud(db: Session, platform: str) -> dict[str, Any]:
    """从外部票务平台实时拉取最新城市与分类并写入云端数据库（保留客户手动 enabled 设置）。"""
    if platform not in _FETCHERS:
        raise HTTPException(status_code=404, detail=f"不支持同步的平台: {platform}")
    plat = db.execute(
        select(CloudPlatform).where(CloudPlatform.code == platform)
    ).scalar_one_or_none()
    if plat is None:
        raise HTTPException(status_code=404, detail=f"平台未初始化: {platform}")

    cities_raw, categories_raw = await asyncio.wait_for(
        _FETCHERS[platform](), timeout=_TIMEOUT_SECONDS + 10
    )
    cities = _dedupe(cities_raw, lambda row: row[1])
    categories = _dedupe(categories_raw, lambda row: (row[1], row[4]))
    stamp = utc_now().isoformat()

    outcome = SyncOutcome(platform=platform)
    outcome.cities_fetched = len(cities)
    outcome.categories_fetched = len(categories)

    preserve_display = platform in DYNAMIC_CITY_PLATFORMS
    allow_empty_ext = platform in THEATRE_CITY_PLATFORMS

    existing_cities = {
        c.name: c
        for c in db.execute(
            select(CloudCity).where(CloudCity.platform_id == plat.id)
        )
        .scalars()
        .all()
    }
    for _, name, ext_id, pinyin, is_hot, sort in cities:
        row = existing_cities.get(name)
        if row is None:
            db.add(
                CloudCity(
                    platform_id=plat.id,
                    name=name,
                    external_id=ext_id,
                    pinyin=pinyin,
                    is_hot=bool(is_hot),
                    enabled=True,
                    sort_order=int(sort),
                    synced_at=stamp,
                )
            )
            outcome.cities_added += 1
        else:
            if ext_id or allow_empty_ext:
                row.external_id = ext_id
            if pinyin and (not preserve_display or not (row.pinyin or "")):
                row.pinyin = pinyin
            if not preserve_display:
                row.is_hot = bool(is_hot)
            row.sort_order = int(sort)
            row.synced_at = stamp
            outcome.cities_updated += 1

    existing_cats = {
        (c.name, c.parent_name): c
        for c in db.execute(
            select(CloudCategory).where(CloudCategory.platform_id == plat.id)
        )
        .scalars()
        .all()
    }
    for _, name, ext_id, param, parent, sort in categories:
        row = existing_cats.get((name, parent))
        if row is None:
            db.add(
                CloudCategory(
                    platform_id=plat.id,
                    name=name,
                    external_id=ext_id,
                    param=param,
                    parent_name=parent,
                    enabled=True,
                    sort_order=int(sort),
                    synced_at=stamp,
                )
            )
            outcome.categories_added += 1
        else:
            if ext_id:
                row.external_id = ext_id
            if param:
                row.param = param
            row.sort_order = int(sort)
            row.synced_at = stamp
            outcome.categories_updated += 1

    db.commit()
    if platform not in _CATEGORY_SYNCABLE:
        outcome.categories_skipped = True
        if platform in DYNAMIC_CITY_PLATFORMS:
            outcome.warnings.append("本次只同步城市，分类保持不变")
        else:
            outcome.warnings.append(
                "该平台的分类映射（categoryId / ctl-tn 分流）线上不提供，仍使用内置值"
            )
    outcome.synced_at = stamp
    return outcome.as_dict()
