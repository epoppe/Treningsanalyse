"""Lesestatus for cockpiten. Ingen ny poengsum eller endring av treningsmodellen."""

from datetime import date, datetime, timedelta, timezone

import pyarrow.parquet as pq
from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session

from ..config import data_path
from ..database.models import (
    Activity, ActivityType, AnalyticsSnapshot, BodyBattery, HRV, MetricProvenance,
    RestingHeartRate, Sleep, SyncJob, SyncState,
)
from ..utils.activity_filters import is_indoor_type_key
from .activity_coverage import covered_dates
from .activity_time import activity_local_date
from .freshness_policy import FreshnessPolicy
from .sync_modules.metric_isolation import STATE_KEY, derived_metrics_freshness
from .training_stress_service import TSS_INPUTS, activity_date_bounds, activity_tss

WINDOWS = (7, 28, 90)
ACTIVITY_JOBS = ("activities_sync", "full_sync", "new_activities_sync")
METRICS = {
    "derived_metrics": "Øktberegninger",
    "training_stress_score": "Belastning (TSS)",
    "average_power": "Effekt",
    "running_economy": "Løpsøkonomi",
    "negative_split_percent": "Negativ splitt",
    "decoupling_percent": "Pulsdrift",
    "avg_efficiency_factor": "Effektivitetsfaktor",
    "avg_grade_adjusted_speed": "Stigningsjustert fart",
    "fatigue_resistance_score": "Utmattelsesmotstand",
}


def _iso(stamp: datetime | None) -> str | None:
    if stamp and stamp.tzinfo is None:  # SQLite lagrer UTC uten tidssone.
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.isoformat() if stamp else None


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
    return {
        "job_type": job.job_type,
        "status": job.status,
        "at": _iso(stamp),
        "sync_status": result.get("sync_status"),
        "error_category": result.get("error_category"),
        # Ikke eksponer jobbens rå feilmelding, logger eller aktivitetshistorikk.
        "message": result.get("message") if result.get("sync_status") else None,
    }


def _sync_times(db: Session) -> dict:
    times = dict(
        db.query(SyncState.key, SyncState.last_synced_at)
        .filter(~SyncState.key.startswith("activity_source:"))
        .all()
    )
    # Sjekkpunktet for aktiviteter kan være flyttet midt i en avbrutt import.
    completed = db.query(func.max(SyncJob.end_time)).filter(SyncJob.status == "completed")
    times["activities"] = completed.filter(
        SyncJob.job_type.in_(ACTIVITY_JOBS),
        or_(
            SyncJob.result["base_sync_success"].as_boolean().is_(True),
            SyncJob.result["sync_status"].as_string().in_(("SUCCESS", "SUCCESS_EMPTY")),
        ),
    ).scalar()
    fit = SyncJob.result
    # FIT kan være en egen jobb eller del av aktivitetssynk.
    times["fit"] = completed.filter(
        SyncJob.job_type.in_((*ACTIVITY_JOBS, "fit_download")),
        or_(*[
            (part["total_count"].as_integer() > 0)
            & (part["success_count"].as_integer() == part["total_count"].as_integer())
            for part in (fit, fit["fit_data_result"], fit["activities"]["fit_data_result"])
        ]),
    ).scalar()
    return times


def _fit_ids(activities: list) -> set[str] | None:
    # Les bare id-kolonnen én gang, ikke et helt datasett per økt.
    ids = [int(row.activity_id) for row in activities if row.activity_id.isdecimal()]
    path = data_path("activity_details.parquet")
    if not ids or not path.exists():
        return set()
    try:
        table = pq.read_table(path, columns=["activity_id"], filters=[("activity_id", "in", ids)])
        return {str(key) for key in table["activity_id"].unique().to_pylist()}
    except (OSError, ValueError, TypeError):
        return None  # Lesefeil er ikke det samme som manglende FIT.


def _retry_status(db: Session) -> dict:
    """Alle ventende forsøk, også historiske feil uten betydning for dagens råd."""
    meta = db.query(SyncState.meta).filter(SyncState.key == STATE_KEY).scalar() or {}
    retries = meta.get("retry_by_activity_id") or {}
    ids = set(meta.get("skipped_activity_ids") or []) | retries.keys()
    rows = [retries.get(key, {}) for key in ids]
    missing = [r for r in rows if r.get("status") == "missing_data"]
    pending = [r for r in rows if r.get("status") != "missing_data" and not r.get("quarantined")]
    snapshot = meta.get("snapshot_retry") or {}
    next_attempt = min((r["next_retry_at"] for r in pending if r.get("next_retry_at")), default=None)
    return {
        "pending": len(pending),
        "quarantined": len(rows) - len(pending) - len(missing),
        "missing_data": len(missing),
        "next_retry_at": next_attempt,
        "snapshot_status": snapshot.get("status"),
        "snapshot_next_retry_at": snapshot.get("next_retry_at"),
    }


def _calculations(db: Session, day: date) -> list[dict]:
    rows = []
    # TSS lagrer original/estimated, ikke ok. missing er et ferdig, men tomt resultat.
    successful = case((
        MetricProvenance.quality_status.in_(("ok", "original", "estimated")),
        MetricProvenance.calculated_at,
    ))
    metrics = (
        db.query(MetricProvenance.metric_key, func.max(successful), func.max(MetricProvenance.calculated_at))
        .filter(MetricProvenance.entity_type == "activity", MetricProvenance.metric_key.in_(METRICS))
        .group_by(MetricProvenance.metric_key)
    )
    by_key = {key: (last_ok, last_attempt) for key, last_ok, last_attempt in metrics}
    for key, label in METRICS.items():
        last_ok, last_attempt = by_key.get(key, (None, None))
        rows.append({
            "key": key, "label": label, "last_success_at": _iso(last_ok),
            "origin": "estimated" if key == "average_power" else "calculated",
            "status": "unknown" if not last_attempt else "incomplete" if last_attempt != last_ok else "ok",
        })
    snapshots = {row.metric_key: row for row in db.query(AnalyticsSnapshot).filter(
        AnalyticsSnapshot.metric_key.in_(("critical_speed", "duration_curve"))
    )}
    for key, label in (("critical_speed", "Kritisk fart"), ("duration_curve", "Varighetskurve")):
        snapshot = snapshots.get(key)
        stamp = snapshot.calculated_at if snapshot else None
        available = stamp and stamp.date() <= day and snapshot.payload and snapshot.data_quality_score != 0
        age = FreshnessPolicy.assess(key, as_of=day, observed_on=stamp.date() if available else None)
        rows.append({
            "key": key, "label": label, "last_success_at": _iso(stamp) if available else None,
            "origin": "estimated" if key == "critical_speed" else "calculated",
            "status": age["freshness"], "age_days": age["age_days"],
        })
    return rows


def dashboard_data_quality(db: Session, day: date) -> dict:
    """Avgrens målinger til valgt dato. Jobber og beregningsstatus er nåstatus."""
    starts = {n: day - timedelta(days=n - 1) for n in WINDOWS}
    start = starts[90]
    covered = covered_dates(db, start, day)
    sessions = (
        db.query(
            Activity.activity_id, Activity.start_time, Activity.local_start_date, ActivityType.type_key,
            Activity.total_training_effect, Activity.total_anaerobic_training_effect,
            *(getattr(Activity, name) for name in TSS_INPUTS),
        )
        .outerjoin(Activity.activity_type)
        .filter(activity_date_bounds(start, day))
        .all()
    )
    sessions = [row for row in sessions if start <= activity_local_date(row) <= day]
    active = {activity_local_date(row) for row in sessions}
    fit_sessions = [row for row in sessions if not is_indoor_type_key(row.type_key)]
    ids = _fit_ids(fit_sessions)
    times = _sync_times(db)
    sources = []

    def source(key, label, origin, dates, *, expected=None, failed=False):
        latest = max(dates, default=None)
        coverage = {}
        for n, since in starts.items():
            total = n if expected is None else sum(d >= since for d in expected)
            present = sum(d >= since for d in dates)
            coverage[n] = {"present": None if failed else present, "expected": total}
        sources.append({
            "key": key, "label": label, "origin": origin, "coverage": coverage,
            "age_days": (day - latest).days if latest else None,
            "status": "failed" if failed else "not_applicable" if expected == [] else "ok" if latest else "missing",
            "last_success_at": _iso(times.get(key)),
        })

    source("activities", "Aktiviteter", "imported", active | covered)
    source("fit", "FIT", "imported",
           [activity_local_date(r) for r in fit_sessions if ids and r.activity_id in ids],
           expected=[activity_local_date(r) for r in fit_sessions], failed=ids is None)
    source("training_effect", "Training Effect", "imported", [
        activity_local_date(r) for r in sessions
        if (r.total_training_effect or 0) > 0 and (r.total_anaerobic_training_effect or 0) > 0
    ], expected=[activity_local_date(r) for r in sessions])
    for key, label, column, available in (
        ("sleep", "Søvn", Sleep.sleep_date, Sleep.total_sleep_time.isnot(None)),
        ("hrv", "HRV", HRV.measurement_date, HRV.rmssd.isnot(None)),
        ("resting_heart_rate", "Hvilepuls", RestingHeartRate.measurement_date,
         RestingHeartRate.resting_heart_rate.isnot(None)),
        ("body_battery", "Body Battery", BodyBattery.date, or_(
            BodyBattery.body_battery_charged.isnot(None), BodyBattery.body_battery_drained.isnot(None),
            BodyBattery.max_body_battery.isnot(None), BodyBattery.min_body_battery.isnot(None),
        )),
    ):
        dates = db.query(column).filter(column.between(start, day), available).distinct()
        source(key, label, "estimated" if key == "body_battery" else "measured", [d for d, in dates])

    days = {day - timedelta(days=i) for i in range(28)}
    missing = days - active - covered
    sessions = [s for s in sessions if activity_local_date(s) in days]
    derived = derived_metrics_freshness(db)
    return {
        "start": starts[28].isoformat(),
        "end": day.isoformat(),
        "window_days": 28,
        "activity": {
            "count": len(sessions),
            "active_days": len(active & days),
            "latest": max(active).isoformat() if sessions else None,
            "confirmed_empty_days": len((covered - active) & days),
            "unverified_dates": sorted(d.isoformat() for d in missing),
            "with_hr": sum(row.average_heart_rate is not None for row in sessions),
            "with_load": sum(activity_tss(row) is not None for row in sessions),
        },
        "sources": sources,
        "calculations": _calculations(db, date.today()),
        "latest_sync": _latest_activity_sync(db),
        "retry": _retry_status(db),
        "derived": {
            "status": derived["status"],
            "skipped_count": len(derived["skipped_activity_ids"]),
            "timed_out_count": len(derived["timed_out_activity_ids"]),
            "snapshot_incomplete": bool(derived.get("snapshot_failed") or derived["snapshot_timed_out"]),
        },
    }
