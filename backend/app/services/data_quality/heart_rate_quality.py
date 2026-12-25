"""Pulskvalitet under aktivitet. Originale målinger endres ikke."""

from __future__ import annotations

from typing import Any, Optional

import numpy as np

from ..hr_integration import (
    attach_hr_prefixes,
    max_interpolation_gap_s,
    valid_hr,
    window_hr_coverage,
)
from .quality_rules import AVAILABLE_INVALID, AVAILABLE_PARTIAL, AVAILABLE_VALID, MISSING_EXPECTED

CADENCE_LOCK_DELTA = 3.0
CADENCE_LOCK_SECONDS = 60.0


def _as_arrays(t, hr, cadence=None, speed=None):
    time = np.asarray(t, dtype=float)
    heart = np.asarray(hr, dtype=float)
    cad = None if cadence is None else np.asarray(cadence, dtype=float)
    spd = None if speed is None else np.asarray(speed, dtype=float)
    return time, heart, cad, spd


def assess_heart_rate_series(
    t,
    hr,
    *,
    cadence=None,
    speed=None,
    median_dt_s: Optional[float] = None,
) -> dict[str, Any]:
    time, heart, cad, spd = _as_arrays(t, hr, cadence, speed)
    if len(time) < 2:
        return {
            "status": MISSING_EXPECTED,
            "reason_codes": ["HR_LOW_COVERAGE"],
            "sample_count": int(len(time)),
            "valid_sample_ratio": None,
        }
    dt = np.diff(time)
    median_dt = float(median_dt_s if median_dt_s is not None else (np.median(dt) if len(dt) else 1.0))
    p95_dt = float(np.percentile(dt, 95)) if len(dt) else None
    valid_mask = np.array([valid_hr(float(value)) if np.isfinite(value) else False for value in heart])
    prefixes = attach_hr_prefixes(time, heart, median_dt)
    coverage = window_hr_coverage(
        time,
        heart,
        prefixes[0],
        prefixes[1],
        prefixes[2],
        prefixes[3],
        float(time[0]),
        float(time[-1]),
        median_dt,
        prefixes[5],
        prefixes[6],
        prefixes[7],
    )
    drops = 0
    spikes = 0
    flat_runs = 0
    flat_len = 1
    for index in range(1, len(heart)):
        if not (valid_mask[index] and valid_mask[index - 1]):
            flat_len = 1
            continue
        delta = float(heart[index] - heart[index - 1])
        step = max(float(time[index] - time[index - 1]), 1e-6)
        if delta <= -25 and step <= 5:
            drops += 1
        if abs(delta) >= 25 and step <= 5:
            spikes += 1
        if abs(delta) < 0.2:
            flat_len += 1
            if flat_len == 30:
                flat_runs += 1
        else:
            flat_len = 1
    lock = assess_cadence_lock(time, heart, cad, spd)
    reasons = []
    if coverage["observed_time_coverage"] < 0.9:
        reasons.append("HR_LOW_COVERAGE")
    if coverage["longest_missing_gap_s"] > max_interpolation_gap_s(median_dt):
        reasons.append("HR_LONG_GAP")
    if drops:
        reasons.append("HR_DROPOUT")
    if spikes:
        reasons.append("HR_SPIKE")
    if flat_runs:
        reasons.append("HR_FLATLINE")
    if lock["status"] in {"POSSIBLE", "PROBABLE"}:
        reasons.append("POSSIBLE_CADENCE_LOCK")
        reasons.append("HR_SENSOR_SUSPECT")
    if not valid_mask.any():
        status = MISSING_EXPECTED
    elif coverage["effective_time_coverage"] >= 0.9 and not reasons:
        status = AVAILABLE_VALID
    elif coverage["effective_time_coverage"] > 0:
        status = AVAILABLE_PARTIAL
    else:
        status = AVAILABLE_INVALID
    return {
        "status": status,
        "reason_codes": reasons,
        "sample_count": int(len(heart)),
        "valid_sample_count": int(valid_mask.sum()),
        "valid_sample_ratio": float(valid_mask.mean()) if len(valid_mask) else None,
        "observed_time_coverage": coverage["observed_time_coverage"],
        "interpolated_time_coverage": coverage["interpolated_time_coverage"],
        "effective_time_coverage": coverage["effective_time_coverage"],
        "longest_missing_gap_s": coverage["longest_missing_gap_s"],
        "median_interval_s": median_dt,
        "p95_interval_s": p95_dt,
        "dropout_count": drops,
        "spike_count": spikes,
        "flatline_count": flat_runs,
        "cadence_lock": lock,
        "intervals": lock.get("intervals") or [],
    }


def assess_cadence_lock(t, hr, cadence, speed=None) -> dict[str, Any]:
    if cadence is None or len(t) < 3:
        return {"status": "INSUFFICIENT_EVIDENCE", "intervals": [], "reason": "MISSING_CADENCE"}
    cadence = np.asarray(cadence, dtype=float)
    hr = np.asarray(hr, dtype=float)
    finite_cad = cadence[np.isfinite(cadence) & (cadence > 0)]
    if len(finite_cad) == 0:
        return {"status": "INSUFFICIENT_EVIDENCE", "intervals": [], "reason": "MISSING_CADENCE"}
    median_cad = float(np.median(finite_cad))
    if median_cad < 120:
        return {
            "status": "INSUFFICIENT_EVIDENCE",
            "intervals": [],
            "reason": "CADENCE_UNIT_UNDOCUMENTED",
            "median_cadence": median_cad,
        }
    intervals = []
    start = None
    close_flags = []
    for index in range(len(t)):
        close = (
            valid_hr(float(hr[index]))
            and np.isfinite(cadence[index])
            and abs(float(hr[index]) - float(cadence[index])) < CADENCE_LOCK_DELTA
        )
        close_flags.append(close)
        if close and start is None:
            start = index
        if (not close or index == len(t) - 1) and start is not None:
            end = index if close and index == len(t) - 1 else index - 1
            duration = float(t[end] - t[start])
            if duration >= CADENCE_LOCK_SECONDS:
                intervals.append({
                    "start_elapsed_s": float(t[start]),
                    "end_elapsed_s": float(t[end]),
                    "duration_s": duration,
                })
            start = None
    if not intervals:
        return {"status": "INSUFFICIENT_EVIDENCE", "intervals": [], "median_cadence": median_cad}
    corr = None
    mask = np.isfinite(hr) & np.isfinite(cadence)
    if mask.sum() >= 8:
        hr_d = np.diff(hr[mask])
        cad_d = np.diff(cadence[mask])
        if np.std(hr_d) > 0 and np.std(cad_d) > 0:
            corr = float(np.corrcoef(hr_d, cad_d)[0, 1])
    longest = max(item["duration_s"] for item in intervals)
    status = "PROBABLE" if longest >= 180 and (corr or 0) >= 0.6 else "POSSIBLE"
    if speed is not None:
        status = status
    return {
        "status": status,
        "intervals": intervals,
        "correlation": corr,
        "median_cadence": median_cad,
        "heuristic_delta": CADENCE_LOCK_DELTA,
        "heuristic_seconds": CADENCE_LOCK_SECONDS,
    }
