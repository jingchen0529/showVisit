"""后台桌面端采集记录查询路由（按授权/关联管理员、平台、状态与上报时间分页查询与统计）。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.source_catalog import SOURCE_LABELS
from server.deps import AdminPrincipal, get_db, require_permission
from server.models import AdminUser, CloudCrawlRun, LicenseKey
from server.responses import vben_ok

router = APIRouter(prefix="/api/admin/crawl-runs", tags=["admin-crawl-runs"])


def _parse_iso_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    s = str(value).strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(UTC).replace(tzinfo=None)
    return dt


def _local_day_utc_bounds(
    date_from: str | None, date_to: str | None
) -> tuple[datetime | None, datetime | None]:
    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from
    start_dt: datetime | None = None
    end_dt: datetime | None = None
    if date_from:
        try:
            local_start = datetime.strptime(date_from, "%Y-%m-%d").astimezone()
            start_dt = local_start.astimezone(UTC).replace(tzinfo=None)
        except ValueError:
            start_dt = None
    if date_to:
        try:
            next_day = (datetime.strptime(date_to, "%Y-%m-%d") + timedelta(days=1)).astimezone()
            end_dt = next_day.astimezone(UTC).replace(tzinfo=None)
        except ValueError:
            end_dt = None
    return start_dt, end_dt


def _load_license_context(
    db: Session, license_ids: set[int]
) -> dict[int, tuple[LicenseKey, str | None, str | None]]:
    if not license_ids:
        return {}
    owner_col = func.coalesce(LicenseKey.owner_user_id, LicenseKey.created_by)
    rows = db.execute(
        select(LicenseKey, AdminUser.username, AdminUser.real_name)
        .outerjoin(AdminUser, AdminUser.id == owner_col)
        .where(LicenseKey.id.in_(license_ids))
    ).all()
    return {lic.id: (lic, username, real_name) for lic, username, real_name in rows}


def _load_owner_users(
    db: Session, owner_ids: set[int]
) -> dict[int, tuple[str, str]]:
    if not owner_ids:
        return {}
    return {
        uid: (username, real_name)
        for uid, username, real_name in db.execute(
            select(AdminUser.id, AdminUser.username, AdminUser.real_name).where(
                AdminUser.id.in_(owner_ids)
            )
        ).all()
    }


def _extract_run_fields(
    row: CloudCrawlRun,
    license_ctx: dict[int, tuple[LicenseKey, str | None, str | None]],
    owner_users: dict[int, tuple[str, str]] | None = None,
    *,
    include_payload: bool = False,
) -> dict[str, Any]:
    payload = row.payload if isinstance(row.payload, dict) else {}
    job = payload.get("job") if isinstance(payload.get("job"), dict) else {}
    raw_by_source = payload.get("by_source") if isinstance(payload.get("by_source"), dict) else {}
    by_source = {
        str(k): int(v)
        for k, v in raw_by_source.items()
        if isinstance(v, (int, float))
    }

    job_sources = [str(s) for s in (job.get("sources") or []) if s]
    sources = list(dict.fromkeys(job_sources or list(by_source.keys())))
    cities = [str(c) for c in (job.get("cities") or []) if c]
    keywords = [str(k) for k in (job.get("keywords") or []) if k]

    raw_count = int(payload.get("raw_count") or 0)
    show_count = int(payload.get("show_count") or 0)
    ledger_visible = payload.get("ledger_visible_count")
    ledger_hidden = payload.get("ledger_hidden_count")
    duplicate_count = payload.get("duplicate_count")
    new_count: int | None = None
    if isinstance(duplicate_count, (int, float)):
        dup = max(0, min(int(duplicate_count), show_count))
        duplicate_count = dup
        new_count = max(0, show_count - dup)
    else:
        duplicate_count = None

    errors_raw = payload.get("errors")
    errors = [str(e) for e in errors_raw if e] if isinstance(errors_raw, list) else []
    if errors:
        status = "partial" if (raw_count > 0 or show_count > 0) else "failed"
    else:
        status = "succeeded"

    started_at = payload.get("started_at")
    finished_at = payload.get("finished_at")
    duration_seconds: int | None = None
    start_dt = _parse_iso_dt(started_at)
    end_dt = _parse_iso_dt(finished_at)
    if start_dt is not None and end_dt is not None:
        duration_seconds = max(0, int((end_dt - start_dt).total_seconds()))

    ctx = license_ctx.get(row.license_id) if row.license_id is not None else None
    lic = ctx[0] if ctx else None
    admin_username = ctx[1] if ctx else None
    admin_real_name = ctx[2] if ctx else None
    if not admin_username and row.owner_user_id is not None and owner_users:
        owner_pair = owner_users.get(row.owner_user_id)
        if owner_pair:
            admin_username, admin_real_name = owner_pair
    license_admin = (
        {"username": admin_username, "real_name": admin_real_name}
        if admin_username
        else None
    )

    item: dict[str, Any] = {
        "id": row.id,
        "ownerUserId": row.owner_user_id,
        "licenseId": row.license_id,
        "licenseAdmin": license_admin,
        "keyMask": lic.key_mask if lic else "",
        "deviceName": lic.bound_device_name if lic else "",
        "deviceOs": lic.bound_device_os if lic else "",
        "deviceFingerprint": row.device_fingerprint or "",
        "status": status,
        "mode": str(job.get("mode") or "full"),
        "paceProfile": str(job.get("pace_profile") or ""),
        "sources": sources,
        "cities": cities,
        "keywords": keywords,
        "category": str(job.get("category") or ""),
        "subcategory": str(job.get("subcategory") or ""),
        "maxPages": int(job.get("max_pages") or 0),
        "rawCount": raw_count,
        "showCount": show_count,
        "ledgerVisibleCount": int(ledger_visible) if isinstance(ledger_visible, (int, float)) else None,
        "ledgerHiddenCount": int(ledger_hidden) if isinstance(ledger_hidden, (int, float)) else None,
        "duplicateCount": duplicate_count,
        "newCount": new_count,
        "dbRowsBefore": int(payload["db_rows_before"])
        if isinstance(payload.get("db_rows_before"), (int, float))
        else None,
        "dbRowsAfter": int(payload["db_rows_after"])
        if isinstance(payload.get("db_rows_after"), (int, float))
        else None,
        "bySource": by_source,
        "errors": errors,
        "startedAt": str(started_at) if started_at else None,
        "finishedAt": str(finished_at) if finished_at else None,
        "durationSeconds": duration_seconds,
        "createdAt": row.created_at.isoformat() if row.created_at else None,
    }
    if include_payload:
        item["payload"] = payload
    return item


def _matches_memory_filters(
    item: dict[str, Any],
    *,
    source: str | None,
    status: str | None,
    keyword: str | None,
) -> bool:
    if source and source not in item["sources"]:
        return False
    if status and item["status"] != status:
        return False
    if keyword:
        kw = keyword.strip().lower()
        if kw:
            source_names = [SOURCE_LABELS.get(s, s) for s in item["sources"]]
            admin = item.get("licenseAdmin") or {}
            haystack = " ".join(
                [
                    str(item["id"]),
                    str(admin.get("username") or ""),
                    str(admin.get("real_name") or ""),
                    item["keyMask"],
                    item["deviceName"],
                    item["deviceFingerprint"],
                    item["category"],
                    item["subcategory"],
                    " ".join(item["cities"]),
                    " ".join(item["sources"]),
                    " ".join(source_names),
                    " ".join(item["errors"]),
                ]
            ).lower()
            if kw not in haystack:
                return False
    return True


@router.get("/summary")
def admin_crawl_runs_summary(
    owner_user_id: int | None = Query(default=None),
    principal: AdminPrincipal = Depends(require_permission("ticket:crawl_run:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    scope_owner = principal.effective_owner_id(owner_user_id)
    owner_cond = (
        [CloudCrawlRun.owner_user_id == scope_owner] if scope_owner is not None else []
    )
    local_midnight = datetime.now().astimezone().replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    today_start_utc = local_midnight.astimezone(UTC).replace(tzinfo=None)

    total_runs = int(
        db.scalar(select(func.count(CloudCrawlRun.id)).where(*owner_cond)) or 0
    )
    today_rows = (
        db.execute(
            select(CloudCrawlRun).where(
                *owner_cond, CloudCrawlRun.created_at >= today_start_utc
            )
        )
        .scalars()
        .all()
    )
    today_runs = len(today_rows)
    today_shows = 0
    for row in today_rows:
        if isinstance(row.payload, dict):
            today_shows += int(row.payload.get("show_count") or 0)

    failed_runs = 0
    partial_runs = 0
    for payload in db.execute(
        select(CloudCrawlRun.payload).where(*owner_cond)
    ).scalars().all():
        if not isinstance(payload, dict):
            continue
        errors = payload.get("errors")
        if isinstance(errors, list) and any(errors):
            raw_cnt = int(payload.get("raw_count") or 0)
            show_cnt = int(payload.get("show_count") or 0)
            if raw_cnt > 0 or show_cnt > 0:
                partial_runs += 1
            else:
                failed_runs += 1

    owner_col = func.coalesce(LicenseKey.owner_user_id, LicenseKey.created_by)
    lic_stmt = (
        select(LicenseKey, AdminUser.username, AdminUser.real_name)
        .outerjoin(AdminUser, AdminUser.id == owner_col)
        .order_by(LicenseKey.id.desc())
    )
    if scope_owner is not None:
        lic_stmt = lic_stmt.where(LicenseKey.owner_user_id == scope_owner)
    lic_rows = db.execute(lic_stmt).all()
    license_options = []
    for lic, username, real_name in lic_rows:
        admin_text = (
            f"{username}（{real_name}）"
            if username and real_name
            else (username or "未关联账号")
        )
        license_options.append(
            {
                "id": lic.id,
                "ownerUserId": lic.owner_user_id,
                "label": admin_text,
                "keyMask": lic.key_mask,
                "deviceName": lic.bound_device_name,
            }
        )

    return vben_ok(
        {
            "totalRuns": total_runs,
            "todayRuns": today_runs,
            "todayShows": today_shows,
            "partialRuns": partial_runs,
            "failedRuns": failed_runs,
            "licenses": license_options,
        }
    )


@router.get("")
def admin_list_crawl_runs(
    owner_user_id: int | None = Query(default=None),
    license_id: int | None = Query(default=None),
    source: str | None = Query(default=None),
    status: str | None = Query(default=None, pattern="^(succeeded|partial|failed)$"),
    keyword: str | None = Query(default=None),
    date_from: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    date_to: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=20, ge=1, le=200),
    principal: AdminPrincipal = Depends(require_permission("ticket:crawl_run:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    scope_owner = principal.effective_owner_id(owner_user_id)
    stmt = select(CloudCrawlRun)
    count_stmt = select(func.count(CloudCrawlRun.id))

    if scope_owner is not None:
        stmt = stmt.where(CloudCrawlRun.owner_user_id == scope_owner)
        count_stmt = count_stmt.where(CloudCrawlRun.owner_user_id == scope_owner)

    if license_id is not None:
        stmt = stmt.where(CloudCrawlRun.license_id == license_id)
        count_stmt = count_stmt.where(CloudCrawlRun.license_id == license_id)

    start_utc, end_utc = _local_day_utc_bounds(date_from, date_to)
    if start_utc is not None:
        stmt = stmt.where(CloudCrawlRun.created_at >= start_utc)
        count_stmt = count_stmt.where(CloudCrawlRun.created_at >= start_utc)
    if end_utc is not None:
        stmt = stmt.where(CloudCrawlRun.created_at < end_utc)
        count_stmt = count_stmt.where(CloudCrawlRun.created_at < end_utc)

    need_memory_filter = bool(source or status or (keyword and keyword.strip()))
    if not need_memory_filter:
        total = int(db.scalar(count_stmt) or 0)
        rows = (
            db.execute(
                stmt.order_by(CloudCrawlRun.id.desc())
                .offset((page - 1) * pageSize)
                .limit(pageSize)
            )
            .scalars()
            .all()
        )
        license_ctx = _load_license_context(
            db, {r.license_id for r in rows if r.license_id is not None}
        )
        owner_users = _load_owner_users(
            db, {r.owner_user_id for r in rows if r.owner_user_id is not None}
        )
        items = [_extract_run_fields(r, license_ctx, owner_users) for r in rows]
        return vben_ok(
            {"items": items, "total": total, "page": page, "pageSize": pageSize}
        )

    all_rows = db.execute(stmt.order_by(CloudCrawlRun.id.desc())).scalars().all()
    license_ctx = _load_license_context(
        db, {r.license_id for r in all_rows if r.license_id is not None}
    )
    owner_users = _load_owner_users(
        db, {r.owner_user_id for r in all_rows if r.owner_user_id is not None}
    )
    matched = [
        item
        for r in all_rows
        if _matches_memory_filters(
            (item := _extract_run_fields(r, license_ctx, owner_users)),
            source=source,
            status=status,
            keyword=keyword,
        )
    ]
    total = len(matched)
    offset = (page - 1) * pageSize
    return vben_ok(
        {
            "items": matched[offset : offset + pageSize],
            "total": total,
            "page": page,
            "pageSize": pageSize,
        }
    )


@router.get("/{run_id}")
def admin_get_crawl_run(
    run_id: int,
    principal: AdminPrincipal = Depends(require_permission("ticket:crawl_run:list")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = db.get(CloudCrawlRun, run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="采集记录不存在")
    if not principal.can_view_all_data and row.owner_user_id != principal.user.id:
        raise HTTPException(status_code=403, detail="无权查看其他账号的采集记录")
    license_ctx = _load_license_context(
        db, {row.license_id} if row.license_id is not None else set()
    )
    owner_users = _load_owner_users(
        db, {row.owner_user_id} if row.owner_user_id is not None else set()
    )
    return vben_ok(
        _extract_run_fields(row, license_ctx, owner_users, include_payload=True)
    )
