"""Sist vellykkede Garmin-synkronisering. Vanlig lesing gjør ingen Garmin-kall."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..config import settings
from ..database.models.sync_job import SyncJob
from ..database.models.sync_state import SyncState
from ..database.session import SessionLocal

LAST_SYNC_KEY = "last_successful_sync"

# Jobber som henter data fra Garmin. Lokale beregninger teller ikke.
GARMIN_SYNC_JOB_TYPES = frozenset({
    "activities_sync",
    "new_activities_sync",
    "full_sync",
    "health_sync",
    "garmin_performance_metrics_sync",
    "fit_download",
    "training_effect_sync",
    "body_battery_sync",
    "stress_detail_backfill",
    "garmin_history_backfill",
})


def _as_utc(stamp: Optional[datetime]) -> Optional[datetime]:
    if stamp is None:
        return None
    if stamp.tzinfo is None:
        return stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def _iso(stamp: Optional[datetime]) -> Optional[str]:
    utc = _as_utc(stamp)
    return utc.isoformat() if utc else None


def _parse_stamp(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return _as_utc(value)
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return _as_utc(parsed)
    return None


def record_successful_sync(
    db: Session,
    when: Optional[datetime] = None,
    job_type: Optional[str] = None,
) -> Optional[datetime]:
    """Lagrer tidspunkt for sist vellykkede Garmin-synk. Hopper over lokale jobber."""
    if job_type and job_type not in GARMIN_SYNC_JOB_TYPES:
        return None
    stamp = _as_utc(when) or datetime.now(timezone.utc)
    row = db.query(SyncState).filter_by(key=LAST_SYNC_KEY).first()
    if row is None:
        row = SyncState(key=LAST_SYNC_KEY)
        db.add(row)
    existing = _as_utc(row.last_synced_at)
    if existing is None or stamp >= existing:
        row.last_synced_at = stamp
        row.last_synced_date = stamp.date()
        db.commit()
        db.refresh(row)
    return _as_utc(row.last_synced_at)


def record_successful_sync_from_job(job_type: Optional[str], end_time: Any = None) -> None:
    """Kalles når en synkjobb går til completed. Egen sesjon, feiler stille."""
    if job_type not in GARMIN_SYNC_JOB_TYPES:
        return
    db = SessionLocal()
    try:
        record_successful_sync(db, when=_parse_stamp(end_time), job_type=job_type)
    finally:
        db.close()


def _latest_completed_job_stamp(db: Session) -> Optional[datetime]:
    job = (
        db.query(SyncJob)
        .filter(
            SyncJob.status == "completed",
            SyncJob.job_type.in_(tuple(GARMIN_SYNC_JOB_TYPES)),
        )
        .order_by(SyncJob.end_time.desc(), SyncJob.updated_at.desc())
        .first()
    )
    if job is None:
        return None
    return _as_utc(job.end_time or job.start_time or job.created_at)


def _latest_sync_state_stamp(db: Session) -> Optional[datetime]:
    stamps = [
        _as_utc(stamp)
        for stamp, in db.query(SyncState.last_synced_at)
        .filter(
            SyncState.last_synced_at.isnot(None),
            ~SyncState.key.startswith("activity_source:"),
            SyncState.key != LAST_SYNC_KEY,
        )
        .all()
    ]
    present = [stamp for stamp in stamps if stamp is not None]
    return max(present) if present else None


def last_successful_sync_at(db: Session) -> Optional[datetime]:
    """Les lagret tidspunkt, med fallback til historiske jobber og SyncState."""
    row = db.query(SyncState).filter_by(key=LAST_SYNC_KEY).first()
    stored = _as_utc(row.last_synced_at) if row is not None else None
    if stored is not None:
        return stored
    fallback = _latest_completed_job_stamp(db) or _latest_sync_state_stamp(db)
    if fallback is None:
        return None
    record_successful_sync(db, when=fallback)
    return fallback


def last_sync_payload(db: Session) -> dict[str, Any]:
    stamp = last_successful_sync_at(db)
    return {
        "last_successful_at": _iso(stamp),
        "has_synced": stamp is not None,
        "timezone": settings.ACTIVITY_TIMEZONE or "Europe/Oslo",
    }
