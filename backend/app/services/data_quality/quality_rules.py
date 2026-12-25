"""Felles regler for dekning, gyldighet og kvalitetsstatus."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional

from . import QUALITY_ALGORITHM_VERSION

AVAILABLE_VALID = "AVAILABLE_VALID"
AVAILABLE_PARTIAL = "AVAILABLE_PARTIAL"
AVAILABLE_INVALID = "AVAILABLE_INVALID"
MISSING_EXPECTED = "MISSING_EXPECTED"
NOT_SUPPORTED = "NOT_SUPPORTED"
NOT_APPLICABLE = "NOT_APPLICABLE"
UNKNOWN_AVAILABILITY = "UNKNOWN_AVAILABILITY"
SOURCE_NOT_EXPOSED = "SOURCE_NOT_EXPOSED"

ELIGIBLE_STATUSES = {
    AVAILABLE_VALID,
    AVAILABLE_PARTIAL,
    AVAILABLE_INVALID,
    MISSING_EXPECTED,
}
AVAILABLE_STATUSES = {AVAILABLE_VALID, AVAILABLE_PARTIAL, AVAILABLE_INVALID}
VALID_STATUSES = {AVAILABLE_VALID}


def ratio_pct(numerator: int, denominator: int) -> Optional[float]:
    if denominator <= 0:
        return None
    return round(100.0 * numerator / denominator, 1)


def coverage_counts(statuses: list[str]) -> dict[str, Any]:
    eligible = sum(1 for status in statuses if status in ELIGIBLE_STATUSES)
    available = sum(1 for status in statuses if status in AVAILABLE_STATUSES)
    valid = sum(1 for status in statuses if status in VALID_STATUSES)
    invalid = sum(1 for status in statuses if status == AVAILABLE_INVALID)
    missing = sum(1 for status in statuses if status == MISSING_EXPECTED)
    unknown = sum(1 for status in statuses if status == UNKNOWN_AVAILABILITY)
    not_applicable = sum(1 for status in statuses if status in {NOT_APPLICABLE, NOT_SUPPORTED, SOURCE_NOT_EXPOSED})
    return {
        "eligible_count": eligible,
        "available_count": available,
        "valid_count": valid,
        "invalid_count": invalid,
        "missing_count": missing,
        "unknown_count": unknown,
        "not_applicable_count": not_applicable,
        "coverage_pct": ratio_pct(available, eligible),
        "validity_pct": ratio_pct(valid, available),
    }


def quality_metric(
    *,
    metric_id: str,
    dataset: str,
    source: str,
    statuses: list[str],
    period_start: Optional[date] = None,
    period_end: Optional[date] = None,
    reason_codes: Optional[list[str]] = None,
    recommended_action: Optional[str] = None,
    quality_status: Optional[str] = None,
    last_updated: Optional[datetime] = None,
) -> dict[str, Any]:
    counts = coverage_counts(statuses)
    status = quality_status
    if status is None:
        if counts["eligible_count"] == 0 and counts["not_applicable_count"]:
            status = SOURCE_NOT_EXPOSED if SOURCE_NOT_EXPOSED in statuses or NOT_SUPPORTED in statuses else NOT_APPLICABLE
        elif counts["coverage_pct"] is None:
            status = UNKNOWN_AVAILABILITY
        elif counts["coverage_pct"] >= 90 and (counts["validity_pct"] or 0) >= 90:
            status = AVAILABLE_VALID
        elif counts["available_count"]:
            status = AVAILABLE_PARTIAL
        else:
            status = MISSING_EXPECTED
    return {
        "metric_id": metric_id,
        "dataset": dataset,
        "source": source,
        "period_start": period_start.isoformat() if period_start else None,
        "period_end": period_end.isoformat() if period_end else None,
        **counts,
        "quality_status": status,
        "reason_codes": reason_codes or [],
        "recommended_action": recommended_action,
        "last_updated": (last_updated or datetime.now(timezone.utc)).isoformat(),
        "algorithm_version": QUALITY_ALGORITHM_VERSION,
    }


def present_number(value: Any) -> bool:
    return value is not None


def valid_range(value: Any, low: float, high: float) -> bool:
    if value is None:
        return False
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return low <= number <= high
