"""Beregn rekordkandidater for én aktivitet."""

from __future__ import annotations

import hashlib
from typing import Any, Optional

import numpy as np
import pandas as pd

from .record_definitions import (
    CLOSING_DISTANCES_M,
    CLOSING_MIN_ACTIVITY_M,
    DURABILITY_SPECS,
    HR_CAP_DISTANCES_M,
    HR_CAPS,
    LOW_HR_DISTANCE_M,
    LOW_HR_SPEEDS_KMH,
    STANDARD_DISTANCES_M,
    STANDARD_DURATIONS_S,
    definition_map,
)
from .record_math import (
    best_distance_effort,
    best_duration_effort,
    best_hr_caps_for_distance,
    closing_effort,
    effort_after_distance,
    effort_after_duration,
    lowest_hr_at_speed,
    prepare_series,
    split_stats,
)
from .record_quality import assess_candidate

PRIOR_PAUSE_LIMIT_S = 120.0
CONTINUOUS_WINDOW_PAUSE_LIMIT_S = 20.0


HASH_COLUMNS = (
    "timestamp",
    "distance",
    "heart_rate",
    "speed",
    "altitude",
    "latitude",
    "longitude",
    "power",
    "cadence",
    "paused",
    "pause",
)


def _norm_number(value: Any) -> str:
    if value is None:
        return "null"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "null"
    if not np.isfinite(number):
        return "null"
    return f"{number:.6f}"


def _norm_timestamp(value: Any) -> str:
    parsed = pd.to_datetime(value, errors="coerce", utc=True)
    if pd.isna(parsed):
        return "null"
    return str(int(parsed.value))


def source_hash(
    frame: Optional[pd.DataFrame],
    activity_distance: Optional[float],
    *,
    activity_type: str = "",
    start_time: Any = None,
    elapsed_duration: Optional[float] = None,
    duration: Optional[float] = None,
    temperature: Optional[float] = None,
    distance_source: str = "",
    source_version: str = "",
    sensor_metadata: str = "",
) -> str:
    """Deterministisk innholdsbasert fingerprint av relevante inngangsdata."""
    from . import SOURCE_HASH_VERSION

    digest = hashlib.sha256()
    digest.update(SOURCE_HASH_VERSION.encode())
    digest.update(_norm_number(activity_distance).encode())
    digest.update(str(activity_type or "").encode())
    digest.update(_norm_timestamp(start_time).encode())
    digest.update(_norm_number(elapsed_duration).encode())
    digest.update(_norm_number(duration).encode())
    digest.update(_norm_number(temperature).encode())
    digest.update(str(distance_source or "").encode())
    digest.update(str(source_version or SOURCE_HASH_VERSION).encode())
    digest.update(str(sensor_metadata or "").encode())
    if frame is None or frame.empty:
        digest.update(b"empty")
        return digest.hexdigest()
    columns = [name for name in HASH_COLUMNS if name in frame.columns]
    ordered = frame.loc[:, columns].copy()
    if "timestamp" in ordered.columns:
        ordered["_ts"] = pd.to_datetime(ordered["timestamp"], errors="coerce", utc=True)
        ordered = ordered.sort_values("_ts", kind="mergesort")
    digest.update(str(len(ordered)).encode())
    digest.update(",".join(columns).encode())
    for name in columns:
        series = ordered[name]
        if name == "timestamp":
            values = [_norm_timestamp(value) for value in series.tolist()]
        else:
            values = [_norm_number(value) for value in series.tolist()]
        digest.update(name.encode())
        digest.update("|".join(values).encode())
    return digest.hexdigest()


def _metric_value(definition: dict[str, Any], effort: dict[str, Any]) -> Optional[float]:
    metric = definition["metric"]
    if metric == "elapsed_seconds":
        return effort.get("elapsed_seconds")
    if metric == "distance_m":
        return effort.get("distance_m")
    if metric == "average_hr":
        return effort.get("average_hr")
    return effort.get(metric)


def extract_activity_candidates(
    frame: Optional[pd.DataFrame],
    *,
    activity_type: str,
    activity_distance_m: Optional[float],
    temperature: Optional[float] = None,
    documented_test: bool = False,
    start_type: str = "UNKNOWN",
    start_time: Any = None,
    elapsed_duration: Optional[float] = None,
    duration: Optional[float] = None,
) -> dict[str, Any]:
    series = prepare_series(frame)
    definitions = definition_map()
    candidates: list[dict[str, Any]] = []
    incomplete = series is None

    def add(definition_id: str, effort: Optional[dict[str, Any]], source_type: str = "TIME_SERIES") -> None:
        if effort is None:
            return
        definition = definitions[definition_id]
        quality = assess_candidate(
            series,
            effort,
            activity_type=activity_type,
            activity_distance_m=activity_distance_m,
            definition=definition,
            documented_test=documented_test,
            start_type=start_type,
        )
        value = _metric_value(definition, effort)
        if value is None:
            return
        candidates.append({
            "record_definition_id": definition_id,
            "effort_key": "best",
            "effort": effort,
            "metric_value": value,
            "quality": quality,
            "source_type": source_type,
            "temperature": temperature,
        })

    if series is not None:
        usable_distance = series.total_distance_m
        # Ikke skaler kortere tidsserie opp til aktivitetsdistanse.
        for distance in STANDARD_DISTANCES_M:
            if usable_distance + 1e-6 < distance:
                continue
            if activity_distance_m is not None and activity_distance_m + 1.0 < distance and usable_distance + 1.0 < distance:
                continue
            add(f"dist_{distance:g}", best_distance_effort(series, distance))
        for duration in STANDARD_DURATIONS_S:
            add(f"time_{duration}", best_duration_effort(series, duration))
        from ..hr_integration import valid_hr
        has_hr = bool(any(valid_hr(float(value)) for value in series.hr if np.isfinite(value)))
        if has_hr:
            for distance in HR_CAP_DISTANCES_M:
                if usable_distance + 1e-6 < distance:
                    continue
                capped = best_hr_caps_for_distance(series, distance, HR_CAPS)
                for cap in HR_CAPS:
                    add(f"hrcap_{distance:g}_{cap}", capped.get(cap))
        for speed in LOW_HR_SPEEDS_KMH:
            add(f"lowhr_{LOW_HR_DISTANCE_M}_{speed}", lowest_hr_at_speed(series, LOW_HR_DISTANCE_M, speed))
        for definition_id, distance, prior_m, prior_s in DURABILITY_SPECS:
            if prior_m is not None:
                effort = effort_after_distance(
                    series,
                    prior_m,
                    distance,
                    max_prior_pause_s=PRIOR_PAUSE_LIMIT_S,
                    max_window_pause_s=CONTINUOUS_WINDOW_PAUSE_LIMIT_S,
                )
                fallback = None if effort is not None else effort_after_distance(series, prior_m, distance)
            else:
                effort = effort_after_duration(
                    series,
                    float(prior_s),
                    distance,
                    max_prior_pause_s=PRIOR_PAUSE_LIMIT_S,
                    max_window_pause_s=CONTINUOUS_WINDOW_PAUSE_LIMIT_S,
                )
                fallback = None if effort is not None else effort_after_duration(series, float(prior_s), distance)
            if effort:
                effort = dict(effort)
                effort["continuous_load"] = True
            elif fallback:
                effort = dict(fallback)
                effort["continuous_load"] = False
            add(definition_id, effort)
        activity_span = activity_distance_m or usable_distance
        for minimum in CLOSING_MIN_ACTIVITY_M:
            if activity_span + 1e-6 < minimum:
                continue
            for distance in CLOSING_DISTANCES_M:
                if distance >= minimum:
                    continue
                add(f"close_{distance:g}_min_{minimum:g}", closing_effort(series, distance))

    splits = None if series is None else split_stats(series)
    return {
        "candidates": candidates,
        "incomplete": incomplete,
        "series_distance_m": None if series is None else series.total_distance_m,
        "distance_source": None if series is None else series.distance_source,
        "sample_count": 0 if series is None else series.sample_count,
        "splits": splits,
        "source_data_hash": source_hash(
            frame,
            activity_distance_m,
            activity_type=activity_type,
            start_time=start_time,
            elapsed_duration=elapsed_duration,
            duration=duration,
            temperature=temperature,
            distance_source="" if series is None else series.distance_source,
        ),
    }
