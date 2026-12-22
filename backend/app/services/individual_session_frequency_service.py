"""Historisk underbygde individuelle frekvenser for terskel- og VO2-økter.

Ren funksjon over ferdige analyseblokker og eksisterende frekvensgrupper.
Beregner ikke nye gruppegrenser, korrelasjoner eller treningsanbefalinger.
"""

from __future__ import annotations

import math
from datetime import date
from statistics import median
from typing import Any, Optional, Sequence

from .individual_load_range_service import (
    RANGE_MINIMUM_GROUP_BLOCKS,
    RANGE_MINIMUM_HALF_BLOCKS,
    STATUS_INSUFFICIENT,
    STATUS_REPEATED,
    _finite,
    _leave_one_out_min,
    _parse_day,
    classify_repeated_history,
    split_date_for,
)
from .load_dose_response_service import block_identity
from .session_frequency_dose_response import GroupBounds, frequency_group, session_count
from .threshold_dose_response_service import GROUP_BOUNDS as THRESHOLD_GROUP_BOUNDS
from .threshold_dose_response_service import GROUP_IDS as THRESHOLD_GROUP_IDS
from .vo2_dose_response_service import GROUP_BOUNDS as VO2_GROUP_BOUNDS
from .vo2_dose_response_service import GROUP_IDS as VO2_GROUP_IDS

FULL_CLASSIFICATION_COVERAGE_PCT = 100.0
LOAD_WEEKS = 4

CONFOUNDING_FLAGS = {
    "HIGH_LOAD_CONFOUNDING_RISK",
    "HIGH_THRESHOLD_CONFOUNDING_RISK",
    "HISTORICAL_CLASSIFICATION_UNCERTAIN",
    "ZERO_THRESHOLD_WITH_UNKNOWN_ACTIVITIES",
    "ZERO_VO2_WITH_UNKNOWN_ACTIVITIES",
}

METHOD = (
    "Konsistenskontrollen bruker de eksisterende frekvensgruppene og bare blokker med dokumentert full klassifisering. "
    "Analyseperioden deles ved sitt kronologiske midtpunkt før utfall vurderes. "
    "En blokk hører til tidlig halvdel når belastningsperiodens sluttdato er på eller før midtpunktet, ellers til sen halvdel. "
    "Gruppegrensene er de samme i begge halvdeler. "
    "Median og leave-one-out beregnes på det fullt klassifiserte utvalget. "
    "Dette er en retrospektiv konsistenskontroll, ikke uavhengig prediktiv validering. "
    "Resultatet er ikke optimal øktfrekvens eller anbefalt ukerytme."
)
LIMITATIONS = (
    "Et positivt resultat betyr bare at fremgang har vært gjentatt i blokker med den aktuelle øktfrekvensen. "
    "Det betyr ikke at øktfrekvensen i seg selv ga fremgangen. "
    "Samlet treningsbelastning, terskeløkter, treningsinnhold, formnivå, temperatur, sesong, sykdom og restitusjon kan påvirke resultatene. "
    "Fravær av et samvariasjonsflagg er ikke dokumentasjon på en isolert effekt. "
    "DESCRIPTIVE_ONLY kan støtte konsistens innen én gruppe, men dokumenterer ikke forskjell mellom grupper. "
    "Null identifiserte økter med ukjente aktiviteter er ikke dokumentert fravær. "
    "Tersklene er de samme konservative diagnostiske kriteriene som for ukentlig TSS, ikke medisinske eller statistisk kalibrerte grenser."
)


def _traceable_identity(block: dict[str, Any]) -> Optional[str]:
    identity = block_identity(block)
    if identity is None or identity.startswith("index:"):
        return None
    if not block.get("start_date") or not block.get("end_date"):
        return None
    return identity


def _integer_count(value: Any) -> Optional[int]:
    if isinstance(value, bool) or value is None:
        return None
    return session_count(value)


def _coverage_conflict(block: dict[str, Any], unknown: Optional[int], coverage: Optional[float]) -> bool:
    running = _integer_count(block.get("running_activity_count"))
    classified = _integer_count(block.get("classified_running_activity_count"))
    if running is None or classified is None or unknown is None or coverage is None:
        return False
    if classified + unknown != running:
        return True
    expected = None if running == 0 else 100.0 * classified / running
    if expected is None:
        return coverage != FULL_CLASSIFICATION_COVERAGE_PCT
    return abs(expected - coverage) > 1e-6


def _exclusion_reason(
    block: dict[str, Any],
    *,
    valid_key: str,
    count_key: str,
    group_id: str,
    group_bounds: GroupBounds,
    require_threshold_count: bool,
) -> Optional[str]:
    if block.get(valid_key) is not True:
        return "INVALID_BLOCK"
    count = _integer_count(block.get(count_key))
    if count is None:
        return "INVALID_SESSION_COUNT"
    if frequency_group(count, group_bounds) != group_id:
        return "GROUP_MISMATCH"
    if require_threshold_count and _integer_count(block.get("threshold_session_count")) is None:
        return "INVALID_THRESHOLD_SESSION_COUNT"
    unknown = _integer_count(block.get("unknown_running_activity_count"))
    coverage = _finite(block.get("classification_coverage_pct"))
    if unknown is None or coverage is None:
        return "MISSING_CLASSIFICATION_COVERAGE"
    if _coverage_conflict(block, unknown, coverage):
        return "CONFLICTING_CLASSIFICATION_COVERAGE"
    if unknown != 0 or not math.isclose(coverage, FULL_CLASSIFICATION_COVERAGE_PCT, abs_tol=1e-6):
        return "INCOMPLETE_CLASSIFICATION"
    if (
        _parse_day(block.get("start_date")) is None
        or _parse_day(block.get("end_date")) is None
        or _parse_day(block.get("load_start")) is None
        or _parse_day(block.get("load_end")) is None
    ):
        return "INVALID_DATES"
    tss = _finite(block.get("average_weekly_tss"))
    change = _finite(block.get("speed_change_pct"))
    if tss is None or tss < 0 or change is None:
        return "INCOMPLETE_LOAD_OR_OUTCOME"
    return None


def _half_summary(rows: list[dict[str, Any]], *, include_threshold: bool) -> dict[str, Any]:
    changes = [float(row["speed_change_pct"]) for row in rows]
    counts = [int(row["session_count"]) for row in rows]
    tss_values = [float(row["average_weekly_tss"]) for row in rows]
    load_starts = [str(row["load_start"]) for row in rows if row.get("load_start")]
    load_ends = [str(row["load_end"]) for row in rows if row.get("load_end")]
    summary = {
        "block_count": len(rows),
        "observed_min_session_count": None if not counts else min(counts),
        "observed_max_session_count": None if not counts else max(counts),
        "median_session_count": None if not counts else float(median(counts)),
        "median_weekly_tss": None if not tss_values else float(median(tss_values)),
        "median_speed_change_pct": None if not changes else float(median(changes)),
        "improved_block_count": sum(1 for value in changes if value > 0),
        "unchanged_block_count": sum(1 for value in changes if value == 0),
        "declined_block_count": sum(1 for value in changes if value < 0),
        "first_load_date": min(load_starts) if load_starts else None,
        "last_load_date": max(load_ends) if load_ends else None,
    }
    if include_threshold:
        threshold_counts = [int(row["threshold_session_count"]) for row in rows]
        summary["median_threshold_session_count"] = (
            None if not threshold_counts else float(median(threshold_counts))
        )
    return summary


def _index_blocks(blocks: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for block in blocks or []:
        identity = block_identity(block)
        if identity is None or identity in indexed:
            continue
        indexed[identity] = block
    return indexed


def _group_result(
    group: dict[str, Any],
    indexed: dict[str, dict[str, Any]],
    split: date,
    *,
    valid_key: str,
    count_key: str,
    group_bounds: GroupBounds,
    include_threshold: bool,
    dose_insufficient: bool,
    confounding_warnings: list[str],
) -> tuple[dict[str, Any], dict[str, int], int]:
    exclusions: dict[str, int] = {}
    qualified: list[dict[str, Any]] = []
    seen: set[str] = set()
    original_ids = [str(item) for item in (group.get("block_ids") or [])]
    missing_ids = max(int(group.get("block_count") or 0) - len(set(original_ids)), 0)
    if missing_ids:
        exclusions["MISSING_BLOCK_IDENTITY"] = missing_ids
    for identity in original_ids:
        if identity.startswith("index:"):
            exclusions["MISSING_BLOCK_IDENTITY"] = exclusions.get("MISSING_BLOCK_IDENTITY", 0) + 1
            continue
        if identity in seen:
            exclusions["DUPLICATE_BLOCK_IDENTITY"] = exclusions.get("DUPLICATE_BLOCK_IDENTITY", 0) + 1
            continue
        seen.add(identity)
        block = indexed.get(identity)
        if block is None:
            exclusions["UNKNOWN_BLOCK_IDENTITY"] = exclusions.get("UNKNOWN_BLOCK_IDENTITY", 0) + 1
            continue
        if _traceable_identity(block) is None:
            exclusions["MISSING_BLOCK_IDENTITY"] = exclusions.get("MISSING_BLOCK_IDENTITY", 0) + 1
            continue
        reason = _exclusion_reason(
            block,
            valid_key=valid_key,
            count_key=count_key,
            group_id=str(group.get("group_id")),
            group_bounds=group_bounds,
            require_threshold_count=include_threshold,
        )
        if reason:
            exclusions[reason] = exclusions.get(reason, 0) + 1
            continue
        qualified.append(
            {
                "identity": identity,
                "session_count": int(session_count(block.get(count_key)) or 0),
                "threshold_session_count": _integer_count(block.get("threshold_session_count")),
                "average_weekly_tss": float(block["average_weekly_tss"]),
                "speed_change_pct": float(block["speed_change_pct"]),
                "load_start": block.get("load_start"),
                "load_end": block.get("load_end"),
            }
        )

    early = [row for row in qualified if (_parse_day(row["load_end"]) or split) <= split]
    late = [row for row in qualified if (_parse_day(row["load_end"]) or split) > split]
    changes = [float(row["speed_change_pct"]) for row in qualified]
    counts = [int(row["session_count"]) for row in qualified]
    tss_values = [float(row["average_weekly_tss"]) for row in qualified]
    early_summary = _half_summary(early, include_threshold=include_threshold)
    late_summary = _half_summary(late, include_threshold=include_threshold)
    group_median = None if not changes else float(median(changes))
    loo_min = _leave_one_out_min(changes)
    improved = sum(1 for value in changes if value > 0)
    prior = ["INSUFFICIENT_DOSE_RESPONSE"] if dose_insufficient else []
    status, reasons = classify_repeated_history(
        block_count=len(qualified),
        early_count=early_summary["block_count"],
        late_count=late_summary["block_count"],
        group_median=group_median,
        early_median=early_summary["median_speed_change_pct"],
        late_median=late_summary["median_speed_change_pct"],
        improved_count=improved,
        leave_one_out_min=loo_min,
        prior_reasons=prior,
    )
    warnings = list(confounding_warnings)
    for flag in group.get("quality_flags") or []:
        if flag not in warnings:
            warnings.append(flag)
    result = {
        "group_id": group.get("group_id"),
        "status": status,
        "original_block_count": int(group.get("block_count") or 0),
        "qualified_input_block_count": len(qualified),
        "observed_min_session_count": None if not counts else min(counts),
        "observed_max_session_count": None if not counts else max(counts),
        "median_session_count": None if not counts else float(median(counts)),
        "median_sessions_per_week": None if not counts else float(median(counts)) / LOAD_WEEKS,
        "median_weekly_tss": None if not tss_values else float(median(tss_values)),
        "median_speed_change_pct": group_median,
        "leave_one_out_median_min_pct": loo_min,
        "early_period_summary": early_summary,
        "late_period_summary": late_summary,
        "quality_reasons": reasons,
        "quality_flags": warnings,
        "block_ids": [row["identity"] for row in qualified],
    }
    if include_threshold:
        threshold_counts = [
            int(row["threshold_session_count"])
            for row in qualified
            if row["threshold_session_count"] is not None
        ]
        result["median_threshold_session_count"] = (
            None if not threshold_counts else float(median(threshold_counts))
        )
    return result, exclusions, len(qualified)


def analyze_individual_session_frequencies(
    blocks: list[dict[str, Any]] | None,
    dose_response: dict[str, Any] | None,
    analysis_period: dict[str, Any],
    *,
    valid_key: str,
    count_key: str,
    group_bounds: GroupBounds,
    group_ids: Sequence[str],
    exposure_unit: str,
    include_threshold_context: bool = False,
    quality_flags: Optional[list[str]] = None,
    quality_reasons: Optional[list[str]] = None,
) -> dict[str, Any]:
    start = _parse_day(analysis_period.get("start") or analysis_period.get("start_date"))
    end = _parse_day(analysis_period.get("end") or analysis_period.get("end_date"))
    if start is None or end is None or end < start:
        raise ValueError("analysis_period må ha start og end")
    split = split_date_for(start, end)
    dose = dose_response or {}
    dose_status = dose.get("status")
    dose_insufficient = dose_status not in {"DESCRIPTIVE_ONLY", "COMPARABLE_GROUPS"}
    indexed = _index_blocks(blocks)
    flags = list(quality_flags or [])
    for flag in dose.get("quality_flags") or []:
        if flag not in flags:
            flags.append(flag)
    warnings = [flag for flag in flags if flag in CONFOUNDING_FLAGS]
    for reason in quality_reasons or []:
        if reason in CONFOUNDING_FLAGS and reason not in warnings:
            warnings.append(reason)
            if reason not in flags:
                flags.append(reason)

    by_id = {group.get("group_id"): group for group in dose.get("groups") or []}
    groups = []
    exclusion_counts: dict[str, int] = {}
    qualified_total = 0
    original_total = 0
    for group_id in group_ids:
        group = by_id.get(group_id) or {
            "group_id": group_id,
            "block_count": 0,
            "block_ids": [],
            "quality_flags": [],
        }
        result, exclusions, qualified_count = _group_result(
            group,
            indexed,
            split,
            valid_key=valid_key,
            count_key=count_key,
            group_bounds=group_bounds,
            include_threshold=include_threshold_context,
            dose_insufficient=dose_insufficient,
            confounding_warnings=warnings,
        )
        groups.append(result)
        original_total += result["original_block_count"]
        qualified_total += qualified_count
        for reason, count in exclusions.items():
            exclusion_counts[reason] = exclusion_counts.get(reason, 0) + count

    qualified_ids = [group["group_id"] for group in groups if group["status"] == STATUS_REPEATED]
    reasons = list(quality_reasons or [])
    if dose_insufficient:
        for reason in dose.get("quality_reasons") or ["INSUFFICIENT_DOSE_RESPONSE"]:
            if reason not in reasons:
                reasons.append(reason)
    if not qualified_ids and "NO_QUALIFIED_FREQUENCY" not in reasons:
        reasons.append("NO_QUALIFIED_FREQUENCY")

    status = STATUS_INSUFFICIENT
    if not dose_insufficient and (
        qualified_ids or any(group["status"] != STATUS_INSUFFICIENT for group in groups)
    ):
        status = "VALID"

    excluded = max(original_total - qualified_total, 0)
    return {
        "status": status,
        "exposure_unit": exposure_unit,
        "analysis_period": {"start": start.isoformat(), "end": end.isoformat()},
        "split_date": split.isoformat(),
        "valid_block_count": int(dose.get("valid_block_count") or 0),
        "fully_classified_block_count": qualified_total,
        "excluded_block_count": excluded,
        "exclusion_counts": dict(sorted(exclusion_counts.items())),
        "groups": groups,
        "qualified_range_ids": qualified_ids,
        "qualified_range_count": len(qualified_ids),
        "quality_reasons": reasons,
        "quality_flags": flags,
        "method": METHOD,
        "limitations": LIMITATIONS,
        "parameters": {
            "minimum_group_blocks": RANGE_MINIMUM_GROUP_BLOCKS,
            "minimum_half_blocks": RANGE_MINIMUM_HALF_BLOCKS,
            "full_classification_coverage_pct": FULL_CLASSIFICATION_COVERAGE_PCT,
            "requires_zero_unknown_running_activities": True,
            "requires_positive_median_in_both_halves": True,
            "requires_strictly_positive_group_median": True,
            "requires_majority_improved": True,
            "requires_strictly_positive_leave_one_out_median": True,
            "leave_one_out_population": "fully_classified_group_blocks",
            "split_rule": "load_end_on_or_before_split_date",
            "sessions_per_week_divisor": LOAD_WEEKS,
            "retrospective_consistency_check": True,
            "predictive_validation": False,
            "dose_status": dose_status,
        },
    }


def analyze_threshold_individual_frequencies(
    blocks: list[dict[str, Any]] | None,
    dose_response: dict[str, Any] | None,
    analysis_period: dict[str, Any],
    *,
    quality_flags: Optional[list[str]] = None,
    quality_reasons: Optional[list[str]] = None,
) -> dict[str, Any]:
    return analyze_individual_session_frequencies(
        blocks,
        dose_response,
        analysis_period,
        valid_key="threshold_valid",
        count_key="threshold_session_count",
        group_bounds=THRESHOLD_GROUP_BOUNDS,
        group_ids=THRESHOLD_GROUP_IDS,
        exposure_unit="threshold_sessions_per_28_days",
        quality_flags=quality_flags,
        quality_reasons=quality_reasons,
    )


def analyze_vo2_individual_frequencies(
    blocks: list[dict[str, Any]] | None,
    dose_response: dict[str, Any] | None,
    analysis_period: dict[str, Any],
    *,
    quality_flags: Optional[list[str]] = None,
    quality_reasons: Optional[list[str]] = None,
) -> dict[str, Any]:
    return analyze_individual_session_frequencies(
        blocks,
        dose_response,
        analysis_period,
        valid_key="vo2_valid",
        count_key="vo2_session_count",
        group_bounds=VO2_GROUP_BOUNDS,
        group_ids=VO2_GROUP_IDS,
        exposure_unit="vo2_sessions_per_28_days",
        include_threshold_context=True,
        quality_flags=quality_flags,
        quality_reasons=quality_reasons,
    )
