"""客户只可提交本机所属任务。管理员按演出编辑、删除权限分别审核和回滚。"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.services.migration_records import TABLES
from server.deps import (
    AdminPrincipal, ClientLicenseContext, client_ip_from, get_current_client_license, get_db,
    record_audit, require_permission,
)
from server.models import AdminUser, LicenseKey, MigrationBatch, MigrationJob
from server.routers.client_data import IngestMigrationBatchRequest
from server.responses import vben_ok
from server.services import migration_jobs

router = APIRouter(tags=["historical-migrations"])


def _ensure_job_access(
    db: Session, principal: AdminPrincipal, job_id: str
) -> MigrationJob:
    job = db.get(MigrationJob, job_id)
    if not job:
        raise HTTPException(404, "找不到迁移任务")
    if not principal.can_view_all_data and job.owner_user_id != principal.user.id:
        raise HTTPException(403, "无权操作其他账号的迁移任务")
    return job


class SourceCounts(BaseModel):
    shows: int = Field(ge=0)
    raw_items: int = Field(ge=0)
    crawl_runs: int = Field(ge=0)


class UploadBatch(IngestMigrationBatchRequest):
    counts: SourceCounts


@router.post("/api/client/migrations/{job_id}/batches/{number}")
def upload_batch(
    job_id: UUID, body: UploadBatch, number: int = Path(ge=1),
    ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
):
    return migration_jobs.apply_batch(
        db,
        job_id.hex,
        number,
        body.counts.model_dump(),
        {table: getattr(body, table) for table in TABLES},
        origin="desktop",
        owner_user_id=ctx.owner_user_id,
        license_id=ctx.license.id,
        device_fingerprint=ctx.device_fingerprint,
    )


@router.get("/api/admin/migrations")
def list_jobs(
    owner_user_id: int | None = Query(default=None),
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
    principal: AdminPrincipal = Depends(require_permission("ticket:show:edit")),
    db: Session = Depends(get_db),
):
    scope_owner = principal.effective_owner_id(owner_user_id)
    stmt = (
        select(MigrationJob, LicenseKey.label, AdminUser.username, AdminUser.real_name)
        .outerjoin(LicenseKey, LicenseKey.id == MigrationJob.license_id)
        .outerjoin(AdminUser, AdminUser.id == MigrationJob.owner_user_id)
    )
    count_stmt = select(func.count()).select_from(MigrationJob)
    if scope_owner is not None:
        stmt = stmt.where(MigrationJob.owner_user_id == scope_owner)
        count_stmt = count_stmt.where(MigrationJob.owner_user_id == scope_owner)

    rows = db.execute(
        stmt.order_by(MigrationJob.created_at.desc(), MigrationJob.id)
        .offset((page - 1) * page_size).limit(page_size)
    )
    return vben_ok({
        "items": [
            {
                "id": job.id,
                "origin": job.origin,
                "owner_user_id": job.owner_user_id,
                "owner_admin": (
                    {"username": username, "real_name": real_name}
                    if username
                    else None
                ),
                "license_id": job.license_id,
                "customer": label or "",
                "counts": job.counts,
                "summary": job.summary,
                "status": job.status,
                "batches": job.batches,
                "updated_at": job.updated_at,
            }
            for job, label, username, real_name in rows
        ],
        "total": db.scalar(count_stmt),
    })


@router.get("/api/client/migrations/{job_id}")
def own_job(
    job_id: UUID, ctx: ClientLicenseContext = Depends(get_current_client_license),
    db: Session = Depends(get_db),
):
    job = db.get(MigrationJob, job_id.hex)
    if (
        not job or job.origin != "desktop" or job.license_id != ctx.license.id
        or job.device_fingerprint != ctx.device_fingerprint
    ):
        raise HTTPException(404, "迁移任务不存在")
    return {"status": job.status, "summary": job.summary, "batches": job.batches}


@router.get("/api/admin/migrations/{job_id}")
def job_detail(
    job_id: str, page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=100),
    principal: AdminPrincipal = Depends(require_permission("ticket:show:edit")),
    db: Session = Depends(get_db),
):
    job = _ensure_job_access(db, principal, job_id)
    batches = db.scalars(
        select(MigrationBatch).where(MigrationBatch.job_id == job_id)
        .order_by(MigrationBatch.number.desc()).offset((page - 1) * page_size).limit(page_size)
    )
    return vben_ok({
        "total": job.batches,
        "items": [
            {
                "number": row.number, "summary": row.summary, "created_at": row.created_at,
                "issues": [
                    {key: value for key, value in issue.items() if key != "expected"}
                    for issue in row.issues
                ],
                "rollback": row.rollback_result, "failures": row.failures,
            }
            for row in batches
        ],
    })


class ReviewRequest(BaseModel):
    index: int = Field(ge=0)
    decision: Literal["keep", "accept"]


@router.post("/api/admin/migrations/{job_id}/batches/{number}/review")
def review_issue(
    job_id: str, number: int, body: ReviewRequest, request: Request,
    principal: AdminPrincipal = Depends(require_permission("ticket:show:edit")),
    db: Session = Depends(get_db),
):
    _ensure_job_access(db, principal, job_id)
    migration_jobs.resolve_issue(db, job_id, number, body.index, body.decision)
    record_audit(
        db, principal, action="ticket.migration.review", target_type="migration",
        target_id=job_id, detail={"batch": number, **body.model_dump()}, ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok({"decision": body.decision})


class RollbackRequest(BaseModel):
    confirm: Literal[True]


@router.post("/api/admin/migrations/{job_id}/batches/{number}/rollback")
def rollback(
    job_id: str, number: int, body: RollbackRequest, request: Request,
    principal: AdminPrincipal = Depends(require_permission("ticket:show:delete")),
    _editor: AdminPrincipal = Depends(require_permission("ticket:show:edit")),
    db: Session = Depends(get_db),
):
    _ensure_job_access(db, principal, job_id)
    result = migration_jobs.rollback_batch(db, job_id, number)
    record_audit(
        db, principal, action="ticket.migration.rollback", target_type="migration",
        target_id=job_id, detail={"batch": number, **result}, ip=client_ip_from(request),
    )
    db.commit()
    return vben_ok(result)
