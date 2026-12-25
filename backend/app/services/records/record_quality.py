"""Kvalitetskontroll for rekordkandidater."""

from __future__ import annotations

from typing import Any, Optional

from .record_math import RecordSeries
from ..hr_integration import HR_MIN_OBSERVED_SAMPLE_RATIO

SHORT_GPS_MAX_M = 800
UNREALISTIC_SPEED_MPS = 8.5
HR_MIN = 40
HR_MAX = 230


def assess_candidate(
    series: Optional[RecordSeries],
    effort: dict[str, Any],
    *,
    activity_type: str,
    activity_distance_m: Optional[float],
    definition: dict[str, Any],
    documented_test: bool = False,
    start_type: str = "UNKNOWN",
) -> dict[str, Any]:
    flags: list[str] = []
    status = "AUTO_ACCEPTED"
    distance_m = definition.get("distance_m")
    duration_s = definition.get("duration_seconds")

    if activity_type in {"treadmill_running", "indoor_running"}:
        flags.append("TREADMILL")
        if status == "AUTO_ACCEPTED":
            status = "REVIEW_REQUIRED"
    if series is None:
        flags.append("INSUFFICIENT_DATA")
        return _result("INSUFFICIENT_DATA", flags, series, start_type)

    flags.extend(series.flags)
    if series.distance_source == "SPEED_INTEGRATED":
        flags.append("DISTANCE_FROM_SPEED")
    if activity_distance_m and series.total_distance_m > 0:
        mismatch = abs(series.total_distance_m - activity_distance_m) / max(activity_distance_m, 1)
        if mismatch > 0.08:
            flags.append("DISTANCE_MISMATCH")
    if series.gps_point_count == 0 and activity_type not in {"treadmill_running", "indoor_running"}:
        flags.append("LOW_GPS_COVERAGE")
    if series.median_dt_s > 5:
        flags.append("UNCERTAIN_TIMING")

    speed = effort.get("average_speed_mps")
    if speed is not None and speed > UNREALISTIC_SPEED_MPS:
        flags.append("UNREALISTIC_SPEED")
        status = "REJECTED"
    if effort.get("pause_seconds", 0) > 20:
        flags.append("PAUSE_DETECTED")
    if definition.get("category") == "durability" and effort.get("continuous_load") is False:
        flags.append("NON_CONTINUOUS_PRIOR_LOAD")
        if status == "AUTO_ACCEPTED":
            status = "REVIEW_REQUIRED"
    if definition.get("category") == "durability" and effort.get("pause_seconds", 0) > 20:
        flags.append("PAUSE_DETECTED")
        if status == "AUTO_ACCEPTED":
            status = "REVIEW_REQUIRED"
    grade = effort.get("average_grade")
    if grade is not None and grade < -4:
        flags.append("EXCESSIVE_DOWNHILL")
    hr = effort.get("average_hr")
    if definition.get("category") in {"heart_rate_cap", "lowest_hr"}:
        effective = effort.get("effective_time_coverage", effort.get("hr_coverage", 0))
        if hr is None or effective < 0.9:
            flags.append("LOW_HR_COVERAGE")
            status = "INSUFFICIENT_DATA" if status != "REJECTED" else status
        else:
            observed_ratio = effort.get("observed_sample_ratio")
            longest_gap = effort.get("longest_missing_gap_s")
            max_gap = None if series is None else series.hr_max_gap_s
            if observed_ratio is not None and observed_ratio < HR_MIN_OBSERVED_SAMPLE_RATIO:
                flags.append("HR_OBSERVED_COVERAGE_LOW")
                if status == "AUTO_ACCEPTED":
                    status = "REVIEW_REQUIRED"
            if longest_gap is not None and max_gap is not None and longest_gap > max_gap + 1e-9:
                flags.append("HR_LONG_SENSOR_GAP")
                if status == "AUTO_ACCEPTED":
                    status = "REVIEW_REQUIRED"
            if effort.get("interpolated_time_coverage", 0) > 0:
                flags.append("HR_INTERPOLATED")
            if hr < HR_MIN or (effort.get("maximum_hr") or 0) > HR_MAX or (effort.get("minimum_hr") is not None and effort.get("minimum_hr") < HR_MIN):
                flags.append("SENSOR_ANOMALY")
                if status != "REJECTED":
                    status = "REVIEW_REQUIRED"
    if definition.get("category") == "lowest_hr" and hr is not None and hr < 90:
        flags.append("SENSOR_ANOMALY")

    short = (distance_m is not None and distance_m <= SHORT_GPS_MAX_M) or (
        duration_s is not None and duration_s <= 30
    )
    if short and not documented_test:
        flags.append("UNCERTAIN_SHORT_GPS")
        if series.median_dt_s > 1.5 or series.gps_point_count < 8:
            flags.append("LOW_GPS_COVERAGE")
        if status == "AUTO_ACCEPTED":
            status = "REVIEW_REQUIRED"
    if start_type == "UNKNOWN" and short:
        flags.append("UNKNOWN_START_TYPE")
    if documented_test:
        status = "VERIFIED" if status != "REJECTED" else status
        flags.append("DOCUMENTED_TEST")

    review_flags = {
        "GPS_JUMP",
        "LOW_GPS_COVERAGE",
        "DISTANCE_MISMATCH",
        "UNREALISTIC_SPEED",
        "SENSOR_ANOMALY",
        "HR_OBSERVED_COVERAGE_LOW",
        "HR_LONG_SENSOR_GAP",
        "NON_CONTINUOUS_PRIOR_LOAD",
        "EXCESSIVE_DOWNHILL",
        "UNCERTAIN_TIMING",
        "NON_MONOTONIC_DISTANCE",
    }
    if status == "AUTO_ACCEPTED" and review_flags.intersection(flags):
        status = "REVIEW_REQUIRED"
    if "UNREALISTIC_SPEED" in flags:
        status = "REJECTED"
    return _result(status, sorted(set(flags)), series, start_type)


def _result(status: str, flags: list[str], series: Optional[RecordSeries], start_type: str) -> dict[str, Any]:
    return {
        "quality_status": status,
        "quality_flags": flags,
        "start_type": start_type,
        "sample_interval_s": None if series is None else series.median_dt_s,
        "gps_point_count": None if series is None else series.gps_point_count,
        "distance_source": None if series is None else series.distance_source,
        "timing_precision_s": None if series is None else series.median_dt_s,
    }


def milestone_reached(elapsed_seconds: float, threshold_seconds: float, comparison: str, precision_s: float) -> dict[str, Any]:
    uncertain = precision_s > 1.0 and abs(elapsed_seconds - threshold_seconds) <= precision_s
    if comparison == "UNDER_OR_EQUAL":
        reached = elapsed_seconds <= threshold_seconds + 1e-9
    else:
        reached = elapsed_seconds < threshold_seconds - 1e-9
    return {"reached": reached, "uncertain": uncertain, "comparison": comparison}
