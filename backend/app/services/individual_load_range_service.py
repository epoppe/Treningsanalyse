"""Historisk underbygde individuelle belastningsområder for ukentlig TSS.

Ren funksjon over ferdige gyldige blokker og eksisterende dose-respons.
Beregner ikke nye grupper, korrelasjoner eller treningsanbefalinger.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from statistics import median
from typing import Any, Optional

from .load_dose_response_service import GROUP_IDS, block_identity

RANGE_MINIMUM_GROUP_BLOCKS = 4
RANGE_MINIMUM_HALF_BLOCKS = 2

STATUS_REPEATED = "REPEATED_POSITIVE_HISTORY"
STATUS_NO_CLEAR = "NO_CLEAR_REPEATED_POSITIVE_HISTORY"
STATUS_INSUFFICIENT = "INSUFFICIENT_DATA"

VARIATION_FLAGS = {"LIMITED_LOAD_VARIATION"}

METHOD = (
    "Analysen bruker bare godkjente 70-dagersblokker og de eksisterende TSS-gruppene. "
    "Analyseperioden deles ved sitt kronologiske midtpunkt før utfall vurderes. "
    "En blokk hører til tidlig halvdel når belastningsperiodens sluttdato er på eller før midtpunktet, ellers til sen halvdel. "
    "Gruppegrensene endres ikke mellom halvdelene. "
    "En gruppe klassifiseres som gjentatt historisk fremgang bare når alle navngitte diagnostiske krav er oppfylt. "
    "Dette er en retrospektiv konsistenskontroll, ikke uavhengig prediktiv validering. "
    "Resultatet er ikke optimal belastning, trygg øvre grense eller anbefalt ukentlig TSS."
)
LIMITATIONS = (
    "Et belastningsområde med gjentatt historisk fremgang er ikke nødvendigvis optimalt, trygt eller anbefalt. "
    "Treningsinnhold, formnivå, temperatur, sesong, sykdom og restitusjon kan påvirke resultatene. "
    "Manglende søvn, HRV eller hvilepuls brukes ikke som dokumentasjon på negativ belastningseffekt. "
    "Restitusjonsdekningen vurderes separat og inngår ikke som vekt i denne klassifiseringen. "
    "Tersklene er konservative diagnostiske kriterier, ikke medisinske eller statistisk kalibrerte grenser."
)


def _parse_day(value: Any) -> Optional[date]:
    if isinstance(value, date):
        return value
    if not value:
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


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


def classify_repeated_history(
    *,
    block_count: int,
    early_count: int,
    late_count: int,
    group_median: Optional[float],
    early_median: Optional[float],
    late_median: Optional[float],
    improved_count: int,
    leave_one_out_min: Optional[float],
    prior_reasons: Optional[list[str]] = None,
) -> tuple[str, list[str]]:
    """Felles konsistenskrav for gjentatt historisk fremgang."""
    reasons = list(prior_reasons or [])
    if block_count < RANGE_MINIMUM_GROUP_BLOCKS:
        reasons.append("INSUFFICIENT_GROUP_BLOCKS")
    if early_count < RANGE_MINIMUM_HALF_BLOCKS or late_count < RANGE_MINIMUM_HALF_BLOCKS:
        reasons.append("INSUFFICIENT_TEMPORAL_COVERAGE")
    if reasons:
        return STATUS_INSUFFICIENT, reasons
    if group_median is None or group_median <= 0:
        reasons.append("NONPOSITIVE_GROUP_MEDIAN")
    if early_median is None or early_median <= 0:
        reasons.append("NONPOSITIVE_EARLY_MEDIAN")
    if late_median is None or late_median <= 0:
        reasons.append("NONPOSITIVE_LATE_MEDIAN")
    if improved_count * 2 <= block_count:
        reasons.append("MAJORITY_NOT_IMPROVED")
    if leave_one_out_min is None or leave_one_out_min <= 0:
        reasons.append("NONPOSITIVE_LEAVE_ONE_OUT")
    if reasons:
        return STATUS_NO_CLEAR, reasons
    return STATUS_REPEATED, reasons


def split_date_for(start: date, end: date) -> date:
    """Kronologisk midtpunkt for hele analyseperioden."""
    return start + timedelta(days=(end - start).days // 2)


def _half_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    changes = [float(row["speed_change_pct"]) for row in rows]
    load_starts = [str(row["load_start"]) for row in rows if row.get("load_start")]
    load_ends = [str(row["load_end"]) for row in rows if row.get("load_end")]
    return {
        "block_count": len(rows),
        "first_load_date": min(load_starts) if load_starts else None,
        "last_load_date": max(load_ends) if load_ends else None,
        "median_speed_change_pct": None if not changes else float(median(changes)),
        "improved_block_count": sum(1 for value in changes if value > 0),
        "unchanged_block_count": sum(1 for value in changes if value == 0),
        "declined_block_count": sum(1 for value in changes if value < 0),
    }


def _leave_one_out_min(changes: list[float]) -> Optional[float]:
    if len(changes) < 2:
        return None
    values = []
    for index in range(len(changes)):
        remaining = changes[:index] + changes[index + 1 :]
        values.append(float(median(remaining)))
    return min(values)


def _index_blocks(valid_blocks: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for block in valid_blocks or []:
        identity = block_identity(block)
        if identity is None or identity in indexed:
            continue
        indexed[identity] = block
    return indexed


def _matched_rows(group: dict[str, Any], indexed: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for identity in group.get("block_ids") or []:
        key = str(identity)
        if key in seen or key not in indexed:
            continue
        seen.add(key)
        rows.append(indexed[key])
    return rows


def _group_result(
    group: dict[str, Any],
    rows: list[dict[str, Any]],
    split: date,
    *,
    dose_valid: bool,
    variation_blocked: bool,
) -> dict[str, Any]:
    early: list[dict[str, Any]] = []
    late: list[dict[str, Any]] = []
    dated: list[dict[str, Any]] = []
    for block in rows:
        load_end = _parse_day(block.get("load_end"))
        change = _finite(block.get("speed_change_pct"))
        tss = _finite(block.get("average_weekly_tss"))
        if load_end is None or change is None or tss is None or tss < 0:
            continue
        identity = block_identity(block)
        row = {
            "identity": identity if identity and not str(identity).startswith("index:") else None,
            "speed_change_pct": change,
            "average_weekly_tss": tss,
            "load_start": block.get("load_start"),
            "load_end": block.get("load_end"),
        }
        dated.append(row)
        if load_end <= split:
            early.append(row)
        else:
            late.append(row)

    changes = [float(row["speed_change_pct"]) for row in dated]
    tss_values = [float(row["average_weekly_tss"]) for row in dated]
    early_summary = _half_summary(early)
    late_summary = _half_summary(late)
    group_median = None if not changes else float(median(changes))
    expected_ids = [str(item) for item in (group.get("block_ids") or [])]
    membership_unchanged = (
        len(dated) == len(set(expected_ids))
        and len(set(expected_ids)) == len(expected_ids)
        and len(rows) == len(dated)
    )
    existing_loo = _finite(group.get("leave_one_out_median_min_pct"))
    if membership_unchanged and existing_loo is not None:
        loo_min = existing_loo
    else:
        loo_min = _leave_one_out_min(changes)
    improved = sum(1 for value in changes if value > 0)
    prior: list[str] = []
    if not dose_valid:
        prior.append("INSUFFICIENT_DOSE_RESPONSE")
    if variation_blocked:
        prior.append("LIMITED_LOAD_VARIATION")
    status, reasons = classify_repeated_history(
        block_count=len(dated),
        early_count=early_summary["block_count"],
        late_count=late_summary["block_count"],
        group_median=group_median,
        early_median=early_summary["median_speed_change_pct"],
        late_median=late_summary["median_speed_change_pct"],
        improved_count=improved,
        leave_one_out_min=loo_min,
        prior_reasons=prior,
    )

    return {
        "group_id": group.get("group_id"),
        "status": status,
        "block_count": len(dated),
        "min_weekly_tss": None if not tss_values else min(tss_values),
        "max_weekly_tss": None if not tss_values else max(tss_values),
        "median_weekly_tss": None if not tss_values else float(median(tss_values)),
        "median_speed_change_pct": group_median,
        "improved_block_count": improved,
        "leave_one_out_median_min_pct": loo_min,
        "early_period_summary": early_summary,
        "late_period_summary": late_summary,
        "quality_reasons": reasons,
        "block_ids": [row["identity"] for row in dated if row.get("identity")],
    }


def analyze_individual_load_ranges(
    valid_blocks: list[dict[str, Any]] | None,
    dose_response: dict[str, Any] | None,
    analysis_period: dict[str, Any],
) -> dict[str, Any]:
    start = _parse_day(analysis_period.get("start") or analysis_period.get("start_date"))
    end = _parse_day(analysis_period.get("end") or analysis_period.get("end_date"))
    if start is None or end is None or end < start:
        raise ValueError("analysis_period må ha start og end")
    split = split_date_for(start, end)
    dose = dose_response or {}
    dose_valid = dose.get("status") == "VALID"
    flags = list(dose.get("quality_flags") or [])
    dose_reasons = list(dose.get("quality_reasons") or [])
    variation_blocked = bool(VARIATION_FLAGS.intersection(flags) or VARIATION_FLAGS.intersection(dose_reasons))
    indexed = _index_blocks(valid_blocks)
    groups: list[dict[str, Any]] = []
    if dose_valid:
        by_id = {group.get("group_id"): group for group in dose.get("groups") or []}
        for group_id in GROUP_IDS:
            group = by_id.get(group_id)
            if not group:
                continue
            groups.append(
                _group_result(
                    group,
                    _matched_rows(group, indexed),
                    split,
                    dose_valid=True,
                    variation_blocked=variation_blocked,
                )
            )

    qualified = [group["group_id"] for group in groups if group["status"] == STATUS_REPEATED]
    reasons: list[str] = []
    if not dose_valid:
        reasons.extend(dose_reasons or ["INSUFFICIENT_DOSE_RESPONSE"])
    if variation_blocked and "LIMITED_LOAD_VARIATION" not in reasons:
        reasons.append("LIMITED_LOAD_VARIATION")
    if dose_valid and not qualified:
        reasons.append("NO_QUALIFIED_RANGE")

    status = STATUS_INSUFFICIENT
    if dose_valid and not variation_blocked and groups:
        if qualified or any(group["status"] != STATUS_INSUFFICIENT for group in groups):
            status = "VALID"

    return {
        "status": status,
        "valid_block_count": len(indexed),
        "analysis_period": {
            "start": start.isoformat(),
            "end": end.isoformat(),
        },
        "split_date": split.isoformat(),
        "qualified_range_count": len(qualified),
        "groups": groups,
        "qualified_range_ids": qualified,
        "quality_reasons": reasons,
        "quality_flags": flags,
        "method": METHOD,
        "limitations": LIMITATIONS,
        "parameters": {
            "minimum_group_blocks": RANGE_MINIMUM_GROUP_BLOCKS,
            "minimum_half_blocks": RANGE_MINIMUM_HALF_BLOCKS,
            "requires_positive_median_in_both_halves": True,
            "requires_strictly_positive_group_median": True,
            "requires_majority_improved": True,
            "requires_strictly_positive_leave_one_out_median": True,
            "split_rule": "load_end_on_or_before_split_date",
            "retrospective_consistency_check": True,
            "predictive_validation": False,
        },
    }
