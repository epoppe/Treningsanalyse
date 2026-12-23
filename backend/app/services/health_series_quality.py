"""Felles kvalitetsregler for Garmin-helsetidsserier."""

from __future__ import annotations

import math
from datetime import date, datetime, timezone
from typing import Any, Iterable, Optional


SCHEMA_VERSION = 1


def finite_number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        if math.isnan(number) or math.isinf(number):
            return None
        return number
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            return None
        if math.isnan(number) or math.isinf(number):
            return None
        return number
    return None


def parse_timestamp_utc(value: Any) -> Optional[datetime]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date) and not isinstance(value, datetime):
        return datetime.combine(value, datetime.min.time(), tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        number = finite_number(value)
        if number is None:
            return None
        if number > 1_000_000_000_000:
            number /= 1000.0
        if number <= 0:
            return None
        try:
            return datetime.fromtimestamp(number, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            numeric = finite_number(text)
            return parse_timestamp_utc(numeric) if numeric is not None else None
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
    return None


def epoch_ms(stamp: datetime) -> int:
    aware = stamp if stamp.tzinfo is not None else stamp.replace(tzinfo=timezone.utc)
    return int(aware.timestamp() * 1000)


def median_interval_seconds(timestamps_ms: Iterable[int]) -> Optional[float]:
    ordered = sorted(timestamps_ms)
    if len(ordered) < 2:
        return None
    deltas = [
        (ordered[index] - ordered[index - 1]) / 1000.0
        for index in range(1, len(ordered))
        if ordered[index] > ordered[index - 1]
    ]
    if not deltas:
        return None
    deltas.sort()
    mid = len(deltas) // 2
    if len(deltas) % 2:
        return deltas[mid]
    return (deltas[mid - 1] + deltas[mid]) / 2.0


def coverage_status(valid_count: int, invalid_count: int, sample_count: int) -> str:
    if sample_count <= 0:
        return "empty"
    if valid_count <= 0:
        return "invalid"
    if invalid_count > 0 or valid_count < sample_count:
        return "partial"
    return "complete"


def series_is_more_complete(existing: Optional[dict[str, Any]], incoming: Optional[dict[str, Any]]) -> bool:
    """True når innkommende serie kan erstatte eksisterende uten å miste dekning."""
    if not incoming:
        return False
    if not existing:
        return True
    existing_valid = int(existing.get("valid_sample_count") or 0)
    incoming_valid = int(incoming.get("valid_sample_count") or 0)
    if incoming_valid < existing_valid:
        return False
    existing_samples = int(existing.get("sample_count") or 0)
    incoming_samples = int(incoming.get("sample_count") or 0)
    return incoming_samples >= existing_samples or incoming_valid > existing_valid
