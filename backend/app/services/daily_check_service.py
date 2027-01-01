"""Valgfri dagsjekk. Manglende svar betyr ukjent, ikke et normalt funn."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from ..database.models.coaching_v5 import DailyCheck
from .coaching_clock import assessment_time

LEGS = {"fresh", "normal", "heavy"}


def _as_int(value: Any, *, low: int, high: int) -> Optional[int]:
    if value is None or value == "":
        return None
    number = int(value)
    if number < low or number > high:
        raise ValueError(f"Verdien må være mellom {low} og {high}.")
    return number


class DailyCheckService:
    def __init__(self, db: Session):
        self.db = db

    def for_day(self, day: date, *, assessed_at: Optional[datetime] = None) -> Optional[DailyCheck]:
        cutoff = assessed_at or assessment_time(day)
        rows = (
            self.db.query(DailyCheck)
            .filter(DailyCheck.check_date == day)
            .order_by(DailyCheck.recorded_at.desc())
            .all()
        )
        for row in rows:
            recorded = row.recorded_at
            if recorded is None:
                continue
            if recorded.tzinfo is None:
                recorded = recorded.replace(tzinfo=timezone.utc)
            if recorded <= cutoff.astimezone(timezone.utc):
                return row
        return None

    def latest_before(self, day: date) -> Optional[DailyCheck]:
        return (
            self.db.query(DailyCheck)
            .filter(DailyCheck.check_date < day)
            .order_by(DailyCheck.check_date.desc(), DailyCheck.recorded_at.desc())
            .first()
        )

    def save(self, day: date, payload: Dict[str, Any]) -> DailyCheck:
        legs = payload.get("legs")
        if legs in ("", None):
            legs = None
        elif legs not in LEGS:
            raise ValueError("Beina må være friske, vanlige eller tunge.")
        illness = payload.get("illness")
        if illness in ("", None):
            illness = None
        else:
            illness = bool(illness)
        row = DailyCheck(
            check_date=day,
            recorded_at=datetime.now(timezone.utc),
            surplus=_as_int(payload.get("surplus"), low=1, high=5),
            legs=legs,
            pain=_as_int(payload.get("pain"), low=0, high=10),
            illness=illness,
            available_minutes=_as_int(payload.get("available_minutes"), low=0, high=300),
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    @staticmethod
    def to_dict(row: Optional[DailyCheck]) -> Optional[Dict[str, Any]]:
        if row is None:
            return None
        recorded = row.recorded_at
        if recorded is not None and recorded.tzinfo is None:
            recorded = recorded.replace(tzinfo=timezone.utc)
        return {
            "check_date": row.check_date.isoformat() if row.check_date else None,
            "recorded_at": recorded.isoformat() if recorded else None,
            "surplus": row.surplus,
            "legs": row.legs,
            "pain": row.pain,
            "illness": row.illness,
            "available_minutes": row.available_minutes,
            "source": "egenrapportering",
        }
