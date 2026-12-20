"""Skill Garmins lokale kalenderdag fra tidspunktet som lagres i UTC."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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


def _garmin_zone(data: dict[str, Any]) -> ZoneInfo | timezone | None:
    unit = data.get("timeZoneUnitDTO")
    candidates = [data.get("timeZone"), data.get("timeZoneId"), data.get("timezone")]
    if isinstance(unit, dict):
        candidates.extend((unit.get("timeZone"), unit.get("unitKey")))
    for name in candidates:
        if isinstance(name, str) and name:
            try:
                return ZoneInfo(name)
            except (ZoneInfoNotFoundError, ValueError):
                continue
    offset = data.get("startTimeOffsetInSeconds")
    if offset is not None:
        return timezone(timedelta(seconds=int(offset)))
    return None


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
        zone = _garmin_zone(act_data) or ZoneInfo(settings.ACTIVITY_TIMEZONE)
        # fold=0 velger første forekomst ved høstskiftet. Avvis klokkegap om våren.
        local = local.replace(tzinfo=zone)
        if local.astimezone(timezone.utc).astimezone(zone) != local:
            raise ValueError("Lokal starttid finnes ikke i tidssonen")
    return local.astimezone(timezone.utc)


def garmin_local_date(data: dict[str, Any], instant: datetime) -> date:
    """Bruk klokkens dato ved reiser, ellers konfigurert sone."""
    if data.get("startTimeLocal"):
        return _parse_iso(data["startTimeLocal"]).date()
    zone = _garmin_zone(data) or ZoneInfo(settings.ACTIVITY_TIMEZONE)
    return instant.astimezone(zone).date()


def activity_time_basis(data: dict[str, Any], instant: datetime) -> dict[str, Any]:
    """Dokumenter sone, eller faktisk offset når Garmin kun gir et tidspar."""
    zone = _garmin_zone(data)
    local = _parse_iso(data["startTimeLocal"]) if data.get("startTimeLocal") else None
    absolute = data.get("startTimeGMT") or data.get("startTimeInSeconds") is not None
    if local and absolute:
        delta = local.replace(tzinfo=None) - instant.replace(tzinfo=None)
        # GMT kan ha millisekunder der klokkens lokaltid bare har sekunder.
        offset = round(delta.total_seconds() / 60) * 60
        if abs(offset) > 14 * 3600:
            raise ValueError("Ugyldig differanse mellom lokaltid og UTC")
        if zone is None or instant.astimezone(zone).utcoffset() != timedelta(seconds=offset):
            zone = timezone(timedelta(seconds=offset))
    elif local and local.tzinfo:
        zone = local.tzinfo
    uncertain = zone is None
    zone = zone or ZoneInfo(settings.ACTIVITY_TIMEZONE)
    return {
        "timezone": getattr(zone, "key", None),
        "utc_offset_seconds": int(instant.astimezone(zone).utcoffset().total_seconds()),
        "timezone_uncertain": uncertain,
    }
