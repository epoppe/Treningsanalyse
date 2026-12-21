"""Operativ klassifisering av historisk intensitetsfordeling.

Kategoriene gjelder en pulsbasert tidsfordeling. De er ikke vitenskapelig
validerte definisjoner av treningsmodeller, og grensene optimaliseres ikke
ut fra observerte resultater.
"""

from __future__ import annotations

import math
from statistics import median
from typing import Any, Optional

from .load_speed_response_service import LOAD_DAYS
from .segment_hr_history_service import _percentile
from .session_frequency_dose_response import data_quality
from .three_zone_intensity_service import PERCENT_TOLERANCE

PATTERN_POLARIZED = "POLARIZED_LIKE"
PATTERN_PYRAMIDAL = "PYRAMIDAL_LIKE"
PATTERN_LOW = "LOW_INTENSITY_DOMINANT"
PATTERN_MIXED = "MIXED"
PATTERN_INSUFFICIENT = "INSUFFICIENT_DATA"

DISPLAY_PATTERNS = (PATTERN_POLARIZED, PATTERN_PYRAMIDAL, PATTERN_LOW, PATTERN_MIXED)

LOW_INTENSITY_MIN_PCT = 70.0
LOW_DOMINANT_MIN_PCT = 90.0
HIGH_INTENSITY_POLARIZED_MIN_PCT = 10.0
HIGH_INTENSITY_LOW_DOMINANT_MAX_PCT = 5.0
PATTERN_GAP_PCT = 5.0
HIGH_INTENSITY_PYRAMIDAL_MIN_PCT = 0.0

MIN_VALID_BLOCKS_FOR_COMPARISON = 8
MIN_BLOCKS_PER_PRIMARY_PATTERN = 4
MIN_BLOCKS_FOR_RESULT_MEDIAN = 3
MIN_BLOCKS_FOR_QUARTILES = 5
VOLUME_MISMATCH_RATIO = 1.25
LOAD_WEEKS = LOAD_DAYS / 7

LIMITATIONS = (
    "Kategoriene er operative heuristikker for en pulsbasert tidsfordeling, "
    "ikke vitenskapelig validerte definisjoner av polarisert eller pyramidal trening. "
    "LT1 er estimert fra historisk terskelpuls. "
    "Puls reagerer forsinket ved korte drag. "
    "Pulsbasert tid i soner kan avvike fra planlagt treningsintensitet. "
    "Treningsmengde og utgangsform kan variere mellom periodene. "
    "Historisk samvariasjon dokumenterer ikke årsakssammenheng. "
    "Minimumskravene er operative og er ikke statistisk signifikans. "
    "Analysen gir ingen treningsanbefaling."
)


def _finite_pct(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def classify_intensity_pattern(
    low_intensity_pct: Any,
    moderate_intensity_pct: Any,
    high_intensity_pct: Any,
    *,
    valid: bool,
) -> str:
    """Klassifiser én intensitetsfordeling med uavrundede prosentverdier."""
    if not valid:
        return PATTERN_INSUFFICIENT
    low = _finite_pct(low_intensity_pct)
    moderate = _finite_pct(moderate_intensity_pct)
    high = _finite_pct(high_intensity_pct)
    if low is None or moderate is None or high is None:
        return PATTERN_INSUFFICIENT
    if min(low, moderate, high) < 0 or max(low, moderate, high) > 100:
        return PATTERN_INSUFFICIENT
    if abs((low + moderate + high) - 100.0) > PERCENT_TOLERANCE:
        return PATTERN_INSUFFICIENT
    if low >= LOW_DOMINANT_MIN_PCT and high < HIGH_INTENSITY_LOW_DOMINANT_MAX_PCT:
        return PATTERN_LOW
    if (
        low >= LOW_INTENSITY_MIN_PCT
        and high >= HIGH_INTENSITY_POLARIZED_MIN_PCT
        and high >= moderate + PATTERN_GAP_PCT
    ):
        return PATTERN_POLARIZED
    if (
        low >= LOW_INTENSITY_MIN_PCT
        and moderate >= high + PATTERN_GAP_PCT
        and high > HIGH_INTENSITY_PYRAMIDAL_MIN_PCT
    ):
        return PATTERN_PYRAMIDAL
    return PATTERN_MIXED


def running_minutes_per_week(block: dict[str, Any]) -> Optional[float]:
    """Ukentlig løpstid fra allerede beregnet løpsvarighet i belastningsperioden."""
    seconds = _finite_pct(block.get("total_running_duration_seconds"))
    if seconds is None or seconds < 0 or LOAD_WEEKS <= 0:
        return None
    return seconds / 60.0 / LOAD_WEEKS


def _median_or_none(values: list[float]) -> Optional[float]:
    if not values:
        return None
    return float(median(values))


def _group_summary(pattern: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    count = len(rows)
    show_median = count >= MIN_BLOCKS_FOR_RESULT_MEDIAN
    show_quartiles = count >= MIN_BLOCKS_FOR_QUARTILES
    speeds = [float(row["speed_change_pct"]) for row in rows]
    volumes = [row["running_minutes_per_week"] for row in rows]
    known_volumes = [float(value) for value in volumes if value is not None]
    volume_complete = count > 0 and len(known_volumes) == count
    return {
        "pattern": pattern,
        "block_count": count,
        "median_low_intensity_pct": _median_or_none([float(row["low_intensity_pct"]) for row in rows]) if show_median else None,
        "median_moderate_intensity_pct": (
            _median_or_none([float(row["moderate_intensity_pct"]) for row in rows]) if show_median else None
        ),
        "median_high_intensity_pct": _median_or_none([float(row["high_intensity_pct"]) for row in rows]) if show_median else None,
        "median_speed_change_pct": _median_or_none(speeds) if show_median else None,
        "q1_speed_change_pct": _percentile(speeds, 0.25) if show_quartiles else None,
        "q3_speed_change_pct": _percentile(speeds, 0.75) if show_quartiles else None,
        "median_running_minutes_per_week": _median_or_none(known_volumes) if show_median and volume_complete else None,
        "data_quality": data_quality(count),
    }


def _volume_median(rows: list[dict[str, Any]]) -> Optional[float]:
    if not rows:
        return None
    volumes = [row.get("running_minutes_per_week") for row in rows]
    if any(value is None for value in volumes):
        return None
    known = [float(value) for value in volumes if value is not None]
    return _median_or_none(known)


def _volume_reasons(polarized_rows: list[dict[str, Any]], pyramidal_rows: list[dict[str, Any]]) -> list[str]:
    left = _volume_median(polarized_rows)
    right = _volume_median(pyramidal_rows)
    if left is None or right is None or left <= 0 or right <= 0:
        return ["TRAINING_VOLUME_UNKNOWN"]
    highest = max(left, right)
    lowest = min(left, right)
    if highest > lowest * VOLUME_MISMATCH_RATIO:
        return ["TRAINING_VOLUME_MISMATCH"]
    return []


def analyze_intensity_patterns(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    """Klassifiser allerede beregnede intensitetsblokker og sammenlign mønstrene."""
    classified: list[dict[str, Any]] = []
    for block in blocks:
        intensity = block.get("intensity_distribution") or {}
        pattern = classify_intensity_pattern(
            intensity.get("low_intensity_pct"),
            intensity.get("moderate_intensity_pct"),
            intensity.get("high_intensity_pct"),
            valid=bool(intensity.get("valid")) and block.get("speed_change_pct") is not None,
        )
        intensity["intensity_pattern"] = pattern
        block["intensity_distribution"] = intensity
        if pattern == PATTERN_INSUFFICIENT:
            continue
        classified.append(
            {
                "pattern": pattern,
                "low_intensity_pct": intensity["low_intensity_pct"],
                "moderate_intensity_pct": intensity["moderate_intensity_pct"],
                "high_intensity_pct": intensity["high_intensity_pct"],
                "speed_change_pct": block["speed_change_pct"],
                "running_minutes_per_week": running_minutes_per_week(block),
            }
        )

    grouped = {pattern: [row for row in classified if row["pattern"] == pattern] for pattern in DISPLAY_PATTERNS}
    groups = [_group_summary(pattern, grouped[pattern]) for pattern in DISPLAY_PATTERNS]
    by_pattern = {group["pattern"]: group for group in groups}
    polarized_count = by_pattern[PATTERN_POLARIZED]["block_count"]
    pyramidal_count = by_pattern[PATTERN_PYRAMIDAL]["block_count"]
    reasons: list[str] = []
    if len(classified) < MIN_VALID_BLOCKS_FOR_COMPARISON:
        reasons.append("INSUFFICIENT_BLOCKS")
    if polarized_count < MIN_BLOCKS_PER_PRIMARY_PATTERN:
        reasons.append("INSUFFICIENT_POLARIZED_BLOCKS")
    if pyramidal_count < MIN_BLOCKS_PER_PRIMARY_PATTERN:
        reasons.append("INSUFFICIENT_PYRAMIDAL_BLOCKS")

    difference = None
    comparison_status = "INSUFFICIENT_DATA"
    if not reasons:
        polarized_median = by_pattern[PATTERN_POLARIZED]["median_speed_change_pct"]
        pyramidal_median = by_pattern[PATTERN_PYRAMIDAL]["median_speed_change_pct"]
        if polarized_median is None or pyramidal_median is None:
            reasons.append("INSUFFICIENT_DATA")
        else:
            difference = float(polarized_median) - float(pyramidal_median)
            comparison_status = "VALID"
            reasons.extend(_volume_reasons(grouped[PATTERN_POLARIZED], grouped[PATTERN_PYRAMIDAL]))

    if comparison_status != "VALID" and polarized_count and pyramidal_count:
        reasons.extend(_volume_reasons(grouped[PATTERN_POLARIZED], grouped[PATTERN_PYRAMIDAL]))

    return {
        "status": comparison_status,
        "valid_block_count": len(classified),
        "excluded_block_count": len(blocks) - len(classified),
        "groups": groups,
        "primary_comparison": {
            "status": comparison_status,
            "polarized_block_count": polarized_count,
            "pyramidal_block_count": pyramidal_count,
            "minimum_valid_blocks": MIN_VALID_BLOCKS_FOR_COMPARISON,
            "minimum_blocks_per_pattern": MIN_BLOCKS_PER_PRIMARY_PATTERN,
            "median_difference_percentage_points": difference,
            "quality_reasons": list(dict.fromkeys(reasons)),
        },
        "quality_reasons": list(dict.fromkeys(reasons)),
        "limitations": LIMITATIONS,
        "classification_parameters": {
            "low_intensity_min_pct": LOW_INTENSITY_MIN_PCT,
            "low_dominant_min_pct": LOW_DOMINANT_MIN_PCT,
            "high_intensity_polarized_min_pct": HIGH_INTENSITY_POLARIZED_MIN_PCT,
            "high_intensity_low_dominant_max_pct": HIGH_INTENSITY_LOW_DOMINANT_MAX_PCT,
            "pattern_gap_pct": PATTERN_GAP_PCT,
            "high_intensity_pyramidal_min_exclusive_pct": HIGH_INTENSITY_PYRAMIDAL_MIN_PCT,
            "percent_sum_tolerance": PERCENT_TOLERANCE,
            "min_valid_blocks_for_comparison": MIN_VALID_BLOCKS_FOR_COMPARISON,
            "min_blocks_per_primary_pattern": MIN_BLOCKS_PER_PRIMARY_PATTERN,
            "min_blocks_for_result_median": MIN_BLOCKS_FOR_RESULT_MEDIAN,
            "min_blocks_for_quartiles": MIN_BLOCKS_FOR_QUARTILES,
            "volume_mismatch_ratio": VOLUME_MISMATCH_RATIO,
            "priority": [PATTERN_LOW, PATTERN_POLARIZED, PATTERN_PYRAMIDAL, PATTERN_MIXED],
        },
    }
