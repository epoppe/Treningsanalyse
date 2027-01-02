"""Vurderingstidspunkt for dagsråd. Naive lagrede tider tolkes som UTC."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from ..config import settings


def athlete_zone() -> ZoneInfo:
    return ZoneInfo(settings.ACTIVITY_TIMEZONE)


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def local_now(now: Optional[datetime] = None) -> datetime:
    instant = now or datetime.now(timezone.utc)
    return as_utc(instant).astimezone(athlete_zone())


def assessment_time(day: date, *, now: Optional[datetime] = None) -> datetime:
    """Tidspunktet rådet gjelder for.

    I dag: nå, i utøverens tidssone.
    Historisk dag: slutten av den lokale dagen.
    Fremtidig dag: nå, slik at senere målinger ikke brukes.
    """
    local = local_now(now)
    if day < local.date():
        return datetime.combine(day, time(23, 59, 59), tzinfo=athlete_zone())
    return local


def activity_end_utc(activity: Any) -> Optional[datetime]:
    start = getattr(activity, "start_time", None)
    if start is None:
        return None
    start_utc = as_utc(start)
    end = getattr(activity, "end_time", None)
    if end is not None:
        end_utc = as_utc(end)
        if end_utc >= start_utc:
            return end_utc
    duration = getattr(activity, "duration", None)
    if duration:
        return start_utc + timedelta(seconds=float(duration))
    return start_utc


def hours_since(end: datetime, assessed_at: datetime) -> float:
    return (as_utc(assessed_at) - as_utc(end)).total_seconds() / 3600.0


def local_date_of(instant: datetime) -> date:
    return as_utc(instant).astimezone(athlete_zone()).date()
