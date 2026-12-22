"""Samlet historisk evidens fra TSS-, terskel- og VO2-analysene.

Sammenstiller ferdige payloads. Teller unike blokker og unngår å behandle
samme 70-dagersblokk som uavhengig bekreftelse. Gir ingen anbefaling.
"""

from __future__ import annotations

import time
from datetime import date
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..storage import DataStorage
from .classified_session_basis import classify_running_activities, load_running_activities
from .load_dose_response_service import block_identity
from .load_speed_response_service import (
    ALLOWED_HISTORY_MONTHS,
    TARGET_HEART_RATES_BPM,
    load_speed_response,
)
from .threshold_speed_response_service import threshold_speed_response
from .vo2_speed_response_service import vo2_speed_response

ANALYSIS_TSS = "WEEKLY_TSS"
ANALYSIS_THRESHOLD = "THRESHOLD_FREQUENCY"
ANALYSIS_VO2 = "VO2_FREQUENCY"
ANALYSIS_IDS = (ANALYSIS_TSS, ANALYSIS_THRESHOLD, ANALYSIS_VO2)

STATUS_COMPLETE = "COMPLETE"
STATUS_PARTIAL = "PARTIAL"
STATUS_NO_EVIDENCE = "NO_EVIDENCE"
STATUS_INCOMPATIBLE = "INCOMPATIBLE"
STATUS_ERROR = "ERROR"

LIMITATIONS = (
    "Flere analyser kan bygge på de samme treningsperiodene. Unike blokker telles derfor i tillegg til antall analyser. "
    "Blokker med identiske utfall er ikke statistisk uavhengige bare fordi datoene er forskjellige. "
    "Samtidig forekomst av TSS-område og øktfrekvens er ikke dokumentasjon på selvstendig effekt av hver komponent. "
    "Fravær av et samvariasjonsflagg er ikke dokumentasjon på at samvariasjon mangler. "
    "Restitusjonsanalyser har andre enheter og perioder og inngår ikke som vekt i denne vurderingen. "
    "Resultatet er et historisk evidensgrunnlag, ikke en treningsanbefaling."
)

NOT_CHECKED_RECOVERY = {
    "status": "NOT_CHECKED",
    "note": "Restitusjonsdekning er ikke kontrollert i denne vurderingen. Manglende kontroll er ikke utilstrekkelig restitusjon.",
}


def _traceable(identity: Optional[str]) -> bool:
    return bool(identity) and not str(identity).startswith("index:")


def _period(payload: dict[str, Any]) -> tuple[Optional[str], Optional[str]]:
    nested = payload.get("analysis_period") or {}
    start = payload.get("start_date") or nested.get("start")
    end = payload.get("end_date") or nested.get("end")
    return (None if start is None else str(start), None if end is None else str(end))


def _outcome_index(payload: Optional[dict[str, Any]]) -> dict[str, Any]:
    indexed: dict[str, Any] = {}
    if not payload:
        return indexed
    for block in payload.get("blocks") or []:
        identity = block_identity(block)
        if not _traceable(identity):
            continue
        indexed[str(identity)] = block.get("speed_change_pct")
    return indexed


def _group_provenance(groups: list[dict[str, Any]], count_key: str) -> tuple[Optional[list[str]], bool]:
    """Returner kvalifiserte blokkidentiteter, eller None når proveniens mangler."""
    qualified = [group for group in groups if group.get("status") == "REPEATED_POSITIVE_HISTORY"]
    if not qualified:
        missing = any("block_ids" not in group for group in groups)
        return [], missing and bool(groups)
    identities: list[str] = []
    seen: set[str] = set()
    for group in qualified:
        if "block_ids" not in group or group.get("block_ids") is None:
            return None, True
        ids = [str(item) for item in group.get("block_ids") or []]
        expected = int(group.get(count_key) or 0)
        if len(ids) != expected or len(set(ids)) != len(ids) or any(not _traceable(item) for item in ids):
            return None, True
        for identity in ids:
            if identity not in seen:
                seen.add(identity)
                identities.append(identity)
    return identities, False


def _analysis_row(
    analysis_id: str,
    payload: Optional[dict[str, Any]],
    ranges: Optional[dict[str, Any]],
    *,
    count_key: str,
    error: Optional[str] = None,
) -> dict[str, Any]:
    if error:
        return {
            "analysis_id": analysis_id,
            "status": "ERROR",
            "original_status": None,
            "possible_block_count": None,
            "valid_block_count": None,
            "consistency_block_count": None,
            "qualified_group_count": None,
            "qualified_groups": [],
            "quality_flags": [],
            "quality_reasons": ["ANALYSIS_ERROR"],
            "limitations": "ANALYSIS_ERROR",
            "block_ids": None,
            "provenance_complete": False,
        }
    if payload is None or ranges is None:
        return {
            "analysis_id": analysis_id,
            "status": "UNAVAILABLE",
            "original_status": None,
            "possible_block_count": None,
            "valid_block_count": None,
            "consistency_block_count": None,
            "qualified_group_count": None,
            "qualified_groups": [],
            "quality_flags": [],
            "quality_reasons": ["ANALYSIS_UNAVAILABLE"],
            "limitations": None,
            "block_ids": None,
            "provenance_complete": False,
        }

    groups = list(ranges.get("groups") or [])
    block_ids, missing = _group_provenance(groups, count_key)
    consistency = 0
    qualified_groups = []
    for group in groups:
        group_count = int(group.get(count_key) or 0)
        consistency += group_count
        if group.get("status") != "REPEATED_POSITIVE_HISTORY":
            continue
        observed = {
            "group_id": group.get("group_id"),
            "block_count": group_count,
            "early_block_count": (group.get("early_period_summary") or {}).get("block_count"),
            "late_block_count": (group.get("late_period_summary") or {}).get("block_count"),
            "early_median_speed_change_pct": (group.get("early_period_summary") or {}).get("median_speed_change_pct"),
            "late_median_speed_change_pct": (group.get("late_period_summary") or {}).get("median_speed_change_pct"),
        }
        if analysis_id == ANALYSIS_TSS:
            observed["observed_min_weekly_tss"] = group.get("min_weekly_tss")
            observed["observed_max_weekly_tss"] = group.get("max_weekly_tss")
        else:
            observed["observed_min_session_count"] = group.get("observed_min_session_count")
            observed["observed_max_session_count"] = group.get("observed_max_session_count")
        qualified_groups.append(observed)

    original = ranges.get("status")
    if ranges.get("qualified_range_count"):
        status = "REPEATED_POSITIVE_HISTORY"
    elif any(group.get("status") == "NO_CLEAR_REPEATED_POSITIVE_HISTORY" for group in groups):
        status = "NO_CLEAR_REPEATED_POSITIVE_HISTORY"
    else:
        status = "INSUFFICIENT_DATA"

    return {
        "analysis_id": analysis_id,
        "status": status,
        "original_status": original,
        "possible_block_count": payload.get("possible_block_count"),
        "valid_block_count": payload.get("valid_block_count"),
        "consistency_block_count": consistency,
        "qualified_group_count": int(ranges.get("qualified_range_count") or 0),
        "qualified_groups": qualified_groups,
        "quality_flags": list(ranges.get("quality_flags") or []),
        "quality_reasons": list(ranges.get("quality_reasons") or []),
        "limitations": ranges.get("limitations"),
        "block_ids": block_ids,
        "provenance_complete": not missing and block_ids is not None,
        "exclusion_counts": payload.get("exclusion_counts") or ranges.get("exclusion_counts") or {},
    }


def _overlap(sets: dict[str, Optional[set[str]]]) -> dict[str, Any]:
    if any(value is None for value in sets.values()):
        return {
            "known": False,
            "reason": "MISSING_PROVENANCE",
            "membership_sum": None,
            "unique_block_count": None,
            "unique_counts": {key: None for key in ANALYSIS_IDS},
            "pairwise_shared_counts": None,
            "shared_by_all_three": None,
            "blocks_in_exactly_one": None,
            "blocks_in_exactly_two": None,
            "blocks_in_exactly_three": None,
        }
    concrete = {key: value or set() for key, value in sets.items()}
    union = set().union(*concrete.values()) if concrete else set()
    membership: dict[str, int] = {}
    for values in concrete.values():
        for identity in values:
            membership[identity] = membership.get(identity, 0) + 1
    pairs = {}
    for left, right in (
        (ANALYSIS_TSS, ANALYSIS_THRESHOLD),
        (ANALYSIS_TSS, ANALYSIS_VO2),
        (ANALYSIS_THRESHOLD, ANALYSIS_VO2),
    ):
        pairs[f"{left}__{right}"] = len(concrete[left] & concrete[right])
    return {
        "known": True,
        "reason": None,
        "membership_sum": sum(len(values) for values in concrete.values()),
        "unique_block_count": len(union),
        "unique_counts": {key: len(concrete[key]) for key in ANALYSIS_IDS},
        "pairwise_shared_counts": pairs,
        "shared_by_all_three": len(concrete[ANALYSIS_TSS] & concrete[ANALYSIS_THRESHOLD] & concrete[ANALYSIS_VO2]),
        "blocks_in_exactly_one": sum(1 for count in membership.values() if count == 1),
        "blocks_in_exactly_two": sum(1 for count in membership.values() if count == 2),
        "blocks_in_exactly_three": sum(1 for count in membership.values() if count == 3),
    }


def _co_occurrences(rows: list[dict[str, Any]], sets: dict[str, Optional[set[str]]]) -> Optional[list[dict[str, Any]]]:
    if any(value is None for value in sets.values()):
        return None
    membership: dict[str, dict[str, list[str]]] = {}
    for row in rows:
        analysis_id = row["analysis_id"]
        source_groups = row.get("_qualified_group_blocks") or []
        for group_id, ids in source_groups:
            for identity in ids:
                membership.setdefault(identity, {}).setdefault(analysis_id, []).append(group_id)
    grouped: dict[tuple[tuple[str, tuple[str, ...]], ...], int] = {}
    for analyses in membership.values():
        if len(analyses) < 2:
            continue
        key = tuple(sorted((analysis_id, tuple(group_ids)) for analysis_id, group_ids in analyses.items()))
        grouped[key] = grouped.get(key, 0) + 1
    result = []
    for key, count in sorted(grouped.items(), key=lambda item: (-item[1], item[0])):
        result.append(
            {
                "block_count": count,
                "observed_together": {analysis_id: list(group_ids) for analysis_id, group_ids in key},
            }
        )
    return result


def assemble_training_response_evidence(
    load_payload: Optional[dict[str, Any]],
    threshold_payload: Optional[dict[str, Any]],
    vo2_payload: Optional[dict[str, Any]],
    *,
    analysis_context: dict[str, Any],
    errors: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    errors = errors or {}
    rows = [
        _analysis_row(
            ANALYSIS_TSS,
            load_payload,
            None if load_payload is None else load_payload.get("individual_load_ranges"),
            count_key="block_count",
            error=errors.get(ANALYSIS_TSS),
        ),
        _analysis_row(
            ANALYSIS_THRESHOLD,
            threshold_payload,
            None if threshold_payload is None else threshold_payload.get("individual_frequency_ranges"),
            count_key="qualified_input_block_count",
            error=errors.get(ANALYSIS_THRESHOLD),
        ),
        _analysis_row(
            ANALYSIS_VO2,
            vo2_payload,
            None if vo2_payload is None else vo2_payload.get("individual_frequency_ranges"),
            count_key="qualified_input_block_count",
            error=errors.get(ANALYSIS_VO2),
        ),
    ]

    payloads = {
        ANALYSIS_TSS: load_payload,
        ANALYSIS_THRESHOLD: threshold_payload,
        ANALYSIS_VO2: vo2_payload,
    }
    reasons: list[str] = []
    incompatible = False
    expected_period = (analysis_context.get("start_date"), analysis_context.get("end_date"))
    for analysis_id, payload in payloads.items():
        if payload is None:
            continue
        if payload.get("as_of_date") not in (None, analysis_context.get("as_of_date")):
            incompatible = True
            reasons.append("INCOMPATIBLE_AS_OF_DATE")
        if payload.get("target_hr_bpm") not in (None, analysis_context.get("target_hr_bpm")):
            incompatible = True
            reasons.append("INCOMPATIBLE_TARGET_HR")
        if payload.get("months") not in (None, analysis_context.get("months")):
            incompatible = True
            reasons.append("INCOMPATIBLE_MONTHS")
        if _period(payload) != expected_period and all(expected_period):
            # Payloads expose start_date/end_date. Range payloads alone are not enough to invent a period.
            if payload.get("start_date") or payload.get("end_date"):
                if (str(payload.get("start_date")), str(payload.get("end_date"))) != (
                    str(expected_period[0]),
                    str(expected_period[1]),
                ):
                    incompatible = True
                    reasons.append("INCOMPATIBLE_PERIOD")
        ranges = payload.get("individual_load_ranges") or payload.get("individual_frequency_ranges") or {}
        range_period = ranges.get("analysis_period") or {}
        if range_period and expected_period[0] and (
            str(range_period.get("start")) != str(expected_period[0])
            or str(range_period.get("end")) != str(expected_period[1])
        ):
            incompatible = True
            reasons.append("INCOMPATIBLE_PERIOD")

    threshold_basis = analysis_context.get("threshold_classification_basis")
    vo2_basis = analysis_context.get("vo2_classification_basis")
    if threshold_basis is not None and vo2_basis is not None and threshold_basis != vo2_basis:
        incompatible = True
        reasons.append("INCOMPATIBLE_CLASSIFICATION_BASIS")

    outcomes = [_outcome_index(payload) for payload in payloads.values() if payload]
    identities = set()
    for indexed in outcomes:
        identities.update(indexed)
    for identity in identities:
        values = [indexed[identity] for indexed in outcomes if identity in indexed]
        if len(values) >= 2 and len(set(values)) > 1:
            incompatible = True
            reasons.append("CONFLICTING_BLOCK_OUTCOME")
            break

    for row, payload in zip(rows, (load_payload, threshold_payload, vo2_payload)):
        ranges = {}
        if payload:
            ranges = payload.get("individual_load_ranges") or payload.get("individual_frequency_ranges") or {}
        qualified_blocks = []
        for group in ranges.get("groups") or []:
            if group.get("status") == "REPEATED_POSITIVE_HISTORY" and group.get("block_ids") is not None:
                qualified_blocks.append((group.get("group_id"), [str(item) for item in group.get("block_ids") or []]))
        row["_qualified_group_blocks"] = qualified_blocks

    sets = {
        row["analysis_id"]: None if not row["provenance_complete"] else set(row["block_ids"] or [])
        for row in rows
    }
    if incompatible or any(row["status"] in {"ERROR", "UNAVAILABLE"} for row in rows):
        overlap = _overlap({key: None for key in ANALYSIS_IDS})
        if incompatible:
            overlap["reason"] = "INCOMPATIBLE_DATA"
        elif any(row["status"] == "ERROR" for row in rows):
            overlap["reason"] = "PARTIAL_TECHNICAL_ERROR"
        else:
            overlap["reason"] = "ANALYSIS_UNAVAILABLE"
        co_occurrences = None
    else:
        overlap = _overlap(sets)
        co_occurrences = _co_occurrences(rows, sets)

    for row in rows:
        row.pop("_qualified_group_blocks", None)

    available = [row for row in rows if row["status"] not in {"ERROR", "UNAVAILABLE"}]
    qualified_total = sum(int(row["qualified_group_count"] or 0) for row in available)
    if errors and not available:
        status = STATUS_ERROR
    elif incompatible:
        status = STATUS_INCOMPATIBLE
    elif len(available) < len(rows):
        status = STATUS_PARTIAL
    elif qualified_total == 0:
        status = STATUS_NO_EVIDENCE
    else:
        status = STATUS_COMPLETE

    if status == STATUS_NO_EVIDENCE:
        reasons.append("NO_QUALIFIED_GROUPS")
    flags = []
    for row in rows:
        for flag in row.get("quality_flags") or []:
            if flag not in flags:
                flags.append(flag)

    return {
        "status": status,
        "analysis_context": analysis_context,
        "analyses": rows,
        "evidence_overlap": overlap,
        "observed_co_occurrences": co_occurrences,
        "quality_reasons": list(dict.fromkeys(reasons)),
        "quality_flags": flags,
        "limitations": LIMITATIONS,
        "recovery_context": dict(NOT_CHECKED_RECOVERY),
    }


def training_response_evidence(
    db: Session,
    as_of: date,
    months: int = 36,
    target_hr_bpm: float = 150,
    storage: Optional[DataStorage] = None,
    use_fit_interval_fallback: bool = False,
    use_manual_session_reviews: bool = False,
) -> dict[str, Any]:
    if months not in ALLOWED_HISTORY_MONTHS:
        raise ValueError("months må være 3, 6, 12, 24 eller 36")
    if float(target_hr_bpm) not in TARGET_HEART_RATES_BPM:
        raise ValueError("target_hr_bpm må være 120, 130, 140, 150, 160 eller 170")

    started = time.perf_counter()
    errors: dict[str, str] = {}
    load_payload = None
    threshold_payload = None
    vo2_payload = None
    segment_load_count = 0
    daily_load_count = 0
    classification_count = 0
    try:
        load_payload = load_speed_response(db, as_of, months, target_hr_bpm)
        segment_load_count = 1
        daily_load_count = 1 if load_payload.get("blocks") else 0
        # load_speed_response always loads segment observations once, and daily TSS once when blocks exist.
    except Exception:  # noqa: BLE001 - partial evidence must not become a false zero
        db.rollback()
        errors[ANALYSIS_TSS] = "LOAD_ANALYSIS_FAILED"

    activities = None
    classifications = None
    shared_classification_failed = False
    if load_payload is not None:
        try:
            start = date.fromisoformat(load_payload["start_date"])
            end = date.fromisoformat(load_payload["end_date"])
            activities = load_running_activities(db, start, end) if load_payload.get("blocks") else []
            classifications = classify_running_activities(
                db,
                storage,
                activities,
                use_fit_interval_fallback=use_fit_interval_fallback,
                use_manual_session_reviews=use_manual_session_reviews,
                as_of_date=as_of,
            )
            classification_count = 1
        except Exception:  # noqa: BLE001
            db.rollback()
            shared_classification_failed = True
            errors[ANALYSIS_THRESHOLD] = "CLASSIFICATION_FAILED"
            errors[ANALYSIS_VO2] = "CLASSIFICATION_FAILED"

    basis = {
        "use_fit_interval_fallback": bool(use_fit_interval_fallback),
        "use_manual_session_reviews": bool(use_manual_session_reviews),
    }
    if load_payload is not None and not shared_classification_failed:
        try:
            threshold_payload = threshold_speed_response(
                db,
                as_of,
                months,
                target_hr_bpm,
                storage,
                use_fit_interval_fallback,
                use_manual_session_reviews,
                base=load_payload,
                activities=activities,
                classifications=classifications,
            )
        except Exception:  # noqa: BLE001
            db.rollback()
            errors[ANALYSIS_THRESHOLD] = "ANALYSIS_FAILED"
        try:
            vo2_payload = vo2_speed_response(
                db,
                as_of,
                months,
                target_hr_bpm,
                storage,
                use_fit_interval_fallback,
                use_manual_session_reviews,
                base=load_payload,
                activities=activities,
                classifications=classifications,
            )
        except Exception:  # noqa: BLE001
            db.rollback()
            errors[ANALYSIS_VO2] = "ANALYSIS_FAILED"
    elif load_payload is None:
        errors.setdefault(ANALYSIS_THRESHOLD, "LOAD_BASIS_UNAVAILABLE")
        errors.setdefault(ANALYSIS_VO2, "LOAD_BASIS_UNAVAILABLE")

    context = {
        "as_of_date": as_of.isoformat(),
        "target_hr_bpm": float(target_hr_bpm),
        "months": months,
        "start_date": None if load_payload is None else load_payload.get("start_date"),
        "end_date": None if load_payload is None else load_payload.get("end_date"),
        "reference_days": 21,
        "load_days": 28,
        "follow_up_days": 21,
        "threshold_classification_basis": basis,
        "vo2_classification_basis": basis,
    }
    payload = assemble_training_response_evidence(
        load_payload,
        threshold_payload,
        vo2_payload,
        analysis_context=context,
        errors=errors,
    )
    payload["calculation_seconds"] = round(time.perf_counter() - started, 4)
    payload["load_counts"] = {
        "segment_load_count": segment_load_count,
        "daily_load_count": daily_load_count,
        "classification_count": classification_count,
        "garmin_call_count": 0,
    }
    return payload
