"""Lagring av reparasjonsjobber, kontrollpunkter og forsøk."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from ...database.models.data_repair import DataRepairAttempt, DataRepairCheckpoint, DataRepairJob

ACTIVE_STATUSES = ("queued", "processing")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def create_job(db: Session, job_id: str, mode: str, params: dict[str, Any]) -> DataRepairJob:
    row = DataRepairJob(
        job_id=job_id,
        status="queued",
        mode=mode,
        params=params,
        progress={"phase": "queued"},
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    db.add(row)
    db.commit()
    return row


def get_job(db: Session, job_id: str) -> Optional[DataRepairJob]:
    return db.query(DataRepairJob).filter_by(job_id=job_id).first()


def active_job(db: Session) -> Optional[DataRepairJob]:
    return (
        db.query(DataRepairJob)
        .filter(DataRepairJob.status.in_(ACTIVE_STATUSES))
        .order_by(DataRepairJob.created_at.desc())
        .first()
    )


def update_job(db: Session, job_id: str, **fields: Any) -> Optional[DataRepairJob]:
    row = get_job(db, job_id)
    if row is None:
        return None
    for key, value in fields.items():
        setattr(row, key, value)
    row.updated_at = utcnow()
    db.commit()
    return row


def list_history(db: Session, limit: int = 20) -> list[DataRepairJob]:
    return db.query(DataRepairJob).order_by(DataRepairJob.created_at.desc()).limit(limit).all()


def save_checkpoint(
    db: Session,
    job_id: str,
    phase: str,
    *,
    last_date=None,
    last_activity_id: Optional[str] = None,
    status: str = "running",
    payload: Optional[dict[str, Any]] = None,
) -> None:
    row = db.query(DataRepairCheckpoint).filter_by(job_id=job_id, phase=phase).first()
    if row is None:
        row = DataRepairCheckpoint(job_id=job_id, phase=phase)
        db.add(row)
    row.last_completed_date = last_date
    row.last_activity_id = last_activity_id
    row.status = status
    row.payload = payload
    row.updated_at = utcnow()
    db.commit()


def load_checkpoint(db: Session, job_id: str, phase: str) -> Optional[DataRepairCheckpoint]:
    return db.query(DataRepairCheckpoint).filter_by(job_id=job_id, phase=phase).first()


def record_attempt(
    db: Session,
    metric_id: str,
    target_key: str,
    *,
    source: str,
    outcome: str,
    reason_code: str,
    retry_after_seconds: Optional[int] = None,
) -> DataRepairAttempt:
    row = (
        db.query(DataRepairAttempt)
        .filter_by(metric_id=metric_id, target_key=target_key, source=source)
        .first()
    )
    now = utcnow()
    if row is None:
        row = DataRepairAttempt(metric_id=metric_id, target_key=target_key, source=source, attempt_count=0)
        db.add(row)
    row.attempt_count = int(row.attempt_count or 0) + 1
    row.last_attempt_at = now
    row.last_outcome = outcome
    row.reason_code = reason_code
    delay = retry_after_seconds if retry_after_seconds is not None else min(86400, 60 * (2 ** min(row.attempt_count, 8)))
    if outcome in {"SOURCE_UNAVAILABLE", "NOT_APPLICABLE", "missing_historical"}:
        delay = max(delay, 7 * 86400)
    row.next_retry_at = now + timedelta(seconds=delay)
    row.updated_at = now
    db.commit()
    return row


def retry_blocked(db: Session, metric_id: str, target_key: str, source: str = "garmin") -> bool:
    try:
        row = (
            db.query(DataRepairAttempt)
            .filter_by(metric_id=metric_id, target_key=target_key, source=source)
            .first()
        )
    except Exception as exc:
        from sqlalchemy.exc import OperationalError, ProgrammingError

        if isinstance(exc, (OperationalError, ProgrammingError)):
            db.rollback()
            return False
        raise
    if row is None or row.next_retry_at is None:
        return False
    next_retry = row.next_retry_at
    if next_retry.tzinfo is None:
        next_retry = next_retry.replace(tzinfo=timezone.utc)
    return next_retry > utcnow()
