"""Maskinlesbar status for dataverdier. NULL er ikke automatisk en feil."""

from __future__ import annotations

from datetime import date, datetime
from math import isfinite
from typing import Any, Optional
from zoneinfo import ZoneInfo

AVAILABLE = "AVAILABLE"
MISSING = "MISSING"
PARTIAL = "PARTIAL"
INVALID = "INVALID"
OUTDATED = "OUTDATED"
NOT_APPLICABLE = "NOT_APPLICABLE"
NOT_YET_AVAILABLE = "NOT_YET_AVAILABLE"
SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
INSUFFICIENT_INPUT = "INSUFFICIENT_INPUT"
CALCULATION_FAILED = "CALCULATION_FAILED"
RETRY_PENDING = "RETRY_PENDING"

OSLO = ZoneInfo("Europe/Oslo")

REPAIRABLE_STATUSES = {MISSING, PARTIAL, INVALID, OUTDATED, CALCULATION_FAILED, RETRY_PENDING}


def local_today(now: Optional[datetime] = None) -> date:
    stamp = now or datetime.now(OSLO)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=OSLO)
    return stamp.astimezone(OSLO).date()


def finite_or_none(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not isfinite(number):
        return None
    return number


def classify_number(
    value: Any,
    *,
    allow_zero: bool = True,
    allow_negative: bool = False,
    minimum: Optional[float] = None,
    maximum: Optional[float] = None,
) -> str:
    if value is None:
        return MISSING
    number = finite_or_none(value)
    if number is None:
        return INVALID
    if number == 0 and not allow_zero:
        return INVALID
    if number < 0 and not allow_negative:
        return INVALID
    if minimum is not None and number < minimum:
        return INVALID
    if maximum is not None and number > maximum:
        return INVALID
    return AVAILABLE


def is_present_number(value: Any, *, allow_zero: bool = True) -> bool:
    return classify_number(value, allow_zero=allow_zero) == AVAILABLE
