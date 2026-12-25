"""Aktivitetsdekning med relevante nevnere. Laster ikke FIT i lett modus."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any, Optional

from pathlib import Path

from sqlalchemy.orm import Session, load_only

from ...config import settings
from ...database.models.activity import Activity, ActivityRouteFingerprint, ActivityType, GarminPerformanceMetric
from ...utils.activity_filters import RUNNING_TYPE_KEYS, TREADMILL_TYPE_KEYS, is_indoor_type_key
from ..temperature_quality import assess_temperature
from ..training_effect_backfill import build_training_effect_coverage
from ..training_effect_values import parse_training_effect
from .quality_rules import (
    AVAILABLE_INVALID,
    AVAILABLE_PARTIAL,
    AVAILABLE_VALID,
    MISSING_EXPECTED,
    NOT_APPLICABLE,
    SOURCE_NOT_EXPOSED,
    present_number,
    quality_metric,
    valid_range,
)
from .sensor_quality import summarize_devices

RUNNING_DYNAMICS_FIELDS = (
    "ground_contact_time",
    "stride_length",
    "vertical_oscillation",
    "vertical_ratio",
)


def activity_day(activity: Activity) -> Optional[date]:
    if activity.local_start_date:
        return activity.local_start_date
    if activity.start_time:
        return activity.start_time.date()
    return None


ACTIVITY_LOAD_COLUMNS = (
    Activity.activity_id,
    Activity.activity_name,
    Activity.start_time,
    Activity.local_start_date,
    Activity.end_time,
    Activity.duration,
    Activity.distance,
    Activity.average_speed,
    Activity.average_heart_rate,
    Activity.average_running_cadence,
    Activity.ground_contact_time,
    Activity.stride_length,
    Activity.vertical_oscillation,
    Activity.vertical_ratio,
    Activity.total_ascent,
    Activity.average_power,
    Activity.training_stress_score,
    Activity.legacy_training_stress_score,
    Activity.original_tss,
    Activity.intensity_factor,
    Activity.total_training_effect,
    Activity.total_anaerobic_training_effect,
    Activity.legacy_epoc,
    Activity.epoc,
    Activity.garmin_training_load,
    Activity.temperature,
    Activity.weather_condition,
    Activity.weather_source,
    Activity.lactate_threshold_heart_rate,
    Activity.training_readiness_score,
    Activity.hr_drift_pct,
    Activity.device_name,
    Activity.has_detailed_data,
    Activity.activity_type_id,
)


_SERIES_IDS: tuple[float, set[str]] | None = None


def series_activity_ids() -> set[str]:
    global _SERIES_IDS
    path = Path(settings.DATA_DIR) / "activity_details.parquet"
    if not path.exists():
        return set()
    mtime = path.stat().st_mtime
    if _SERIES_IDS is not None and _SERIES_IDS[0] == mtime:
        return _SERIES_IDS[1]
    try:
        import polars as pl
        ids = pl.scan_parquet(path).select("activity_id").unique().collect()["activity_id"]
        found = {str(int(value)) if str(value).replace(".", "", 1).isdigit() else str(value) for value in ids if value is not None}
    except Exception:
        found = set()
    _SERIES_IDS = (mtime, found)
    return found


def load_activity_rows(db: Session) -> list[dict[str, Any]]:
    series_ids = series_activity_ids()
    rows = (
        db.query(Activity, ActivityType.type_key, ActivityRouteFingerprint.gps_point_count, ActivityRouteFingerprint.gps_coverage)
        .options(load_only(*ACTIVITY_LOAD_COLUMNS))
        .outerjoin(ActivityType, Activity.activity_type_id == ActivityType.id)
        .outerjoin(ActivityRouteFingerprint, ActivityRouteFingerprint.activity_id == Activity.activity_id)
        .all()
    )
    result = []
    for activity, type_key, gps_points, gps_coverage in rows:
        result.append({
            "activity": activity,
            "type_key": type_key or "unknown",
            "date": activity_day(activity),
            "gps_point_count": gps_points,
            "gps_coverage": gps_coverage,
            "has_series": str(activity.activity_id) in series_ids or bool(activity.has_detailed_data),
        })
    return result


def is_running(type_key: str) -> bool:
    return type_key in RUNNING_TYPE_KEYS or type_key in TREADMILL_TYPE_KEYS


def classify_gps(row: dict[str, Any]) -> str:
    if is_indoor_type_key(row["type_key"]):
        return NOT_APPLICABLE
    activity = row["activity"]
    points = row.get("gps_point_count")
    if points is not None:
        if points >= 8:
            return AVAILABLE_VALID
        if points > 0:
            return AVAILABLE_PARTIAL
        return MISSING_EXPECTED
    if row.get("has_series") or activity.has_detailed_data:
        return AVAILABLE_PARTIAL
    return MISSING_EXPECTED


def classify_hr(row: dict[str, Any]) -> str:
    if not is_running(row["type_key"]) and row["activity"].average_heart_rate is None:
        return NOT_APPLICABLE
    value = row["activity"].average_heart_rate
    if value is None:
        return MISSING_EXPECTED
    if valid_range(value, 40, 230):
        return AVAILABLE_VALID
    return AVAILABLE_INVALID


def classify_present(value: Any, *, expected: bool, valid: Optional[bool] = None) -> str:
    if not expected:
        return NOT_APPLICABLE
    if value is None:
        return MISSING_EXPECTED
    if valid is False:
        return AVAILABLE_INVALID
    return AVAILABLE_VALID


def _in_period(day: Optional[date], start: Optional[date], end: Optional[date]) -> bool:
    if day is None:
        return False
    if start and day < start:
        return False
    if end and day > end:
        return False
    return True


def build_activity_quality(
    db: Session,
    *,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    activity_type: Optional[str] = None,
) -> dict[str, Any]:
    rows = [
        row for row in load_activity_rows(db)
        if _in_period(row["date"], date_from, date_to)
        and (activity_type is None or row["type_key"] == activity_type)
    ]
    te = build_training_effect_coverage(db)
    explicit_epoc_seen = te["explicit_epoc_count"] > 0
    training_load_seen = te["garmin_training_load_count"] > 0
    tss_seen = any(
        row["activity"].training_stress_score is not None or row["activity"].original_tss is not None
        for row in rows
    )
    statuses: dict[str, list[str]] = defaultdict(list)
    devices = []
    running_count = 0
    running_distance = 0.0
    first = None
    last = None
    days = set()
    load_spans: dict[str, dict[str, Any]] = {
        key: {"first": None, "last": None, "eligible": 0, "valid": 0, "unknown": 0, "zeros": 0}
        for key in (
            "total_training_effect",
            "total_anaerobic_training_effect",
            "garmin_training_load",
            "epoc",
            "legacy_epoc",
            "training_stress_score",
        "legacy_training_stress_score",
        "original_tss",
        )
    }

    for row in rows:
        activity = row["activity"]
        day = row["date"]
        type_key = row["type_key"]
        if day:
            first = day if first is None else min(first, day)
            last = day if last is None else max(last, day)
            days.add(day)
        running = is_running(type_key)
        if running:
            running_count += 1
            running_distance += float(activity.distance or 0)
        statuses["activity_summary"].append(AVAILABLE_VALID if day and activity.duration is not None else MISSING_EXPECTED)
        statuses["fit_data"].append(
            AVAILABLE_VALID if row.get("has_series") else (NOT_APPLICABLE if is_indoor_type_key(type_key) and not running else MISSING_EXPECTED)
        )
        statuses["detailed_series"].append(AVAILABLE_VALID if row.get("has_series") else MISSING_EXPECTED)
        statuses["gps"].append(classify_gps(row))
        statuses["speed"].append(classify_present(activity.average_speed, expected=True, valid=activity.average_speed is None or activity.average_speed >= 0))
        statuses["heart_rate"].append(classify_hr(row))
        statuses["cadence"].append(classify_present(activity.average_running_cadence, expected=running))
        statuses["elevation"].append(classify_present(activity.total_ascent, expected=not is_indoor_type_key(type_key)))
        temp = assess_temperature(
            activity_temperature=activity.temperature,
            weather_condition=activity.weather_condition,
            weather_source=activity.weather_source,
        )
        if activity.temperature is None:
            statuses["temperature"].append(MISSING_EXPECTED)
        elif temp.get("temperature_source") in {None, "missing"} and activity.weather_source is None:
            statuses["temperature"].append(AVAILABLE_PARTIAL)
        else:
            statuses["temperature"].append(AVAILABLE_VALID)
        statuses["running_power"].append(classify_present(activity.average_power, expected=running))
        for field in RUNNING_DYNAMICS_FIELDS:
            statuses[field].append(classify_present(getattr(activity, field), expected=running))
        statuses["ground_contact_balance"].append(NOT_APPLICABLE if not running else SOURCE_NOT_EXPOSED)

        aerobic = parse_training_effect(activity.total_training_effect)
        anaerobic = parse_training_effect(activity.total_anaerobic_training_effect)
        statuses["aerobic_te"].append(AVAILABLE_VALID if aerobic is not None else (AVAILABLE_INVALID if activity.total_training_effect is not None else MISSING_EXPECTED))
        statuses["anaerobic_te"].append(AVAILABLE_VALID if anaerobic is not None else (AVAILABLE_INVALID if activity.total_anaerobic_training_effect is not None else MISSING_EXPECTED))
        if training_load_seen:
            statuses["garmin_training_load"].append(AVAILABLE_VALID if present_number(activity.garmin_training_load) else MISSING_EXPECTED)
        else:
            statuses["garmin_training_load"].append(SOURCE_NOT_EXPOSED if activity.garmin_training_load is None else AVAILABLE_VALID)
        if explicit_epoc_seen:
            statuses["explicit_epoc"].append(AVAILABLE_VALID if present_number(activity.epoc) else MISSING_EXPECTED)
        else:
            statuses["explicit_epoc"].append(SOURCE_NOT_EXPOSED if activity.epoc is None else AVAILABLE_VALID)
        statuses["legacy_epoc"].append(AVAILABLE_VALID if present_number(activity.legacy_epoc) else MISSING_EXPECTED)
        tss_value = activity.training_stress_score if activity.training_stress_score is not None else activity.original_tss
        if tss_seen:
            statuses["tss"].append(AVAILABLE_VALID if present_number(tss_value) else MISSING_EXPECTED)
        else:
            statuses["tss"].append(SOURCE_NOT_EXPOSED if tss_value is None else AVAILABLE_VALID)
        statuses["legacy_tss"].append(AVAILABLE_VALID if present_number(activity.legacy_training_stress_score) else MISSING_EXPECTED)
        statuses["intensity_factor"].append(classify_present(activity.intensity_factor, expected=True) if activity.intensity_factor is not None or tss_seen else SOURCE_NOT_EXPOSED)

        for field, key in (
            ("total_training_effect", "total_training_effect"),
            ("total_anaerobic_training_effect", "total_anaerobic_training_effect"),
            ("garmin_training_load", "garmin_training_load"),
            ("epoc", "epoc"),
            ("legacy_epoc", "legacy_epoc"),
            ("training_stress_score", "training_stress_score"),
            ("legacy_training_stress_score", "legacy_training_stress_score"),
            ("original_tss", "original_tss"),
        ):
            value = getattr(activity, field)
            bucket = load_spans[key]
            bucket["eligible"] += 1
            if value is None:
                continue
            bucket["valid"] += 1
            if field in {"total_training_effect", "total_anaerobic_training_effect"} and float(value) == 0:
                bucket["zeros"] += 1
            if day:
                bucket["first"] = day if bucket["first"] is None else min(bucket["first"], day)
                bucket["last"] = day if bucket["last"] is None else max(bucket["last"], day)
            if field == "legacy_epoc":
                bucket["unknown"] += 1

        devices.append({
            "device_name": activity.device_name,
            "date": day.isoformat() if day else None,
            "average_heart_rate": activity.average_heart_rate,
            "ground_contact_time": activity.ground_contact_time,
            "average_power": activity.average_power,
        })

    metrics = []
    labels = {
        "activity_summary": ("Aktivitetssammendrag", "activities"),
        "fit_data": ("FIT-data", "activities"),
        "detailed_series": ("Detaljerte tidsserier", "activities"),
        "gps": ("GPS", "activities"),
        "speed": ("Hastighet", "activities"),
        "heart_rate": ("Puls", "activities"),
        "cadence": ("Kadens", "activities"),
        "elevation": ("Høyde", "activities"),
        "temperature": ("Temperatur", "activities"),
        "running_power": ("Løpseffekt", "activities"),
        "ground_contact_time": ("Bakkekontakttid", "activities"),
        "stride_length": ("Steglengde", "activities"),
        "vertical_oscillation": ("Vertikal oscillasjon", "activities"),
        "vertical_ratio": ("Vertikalt forhold", "activities"),
        "ground_contact_balance": ("Bakkekontaktbalanse", "activities"),
        "aerobic_te": ("Aerob Training Effect", "load"),
        "anaerobic_te": ("Anaerob Training Effect", "load"),
        "garmin_training_load": ("Garmin Training Load", "load"),
        "explicit_epoc": ("Eksplisitt EPOC", "load"),
        "legacy_epoc": ("Legacy EPOC", "load"),
        "tss": ("TSS", "load"),
        "legacy_tss": ("Legacy TSS med ukjent eller eldre kilde", "load"),
        "intensity_factor": ("Intensitetsfaktor", "load"),
    }
    for metric_id, values in statuses.items():
        label, dataset = labels.get(metric_id, (metric_id, "activities"))
        action = None
        reasons = []
        if metric_id == "explicit_epoc" and not explicit_epoc_seen:
            action = "SOURCE_LIMITATION"
            reasons = ["SOURCE_NOT_EXPOSED"]
        if metric_id == "garmin_training_load" and not training_load_seen:
            action = "SOURCE_LIMITATION"
            reasons = ["SOURCE_NOT_EXPOSED"]
        if metric_id in {"tss", "intensity_factor"} and not tss_seen:
            action = "SOURCE_LIMITATION"
            reasons = ["SOURCE_NOT_EXPOSED"]
        if metric_id == "ground_contact_balance":
            action = "SOURCE_LIMITATION"
            reasons = ["FIELD_NOT_STORED"]
        metrics.append(quality_metric(
            metric_id=metric_id,
            dataset=dataset,
            source="local_database",
            statuses=values,
            period_start=first,
            period_end=last,
            reason_codes=reasons,
            recommended_action=action,
        ) | {"label": label})

    performance = db.query(GarminPerformanceMetric).all()
    return {
        "activity_count": len(rows),
        "running_count": running_count,
        "activity_days": len(days),
        "first_activity": first.isoformat() if first else None,
        "last_activity": last.isoformat() if last else None,
        "running_distance_m": running_distance,
        "metrics": metrics,
        "load_sources": {
            key: {
                **{inner: (value.isoformat() if hasattr(value, "isoformat") else value) for inner, value in bucket.items()},
            }
            for key, bucket in load_spans.items()
        },
        "training_effect": te,
        "devices": summarize_devices(devices),
        "performance_days": {
            "vo2_max": sum(1 for row in performance if row.vo2_max is not None),
            "training_status": sum(1 for row in performance if row.training_status is not None),
            "endurance_score": sum(1 for row in performance if row.endurance_score is not None),
            "hill_score": sum(1 for row in performance if row.hill_score is not None),
            "lactate_threshold_activity": sum(1 for row in rows if row["activity"].lactate_threshold_heart_rate is not None),
            "training_readiness": sum(1 for row in rows if row["activity"].training_readiness_score is not None),
        },
        "rows": rows,
    }
