"""Sammensatt datakvalitetsrapport. Gjenbruker Garmin-dekning og laster FIT bare ved behov."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any, Optional

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session, load_only

from ...database.models.activity import Activity, ActivityType
from ...database.models.records import RecordCandidate
from ...storage import DataStorage
from ...utils.activity_filters import is_indoor_type_key
from ..garmin_coverage_report import build_garmin_coverage_report
from ..records.record_query_service import effective_quality_status, override_map
from ..weather.weather_quality_service import weather_diagnostics
from .activity_quality_service import activity_day, build_activity_quality, is_running
from .analysis_readiness import build_analysis_readiness
from .elevation_quality import assess_elevation_series
from .gps_quality import assess_gps_series
from .health_quality import build_health_quality
from .heart_rate_quality import assess_heart_rate_series
from .quality_index_service import cache_get, cache_set, data_fingerprint
from .quality_rules import coverage_counts, quality_metric
from .sensor_quality import device_change_markers, summarize_devices


def _period_key(day: date, grain: str) -> str:
    if grain == "year":
        return f"{day.year}"
    if grain == "quarter":
        return f"{day.year}-Q{(day.month - 1) // 3 + 1}"
    return f"{day.year}-{day.month:02d}"


def build_overview(
    db: Session,
    *,
    use_cache: bool = True,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    activity_type: Optional[str] = None,
) -> dict[str, Any]:
    fingerprint = data_fingerprint(db)
    filtered = date_from is not None or date_to is not None or activity_type is not None
    if filtered:
        use_cache = False
    if use_cache:
        cached = cache_get("overview", fingerprint)
        if cached is not None:
            return cached
    if filtered:
        activity = build_activity_quality(db, date_from=date_from, date_to=date_to, activity_type=activity_type)
    else:
        activity = cache_get("activity", fingerprint)
        if activity is None:
            activity = cache_set("activity", fingerprint, build_activity_quality(db))
    health = cache_get("health", fingerprint)
    if health is None:
        health = cache_set("health", fingerprint, build_health_quality(db))
    garmin = cache_get("garmin", fingerprint)
    if garmin is None:
        garmin = cache_set("garmin", fingerprint, build_garmin_coverage_report(db))
    readiness = cache_get("readiness", fingerprint)
    if readiness is None:
        readiness = cache_set("readiness", fingerprint, build_analysis_readiness(db))
    deviations = list_deviations(db, limit=20, offset=0)
    payload = {
        "generated_locally": True,
        "garmin_calls": 0,
        "read_only": True,
        "algorithm_version": activity["metrics"][0]["algorithm_version"] if activity["metrics"] else None,
        "fingerprint": fingerprint,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "activity_count": activity["activity_count"],
        "running_count": activity["running_count"],
        "activity_days": activity["activity_days"],
        "first_activity": activity["first_activity"],
        "last_activity": activity["last_activity"],
        "running_distance_m": activity["running_distance_m"],
        "metrics": activity["metrics"],
        "load_sources": activity["load_sources"],
        "training_effect": activity["training_effect"],
        "health": {key: health[key] for key in ("sleep", "hrv", "body_battery", "stress", "sleep_detail", "hrv_detail", "stress_detail")},
        "garmin_coverage": {
            "daily": garmin.get("daily"),
            "activity": garmin.get("activity"),
            "training_effect": garmin.get("training_effect"),
            "garmin_calls": garmin.get("garmin_calls"),
        },
        "devices": activity["devices"],
        "performance": activity["performance_days"],
        "readiness_counts": readiness["counts"],
        "deviation_count": deviations["total"],
        "stale": False,
        "dimensions": ["availability", "completeness", "validity", "resolution", "consistency", "source_quality", "analysis_suitability"],
        "filters": {
            "date_from": date_from.isoformat() if date_from else None,
            "date_to": date_to.isoformat() if date_to else None,
            "activity_type": activity_type,
        },
    }
    if filtered:
        return payload
    return cache_set("overview", fingerprint, payload)


def build_matrix(
    db: Session,
    *,
    grain: str = "year",
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    activity_type: Optional[str] = None,
    value: str = "coverage",
) -> dict[str, Any]:
    fingerprint = data_fingerprint(db)
    cache_key = f"matrix:{grain}:{date_from}:{date_to}:{activity_type}:{value}"
    cached = cache_get(cache_key, fingerprint)
    if cached is not None:
        return cached
    if date_from is None and date_to is None and activity_type is None:
        activity = cache_get("activity", fingerprint)
        if activity is None:
            activity = cache_set("activity", fingerprint, build_activity_quality(db))
    else:
        activity = build_activity_quality(db, date_from=date_from, date_to=date_to, activity_type=activity_type)
    buckets: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    from .activity_quality_service import (
        classify_gps,
        classify_hr,
        classify_present,
        RUNNING_DYNAMICS_FIELDS,
    )
    from .quality_rules import AVAILABLE_VALID, MISSING_EXPECTED, NOT_APPLICABLE, SOURCE_NOT_EXPOSED
    from ..training_effect_values import parse_training_effect

    explicit_epoc_seen = activity["training_effect"]["explicit_epoc_count"] > 0
    for row in activity["rows"]:
        day = row["date"]
        if day is None:
            continue
        key = _period_key(day, grain)
        running = is_running(row["type_key"])
        act = row["activity"]
        buckets[key]["gps"].append(classify_gps(row))
        buckets[key]["heart_rate"].append(classify_hr(row))
        buckets[key]["fit_data"].append(AVAILABLE_VALID if row.get("has_series") else MISSING_EXPECTED)
        buckets[key]["cadence"].append(classify_present(act.average_running_cadence, expected=running))
        for field in RUNNING_DYNAMICS_FIELDS:
            buckets[key][field].append(classify_present(getattr(act, field), expected=running))
        buckets[key]["aerobic_te"].append(AVAILABLE_VALID if parse_training_effect(act.total_training_effect) is not None else MISSING_EXPECTED)
        buckets[key]["garmin_training_load"].append(
            AVAILABLE_VALID if act.garmin_training_load is not None else (
                MISSING_EXPECTED if activity["training_effect"]["garmin_training_load_count"] else SOURCE_NOT_EXPOSED
            )
        )
        buckets[key]["explicit_epoc"].append(
            AVAILABLE_VALID if act.epoc is not None else (MISSING_EXPECTED if explicit_epoc_seen else SOURCE_NOT_EXPOSED)
        )
        tss_value = act.training_stress_score if act.training_stress_score is not None else act.original_tss
        tss_seen = any(
            row["activity"].training_stress_score is not None or row["activity"].original_tss is not None
            for row in activity["rows"]
        )
        buckets[key]["tss"].append(
            AVAILABLE_VALID if tss_value is not None else (MISSING_EXPECTED if tss_seen else SOURCE_NOT_EXPOSED)
        )
        buckets[key]["temperature"].append(AVAILABLE_VALID if act.temperature is not None else MISSING_EXPECTED)

    periods = sorted(buckets)
    metric_ids = [
        "gps", "heart_rate", "fit_data", "cadence", "ground_contact_time", "stride_length",
        "vertical_oscillation", "vertical_ratio", "aerobic_te", "garmin_training_load",
        "explicit_epoc", "tss", "temperature",
    ]
    cells = []
    breaks = []
    previous = {}
    for period in periods:
        for metric_id in metric_ids:
            counts = coverage_counts(buckets[period][metric_id])
            cell_value = counts["coverage_pct"] if value == "coverage" else (
                counts["validity_pct"] if value == "validity" else counts["available_count"]
            )
            cells.append({
                "period": period,
                "metric_id": metric_id,
                "value": cell_value,
                **counts,
                "reason": "SOURCE_NOT_EXPOSED" if counts["eligible_count"] == 0 and counts["not_applicable_count"] else None,
            })
            prev = previous.get(metric_id)
            if prev is not None and counts["coverage_pct"] is not None and prev is not None:
                if abs(counts["coverage_pct"] - prev) >= 25:
                    breaks.append({"period": period, "metric_id": metric_id, "from": prev, "to": counts["coverage_pct"]})
            previous[metric_id] = counts["coverage_pct"]
    payload = {
        "grain": grain,
        "value": value,
        "periods": periods,
        "metrics": metric_ids,
        "cells": cells,
        "breaks": breaks,
        "garmin_calls": 0,
    }
    return cache_set(cache_key, fingerprint, payload)


def list_deviations(
    db: Session,
    *,
    limit: int = 50,
    offset: int = 0,
    severity: Optional[str] = None,
    action: Optional[str] = None,
) -> dict[str, Any]:
    fingerprint = data_fingerprint(db)
    cache_key = "deviations"
    cached = cache_get(cache_key, fingerprint)
    if cached is None:
        items = _compute_deviations(db)
        cached = cache_set(cache_key, fingerprint, items)
    filtered = cached
    if severity:
        filtered = [item for item in filtered if item["severity"] == severity]
    if action:
        filtered = [item for item in filtered if item["action"] == action]
    return {
        "total": len(filtered),
        "offset": offset,
        "limit": limit,
        "items": filtered[offset: offset + limit],
        "garmin_calls": 0,
    }


def _compute_deviations(db: Session) -> list[dict[str, Any]]:
    items = []
    from .activity_quality_service import series_activity_ids
    series_ids = series_activity_ids()
    from .activity_quality_service import ACTIVITY_LOAD_COLUMNS
    rows = (
        db.query(Activity, ActivityType.type_key)
        .options(load_only(*ACTIVITY_LOAD_COLUMNS))
        .outerjoin(ActivityType, Activity.activity_type_id == ActivityType.id)
        .all()
    )
    seen_ids = set()
    fingerprints = defaultdict(list)
    for activity, type_key in rows:
        day = activity_day(activity)
        type_key = type_key or "unknown"
        if activity.activity_id in seen_ids:
            items.append(_dev(day, activity, "activity", "Duplisert activity_id", "critical", "MANUAL_REVIEW"))
        seen_ids.add(activity.activity_id)
        if activity.duration is not None and activity.duration < 0:
            items.append(_dev(day, activity, "duration", "Negativ varighet", "critical", "MANUAL_REVIEW"))
        if activity.start_time and activity.end_time and activity.end_time < activity.start_time:
            items.append(_dev(day, activity, "time", "Sluttid før starttid", "critical", "MANUAL_REVIEW"))
        if day and day > date.today():
            items.append(_dev(day, activity, "date", "Aktivitet i fremtiden", "major", "MANUAL_REVIEW"))
        if is_running(type_key) and activity.average_heart_rate is None:
            items.append(_dev(day, activity, "heart_rate", "Mangler gjennomsnittspuls", "major", "LOCAL_RECOVERY", ["hr_at_speed"]))
        if is_running(type_key) and not is_indoor_type_key(type_key) and str(activity.activity_id) not in series_ids and not activity.has_detailed_data:
            items.append(_dev(day, activity, "fit_data", "Mangler detaljert serie", "major", "LOCAL_RECOVERY", ["records", "route_recognition"]))
        if activity.epoc is None and activity.garmin_training_load is not None:
            items.append(_dev(day, activity, "epoc", "Garmin Training Load uten eksplisitt EPOC", "info", "SOURCE_LIMITATION"))
        key = (
            day.isoformat() if day else "",
            type_key,
            round(float(activity.distance or 0), 0),
            round(float(activity.duration or 0), 0),
        )
        fingerprints[key].append(activity)
    for group in fingerprints.values():
        if len(group) > 1:
            for activity in group:
                items.append(_dev(activity_day(activity), activity, "duplicate", "Mulig duplikat eller overlapp", "review", "MANUAL_REVIEW", ["volume", "records"]))
    overrides = override_map(db)
    reviews = (
        db.query(RecordCandidate)
        .filter(RecordCandidate.record_definition_id.in_(["dist_600", "dist_1000", "dist_5000", "dist_10000", "dist_21097.5"]))
        .all()
    )
    for row in reviews:
        status = effective_quality_status(row, overrides)
        if status == "REVIEW_REQUIRED":
            items.append({
                "date": row.activity_date.isoformat(),
                "activity_id": row.activity_id,
                "activity_name": None,
                "dataset": "records",
                "issue": f"Usikker rekordkandidat {row.record_definition_id}",
                "severity": "review",
                "analyses": ["records"],
                "action": "MANUAL_REVIEW",
            })
    severity_rank = {"critical": 0, "major": 1, "review": 2, "minor": 3, "info": 4}
    items.sort(key=lambda item: (severity_rank.get(item["severity"], 9), item.get("date") or ""))
    return items


def _dev(day, activity, dataset, issue, severity, action, analyses=None) -> dict[str, Any]:
    return {
        "date": day.isoformat() if day else None,
        "activity_id": activity.activity_id,
        "activity_name": activity.activity_name,
        "dataset": dataset,
        "issue": issue,
        "severity": severity,
        "analyses": analyses or [],
        "action": action,
    }


def assess_activity_series(db: Session, storage: DataStorage, activity_id: str) -> dict[str, Any]:
    activity = db.get(Activity, activity_id)
    if activity is None:
        return {"error": "not_found"}
    type_key = activity.activity_type.type_key if activity.activity_type is not None else "unknown"
    frame = None
    try:
        frame = storage.get_activity_details(int(activity_id))
    except (TypeError, ValueError):
        frame = None
    if frame is None or frame.empty:
        return {
            "activity_id": activity_id,
            "series_available": False,
            "garmin_calls": 0,
            "read_only": True,
        }
    timestamps = pd.to_datetime(frame["timestamp"], errors="coerce") if "timestamp" in frame.columns else None
    if timestamps is not None and timestamps.notna().any():
        t0 = timestamps.dropna().iloc[0]
        elapsed = (timestamps - t0).dt.total_seconds().to_numpy(dtype=float)
    else:
        elapsed = np.arange(len(frame), dtype=float)
    hr = frame["heart_rate"].to_numpy(dtype=float) if "heart_rate" in frame.columns else np.full(len(frame), np.nan)
    cadence = frame["cadence"].to_numpy(dtype=float) if "cadence" in frame.columns else None
    speed = frame["speed"].to_numpy(dtype=float) if "speed" in frame.columns else None
    lat = frame["latitude"].to_numpy(dtype=float) if "latitude" in frame.columns else np.full(len(frame), np.nan)
    lon = frame["longitude"].to_numpy(dtype=float) if "longitude" in frame.columns else np.full(len(frame), np.nan)
    alt = frame["altitude"].to_numpy(dtype=float) if "altitude" in frame.columns else np.array([])
    return {
        "activity_id": activity_id,
        "series_available": True,
        "read_only": True,
        "garmin_calls": 0,
        "heart_rate": assess_heart_rate_series(elapsed, hr, cadence=cadence, speed=speed),
        "gps": assess_gps_series(elapsed, lat, lon, recorded_distance_m=activity.distance, treadmill=is_indoor_type_key(type_key)),
        "elevation": assess_elevation_series(alt, recorded_ascent_m=activity.total_ascent),
        "original_measurements_preserved": True,
    }


def build_full_report(
    db: Session,
    storage: Optional[DataStorage] = None,
    *,
    include_series: bool = False,
    include_record_audit: bool = False,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    activity_type: Optional[str] = None,
) -> dict[str, Any]:
    overview = build_overview(
        db,
        use_cache=False,
        date_from=date_from,
        date_to=date_to,
        activity_type=activity_type,
    )
    matrix = build_matrix(
        db,
        grain="year",
        date_from=date_from,
        date_to=date_to,
        activity_type=activity_type,
    )
    readiness = build_analysis_readiness(db)
    health = build_health_quality(db)
    weather = weather_diagnostics(db)
    sensors = {
        "devices": overview["devices"],
        "changes": device_change_markers(overview["devices"]),
        "note": "Sensortilhørighet er dokumentert bare når device_name finnes på aktiviteten.",
    }
    series = []
    failures = []
    if include_series and storage is not None:
        activity_ids = [row["activity"].activity_id for row in build_activity_quality(
            db,
            date_from=date_from,
            date_to=date_to,
            activity_type=activity_type,
        )["rows"]]
        for index, activity_id in enumerate(activity_ids, start=1):
            try:
                series.append(assess_activity_series(db, storage, activity_id))
            except Exception as exc:  # noqa: BLE001
                failures.append({"activity_id": activity_id, "error": str(exc)})
            if index % 50 == 0:
                print(f"kvalitet {index}/{len(activity_ids)}")
    records = None
    if include_record_audit:
        records = record_audit(db)
    return {
        "overview": overview,
        "matrix": matrix,
        "readiness": readiness,
        "health": health,
        "weather": weather,
        "sensors": sensors,
        "series_failures": failures,
        "series_assessed": len(series),
        "cadence_lock_possible": sum(
            1 for item in series
            if (item.get("heart_rate") or {}).get("cadence_lock", {}).get("status") in {"POSSIBLE", "PROBABLE"}
        ),
        "gps_issues": sum(1 for item in series if (item.get("gps") or {}).get("reason_codes")),
        "records": records,
        "garmin_calls": 0,
        "read_only": True,
    }


def record_audit(db: Session) -> dict[str, Any]:
    overrides = override_map(db)
    result = {}
    for definition_id in ("dist_600", "dist_1000", "dist_3000", "dist_5000", "dist_10000", "dist_21097.5"):
        rows = (
            db.query(RecordCandidate)
            .filter(RecordCandidate.record_definition_id == definition_id, RecordCandidate.metric_value.isnot(None))
            .all()
        )
        ranked = sorted(rows, key=lambda row: row.metric_value)[:10]
        result[definition_id] = [
            {
                "activity_id": row.activity_id,
                "date": row.activity_date.isoformat(),
                "elapsed_seconds": row.elapsed_seconds,
                "quality_status": row.quality_status,
                "effective_quality_status": effective_quality_status(row, overrides),
                "quality_flags": row.quality_flags,
                "average_hr": row.average_hr,
            }
            for row in ranked
            if effective_quality_status(row, overrides) != "REJECTED"
        ]
    return result
