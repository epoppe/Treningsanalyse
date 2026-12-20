"""Lesestatus for cockpiten. Ingen ny poengsum eller endring av treningsmodellen."""

from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database.models import Activity, HRV, RestingHeartRate, Sleep, SyncJob
from .activity_coverage import covered_dates
from .sync_modules.metric_isolation import derived_metrics_freshness

WINDOW_DAYS = 28
ACTIVITY_JOBS = ("activities_sync", "full_sync", "new_activities_sync")


def _latest_activity_sync(db: Session) -> dict | None:
    # En ny helsesynk eller etterberegning sier ingenting om aktivitetsimporten.
    job = (
        db.query(SyncJob)
        .filter(SyncJob.job_type.in_(ACTIVITY_JOBS))
        .order_by(SyncJob.created_at.desc(), SyncJob.updated_at.desc())
        .first()
    )
    if job is None:
        return None
    result = job.result if isinstance(job.result, dict) else {}
    stamp = job.end_time or job.start_time or job.created_at
    if stamp and stamp.tzinfo is None:  # SQLite lagrer UTC uten tidssone.
        stamp = stamp.replace(tzinfo=timezone.utc)
    return {
        "job_type": job.job_type,
        "status": job.status,
        "at": stamp.isoformat() if stamp else None,
        "sync_status": result.get("sync_status"),
        "error_category": result.get("error_category"),
        # Ikke eksponer jobbens rå feilmelding, logger eller aktivitetshistorikk.
        "message": result.get("message") if result.get("sync_status") else None,
    }


def dashboard_data_quality(db: Session, day: date) -> dict:
    """Avgrens målinger til valgt dato. Jobb og ventende beregninger er nåstatus."""
    start = day - timedelta(days=WINDOW_DAYS - 1)
    days = {start + timedelta(days=i) for i in range(WINDOW_DAYS)}
    covered = covered_dates(db, start, day)
    sessions = (
        db.query(
            Activity.start_time, Activity.average_heart_rate, Activity.has_detailed_data,
            Activity.training_stress_score, Activity.epoc,
        )
        .filter(
            Activity.start_time >= datetime.combine(start, time.min),
            Activity.start_time < datetime.combine(day + timedelta(days=1), time.min),
        )
        .all()
    )
    active = {row.start_time.date() for row in sessions}
    missing = days - active - covered
    health = []
    for key, label, column, value in (
        ("sleep", "Søvn", Sleep.sleep_date, Sleep.total_sleep_time),
        ("hrv", "HRV", HRV.measurement_date, HRV.rmssd),
        ("rhr", "Hvilepuls", RestingHeartRate.measurement_date, RestingHeartRate.resting_heart_rate),
    ):
        # Bare dager med målingen rådet kan bruke, ikke tomme eller dupliserte rader.
        count, latest = (
            db.query(func.count(func.distinct(column)), func.max(column))
            .filter(column.between(start, day), value.isnot(None))
            .one()
        )
        health.append({
            "key": key, "label": label, "days": count,
            "latest": latest.isoformat() if latest else None,
        })

    derived = derived_metrics_freshness(db)
    return {
        "start": start.isoformat(),
        "end": day.isoformat(),
        "window_days": WINDOW_DAYS,
        "activity": {
            "count": len(sessions),
            "active_days": len(active),
            "latest": max(active).isoformat() if active else None,
            "confirmed_empty_days": len(covered - active),
            "unverified_dates": sorted(d.isoformat() for d in missing),
            "with_hr": sum(row.average_heart_rate is not None for row in sessions),
            "with_details": sum(bool(row.has_detailed_data) for row in sessions),
            "with_load": sum(row.training_stress_score is not None or row.epoc is not None for row in sessions),
        },
        "health": health,
        "latest_sync": _latest_activity_sync(db),
        "derived": {
            "status": derived["status"],
            "skipped_count": len(derived["skipped_activity_ids"]),
            "timed_out_count": len(derived["timed_out_activity_ids"]),
            "snapshot_incomplete": derived["snapshot_timed_out"],
        },
    }
