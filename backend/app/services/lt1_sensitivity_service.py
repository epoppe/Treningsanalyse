"""Sensitivitet for estimert LT1 i historisk intensitetsanalyse.

Forskyvningen på 3 slag er en diagnostisk heuristikk, ikke et
konfidensintervall og ikke et forsøk på å finne fysiologisk LT1.
"""

from __future__ import annotations

import copy
import math
from statistics import median
from typing import Any, Optional

from .intensity_pattern_service import (
    PATTERN_LOW,
    PATTERN_MIXED,
    PATTERN_POLARIZED,
    PATTERN_PYRAMIDAL,
    analyze_intensity_patterns,
    classify_intensity_pattern,
)
from .three_zone_intensity_service import PERCENT_TOLERANCE, calculate_three_zone_distribution, threshold_information

LT1_SHIFT_BPM = 3.0
SCENARIO_LOWER = "LOWER_LT1"
SCENARIO_BASELINE = "BASELINE"
SCENARIO_HIGHER = "HIGHER_LT1"
SCENARIOS = (SCENARIO_LOWER, SCENARIO_BASELINE, SCENARIO_HIGHER)

MIN_COMPARABLE_BLOCKS = 8
STABLE_MIN_PCT = 80.0
MODERATE_MIN_PCT = 60.0

LIMITATIONS = (
    "Scenarioene forskyver det eksisterende estimerte LT1 med 3 slag. "
    "Dette er en diagnostisk heuristikk, ikke et statistisk konfidensintervall. "
    "Scenarioene fastslår ikke brukerens faktiske LT1. "
    "Hovedberegningen bruker fortsatt det eksisterende LT1-estimatet. "
    "Analysen gir ingen treningsanbefaling."
)


def _finite(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def shifted_thresholds(lt1_hr_bpm: Any, lt2_hr_bpm: Any, delta_bpm: float) -> tuple[Optional[float], Optional[float], Optional[str]]:
    """Forskyv allerede avrundet LT1. Ugyldige terskler korrigeres ikke."""
    lt1 = _finite(lt1_hr_bpm)
    lt2 = _finite(lt2_hr_bpm)
    if lt1 is None or lt2 is None:
        return None, lt2, "MISSING_THRESHOLD"
    if lt1 <= 0 or lt2 <= 0 or lt1 >= lt2:
        return None, lt2, "INVALID_THRESHOLD_ORDER"
    shifted = lt1 + float(delta_bpm)
    if shifted <= 0 or shifted >= lt2:
        return None, lt2, "INVALID_SHIFTED_LT1"
    return shifted, lt2, None


def scenario_zone_measurement(
    series: Any,
    lt1_hr_bpm: Any,
    lt2_hr_bpm: Any,
    duration: Any,
    *,
    elapsed_duration_seconds: Any,
    timeline: Optional[dict[str, Any]],
    delta_bpm: float,
    duration_seconds: Optional[float],
    usable_qualities: set[str],
    ok_status: str,
    lt2_source: Optional[str] = None,
    lt2_observed_date: Optional[str] = None,
    lt2_age_days: Optional[int] = None,
    lt2_is_fallback: bool = False,
) -> dict[str, Any]:
    """Beregn ett LT1-scenario fra allerede preparert pulstidsserie."""
    shifted, lt2, reason = shifted_thresholds(lt1_hr_bpm, lt2_hr_bpm, delta_bpm)
    if reason:
        return {
            "lt1_hr_bpm": None,
            "lt2_hr_bpm": lt2,
            "intensity_usable": False,
            "low_intensity_seconds": None,
            "moderate_intensity_seconds": None,
            "high_intensity_seconds": None,
            "intensity_valid_hr_seconds": None,
            "intensity_quality_flags": [reason],
            "invalid_reason": reason,
        }
    zones = calculate_three_zone_distribution(
        series,
        shifted,
        lt2,
        duration,
        elapsed_duration_seconds=elapsed_duration_seconds,
        threshold_info=threshold_information(
            lt1_hr_bpm=shifted,
            lt2_hr_bpm=lt2,
            lt2_source=lt2_source,
            lt2_observed_date=lt2_observed_date,
            lt2_age_days=lt2_age_days,
            lt2_is_fallback=lt2_is_fallback,
        ),
        timeline=timeline,
    )
    usable = (
        zones.get("status") == ok_status
        and zones.get("quality") in usable_qualities
        and zones.get("low_intensity_seconds") is not None
        and zones.get("moderate_intensity_seconds") is not None
        and zones.get("high_intensity_seconds") is not None
        and zones.get("valid_hr_seconds") is not None
        and duration_seconds is not None
    )
    return {
        "lt1_hr_bpm": shifted,
        "lt2_hr_bpm": lt2,
        "intensity_usable": usable,
        "low_intensity_seconds": zones.get("low_intensity_seconds"),
        "moderate_intensity_seconds": zones.get("moderate_intensity_seconds"),
        "high_intensity_seconds": zones.get("high_intensity_seconds"),
        "intensity_valid_hr_seconds": zones.get("valid_hr_seconds"),
        "intensity_quality_flags": list(zones.get("quality_flags") or []),
        "invalid_reason": None if usable else "SCENARIO_MEASUREMENT_UNUSABLE",
    }


def _scenario_measurements(measurements: dict[str, dict[str, Any]], scenario: str) -> dict[str, dict[str, Any]]:
    if scenario == SCENARIO_BASELINE:
        return measurements
    mapped = {}
    for activity_id, row in measurements.items():
        updated = dict(row)
        scenario_row = (row.get("lt1_scenarios") or {}).get(scenario) or {}
        updated["intensity_usable"] = bool(scenario_row.get("intensity_usable"))
        updated["low_intensity_seconds"] = scenario_row.get("low_intensity_seconds")
        updated["moderate_intensity_seconds"] = scenario_row.get("moderate_intensity_seconds")
        updated["high_intensity_seconds"] = scenario_row.get("high_intensity_seconds")
        updated["intensity_valid_hr_seconds"] = scenario_row.get("intensity_valid_hr_seconds")
        updated["intensity_quality_flags"] = list(scenario_row.get("intensity_quality_flags") or [])
        mapped[activity_id] = updated
    return mapped


def _usable_ids(block_activity_ids: list[str], measurements: dict[str, dict[str, Any]]) -> list[str]:
    return [activity_id for activity_id in block_activity_ids if measurements.get(activity_id, {}).get("intensity_usable")]


def _pattern_for(intensity: dict[str, Any], speed_change_pct: Any) -> str:
    return classify_intensity_pattern(
        intensity.get("low_intensity_pct"),
        intensity.get("moderate_intensity_pct"),
        intensity.get("high_intensity_pct"),
        valid=bool(intensity.get("valid")) and speed_change_pct is not None,
    )


def _stability_status(comparable: int, unchanged: int) -> str:
    if comparable < MIN_COMPARABLE_BLOCKS:
        return "INSUFFICIENT_DATA"
    pct = 100.0 * unchanged / comparable
    if pct >= STABLE_MIN_PCT:
        return "STABLE"
    if pct >= MODERATE_MIN_PCT:
        return "MODERATELY_SENSITIVE"
    return "SENSITIVE"


def _direction(differences: list[Optional[float]]) -> dict[str, Any]:
    if any(value is None for value in differences):
        return {
            "comparison_available_all_scenarios": False,
            "direction_consistent": None,
            "direction_reversal": None,
        }
    positives = any(value > 0 for value in differences if value is not None)
    negatives = any(value < 0 for value in differences if value is not None)
    reversal = positives and negatives
    return {
        "comparison_available_all_scenarios": True,
        "direction_consistent": not reversal,
        "direction_reversal": reversal,
    }


def analyze_lt1_sensitivity(
    blocks: list[dict[str, Any]],
    activities: list[Any],
    measurements: dict[str, dict[str, Any]],
    summarize_intensity_distribution,
    block_activity_ids,
) -> dict[str, Any]:
    """Sammenlign LT1-scenarioer uten å endre hovedblokkene."""
    comparable_rows = []
    exclusion_counts: dict[str, int] = {}
    scenario_summaries = {scenario: [] for scenario in SCENARIOS}

    for block in blocks:
        activity_ids = block_activity_ids(block, activities)
        scenario_intensity = {}
        scenario_usable = {}
        baseline = copy.deepcopy(block.get("intensity_distribution") or {})
        baseline.pop("intensity_pattern", None)
        scenario_intensity[SCENARIO_BASELINE] = baseline
        scenario_usable[SCENARIO_BASELINE] = _usable_ids(activity_ids, measurements)

        for scenario, delta in ((SCENARIO_LOWER, -LT1_SHIFT_BPM), (SCENARIO_HIGHER, LT1_SHIFT_BPM)):
            mapped = _scenario_measurements(measurements, scenario)
            scenario_usable[scenario] = _usable_ids(activity_ids, mapped)
            scenario_intensity[scenario] = summarize_intensity_distribution(block, activities, mapped)

        reasons = []
        bases = [tuple(scenario_usable[scenario]) for scenario in SCENARIOS]
        if len(set(bases)) != 1:
            reasons.append("ACTIVITY_BASIS_MISMATCH")
        if not all(scenario_intensity[scenario].get("valid") for scenario in SCENARIOS):
            reasons.append("SCENARIO_NOT_VALID")
        if block.get("speed_change_pct") is None:
            reasons.append("MISSING_SPEED_CHANGE")

        patterns = {
            scenario: _pattern_for(scenario_intensity[scenario], block.get("speed_change_pct"))
            for scenario in SCENARIOS
        }
        if reasons:
            for reason in reasons:
                exclusion_counts[reason] = exclusion_counts.get(reason, 0) + 1
            continue

        comparable_rows.append(
            {
                "block": block,
                "intensity": scenario_intensity,
                "patterns": patterns,
            }
        )
        for scenario in SCENARIOS:
            scenario_summaries[scenario].append(scenario_intensity[scenario])

    comparable_count = len(comparable_rows)
    low_ranges = []
    unchanged = 0
    transitions = {
        "polarized_pyramidal": 0,
        "polarized_or_pyramidal_to_mixed": 0,
        "low_intensity_dominant_changed": 0,
    }
    for row in comparable_rows:
        lows = [float(row["intensity"][scenario]["low_intensity_pct"]) for scenario in SCENARIOS]
        low_ranges.append(max(lows) - min(lows))
        pattern_values = [row["patterns"][scenario] for scenario in SCENARIOS]
        if len(set(pattern_values)) == 1:
            unchanged += 1
        pattern_set = set(pattern_values)
        if PATTERN_POLARIZED in pattern_set and PATTERN_PYRAMIDAL in pattern_set:
            transitions["polarized_pyramidal"] += 1
        if PATTERN_MIXED in pattern_set and (PATTERN_POLARIZED in pattern_set or PATTERN_PYRAMIDAL in pattern_set):
            transitions["polarized_or_pyramidal_to_mixed"] += 1
        if PATTERN_LOW in pattern_set and len(pattern_set) > 1:
            transitions["low_intensity_dominant_changed"] += 1

    changed = comparable_count - unchanged
    stability_pct = None if comparable_count == 0 else 100.0 * unchanged / comparable_count
    status = _stability_status(comparable_count, unchanged)

    comparison = {}
    differences = []
    for scenario in SCENARIOS:
        copied = []
        for row in comparable_rows:
            block_copy = {
                "speed_change_pct": row["block"].get("speed_change_pct"),
                "total_running_duration_seconds": row["block"].get("total_running_duration_seconds"),
                "intensity_distribution": copy.deepcopy(row["intensity"][scenario]),
            }
            copied.append(block_copy)
        analyzed = analyze_intensity_patterns(copied)
        difference = analyzed["primary_comparison"]["median_difference_percentage_points"]
        comparison[scenario] = {
            "status": analyzed["primary_comparison"]["status"],
            "median_difference_percentage_points": difference,
            "polarized_block_count": analyzed["primary_comparison"]["polarized_block_count"],
            "pyramidal_block_count": analyzed["primary_comparison"]["pyramidal_block_count"],
        }
        differences.append(difference)

    direction = _direction(differences)
    quality_reasons = []
    if comparable_count < MIN_COMPARABLE_BLOCKS:
        quality_reasons.append("INSUFFICIENT_COMPARABLE_BLOCKS")
    if status == "SENSITIVE":
        quality_reasons.append("PATTERN_SENSITIVE")
    if direction["direction_reversal"]:
        quality_reasons.append("DIRECTION_REVERSAL")
    if direction["direction_reversal"] is None:
        quality_reasons.append("DIRECTION_UNKNOWN")

    def _median_low(scenario: str) -> Optional[float]:
        values = [
            float(row["intensity"][scenario]["low_intensity_pct"])
            for row in comparable_rows
            if row["intensity"][scenario].get("low_intensity_pct") is not None
        ]
        if not values:
            return None
        return float(median(values))

    scenarios = []
    for scenario, delta in ((SCENARIO_LOWER, -LT1_SHIFT_BPM), (SCENARIO_BASELINE, 0.0), (SCENARIO_HIGHER, LT1_SHIFT_BPM)):
        polarized = sum(1 for row in comparable_rows if row["patterns"][scenario] == PATTERN_POLARIZED)
        pyramidal = sum(1 for row in comparable_rows if row["patterns"][scenario] == PATTERN_PYRAMIDAL)
        scenarios.append(
            {
                "scenario": scenario,
                "lt1_shift_bpm": delta,
                "median_low_intensity_pct": _median_low(scenario),
                "polarized_block_count": polarized,
                "pyramidal_block_count": pyramidal,
                "valid_block_count": len(scenario_summaries[scenario]),
            }
        )

    return {
        "status": status,
        "scenarios": scenarios,
        "comparable_block_count": comparable_count,
        "excluded_block_count": len(blocks) - comparable_count,
        "exclusion_counts": dict(sorted(exclusion_counts.items())),
        "intensity_share_sensitivity": {
            "median_low_intensity_pct_lower": _median_low(SCENARIO_LOWER),
            "median_low_intensity_pct_baseline": _median_low(SCENARIO_BASELINE),
            "median_low_intensity_pct_higher": _median_low(SCENARIO_HIGHER),
            "median_low_intensity_range_pp": None if not low_ranges else float(median(low_ranges)),
            "maximum_low_intensity_range_pp": None if not low_ranges else float(max(low_ranges)),
        },
        "pattern_stability": {
            "unchanged_pattern_count": unchanged,
            "changed_pattern_count": changed,
            "pattern_stability_pct": stability_pct,
            "pattern_transition_counts": transitions,
            "status": status,
        },
        "comparison_sensitivity": {
            "comparison_available_all_scenarios": direction["comparison_available_all_scenarios"],
            "baseline_difference_pp": comparison[SCENARIO_BASELINE]["median_difference_percentage_points"],
            "lower_lt1_difference_pp": comparison[SCENARIO_LOWER]["median_difference_percentage_points"],
            "higher_lt1_difference_pp": comparison[SCENARIO_HIGHER]["median_difference_percentage_points"],
            "direction_consistent": direction["direction_consistent"],
            "direction_reversal": direction["direction_reversal"],
            "scenarios": comparison,
        },
        "quality_reasons": quality_reasons,
        "limitations": LIMITATIONS,
        "parameters": {
            "lt1_shift_bpm": LT1_SHIFT_BPM,
            "min_comparable_blocks": MIN_COMPARABLE_BLOCKS,
            "stable_min_pct": STABLE_MIN_PCT,
            "moderate_min_pct": MODERATE_MIN_PCT,
            "percent_tolerance": PERCENT_TOLERANCE,
            "heuristic": True,
        },
    }
