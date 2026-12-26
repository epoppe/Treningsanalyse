"""Vurdering av temperaturgrunnlag for pulsanalyse ved standardisert løpsfart.

Modulen leser og vurderer lagrede verdier. Den skriver ikke, korrigerer ikke
puls og henter ikke vær fra nye kilder.
"""

from __future__ import annotations

import math
from statistics import median
from typing import Any, Optional

# Operative målegrenser. De er konfigurerbare konstanter, ikke kalibrerte fasitverdier.
MIN_TEMPERATURE_C = -40.0
MAX_TEMPERATURE_C = 60.0
SOURCE_DIFF_MODERATE_C = 3.0
SOURCE_DIFF_LARGE_C = 6.0
COVERAGE_GOOD_PCT = 80.0
COVERAGE_MODERATE_PCT = 60.0
MIN_TEMPERATURE_ACTIVITIES_GOOD = 5
MIN_TEMPERATURE_ACTIVITIES_MODERATE = 3
PERIOD_TEMPERATURE_DIFF_C = 8.0

SOURCE_EXTERNAL_WEATHER = "EXTERNAL_WEATHER"
SOURCE_FIT_RECORDED = "FIT_RECORDED"
SOURCE_ACTIVITY_REPORTED = "ACTIVITY_REPORTED"
SOURCE_UNKNOWN = "UNKNOWN"
SOURCE_MISSING = "MISSING"

QUALITY_GOOD = "GOOD"
QUALITY_MODERATE = "MODERATE"
QUALITY_LOW = "LOW"
QUALITY_MISSING = "MISSING"

FLAG_INVALID = "INVALID_TEMPERATURE"
FLAG_OUT_OF_RANGE = "TEMPERATURE_OUT_OF_RANGE"
FLAG_MODERATE_SOURCE_DIFFERENCE = "MODERATE_SOURCE_DIFFERENCE"
FLAG_LARGE_SOURCE_DIFFERENCE = "LARGE_SOURCE_DIFFERENCE"
FLAG_SOURCE_UNCERTAIN = "TEMPERATURE_SOURCE_UNCERTAIN"
FLAG_INSUFFICIENT = "INSUFFICIENT_TEMPERATURE_DATA"
FLAG_SOURCE_MISMATCH = "TEMPERATURE_SOURCE_MISMATCH"
FLAG_PERIOD_DIFFERENCE = "TEMPERATURE_DIFFERENCE"

GARMIN_LIST_MARKER = "garmin_list"
VERIFIED_WEATHER_SOURCES = frozenset({"met_frost", "met_locationforecast", "open_meteo"})


def finite_temperature(value: Any) -> Optional[float]:
    """Returner en endelig temperatur innenfor målegrensene. 0 °C og negative verdier er gyldige."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if number < MIN_TEMPERATURE_C or number > MAX_TEMPERATURE_C:
        return None
    return number


def _invalid_reason(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, bool):
        return FLAG_INVALID
    try:
        number = float(value)
    except (TypeError, ValueError):
        return FLAG_INVALID
    if not math.isfinite(number):
        return FLAG_INVALID
    if number < MIN_TEMPERATURE_C or number > MAX_TEMPERATURE_C:
        return FLAG_OUT_OF_RANGE
    return None


def activity_temperature_source(
    weather_condition: Optional[str],
    activity_temperature_c: Optional[float],
    weather_source: Optional[str] = None,
) -> str:
    """Klassifiser Activity.temperature bare når lagret kildeinformasjon finnes."""
    if activity_temperature_c is None:
        return SOURCE_MISSING
    if weather_source in VERIFIED_WEATHER_SOURCES:
        return SOURCE_EXTERNAL_WEATHER
    if weather_condition == GARMIN_LIST_MARKER:
        return SOURCE_ACTIVITY_REPORTED
    return SOURCE_UNKNOWN


def assess_temperature(
    fit_temperature: Any = None,
    activity_temperature: Any = None,
    weather_condition: Optional[str] = None,
    weather_source: Optional[str] = None,
) -> dict[str, Any]:
    """Vurder temperaturgrunnlaget. Frost/MET brukes når kilden er lagret."""
    fit_c = finite_temperature(fit_temperature)
    activity_c = finite_temperature(activity_temperature)
    flags: list[str] = []
    for raw in (fit_temperature, activity_temperature):
        reason = _invalid_reason(raw)
        if reason and reason not in flags:
            flags.append(reason)

    activity_source = activity_temperature_source(weather_condition, activity_c, weather_source)
    difference = None
    if fit_c is not None and activity_c is not None:
        difference = abs(fit_c - activity_c)
        if difference > SOURCE_DIFF_LARGE_C:
            flags.append(FLAG_LARGE_SOURCE_DIFFERENCE)
        elif difference >= SOURCE_DIFF_MODERATE_C:
            flags.append(FLAG_MODERATE_SOURCE_DIFFERENCE)

    # Dokumentert Frost/MET-temperatur er lufttemperatur og går foran FIT.
    # FIT brukes bare når slik værtemperatur mangler, og kildene midles ikke.
    if activity_source == SOURCE_EXTERNAL_WEATHER:
        temperature_c = activity_c
        source = SOURCE_EXTERNAL_WEATHER
    elif fit_c is not None:
        temperature_c = fit_c
        source = SOURCE_FIT_RECORDED
    else:
        temperature_c = None
        source = SOURCE_MISSING

    if source == SOURCE_FIT_RECORDED or (
        source == SOURCE_MISSING and activity_source in {SOURCE_UNKNOWN, SOURCE_ACTIVITY_REPORTED}
    ):
        flags.append(FLAG_SOURCE_UNCERTAIN)

    quality = QUALITY_MISSING if temperature_c is None else QUALITY_LOW
    if temperature_c is not None and FLAG_LARGE_SOURCE_DIFFERENCE in flags:
        quality = QUALITY_LOW

    return {
        "temperature_c": temperature_c,
        "temperature_source": source,
        "temperature_quality": quality,
        "temperature_flags": flags,
        "fit_temperature_c": fit_c,
        "activity_temperature_c": activity_c,
        "activity_temperature_source": activity_source,
        "weather_source": weather_source if activity_source == SOURCE_EXTERNAL_WEATHER else None,
        "source_difference_c": difference,
    }


def _mad(values: list[float]) -> Optional[float]:
    if not values:
        return None
    center = median(values)
    return float(median([abs(value - center) for value in values]))


def _downgrade_temperature(quality: str) -> str:
    """Nedgrader temperaturkvalitet, men behold LOW når gyldige målinger finnes."""
    if quality == QUALITY_GOOD:
        return QUALITY_MODERATE
    if quality == QUALITY_MODERATE:
        return QUALITY_LOW
    return quality


def temperature_quality_from_coverage(activity_count: int, temperature_activity_count: int) -> str:
    if activity_count <= 0 or temperature_activity_count <= 0:
        return QUALITY_MISSING
    coverage = 100.0 * temperature_activity_count / activity_count
    if coverage >= COVERAGE_GOOD_PCT and temperature_activity_count >= MIN_TEMPERATURE_ACTIVITIES_GOOD:
        return QUALITY_GOOD
    if coverage >= COVERAGE_MODERATE_PCT and temperature_activity_count >= MIN_TEMPERATURE_ACTIVITIES_MODERATE:
        return QUALITY_MODERATE
    return QUALITY_LOW


def summarize_temperature(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Oppsummer temperatur per unik aktivitet. Flere segmenter teller ikke flere ganger."""
    activity_count = len(rows)
    temps = [value for value in (finite_temperature(item.get("temperature")) for item in rows) if value is not None]
    source_counts: dict[str, int] = {}
    large_difference = False
    uncertain = False
    for item in rows:
        source = item.get("temperature_source") or SOURCE_MISSING
        source_counts[source] = source_counts.get(source, 0) + 1
        flags = item.get("temperature_flags") or []
        if FLAG_LARGE_SOURCE_DIFFERENCE in flags:
            large_difference = True
        if FLAG_SOURCE_UNCERTAIN in flags:
            uncertain = True
    temperature_activity_count = len(temps)
    coverage = None if activity_count == 0 else 100.0 * temperature_activity_count / activity_count
    quality = temperature_quality_from_coverage(activity_count, temperature_activity_count)
    reasons: list[str] = []
    if quality in {QUALITY_LOW, QUALITY_MISSING}:
        reasons.append(FLAG_INSUFFICIENT)
    if large_difference and quality != QUALITY_MISSING:
        reasons.append(FLAG_LARGE_SOURCE_DIFFERENCE)
        quality = _downgrade_temperature(quality)
    if uncertain:
        reasons.append(FLAG_SOURCE_UNCERTAIN)
    dominant = None
    known = {key: value for key, value in source_counts.items() if key != SOURCE_MISSING}
    if known:
        dominant = max(known, key=lambda key: (known[key], key))
    return {
        "activity_count": activity_count,
        "temperature_activity_count": temperature_activity_count,
        "temperature_coverage_pct": coverage,
        "median_temperature_c": float(median(temps)) if temps else None,
        "temperature_mad_c": _mad(temps),
        "temperature_source_counts": source_counts,
        "temperature_quality": quality,
        "temperature_quality_reasons": reasons,
        "dominant_temperature_source": dominant,
    }


def compare_temperature_periods(previous: dict[str, Any], recent: dict[str, Any]) -> dict[str, Any]:
    """Sammenlign temperatur bare når begge perioder har tilstrekkelig og lik kilde."""
    reasons: list[str] = []
    previous_quality = previous.get("temperature_quality")
    recent_quality = recent.get("temperature_quality")
    usable = {QUALITY_MODERATE, QUALITY_GOOD}
    if previous_quality not in usable or recent_quality not in usable:
        reasons.append(FLAG_INSUFFICIENT)
    previous_source = previous.get("dominant_temperature_source")
    recent_source = recent.get("dominant_temperature_source")
    if previous_source and recent_source and previous_source != recent_source:
        reasons.append(FLAG_SOURCE_MISMATCH)
    if FLAG_SOURCE_UNCERTAIN in (previous.get("temperature_quality_reasons") or []) or FLAG_SOURCE_UNCERTAIN in (
        recent.get("temperature_quality_reasons") or []
    ):
        reasons.append(FLAG_SOURCE_UNCERTAIN)

    delta = None
    comparable = (
        FLAG_INSUFFICIENT not in reasons
        and FLAG_SOURCE_MISMATCH not in reasons
        and previous.get("median_temperature_c") is not None
        and recent.get("median_temperature_c") is not None
    )
    if comparable:
        delta = float(recent["median_temperature_c"]) - float(previous["median_temperature_c"])
        if abs(delta) > PERIOD_TEMPERATURE_DIFF_C:
            reasons.append(FLAG_PERIOD_DIFFERENCE)
    return {
        "comparable": comparable,
        "temperature_delta_c": delta,
        "reasons": reasons,
        "downgrade": FLAG_PERIOD_DIFFERENCE in reasons,
    }
