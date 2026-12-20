"""Felles historisk klassifisering for terskel-, VO2- og volumanalyse.

Laster løpeaktiviteter, runder og terskelhistorikk samlet.
Klassifiserer hver aktivitet én gang med lokale terskler.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session, joinedload, selectinload

from ..database.models.activity import Activity
from ..database.models.lactate_threshold_history import LactateThresholdHistory
from ..storage import DataStorage
from ..utils.activity_filters import is_running_activity
from .activity_time import activity_local_date, local_date_from_utc
from .session_classifier_service import SessionClassifierService

MIN_CLASSIFICATION_COVERAGE_PCT = 80.0
MIN_RUNNING_ACTIVITIES = 1


def daterange_contains(day: date, start: date, end: date) -> bool:
    return start <= day <= end


def validated_duration_minutes(duration_seconds: Any) -> Optional[float]:
    """Gyldig varighet i minutter. Manglende eller ugyldig verdi blir ikke null."""
    if duration_seconds is None or isinstance(duration_seconds, bool):
        return None
    try:
        seconds = float(duration_seconds)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(seconds) or seconds <= 0:
        return None
    return seconds / 60.0


def load_running_activities(db: Session, start: date, end: date) -> list[Activity]:
    window_start = start - timedelta(days=1)
    window_end = end + timedelta(days=1)
    rows = (
        db.query(Activity)
        .options(
            joinedload(Activity.activity_type),
            selectinload(Activity.laps),
        )
        .filter(
            Activity.start_time >= datetime.combine(window_start, time.min),
            Activity.start_time < datetime.combine(window_end + timedelta(days=1), time.min),
        )
        .all()
    )
    selected = []
    seen: set[str] = set()
    for activity in rows:
        activity_id = str(activity.activity_id)
        if activity_id in seen or not is_running_activity(activity, include_treadmill=False):
            continue
        local_day = activity_local_date(activity)
        if not daterange_contains(local_day, start, end):
            continue
        seen.add(activity_id)
        selected.append(activity)
    return selected


def threshold_history_rows(db: Session) -> list[LactateThresholdHistory]:
    return (
        db.query(LactateThresholdHistory)
        .order_by(LactateThresholdHistory.observed_at.asc(), LactateThresholdHistory.id.asc())
        .all()
    )


def thresholds_on_local_day(
    rows: list[LactateThresholdHistory],
    local_day: date,
) -> tuple[Optional[float], Optional[float]]:
    """Siste terskel hvis lokale observasjonsdato er på eller før aktivitetsdatoen."""
    chosen = None
    for row in rows:
        if row.observed_at is None or row.lactate_threshold_heart_rate is None:
            continue
        if local_date_from_utc(row.observed_at) <= local_day:
            chosen = row
    if chosen is None:
        return None, None
    lt2 = float(chosen.lactate_threshold_heart_rate)
    return round(lt2 * 0.85, 0), round(lt2, 0)


def _lap_data_available(activity: Activity) -> bool:
    return bool(activity.laps)


def classify_running_activities(
    db: Session,
    storage: Optional[DataStorage],
    activities: list[Activity],
) -> dict[str, dict[str, Any]]:
    classifier = SessionClassifierService(db, storage)
    history = threshold_history_rows(db)
    classified: dict[str, dict[str, Any]] = {}
    for activity in activities:
        activity_id = str(activity.activity_id)
        if activity_id in classified:
            continue
        local_day = activity_local_date(activity)
        lt1_hr, lt2_hr = thresholds_on_local_day(history, local_day)
        documented = lt1_hr is not None and lt2_hr is not None
        lap_available = _lap_data_available(activity)
        if not documented:
            classified[activity_id] = {
                "activity_id": activity_id,
                "local_day": local_day,
                "session_type": "unknown",
                "classified": False,
                "historical_thresholds_documented": False,
                "historical_thresholds_available": False,
                "lt1_hr": None,
                "lt2_hr": None,
                "classification_confidence": None,
                "classification_evidence": None,
                "detected_work_repeats": None,
                "candidate_work_laps": None,
                "detected_recovery_segments": None,
                "interval_structure_quality": None,
                "interval_structure_flags": None,
                "interval_intensity_class": None,
                "interval_intensity_quality": None,
                "median_work_hr_bpm": None,
                "median_work_hr_relative_to_lt2_pct": None,
                "work_hr_coverage_pct": None,
                "work_bouts_above_lt2_pct": None,
                "interval_intensity_flags": None,
                "lap_data_available": lap_available,
                "duration_minutes": None if activity.duration is None else float(activity.duration) / 60.0,
            }
            continue
        result = classifier.classify_activity(
            activity,
            end_date=local_day,
            lt1_hr=lt1_hr,
            lt2_hr=lt2_hr,
            include_treadmill=False,
        )
        interval = classifier._interval_structure(activity, lt1_hr, lt2_hr)
        intensity = interval.get("interval_intensity") or {}
        session_type = result["session_type"]
        classified[activity_id] = {
            "activity_id": activity_id,
            "local_day": local_day,
            "session_type": session_type,
            "classified": session_type != "unknown",
            "historical_thresholds_documented": True,
            "historical_thresholds_available": True,
            "lt1_hr": lt1_hr,
            "lt2_hr": lt2_hr,
            "classification_confidence": result.get("confidence"),
            "classification_evidence": result.get("evidence"),
            "detected_work_repeats": interval.get("work_repeats"),
            "candidate_work_laps": interval.get("candidate_work_laps"),
            "detected_recovery_segments": interval.get("recovery_segments"),
            "interval_structure_quality": interval.get("interval_structure_quality"),
            "interval_structure_flags": interval.get("interval_structure_flags"),
            "interval_intensity_class": intensity.get("interval_intensity_class"),
            "interval_intensity_quality": intensity.get("interval_intensity_quality"),
            "median_work_hr_bpm": intensity.get("median_work_hr_bpm"),
            "median_work_hr_relative_to_lt2_pct": intensity.get("median_work_hr_relative_to_lt2_pct"),
            "work_hr_coverage_pct": intensity.get("work_hr_coverage_pct"),
            "work_bouts_above_lt2_pct": intensity.get("work_bouts_above_lt2_pct"),
            "interval_intensity_flags": intensity.get("interval_intensity_flags"),
            "lap_data_available": lap_available,
            "duration_minutes": None if activity.duration is None else float(activity.duration) / 60.0,
        }
    return classified


def load_period_classifications(
    block: dict[str, Any],
    activities: list[Activity],
    classifications: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    load_start = date.fromisoformat(block["load_start"])
    load_end = date.fromisoformat(block["load_end"])
    rows = []
    seen: set[str] = set()
    for activity in activities:
        activity_id = str(activity.activity_id)
        if activity_id in seen:
            continue
        local_day = activity_local_date(activity)
        if not daterange_contains(local_day, load_start, load_end):
            continue
        seen.add(activity_id)
        rows.append(classifications[activity_id])
    return rows
