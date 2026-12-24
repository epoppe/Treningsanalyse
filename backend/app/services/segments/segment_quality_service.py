"""Skill geografisk kvalitet, tidspresisjon og rangerbarhet."""

from __future__ import annotations

from typing import Optional


def quality_level(approved: bool, flags: list[str], coverage: Optional[float], precision: Optional[float]) -> str:
    if not approved:
        if coverage is not None and coverage >= 0.9:
            return "LOW"
        return "INSUFFICIENT"
    serious = {"GPS_GAP", "UNCERTAIN_START", "UNCERTAIN_END", "ROUTE_DEVIATION", "SHORT_SEGMENT_UNCERTAINTY"}
    if serious.intersection(flags):
        return "LOW"
    if precision is not None and precision > 1.5:
        return "MEDIUM"
    if flags:
        return "MEDIUM"
    return "HIGH"


def timing_quality(precision: Optional[float], flags: list[str]) -> str:
    if "UNCERTAIN_START" in flags or "UNCERTAIN_END" in flags or "GPS_GAP" in flags:
        return "INSUFFICIENT"
    if precision is None:
        return "LOW"
    if precision <= 0.6:
        return "HIGH"
    if precision <= 1.5:
        return "MEDIUM"
    return "LOW"
