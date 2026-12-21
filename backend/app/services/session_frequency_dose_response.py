"""Felles beregning for frekvensbasert dose-respons.

Tar bare ferdigberegnede analyseblokker. Leser ikke databasen, FIT-filer
eller aktivitetsdetaljer, og tilpasser ikke gruppegrenser etter prestasjon.
"""

from __future__ import annotations

from statistics import median
from typing import Any, Optional, Sequence

from .load_dose_response_service import _block_id, _finite_number, _sign
from .segment_hr_history_service import _percentile

FREQUENCY_MINIMUM_BLOCKS = 3
FREQUENCY_MINIMUM_COMPARISON_GROUP_SIZE = 3
FREQUENCY_LOAD_WEEKS = 4
FREQUENCY_SINGLE_OBSERVATION_COUNT = 1
FREQUENCY_VERY_LIMITED_COUNT = 2
FREQUENCY_LIMITED_MAX_COUNT = 4

GroupBounds = tuple[tuple[str, int, Optional[int]], ...]
ExtraMedian = tuple[str, str]


def frequency_group(session_count: int, group_bounds: GroupBounds) -> Optional[str]:
    """Plasser et helt, ikke-negativt øktantall i de faste gruppegrensene."""
    if isinstance(session_count, bool) or not isinstance(session_count, int) or session_count < 0:
        return None
    for group_id, minimum, maximum in group_bounds:
        if session_count >= minimum and (maximum is None or session_count <= maximum):
            return group_id
    return None


def session_count(value: Any) -> Optional[int]:
    number = _finite_number(value)
    if number is None or number < 0 or not float(number).is_integer():
        return None
    return int(number)


def data_quality(block_count: int) -> str:
    if block_count <= 0:
        return "NO_DATA"
    if block_count == FREQUENCY_SINGLE_OBSERVATION_COUNT:
        return "SINGLE_OBSERVATION"
    if block_count == FREQUENCY_VERY_LIMITED_COUNT:
        return "VERY_LIMITED"
    if block_count <= FREQUENCY_LIMITED_MAX_COUNT:
        return "LIMITED"
    return "MORE_OBSERVATIONS"


def unknown_count(block: dict[str, Any]) -> Optional[int]:
    value = block.get("unknown_running_activity_count")
    if isinstance(value, bool) or value is None:
        return None
    try:
        count = int(value)
    except (TypeError, ValueError):
        return None
    if count < 0 or float(value) != count:
        return None
    return count


def usable_frequency_blocks(
    blocks: list[dict[str, Any]] | None,
    *,
    valid_key: str,
    count_key: str,
    group_bounds: GroupBounds,
    required_count_keys: Sequence[str] = (),
) -> list[dict[str, Any]]:
    """Behold gyldige blokker med endelig øktantall, TSS og fartsendring."""
    chosen: dict[str, dict[str, Any]] = {}
    anonymous: list[dict[str, Any]] = []
    for block in blocks or []:
        if block.get(valid_key) is not True:
            continue
        count = session_count(block.get(count_key))
        change = _finite_number(block.get("speed_change_pct"))
        tss = _finite_number(block.get("average_weekly_tss"))
        if count is None or change is None or tss is None or tss < 0:
            continue
        extras: dict[str, int] = {}
        missing_extra = False
        for extra_key in required_count_keys:
            extra = session_count(block.get(extra_key))
            if extra is None:
                missing_extra = True
                break
            extras[extra_key] = extra
        if missing_extra:
            continue
        group_id = frequency_group(count, group_bounds)
        if group_id is None:
            continue
        identity = _block_id(block)
        coverage = _finite_number(block.get("classification_coverage_pct"))
        row = {
            "id": identity,
            "count": count,
            "change": change,
            "tss": tss,
            "coverage": coverage,
            "unknown": unknown_count(block),
            "group_id": group_id,
            "extras": extras,
        }
        if identity is None:
            anonymous.append(row)
            continue
        if identity not in chosen:
            chosen[identity] = row
    usable = list(chosen.values()) + anonymous
    usable.sort(key=lambda row: (row["count"], row["id"] or ""))
    return usable


def empty_frequency_group(
    group_id: str,
    minimum: int,
    maximum: Optional[int],
    *,
    median_count_field: str,
    median_weekly_field: str,
    extra_median_fields: Sequence[ExtraMedian] = (),
) -> dict[str, Any]:
    group = {
        "group_id": group_id,
        "min_session_count": minimum,
        "max_session_count": maximum,
        "block_count": 0,
        median_count_field: None,
        median_weekly_field: None,
        "median_weekly_tss": None,
        "median_speed_change_pct": None,
        "mean_speed_change_pct": None,
        "q1_speed_change_pct": None,
        "q3_speed_change_pct": None,
        "min_speed_change_pct": None,
        "max_speed_change_pct": None,
        "improved_block_count": 0,
        "unchanged_block_count": 0,
        "declined_block_count": 0,
        "improvement_rate_pct": None,
        "median_classification_coverage_pct": None,
        "fully_classified_block_count": 0,
        "partially_classified_block_count": 0,
        "unknown_running_activity_count": 0,
        "block_ids": [],
        "data_quality": "NO_DATA",
        "quality_flags": [],
        "leave_one_out_median_min_pct": None,
        "leave_one_out_median_max_pct": None,
        "median_direction_stable": None,
    }
    for _source, field in extra_median_fields:
        group[field] = None
    return group


def classification_counts(rows: list[dict[str, Any]]) -> tuple[int, int, int]:
    fully = 0
    partial = 0
    unknown_total = 0
    for row in rows:
        unknown = row["unknown"]
        if unknown is None:
            continue
        unknown_total += unknown
        if unknown == 0:
            fully += 1
        else:
            partial += 1
    return fully, partial, unknown_total


def summarize_frequency_group(
    group_id: str,
    minimum: int,
    maximum: Optional[int],
    rows: list[dict[str, Any]],
    *,
    median_count_field: str,
    median_weekly_field: str,
    extra_median_fields: Sequence[ExtraMedian] = (),
    zero_unknown_flag: str,
    load_weeks: int = FREQUENCY_LOAD_WEEKS,
    minimum_comparison_group_size: int = FREQUENCY_MINIMUM_COMPARISON_GROUP_SIZE,
) -> dict[str, Any]:
    if not rows:
        return empty_frequency_group(
            group_id,
            minimum,
            maximum,
            median_count_field=median_count_field,
            median_weekly_field=median_weekly_field,
            extra_median_fields=extra_median_fields,
        )
    counts = [row["count"] for row in rows]
    changes = [row["change"] for row in rows]
    tss_values = [row["tss"] for row in rows]
    coverages = [row["coverage"] for row in rows if row["coverage"] is not None]
    improved = sum(1 for value in changes if value > 0)
    unchanged = sum(1 for value in changes if value == 0)
    declined = sum(1 for value in changes if value < 0)
    original_median = float(median(changes))
    median_count = float(median(counts))
    fully, partial, unknown_total = classification_counts(rows)
    quality = data_quality(len(rows))
    flags: list[str] = []
    if quality in {"SINGLE_OBSERVATION", "VERY_LIMITED", "LIMITED"}:
        flags.append(quality)
    leave_one_out: list[float] = []
    direction_stable: Optional[bool] = None
    if len(changes) >= minimum_comparison_group_size:
        for index in range(len(changes)):
            remaining = changes[:index] + changes[index + 1 :]
            leave_one_out.append(float(median(remaining)))
        direction_stable = all(_sign(value) == _sign(original_median) for value in leave_one_out)
        if direction_stable is False:
            flags.append("UNSTABLE_GROUP_MEDIAN")
    if group_id == "ZERO" and unknown_total > 0:
        flags.append(zero_unknown_flag)
    show_spread = len(changes) >= FREQUENCY_VERY_LIMITED_COUNT
    group = {
        "group_id": group_id,
        "min_session_count": minimum,
        "max_session_count": maximum,
        "block_count": len(rows),
        median_count_field: median_count,
        median_weekly_field: median_count / load_weeks,
        "median_weekly_tss": float(median(tss_values)),
        "median_speed_change_pct": original_median,
        "mean_speed_change_pct": sum(changes) / len(changes),
        "q1_speed_change_pct": _percentile(changes, 0.25) if show_spread else None,
        "q3_speed_change_pct": _percentile(changes, 0.75) if show_spread else None,
        "min_speed_change_pct": min(changes) if show_spread else None,
        "max_speed_change_pct": max(changes) if show_spread else None,
        "improved_block_count": improved,
        "unchanged_block_count": unchanged,
        "declined_block_count": declined,
        "improvement_rate_pct": 100.0 * improved / len(changes),
        "median_classification_coverage_pct": None if not coverages else float(median(coverages)),
        "fully_classified_block_count": fully,
        "partially_classified_block_count": partial,
        "unknown_running_activity_count": unknown_total,
        "block_ids": [row["id"] for row in rows if row["id"] is not None],
        "data_quality": quality,
        "quality_flags": flags,
        "leave_one_out_median_min_pct": None if not leave_one_out else min(leave_one_out),
        "leave_one_out_median_max_pct": None if not leave_one_out else max(leave_one_out),
        "median_direction_stable": direction_stable,
    }
    for source, field in extra_median_fields:
        group[field] = float(median([row["extras"][source] for row in rows]))
    return group


def compare_adjacent_frequency_groups(
    groups: list[dict[str, Any]],
    *,
    median_count_field: str,
    comparison_count_field: str,
    extra_comparison_fields: Sequence[tuple[str, str]] = (),
    minimum_comparison_group_size: int = FREQUENCY_MINIMUM_COMPARISON_GROUP_SIZE,
) -> list[dict[str, Any]]:
    comparisons: list[dict[str, Any]] = []
    for index in range(len(groups) - 1):
        left = groups[index]
        right = groups[index + 1]
        available = (
            left["block_count"] >= minimum_comparison_group_size
            and right["block_count"] >= minimum_comparison_group_size
        )
        if not available:
            continue
        flags: list[str] = []
        if left["median_direction_stable"] is False or right["median_direction_stable"] is False:
            flags.append("UNSTABLE_GROUP_MEDIAN")
        comparison = {
            "from_group": left["group_id"],
            "to_group": right["group_id"],
            comparison_count_field: right[median_count_field] - left[median_count_field],
            "median_speed_change_difference_pp": right["median_speed_change_pct"] - left["median_speed_change_pct"],
            "median_weekly_tss_difference": right["median_weekly_tss"] - left["median_weekly_tss"],
            "comparison_available": True,
            "quality_flags": flags,
        }
        for source, field in extra_comparison_fields:
            comparison[field] = right[source] - left[source]
        comparisons.append(comparison)
    return comparisons


def analyze_session_frequency_dose_response(
    valid_blocks: list[dict[str, Any]] | None,
    *,
    valid_key: str,
    count_key: str,
    group_bounds: GroupBounds,
    median_count_field: str,
    median_weekly_field: str,
    comparison_count_field: str,
    zero_unknown_flag: str,
    method: str,
    limitations: str,
    exposure_unit: str,
    extra_median_fields: Sequence[ExtraMedian] = (),
    extra_comparison_fields: Sequence[tuple[str, str]] = (),
) -> dict[str, Any]:
    """Grupper ferdigberegnede blokker etter fast øktfrekvens og oppsummer fartsendringen."""
    usable = usable_frequency_blocks(
        valid_blocks,
        valid_key=valid_key,
        count_key=count_key,
        group_bounds=group_bounds,
        required_count_keys=tuple(source for source, _field in extra_median_fields),
    )
    grouped = {group_id: [] for group_id, _minimum, _maximum in group_bounds}
    for row in usable:
        grouped[row["group_id"]].append(row)
    groups = [
        summarize_frequency_group(
            group_id,
            minimum,
            maximum,
            grouped[group_id],
            median_count_field=median_count_field,
            median_weekly_field=median_weekly_field,
            extra_median_fields=extra_median_fields,
            zero_unknown_flag=zero_unknown_flag,
        )
        for group_id, minimum, maximum in group_bounds
    ]
    comparisons = compare_adjacent_frequency_groups(
        groups,
        median_count_field=median_count_field,
        comparison_count_field=comparison_count_field,
        extra_comparison_fields=extra_comparison_fields,
    )
    populated = sum(1 for group in groups if group["block_count"] > 0)
    comparable = sum(
        1 for group in groups if group["block_count"] >= FREQUENCY_MINIMUM_COMPARISON_GROUP_SIZE
    )
    reasons: list[str] = []
    flags: list[str] = []
    for group in groups:
        for flag in group["quality_flags"]:
            if flag not in flags:
                flags.append(flag)
    if len(usable) < FREQUENCY_MINIMUM_BLOCKS:
        status = "INSUFFICIENT_DATA"
        reasons.append("INSUFFICIENT_BLOCKS")
    elif comparisons:
        status = "COMPARABLE_GROUPS"
    else:
        status = "DESCRIPTIVE_ONLY"
        reasons.append("NO_COMPARABLE_ADJACENT_GROUPS")
    return {
        "status": status,
        "method": method,
        "exposure_unit": exposure_unit,
        "valid_block_count": len(usable),
        "minimum_comparison_group_size": FREQUENCY_MINIMUM_COMPARISON_GROUP_SIZE,
        "populated_group_count": populated,
        "comparable_group_count": comparable,
        "groups": groups,
        "comparisons": comparisons,
        "quality_flags": flags,
        "quality_reasons": reasons,
        "limitations": limitations,
    }
