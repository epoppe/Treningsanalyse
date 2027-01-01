"""Sist vellykkede Garmin-synkronisering. Vanlig lesing gjør ingen Garmin-kall."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..config import settings
from ..database.models.sync_job import SyncJob
from ..database.models.sync_state import SyncState
from ..database.session import SessionLocal

LAST_SYNC_KEY = "last_successful_sync"

# SyncState-nøkler som faktisk kommer fra Garmin. Vedlikeholdsstempler i lokal tid skal ikke brukes.
GARMIN_SYNC_STATE_KEYS = frozenset({
    "activities",
    "sleep",
    "hrv",
    "resting_heart_rate",
    "body_battery",
    "stress",
    "training_effect",
    "garmin_performance_metrics",
    "activity_weather",
})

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

_FAILED_RESULT_STATUSES = frozenset({"Feil", "failed", "error", "FEIL"})
_FAILED_SYNC_STATUSES = frozenset({
    "AUTH_REQUIRED",
    "RATE_LIMITED",
    "NETWORK_ERROR",
    "TIMEOUT",
    "PROVIDER_ERROR",
    "INVALID_RESPONSE",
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


def _naive_utc(stamp: datetime) -> datetime:
    return _as_utc(stamp).replace(tzinfo=None)


def _not_in_future(stamp: Optional[datetime]) -> Optional[datetime]:
    utc = _as_utc(stamp)
    if utc is None:
        return None
    if utc > datetime.now(timezone.utc) + timedelta(minutes=2):
        return None
    return utc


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


def job_outcome_succeeded(result: Any) -> bool:
    """Noen jobber merkes completed selv når Garmin-kallet feilet. Da skal tidspunktet stå."""
    if result is None or result == "OK":
        return True
    if isinstance(result, str):
        return result.strip().upper() in {"OK", "SUCCESS", "SUCCESS_EMPTY", "FULLFØRT"}
    if not isinstance(result, dict):
        return True
    status = result.get("status")
    if isinstance(status, str) and status in _FAILED_RESULT_STATUSES:
        return False
    if result.get("success") is False:
        return False
    sync_status = result.get("sync_status")
    if sync_status in _FAILED_SYNC_STATUSES:
        return False
    return True


def record_successful_sync(
    db: Session,
    when: Optional[datetime] = None,
    job_type: Optional[str] = None,
    *,
    allow_rewind: bool = False,
) -> Optional[datetime]:
    """Lagrer tidspunkt for sist vellykkede Garmin-synk. Hopper over lokale jobber."""
    if job_type and job_type not in GARMIN_SYNC_JOB_TYPES:
        return None
    stamp = _as_utc(when) or datetime.now(timezone.utc)
    row = db.query(SyncState).filter_by(key=LAST_SYNC_KEY).first()
    if row is None:
        row = SyncState(key=LAST_SYNC_KEY)
        db.add(row)
    existing = _not_in_future(row.last_synced_at)
    if existing is None or stamp >= existing or allow_rewind:
        # SQLite lagrer naive UTC, samme konvensjon som resten av synkstemplene.
        row.last_synced_at = _naive_utc(stamp)
        row.last_synced_date = stamp.date()
        db.commit()
        db.refresh(row)
    return _as_utc(row.last_synced_at)


def record_successful_sync_from_job(
    job_type: Optional[str],
    end_time: Any = None,
    result: Any = None,
) -> None:
    """Kalles når en synkjobb går til completed. Egen sesjon, feiler stille."""
    if job_type not in GARMIN_SYNC_JOB_TYPES:
        return
    if not job_outcome_succeeded(result):
        return
    db = SessionLocal()
    try:
        record_successful_sync(db, when=_parse_stamp(end_time), job_type=job_type)
    finally:
        db.close()


def _latest_completed_job_stamp(db: Session) -> Optional[datetime]:
    jobs = (
        db.query(SyncJob)
        .filter(
            SyncJob.status == "completed",
            SyncJob.job_type.in_(tuple(GARMIN_SYNC_JOB_TYPES)),
        )
        .order_by(SyncJob.end_time.desc(), SyncJob.updated_at.desc())
        .all()
    )
    for job in jobs:
        if not job_outcome_succeeded(job.result):
            continue
        return _as_utc(job.end_time or job.start_time or job.created_at)
    return None


def _latest_sync_state_stamp(db: Session) -> Optional[datetime]:
    stamps = [
        _not_in_future(stamp)
        for stamp, in db.query(SyncState.last_synced_at)
        .filter(
            SyncState.last_synced_at.isnot(None),
            SyncState.key.in_(tuple(GARMIN_SYNC_STATE_KEYS)),
        )
        .all()
    ]
    present = [stamp for stamp in stamps if stamp is not None]
    return max(present) if present else None


def last_successful_sync_at(db: Session) -> Optional[datetime]:
    """Les lagret tidspunkt, med fallback til historiske jobber og Garmin-SyncState."""
    row = db.query(SyncState).filter_by(key=LAST_SYNC_KEY).first()
    stored = _not_in_future(row.last_synced_at) if row is not None else None
    job_stamp = _not_in_future(_latest_completed_job_stamp(db))
    state_stamp = _latest_sync_state_stamp(db)
    verified = [stamp for stamp in (job_stamp, state_stamp) if stamp is not None]
    if verified:
        chosen = max(verified)
    elif stored is not None:
        chosen = stored
    else:
        return None
    if stored is None or chosen != stored:
        record_successful_sync(db, when=chosen, allow_rewind=stored is not None and chosen < stored)
    return chosen


def last_sync_payload(db: Session) -> dict[str, Any]:
    stamp = last_successful_sync_at(db)
    return {
        "last_successful_at": _iso(stamp),
        "has_synced": stamp is not None,
        "timezone": settings.ACTIVITY_TIMEZONE or "Europe/Oslo",
    }
