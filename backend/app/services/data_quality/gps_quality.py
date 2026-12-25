"""GPS-kvalitet. Distansen alene tolkes ikke som GPS-feil."""

from __future__ import annotations

import math
from typing import Any, Optional

import numpy as np

from .quality_rules import AVAILABLE_INVALID, AVAILABLE_PARTIAL, AVAILABLE_VALID, MISSING_EXPECTED, NOT_APPLICABLE

MAX_REASONABLE_SPEED_MPS = 8.5
JUMP_METERS = 50.0


def _haversine_m(lat1, lon1, lat2, lon2) -> float:
    radius = 6371000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlon / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))


def assess_gps_series(
    t,
    latitude,
    longitude,
    *,
    recorded_distance_m: Optional[float] = None,
    treadmill: bool = False,
) -> dict[str, Any]:
    if treadmill:
        return {"status": NOT_APPLICABLE, "reason_codes": ["GPS_NOT_EXPECTED"], "gps_point_count": 0}
    time = np.asarray(t, dtype=float)
    lat = np.asarray(latitude, dtype=float)
    lon = np.asarray(longitude, dtype=float)
    valid = np.isfinite(lat) & np.isfinite(lon) & (np.abs(lat) <= 90) & (np.abs(lon) <= 180)
    count = int(valid.sum())
    if count < 2:
        return {
            "status": MISSING_EXPECTED,
            "reason_codes": ["GPS_MISSING"],
            "gps_point_count": count,
            "coverage_pct": 0.0 if len(time) else None,
        }
    idx = np.flatnonzero(valid)
    jumps = 0
    repeats = 0
    distance = 0.0
    gaps = []
    speeds = []
    for left, right in zip(idx, idx[1:]):
        step = _haversine_m(float(lat[left]), float(lon[left]), float(lat[right]), float(lon[right]))
        dt = max(float(time[right] - time[left]), 1e-6)
        gaps.append(dt)
        distance += step
        speeds.append(step / dt)
        if step >= JUMP_METERS and dt <= 5:
            jumps += 1
        if step < 0.3:
            repeats += 1
    coverage = 100.0 * count / max(len(time), 1)
    gps_distance = distance
    relative = None
    if recorded_distance_m and recorded_distance_m > 0:
        relative = abs(gps_distance - recorded_distance_m) / recorded_distance_m
    reasons = []
    if jumps:
        reasons.append("GPS_JUMP")
    if gaps and max(gaps) > 15:
        reasons.append("GPS_GAP")
    if any(speed > MAX_REASONABLE_SPEED_MPS for speed in speeds):
        reasons.append("GPS_UNREALISTIC_SPEED")
    status = AVAILABLE_VALID
    if coverage < 50 or jumps >= 3:
        status = AVAILABLE_INVALID
    elif reasons or coverage < 90:
        status = AVAILABLE_PARTIAL
    return {
        "status": status,
        "reason_codes": reasons,
        "gps_point_count": count,
        "coverage_pct": round(coverage, 1),
        "median_interval_s": float(np.median(gaps)) if gaps else None,
        "longest_gap_s": float(max(gaps)) if gaps else None,
        "jump_count": jumps,
        "repeated_coordinate_count": repeats,
        "gps_distance_m": gps_distance,
        "recorded_distance_m": recorded_distance_m,
        "relative_distance_delta": relative,
        "invalid_geometry_share": jumps / max(len(gaps), 1),
    }
