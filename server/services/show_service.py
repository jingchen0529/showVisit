"""云端全局共享演出数据服务：入库防劣化保护、跨渠道去重查询、统计与清除预览。

本服务与本地 SqliteStorage / ShowRepository 保持严格语义一致：
- 按场次幂等拆分（split_show_by_sessions）
- 防劣化保护：完整详情不被不完整/缺失场次的快照覆盖；只有确认新快照完整时才清理历史缺失场次
- 保留首次入库时间 crawled_at，重采仅刷新 last_confirmed_at
- 跨渠道去重（event_group_id）与 channel_offers 聚合
- 后端准确计算清除影响范围（events / channel_rows / raw_items）
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import (
    String,
    and_,
    case,
    cast,
    delete,
    func,
    literal,
    or_,
    select,
    tuple_,
    update,
)
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.core.source_catalog import SOURCE_LABELS
from app.models import PriceRange, RawShowItem, Show
from app.pipeline.dedupe import available_single_prices, event_group_id
from app.pipeline.normalize import split_show_by_sessions
from app.repositories.show_repo import (
    _EXCLUDED_CATEGORIES,
    _PERF_STATE_TIME_OP,
    _SHOW_UPDATE_FIELDS,
    _SHOW_UPDATE_NESTED_FIELDS,
    _SORTABLE,
    ShowQuery,
    _local_day_range,
)
from app.repositories.storage.sqlite_store import SqliteStorage
from server.models import (
    AdminUser,
    CloudCity,
    CloudCrawlRun,
    CloudRawItem,
    CloudShow,
    LicenseKey,
)

logger = logging.getLogger(__name__)


def scoped_show_key(owner_user_id: int | None, show_id: str) -> str:
    """将规范场次 ID 映射为按账号隔离的全局唯一存储主键。"""
    if owner_user_id is None:
        return show_id
    prefix = f"u{owner_user_id}::"
    if show_id.startswith(prefix):
        return show_id
    return f"{prefix}{show_id}"


def canonical_show_id(row: CloudShow) -> str:
    if row.show_id:
        return row.show_id
    if row.owner_user_id is not None:
        prefix = f"u{row.owner_user_id}::"
        if row.id.startswith(prefix):
            return row.id[len(prefix) :]
    return row.id


def _exact_owner_clause(col: Any, owner_user_id: int | None) -> Any:
    return col.is_(None) if owner_user_id is None else col == owner_user_id


def _strip_timestamps(payload: dict[str, Any]) -> dict[str, Any]:
    data = dict(payload)
    data.pop("crawled_at", None)
    data.pop("normalized_at", None)
    return data


def _extract_index_fields(show: Show) -> tuple[str, bool, bool, int]:
    extras = show.extras if isinstance(show.extras, dict) else {}
    grp = str(extras.get("event_group_id") or "").strip()
    detail_pending = bool(extras.get("detail_pending"))
    detail_complete = bool(extras.get("detail_complete"))
    tier_count = int(extras.get("ticket_tier_count") or 0)
    if tier_count == 0 and show.sessions:
        tier_count = sum(len(s.ticket_tiers or []) for s in show.sessions)
    return grp, detail_pending, detail_complete, tier_count


def _row_to_show_dict(row: CloudShow, *, canonical_id: bool = True) -> dict[str, Any]:
    data = dict(row.payload or {})
    canonical = canonical_show_id(row)
    data["record_id"] = row.id
    data["show_id"] = canonical
    data["id"] = canonical if canonical_id else row.id
    data["owner_user_id"] = row.owner_user_id
    data["crawled_at"] = row.crawled_at
    data["last_confirmed_at"] = row.last_confirmed_at
    data["last_license_id"] = row.last_license_id
    return data


def _rows_to_show_dicts(
    db: Session,
    rows: list[CloudShow],
    *,
    canonical_id: bool = True,
) -> list[dict[str, Any]]:
    items = [_row_to_show_dict(row, canonical_id=canonical_id) for row in rows]
    owner_ids = {row.owner_user_id for row in rows if row.owner_user_id is not None}
    license_ids = {row.last_license_id for row in rows if row.last_license_id is not None}

    owners: dict[int, dict[str, Any]] = {}
    if owner_ids:
        for uid, username, real_name in db.execute(
            select(AdminUser.id, AdminUser.username, AdminUser.real_name).where(
                AdminUser.id.in_(owner_ids)
            )
        ).all():
            owners[uid] = {"id": uid, "username": username, "real_name": real_name}

    license_admins: dict[int, dict[str, Any]] = {}
    if license_ids:
        owner_col = func.coalesce(LicenseKey.owner_user_id, LicenseKey.created_by)
        for license_id, uid, username, real_name in db.execute(
            select(LicenseKey.id, AdminUser.id, AdminUser.username, AdminUser.real_name)
            .outerjoin(AdminUser, AdminUser.id == owner_col)
            .where(LicenseKey.id.in_(license_ids))
        ).all():
            if username:
                license_admins[license_id] = {
                    "id": uid,
                    "username": username,
                    "real_name": real_name,
                }

    for row, item in zip(rows, items):
        owner_info = owners.get(row.owner_user_id) if row.owner_user_id is not None else None
        lic_admin = (
            license_admins.get(row.last_license_id)
            if row.last_license_id is not None
            else None
        )
        effective_admin = lic_admin or owner_info
        item["owner_admin"] = owner_info
        item["last_license_admin"] = (
            {
                "username": effective_admin["username"],
                "real_name": effective_admin["real_name"],
            }
            if effective_admin
            else None
        )
    return items


def _group_expr() -> Any:
    owner_part = func.coalesce(cast(CloudShow.owner_user_id, String), literal("0"))
    event_part = func.coalesce(
        func.nullif(CloudShow.event_group_id, ""),
        func.nullif(CloudShow.show_id, ""),
        CloudShow.id,
    )
    return owner_part.concat(literal("::")).concat(event_part)


def _apply_filters(
    stmt: Any, q: ShowQuery, *, owner_user_id: int | None = None
) -> Any:
    clauses: list[Any] = []
    if owner_user_id is not None:
        clauses.append(CloudShow.owner_user_id == owner_user_id)
    if q.source:
        clauses.append(CloudShow.source == q.source)
    if q.city and q.city.lower() not in ("all", "全部", ""):
        c = q.city.strip()
        c_clean = (
            c.replace("中国", "").replace("市", "").replace("特别行政区", "").strip()
        )
        if c_clean and c_clean != c:
            clauses.append(
                or_(
                    CloudShow.city == c,
                    CloudShow.city == c_clean,
                    CloudShow.city.like(f"%{c_clean}%"),
                )
            )
        else:
            clauses.append(
                or_(CloudShow.city == c, CloudShow.city.like(f"%{c}%"))
            )
    if q.category:
        clauses.append(CloudShow.category == q.category)
    if q.status:
        clauses.append(CloudShow.status == q.status)
    if q.perf_state:
        if q.perf_state == "cancelled":
            clauses.append(CloudShow.status == "cancelled")
        elif q.perf_state in _PERF_STATE_TIME_OP:
            today = datetime.now().strftime("%Y-%m-%d")
            day_col = func.substr(CloudShow.start_time, 1, 10)
            op = _PERF_STATE_TIME_OP[q.perf_state]
            if op == ">":
                time_cond = day_col > today
            elif op == "=":
                time_cond = day_col == today
            else:
                time_cond = day_col < today
            clauses.append(
                and_(
                    or_(CloudShow.status.is_(None), CloudShow.status != "cancelled"),
                    CloudShow.start_time.is_not(None),
                    CloudShow.start_time != "",
                    func.substr(CloudShow.start_time, 5, 1) == "-",
                    time_cond,
                )
            )
    if q.keyword:
        clauses.append(CloudShow.title.ilike(f"%{q.keyword}%"))

    start_utc, end_utc = _local_day_range(
        q.date_from or q.date, q.date_to or q.date
    )
    if start_utc:
        clauses.append(CloudShow.crawled_at >= start_utc)
    if end_utc:
        clauses.append(CloudShow.crawled_at < end_utc)

    confirmed_start, confirmed_end = _local_day_range(
        q.confirmed_from, q.confirmed_to
    )
    if confirmed_start:
        clauses.append(CloudShow.last_confirmed_at >= confirmed_start)
    if confirmed_end:
        clauses.append(CloudShow.last_confirmed_at < confirmed_end)

    if q.detail_pending is True:
        clauses.append(CloudShow.detail_pending.is_(True))
    elif q.detail_pending is False:
        clauses.append(CloudShow.detail_pending.is_(False))

    if _EXCLUDED_CATEGORIES:
        clauses.append(
            or_(
                CloudShow.category.is_(None),
                CloudShow.category.notin_(list(_EXCLUDED_CATEGORIES)),
            )
        )

    if clauses:
        stmt = stmt.where(and_(*clauses))
    return stmt


def _attach_channel_offers(
    db: Session,
    items: list[dict[str, Any]],
    *,
    canonical_id: bool = True,
) -> list[dict[str, Any]]:
    group_ids = list(
        {
            str((s.get("extras") or {}).get("event_group_id") or "")
            for s in items
        }
        - {""}
    )
    item_owners = {s.get("owner_user_id") for s in items}
    groups: dict[tuple[int | None, str], list[dict[str, Any]]] = {}
    for start in range(0, len(group_ids), 300):
        chunk = group_ids[start : start + 300]
        stmt = (
            select(CloudShow)
            .where(CloudShow.event_group_id.in_(chunk))
            .order_by(CloudShow.source.asc(), CloudShow.id.asc())
        )
        if len(item_owners) == 1:
            only_owner = next(iter(item_owners))
            stmt = stmt.where(_exact_owner_clause(CloudShow.owner_user_id, only_owner))
        rows = db.execute(stmt).scalars().all()
        for row in rows:
            show = _row_to_show_dict(row, canonical_id=canonical_id)
            key = (row.owner_user_id, row.event_group_id)
            groups.setdefault(key, []).append(
                {
                    k: show.get(k)
                    for k in (
                        "id",
                        "source",
                        "source_id",
                        "url",
                        "title",
                        "sessions",
                        "price",
                        "status",
                        "crawled_at",
                        "last_confirmed_at",
                    )
                }
            )
    for item in items:
        key = (
            item.get("owner_user_id"),
            str((item.get("extras") or {}).get("event_group_id") or ""),
        )
        offers = groups.get(key, []) if key[1] else []
        item["channel_offers"] = offers if len(offers) > 1 else []
    return items


# ---------------------------------------------------------------------------
# 写入（支持按账号隔离、防劣化与原子 checkpoint）
# ---------------------------------------------------------------------------


def _prepare_raw(
    db: Session,
    items: list[RawShowItem],
    *,
    owner_user_id: int | None = None,
    lock_rows: bool = False,
) -> tuple[
    list[RawShowItem],
    dict[tuple[str, str], CloudRawItem],
    set[tuple[str, str]],
]:
    seen: set[tuple[str, str]] = set()
    unique_rev: list[RawShowItem] = []
    for item in reversed(items):
        if item.source_id:
            key = (item.source.value, item.source_id)
            if key in seen:
                continue
            seen.add(key)
        unique_rev.append(item)
    unique_items = list(reversed(unique_rev))

    keys = [(i.source.value, i.source_id) for i in unique_items if i.source_id]
    existing_map: dict[tuple[str, str], CloudRawItem] = {}
    for start in range(0, len(keys), 200):
        chunk = keys[start : start + 200]
        stmt = select(CloudRawItem).where(
            _exact_owner_clause(CloudRawItem.owner_user_id, owner_user_id),
            tuple_(CloudRawItem.source, CloudRawItem.source_id).in_(chunk),
        )
        if lock_rows:
            stmt = stmt.order_by(CloudRawItem.id).with_for_update()
        rows = db.scalars(stmt).all()
        for row in rows:
            existing_map[(row.source, row.source_id)] = row

    protected: set[tuple[str, str]] = set()
    for item in unique_items:
        key = (item.source.value, item.source_id)
        old_row = existing_map.get(key)
        if old_row is None:
            continue
        old_count, old_complete, old_tiers = SqliteStorage._raw_session_quality(
            old_row.payload
        )
        new_count, new_complete, new_tiers = SqliteStorage._raw_session_quality(
            item.model_dump(mode="json")
        )
        if old_complete and not new_complete:
            protected.add(key)
        elif old_count > 0 and new_count == 0:
            protected.add(key)
        elif old_count > new_count and not new_complete:
            protected.add(key)
        elif old_tiers > new_tiers and not new_complete:
            protected.add(key)
    return unique_items, existing_map, protected


def _apply_raw(
    db: Session,
    unique_items: list[RawShowItem],
    existing_map: dict[tuple[str, str], CloudRawItem],
    blocked: set[tuple[str, str]],
    *,
    owner_user_id: int | None = None,
) -> int:
    written = 0
    now = utc_now()
    for item in unique_items:
        key = (item.source.value, item.source_id)
        if key in blocked:
            continue
        payload = item.model_dump(mode="json")
        crawled_iso = item.crawled_at.isoformat() if item.crawled_at else None
        old_row = existing_map.get(key)
        if old_row is not None:
            old_row.title = item.title
            old_row.payload = payload
            old_row.crawled_at = crawled_iso
            old_row.updated_at = now
        else:
            new_row = CloudRawItem(
                owner_user_id=owner_user_id,
                source=item.source.value,
                source_id=item.source_id,
                title=item.title,
                payload=payload,
                crawled_at=crawled_iso,
                updated_at=now,
            )
            db.add(new_row)
            existing_map[key] = new_row
        written += 1
    return written


def _prepare_shows(
    db: Session,
    shows: list[Show],
    *,
    owner_user_id: int | None = None,
) -> tuple[
    list[Show],
    dict[str, CloudShow],
    dict[tuple[str, str], list[CloudShow]],
    set[tuple[str, str]],
    set[tuple[str, str]],
]:
    split_shows: list[Show] = []
    for show in shows:
        if show.sessions:
            split_shows.extend(split_show_by_sessions(show))
        else:
            split_shows.append(show)

    incoming_by_key: dict[tuple[str, str], list[Show]] = {}
    for show in split_shows:
        if show.source_id:
            incoming_by_key.setdefault(
                (show.source.value, show.source_id), []
            ).append(show)

    existing_by_id: dict[str, CloudShow] = {}
    existing_by_key: dict[tuple[str, str], list[CloudShow]] = {}
    keys = list(incoming_by_key)
    for start in range(0, len(keys), 200):
        chunk = keys[start : start + 200]
        rows = (
            db.execute(
                select(CloudShow)
                .where(
                    _exact_owner_clause(CloudShow.owner_user_id, owner_user_id),
                    tuple_(CloudShow.source, CloudShow.source_id).in_(chunk),
                )
                .order_by(CloudShow.id.asc())
            )
            .scalars()
            .all()
        )
        for row in rows:
            existing_by_id[row.id] = row
            existing_by_key.setdefault((row.source, row.source_id), []).append(row)

    # Also check direct IDs for shows without source_id
    id_only = [
        scoped_show_key(owner_user_id, s.id)
        for s in split_shows
        if not s.source_id and scoped_show_key(owner_user_id, s.id) not in existing_by_id
    ]
    if id_only:
        rows = (
            db.execute(select(CloudShow).where(CloudShow.id.in_(id_only)))
            .scalars()
            .all()
        )
        for row in rows:
            existing_by_id[row.id] = row

    protected_keys: set[tuple[str, str]] = set()
    complete_keys: set[tuple[str, str]] = set()
    import orjson

    for key, incoming in incoming_by_key.items():
        new_quality = SqliteStorage._show_payload_quality(
            [orjson.dumps(s.model_dump(mode="json")).decode() for s in incoming]
        )
        new_count, new_enriched, new_complete, new_tiers = new_quality
        if new_complete:
            complete_keys.add(key)
        existing_rows = existing_by_key.get(key) or []
        if not existing_rows:
            continue
        old_quality = SqliteStorage._show_payload_quality(
            [orjson.dumps(r.payload).decode() for r in existing_rows]
        )
        old_count, old_enriched, old_complete, old_tiers = old_quality
        if old_complete and not new_complete:
            protected_keys.add(key)
        elif old_enriched and not new_enriched:
            protected_keys.add(key)
        elif old_count > new_count and not new_complete:
            protected_keys.add(key)
        elif old_tiers > new_tiers and not new_complete:
            protected_keys.add(key)

    return split_shows, existing_by_id, existing_by_key, protected_keys, complete_keys


def _apply_shows(
    db: Session,
    shows: list[Show],
    existing_by_id: dict[str, CloudShow],
    existing_by_key: dict[tuple[str, str], list[CloudShow]],
    blocked_keys: set[tuple[str, str]],
    complete_keys: set[tuple[str, str]],
    *,
    owner_user_id: int | None = None,
    license_id: int | None = None,
) -> dict[str, Any]:
    accepted_shows: list[Show] = []
    emitted_blocked: set[tuple[str, str]] = set()
    written_ids: list[str] = []
    preexisting_ids: list[str] = []
    skipped_unchanged = 0

    for s in shows:
        key = (s.source.value, s.source_id)
        crawled_iso = s.crawled_at.isoformat() if s.crawled_at else None
        storage_id = scoped_show_key(owner_user_id, s.id)
        if key in blocked_keys:
            if s.id:
                written_ids.append(s.id)
                preexisting_ids.append(s.id)
            if key not in emitted_blocked:
                for old_row in existing_by_key.get(key, []):
                    if crawled_iso:
                        old_row.last_confirmed_at = crawled_iso
                    if license_id is not None:
                        old_row.last_license_id = license_id
                emitted_blocked.add(key)
            continue

        old_row = existing_by_id.get(storage_id)
        if old_row and (old_row.payload.get("extras") or {}).get("price_edited"):
            # 采集更新票档、状态等公开信息，不撤销人工定价。
            s = s.model_copy(deep=True)
            s.price = PriceRange.model_validate(old_row.payload["price"])
            s.extras.update(price_edited=True, session_price_missing=False, price_raw=s.price.raw)
        accepted_shows.append(s)
        payload = s.model_dump(mode="json")
        if s.id:
            written_ids.append(s.id)
            if old_row is not None:
                preexisting_ids.append(s.id)

        if old_row is not None and _strip_timestamps(old_row.payload) == _strip_timestamps(
            payload
        ):
            skipped_unchanged += 1
            if crawled_iso:
                old_row.last_confirmed_at = crawled_iso
            if license_id is not None:
                old_row.last_license_id = license_id
            continue

        grp, detail_pending, detail_complete, tier_count = _extract_index_fields(s)
        norm_iso = s.normalized_at.isoformat() if s.normalized_at else None
        start_iso = s.start_time.isoformat() if s.start_time else None

        if old_row is not None:
            # 刻意保留 old_row.crawled_at（首次采集时间），只刷新内容与 last_confirmed_at
            old_row.show_id = s.id
            old_row.title = s.title
            old_row.city = s.venue.city
            old_row.venue_name = s.venue.name
            old_row.category = s.category
            old_row.status = s.status.value
            old_row.min_price = s.price.min_price
            old_row.max_price = s.price.max_price
            old_row.start_time = start_iso
            old_row.url = s.url
            old_row.poster_url = s.poster_url
            old_row.event_group_id = grp
            old_row.detail_pending = detail_pending
            old_row.detail_complete = detail_complete
            old_row.ticket_tier_count = tier_count
            old_row.payload = payload
            old_row.normalized_at = norm_iso
            old_row.last_confirmed_at = crawled_iso
            if license_id is not None:
                old_row.last_license_id = license_id
        else:
            new_row = CloudShow(
                id=storage_id,
                owner_user_id=owner_user_id,
                show_id=s.id,
                source=s.source.value,
                source_id=s.source_id,
                title=s.title,
                city=s.venue.city,
                venue_name=s.venue.name,
                category=s.category,
                status=s.status.value,
                min_price=s.price.min_price,
                max_price=s.price.max_price,
                start_time=start_iso,
                url=s.url,
                poster_url=s.poster_url,
                event_group_id=grp,
                detail_pending=detail_pending,
                detail_complete=detail_complete,
                ticket_tier_count=tier_count,
                payload=payload,
                crawled_at=crawled_iso,
                normalized_at=norm_iso,
                last_confirmed_at=crawled_iso,
                last_license_id=license_id,
            )
            db.add(new_row)
            existing_by_id[storage_id] = new_row

    # 仅在确认新快照完整时才清理当前账号下历史上已消失的场次拆分行；
    # 不完整快照仅替换列表兜底行，绝不误删历史真实场次。
    ids_by_key: dict[tuple[str, str], list[str]] = {}
    canonical_by_key: dict[tuple[str, str], list[str]] = {}
    for s in accepted_shows:
        if s.source_id:
            ids_by_key.setdefault((s.source.value, s.source_id), []).append(
                scoped_show_key(owner_user_id, s.id)
            )
            canonical_by_key.setdefault((s.source.value, s.source_id), []).append(s.id)

    for (source, source_id), storage_ids in ids_by_key.items():
        if not storage_ids:
            continue
        if (source, source_id) in complete_keys:
            db.execute(
                delete(CloudShow).where(
                    _exact_owner_clause(CloudShow.owner_user_id, owner_user_id),
                    CloudShow.source == source,
                    CloudShow.source_id == source_id,
                    CloudShow.id.notin_(storage_ids),
                )
            )
        else:
            project_id = f"{source}:{source_id}"
            canonical_ids = canonical_by_key.get((source, source_id), [])
            has_real_session = any(
                rid.startswith(f"{project_id}:s:") for rid in canonical_ids
            )
            if has_real_session:
                fallback_ids = [
                    scoped_show_key(owner_user_id, fid)
                    for fid in (project_id, f"{project_id}:1")
                    if fid not in canonical_ids
                ]
                if fallback_ids:
                    db.execute(
                        delete(CloudShow).where(
                            _exact_owner_clause(CloudShow.owner_user_id, owner_user_id),
                            CloudShow.source == source,
                            CloudShow.source_id == source_id,
                            CloudShow.id.in_(fallback_ids),
                        )
                    )

    return {
        "written_ids": list(dict.fromkeys(written_ids)),
        "preexisting_ids": list(dict.fromkeys(preexisting_ids)),
        "skipped_unchanged": skipped_unchanged,
        "protected_count": len(blocked_keys),
    }


def ingest_raw_items(
    db: Session, items: list[RawShowItem], *, owner_user_id: int | None = None
) -> dict[str, Any]:
    unique_items, existing_map, protected = _prepare_raw(
        db, items, owner_user_id=owner_user_id
    )
    written = _apply_raw(
        db, unique_items, existing_map, protected, owner_user_id=owner_user_id
    )
    db.commit()
    return {"written": written, "protected": len(protected)}


def ingest_shows(
    db: Session,
    shows: list[Show],
    *,
    owner_user_id: int | None = None,
    license_id: int | None = None,
) -> dict[str, Any]:
    split_shows, existing_by_id, existing_by_key, protected, complete = _prepare_shows(
        db, shows, owner_user_id=owner_user_id
    )
    result = _apply_shows(
        db,
        split_shows,
        existing_by_id,
        existing_by_key,
        protected,
        complete,
        owner_user_id=owner_user_id,
        license_id=license_id,
    )
    db.commit()
    return result


def ingest_checkpoint(
    db: Session,
    raw_items: list[RawShowItem],
    shows: list[Show],
    *,
    owner_user_id: int | None = None,
    license_id: int | None = None,
) -> dict[str, Any]:
    unique_items, existing_raw, protected_raw = _prepare_raw(
        db, raw_items, owner_user_id=owner_user_id
    )
    split_shows, existing_by_id, existing_by_key, protected_shows, complete = (
        _prepare_shows(db, shows, owner_user_id=owner_user_id)
    )
    blocked = protected_raw | protected_shows
    raw_written = _apply_raw(
        db, unique_items, existing_raw, blocked, owner_user_id=owner_user_id
    )
    show_result = _apply_shows(
        db,
        split_shows,
        existing_by_id,
        existing_by_key,
        blocked,
        complete,
        owner_user_id=owner_user_id,
        license_id=license_id,
    )
    db.commit()
    return {
        "raw_written": raw_written,
        **show_result,
    }


def record_crawl_run(
    db: Session,
    payload: dict[str, Any],
    *,
    owner_user_id: int | None = None,
    license_id: int | None = None,
    device_fingerprint: str = "",
) -> int:
    row = CloudCrawlRun(
        owner_user_id=owner_user_id,
        license_id=license_id,
        device_fingerprint=device_fingerprint,
        payload=payload,
    )
    db.add(row)
    db.commit()
    return row.id


# ---------------------------------------------------------------------------
# 查询、统计、筛选面板、清除预览、修改与删除
# ---------------------------------------------------------------------------


def count_shows(
    db: Session, q: ShowQuery, *, owner_user_id: int | None = None
) -> int:
    if q.dedupe:
        stmt = select(func.count(func.distinct(_group_expr()))).select_from(CloudShow)
    else:
        stmt = select(func.count(CloudShow.id)).select_from(CloudShow)
    stmt = _apply_filters(stmt, q, owner_user_id=owner_user_id)
    return int(db.scalar(stmt) or 0)


def list_shows(
    db: Session,
    q: ShowQuery,
    *,
    sort_by: str = "start_time",
    descending: bool = False,
    owner_user_id: int | None = None,
    canonical_id: bool = True,
) -> list[dict[str, Any]]:
    col_name = sort_by if sort_by in _SORTABLE else "start_time"
    sort_col = getattr(CloudShow, col_name)
    order_clause = (
        sort_col.desc().nullslast() if descending else sort_col.asc().nullslast()
    )

    if q.dedupe:
        rn = func.row_number().over(
            partition_by=_group_expr(),
            order_by=[
                case((CloudShow.ticket_tier_count > 0, 0), else_=1),
                case((CloudShow.source.in_(["poly", "daeyes"]), 1), else_=0),
                case((CloudShow.detail_complete.is_(True), 1), else_=0).desc(),
                CloudShow.source.asc(),
                CloudShow.id.asc(),
            ],
        ).label("rn")
        base_stmt = _apply_filters(
            select(CloudShow.id, rn), q, owner_user_id=owner_user_id
        ).subquery()
        stmt = (
            select(CloudShow)
            .join(base_stmt, CloudShow.id == base_stmt.c.id)
            .where(base_stmt.c.rn == 1)
            .order_by(order_clause, CloudShow.id.asc())
            .offset(q.offset)
            .limit(q.limit)
        )
    else:
        stmt = (
            _apply_filters(select(CloudShow), q, owner_user_id=owner_user_id)
            .order_by(order_clause, CloudShow.id.asc())
            .offset(q.offset)
            .limit(q.limit)
        )

    rows = db.execute(stmt).scalars().all()
    items = _rows_to_show_dicts(db, rows, canonical_id=canonical_id)
    return _attach_channel_offers(db, items, canonical_id=canonical_id)


def find_show_row(
    db: Session, show_id: str, *, owner_user_id: int | None = None
) -> CloudShow | None:
    row = db.get(CloudShow, show_id)
    if row is None and owner_user_id is not None:
        row = db.get(CloudShow, scoped_show_key(owner_user_id, show_id))
    if row is None and owner_user_id is not None:
        row = db.execute(
            select(CloudShow).where(
                CloudShow.owner_user_id == owner_user_id,
                CloudShow.show_id == show_id,
            )
        ).scalar_one_or_none()
    if row is None and owner_user_id is None:
        row = db.execute(
            select(CloudShow)
            .where(CloudShow.show_id == show_id)
            .order_by(CloudShow.id.asc())
            .limit(1)
        ).scalar_one_or_none()
    return row


def get_show(
    db: Session,
    show_id: str,
    *,
    owner_user_id: int | None = None,
    canonical_id: bool = True,
) -> dict[str, Any] | None:
    row = find_show_row(db, show_id, owner_user_id=owner_user_id)
    if row is None:
        return None
    if owner_user_id is not None and row.owner_user_id != owner_user_id:
        return None
    return _attach_channel_offers(
        db,
        _rows_to_show_dicts(db, [row], canonical_id=canonical_id),
        canonical_id=canonical_id,
    )[0]


def iter_for_export(
    db: Session,
    q: ShowQuery,
    *,
    ids: list[str] | None = None,
    owner_user_id: int | None = None,
) -> list[dict[str, Any]]:
    if ids:
        unique_ids = list(dict.fromkeys(i for i in ids if i))
        if not unique_ids:
            return []
        candidate_ids = set(unique_ids)
        if owner_user_id is not None:
            candidate_ids |= {scoped_show_key(owner_user_id, i) for i in unique_ids}
        stmt = select(CloudShow).where(
            or_(
                CloudShow.id.in_(list(candidate_ids)),
                CloudShow.show_id.in_(unique_ids),
            )
        )
        if owner_user_id is not None:
            stmt = stmt.where(CloudShow.owner_user_id == owner_user_id)
        rows = db.execute(stmt).scalars().all()
        items = _rows_to_show_dicts(db, rows, canonical_id=True)
        by_key: dict[str, dict[str, Any]] = {}
        for r, item in zip(rows, items):
            by_key[r.id] = item
            if r.show_id:
                by_key.setdefault(r.show_id, item)
        selected: list[dict[str, Any]] = []
        seen_obj: set[int] = set()
        for req_id in unique_ids:
            item = by_key.get(req_id) or (
                by_key.get(scoped_show_key(owner_user_id, req_id))
                if owner_user_id is not None
                else None
            )
            if item is not None and id(item) not in seen_obj:
                seen_obj.add(id(item))
                selected.append(item)
        if q.dedupe:
            deduped: dict[tuple[int | None, str], dict[str, Any]] = {}
            for item in selected:
                key = (
                    item.get("owner_user_id"),
                    str((item.get("extras") or {}).get("event_group_id") or item["id"]),
                )
                deduped.setdefault(key, item)
            selected = list(deduped.values())
        return _attach_channel_offers(db, selected, canonical_id=True)

    from dataclasses import replace

    return list_shows(
        db,
        replace(q, limit=100_000, offset=0),
        owner_user_id=owner_user_id,
        canonical_id=True,
    )


def stats(db: Session, *, owner_user_id: int | None = None) -> dict[str, int]:
    start_local = datetime.now().astimezone().replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    start_utc = start_local.astimezone(UTC).replace(tzinfo=None).isoformat()
    end_utc = (
        (start_local + timedelta(days=1))
        .astimezone(UTC)
        .replace(tzinfo=None)
        .isoformat()
    )
    owner_cond = (
        [CloudShow.owner_user_id == owner_user_id] if owner_user_id is not None else []
    )
    total = int(
        db.scalar(select(func.count(CloudShow.id)).where(*owner_cond)) or 0
    )
    today_shows = int(
        db.scalar(
            select(func.count(CloudShow.id)).where(
                *owner_cond,
                CloudShow.crawled_at >= start_utc,
                CloudShow.crawled_at < end_utc,
            )
        )
        or 0
    )
    confirmed_col = func.coalesce(CloudShow.last_confirmed_at, CloudShow.crawled_at)
    today_confirmed = int(
        db.scalar(
            select(func.count(CloudShow.id)).where(
                *owner_cond,
                confirmed_col >= start_utc,
                confirmed_col < end_utc,
            )
        )
        or 0
    )
    return {
        "total_shows": total,
        "today_shows": today_shows,
        "today_confirmed_shows": today_confirmed,
    }


def facets(db: Session, *, owner_user_id: int | None = None) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {"source": [], "city": [], "category": [], "status": []}
    owner_cond = (
        [CloudShow.owner_user_id == owner_user_id] if owner_user_id is not None else []
    )
    for field_name in ("source", "category", "status"):
        col = getattr(CloudShow, field_name)
        vals = (
            db.execute(
                select(func.distinct(col))
                .where(*owner_cond, col.is_not(None), col != "")
                .order_by(col.asc())
            )
            .scalars()
            .all()
        )
        out[field_name] = [str(v) for v in vals]

    for src in SOURCE_LABELS:
        if src not in out["source"]:
            out["source"].append(src)
    out["category"] = [c for c in out["category"] if c not in _EXCLUDED_CATEGORIES]

    city_rows = db.execute(
        select(func.min(CloudCity.sort_order).label("so"), CloudCity.name)
        .group_by(CloudCity.name)
        .order_by(func.min(CloudCity.sort_order).asc(), CloudCity.name.asc())
    ).all()
    cities_list = [str(r[1]) for r in city_rows]
    existing = set(cities_list)
    show_cities = (
        db.execute(
            select(func.distinct(CloudShow.city)).where(
                *owner_cond, CloudShow.city.is_not(None), CloudShow.city != ""
            )
        )
        .scalars()
        .all()
    )
    for c in show_cities:
        cs = str(c)
        if cs and cs not in existing:
            cities_list.append(cs)
            existing.add(cs)
    out["city"] = cities_list
    return out


def _count_deletable_raw_items(
    db: Session,
    matched_ids: set[str],
    triples: set[tuple[int | None, str, str]],
) -> int:
    if not triples:
        return 0
    raw_count = 0
    for owner_id, source, source_id in triples:
        siblings = (
            db.execute(
                select(CloudShow.id).where(
                    _exact_owner_clause(CloudShow.owner_user_id, owner_id),
                    CloudShow.source == source,
                    CloudShow.source_id == source_id,
                )
            )
            .scalars()
            .all()
        )
        if any(str(sid) not in matched_ids for sid in siblings):
            continue
        raw_count += int(
            db.scalar(
                select(func.count(CloudRawItem.id)).where(
                    _exact_owner_clause(CloudRawItem.owner_user_id, owner_id),
                    CloudRawItem.source == source,
                    CloudRawItem.source_id == source_id,
                )
            )
            or 0
        )
    return raw_count


def _selected_rows_stmt(
    selected_ids: list[str], owner_user_id: int | None
) -> Any:
    candidate_ids = set(selected_ids)
    if owner_user_id is not None:
        candidate_ids |= {scoped_show_key(owner_user_id, i) for i in selected_ids}
    cond = or_(
        CloudShow.id.in_(list(candidate_ids)),
        CloudShow.show_id.in_(selected_ids),
    )
    if owner_user_id is not None:
        return and_(CloudShow.owner_user_id == owner_user_id, cond)
    return cond


def preview_clear(
    db: Session,
    q: ShowQuery,
    *,
    scope: str,
    ids: list[str] | None = None,
    owner_user_id: int | None = None,
) -> dict[str, int]:
    if scope == "all":
        show_cond = (
            [CloudShow.owner_user_id == owner_user_id]
            if owner_user_id is not None
            else []
        )
        raw_cond = (
            [CloudRawItem.owner_user_id == owner_user_id]
            if owner_user_id is not None
            else []
        )
        events = int(
            db.scalar(
                select(func.count(func.distinct(_group_expr()))).where(*show_cond)
            )
            or 0
        )
        rows = int(db.scalar(select(func.count(CloudShow.id)).where(*show_cond)) or 0)
        raw_items = int(
            db.scalar(select(func.count(CloudRawItem.id)).where(*raw_cond)) or 0
        )
        return {"events": events, "channel_rows": rows, "raw_items": raw_items}

    if scope == "selected":
        selected_ids = list(dict.fromkeys(i for i in (ids or []) if i))
        if not selected_ids:
            return {"events": 0, "channel_rows": 0, "raw_items": 0}
        rows = db.execute(
            select(
                CloudShow.id,
                CloudShow.owner_user_id,
                CloudShow.source,
                CloudShow.source_id,
                _group_expr().label("grp"),
            ).where(_selected_rows_stmt(selected_ids, owner_user_id))
        ).all()
    else:
        rows = db.execute(
            _apply_filters(
                select(
                    CloudShow.id,
                    CloudShow.owner_user_id,
                    CloudShow.source,
                    CloudShow.source_id,
                    _group_expr().label("grp"),
                ),
                q,
                owner_user_id=owner_user_id,
            )
        ).all()

    matched_ids = {str(r[0]) for r in rows}
    triples = {(r[1], str(r[2]), str(r[3])) for r in rows}
    events = len({str(r[4]) for r in rows})
    return {
        "events": events,
        "channel_rows": len(rows),
        "raw_items": _count_deletable_raw_items(db, matched_ids, triples),
    }


def delete_shows(
    db: Session,
    q: ShowQuery,
    *,
    ids: list[str] | None = None,
    owner_user_id: int | None = None,
) -> dict[str, int]:
    if ids:
        selected_ids = list(dict.fromkeys(i for i in ids if i))
        if not selected_ids:
            return {"shows": 0, "raw_items": 0}
        rows = db.execute(
            select(
                CloudShow.id,
                CloudShow.owner_user_id,
                CloudShow.source,
                CloudShow.source_id,
            ).where(_selected_rows_stmt(selected_ids, owner_user_id))
        ).all()
        target_ids = [str(r[0]) for r in rows]
        if target_ids:
            db.execute(delete(CloudShow).where(CloudShow.id.in_(target_ids)))
    else:
        rows = db.execute(
            _apply_filters(
                select(
                    CloudShow.id,
                    CloudShow.owner_user_id,
                    CloudShow.source,
                    CloudShow.source_id,
                ),
                q,
                owner_user_id=owner_user_id,
            )
        ).all()
        target_ids = [str(r[0]) for r in rows]
        if target_ids:
            for start in range(0, len(target_ids), 500):
                db.execute(
                    delete(CloudShow).where(
                        CloudShow.id.in_(target_ids[start : start + 500])
                    )
                )

    triples = {(r[1], str(r[2]), str(r[3])) for r in rows}
    raw_deleted = 0
    for owner_id, source, source_id in triples:
        sibling = db.execute(
            select(literal(1))
            .where(
                _exact_owner_clause(CloudShow.owner_user_id, owner_id),
                CloudShow.source == source,
                CloudShow.source_id == source_id,
            )
            .limit(1)
        ).first()
        if sibling is not None:
            continue
        res = db.execute(
            delete(CloudRawItem).where(
                _exact_owner_clause(CloudRawItem.owner_user_id, owner_id),
                CloudRawItem.source == source,
                CloudRawItem.source_id == source_id,
            )
        )
        raw_deleted += int(res.rowcount or 0)
    db.commit()
    return {"shows": len(rows), "raw_items": raw_deleted}


def clear_all_data(
    db: Session, *, owner_user_id: int | None = None
) -> dict[str, int]:
    show_cond = (
        [CloudShow.owner_user_id == owner_user_id] if owner_user_id is not None else []
    )
    raw_cond = (
        [CloudRawItem.owner_user_id == owner_user_id]
        if owner_user_id is not None
        else []
    )
    run_cond = (
        [CloudCrawlRun.owner_user_id == owner_user_id]
        if owner_user_id is not None
        else []
    )
    counts = {
        "shows": int(db.scalar(select(func.count(CloudShow.id)).where(*show_cond)) or 0),
        "raw_items": int(
            db.scalar(select(func.count(CloudRawItem.id)).where(*raw_cond)) or 0
        ),
        "crawl_runs": int(
            db.scalar(select(func.count(CloudCrawlRun.id)).where(*run_cond)) or 0
        ),
    }
    db.execute(delete(CloudShow).where(*show_cond))
    db.execute(delete(CloudRawItem).where(*raw_cond))
    db.execute(delete(CloudCrawlRun).where(*run_cond))
    db.commit()
    return counts


def render_export(items: list[dict[str, Any]], fmt: str) -> tuple[bytes, str, str]:
    import orjson
    from app.services.export import to_csv, to_xlsx

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    if fmt == "csv":
        return to_csv(items), "text/csv; charset=utf-8", f"shows_{stamp}.csv"
    if fmt == "json":
        return (
            orjson.dumps(items, option=orjson.OPT_INDENT_2),
            "application/json; charset=utf-8",
            f"shows_{stamp}.json",
        )
    return (
        to_xlsx(items),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        f"shows_{stamp}.xlsx",
    )


def update_show(
    db: Session,
    show_id: str,
    patch: dict[str, Any],
    *,
    owner_user_id: int | None = None,
    canonical_id: bool = True,
) -> dict[str, Any] | None:
    unknown = set(patch) - _SHOW_UPDATE_FIELDS
    if unknown:
        raise ValueError(f"不可修改字段: {', '.join(sorted(unknown))}")
    row = find_show_row(db, show_id, owner_user_id=owner_user_id)
    if row is None:
        return None
    if owner_user_id is not None and row.owner_user_id != owner_user_id:
        return None

    merged = dict(row.payload or {})
    merged["id"] = canonical_show_id(row)
    for key, value in patch.items():
        if key in _SHOW_UPDATE_NESTED_FIELDS and isinstance(value, dict):
            current = merged.get(key)
            current = current if isinstance(current, dict) else {}
            merged[key] = {**current, **value}
        else:
            merged[key] = value

    show = Show.model_validate(merged)
    if "price" in patch:
        show.extras["price_edited"] = True
        show.extras["session_price_missing"] = False
    show.extras["event_group_id"] = event_group_id(show)
    show.extras.update(available_single_prices(show))

    payload = show.model_dump(mode="json")
    grp, detail_pending, detail_complete, tier_count = _extract_index_fields(show)
    row.show_id = show.id
    row.title = show.title
    row.city = show.venue.city
    row.venue_name = show.venue.name
    row.category = show.category
    row.status = show.status.value
    row.min_price = show.price.min_price
    row.max_price = show.price.max_price
    row.start_time = show.start_time.isoformat() if show.start_time else None
    row.url = show.url
    row.poster_url = show.poster_url
    row.event_group_id = grp
    row.detail_pending = detail_pending
    row.detail_complete = detail_complete
    row.ticket_tier_count = tier_count
    row.payload = payload
    row.normalized_at = show.normalized_at.isoformat()
    db.commit()
    return _rows_to_show_dicts(db, [row], canonical_id=canonical_id)[0]
