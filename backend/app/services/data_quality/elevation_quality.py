"""Høydekvalitet. Original høydeprofil beholdes."""

from __future__ import annotations

from typing import Any, Optional

import numpy as np

from .quality_rules import AVAILABLE_PARTIAL, AVAILABLE_VALID, MISSING_EXPECTED, NOT_APPLICABLE


def assess_elevation_series(altitude, *, recorded_ascent_m: Optional[float] = None) -> dict[str, Any]:
    values = np.asarray(altitude, dtype=float)
    finite = values[np.isfinite(values)]
    if len(finite) < 2:
        return {"status": MISSING_EXPECTED, "reason_codes": ["ELEVATION_MISSING"], "source": "UNKNOWN"}
    diffs = np.diff(finite)
    noise = float(np.median(np.abs(diffs))) if len(diffs) else 0.0
    ascent = float(np.sum(diffs[diffs > 0])) if len(diffs) else 0.0
    descent = float(-np.sum(diffs[diffs < 0])) if len(diffs) else 0.0
    reasons = []
    if noise > 3:
        reasons.append("ELEVATION_NOISE")
    status = AVAILABLE_VALID if not reasons else AVAILABLE_PARTIAL
    return {
        "status": status,
        "reason_codes": reasons,
        "source": "FIT_OR_DEVICE",
        "sample_count": int(len(finite)),
        "net_change_m": float(finite[-1] - finite[0]),
        "ascent_m": ascent,
        "descent_m": descent,
        "recorded_ascent_m": recorded_ascent_m,
        "median_abs_step_m": noise,
    }


def compare_route_profiles(profiles: list[np.ndarray]) -> dict[str, Any]:
    usable = [np.asarray(profile, dtype=float) for profile in profiles if len(profile) >= 4]
    if len(usable) < 3:
        return {"status": "INSUFFICIENT_EVIDENCE", "profile_count": len(usable)}
    length = min(len(profile) for profile in usable)
    stacked = np.vstack([profile[:length] for profile in usable])
    median = np.median(stacked, axis=0)
    offsets = [float(np.median(profile[:length] - median)) for profile in usable]
    return {
        "status": "READY",
        "profile_count": len(usable),
        "median_offset_m": float(np.median(np.abs(offsets))),
        "classification": "CONSTANT_OFFSET" if np.median(np.abs(offsets)) > 5 else "LOCAL_NOISE",
    }
