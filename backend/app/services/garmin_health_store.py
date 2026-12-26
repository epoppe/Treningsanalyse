"""Lagring av Garmin-helsetidsserier uten å overskrive mer komplette data."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..database.models.garmin_health import GarminDailyWellness, GarminHealthTimeseries
from ..database.models.sleep import SleepStage
from .health_series_quality import series_is_more_complete
from .garmin_health_normalizers import naive_utc_now


def _row_as_payload(row: GarminHealthTimeseries) -> dict[str, Any]:
    return {
        "valid_sample_count": row.valid_sample_count,
        "sample_count": row.sample_count,
        "coverage_status": row.coverage_status,
    }


def upsert_timeseries(db: Session, payload: Optional[dict[str, Any]]) -> bool:
    if not payload:
        return False
    calendar_date = date.fromisoformat(str(payload["calendar_date"]))
    metric_type = str(payload["metric_type"])
    existing = (
        db.query(GarminHealthTimeseries)
        .filter_by(calendar_date=calendar_date, metric_type=metric_type)
        .first()
    )
    incoming_valid = int(payload.get("valid_sample_count") or 0)
    if incoming_valid <= 0:
        return False
    if existing and not series_is_more_complete(_row_as_payload(existing), payload):
        return False

    target = existing or GarminHealthTimeseries(calendar_date=calendar_date, metric_type=metric_type)
    target.source = payload.get("source") or "GARMIN"
    target.source_endpoint = payload.get("source_endpoint") or ""
    target.schema_version = int(payload.get("schema_version") or 1)
    target.measurement_unit = payload.get("measurement_unit")
    target.timestamp_unit = payload.get("timestamp_unit")
    target.sample_count = int(payload.get("sample_count") or 0)
    target.valid_sample_count = incoming_valid
    target.invalid_sample_count = int(payload.get("invalid_sample_count") or 0)
    target.first_sample_utc = payload.get("first_sample_utc")
    target.last_sample_utc = payload.get("last_sample_utc")
    target.nominal_interval_seconds = payload.get("nominal_interval_seconds")
    target.coverage_status = payload.get("coverage_status") or "unknown"
    target.quality_flags = payload.get("quality_flags")
    target.samples = payload.get("samples")
    target.fetched_at = naive_utc_now()
    target.updated_at = naive_utc_now()
    if existing is None:
        db.add(target)
    return True


def upsert_daily_wellness(
    db: Session,
    calendar_date: date,
    *,
    steps: Optional[int] = None,
    step_goal: Optional[int] = None,
    steps_source: Optional[str] = None,
    intensity_moderate_minutes: Optional[float] = None,
    intensity_vigorous_minutes: Optional[float] = None,
    intensity_weighted_minutes: Optional[float] = None,
    intensity_weekly_goal: Optional[float] = None,
    intensity_source: Optional[str] = None,
    source_endpoint: Optional[str] = None,
) -> bool:
    row = db.query(GarminDailyWellness).filter_by(calendar_date=calendar_date).first()
    if row is None:
        # autoflush is disabled, so a pending insert from the same session is
        # invisible to query() and would otherwise create a duplicate primary key.
        for pending in db.new:
            if isinstance(pending, GarminDailyWellness) and pending.calendar_date == calendar_date:
                row = pending
                break
    created = row is None
    if row is None:
        row = GarminDailyWellness(calendar_date=calendar_date)
        db.add(row)
        db.flush()
    changed = created
    updates = {
        "steps": steps,
        "step_goal": step_goal,
        "steps_source": steps_source,
        "intensity_moderate_minutes": intensity_moderate_minutes,
        "intensity_vigorous_minutes": intensity_vigorous_minutes,
        "intensity_weighted_minutes": intensity_weighted_minutes,
        "intensity_weekly_goal": intensity_weekly_goal,
        "intensity_source": intensity_source,
        "source_endpoint": source_endpoint,
    }
    for attr, value in updates.items():
        if value is None:
            continue
        if getattr(row, attr) != value:
            setattr(row, attr, value)
            changed = True
    if changed:
        row.coverage_status = "complete" if row.steps is not None else "partial"
        row.fetched_at = naive_utc_now()
        row.updated_at = naive_utc_now()
    return changed


def replace_sleep_stages(db: Session, calendar_date: date, payload: Optional[dict[str, Any]]) -> bool:
    if not payload or not payload.get("samples"):
        return False
    existing = db.query(SleepStage).filter(SleepStage.sleep_date == calendar_date).all()
    incoming_count = len(payload["samples"])
    if existing and incoming_count < len(existing):
        return False
    for row in existing:
        db.delete(row)
    now = naive_utc_now()
    for sample in payload["samples"]:
        start = datetime.fromtimestamp(sample["start_ms"] / 1000.0, tz=timezone.utc).replace(tzinfo=None)
        end = datetime.fromtimestamp(sample["end_ms"] / 1000.0, tz=timezone.utc).replace(tzinfo=None)
        db.add(
            SleepStage(
                sleep_date=calendar_date,
                start_time=start,
                end_time=end,
                duration=sample.get("duration_seconds"),
                stage=str(sample.get("stage") or "UNKNOWN").lower(),
                movement_intensity=sample.get("movement"),
                created_at=now,
            )
        )
    return True


def timeseries_exists(db: Session, calendar_date: date, metric_type: str) -> bool:
    row = (
        db.query(GarminHealthTimeseries.valid_sample_count)
        .filter_by(calendar_date=calendar_date, metric_type=metric_type)
        .first()
    )
    return bool(row and (row[0] or 0) > 0)
