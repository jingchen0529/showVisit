"""一批一个事务：写业务数据、回滚前像和回执。客户端重发同批只返回原回执。"""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

import orjson
from fastapi import HTTPException
from sqlalchemy import DateTime, select
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.services.migration_records import (
    TABLES, check_receipt, empty_migration_summary, invalid_count, merge_summary,
)
from server.models import (
    CloudCrawlRun, CloudRawItem, CloudShow, LicenseKey, MigrationBatch, MigrationChange, MigrationJob,
)
from server.services.migration_service import ingest_migration_batch

_ENTITIES = {model.__tablename__: model for model in (CloudShow, CloudRawItem, CloudCrawlRun)}


def _digest(data: Any) -> str:
    return hashlib.sha256(orjson.dumps(data, option=orjson.OPT_SORT_KEYS)).hexdigest()


def _image(row) -> dict:
    return {col.name: getattr(row, col.name) for col in row.__table__.columns}


def _journal(
    db: Session, job_id: str, number: int,
    references: set[tuple[str, str]] | None = None,
) -> None:
    """读取未 flush 的原值。仅受影响的行保存前像，新行只需记录主键和写后摘要。"""
    changed = [
        r for r in (*db.new, *db.dirty, *db.deleted)
        if type(r) in _ENTITIES.values() and (r not in db.dirty or db.is_modified(r))
    ]
    before = {}
    deleted = set(db.deleted)
    with db.no_autoflush:
        for model in _ENTITIES.values():
            ids = [r.id for r in changed if isinstance(r, model) and r not in db.new]
            if not ids:
                continue
            stmt = select(model.__table__).where(model.id.in_(ids)).with_for_update()
            for old in db.execute(stmt).mappings():
                before[(model, old["id"])] = orjson.loads(orjson.dumps(dict(old)))
    db.flush()
    for row in changed:
        if references is not None:
            references.discard((row.__tablename__, str(row.id)))
        db.add(MigrationChange(
            job_id=job_id, number=number, entity=row.__tablename__, record_id=str(row.id),
            before=before.get((type(row), row.id)),
            after_digest="" if row in deleted else _digest(_image(row)),
        ))
    # 后一位客户即使只确认了相同内容，也不能随前一个任务一起被撤销。
    for entity, key in references or ():
        db.add(MigrationChange(
            job_id=job_id, number=number, entity=entity, record_id=key,
            reference_only=True, after_digest="",
        ))


def _set_status(job: MigrationJob) -> None:
    job.updated_at = utc_now()
    if any(job.summary[f"{prefix}_received"] < job.counts[t] for t, prefix in TABLES.items()):
        job.status = "uploading"
    elif invalid_count(job.summary):
        job.status = "partial"
    elif job.summary["conflicts"]:
        job.status = "review"
    else:
        job.status = "completed"


def apply_batch(
    db: Session, job_id: str, number: int, counts: dict[str, int], batch: dict[str, list],
    *, origin: str, license_id: int | None, owner_user_id: int | None = None, device_fingerprint: str = "",
) -> dict[str, int]:
    resolved_owner_id = owner_user_id
    if resolved_owner_id is None and license_id is not None:
        lic = db.get(LicenseKey, license_id)
        if lic is not None:
            resolved_owner_id = lic.owner_user_id if lic.owner_user_id is not None else lic.created_by
    checksum = _digest(batch)
    job = db.get(MigrationJob, job_id, with_for_update=True)
    if job is None:
        if number != 1:
            raise HTTPException(409, "找不到前序批次，请从首批重新核对")
        job = MigrationJob(
            id=job_id,
            origin=origin,
            owner_user_id=resolved_owner_id,
            license_id=license_id,
            device_fingerprint=device_fingerprint,
            counts=counts,
            summary=empty_migration_summary(),
            batches=0,
            status="uploading",
        )
        db.add(job)
        db.flush()
    if (job.origin, job.license_id, job.device_fingerprint) != (origin, license_id, device_fingerprint):
        raise HTTPException(404, "迁移任务不存在")
    if counts != job.counts or job.status in ("rolled_back", "partial_rollback"):
        raise HTTPException(409, "任务来源已变化或已回滚，请重新检测旧库")
    previous = db.get(MigrationBatch, (job_id, number))
    if previous:
        if checksum != previous.checksum:
            raise HTTPException(409, "批次内容与已确认的回执不一致")
        return previous.summary
    if number != job.batches + 1 or not any(batch.values()):
        raise HTTPException(409, "请按顺序上传非空批次")
    sizes = {name: len(batch[name]) for name in TABLES}
    if any(job.summary[f"{prefix}_received"] + sizes[t] > counts[t] for t, prefix in TABLES.items()):
        raise HTTPException(409, "本批记录超过旧库登记数量")
    issues = []
    failures = []
    references = set()
    summary = ingest_migration_batch(
        db,
        raw_records=batch["raw_items"],
        show_records=batch["shows"],
        crawl_runs=batch["crawl_runs"],
        owner_user_id=job.owner_user_id,
        license_id=license_id,
        device_fingerprint=device_fingerprint,
        issues=issues,
        failures=failures,
        references=references,
        commit=False,
    )
    check_receipt(sizes, summary)
    _journal(db, job.id, number, references)
    for issue in issues:
        issue["expected"] = _digest(_image(db.get(CloudShow, issue["id"])))
    db.add(MigrationBatch(
        job_id=job.id, number=number, checksum=checksum, summary=summary,
        issues=issues, failures=failures,
    ))
    job.summary = merge_summary(dict(job.summary), summary)
    job.batches = number
    _set_status(job)
    db.commit()
    return summary


def _locked_batch(db: Session, job_id: str, number: int):
    job = db.get(MigrationJob, job_id, with_for_update=True)
    batch = db.get(MigrationBatch, (job_id, number), with_for_update=True)
    if not job or not batch:
        raise HTTPException(404, "迁移批次不存在")
    if batch.rollback_result is not None:
        raise HTTPException(409, "该批次已处理回滚")
    return job, batch


def resolve_issue(
    db: Session, job_id: str, number: int, index: int, decision: str,
) -> None:
    job, batch = _locked_batch(db, job_id, number)
    if index < 0 or index >= len(batch.issues) or decision not in ("keep", "accept"):
        raise HTTPException(400, "无效的审核选项")
    issue = batch.issues[index]
    if issue["decision"] != "pending":
        raise HTTPException(409, "该修订已审核")
    if decision == "accept":
        row = db.get(CloudShow, issue["id"], with_for_update=True)
        if not row or _digest(_image(row)) != issue["expected"]:
            raise HTTPException(409, "云端记录已变化，请保留当前值并重新核对")
        price = issue["incoming_price"]
        row.min_price, row.max_price = price.get("min_price"), price.get("max_price")
        extra = dict(row.payload.get("extras") or {})
        extra.update(price_edited=True, session_price_missing=False, price_raw=price.get("raw", ""))
        row.payload = {**row.payload, "price": price, "extras": extra}
        row.last_license_id = job.license_id
        _journal(db, job_id, number)
    batch.issues = [
        {**item, "decision": decision} if i == index else item
        for i, item in enumerate(batch.issues)
    ]
    job.summary = {**job.summary, "conflicts": job.summary["conflicts"] - 1}
    if job.status not in ("partial_rollback", "rolled_back"):
        _set_status(job)


def rollback_batch(db: Session, job_id: str, number: int) -> dict[str, int]:
    """只逆转当前值仍等于本批写后值的行。保留后续修订和其他批次接手的记录。"""
    job, batch = _locked_batch(db, job_id, number)
    changes = db.scalars(
        select(MigrationChange).where(
            MigrationChange.job_id == job_id, MigrationChange.number == number,
        ).order_by(MigrationChange.id.desc())
    ).all()
    stats = {"restored": 0, "skipped": 0}
    for change in changes:
        if change.reference_only:
            change.reverted = True
            db.flush()
            continue
        model = _ENTITIES[change.entity]
        key = change.record_id if model is CloudShow else int(change.record_id)
        row = db.get(model, key, with_for_update=True)
        current = "" if row is None else _digest(_image(row))
        later = db.scalar(select(MigrationChange.id).where(
            MigrationChange.entity == change.entity, MigrationChange.record_id == change.record_id,
            MigrationChange.id > change.id, MigrationChange.reverted.is_(False),
        ).limit(1))
        if later or current != change.after_digest:
            stats["skipped"] += 1
            continue
        if change.before is None:
            db.delete(row)
        else:
            if row is None:
                row = model()
                db.add(row)
            for column in model.__table__.columns:
                value = change.before[column.name]
                if value is not None and isinstance(column.type, DateTime):
                    value = datetime.fromisoformat(value)
                setattr(row, column.name, value)
        change.reverted = True
        stats["restored"] += 1
        db.flush()
    batch.rollback_result = stats
    db.flush()
    results = db.scalars(select(MigrationBatch.rollback_result).where(
        MigrationBatch.job_id == job.id,
    ))
    partial = any(result is None or result["skipped"] for result in results)
    job.status = "partial_rollback" if partial else "rolled_back"
    pending = sum(issue["decision"] == "pending" for issue in batch.issues)
    job.summary = {**job.summary, "conflicts": job.summary["conflicts"] - pending}
    job.updated_at = utc_now()
    return stats
