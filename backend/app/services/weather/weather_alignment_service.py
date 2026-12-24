"""Innretting av vær mot aktivitet. Aktivitetsnivå merkes når tidsserie mangler."""

from __future__ import annotations

from typing import Any, Optional


def align_temperature(
    activity_temperature: Optional[float],
    series: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    if series:
        return {
            "temperature_resolution": "time_varying",
            "points": len(series),
            "activity_level": False,
        }
    if activity_temperature is None:
        return {
            "temperature_resolution": "missing",
            "points": 0,
            "activity_level": False,
        }
    return {
        "temperature_resolution": "activity_level",
        "points": 1,
        "activity_level": True,
        "note": "Én aktivitetsverdi presenteres ikke som målt temperatur på hvert segment.",
    }
