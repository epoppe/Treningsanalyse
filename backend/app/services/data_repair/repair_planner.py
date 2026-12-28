"""Skrivebeskyttet skanning og reparasjonsplan. Kontakter ikke Garmin."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session, defer, load_only

from ...database.models.activity import Activity, ActivityType
from ...database.models.body_battery import BodyBattery
from ...database.models.garmin_health import GarminDailyWellness, GarminHealthTimeseries
from ...database.models.sleep import HRV, RestingHeartRate, Sleep
from ...database.models.stress import Stress
from ...database.models.training_load import DailyTrainingLoad
from ...utils.activity_filters import RUNNING_TYPE_KEYS, TREADMILL_TYPE_KEYS
from ..activity_time import activity_local_date
from ..data_quality.metric_registry import METRIC_REGISTRY, REGISTRY_VERSION
from ..data_quality.value_status import (
    AVAILABLE,
    INSUFFICIENT_INPUT,
    MISSING,
    OUTDATED,
    NOT_APPLICABLE,
    NOT_YET_AVAILABLE,
    SOURCE_UNAVAILABLE,
    classify_number,
    local_today,
)
from ..training_effect_values import parse_training_effect
from ..training_stress_service import tss_needs_refresh
from .repair_repository import retry_blocked

RUNNING = RUNNING_TYPE_KEYS | TREADMILL_TYPE_KEYS
HEALTH_TIMESERIES = {
    "health.heart_rate_day": "heart_rate_day",
    "health.hrv_night": "hrv_night",
    "health.sleep": "sleep_timeline",
    "health.respiration": "respiration_day",
    "health.spo2": "spo2_day",
}


def _parse_day(value: Optional[str | date]) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def resolve_window(params: dict[str, Any]) -> tuple[date, date]:
    today = local_today()
    end = _parse_day(params.get("end_date")) or today
    start = _parse_day(params.get("start_date")) or (end - timedelta(days=29))
    if start > end:
        start, end = end, start
    return start, end


def _activity_query(db: Session, start: date, end: date, activity_ids: Optional[list[str]]):
    query = (
        db.query(Activity)
        .options(load_only(
            Activity.activity_id,
            Activity.start_time,
            Activity.local_start_date,
            Activity.duration,
            Activity.distance,
            Activity.average_heart_rate,
            Activity.total_training_effect,
            Activity.total_anaerobic_training_effect,
            Activity.garmin_training_load,
            Activity.epoc,
            Activity.training_stress_score,
            Activity.original_tss,
            Activity.tss_algorithm_version,
            Activity.tss_method,
            Activity.tss_quality_status,
            Activity.tss_source_hash,
            Activity.tss_calculated_at,
            Activity.intensity_factor,
            Activity.lactate_threshold_heart_rate,
            Activity.ground_contact_time,
            Activity.activity_type_id,
        ), defer(Activity.detailed_metrics))
        .filter(
            Activity.start_time >= datetime.combine(start, datetime.min.time()) - timedelta(days=1),
            Activity.start_time <= datetime.combine(end, datetime.max.time()) + timedelta(days=1),
        )
    )
    if activity_ids:
        query = query.filter(Activity.activity_id.in_(list(activity_ids)))
    return query.order_by(Activity.start_time.asc(), Activity.activity_id.asc())


def _type_map(db: Session) -> dict[int, str]:
    return {row.id: row.type_key or "unknown" for row in db.query(ActivityType.id, ActivityType.type_key).all()}


def _empty_bucket() -> dict[str, int]:
    return {
        "expected": 0,
        "available": 0,
        "missing": 0,
        "repairable": 0,
        "unavailable": 0,
        "not_applicable": 0,
        "local_recoverable": 0,
        "garmin_needed": 0,
    }


def _add(bucket: dict[str, int], status: str, *, repairable: bool = False, local: bool = False, garmin: bool = False) -> None:
    if status == NOT_APPLICABLE:
        bucket["not_applicable"] += 1
        return
    if status == NOT_YET_AVAILABLE:
        bucket["unavailable"] += 1
        return
    bucket["expected"] += 1
    if status == AVAILABLE:
        bucket["available"] += 1
        return
    if status in {SOURCE_UNAVAILABLE, INSUFFICIENT_INPUT}:
        bucket["unavailable"] += 1
        return
    bucket["missing"] += 1
    if repairable:
        bucket["repairable"] += 1
    if local:
        bucket["local_recoverable"] += 1
    if garmin:
        bucket["garmin_needed"] += 1


def _local_epoc_available(activity: Activity) -> bool:
    from ..training_effect_values import extract_explicit_epoc

    details = activity.detailed_metrics if isinstance(activity.detailed_metrics, dict) else {}
    summary = details.get("summaryDTO") if isinstance(details.get("summaryDTO"), dict) else details
    if not isinstance(summary, dict):
        return False
    return extract_explicit_epoc(summary) is not None


def _local_te_available(activity: Activity) -> bool:
    details = activity.detailed_metrics if isinstance(activity.detailed_metrics, dict) else {}
    summary = details.get("summaryDTO") if isinstance(details.get("summaryDTO"), dict) else details
    if not isinstance(summary, dict):
        return False
    return any(
        parse_training_effect(summary.get(key)) is not None
        for key in ("aerobicTrainingEffect", "totalTrainingEffect", "trainingEffect", "anaerobicTrainingEffect")
    ) or summary.get("activityTrainingLoad") is not None


def scan(db: Session, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    params = params or {}
    start, end = resolve_window(params)
    selected = set(params.get("metric_ids") or METRIC_REGISTRY)
    activity_ids = params.get("activity_ids")
    today = local_today()
    types = _type_map(db)
    by_metric = {metric_id: _empty_bucket() for metric_id in selected if metric_id in METRIC_REGISTRY}
    examined_activities = 0
    missing_tss = 0

    for activity in _activity_query(db, start, end, activity_ids).yield_per(200):
        day = activity_local_date(activity)
        if day < start or day > end:
            continue
        examined_activities += 1
        type_key = types.get(activity.activity_type_id, "unknown")
        running = type_key in RUNNING

        if "activity.duration" in by_metric:
            status = classify_number(activity.duration, allow_zero=False)
            _add(by_metric["activity.duration"], status, repairable=status != AVAILABLE, garmin=status != AVAILABLE)
        if "activity.distance" in by_metric:
            status = classify_number(activity.distance, allow_zero=True)
            _add(by_metric["activity.distance"], status, repairable=status != AVAILABLE, garmin=status != AVAILABLE)
        if "activity.average_heart_rate" in by_metric:
            if activity.average_heart_rate is None:
                _add(by_metric["activity.average_heart_rate"], MISSING, repairable=False, garmin=False)
            else:
                _add(
                    by_metric["activity.average_heart_rate"],
                    classify_number(activity.average_heart_rate, allow_zero=False, minimum=20, maximum=240),
                )
        if "activity.aerobic_te" in by_metric:
            present = parse_training_effect(activity.total_training_effect)
            status = AVAILABLE if present is not None else MISSING
            local = status != AVAILABLE and _local_te_available(activity)
            _add(by_metric["activity.aerobic_te"], status, repairable=status != AVAILABLE, local=local, garmin=status != AVAILABLE and not local)
        if "activity.anaerobic_te" in by_metric:
            present = parse_training_effect(activity.total_anaerobic_training_effect)
            status = AVAILABLE if present is not None else MISSING
            local = status != AVAILABLE and _local_te_available(activity)
            _add(by_metric["activity.anaerobic_te"], status, repairable=status != AVAILABLE, local=local, garmin=status != AVAILABLE and not local)
        if "activity.garmin_training_load" in by_metric:
            status = classify_number(activity.garmin_training_load, allow_zero=True)
            local = status != AVAILABLE and _local_te_available(activity)
            _add(
                by_metric["activity.garmin_training_load"],
                status,
                repairable=status != AVAILABLE,
                local=local,
                garmin=status != AVAILABLE and not local,
            )
        if "activity.explicit_epoc" in by_metric:
            status = classify_number(activity.epoc, allow_zero=True)
            if status == AVAILABLE:
                _add(by_metric["activity.explicit_epoc"], status)
            else:
                local = _local_epoc_available(activity)
                if local:
                    _add(by_metric["activity.explicit_epoc"], MISSING, repairable=True, local=True)
                else:
                    _add(by_metric["activity.explicit_epoc"], SOURCE_UNAVAILABLE)
        if "activity.tss" in by_metric:
            from ..training_stress_service import activity_tss

            computable = activity_tss(activity) is not None
            if not computable:
                _add(by_metric["activity.tss"], INSUFFICIENT_INPUT)
            elif activity.training_stress_score is None or (
                bool(params.get("include_outdated", True)) and tss_needs_refresh(activity)
            ):
                missing_tss += 1
                _add(by_metric["activity.tss"], MISSING if activity.training_stress_score is None else OUTDATED, repairable=True, local=True)
            else:
                _add(by_metric["activity.tss"], AVAILABLE)
        if "activity.running_dynamics" in by_metric:
            if not running:
                _add(by_metric["activity.running_dynamics"], NOT_APPLICABLE)
            else:
                status = classify_number(activity.ground_contact_time, allow_zero=False)
                _add(by_metric["activity.running_dynamics"], status)

    days = []
    current = start
    while current <= end:
        days.append(current)
        current += timedelta(days=1)

    series_rows = {
        (row.calendar_date, row.metric_type)
        for row in db.query(GarminHealthTimeseries.calendar_date, GarminHealthTimeseries.metric_type)
        .filter(GarminHealthTimeseries.calendar_date >= start, GarminHealthTimeseries.calendar_date <= end)
        .all()
    }
    hrv_days = {row.measurement_date for row in db.query(HRV.measurement_date).filter(HRV.measurement_date >= start, HRV.measurement_date <= end).all()}
    sleep_days = {row.sleep_date for row in db.query(Sleep.sleep_date).filter(Sleep.sleep_date >= start, Sleep.sleep_date <= end).all()}
    rhr_days = {
        row.measurement_date
        for row in db.query(RestingHeartRate.measurement_date).filter(
            RestingHeartRate.measurement_date >= start, RestingHeartRate.measurement_date <= end
        ).all()
    }
    stress_days = {row.stress_date for row in db.query(Stress.stress_date).filter(Stress.stress_date >= start, Stress.stress_date <= end).all()}
    bb_days = {row.date for row in db.query(BodyBattery.date).filter(BodyBattery.date >= start, BodyBattery.date <= end).all()}
    wellness = {
        row.calendar_date: row
        for row in db.query(GarminDailyWellness).filter(
            GarminDailyWellness.calendar_date >= start, GarminDailyWellness.calendar_date <= end
        ).all()
    }
    load_days = {
        row.day: row
        for row in db.query(DailyTrainingLoad).filter(DailyTrainingLoad.day >= start, DailyTrainingLoad.day <= end).all()
    }

    for day in days:
        pending_night = day >= today
        for metric_id, series_type in HEALTH_TIMESERIES.items():
            if metric_id not in by_metric:
                continue
            series_present = (day, series_type) in series_rows
            if metric_id == "health.hrv_night":
                present = series_present and day in hrv_days
            elif metric_id == "health.sleep":
                present = series_present and day in sleep_days
            else:
                present = series_present
            if present:
                _add(by_metric[metric_id], AVAILABLE)
            elif pending_night and metric_id in {"health.hrv_night", "health.sleep"}:
                _add(by_metric[metric_id], NOT_YET_AVAILABLE)
            else:
                blocked = retry_blocked(db, metric_id, day.isoformat())
                _add(by_metric[metric_id], MISSING, repairable=not blocked, garmin=not blocked)
        if "health.resting_hr" in by_metric:
            _add(by_metric["health.resting_hr"], AVAILABLE if day in rhr_days else MISSING, repairable=day not in rhr_days, garmin=day not in rhr_days)
        if "health.stress" in by_metric:
            _add(by_metric["health.stress"], AVAILABLE if day in stress_days else MISSING, repairable=day not in stress_days, garmin=day not in stress_days)
        if "health.body_battery" in by_metric:
            _add(by_metric["health.body_battery"], AVAILABLE if day in bb_days else MISSING, repairable=day not in bb_days, garmin=day not in bb_days)
        wellness_row = wellness.get(day)
        if "health.steps" in by_metric:
            present = wellness_row is not None and wellness_row.steps is not None
            _add(by_metric["health.steps"], AVAILABLE if present else MISSING, repairable=not present, garmin=not present)
        if "health.intensity_minutes" in by_metric:
            present = wellness_row is not None and (
                wellness_row.intensity_moderate_minutes is not None or wellness_row.intensity_vigorous_minutes is not None
            )
            _add(by_metric["health.intensity_minutes"], AVAILABLE if present else MISSING, repairable=not present, garmin=not present)
        load_row = load_days.get(day)
        for metric_id in ("daily.ctl", "daily.atl", "daily.tsb", "daily.acwr"):
            if metric_id not in by_metric:
                continue
            if load_row is None:
                _add(by_metric[metric_id], MISSING, repairable=True, local=True)
            else:
                _add(by_metric[metric_id], AVAILABLE)

    coverage_rows = []
    expected = available = missing = repairable = unavailable = 0
    for metric_id, bucket in by_metric.items():
        expected += bucket["expected"]
        available += bucket["available"]
        missing += bucket["missing"]
        repairable += bucket["repairable"]
        unavailable += bucket["unavailable"]
        coverage_rows.append(
            {
                "metric_id": metric_id,
                "label": METRIC_REGISTRY[metric_id]["display_name"],
                "origin": METRIC_REGISTRY[metric_id]["origin"],
                "expected": bucket["expected"],
                "available": bucket["available"],
                "missing": bucket["missing"],
                "repairable": bucket["repairable"],
                "unavailable": bucket["unavailable"],
                "not_applicable": bucket["not_applicable"],
                "coverage_pct": round(100.0 * bucket["available"] / bucket["expected"], 1) if bucket["expected"] else None,
                "denominator_rule": "Forventede observasjoner uten NOT_APPLICABLE og NOT_YET_AVAILABLE",
            }
        )

    garmin_needed = sum(bucket["garmin_needed"] for bucket in by_metric.values())
    local_recoverable = sum(bucket["local_recoverable"] for bucket in by_metric.values())
    estimated_calls = 0
    health_call_groups = {
        "hr": ("health.heart_rate_day", "health.resting_hr"),
        "hrv": ("health.hrv_night",),
        "sleep": ("health.sleep", "health.respiration", "health.spo2"),
        "steps": ("health.steps", "health.intensity_minutes"),
        "stress": ("health.stress",),
        "bb": ("health.body_battery",),
    }
    for group in health_call_groups.values():
        estimated_calls += max((by_metric[metric_id]["garmin_needed"] if metric_id in by_metric else 0) for metric_id in group)
    estimated_calls += max(
        by_metric[metric_id]["garmin_needed"] if metric_id in by_metric else 0
        for metric_id in ("activity.aerobic_te", "activity.anaerobic_te", "activity.garmin_training_load")
    )
    missing_raw = sum(
        bucket["missing"]
        for metric_id, bucket in by_metric.items()
        if METRIC_REGISTRY[metric_id]["origin"] in {"MEASURED", "IMPORTED"}
    )
    missing_calculations = sum(
        bucket["missing"]
        for metric_id, bucket in by_metric.items()
        if METRIC_REGISTRY[metric_id]["origin"] == "DERIVED"
    )
    return {
        "read_only": True,
        "garmin_calls": 0,
        "registry_version": REGISTRY_VERSION,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "examined_activities": examined_activities,
        "examined_days": len(days),
        "missing_values": missing,
        "locally_repairable": local_recoverable,
        "garmin_needed": garmin_needed,
        "estimated_garmin_calls": estimated_calls,
        "estimate_is_exact": False,
        "recalculations_needed": missing_tss + (0 if all((day in load_days) for day in days) else 1),
        "unavailable_values": unavailable,
        "missing_raw": missing_raw,
        "missing_calculations": missing_calculations,
        "outdated_calculations": missing_tss,
        "coverage_pct": round(100.0 * available / expected, 1) if expected else None,
        "expected": expected,
        "available": available,
        "repairable": repairable,
        "metrics": coverage_rows,
        "params": params,
    }


def create_plan(db: Session, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    report = scan(db, params)
    report["plan"] = {
        "local_recovery": report["locally_repairable"] > 0 or True,
        "garmin_backfill": bool((params or {}).get("allow_garmin", True)) and report["garmin_needed"] > 0 and not (params or {}).get("local_only"),
        "recalculate": bool((params or {}).get("recalculate", True)),
        "garmin_calls_are_estimates": True,
    }
    return report
