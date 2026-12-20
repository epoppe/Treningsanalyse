"""Intensitet i identifiserte arbeidsdrag. Endrer ikke intervallstrukturen.

Kategoriene er operative heuristikker, ikke kalibrerte grenser for VO2max-trening.
Manglende puls og lav arbeidsintensitet holdes fra hverandre.
"""

from __future__ import annotations

import math
from statistics import median
from typing import Any, Optional

from .interval_structure import (
    INTERVAL_MIN_WORK_REPEATS,
    QUALITY_MODERATE,
    QUALITY_STRONG,
)

INTERVAL_INTENSITY_VERSION = "work-intensity-v1"
THRESHOLD_LIKE_MIN_LT2_PCT = 92.0
THRESHOLD_LIKE_MAX_LT2_PCT = 100.0
HIGH_INTENSITY_MEDIAN_LT2_PCT = 102.0
WORK_BOUT_SUPPORT_SHARE = 0.60
ABOVE_LT2_DOMINANCE_SHARE = 0.50
WORK_HR_VARIATION_PCT = 8.0
MIN_VALID_HR_WORK_BOUTS = 3
MIN_WORK_HR_COVERAGE_PCT = 80.0
SHORT_INTERVAL_HR_LAG_SECONDS = 120.0

CLASS_BELOW_THRESHOLD = "BELOW_THRESHOLD"
CLASS_THRESHOLD_LIKE = "THRESHOLD_LIKE"
CLASS_HIGH_INTENSITY = "HIGH_INTENSITY"
CLASS_AMBIGUOUS = "AMBIGUOUS"
CLASS_UNKNOWN = "UNKNOWN"

QUALITY_STRONG_INTENSITY = "STRONG"
QUALITY_MODERATE_INTENSITY = "MODERATE"
QUALITY_WEAK_INTENSITY = "WEAK"
QUALITY_UNKNOWN_INTENSITY = "UNKNOWN"


def _finite(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _valid_threshold(value: Any) -> Optional[float]:
    number = _finite(value)
    if number is None or number <= 0:
        return None
    return number


def _empty(flags: list[str]) -> dict[str, Any]:
    return {
        "work_duration_seconds": None,
        "valid_hr_work_duration_seconds": None,
        "work_hr_coverage_pct": None,
        "weighted_mean_work_hr_bpm": None,
        "median_work_hr_bpm": None,
        "median_work_hr_relative_to_lt2_pct": None,
        "work_bouts_above_lt2": 0,
        "work_bouts_above_lt2_pct": None,
        "interval_intensity_class": CLASS_UNKNOWN,
        "interval_intensity_quality": QUALITY_UNKNOWN_INTENSITY,
        "interval_intensity_flags": flags,
        "interval_intensity_version": INTERVAL_INTENSITY_VERSION,
        "evidence": [],
    }


def assess_interval_intensity(
    structure: dict[str, Any],
    lt1_hr: Optional[float],
    lt2_hr: Optional[float],
) -> dict[str, Any]:
    flags: list[str] = []
    lt2 = _valid_threshold(lt2_hr)
    lt1 = _valid_threshold(lt1_hr)
    if lt2_hr is not None and lt2 is None:
        flags.append("INVALID_LT2")
    if lt1_hr is not None and lt1 is None:
        flags.append("INVALID_LT1")
    if lt1 is not None and lt2 is not None and lt1 >= lt2:
        flags.append("INVALID_THRESHOLD_ORDER")
        return _empty(flags)
    if lt2 is None:
        flags.append("MISSING_LT2")
        return _empty(flags)
    if lt1 is None:
        flags.append("MISSING_LT1")

    quality = structure.get("interval_structure_quality")
    bouts = list(structure.get("work_bouts") or [])
    if quality not in {QUALITY_STRONG, QUALITY_MODERATE} or len(bouts) < INTERVAL_MIN_WORK_REPEATS:
        flags.append("INSUFFICIENT_INTERVAL_STRUCTURE")
        summary = _public_measure(bouts, lt2)
        return {**_empty(flags), **summary, "interval_intensity_flags": flags}

    summary = _measure(bouts, lt2)
    valid = summary.pop("_valid_bouts")
    summary.pop("incomplete_work_bouts", None)
    if summary["work_duration_seconds"] is None or summary["work_hr_coverage_pct"] is None:
        flags.append("INSUFFICIENT_HR_COVERAGE")
        return {**_empty(flags), **summary, "interval_intensity_flags": list(dict.fromkeys(flags))}
    if len(valid) < MIN_VALID_HR_WORK_BOUTS or summary["work_hr_coverage_pct"] < MIN_WORK_HR_COVERAGE_PCT:
        flags.append("INSUFFICIENT_HR_COVERAGE")
        return {
            **_empty(flags),
            **summary,
            "interval_intensity_class": CLASS_UNKNOWN,
            "interval_intensity_quality": QUALITY_UNKNOWN_INTENSITY,
            "interval_intensity_flags": list(dict.fromkeys(flags)),
        }

    relatives = [bout["hr_relative_to_lt2_pct"] for bout in valid]
    median_relative = summary["median_work_hr_relative_to_lt2_pct"]
    in_threshold = sum(
        1
        for relative in relatives
        if THRESHOLD_LIKE_MIN_LT2_PCT <= relative <= THRESHOLD_LIKE_MAX_LT2_PCT
    )
    below = sum(1 for relative in relatives if relative < THRESHOLD_LIKE_MIN_LT2_PCT)
    above_lt2 = sum(1 for bout in valid if bout["average_hr_bpm"] > lt2)
    support = len(valid)
    spread = max(relatives) - min(relatives)
    short = any(
        bout["duration_seconds"] is not None and bout["duration_seconds"] < SHORT_INTERVAL_HR_LAG_SECONDS
        for bout in valid
    )
    if short:
        flags.append("SHORT_INTERVAL_HR_LAG_RISK")
    if spread > WORK_HR_VARIATION_PCT:
        flags.append("HIGH_WORK_HR_VARIATION")

    intensity_class = CLASS_AMBIGUOUS
    if (
        median_relative is not None
        and median_relative > HIGH_INTENSITY_MEDIAN_LT2_PCT
        and above_lt2 / support >= WORK_BOUT_SUPPORT_SHARE
        and spread <= WORK_HR_VARIATION_PCT
    ):
        intensity_class = CLASS_HIGH_INTENSITY
    elif short and (median_relative is None or median_relative <= THRESHOLD_LIKE_MAX_LT2_PCT):
        intensity_class = CLASS_AMBIGUOUS
    elif spread > WORK_HR_VARIATION_PCT:
        intensity_class = CLASS_AMBIGUOUS
    elif (
        median_relative is not None
        and THRESHOLD_LIKE_MIN_LT2_PCT <= median_relative <= THRESHOLD_LIKE_MAX_LT2_PCT
        and in_threshold / support >= WORK_BOUT_SUPPORT_SHARE
        and above_lt2 / support <= ABOVE_LT2_DOMINANCE_SHARE
    ):
        intensity_class = CLASS_THRESHOLD_LIKE
    elif (
        median_relative is not None
        and median_relative < THRESHOLD_LIKE_MIN_LT2_PCT
        and below / support >= WORK_BOUT_SUPPORT_SHARE
    ):
        intensity_class = CLASS_BELOW_THRESHOLD
    elif median_relative is not None and THRESHOLD_LIKE_MAX_LT2_PCT < median_relative <= HIGH_INTENSITY_MEDIAN_LT2_PCT:
        flags.append("BOUNDARY_THRESHOLD_HIGH_INTENSITY")
        intensity_class = CLASS_AMBIGUOUS
    else:
        flags.append("CONFLICTING_INTENSITY_SIGNALS")
        intensity_class = CLASS_AMBIGUOUS

    if intensity_class in {CLASS_THRESHOLD_LIKE, CLASS_HIGH_INTENSITY, CLASS_BELOW_THRESHOLD}:
        intensity_quality = QUALITY_STRONG_INTENSITY if quality == QUALITY_STRONG else QUALITY_MODERATE_INTENSITY
    else:
        intensity_quality = QUALITY_WEAK_INTENSITY

    evidence = _evidence(intensity_class, summary, in_threshold, support)
    return {
        **summary,
        "interval_intensity_class": intensity_class,
        "interval_intensity_quality": intensity_quality,
        "interval_intensity_flags": list(dict.fromkeys(flags)),
        "interval_intensity_version": INTERVAL_INTENSITY_VERSION,
        "evidence": evidence,
    }


def _measure(bouts: list[dict[str, Any]], lt2: float) -> dict[str, Any]:
    work_duration = 0.0
    hr_duration = 0.0
    weighted_hr_sum = 0.0
    valid = []
    incomplete = False
    for bout in bouts:
        duration = _finite(bout.get("duration_seconds"))
        average_hr = _finite(bout.get("average_hr_bpm"))
        coverage = _finite(bout.get("hr_data_coverage_pct"))
        if duration is None or duration <= 0:
            incomplete = True
            continue
        work_duration += duration
        if average_hr is None or average_hr <= 0 or coverage is None or coverage <= 0:
            continue
        covered = duration * min(coverage, 100.0) / 100.0
        hr_duration += covered
        weighted_hr_sum += average_hr * covered
        valid.append(
            {
                "duration_seconds": duration,
                "average_hr_bpm": average_hr,
                "hr_relative_to_lt2_pct": average_hr / lt2 * 100.0,
            }
        )
    median_hr = None if not valid else float(median(bout["average_hr_bpm"] for bout in valid))
    above = sum(1 for bout in valid if bout["average_hr_bpm"] > lt2)
    result = {
        "work_duration_seconds": None if work_duration <= 0 else work_duration,
        "valid_hr_work_duration_seconds": None if hr_duration <= 0 else hr_duration,
        "work_hr_coverage_pct": None if work_duration <= 0 else hr_duration / work_duration * 100.0,
        "weighted_mean_work_hr_bpm": None if hr_duration <= 0 else weighted_hr_sum / hr_duration,
        "median_work_hr_bpm": median_hr,
        "median_work_hr_relative_to_lt2_pct": None if median_hr is None else median_hr / lt2 * 100.0,
        "work_bouts_above_lt2": above,
        "work_bouts_above_lt2_pct": None if not valid else above / len(valid) * 100.0,
        "_valid_bouts": valid,
    }
    if incomplete:
        result["incomplete_work_bouts"] = True
    return result


def _public_measure(bouts: list[dict[str, Any]], lt2: float) -> dict[str, Any]:
    summary = _measure(bouts, lt2)
    summary.pop("_valid_bouts", None)
    summary.pop("incomplete_work_bouts", None)
    return summary


def _evidence(intensity_class: str, summary: dict[str, Any], in_threshold: int, support: int) -> list[str]:
    evidence = ["Clear work-recovery structure"]
    median_relative = summary.get("median_work_hr_relative_to_lt2_pct")
    if median_relative is not None:
        evidence.append(f"Median work heart rate {median_relative:.1f}% of LT2")
    if intensity_class == CLASS_THRESHOLD_LIKE:
        evidence.append(
            f"{in_threshold} of {support} work bouts between "
            f"{THRESHOLD_LIKE_MIN_LT2_PCT:.0f} and {THRESHOLD_LIKE_MAX_LT2_PCT:.0f}% of LT2"
        )
    if intensity_class != CLASS_HIGH_INTENSITY:
        evidence.append("Insufficient evidence for VO2 classification")
    return evidence
