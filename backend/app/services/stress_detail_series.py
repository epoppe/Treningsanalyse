"""Kompakt, versjonert lagring av Garmins intradag-stressserie."""

from __future__ import annotations

import math
from datetime import date, datetime, timezone
from typing import Any, Iterable, Optional
from zoneinfo import ZoneInfo

from ..config import settings

SCHEMA_VERSION = 1
SOURCE = "GARMIN_DAILY_STRESS"
TIMESTAMP_UNIT = "epoch_ms"
LARGE_GAP_MULTIPLIER = 3
LARGE_GAP_FLOOR_MS = 30 * 60 * 1000


def _finite_number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        if math.isnan(number) or math.isinf(number):
            return None
        return number
    return None


def _canonical_level(value: float) -> int | float:
    if float(value).is_integer():
        return int(value)
    return value


def _is_valid_stress(value: float) -> bool:
    return 0 <= value <= 100


def _choose_duplicate(previous: float, incoming: float) -> float:
    """Siste observasjon vinner, men gyldig stress går foran negativ status."""
    previous_valid = _is_valid_stress(previous)
    incoming_valid = _is_valid_stress(incoming)
    if previous_valid and not incoming_valid:
        return previous
    if incoming_valid and not previous_valid:
        return incoming
    return incoming


def build_detailed_stress_payload(
    calendar_date: str,
    values_array: Any,
) -> Optional[dict[str, Any]]:
    """Bygg lagret tidsserie fra Garmin `stressValuesArray`.

    Tidsstempler lagres som mottatt epoch-millisekund. Målingene sorteres
    kronologisk. Duplikater med samme tidsstempel slås sammen slik:
    gyldig 0–100 beholdes foran negativ status; ellers beholdes siste verdi.
    """
    if not values_array or not isinstance(values_array, Iterable) or isinstance(values_array, (str, bytes, dict)):
        return None

    chosen: dict[int, float] = {}
    conflict_count = 0
    for row in values_array:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        timestamp = _finite_number(row[0])
        level = _finite_number(row[1])
        if timestamp is None or timestamp <= 0 or level is None:
            continue
        if level > 100:
            continue
        ts_key = int(timestamp)
        if ts_key in chosen:
            if chosen[ts_key] != level:
                conflict_count += 1
            chosen[ts_key] = _choose_duplicate(chosen[ts_key], level)
        else:
            chosen[ts_key] = level

    if not chosen:
        return None

    samples = [[ts, _canonical_level(chosen[ts])] for ts in sorted(chosen)]
    valid_sample_count = sum(1 for _, level in samples if _is_valid_stress(float(level)))
    negative_status_count = sum(1 for _, level in samples if float(level) < 0)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "source": SOURCE,
        "calendar_date": calendar_date,
        "timestamp_unit": TIMESTAMP_UNIT,
        "sample_count": len(samples),
        "valid_sample_count": valid_sample_count,
        "negative_status_count": negative_status_count,
        "duplicate_conflict_count": conflict_count,
        "samples": samples,
    }
    payload["coverage_status"] = classify_detail_coverage(payload, calendar_date)
    return payload


def merge_detailed_stress_payloads(
    existing: Any,
    incoming: Any,
    calendar_date: str,
) -> Optional[dict[str, Any]]:
    """Slå sammen tidsserier uten å erstatte gyldige data med tom respons."""
    existing_payload = existing if isinstance(existing, dict) else None
    incoming_payload = incoming if isinstance(incoming, dict) else None
    existing_samples = (existing_payload or {}).get("samples") or []
    incoming_samples = (incoming_payload or {}).get("samples") or []
    if not incoming_samples:
        return existing_payload
    if not existing_samples:
        return incoming_payload
    return build_detailed_stress_payload(calendar_date, list(existing_samples) + list(incoming_samples))


def classify_detail_coverage(payload: Optional[dict[str, Any]], calendar_date: str | date) -> str:
    """Klassifiser dagsdekning uten å anta fast målefrekvens eller 24-timersdøgn.

    - partial: inneværende lokal dag, bare ett punkt, eller store hull
    - unknown: intervall kan ikke utledes
    - complete: historisk dag med utledet intervall og uten store hull
    """
    if not payload or not payload.get("samples"):
        return "unknown"
    day = calendar_date if isinstance(calendar_date, date) else date.fromisoformat(str(calendar_date))
    today = datetime.now(ZoneInfo(settings.ACTIVITY_TIMEZONE)).date()
    samples = payload["samples"]
    if day >= today or len(samples) < 2:
        return "partial"

    timestamps = [int(sample[0]) for sample in samples if isinstance(sample, (list, tuple)) and sample]
    diffs = [timestamps[i + 1] - timestamps[i] for i in range(len(timestamps) - 1) if timestamps[i + 1] > timestamps[i]]
    if not diffs:
        return "unknown"
    median = sorted(diffs)[len(diffs) // 2]
    if median <= 0:
        return "unknown"
    large_gap = max(LARGE_GAP_MULTIPLIER * median, LARGE_GAP_FLOOR_MS)
    if any(diff > large_gap for diff in diffs):
        return "partial"
    return "complete"


def payload_needs_backfill(payload: Any, calendar_date: date, today: Optional[date] = None) -> bool:
    if not isinstance(payload, dict) or not payload.get("samples"):
        return True
    status = payload.get("coverage_status") or classify_detail_coverage(payload, calendar_date)
    today = today or datetime.now(ZoneInfo(settings.ACTIVITY_TIMEZONE)).date()
    if calendar_date >= today:
        return True
    return status in {"partial", "unknown"}


def local_calendar_date_for_timestamp(timestamp_ms: int, zone_name: Optional[str] = None) -> date:
    """Konverter lagret epoch-ms til lokal kalenderdato uten å forkaste UTC-avvik."""
    zone = ZoneInfo(zone_name or settings.ACTIVITY_TIMEZONE)
    instant = datetime.fromtimestamp(timestamp_ms / 1000.0, tz=timezone.utc)
    return instant.astimezone(zone).date()
