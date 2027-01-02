"""Felles historisk klassifisering for terskel-, VO2- og volumanalyse.

Laster løpeaktiviteter, runder og terskelhistorikk samlet.
Klassifiserer hver aktivitet én gang med lokale terskler.
"""

from __future__ import annotations

import math
import os
from datetime import date, datetime, time, timedelta
from typing import Any, Optional, cast

from sqlalchemy.orm import Session, joinedload, selectinload

from ..database.models.activity import Activity
from ..database.models.lactate_threshold_history import LactateThresholdHistory
from ..database.models.session_type_review import SessionTypeReview
from ..storage import DataStorage
from ..utils.activity_filters import is_running_activity
from .activity_time import activity_local_date, local_date_from_utc
from .analysis_read_cache import cached_analysis, database_cache_token
from .interval_work_summary import build_interval_work_summary, empty_interval_work_summary
from .session_classifier_service import SESSION_TYPES, SessionClassifierService

WORK_SUMMARY_AGGREGATE_KEYS = (
    "work_duration_seconds",
    "high_intensity_work_duration_seconds",
    "work_duration_complete",
    "work_duration_quality",
    "interval_structure_source",
    "partial_work_duration_seconds",
    "work_duration_flags",
)


def work_summary_aggregates(
    interval: Optional[dict[str, Any]],
    *,
    lt2_hr: Optional[float],
    historical_thresholds_available: bool,
    lap_data_available: bool,
) -> dict[str, Any]:
    """Aggreger dokumentert arbeidstid fra allerede valgt intervallstruktur.

    Returnerer ikke individuelle arbeidsdrag. Leser ikke FIT og klassifiserer ikke på nytt.
    """
    if not historical_thresholds_available or interval is None:
        summary = empty_interval_work_summary(flags=["MISSING_HISTORICAL_THRESHOLDS"])
        source = None
    else:
        resolution = interval.get("source_resolution") or {}
        source = resolution.get("interval_structure_source") or interval.get("interval_structure_source")
        if not source:
            source = "ACTIVITY_LAPS" if lap_data_available else "NONE"
        summary_structure = {**interval, "interval_structure_source": source}
        summary = build_interval_work_summary(
            summary_structure,
            lt2_hr=lt2_hr,
            historical_thresholds_available=True,
        )
    return {
        "work_duration_seconds": summary.get("work_duration_seconds"),
        "partial_work_duration_seconds": summary.get("partial_work_duration_seconds"),
        "high_intensity_work_duration_seconds": summary.get("high_intensity_work_duration_seconds"),
        "work_duration_complete": summary.get("work_duration_complete"),
        "work_duration_quality": summary.get("work_duration_quality"),
        "work_duration_flags": list(summary.get("work_duration_flags") or []),
        "interval_structure_source": source or summary.get("interval_structure_source"),
    }

REVIEW_BATCH_SIZE = 400
MANUAL_SESSION_TYPES = frozenset(item for item in SESSION_TYPES if item != "unknown")
ORIGIN_AUTOMATIC = "AUTOMATIC"
ORIGIN_USER_CONFIRMED = "USER_CONFIRMED"
ORIGIN_USER_CORRECTED = "USER_CORRECTED"
ORIGIN_UNKNOWN = "UNKNOWN"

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


def resolve_effective_session_type(
    automatic_session_type: Optional[str],
    review: Optional[SessionTypeReview],
    *,
    as_of_date: Optional[date],
    use_manual_session_reviews: bool,
) -> dict[str, Any]:
    """Velg økttype for analysen uten å endre den automatiske klassifiseringen."""
    automatic = automatic_session_type or "unknown"
    resolved = {
        "automatic_session_type": automatic,
        "manual_session_type": None,
        "effective_session_type": automatic,
        "classification_origin": ORIGIN_UNKNOWN if automatic == "unknown" else ORIGIN_AUTOMATIC,
        "review_status": "UNREVIEWED",
        "manual_review_applied": False,
        "classification_changed": False,
        "manual_review_invalid": False,
    }
    reviewed_at = None if review is None else cast(Optional[datetime], review.reviewed_at)
    if not use_manual_session_reviews or review is None or as_of_date is None or reviewed_at is None:
        return resolved
    if local_date_from_utc(reviewed_at) > as_of_date:
        return resolved

    manual_session_type = cast(Optional[str], review.manual_session_type)
    review_status = cast(str, review.review_status)
    resolved["manual_session_type"] = manual_session_type
    resolved["review_status"] = review_status
    valid = review_status in {"CONFIRMED", "CORRECTED"} and manual_session_type in MANUAL_SESSION_TYPES
    if not valid:
        resolved["manual_review_invalid"] = True
        return resolved

    resolved["effective_session_type"] = manual_session_type
    resolved["manual_review_applied"] = True
    resolved["classification_changed"] = manual_session_type != automatic
    resolved["classification_origin"] = (
        ORIGIN_USER_CONFIRMED if review.review_status == "CONFIRMED" else ORIGIN_USER_CORRECTED
    )
    return resolved


def load_session_type_reviews(db: Session, activity_ids: list[str]) -> dict[str, SessionTypeReview]:
    """Ett filtrert oppslag per batch. Ingen spørring per aktivitet."""
    found: dict[str, SessionTypeReview] = {}
    unique_ids = list(dict.fromkeys(str(activity_id) for activity_id in activity_ids))
    for start in range(0, len(unique_ids), REVIEW_BATCH_SIZE):
        batch = unique_ids[start : start + REVIEW_BATCH_SIZE]
        if not batch:
            continue
        rows = db.query(SessionTypeReview).filter(SessionTypeReview.activity_id.in_(batch)).all()
        for row in rows:
            found[str(row.activity_id)] = row
    return found


def apply_manual_session_reviews(
    db: Session,
    classified: dict[str, dict[str, Any]],
    as_of_date: date,
) -> dict[str, dict[str, Any]]:
    reviews = load_session_type_reviews(db, list(classified))
    applied: dict[str, dict[str, Any]] = {}
    for activity_id, row in classified.items():
        resolved = resolve_effective_session_type(
            row.get("session_type"),
            reviews.get(activity_id),
            as_of_date=as_of_date,
            use_manual_session_reviews=True,
        )
        updated = dict(row)
        updated.update(resolved)
        updated["automatic_classified"] = bool(row.get("classified"))
        updated["session_type"] = resolved["effective_session_type"]
        updated["classified"] = resolved["effective_session_type"] != "unknown"
        updated["effective_classified"] = updated["classified"]
        applied[activity_id] = updated
    return applied


def _coverage_pct(part: int, whole: int) -> Optional[float]:
    if whole <= 0:
        return None
    return 100.0 * part / whole


def manual_review_block_diagnostics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    running = len(rows)
    automatic = sum(1 for row in rows if row.get("automatic_classified"))
    effective = sum(1 for row in rows if row.get("effective_classified", row.get("classified")))
    reviewed = sum(1 for row in rows if row.get("review_status") in {"CONFIRMED", "CORRECTED"})
    confirmed = sum(1 for row in rows if row.get("manual_review_applied") and row.get("review_status") == "CONFIRMED")
    corrected = sum(1 for row in rows if row.get("manual_review_applied") and row.get("review_status") == "CORRECTED")
    changed = sum(1 for row in rows if row.get("classification_changed"))
    without_thresholds = sum(
        1
        for row in rows
        if row.get("manual_review_applied")
        and row.get("effective_classified")
        and not row.get("historical_thresholds_documented")
    )
    return {
        "running_activity_count": running,
        "automatically_classified_count": automatic,
        "effectively_classified_count": effective,
        "reviewed_activity_count": reviewed,
        "confirmed_activity_count": confirmed,
        "corrected_activity_count": corrected,
        "classification_changed_count": changed,
        "automatic_classification_coverage_pct": _coverage_pct(automatic, running),
        "effective_classification_coverage_pct": _coverage_pct(effective, running),
        "manual_review_coverage_pct": _coverage_pct(reviewed, running),
        "manual_classified_without_thresholds_count": without_thresholds,
    }


def unique_analysis_rows(
    blocks: list[dict[str, Any]],
    activities: list[Activity],
    classifications: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    rows = []
    seen: set[str] = set()
    for block in blocks:
        for row in load_period_classifications(block, activities, classifications):
            activity_id = str(row["activity_id"])
            if activity_id in seen:
                continue
            seen.add(activity_id)
            rows.append(row)
    return rows


def manual_review_summary(
    blocks: list[dict[str, Any]],
    activities: list[Activity],
    classifications: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    rows = unique_analysis_rows(blocks, activities, classifications)
    diagnostics = manual_review_block_diagnostics(rows)
    transitions: dict[str, int] = {}
    for row in rows:
        automatic = row.get("automatic_session_type") or "unknown"
        effective = row.get("effective_session_type") or automatic
        if automatic == effective:
            continue
        key = f"{automatic} -> {effective}"
        transitions[key] = transitions.get(key, 0) + 1
    return {
        "use_manual_session_reviews": True,
        "reviewed_activity_count": diagnostics["reviewed_activity_count"],
        "confirmed_activity_count": diagnostics["confirmed_activity_count"],
        "corrected_activity_count": diagnostics["corrected_activity_count"],
        "classification_changed_count": diagnostics["classification_changed_count"],
        "manual_review_coverage_pct": diagnostics["manual_review_coverage_pct"],
        "automatic_classification_coverage_pct": diagnostics["automatic_classification_coverage_pct"],
        "effective_classification_coverage_pct": diagnostics["effective_classification_coverage_pct"],
        "manual_classified_without_thresholds_count": diagnostics["manual_classified_without_thresholds_count"],
        "classification_transitions": dict(sorted(transitions.items())),
        "transition_note": (
            "Overgangene beskriver hvordan manuelle vurderinger endrer analysegrunnlaget "
            "mot dagens automatiske klassifisering. De er ikke et mål på algoritmens treffsikkerhet."
        ),
    }


def _classification_fingerprint(
    db: Session,
    storage: Optional[DataStorage],
    activities: list[Activity],
    use_fit_interval_fallback: bool,
    use_manual_session_reviews: bool,
    as_of_date: Optional[date],
) -> tuple:
    activity_part = []
    for activity in sorted(activities, key=lambda item: str(item.activity_id)):
        laps = tuple(
            (
                lap.lap_number,
                lap.duration,
                lap.distance,
                lap.average_heart_rate,
                lap.average_speed,
            )
            for lap in sorted(activity.laps or [], key=lambda lap: (lap.lap_number or 0, lap.id or 0))
        )
        activity_part.append((
            str(activity.activity_id),
            str(activity.start_time),
            activity.duration,
            activity.average_heart_rate,
            activity.average_speed,
            laps,
        ))
    history = tuple(
        (row.id, str(row.observed_at), row.lactate_threshold_heart_rate)
        for row in threshold_history_rows(db)
    )
    reviews: tuple = ()
    if use_manual_session_reviews:
        review_rows = db.query(
            SessionTypeReview.activity_id,
            SessionTypeReview.manual_session_type,
            SessionTypeReview.review_status,
            SessionTypeReview.reviewed_at,
        ).all()
        reviews = tuple(sorted(
            (str(activity_id), manual_session_type, review_status, str(reviewed_at))
            for activity_id, manual_session_type, review_status, reviewed_at in review_rows
        ))
    fit_stamp = None
    if use_fit_interval_fallback and storage is not None:
        details = getattr(storage, "activity_details_file", None)
        if details and os.path.exists(details):
            fit_stamp = (details, os.path.getmtime(details), os.path.getsize(details))
    return (
        database_cache_token(db),
        tuple(activity_part),
        history,
        reviews,
        bool(use_fit_interval_fallback),
        bool(use_manual_session_reviews),
        None if as_of_date is None else as_of_date.isoformat(),
        fit_stamp,
    )


def classify_running_activities(
    db: Session,
    storage: Optional[DataStorage],
    activities: list[Activity],
    use_fit_interval_fallback: bool = False,
    use_manual_session_reviews: bool = False,
    as_of_date: Optional[date] = None,
) -> dict[str, dict[str, Any]]:
    key = (
        "classify",
        _classification_fingerprint(
            db,
            storage,
            activities,
            use_fit_interval_fallback,
            use_manual_session_reviews,
            as_of_date,
        ),
    )
    return cached_analysis(
        key,
        lambda: _classify_running_activities(
            db,
            storage,
            activities,
            use_fit_interval_fallback,
            use_manual_session_reviews,
            as_of_date,
        ),
    )


def _classify_running_activities(
    db: Session,
    storage: Optional[DataStorage],
    activities: list[Activity],
    use_fit_interval_fallback: bool = False,
    use_manual_session_reviews: bool = False,
    as_of_date: Optional[date] = None,
) -> dict[str, dict[str, Any]]:
    classifier = SessionClassifierService(db, storage)
    history = threshold_history_rows(db)
    if use_fit_interval_fallback:
        _preload_fit_for_fallback(classifier, storage, activities, history)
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
                **work_summary_aggregates(
                    None,
                    lt2_hr=None,
                    historical_thresholds_available=False,
                    lap_data_available=lap_available,
                ),
            }
            if use_fit_interval_fallback:
                classified[activity_id].update(_empty_source_diagnostics())
            continue
        result = classifier.classify_activity(
            activity,
            end_date=local_day,
            lt1_hr=lt1_hr,
            lt2_hr=lt2_hr,
            include_treadmill=False,
            use_fit_interval_fallback=use_fit_interval_fallback,
        )
        interval = classifier._interval_structure(
            activity, lt1_hr, lt2_hr, use_fit_interval_fallback
        )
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
            **work_summary_aggregates(
                interval,
                lt2_hr=lt2_hr,
                historical_thresholds_available=True,
                lap_data_available=lap_available,
            ),
        }
        if use_fit_interval_fallback:
            classified[activity_id].update(_source_diagnostics(interval))
    if use_manual_session_reviews:
        if as_of_date is None:
            raise ValueError("as_of_date is required when manual session reviews are enabled")
        return apply_manual_session_reviews(db, classified, as_of_date)
    return classified


def _empty_source_diagnostics() -> dict[str, Any]:
    return {
        "interval_structure_source": None,
        "lap_structure_quality": None,
        "fit_structure_quality": None,
        "fit_fallback_attempted": False,
        "fit_fallback_used": False,
        "fit_fallback_reason": None,
        "selected_work_repeats": None,
        "selected_recovery_segments": None,
    }


def _source_diagnostics(interval: dict[str, Any]) -> dict[str, Any]:
    resolution = interval.get("source_resolution") or {}
    return {
        "interval_structure_source": resolution.get("interval_structure_source"),
        "lap_structure_quality": resolution.get("lap_structure_quality"),
        "fit_structure_quality": resolution.get("fit_structure_quality"),
        "fit_fallback_attempted": resolution.get("fit_fallback_attempted"),
        "fit_fallback_used": resolution.get("fit_fallback_used"),
        "fit_fallback_reason": resolution.get("fit_fallback_reason"),
        "selected_work_repeats": resolution.get("selected_work_repeats"),
        "selected_recovery_segments": resolution.get("selected_recovery_segments"),
    }


def _preload_fit_for_fallback(
    classifier: SessionClassifierService,
    storage: Optional[DataStorage],
    activities: list[Activity],
    history: list[Any],
) -> None:
    from .interval_structure import analyze_interval_structure
    from .interval_structure_resolver import lap_structure_needs_fit

    needed: list[str] = []
    seen: set[str] = set()
    for activity in activities:
        activity_id = str(activity.activity_id)
        if activity_id in seen:
            continue
        seen.add(activity_id)
        local_day = activity_local_date(activity)
        lt1_hr, lt2_hr = thresholds_on_local_day(history, local_day)
        if lt1_hr is None or lt2_hr is None:
            continue
        laps = list(activity.laps or [])
        lap_structure = analyze_interval_structure(laps, lt1_hr, lt2_hr)
        if lap_structure_needs_fit(lap_structure, bool(laps)):
            needed.append(activity_id)
    if storage is None or not needed:
        classifier.preload_fit_details({}, {activity_id: "unavailable" for activity_id in needed})
        return
    records, status = storage.get_activity_details_map(needed)
    classifier.preload_fit_details(records, status)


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
