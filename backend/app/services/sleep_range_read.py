"""Lokal lesing av lagret søvn uten Garmin-kall eller databaseskriving."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from ..database.models.sleep import Sleep


def seconds_to_minutes(value: Optional[float]) -> Optional[float]:
    """Bevar gyldig 0. None forblir None."""
    if value is None:
        return None
    return float(value) / 60.0


def sleep_row_to_range_dict(sleep: Sleep) -> Dict[str, Any]:
    minutes = seconds_to_minutes(sleep.total_sleep_time)
    return {
        "date": sleep.sleep_date.isoformat(),
        "sleep_time": minutes,
        "total_sleep": minutes,
        "deep_sleep": seconds_to_minutes(sleep.deep_sleep_time),
        "light_sleep": seconds_to_minutes(sleep.light_sleep_time),
        "rem_sleep": seconds_to_minutes(sleep.rem_sleep_time),
        "awake_time": seconds_to_minutes(sleep.awake_time),
        "sleep_score": sleep.sleep_score,
        "overall_score": sleep.overall_score,
    }


def read_sleep_range(db: Session, start_date: date, end_date: date) -> List[Dict[str, Any]]:
    """Returner lagrede søvndager i perioden. Manglende score er ikke det samme som manglende natt."""
    rows = (
        db.query(Sleep)
        .filter(Sleep.sleep_date >= start_date, Sleep.sleep_date <= end_date)
        .order_by(Sleep.sleep_date)
        .all()
    )
    by_date = {row.sleep_date: row for row in rows}
    result: List[Dict[str, Any]] = []
    current = start_date
    while current <= end_date:
        row = by_date.get(current)
        if row is not None:
            result.append(sleep_row_to_range_dict(row))
        current += timedelta(days=1)
    return result


def sleep_range_coverage(start_date: date, end_date: date, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    expected = (end_date - start_date).days + 1
    stored_dates = {item["date"] for item in rows}
    missing = []
    current = start_date
    while current <= end_date:
        iso = current.isoformat()
        if iso not in stored_dates:
            missing.append(iso)
        current += timedelta(days=1)
    without_score = [item["date"] for item in rows if item.get("overall_score") is None]
    return {
        "expected_days": expected,
        "stored_days": len(rows),
        "missing_days": missing,
        "days_without_overall_score": without_score,
        "complete": not missing,
    }
