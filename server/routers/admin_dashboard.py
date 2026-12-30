"""后台运行总览大盘接口。"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from server.deps import AdminPrincipal, get_db, require_permission
from server.models import (
    CloudCity,
    CloudCrawlRun,
    CloudPlatform,
    CloudShow,
    LicenseEvent,
    LicenseKey,
)
from server.responses import vben_ok
from server.services import release_service

router = APIRouter(prefix="/api/admin/dashboard", tags=["admin-dashboard"])


def _local_day_start_utc_iso() -> str:
    from datetime import datetime, timezone

    local_midnight = datetime.now().astimezone().replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return local_midnight.astimezone(timezone.utc).replace(tzinfo=None).isoformat()


@router.get("/overview")
def dashboard_overview(
    owner_user_id: int | None = None,
    principal: AdminPrincipal = Depends(require_permission("dashboard:overview")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    scope_owner = principal.effective_owner_id(owner_user_id)
    now = utc_now()
    today_start = _local_day_start_utc_iso()
    last_24h = now - timedelta(hours=24)

    show_cond = (
        [CloudShow.owner_user_id == scope_owner] if scope_owner is not None else []
    )
    lic_cond = (
        [LicenseKey.owner_user_id == scope_owner] if scope_owner is not None else []
    )
    run_cond = (
        [CloudCrawlRun.owner_user_id == scope_owner] if scope_owner is not None else []
    )

    total_shows = int(
        db.scalar(select(func.count(CloudShow.id)).where(*show_cond)) or 0
    )
    today_new = int(
        db.scalar(
            select(func.count(CloudShow.id)).where(
                *show_cond, CloudShow.crawled_at >= today_start
            )
        )
        or 0
    )
    today_confirmed = int(
        db.scalar(
            select(func.count(CloudShow.id)).where(
                *show_cond,
                func.coalesce(CloudShow.last_confirmed_at, CloudShow.crawled_at)
                >= today_start,
            )
        )
        or 0
    )
    pending_detail = int(
        db.scalar(
            select(func.count(CloudShow.id)).where(
                *show_cond, CloudShow.detail_pending.is_(True)
            )
        )
        or 0
    )

    by_source_rows = db.execute(
        select(CloudShow.source, func.count(CloudShow.id))
        .where(*show_cond)
        .group_by(CloudShow.source)
        .order_by(func.count(CloudShow.id).desc())
    ).all()
    by_city_rows = db.execute(
        select(CloudShow.city, func.count(CloudShow.id))
        .where(*show_cond, CloudShow.city.is_not(None), CloudShow.city != "")
        .group_by(CloudShow.city)
        .order_by(func.count(CloudShow.id).desc())
        .limit(12)
    ).all()

    lic_status_rows = db.execute(
        select(LicenseKey.status, func.count(LicenseKey.id))
        .where(*lic_cond)
        .group_by(LicenseKey.status)
    ).all()
    lic_by_status = {str(s): int(c) for s, c in lic_status_rows}
    lic_total = sum(lic_by_status.values())
    lic_expired = int(
        db.scalar(
            select(func.count(LicenseKey.id)).where(
                *lic_cond,
                LicenseKey.expires_at.is_not(None),
                LicenseKey.expires_at <= now,
                LicenseKey.status != "revoked",
            )
        )
        or 0
    )
    lic_active_24h = int(
        db.scalar(
            select(func.count(LicenseKey.id)).where(
                *lic_cond,
                LicenseKey.status == "bound",
                LicenseKey.last_seen_at.is_not(None),
                LicenseKey.last_seen_at >= last_24h,
            )
        )
        or 0
    )

    platforms_total = int(db.scalar(select(func.count(CloudPlatform.id))) or 0)
    cities_total = int(db.scalar(select(func.count(CloudCity.id))) or 0)
    cities_enabled = int(
        db.scalar(select(func.count(CloudCity.id)).where(CloudCity.enabled.is_(True)))
        or 0
    )

    recent_runs = (
        db.execute(
            select(CloudCrawlRun)
            .where(*run_cond)
            .order_by(CloudCrawlRun.id.desc())
            .limit(10)
        )
        .scalars()
        .all()
    )
    event_stmt = select(LicenseEvent)
    if scope_owner is not None:
        owned_lic_ids = select(LicenseKey.id).where(
            LicenseKey.owner_user_id == scope_owner
        )
        event_stmt = event_stmt.where(LicenseEvent.license_id.in_(owned_lic_ids))
    recent_events = (
        db.execute(event_stmt.order_by(LicenseEvent.id.desc()).limit(15))
        .scalars()
        .all()
    )

    return vben_ok(
        {
            "scope": "all" if scope_owner is None else "user",
            "ownerUserId": scope_owner,
            "shows": {
                "total": total_shows,
                "todayNew": today_new,
                "todayConfirmed": today_confirmed,
                "pendingDetail": pending_detail,
                "bySource": [
                    {"source": src, "count": int(cnt)} for src, cnt in by_source_rows
                ],
                "byCity": [
                    {"city": city, "count": int(cnt)} for city, cnt in by_city_rows
                ],
            },
            "licenses": {
                "total": lic_total,
                "unused": lic_by_status.get("unused", 0),
                "bound": lic_by_status.get("bound", 0),
                "disabled": lic_by_status.get("disabled", 0),
                "revoked": lic_by_status.get("revoked", 0),
                "expired": lic_expired,
                "active24h": lic_active_24h,
            },
            "meta": {
                "platformsTotal": platforms_total,
                "citiesTotal": cities_total,
                "citiesEnabled": cities_enabled,
            },
            "releases": release_service.release_overview_summary(
                db, owner_user_id=scope_owner
            ),
            "recentRuns": [
                {
                    "id": r.id,
                    "licenseId": r.license_id,
                    "deviceFingerprint": r.device_fingerprint,
                    "payload": r.payload,
                    "createdAt": r.created_at.isoformat(),
                }
                for r in recent_runs
            ],
            "recentLicenseEvents": [
                {
                    "id": e.id,
                    "licenseId": e.license_id,
                    "eventType": e.event_type,
                    "deviceFingerprint": e.device_fingerprint,
                    "deviceName": e.device_name,
                    "ip": e.ip,
                    "message": e.message,
                    "createdAt": e.created_at.isoformat(),
                }
                for e in recent_events
            ],
        }
    )
