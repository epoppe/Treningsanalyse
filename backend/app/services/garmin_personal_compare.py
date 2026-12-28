"""Sammenlign Personal API med lokalt lagrede garminconnect-data uten å skrive."""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..database.models.activity import Activity
from ..database.models.garmin_health import GarminDailyWellness, GarminHealthTimeseries
from ..database.models.sleep import HRV, RestingHeartRate, Sleep
from .garmin_personal_client import GarminPersonalClient
from .garmin_personal_errors import GarminPersonalError, GarminPersonalMissingDataError, GarminPersonalNotConfiguredError
from .garmin_personal_normalize import (
    normalize_activity_detail,
    normalize_activity_summary,
    normalize_heart_rate_day,
    normalize_hrv,
    normalize_sleep,
    zip_fit_report,
)
from .garmin_provider import provider_diagnostics

# Toleranser per datatype. Ingen felles prosentgrense.
TOLERANCES = {
    "distance_m": 5.0,
    "duration_s": 2.0,
    "average_hr_bpm": 1.0,
    "training_effect": 0.1,
    "training_load": 1.0,
    "resting_heart_rate": 1.0,
    "hrv_ms": 1.0,
    "sleep_seconds": 60.0,
    "steps": 0.0,
    "vo2": 0.1,
}


def compare_values(field: str, local: Any, personal: Any, tolerance: Optional[float]) -> dict[str, Any]:
    result = {
        "field": field,
        "local": local,
        "personal": personal,
        "local_missing": local is None,
        "personal_missing": personal is None,
        "null_vs_zero": (local is None and personal == 0) or (personal is None and local == 0),
        "within_tolerance": None,
        "delta": None,
    }
    if local is None or personal is None:
        result["within_tolerance"] = local is None and personal is None
        return result
    try:
        delta = float(personal) - float(local)
    except (TypeError, ValueError):
        result["within_tolerance"] = local == personal
        return result
    result["delta"] = delta
    limit = 0.0 if tolerance is None else tolerance
    result["within_tolerance"] = abs(delta) <= limit
    return result


def _local_day(db: Session, day: date) -> dict[str, Any]:
    sleep = db.query(Sleep).filter(Sleep.sleep_date == day).one_or_none()
    hrv = db.query(HRV).filter(HRV.measurement_date == day).one_or_none()
    resting = db.query(RestingHeartRate).filter(RestingHeartRate.measurement_date == day).one_or_none()
    wellness = db.query(GarminDailyWellness).filter(GarminDailyWellness.calendar_date == day).one_or_none()
    heart = (
        db.query(GarminHealthTimeseries)
        .filter(
            GarminHealthTimeseries.calendar_date == day,
            GarminHealthTimeseries.metric_type == "heart_rate_day",
        )
        .one_or_none()
    )
    return {
        "sleep_time_seconds": None if sleep is None else sleep.total_sleep_time,
        "hrv_last_night": None if hrv is None else hrv.rmssd,
        "resting_heart_rate": None if resting is None else resting.resting_heart_rate,
        "steps": None if wellness is None else wellness.steps,
        "heart_rate_samples": None if heart is None else heart.sample_count,
        "source": "local_garminconnect",
    }


def _safe_call(label: str, fn):
    try:
        return {"status": "ok", "value": fn()}
    except GarminPersonalMissingDataError:
        return {"status": "missing_data", "value": None}
    except GarminPersonalError as exc:
        return {"status": exc.category, "value": None, "message": str(exc)}
    except Exception:
        return {"status": "error", "value": None, "message": f"{label} feilet"}


def build_comparison_report(
    db: Session,
    client: Optional[GarminPersonalClient],
    *,
    training_date: date,
    rest_date: date,
    overnight_date: date,
    older_date: Optional[date] = None,
    activity_id: Optional[str] = None,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "mode": "compare",
        "writes_production": False,
        "publishes_coaching": False,
        "live_verified": False,
        "fixture_tested": True,
        "provider": provider_diagnostics(),
        "samples": [],
        "activity": None,
        "limitations": [],
    }
    if client is None:
        report["limitations"].append("Personal API-nøkkel er ikke konfigurert. Ingen live-kall er utført.")
        report["personal_status"] = "not_configured"
        return report

    report["personal_status"] = "configured"
    dates = [
        ("training_day", training_date),
        ("rest_day", rest_date),
        ("overnight", overnight_date),
    ]
    if older_date is not None:
        dates.append(("older_period", older_date))

    for label, day in dates:
        local = _local_day(db, day)
        sleep_call = _safe_call("sleep", lambda day=day: client.get_daily_sleep(day.isoformat()))
        hrv_call = _safe_call("hrv", lambda day=day: client.get_daily_hrv(day.isoformat()))
        hr_call = _safe_call("heart_rate", lambda day=day: client.get_daily_heart_rate(day.isoformat()))
        steps_call = _safe_call("steps", lambda day=day: client.get_steps_daily(day.isoformat(), day.isoformat()))
        sleep = normalize_sleep(sleep_call["value"] if isinstance(sleep_call["value"], dict) else None)
        hrv = normalize_hrv(hrv_call["value"] if isinstance(hrv_call["value"], dict) else None)
        heart = normalize_heart_rate_day(hr_call["value"] if isinstance(hr_call["value"], dict) else None)
        steps_rows = steps_call["value"] if isinstance(steps_call["value"], list) else []
        steps_value = None
        if steps_rows and isinstance(steps_rows[0], dict):
            steps_value = steps_rows[0].get("totalSteps")
        partial = any(
            value is None
            for value in (
                None if sleep is None else sleep.get("sleep_time_seconds"),
                None if heart is None else heart.get("resting_heart_rate"),
            )
        )
        report["samples"].append({
            "label": label,
            "calendar_date": day.isoformat(),
            "partial": partial,
            "calls": {
                "sleep": sleep_call["status"],
                "hrv": hrv_call["status"],
                "heart_rate": hr_call["status"],
                "steps": steps_call["status"],
            },
            "coverage": {
                "local_heart_rate_samples": local["heart_rate_samples"],
                "personal_heart_rate_samples": None if heart is None else heart.get("sample_count"),
                "personal_hrv_readings": None if hrv is None else hrv.get("reading_count"),
                "sleep_levels_in_personal_response": None if sleep is None else sleep.get("sleep_levels_present"),
            },
            "fields": [
                compare_values("sleep_seconds", local["sleep_time_seconds"], None if sleep is None else sleep.get("sleep_time_seconds"), TOLERANCES["sleep_seconds"]),
                compare_values("hrv", local["hrv_last_night"], None if hrv is None else hrv.get("last_night_avg"), TOLERANCES["hrv_ms"]),
                compare_values("resting_heart_rate", local["resting_heart_rate"], None if heart is None else heart.get("resting_heart_rate"), TOLERANCES["resting_heart_rate"]),
                compare_values("steps", local["steps"], steps_value, TOLERANCES["steps"]),
            ],
            "dates": {
                "local_calendar_date": day.isoformat(),
                "personal_sleep_calendar_date": None if sleep is None else sleep.get("calendar_date"),
                "personal_sleep_start_utc": None if sleep is None else sleep.get("sleep_start_utc"),
                "personal_sleep_end_utc": None if sleep is None else sleep.get("sleep_end_utc"),
            },
        })

    if activity_id:
        local_activity = db.query(Activity).filter(Activity.activity_id == str(activity_id)).one_or_none()
        detail_call = _safe_call("activity", lambda: client.get_activity(int(activity_id)))
        search_call = _safe_call(
            "activity_search",
            lambda: client.search_activities_paged(
                start_date=training_date.isoformat(),
                end_date=training_date.isoformat(),
            ),
        )
        fit_call = _safe_call("fit", lambda: client.download_activity_zip(int(activity_id)))
        workout_call = _safe_call("workouts", lambda: client.get_activity_workouts(int(activity_id)))
        detail = normalize_activity_detail(detail_call["value"]) if isinstance(detail_call["value"], dict) else None
        search_rows = search_call["value"] if isinstance(search_call["value"], list) else []
        search_match = None
        for row in search_rows:
            if isinstance(row, dict) and str(row.get("activityId")) == str(activity_id):
                search_match = normalize_activity_summary(row)
                break
        fit_report = zip_fit_report(fit_call["value"]) if isinstance(fit_call["value"], (bytes, bytearray)) else None
        workouts = workout_call["value"] if isinstance(workout_call["value"], list) else None
        report["activity"] = {
            "activity_id": str(activity_id),
            "calls": {
                "detail": detail_call["status"],
                "search": search_call["status"],
                "fit": fit_call["status"],
                "workouts": workout_call["status"],
            },
            "local_present": local_activity is not None,
            "fields": [
                compare_values("distance_m", None if local_activity is None else local_activity.distance, None if detail is None else detail.get("distance_m"), TOLERANCES["distance_m"]),
                compare_values("duration_s", None if local_activity is None else local_activity.duration, None if detail is None else detail.get("duration_s"), TOLERANCES["duration_s"]),
                compare_values(
                    "aerobic_training_effect",
                    None if local_activity is None else local_activity.total_training_effect,
                    None if detail is None else detail.get("aerobic_training_effect"),
                    TOLERANCES["training_effect"],
                ),
                compare_values(
                    "anaerobic_training_effect",
                    None if local_activity is None else local_activity.total_anaerobic_training_effect,
                    None if detail is None else detail.get("anaerobic_training_effect"),
                    TOLERANCES["training_effect"],
                ),
                compare_values(
                    "activity_training_load",
                    None if local_activity is None else local_activity.garmin_training_load,
                    None if detail is None else detail.get("activity_training_load"),
                    TOLERANCES["training_load"],
                ),
                compare_values(
                    "epoc",
                    None if local_activity is None else local_activity.epoc,
                    None if detail is None else detail.get("epoc"),
                    None,
                ),
            ],
            "search_training_effect": None if search_match is None else search_match.get("aerobic_training_effect"),
            "epoc_explicit_in_personal_response": None if detail is None else detail.get("epoc_present"),
            "recovery_time_explicit_in_personal_response": None if detail is None else detail.get("recovery_time_present"),
            "fit": fit_report,
            "workout_count": None if workouts is None else len(workouts),
            "planned_workout_reconstructed_from_fit": False,
        }
    report["limitations"].append(
        "Rapporten sammenligner Personal API med lokalt lagrede verdier. Den skriver ikke databasen og inneholder ikke rå serier."
    )
    return report


def require_client(factory) -> GarminPersonalClient:
    try:
        return factory()
    except GarminPersonalNotConfiguredError:
        raise
