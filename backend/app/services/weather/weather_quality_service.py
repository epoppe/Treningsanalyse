"""Diagnostikk for værgrunnlag. Ingen ny ekstern værleverandør."""

from __future__ import annotations

import math
from typing import Any, Optional

from sqlalchemy.orm import Session

from ...database.models.activity import Activity
from ..temperature_quality import assess_temperature


def wind_components(wind_speed_mps: Optional[float], wind_from_deg: Optional[float], heading_deg: Optional[float]) -> Optional[dict[str, float]]:
    """Meteorologisk retning er retningen vinden kommer fra."""
    if wind_speed_mps is None or wind_from_deg is None or heading_deg is None:
        return None
    relative = math.radians((float(wind_from_deg) - float(heading_deg) + 180.0) % 360.0 - 180.0)
    along = float(wind_speed_mps) * math.cos(relative)
    cross = float(wind_speed_mps) * math.sin(relative)
    return {"headwind_mps": along, "crosswind_mps": cross}


def weather_diagnostics(db: Session) -> dict[str, Any]:
    rows = db.query(Activity.temperature, Activity.humidity, Activity.wind_speed, Activity.wind_direction, Activity.weather_source, Activity.weather_condition).all()
    humidity = [row.humidity for row in rows if row.humidity is not None]
    wind = [row.wind_speed for row in rows if row.wind_speed is not None]
    sources = {}
    for row in rows:
        assessed = assess_temperature(activity_temperature=row.temperature, weather_condition=row.weather_condition, weather_source=row.weather_source)
        sources[assessed["activity_temperature_source"]] = sources.get(assessed["activity_temperature_source"], 0) + 1
    return {
        "humidity_activity_count": len(humidity),
        "wind_activity_count": len(wind),
        "temperature_sources": sources,
        "humidity_correction_active": False,
        "wind_correction_active": False,
        "note": "Luftfuktighet og vind er kartlagt, men ikke aktivert som korreksjon.",
    }
