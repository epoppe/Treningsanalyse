"""Sammendrag av allerede identifiserte arbeidsdrag.

Leser valgt intervallstruktur og eksisterende intensitetsresultat.
Endrer ikke deteksjon, intensitetsgrenser eller klassifisering.
"""

from __future__ import annotations

import math
from typing import Any, Optional

from .interval_intensity import (
    CLASS_HIGH_INTENSITY,
    QUALITY_MODERATE_INTENSITY,
    QUALITY_STRONG_INTENSITY,
)
from .interval_structure import (
    INTERVAL_MIN_WORK_REPEATS,
    QUALITY_MODERATE,
    QUALITY_STRONG,
)

WORK_DURATION_COMPLETE = "COMPLETE"
WORK_DURATION_PARTIAL = "PARTIAL"
WORK_DURATION_INSUFFICIENT = "INSUFFICIENT"
WORK_DURATION_UNAVAILABLE = "UNAVAILABLE"

FLAG_NO_WORK_BOUTS = "NO_IDENTIFIED_WORK_BOUTS"
FLAG_INSUFFICIENT_STRUCTURE = "INSUFFICIENT_INTERVAL_STRUCTURE"
FLAG_INCOMPLETE_DURATION = "INCOMPLETE_WORK_BOUT_DURATION"
FLAG_MISSING_INTENSITY = "MISSING_INTENSITY_BASIS"
FLAG_MISSING_HR = "MISSING_WORK_HR"
FLAG_MISSING_THRESHOLDS = "MISSING_HISTORICAL_THRESHOLDS"

USABLE_STRUCTURE = {QUALITY_STRONG, QUALITY_MODERATE}
USABLE_INTENSITY_QUALITY = {QUALITY_STRONG_INTENSITY, QUALITY_MODERATE_INTENSITY}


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


def _positive_duration(value: Any) -> Optional[float]:
    number = _finite(value)
    if number is None or number <= 0:
        return None
    return number


def _valid_hr(bout: dict[str, Any]) -> bool:
    average_hr = _finite(bout.get("average_hr_bpm"))
    coverage = _finite(bout.get("hr_data_coverage_pct"))
    duration = _positive_duration(bout.get("duration_seconds"))
    return duration is not None and average_hr is not None and average_hr > 0 and coverage is not None and coverage > 0


def empty_interval_work_summary(
    *,
    flags: list[str],
    source: Optional[str] = None,
    quality: Optional[str] = None,
) -> dict[str, Any]:
    return {
        "detected_work_repeats": None,
        "valid_work_bout_count": 0,
        "valid_hr_work_bout_count": 0,
        "work_duration_seconds": None,
        "partial_work_duration_seconds": None,
        "work_duration_complete": False,
        "work_duration_quality": WORK_DURATION_UNAVAILABLE,
        "work_duration_flags": list(dict.fromkeys(flags)),
        "mean_work_bout_duration_seconds": None,
        "shortest_work_bout_seconds": None,
        "longest_work_bout_seconds": None,
        "high_intensity_work_duration_seconds": None,
        "valid_hr_work_duration_seconds": None,
        "work_hr_coverage_pct": None,
        "weighted_mean_work_hr_bpm": None,
        "median_work_hr_bpm": None,
        "median_work_hr_relative_to_lt2_pct": None,
        "work_bouts_above_lt2": None,
        "work_bouts_above_lt2_pct": None,
        "interval_intensity_class": None,
        "interval_intensity_quality": None,
        "interval_intensity_flags": [],
        "interval_structure_quality": quality,
        "interval_structure_source": source,
        "work_bouts": [],
    }


def build_interval_work_summary(
    structure: Optional[dict[str, Any]],
    *,
    lt2_hr: Optional[float],
    historical_thresholds_available: bool,
) -> dict[str, Any]:
    """Bygg sammendrag fra valgt struktur. Leser ikke FIT og slår ikke sammen kilder."""
    if not historical_thresholds_available or structure is None:
        return empty_interval_work_summary(flags=[FLAG_MISSING_THRESHOLDS, FLAG_INSUFFICIENT_STRUCTURE])

    intensity = structure.get("interval_intensity") or {}
    source = structure.get("interval_structure_source")
    quality = structure.get("interval_structure_quality")
    bouts = list(structure.get("work_bouts") or [])
    repeats = structure.get("work_repeats")
    lt2 = _finite(lt2_hr)
    if lt2 is not None and lt2 <= 0:
        lt2 = None

    public_bouts = [_public_bout(index, bout, lt2) for index, bout in enumerate(bouts, start=1)]
    known_durations = [
        bout["duration_seconds"]
        for bout in public_bouts
        if bout["duration_seconds"] is not None
    ]
    valid_hr_count = sum(1 for bout in bouts if _valid_hr(bout))
    missing_duration = any(bout["duration_seconds"] is None for bout in public_bouts)
    usable = quality in USABLE_STRUCTURE and len(bouts) >= INTERVAL_MIN_WORK_REPEATS

    flags: list[str] = []
    if not bouts:
        flags.append(FLAG_NO_WORK_BOUTS)
    if not usable:
        flags.append(FLAG_INSUFFICIENT_STRUCTURE)
    if bouts and missing_duration:
        flags.append(FLAG_INCOMPLETE_DURATION)
    if valid_hr_count == 0 and bouts:
        flags.append(FLAG_MISSING_HR)

    intensity_class = intensity.get("interval_intensity_class")
    intensity_quality = intensity.get("interval_intensity_quality")
    intensity_ready = (
        intensity_class not in {None, "UNKNOWN"}
        and intensity_quality in USABLE_INTENSITY_QUALITY
    )
    if usable and not intensity_ready:
        flags.append(FLAG_MISSING_INTENSITY)

    known_sum = sum(known_durations) if known_durations else None
    if not bouts or not usable:
        duration_quality = WORK_DURATION_INSUFFICIENT if bouts or quality in USABLE_STRUCTURE else WORK_DURATION_UNAVAILABLE
        if not bouts:
            duration_quality = WORK_DURATION_UNAVAILABLE
        complete = False
        work_duration = None
        partial = None
    elif missing_duration:
        duration_quality = WORK_DURATION_PARTIAL
        complete = False
        work_duration = None
        partial = known_sum
    else:
        duration_quality = WORK_DURATION_COMPLETE
        complete = True
        # Gjenbruk intensitetens summerte arbeidstid når alle drag har varighet.
        measured = _finite(intensity.get("work_duration_seconds"))
        work_duration = measured if measured is not None else known_sum
        partial = None

    high_intensity_duration = None
    if (
        complete
        and work_duration is not None
        and intensity_class == CLASS_HIGH_INTENSITY
        and intensity_quality in USABLE_INTENSITY_QUALITY
        and usable
    ):
        high_intensity_duration = work_duration

    above = intensity.get("work_bouts_above_lt2")
    above_count = None
    if valid_hr_count > 0 and isinstance(above, int):
        above_count = above
    elif valid_hr_count > 0:
        above_number = _finite(above)
        if above_number is not None:
            above_count = int(above_number)

    return {
        "detected_work_repeats": None if repeats is None else int(repeats),
        "valid_work_bout_count": len(known_durations),
        "valid_hr_work_bout_count": valid_hr_count,
        "work_duration_seconds": work_duration,
        "partial_work_duration_seconds": partial,
        "work_duration_complete": complete,
        "work_duration_quality": duration_quality,
        "work_duration_flags": list(dict.fromkeys(flags)),
        "mean_work_bout_duration_seconds": None
        if not known_durations or known_sum is None
        else known_sum / len(known_durations),
        "shortest_work_bout_seconds": None if not known_durations else min(known_durations),
        "longest_work_bout_seconds": None if not known_durations else max(known_durations),
        "high_intensity_work_duration_seconds": high_intensity_duration,
        "valid_hr_work_duration_seconds": _finite(intensity.get("valid_hr_work_duration_seconds")),
        "work_hr_coverage_pct": _finite(intensity.get("work_hr_coverage_pct")),
        "weighted_mean_work_hr_bpm": _finite(intensity.get("weighted_mean_work_hr_bpm")),
        "median_work_hr_bpm": _finite(intensity.get("median_work_hr_bpm")),
        "median_work_hr_relative_to_lt2_pct": _finite(intensity.get("median_work_hr_relative_to_lt2_pct")),
        "work_bouts_above_lt2": above_count,
        "work_bouts_above_lt2_pct": None if valid_hr_count == 0 else _finite(intensity.get("work_bouts_above_lt2_pct")),
        "interval_intensity_class": intensity_class,
        "interval_intensity_quality": intensity_quality,
        "interval_intensity_flags": list(intensity.get("interval_intensity_flags") or []),
        "interval_structure_quality": quality,
        "interval_structure_source": source,
        "work_bouts": public_bouts,
    }


def _public_bout(index: int, bout: dict[str, Any], lt2: Optional[float]) -> dict[str, Any]:
    duration = _positive_duration(bout.get("duration_seconds"))
    average_hr = _finite(bout.get("average_hr_bpm"))
    if average_hr is not None and average_hr <= 0:
        average_hr = None
    speed = _finite(bout.get("average_speed_mps"))
    coverage = _finite(bout.get("hr_data_coverage_pct"))
    relative = _finite(bout.get("hr_relative_to_lt2_pct"))
    if relative is None and average_hr is not None and lt2 is not None:
        relative = average_hr / lt2 * 100.0
    return {
        "work_bout_index": index,
        "duration_seconds": duration,
        "average_hr_bpm": average_hr,
        "average_speed_mps": speed,
        "hr_relative_to_lt2_pct": relative,
        "hr_data_coverage_pct": coverage,
    }
