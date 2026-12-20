"""Månedlig historikk for puls ved standardiserte løpshastigheter.

Leser lagrede stabile løpssegmenter én gang og grupperer etter måned.
Ingen FIT-lesing, Garmin-kall, ny segmentberegning eller databaseskriving.
"""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median
from typing import Any, Optional

from sqlalchemy.orm import Session

from .comparable_session_service import format_pace_min_per_km
from .segment_hr_trend_service import (
    HIGH_HR_MAD_BPM,
    QUALITY_LOW_MIN,
    TARGET_SPEEDS_KMH,
    _downgrade,
    _kmh_to_mps,
    _mad,
    _quality_from_count,
    _summarize_speed,
    load_segment_observations,
)
from .temperature_quality import summarize_temperature
from .steady_running_segment_service import ALGORITHM_VERSION

ALLOWED_HISTORY_MONTHS = (3, 6, 12, 24, 36)
DEFAULT_HISTORY_MONTHS = 12
SUMMARY_MONTHS = 3

METHOD = (
    "Hver aktivitet gir én observasjon per hastighetsintervall. "
    "Månedens medianpuls er medianen av disse aktivitetsobservasjonene. "
    "Bare fullførte kalendermåneder inngår. Manglende måneder fylles ikke med null eller interpolerte verdier."
)
LIMITATIONS = (
    "Kvalitetsgrensene er operative heuristikker, ikke kalibrerte sannsynligheter. "
    "Skyggebåndet viser spredningen mellom aktiviteter, ikke et statistisk konfidensintervall. "
    "Temperatur og stigning vises som kontekst og korrigerer ikke pulsen. "
    "Analysen er ikke en direkte måling av løpsøkonomi eller VO2max, og den gir ingen treningsanbefaling."
)


def _shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def history_bounds(day: date, months: int) -> dict[str, date]:
    """Siste fullførte måned slutter dagen før inneværende måned starter."""
    end = date(day.year, day.month, 1) - timedelta(days=1)
    start_year, start_month = _shift_month(end.year, end.month, -(months - 1))
    start = date(start_year, start_month, 1)
    return {"start": start, "end": end}


def _month_keys(start: date, end: date) -> list[str]:
    keys = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        keys.append(f"{year:04d}-{month:02d}")
        year, month = _shift_month(year, month, 1)
    return keys


def _percentile(values: list[float], fraction: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (len(ordered) - 1) * fraction
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    weight = rank - low
    return float(ordered[low] * (1 - weight) + ordered[high] * weight)


def _month_point(month: str, target: float, rows: list[dict[str, Any]]) -> dict[str, Any]:
    point = {
        "month": month,
        "target_speed_kmh": target,
        "actual_median_speed_kmh": None,
        "median_hr": None,
        "hr_mad": None,
        "hr_p25": None,
        "hr_p75": None,
        "activity_count": len(rows),
        "segment_count": sum(item["segments"] for item in rows),
        "total_duration_seconds": sum(item["duration"] for item in rows),
        "median_grade_pct": None,
        "median_temperature": None,
        "temperature_activity_count": 0,
        "temperature_coverage_pct": None if not rows else 0.0,
        "temperature_quality": "MISSING",
        "temperature_source_counts": {},
        "temperature_quality_reasons": [],
        "quality": "INSUFFICIENT_DATA",
        "quality_reasons": ["NO_SEGMENTS_AT_SPEED"] if not rows else ["INSUFFICIENT_DATA"],
    }
    if not rows:
        return point

    hrs = [item["hr"] for item in rows]
    point["median_hr"] = float(median(hrs))
    point["hr_mad"] = _mad(hrs)
    point["hr_p25"] = _percentile(hrs, 0.25)
    point["hr_p75"] = _percentile(hrs, 0.75)
    point["actual_median_speed_kmh"] = float(median([item["speed_kmh"] for item in rows]))
    point["median_grade_pct"] = float(median([item["grade"] for item in rows]))
    temperature = summarize_temperature(rows)
    point["median_temperature"] = temperature["median_temperature_c"]
    point["temperature_activity_count"] = temperature["temperature_activity_count"]
    point["temperature_coverage_pct"] = temperature["temperature_coverage_pct"]
    point["temperature_quality"] = temperature["temperature_quality"]
    point["temperature_source_counts"] = temperature["temperature_source_counts"]
    point["temperature_quality_reasons"] = temperature["temperature_quality_reasons"]

    quality = _quality_from_count(len(rows))
    reasons: list[str] = []
    if len(rows) < QUALITY_LOW_MIN:
        reasons.append("INSUFFICIENT_DATA")
    elif (point["hr_mad"] or 0) >= HIGH_HR_MAD_BPM:
        reasons.append("HIGH_HR_SPREAD")
        quality = _downgrade(quality)
    point["quality"] = quality
    point["quality_reasons"] = reasons
    return point


def _period_summary(target: float, early: list[dict], late: list[dict], early_months: list[str], late_months: list[str]) -> dict[str, Any]:
    comparison = _summarize_speed(target, early, late)
    overlap = bool(set(early_months) & set(late_months))
    if overlap:
        comparison["delta_hr_bpm"] = None
        comparison["comparable"] = False
        comparison["interpretation"] = None
        comparison["quality_reasons"] = list(comparison["quality_reasons"]) + ["OVERLAPPING_PERIODS"]
    caveats = []
    if "TEMPERATURE_DIFFERENCE" in comparison["quality_reasons"]:
        delta_c = comparison.get("temperature_delta_c")
        if delta_c is None:
            caveats.append("Temperaturen skiller de to tremånedersperiodene.")
        elif delta_c > 0:
            caveats.append(
                f"Den siste perioden var {abs(round(delta_c))} °C varmere. Dette kan ha påvirket pulssammenligningen."
            )
        else:
            caveats.append(
                f"Den siste perioden var {abs(round(delta_c))} °C kaldere. Dette kan ha påvirket pulssammenligningen."
            )
    if "INSUFFICIENT_TEMPERATURE_DATA" in comparison["quality_reasons"]:
        caveats.append("For få temperaturmålinger til å vurdere om temperaturforholdene var sammenlignbare.")
    if "TEMPERATURE_SOURCE_UNCERTAIN" in comparison["quality_reasons"]:
        caveats.append("Registrert temperatur kan avvike fra lufttemperaturen.")
    if "TEMPERATURE_SOURCE_MISMATCH" in comparison["quality_reasons"]:
        caveats.append("Temperaturkildene er ikke like i de to periodene.")
    if "SYSTEMATIC_GRADE_DIFFERENCE" in comparison["quality_reasons"]:
        caveats.append("Stigningen skiller de to tremånedersperiodene.")
    if "SYSTEMATIC_SPEED_DIFFERENCE" in comparison["quality_reasons"]:
        caveats.append("Faktisk medianfart avviker mer enn 0,2 km/t.")
    text = None
    delta = comparison["delta_hr_bpm"]
    if (
        delta is not None
        and comparison["comparable"]
        and comparison["quality"] in {"MODERATE", "GOOD"}
        and not overlap
    ):
        rounded = abs(round(delta))
        speed = f"{target:.0f}"
        if abs(delta) < 2:
            text = f"Ved {speed} km/t er medianpulsen omtrent uendret sammenlignet med starten av perioden."
        elif delta < 0:
            text = f"Ved {speed} km/t er medianpulsen redusert med {rounded} bpm sammenlignet med starten av perioden."
        else:
            text = f"Ved {speed} km/t er medianpulsen økt med {rounded} bpm sammenlignet med starten av perioden."
        text += " Dette er forenlig med endret aerob effektivitet, men er ikke en måling av VO2max eller løpsøkonomi."
        if caveats:
            text += " " + " ".join(caveats)
    return {
        "early_months": early_months,
        "late_months": late_months,
        "early_activity_count": len(early),
        "late_activity_count": len(late),
        "early_median_hr": comparison["previous_median_hr"],
        "late_median_hr": comparison["recent_median_hr"],
        "delta_hr_bpm": comparison["delta_hr_bpm"],
        "quality": comparison["quality"],
        "quality_reasons": comparison["quality_reasons"],
        "comparable": comparison["comparable"],
        "summary": text,
        "caveats": caveats,
    }


ALLOWED_ADJUSTMENT_MODES = ("none", "temperature", "combined")


def resolve_adjustment_mode(adjustment_mode: Optional[str], temperature_adjustment: Optional[bool]) -> str:
    if adjustment_mode is not None and adjustment_mode not in ALLOWED_ADJUSTMENT_MODES:
        raise ValueError("adjustment_mode må være none, temperature eller combined")
    if adjustment_mode is None:
        return "temperature" if temperature_adjustment else "none"
    if temperature_adjustment is None:
        return adjustment_mode
    legacy_mode = "temperature" if temperature_adjustment else "none"
    if adjustment_mode != legacy_mode:
        raise ValueError("adjustment_mode og temperature_adjustment kan ikke angi ulike justeringer")
    return adjustment_mode


def segment_hr_history(
    db: Session,
    day: date,
    months: int = DEFAULT_HISTORY_MONTHS,
    temperature_adjustment: Optional[bool] = None,
    adjustment_mode: Optional[str] = None,
) -> dict[str, Any]:
    if months not in ALLOWED_HISTORY_MONTHS:
        raise ValueError("months må være 3, 6, 12, 24 eller 36")

    bounds = history_bounds(day, months)
    loaded = load_segment_observations(db, day, bounds["start"], bounds["end"])
    month_keys = _month_keys(bounds["start"], bounds["end"])

    by_speed_month: dict[tuple[float, str], list[dict[str, Any]]] = {}
    for observation in loaded["observations"]:
        local_day = observation["local_day"]
        key = (observation["target_speed_kmh"], f"{local_day.year:04d}-{local_day.month:02d}")
        by_speed_month.setdefault(key, []).append(observation)

    series = []
    for target in TARGET_SPEEDS_KMH:
        points = [
            _month_point(month, target, by_speed_month.get((target, month), []))
            for month in month_keys
        ]
        summary = None
        if months >= 6:
            early_months = month_keys[:SUMMARY_MONTHS]
            late_months = month_keys[-SUMMARY_MONTHS:]
            early = [
                observation
                for month in early_months
                for observation in by_speed_month.get((target, month), [])
            ]
            late = [
                observation
                for month in late_months
                for observation in by_speed_month.get((target, month), [])
            ]
            summary = _period_summary(target, early, late, early_months, late_months)
        usable_months = sum(1 for point in points if point["quality"] in {"MODERATE", "GOOD", "LOW"})
        series.append(
            {
                "target_speed_kmh": target,
                "pace_min_per_km": format_pace_min_per_km(_kmh_to_mps(target)),
                "points": points,
                "usable_month_count": usable_months,
                "summary": summary,
            }
        )

    usable = loaded["usable_ids"]
    stale = loaded["stale_ids"]
    if not loaded["any_state"]:
        status = "NO_HISTORICAL_SEGMENTS"
    elif stale and not usable:
        status = "STALE_SEGMENT_RESULTS"
    elif not usable:
        status = "NO_SEGMENTS_AT_SPEED"
    elif all(item["usable_month_count"] == 0 for item in series):
        status = "INSUFFICIENT_DATA"
    else:
        status = "VALID"

    suggested = max(series, key=lambda item: (item["usable_month_count"], item["target_speed_kmh"] == 12.0))
    payload = {
        "reference_day": day.isoformat(),
        "months": months,
        "start_date": bounds["start"].isoformat(),
        "end_date": bounds["end"].isoformat(),
        "algorithm_version": ALGORITHM_VERSION,
        "parameter_hash": loaded["current_hash"],
        "available_speeds": list(TARGET_SPEEDS_KMH),
        "suggested_speed_kmh": suggested["target_speed_kmh"] if suggested["usable_month_count"] else None,
        "relevant_activity_count": loaded["relevant_count"],
        "activities_with_usable_segments": len(usable),
        "activities_with_stale_results": len(stale),
        "activities_without_calculated_segments": len(loaded["missing_ids"]),
        "status": status,
        "series": series,
        "method": METHOD,
        "limitations": LIMITATIONS,
    }
    mode = resolve_adjustment_mode(adjustment_mode, temperature_adjustment)
    payload["adjustment_mode"] = mode
    if mode == "none":
        return payload

    from .temperature_hr_model_service import model_bounds

    if mode == "temperature":
        from .temperature_hr_adjustment_service import ADJUSTMENT_MODEL_MONTHS, apply_temperature_adjustment

        model_window = model_bounds(day, ADJUSTMENT_MODEL_MONTHS)
        model_loaded = load_segment_observations(db, day, model_window["start"], model_window["end"])
        adjusted = apply_temperature_adjustment(payload, loaded["observations"], model_loaded, day)
        adjusted["adjustment_mode"] = "temperature"
        return adjusted

    from .combined_hr_adjustment_service import ADJUSTMENT_MODEL_MONTHS, apply_combined_adjustment
    from .segment_hr_trend_service import load_stored_segment_rows

    model_window = model_bounds(day, ADJUSTMENT_MODEL_MONTHS)
    load_start = min(bounds["start"], model_window["start"])
    load_end = max(bounds["end"], model_window["end"])
    stored = load_stored_segment_rows(db, day, load_start, load_end)
    return apply_combined_adjustment(payload, stored, stored, day)
