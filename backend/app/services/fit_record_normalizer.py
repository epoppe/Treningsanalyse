"""Felles normalisering av parsed FIT-records til Parquet-format.

Funksjonen er deterministisk og uavhengig av database, Garmin-klient og nettverk.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

PARQUET_RECORD_FIELDS = (
    "activity_id",
    "timestamp",
    "latitude",
    "longitude",
    "distance",
    "speed",
    "heart_rate",
    "cadence",
    "temperature",
    "altitude",
)

_SEMICIRCLE_TO_DEGREES = 180.0 / (2**31)


def normalize_finite_number(value: Any) -> Optional[float]:
    """Konverter en feltverdi til endelig float. Manglende og ugyldige verdier blir None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    else:
        return None
    if not math.isfinite(number):
        return None
    return number


def normalize_timestamp(value: Any) -> Optional[datetime]:
    """Normaliser FIT-tidspunkt til timezone-aware UTC. Naive verdier tolkes som UTC."""
    if value is None or value == "":
        return None
    parsed: Optional[datetime] = None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    elif hasattr(value, "to_pydatetime"):
        try:
            converted = value.to_pydatetime()
        except (TypeError, ValueError, OverflowError):
            return None
        if isinstance(converted, datetime):
            parsed = converted
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _first_present(record: Mapping[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        if key in record and record.get(key) is not None:
            return record.get(key)
    return None


def _first_valid_number(record: Mapping[str, Any], keys: Sequence[str]) -> Optional[float]:
    """Velg første gyldige tall. 0.0 er gyldig og stopper videre alias-søk."""
    for key in keys:
        if key not in record:
            continue
        number = normalize_finite_number(record.get(key))
        if number is not None:
            return number
    return None


def _normalize_coordinate(value: Any, *, latitude: bool) -> Optional[float]:
    number = normalize_finite_number(value)
    if number is None:
        return None
    limit = 90.0 if latitude else 180.0
    if abs(number) <= limit:
        return number
    degrees = number * _SEMICIRCLE_TO_DEGREES
    if abs(degrees) <= limit:
        return degrees
    return None


def _record_list(details_or_records: Any) -> List[Any]:
    if details_or_records is None:
        return []
    if isinstance(details_or_records, Mapping):
        records = details_or_records.get("records", [])
        return list(records) if isinstance(records, Sequence) and not isinstance(records, (str, bytes)) else []
    if isinstance(details_or_records, Sequence) and not isinstance(details_or_records, (str, bytes)):
        return list(details_or_records)
    return []


def _normalize_one(activity_id: int, record: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    timestamp = normalize_timestamp(_first_present(record, ("timestamp", "time", "record_timestamp")))
    if timestamp is None:
        return None
    latitude = _first_present(record, ("position_lat", "latitude"))
    longitude = _first_present(record, ("position_long", "longitude"))
    return {
        "activity_id": int(activity_id),
        "timestamp": timestamp,
        "latitude": _normalize_coordinate(latitude, latitude=True),
        "longitude": _normalize_coordinate(longitude, latitude=False),
        "distance": _first_valid_number(record, ("distance", "enhanced_distance", "enhancedDistance")),
        "speed": _first_valid_number(record, ("enhanced_speed", "enhancedSpeed", "speed")),
        "heart_rate": _first_valid_number(record, ("heart_rate", "heartrate", "hr")),
        "cadence": normalize_finite_number(record.get("cadence")),
        "temperature": normalize_finite_number(record.get("temperature")),
        "altitude": _first_valid_number(record, ("enhanced_altitude", "enhancedAltitude", "altitude")),
    }


def summarize_fit_normalization(
    received: int,
    parquet_records: Sequence[Mapping[str, Any]],
    source_records: Iterable[Any],
) -> Dict[str, int]:
    valid = len(parquet_records)
    enhanced_speed_count = 0
    for record in source_records:
        if isinstance(record, Mapping) and _first_valid_number(record, ("enhanced_speed", "enhancedSpeed")) is not None:
            enhanced_speed_count += 1
    return {
        "received": received,
        "valid": valid,
        "rejected": received - valid,
        "missing_heart_rate": sum(1 for row in parquet_records if row.get("heart_rate") is None),
        "missing_speed": sum(1 for row in parquet_records if row.get("speed") is None),
        "missing_distance": sum(1 for row in parquet_records if row.get("distance") is None),
        "enhanced_speed": enhanced_speed_count,
    }


def normalize_fit_records(
    activity_id: int,
    details_or_records: Any,
    *,
    log_diagnostics: bool = True,
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Normaliser parsed FIT-records til det eksisterende Parquet-skjemaet."""
    source_records = _record_list(details_or_records)
    parquet_records: List[Dict[str, Any]] = []
    for record in source_records:
        if not isinstance(record, Mapping):
            continue
        normalized = _normalize_one(int(activity_id), record)
        if normalized is not None:
            parquet_records.append(normalized)
    diagnostics = summarize_fit_normalization(len(source_records), parquet_records, source_records)
    if log_diagnostics:
        logger.info(
            "FIT-normalisering aktivitet %s: mottatt=%s gyldig=%s forkastet=%s "
            "uten_puls=%s uten_hastighet=%s uten_distanse=%s enhanced_speed=%s",
            activity_id,
            diagnostics["received"],
            diagnostics["valid"],
            diagnostics["rejected"],
            diagnostics["missing_heart_rate"],
            diagnostics["missing_speed"],
            diagnostics["missing_distance"],
            diagnostics["enhanced_speed"],
        )
    return parquet_records, diagnostics
