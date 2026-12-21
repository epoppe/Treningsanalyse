"""Dekningsdiagnostikk for historisk tid nær terskelpuls.

Bygger bare på målinger og tidsseriestatus som analysen allerede har hentet.
Ingen ny FIT-innlesing, ingen ekstra databaseoppslag og ingen reparasjon.
"""

from __future__ import annotations

from calendar import monthrange
from datetime import date
from typing import Any, Optional

from .activity_time import local_date_from_utc

TECHNICAL_FIT_STATUSES = frozenset({"processing_error", "missing_columns"})
FIT_UNAVAILABLE_STATUSES = frozenset(
    {
        "file_missing",
        "activity_not_found",
        "invalid_activity_id",
        "empty_timeseries",
        "unavailable",
    }
)

REASON_ORDER = (
    "FIT_FILE_MISSING",
    "FIT_ACTIVITY_NOT_FOUND",
    "FIT_UNAVAILABLE",
    "FIT_PROCESSING_ERROR",
    "INVALID_ACTIVITY_ID",
    "EMPTY_FIT_TIMESERIES",
    "MISSING_HR_TIMESERIES",
    "MISSING_HISTORICAL_LT2",
    "INVALID_LT2",
    "MISSING_ACTIVITY_DURATION",
    "LOW_HR_COVERAGE",
    "UNCERTAIN_DURATION",
    "SIGNIFICANT_DATA_GAPS",
    "DURATION_MISMATCH",
)

MATRIX_KEYS = (
    "fit_and_valid_lt2",
    "fit_without_valid_lt2",
    "no_fit_with_valid_lt2",
    "no_fit_without_valid_lt2",
    "unresolved_fit_status",
)

COVERAGE_DENOMINATORS = {
    "fit_coverage_pct": "total_running_activity_count",
    "historical_lt2_coverage_pct": "total_running_activity_count",
    "usable_measurement_coverage_pct": "total_running_activity_count",
    "monthly_fit_coverage_pct": "running_activity_count for the same month",
    "monthly_historical_lt2_coverage_pct": "running_activity_count for the same month",
    "monthly_usable_measurement_coverage_pct": "running_activity_count for the same month",
}


def fit_status_is_technical(status: Optional[str]) -> bool:
    return status in TECHNICAL_FIT_STATUSES


def fit_reason_for_status(status: Optional[str], fit_available: bool) -> Optional[str]:
    if fit_available:
        return None
    if status == "file_missing":
        return "FIT_FILE_MISSING"
    if status == "activity_not_found":
        return "FIT_ACTIVITY_NOT_FOUND"
    if status == "invalid_activity_id":
        return "INVALID_ACTIVITY_ID"
    if status == "empty_timeseries":
        return "EMPTY_FIT_TIMESERIES"
    if status in TECHNICAL_FIT_STATUSES:
        return "FIT_PROCESSING_ERROR"
    return "FIT_UNAVAILABLE"


def ordered_reasons(reasons: list[str]) -> list[str]:
    unique = list(dict.fromkeys(reason for reason in reasons if reason))
    rank = {reason: index for index, reason in enumerate(REASON_ORDER)}
    return sorted(unique, key=lambda reason: (rank.get(reason, len(REASON_ORDER)), reason))


def coverage_pct(numerator: int, denominator: int) -> Optional[float]:
    if denominator <= 0:
        return None
    return 100.0 * numerator / denominator


def matrix_category(measurement: dict[str, Any]) -> str:
    if measurement.get("fit_technical_error"):
        return "unresolved_fit_status"
    fit_available = bool(measurement.get("fit_available"))
    lt2_valid = bool(measurement.get("historical_lt2_valid"))
    if fit_available and lt2_valid:
        return "fit_and_valid_lt2"
    if fit_available:
        return "fit_without_valid_lt2"
    if lt2_valid:
        return "no_fit_with_valid_lt2"
    return "no_fit_without_valid_lt2"


def historical_lt2_dates(history: list[Any], as_of: date) -> tuple[Optional[str], Optional[str]]:
    """Første og siste LT2-observasjon på eller før analysens referansedato."""
    observed: list[date] = []
    for row in history:
        instant = getattr(row, "observed_at", None)
        heart_rate = getattr(row, "lactate_threshold_heart_rate", None)
        if instant is None or heart_rate is None:
            continue
        observed_day = local_date_from_utc(instant)
        if observed_day <= as_of:
            observed.append(observed_day)
    if not observed:
        return None, None
    return min(observed).isoformat(), max(observed).isoformat()


def _month_end(month: str) -> date:
    year, month_number = (int(part) for part in month.split("-"))
    return date(year, month_number, monthrange(year, month_number)[1])


def monthly_coverage(
    measurements: list[dict[str, Any]],
    load_days: set[date],
) -> list[dict[str, Any]]:
    """Måneder som faktisk har analyserte løpeturer i belastningsperiodene."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for measurement in measurements:
        month = str(measurement["local_date"])[:7]
        grouped.setdefault(month, []).append(measurement)

    rows = []
    for month in sorted(grouped):
        items = grouped[month]
        total = len(items)
        fit_count = sum(1 for item in items if item.get("fit_available"))
        lt2_count = sum(1 for item in items if item.get("historical_lt2_valid"))
        usable_count = sum(1 for item in items if item.get("measurement_usable"))
        technical_count = sum(1 for item in items if item.get("fit_technical_error"))
        month_start = date.fromisoformat(f"{month}-01")
        month_end = _month_end(month)
        covered_days = {day for day in load_days if month_start <= day <= month_end}
        full_month_days = month_end.day
        rows.append(
            {
                "month": month,
                "running_activity_count": total,
                "fit_available_count": fit_count,
                "historical_lt2_available_count": lt2_count,
                "usable_measurement_count": usable_count,
                "fit_coverage_pct": coverage_pct(fit_count, total),
                "historical_lt2_coverage_pct": coverage_pct(lt2_count, total),
                "usable_measurement_coverage_pct": coverage_pct(usable_count, total),
                "technical_error_count": technical_count,
                "partial_month": len(covered_days) < full_month_days,
                "scope": "load_periods_only",
            }
        )
    return rows


def _block_has_technical_error(block: dict[str, Any], measurements: dict[str, dict[str, Any]]) -> bool:
    start = date.fromisoformat(block["load_start"])
    end = date.fromisoformat(block["load_end"])
    for measurement in measurements.values():
        local_day = date.fromisoformat(measurement["local_date"])
        if start <= local_day <= end and measurement.get("fit_technical_error"):
            return True
    return False


def block_diagnostics(
    blocks: list[dict[str, Any]],
    measurements: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    possible = len(blocks)
    base_valid = sum(1 for block in blocks if block.get("valid"))
    threshold_valid = sum(1 for block in blocks if block.get("threshold_time_valid"))
    excluded_by_base = possible - base_valid
    excluded_by_threshold = base_valid - threshold_valid
    technical_blocks = sum(1 for block in blocks if _block_has_technical_error(block, measurements))

    reason_counts: dict[str, int] = {}
    category_counts = {
        "base_quality": 0,
        "missing_fit": 0,
        "missing_historical_lt2": 0,
        "invalid_duration": 0,
        "insufficient_hr_coverage": 0,
        "insufficient_activity_coverage": 0,
        "insufficient_duration_coverage": 0,
        "technical_error": 0,
    }
    for block in blocks:
        reasons = list(block.get("threshold_time_exclusion_reasons") or [])
        for reason in reasons:
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
        if not block.get("valid"):
            category_counts["base_quality"] += 1
        if "MISSING_FIT_TIMESERIES" in reasons:
            category_counts["missing_fit"] += 1
        if "MISSING_HISTORICAL_LT2" in reasons:
            category_counts["missing_historical_lt2"] += 1
        if "MISSING_ACTIVITY_DURATION" in reasons:
            category_counts["invalid_duration"] += 1
        if "INSUFFICIENT_HR_COVERAGE" in reasons:
            category_counts["insufficient_hr_coverage"] += 1
        if "INSUFFICIENT_ACTIVITY_COVERAGE" in reasons:
            category_counts["insufficient_activity_coverage"] += 1
        if "INSUFFICIENT_DURATION_COVERAGE" in reasons:
            category_counts["insufficient_duration_coverage"] += 1
        if _block_has_technical_error(block, measurements):
            category_counts["technical_error"] += 1

    return {
        "possible_block_count": possible,
        "base_valid_block_count": base_valid,
        "threshold_time_valid_block_count": threshold_valid,
        "excluded_by_base_quality_count": excluded_by_base,
        "excluded_by_threshold_time_quality_count": excluded_by_threshold,
        "blocks_with_technical_errors_count": technical_blocks,
        "block_exclusion_reason_counts": dict(sorted(reason_counts.items())),
        "block_exclusion_category_counts": category_counts,
    }


def limitation_sentences(
    *,
    total: int,
    fit_unavailable: int,
    missing_lt2: int,
    technical_errors: int,
    excluded_by_base: int,
    possible_blocks: int,
    invalid_activity_ids: int = 0,
) -> list[str]:
    sentences: list[str] = []
    if total > 0 and fit_unavailable > 0:
        sentences.append(
            f"{fit_unavailable} av {total} aktiviteter har ingen tilgjengelig lokal FIT-tidsserie."
        )
    if invalid_activity_ids > 0:
        sentences.append(
            f"{invalid_activity_ids} aktiviteter har ugyldig aktivitets-ID for oppslag av lokal FIT-tidsserie."
        )
    if missing_lt2 > 0:
        sentences.append(f"{missing_lt2} aktiviteter mangler historisk LT2.")
    if technical_errors > 0:
        sentences.append(
            f"{technical_errors} aktiviteter kunne ikke behandles på grunn av tekniske feil."
        )
    if possible_blocks > 0 and excluded_by_base > 0:
        sentences.append(
            f"{excluded_by_base} av {possible_blocks} analyseperioder var allerede "
            "ekskludert i den underliggende analysen."
        )
    return sentences


def build_coverage_diagnostics(
    *,
    measurements: dict[str, dict[str, Any]],
    blocks: list[dict[str, Any]],
    history: list[Any],
    as_of: date,
    load_days: set[date],
) -> dict[str, Any]:
    items = list(measurements.values())
    total = len(items)
    fit_available = sum(1 for item in items if item.get("fit_available"))
    technical_errors = sum(1 for item in items if item.get("fit_technical_error"))
    fit_unavailable = total - fit_available - technical_errors
    valid_lt2 = sum(1 for item in items if item.get("historical_lt2_valid"))
    missing_lt2 = sum(1 for item in items if not item.get("historical_lt2_available"))
    valid_duration = sum(1 for item in items if item.get("duration_available"))
    usable = sum(1 for item in items if item.get("measurement_usable"))

    reason_counts: dict[str, int] = {}
    for item in items:
        for reason in item.get("exclusion_reasons") or []:
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
    invalid_activity_ids = reason_counts.get("INVALID_ACTIVITY_ID", 0)

    matrix = {key: 0 for key in MATRIX_KEYS}
    for item in items:
        matrix[matrix_category(item)] += 1

    activity_dates = [item["local_date"] for item in items]
    fit_dates = [item["local_date"] for item in items if item.get("fit_available")]
    first_lt2, last_lt2 = historical_lt2_dates(history, as_of)
    blocks_info = block_diagnostics(blocks, measurements)

    return {
        "total_running_activity_count": total,
        "fit_available_count": fit_available,
        "fit_unavailable_count": fit_unavailable,
        "fit_processing_error_count": technical_errors,
        "valid_historical_lt2_count": valid_lt2,
        "missing_historical_lt2_count": missing_lt2,
        "valid_duration_count": valid_duration,
        "usable_measurement_count": usable,
        "excluded_measurement_count": total - usable,
        "fit_coverage_pct": coverage_pct(fit_available, total),
        "historical_lt2_coverage_pct": coverage_pct(valid_lt2, total),
        "usable_measurement_coverage_pct": coverage_pct(usable, total),
        "exclusion_reason_counts": dict(sorted(reason_counts.items())),
        "technical_error_count": technical_errors,
        "first_activity_date": min(activity_dates) if activity_dates else None,
        "last_activity_date": max(activity_dates) if activity_dates else None,
        "first_fit_activity_date": min(fit_dates) if fit_dates else None,
        "last_fit_activity_date": max(fit_dates) if fit_dates else None,
        "first_historical_lt2_date": first_lt2,
        "last_historical_lt2_date": last_lt2,
        "coverage_matrix": matrix,
        "coverage_matrix_total": sum(matrix.values()),
        "monthly_coverage": monthly_coverage(items, load_days),
        "monthly_coverage_scope": (
            "Månedsoversikten gjelder bare løpeaktiviteter i belastningsperiodene. "
            "Delvis inkluderte måneder er merket og er ikke fullstendige kalendermåneder. "
            "Måneder uten analyserte aktiviteter vises ikke."
        ),
        "block_diagnostics": blocks_info,
        "limitations": limitation_sentences(
            total=total,
            fit_unavailable=fit_unavailable,
            missing_lt2=missing_lt2,
            technical_errors=technical_errors,
            excluded_by_base=blocks_info["excluded_by_base_quality_count"],
            possible_blocks=blocks_info["possible_block_count"],
            invalid_activity_ids=invalid_activity_ids,
        ),
        "denominators": COVERAGE_DENOMINATORS,
        "source_data_separated_from_usable_measurements": True,
    }
