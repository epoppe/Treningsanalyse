"""Robuste statistikker, konfidens og utviklingsklassifisering."""

from __future__ import annotations

import math
import random
from datetime import date, timedelta
from statistics import median
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

from ...config import settings
from .config import DEFAULT_CONFIG, PerformanceConfig

INSUFFICIENT_TEXT = "For få sammenlignbare aktiviteter til å beregne en pålitelig utvikling."


def local_today() -> date:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).astimezone(ZoneInfo(settings.ACTIVITY_TIMEZONE)).date()


def finite(value: object) -> Optional[float]:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def median_or_none(values: Iterable[float]) -> Optional[float]:
    rows = [float(value) for value in values if finite(value) is not None]
    if not rows:
        return None
    return float(median(rows))


def mad(values: list[float]) -> Optional[float]:
    center = median_or_none(values)
    if center is None:
        return None
    return float(median([abs(value - center) for value in values]))


def pace_from_speed_kmh(speed_kmh: Optional[float]) -> Optional[float]:
    if speed_kmh is None or speed_kmh <= 0:
        return None
    return 3600.0 / speed_kmh


def speed_kmh_from_pace(pace: str) -> Optional[float]:
    if not pace or ":" not in pace:
        return None
    minutes, seconds = pace.split(":", 1)
    try:
        total = int(minutes) * 60 + int(seconds)
    except ValueError:
        return None
    if total <= 0:
        return None
    return 3600.0 / total


def period_bounds(preset: str, as_of: date, date_from: Optional[date], date_to: Optional[date], reference_from: Optional[date], reference_to: Optional[date]) -> dict:
    if preset == "custom" and date_from and date_to and reference_from and reference_to:
        return {
            "preset": preset,
            "currentFrom": date_from,
            "currentTo": date_to,
            "referenceFrom": reference_from,
            "referenceTo": reference_to,
        }
    days = {
        "28": 28,
        "42": 42,
        "90": 90,
        "180": 180,
        "365": 365,
    }.get(preset, 90)
    if preset == "year_ago":
        current_to = as_of
        current_from = as_of - timedelta(days=89)
        reference_to = current_to.replace(year=current_to.year - 1)
        reference_from = current_from.replace(year=current_from.year - 1)
    elif preset == "calendar_year":
        current_from = date(as_of.year, 1, 1)
        current_to = as_of
        reference_from = date(as_of.year - 1, 1, 1)
        reference_to = date(as_of.year - 1, 12, 31)
    else:
        current_to = as_of
        current_from = as_of - timedelta(days=days - 1)
        reference_to = current_from - timedelta(days=1)
        reference_from = reference_to - timedelta(days=days - 1)
    return {
        "preset": preset if preset in {"28", "42", "90", "180", "365", "year_ago", "calendar_year"} else "90",
        "currentFrom": current_from,
        "currentTo": current_to,
        "referenceFrom": reference_from,
        "referenceTo": reference_to,
    }


def in_period(day: date, start: date, end: date) -> bool:
    return start <= day <= end


def confidence_for(activity_days: int, *, shared_segments: int, temperature_gap: Optional[float], intensity_gap: Optional[float], mad_value: Optional[float], scale: float) -> str:
    if activity_days < 4:
        return "INSUFFICIENT"
    if activity_days < 8:
        level = "LOW"
    elif activity_days < 20:
        level = "MODERATE"
    else:
        level = "HIGH"
    if shared_segments < 1 and level == "HIGH":
        level = "MODERATE"
    if temperature_gap is not None and temperature_gap >= DEFAULT_CONFIG.temperature_gap_c:
        level = {"HIGH": "MODERATE", "MODERATE": "LOW", "LOW": "LOW"}.get(level, level)
    if intensity_gap is not None and intensity_gap >= 0.25:
        level = {"HIGH": "MODERATE", "MODERATE": "LOW", "LOW": "LOW"}.get(level, level)
    if mad_value is not None and scale > 0 and mad_value / scale > 0.08 and level == "HIGH":
        level = "MODERATE"
    return level


def bootstrap_median_ci(values_by_day: dict[str, float], config: PerformanceConfig = DEFAULT_CONFIG) -> Optional[tuple[float, float]]:
    days = list(values_by_day)
    if len(days) < 4:
        return None
    rng = random.Random(config.bootstrap_seed)
    samples = []
    for _ in range(config.bootstrap_samples):
        drawn = [values_by_day[rng.choice(days)] for _ in days]
        samples.append(float(median(drawn)))
    samples.sort()
    low = samples[int(0.025 * (len(samples) - 1))]
    high = samples[int(0.975 * (len(samples) - 1))]
    return low, high


def classify_change(
    change: Optional[float],
    interval: Optional[tuple[float, float]],
    *,
    practical: float,
    confidence: str,
    higher_is_better: bool,
) -> str:
    if confidence == "INSUFFICIENT" or change is None:
        return "INSUFFICIENT_DATA"
    if interval is None:
        return "UNCERTAIN"
    low, high = interval
    width = high - low
    crosses_zero = low <= 0 <= high
    if crosses_zero and width > practical * 2:
        return "UNCERTAIN"
    signed = change if higher_is_better else -change
    if abs(change) < practical:
        if crosses_zero and width <= practical:
            return "STABLE"
        return "UNCERTAIN"
    supported = (low > 0 and higher_is_better) or (high < 0 and not higher_is_better) or (high < 0 and higher_is_better) or (low > 0 and not higher_is_better)
    if signed > 0:
        return "CLEAR_IMPROVEMENT" if supported and confidence in {"HIGH", "MODERATE"} else "POSSIBLE_IMPROVEMENT"
    return "CLEAR_DECLINE" if supported and confidence in {"HIGH", "MODERATE"} else "POSSIBLE_DECLINE"


def rolling_median(points: list[tuple[date, float]], window_days: int, gap_days: int) -> list[dict]:
    """Kausal rullerende median. Bruker bare observasjoner til og med punktets dato."""
    ordered = sorted(points, key=lambda item: item[0])
    series = []
    for index, (day, _value) in enumerate(ordered):
        start = day - timedelta(days=window_days - 1)
        window = [value for stamp, value in ordered[: index + 1] if stamp >= start]
        previous = ordered[index - 1][0] if index else None
        gap = previous is not None and (day - previous).days > gap_days
        series.append({
            "date": day.isoformat(),
            "value": float(median(window)) if window else None,
            "observations": len(window),
            "breakBefore": gap,
        })
    return series
