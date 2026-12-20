"""Skill Garmins lokale kalenderdag fra tidspunktet som lagres i UTC."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from ..config import settings

if TYPE_CHECKING:
    from ..database.models.activity import Activity


def local_date_from_utc(instant: datetime) -> date:
    """SQLite leverer naiv UTC; bruk aldri operativsystemets tidssone."""
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return instant.astimezone(ZoneInfo(settings.ACTIVITY_TIMEZONE)).date()


def activity_local_date(activity: Activity) -> date:
    return activity.local_start_date or local_date_from_utc(activity.start_time)


def _parse_iso(value: Any) -> datetime:
    if not isinstance(value, str) or len(value.strip()) <= 10:
        raise ValueError("Ugyldig starttid")
    return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))


def parse_activity_start_from_json(act_data: dict[str, Any]) -> datetime:
    """Returner UTC med sone. Garmin GMT/epoch er entydig også ved høstskiftet."""
    if act_data.get("startTimeGMT"):
        instant = _parse_iso(act_data["startTimeGMT"])
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=timezone.utc)
        return instant.astimezone(timezone.utc)

    seconds = act_data.get("startTimeInSeconds")
    if seconds is not None and not isinstance(seconds, bool):
        return datetime.fromtimestamp(float(seconds), tz=timezone.utc)

    local = _parse_iso(act_data.get("startTimeLocal"))
    if local.tzinfo is None:
        offset = act_data.get("startTimeOffsetInSeconds")
        zone = (
            timezone(timedelta(seconds=int(offset)))
            if offset is not None
            else ZoneInfo(settings.ACTIVITY_TIMEZONE)
        )
        # fold=0 velger første forekomst ved høstskiftet. Avvis klokkegap om våren.
        local = local.replace(tzinfo=zone)
        if local.astimezone(timezone.utc).astimezone(zone) != local:
            raise ValueError("Lokal starttid finnes ikke i tidssonen")
    return local.astimezone(timezone.utc)


def garmin_local_date(data: dict[str, Any], instant: datetime) -> date:
    """Bruk klokkens dato ved reiser, ellers konfigurert sone."""
    if data.get("startTimeLocal"):
        return _parse_iso(data["startTimeLocal"]).date()
    if data.get("startTimeOffsetInSeconds") is not None:
        zone = timezone(timedelta(seconds=int(data["startTimeOffsetInSeconds"])))
        return instant.astimezone(zone).date()
    return local_date_from_utc(instant)
