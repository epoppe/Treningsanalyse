"""Dekning og observasjonsgrunnlag for temperatur- og terrengjustering.

Teller aktiviteter, ikke FIT-punkter. Originale målinger leses og skrives ikke.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ...config import settings
from ...database.models.activity import Activity, ActivityType
from ...database.models.segment import Segment
from ...database.models.steady_running_segment import SteadyRunningSegmentRecord
from ..temperature_quality import assess_temperature

RUNNING_TYPES = ("running", "treadmill_running", "trail_running", "street_running")
_FIT_CACHE: dict[str, Any] = {"key": None, "payload": None}
_COVERAGE_CACHE: dict[str, Any] = {"key": None, "payload": None}


def _band(value: float, edges: tuple[float, ...]) -> str:
    for edge in edges:
        if value < edge:
            return f"<{edge:g}"
    return f">={edges[-1]:g}"


def _counts(values: list[float], edges: tuple[float, ...]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = _band(value, edges)
        counts[key] = counts.get(key, 0) + 1
    return counts


def _parquet_path() -> Path:
    return Path(settings.DATA_DIR) / "activity_details.parquet"


def fit_coverage(running_ids: set[str], speeds: dict[str, Optional[float]]) -> dict[str, Any]:
    path = _parquet_path()
    if not path.exists():
        return {
            "available": False,
            "with_fit": 0,
            "with_gps": 0,
            "with_heart_rate": 0,
            "with_speed": 0,
            "with_altitude": 0,
            "with_fit_temperature": 0,
            "activities_with_local_grade": 0,
            "grade_bands": {},
            "grade_speed_activities": {},
            "observation_unit": "activity",
        }
    cache_key = f"{path}:{path.stat().st_mtime_ns}:{len(running_ids)}"
    if _FIT_CACHE["key"] == cache_key:
        return _FIT_CACHE["payload"]

    import pandas as pd

    details = pd.read_parquet(
        path,
        columns=["activity_id", "latitude", "speed", "heart_rate", "temperature", "altitude", "distance"],
    )
    details["activity_id"] = details["activity_id"].astype(str)
    fit = details[details.activity_id.isin(running_ids)]
    grouped = fit.groupby("activity_id").agg(
        gps=("latitude", lambda series: bool(series.notna().any())),
        hr=("heart_rate", lambda series: bool(series.notna().any() and (series.fillna(0) > 0).any())),
        speed=("speed", lambda series: bool(series.notna().any())),
        altitude=("altitude", lambda series: bool(series.notna().any())),
        temperature=("temperature", lambda series: bool(series.notna().any())),
    )
    grade_bands: dict[str, int] = {}
    grade_speed: dict[str, int] = {}
    activities_with_grade = 0
    window_m = 100.0
    altitude_rows = fit.dropna(subset=["distance", "altitude"]).sort_values(["activity_id", "distance"])
    for activity_id, group in altitude_rows.groupby("activity_id", sort=False):
        distance = group["distance"].to_numpy(dtype=float)
        altitude = group["altitude"].to_numpy(dtype=float)
        if len(distance) < 5:
            continue
        grades: list[float] = []
        start = 0
        for index in range(len(distance)):
            while start < index and distance[index] - distance[start] > window_m:
                start += 1
            span = distance[index] - distance[start]
            if span < window_m * 0.8:
                continue
            grade = 100.0 * (altitude[index] - altitude[start]) / span
            if abs(grade) > 25:
                continue
            grades.append(grade)
        if not grades:
            continue
        activities_with_grade += 1
        median_grade = float(pd.Series(grades).median())
        band = _band(median_grade, (-6, -3, -1, 1, 3, 6))
        grade_bands[band] = grade_bands.get(band, 0) + 1
        speed = speeds.get(str(activity_id))
        if speed:
            speed_band = _band(float(speed) * 3.6, (9, 10, 11, 12, 13))
            key = f"{band}|{speed_band}"
            grade_speed[key] = grade_speed.get(key, 0) + 1

    fit_temp = fit.groupby("activity_id")["temperature"].median()
    payload = {
        "available": True,
        "with_fit": int(fit.activity_id.nunique()),
        "with_gps": int(grouped.gps.sum()) if len(grouped) else 0,
        "with_heart_rate": int(grouped.hr.sum()) if len(grouped) else 0,
        "with_speed": int(grouped.speed.sum()) if len(grouped) else 0,
        "with_altitude": int(grouped.altitude.sum()) if len(grouped) else 0,
        "with_fit_temperature": int(grouped.temperature.sum()) if len(grouped) else 0,
        "activities_with_local_grade": activities_with_grade,
        "grade_window_m": window_m,
        "grade_bands": grade_bands,
        "grade_speed_activities": grade_speed,
        "fit_temperature_by_activity": {str(key): (None if pd.isna(value) else float(value)) for key, value in fit_temp.items()},
        "observation_unit": "activity",
        "barometric_altitude": "FIT-høyde brukes som registrert høydeprofil. Egen barometrisk kilde er ikke skilt ut.",
    }
    _FIT_CACHE["key"] = cache_key
    _FIT_CACHE["payload"] = payload
    return payload


def coverage_report(db: Session, include_fit: bool = True) -> dict[str, Any]:
    cache_key = f"{include_fit}:{db.bind.url if db.bind is not None else 'db'}"
    if _COVERAGE_CACHE["key"] == cache_key and _COVERAGE_CACHE["payload"] is not None:
        return dict(_COVERAGE_CACHE["payload"])
    rows = (
        db.query(
            Activity.activity_id,
            Activity.temperature,
            Activity.humidity,
            Activity.wind_speed,
            Activity.wind_direction,
            Activity.weather_source,
            Activity.weather_condition,
            Activity.average_heart_rate,
            Activity.average_speed,
            Activity.distance,
            Activity.total_ascent,
            Activity.local_start_date,
            Activity.start_time,
            Activity.device_name,
            ActivityType.type_key,
        )
        .join(ActivityType, Activity.activity_type_id == ActivityType.id)
        .filter(ActivityType.type_key.in_(RUNNING_TYPES))
        .all()
    )
    days = {row.local_start_date or (row.start_time.date() if row.start_time else None) for row in rows}
    days.discard(None)
    temperatures = [row.temperature for row in rows if row.temperature is not None]
    speeds = [row.average_speed * 3.6 for row in rows if row.average_speed]
    matrix: dict[str, int] = {}
    sources: dict[str, int] = {}
    devices: dict[str, int] = {}
    for row in rows:
        assessed = assess_temperature(
            activity_temperature=row.temperature,
            weather_condition=row.weather_condition,
            weather_source=row.weather_source,
        )
        source = assessed["activity_temperature_source"]
        sources[source] = sources.get(source, 0) + 1
        device = row.device_name or "ukjent"
        devices[device] = devices.get(device, 0) + 1
        if row.temperature is None or not row.average_speed:
            continue
        temp_band = _band(row.temperature, (0, 5, 10, 15, 20, 25))
        speed_band = _band(row.average_speed * 3.6, (10, 11, 12, 13, 14))
        key = f"{temp_band}|{speed_band}"
        matrix[key] = matrix.get(key, 0) + 1
    by_year: dict[str, dict[str, int]] = {}
    by_type: dict[str, int] = {}
    for row in rows:
        year = str(row.local_start_date or row.start_time or "ukjent")[:4]
        bucket = by_year.setdefault(year, {"activities": 0, "temperature": 0, "heart_rate": 0})
        bucket["activities"] += 1
        bucket["temperature"] += int(row.temperature is not None)
        bucket["heart_rate"] += int(row.average_heart_rate is not None)
        type_key = row.type_key or "ukjent"
        by_type[type_key] = by_type.get(type_key, 0) + 1
    running_ids = {str(row.activity_id) for row in rows}
    speed_map = {str(row.activity_id): row.average_speed for row in rows}
    fit = fit_coverage(running_ids, speed_map) if include_fit else {
        "available": False,
        "deferred": True,
        "observation_unit": "activity",
    }
    paired = []
    fit_temps = fit.get("fit_temperature_by_activity") or {}
    for row in rows:
        fit_temp = fit_temps.get(str(row.activity_id))
        if row.temperature is None or fit_temp is None:
            continue
        paired.append(abs(float(row.temperature) - float(fit_temp)))
    paired_summary = None
    if paired:
        ordered = sorted(paired)
        paired_summary = {
            "paired_activities": len(paired),
            "median_abs_difference_c": ordered[len(ordered) // 2],
            "share_at_least_3c": sum(value >= 3 for value in paired) / len(paired),
            "share_at_least_6c": sum(value >= 6 for value in paired) / len(paired),
        }
    steady = db.query(func.count(SteadyRunningSegmentRecord.id)).scalar() or 0
    segments = db.query(func.count(Segment.segment_id)).scalar() or 0
    humidity_pairs = [(row.temperature, row.humidity) for row in rows if row.temperature is not None and row.humidity is not None]
    humidity_corr = None
    if len(humidity_pairs) >= 8:
        temps = [pair[0] for pair in humidity_pairs]
        hums = [pair[1] for pair in humidity_pairs]
        mean_t = sum(temps) / len(temps)
        mean_h = sum(hums) / len(hums)
        cov = sum((t - mean_t) * (h - mean_h) for t, h in humidity_pairs)
        var_t = sum((t - mean_t) ** 2 for t in temps)
        var_h = sum((h - mean_h) ** 2 for h in hums)
        if var_t > 0 and var_h > 0:
            humidity_corr = cov / (var_t * var_h) ** 0.5
    public_fit = {key: value for key, value in fit.items() if key != "fit_temperature_by_activity"}
    payload = {
        "running_activities": len(rows),
        "with_heart_rate": sum(row.average_heart_rate is not None for row in rows),
        "with_speed": sum(row.average_speed is not None for row in rows),
        "with_distance": sum(row.distance is not None for row in rows),
        "with_elevation_summary": sum(row.total_ascent is not None for row in rows),
        "with_temperature": len(temperatures),
        "with_humidity": sum(row.humidity is not None for row in rows),
        "with_wind": sum(row.wind_speed is not None for row in rows),
        "with_wind_direction": sum(row.wind_direction is not None for row in rows),
        "with_documented_weather_source": sum(bool(row.weather_source) for row in rows),
        "with_external_weather_temperature": sources.get("EXTERNAL_WEATHER", 0),
        "with_activity_reported_temperature": sources.get("ACTIVITY_REPORTED", 0),
        "activity_days": len(days),
        "steady_segments": int(steady),
        "geographic_segments": int(segments),
        "temperature_sources": sources,
        "temperature_bands": _counts(temperatures, (-5, 0, 5, 10, 15, 20, 25)),
        "speed_bands_kmh": _counts(speeds, (9, 10, 11, 12, 13, 14, 15)),
        "temperature_speed_activities": matrix,
        "by_year": by_year,
        "by_type": by_type,
        "device_names": devices,
        "fit": public_fit,
        "paired_activity_and_fit_temperature": paired_summary,
        "humidity_temperature_correlation": humidity_corr,
        "observation_unit": "activity",
        "grade_speed_note": "Stigning x hastighet telles per aktivitet med lokal medianstigning over 100 m, ikke per FIT-punkt.",
    }
    _COVERAGE_CACHE["key"] = cache_key
    _COVERAGE_CACHE["payload"] = payload
    return payload


def clear_fit_cache() -> None:
    _FIT_CACHE["key"] = None
    _FIT_CACHE["payload"] = None
    _COVERAGE_CACHE["key"] = None
    _COVERAGE_CACHE["payload"] = None
