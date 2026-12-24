"""Kvalitet og gyldighetsområde for justeringer."""

from __future__ import annotations

from typing import Any, Optional


def confidence_label(activity_days: int, qualified: bool) -> str:
    if not qualified or activity_days < 10:
        return "INSUFFICIENT"
    if activity_days < 30:
        return "LOW"
    if activity_days < 60:
        return "MODERATE"
    return "HIGH"


def in_closed_range(value: Optional[float], low: Optional[float], high: Optional[float]) -> bool:
    if value is None or low is None or high is None:
        return False
    return float(low) <= float(value) <= float(high)


def joint_cell_supported(matrix: dict[str, int], key: str, minimum: int = 3) -> bool:
    return int(matrix.get(key) or 0) >= minimum


def exclusion_for_missing(
    *,
    temperature: Optional[float],
    elevation: Optional[float],
    gps: bool,
    heart_rate: Optional[float],
    source: str,
) -> list[str]:
    reasons: list[str] = []
    if temperature is None:
        reasons.append("MISSING_TEMPERATURE")
    if elevation is None:
        reasons.append("MISSING_ELEVATION")
    if not gps:
        reasons.append("MISSING_GPS")
    if heart_rate is None:
        reasons.append("MISSING_HEART_RATE")
    if source not in {"EXTERNAL_WEATHER"}:
        reasons.append("UNDOCUMENTED_TEMPERATURE_SOURCE")
    return reasons


def domain_reasons(
    *,
    speed_kmh: Optional[float],
    temperature_c: Optional[float],
    grade_pct: Optional[float],
    speed_range: tuple[Optional[float], Optional[float]],
    temperature_range: tuple[Optional[float], Optional[float]],
    grade_range: tuple[Optional[float], Optional[float]],
) -> list[str]:
    reasons: list[str] = []
    if not in_closed_range(speed_kmh, speed_range[0], speed_range[1]):
        reasons.append("SPEED_OUTSIDE_VALID_DOMAIN")
    if not in_closed_range(temperature_c, temperature_range[0], temperature_range[1]):
        reasons.append("TEMPERATURE_OUTSIDE_VALID_DOMAIN")
    if not in_closed_range(grade_pct, grade_range[0], grade_range[1]):
        reasons.append("GRADE_OUTSIDE_VALID_DOMAIN")
    return reasons


def quality_payload(status: str, activity_days: int, qualified: bool) -> dict[str, Any]:
    return {
        "model_status": status,
        "confidence": confidence_label(activity_days, qualified),
        "qualified_for_correction": qualified and status in {"VALIDATED", "ACTIVE"},
    }
