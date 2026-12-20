"""Historisk fart ved standardiserte pulsnivåer.

Leser lagrede stabile løpssegmenter før hastighetsgruppering. Analysen bruker
observerte verdier. Ingen FIT-lesing, Garmin-kall, interpolasjon eller
databaseskriving.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from statistics import median
from typing import Any, Optional

from sqlalchemy.orm import Session

from .comparable_session_service import format_pace_min_per_km, pace_seconds_per_km, speed_kmh
from .segment_hr_history_service import (
    ALLOWED_HISTORY_MONTHS,
    DEFAULT_HISTORY_MONTHS,
    SUMMARY_MONTHS,
    _month_keys,
    _percentile,
    history_bounds,
)
from .segment_hr_trend_service import (
    QUALITY_LOW_MIN,
    SYSTEMATIC_GRADE_DIFF_PCT,
    _downgrade,
    _mad,
    _quality_from_count,
    _segment_ok,
    load_stored_segment_rows,
)
from .steady_running_segment_service import ALGORITHM_VERSION, MAX_MEAN_SPEED_MPS, MIN_MEAN_SPEED_MPS
from .temperature_quality import assess_temperature, compare_temperature_periods, finite_temperature, summarize_temperature

TARGET_HEART_RATES_BPM = (120.0, 130.0, 140.0, 150.0, 160.0, 170.0)
HR_TOLERANCE_BPM = 2.0
# Operative heuristikker, ikke kalibrerte fysiologiske grenser.
HIGH_SPEED_MAD_KMH = 0.5
SYSTEMATIC_HR_DIFF_BPM = 1.5
SESSION_POSITION_DIFF_SECONDS = 600.0
HEART_RATE_DRIFT_DIFF_BPM = 3.0
SMALL_SPEED_CHANGE_KMH = 0.2

METHOD = (
    "Segmenter velges etter gjennomsnittspuls innenfor ±2 slag fra hvert pulsnivå, før noen hastighetsgruppering. "
    "Hver aktivitet gir én observasjon per pulsnivå: median hastighet av segmentene i intervallet. "
    "Månedens medianfart er medianen av disse aktivitetsobservasjonene, slik at hver aktivitet teller likt. "
    "Bare fullførte kalendermåneder inngår. Manglende måneder fylles ikke med null, interpolasjon eller regresjon."
)
LIMITATIONS = (
    "Kvalitetsgrensene er operative heuristikker, ikke kalibrerte sannsynligheter. "
    "Temperatur, stigning, pulsdrift, dagsform og treningsbelastning kan påvirke farten ved samme puls. "
    "Analysen korrigerer ikke for disse forholdene og er ikke en direkte måling av VO2max eller løpsøkonomi. "
    "Den gir ingen treningsanbefaling."
)


def _kmh_to_mps(speed_kmh_value: float) -> float:
    return float(speed_kmh_value) / 3.6


def pace_seconds_from_kmh(speed_kmh_value: Optional[float]) -> Optional[float]:
    if speed_kmh_value is None or float(speed_kmh_value) <= 0:
        return None
    return pace_seconds_per_km(_kmh_to_mps(speed_kmh_value))


def _nb(value: float, digits: int) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _heart_rate_bucket(heart_rate: float) -> Optional[float]:
    for target in TARGET_HEART_RATES_BPM:
        if abs(float(heart_rate) - target) <= HR_TOLERANCE_BPM + 1e-12:
            return target
    return None


def _segment_usable(row: Any) -> bool:
    if not _segment_ok(row):
        return False
    speed = float(row.mean_speed_mps)
    return MIN_MEAN_SPEED_MPS <= speed <= MAX_MEAN_SPEED_MPS


def _session_position(row: Any) -> float:
    return (float(row.start_offset_seconds) + float(row.end_offset_seconds)) / 2.0


def _finite_drift(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def _activity_observation(
    rows: list[Any],
    *,
    activity_temperature: Any = None,
    weather_condition: Optional[str] = None,
    weather_source: Optional[str] = None,
) -> dict[str, Any]:
    temps = [value for value in (finite_temperature(item.mean_temperature) for item in rows) if value is not None]
    fit_temperature = float(median(temps)) if temps else None
    assessment = assess_temperature(fit_temperature, activity_temperature, weather_condition, weather_source)
    drifts = [value for value in (_finite_drift(getattr(item, "heart_rate_drift_bpm", None)) for item in rows) if value is not None]
    speeds = [speed_kmh(float(item.mean_speed_mps)) for item in rows]
    return {
        "speed_kmh": float(median(speeds)),
        "hr": float(median([float(item.mean_heart_rate) for item in rows])),
        "grade": float(median([float(item.mean_grade_pct) for item in rows])),
        "duration": float(sum(float(item.duration_seconds or 0.0) for item in rows)),
        "segments": len(rows),
        "session_position_seconds": float(median([_session_position(item) for item in rows])),
        "heart_rate_drift_bpm": None if not drifts else float(median(drifts)),
        "temperature": assessment["temperature_c"],
        "temperature_source": assessment["temperature_source"],
        "temperature_flags": assessment["temperature_flags"],
    }


def load_speed_observations(db: Session, day: date, start: date, end: date) -> dict[str, Any]:
    """Les lagrede segmenter én gang og grupper etter puls, ikke hastighet."""
    loaded = load_stored_segment_rows(db, day, start, end)
    grouped: dict[tuple[str, float], list[Any]] = defaultdict(list)
    usable_ids = set()
    for row in loaded["segments"]:
        activity_id = str(row.activity_id)
        if activity_id not in loaded["local_day_by_activity"] or activity_id not in loaded["current_ids"]:
            continue
        if not _segment_usable(row):
            continue
        target = _heart_rate_bucket(float(row.mean_heart_rate))
        if target is None:
            continue
        grouped[(activity_id, target)].append(row)
        usable_ids.add(activity_id)

    observations = []
    for (activity_id, target), rows in grouped.items():
        observation = _activity_observation(
            rows,
            activity_temperature=loaded["activity_temperature_by_id"].get(activity_id),
            weather_condition=loaded["weather_condition_by_id"].get(activity_id),
            weather_source=loaded["weather_source_by_id"].get(activity_id),
        )
        observation["activity_id"] = activity_id
        observation["target_hr_bpm"] = target
        observation["local_day"] = loaded["local_day_by_activity"][activity_id]
        observations.append(observation)

    return {
        **loaded,
        "usable_ids": usable_ids,
        "observations": observations,
    }


def _month_point(month: str, target: float, rows: list[dict[str, Any]]) -> dict[str, Any]:
    point: dict[str, Any] = {
        "month": month,
        "target_hr_bpm": target,
        "median_speed_kmh": None,
        "pace_seconds_per_km": None,
        "pace_min_per_km": None,
        "actual_median_hr": None,
        "speed_mad_kmh": None,
        "speed_p25_kmh": None,
        "speed_p75_kmh": None,
        "activity_count": len(rows),
        "segment_count": sum(item["segments"] for item in rows),
        "total_duration_seconds": sum(item["duration"] for item in rows),
        "median_grade_pct": None,
        "median_temperature": None,
        "median_session_position_seconds": None,
        "median_heart_rate_drift_bpm": None,
        "temperature_activity_count": 0,
        "temperature_coverage_pct": None if not rows else 0.0,
        "temperature_quality": "MISSING",
        "temperature_source_counts": {},
        "temperature_quality_reasons": [],
        "quality": "INSUFFICIENT_DATA",
        "quality_reasons": ["NO_SEGMENTS_AT_HR"] if not rows else ["INSUFFICIENT_DATA"],
    }
    if not rows:
        return point

    speeds = [item["speed_kmh"] for item in rows]
    point["median_speed_kmh"] = float(median(speeds))
    point["pace_seconds_per_km"] = pace_seconds_from_kmh(point["median_speed_kmh"])
    point["pace_min_per_km"] = format_pace_min_per_km(_kmh_to_mps(point["median_speed_kmh"]))
    point["actual_median_hr"] = float(median([item["hr"] for item in rows]))
    point["speed_mad_kmh"] = _mad(speeds)
    point["speed_p25_kmh"] = _percentile(speeds, 0.25)
    point["speed_p75_kmh"] = _percentile(speeds, 0.75)
    point["median_grade_pct"] = float(median([item["grade"] for item in rows]))
    point["median_session_position_seconds"] = float(median([item["session_position_seconds"] for item in rows]))
    drifts = [item["heart_rate_drift_bpm"] for item in rows if item.get("heart_rate_drift_bpm") is not None]
    point["median_heart_rate_drift_bpm"] = None if not drifts else float(median(drifts))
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
    else:
        if (point["speed_mad_kmh"] or 0) >= HIGH_SPEED_MAD_KMH:
            reasons.append("HIGH_SPEED_SPREAD")
            quality = _downgrade(quality)
        positions = [item["session_position_seconds"] for item in rows]
        if (_mad(positions) or 0) >= SESSION_POSITION_DIFF_SECONDS:
            reasons.append("HIGH_SESSION_POSITION_SPREAD")
            quality = _downgrade(quality)
    point["quality"] = quality
    point["quality_reasons"] = reasons
    return point


def _period_comparison(
    target: float,
    early: list[dict[str, Any]],
    late: list[dict[str, Any]],
    early_months: list[str],
    late_months: list[str],
) -> dict[str, Any]:
    result = {
        "target_hr_bpm": target,
        "early_months": early_months,
        "late_months": late_months,
        "previous_speed_kmh": None,
        "recent_speed_kmh": None,
        "delta_speed_kmh": None,
        "delta_speed_pct": None,
        "previous_pace_seconds_per_km": None,
        "recent_pace_seconds_per_km": None,
        "pace_improvement_seconds_per_km": None,
        "previous_actual_hr": None,
        "recent_actual_hr": None,
        "previous_activity_count": len(early),
        "recent_activity_count": len(late),
        "previous_median_grade_pct": None,
        "recent_median_grade_pct": None,
        "previous_median_temperature": None,
        "recent_median_temperature": None,
        "previous_median_session_position_seconds": None,
        "recent_median_session_position_seconds": None,
        "previous_median_heart_rate_drift_bpm": None,
        "recent_median_heart_rate_drift_bpm": None,
        "quality": "INSUFFICIENT_DATA",
        "quality_reasons": ["NO_SEGMENTS_AT_HR"],
        "comparable": False,
        "summary": None,
        "caveats": [],
    }
    if not early and not late:
        return result

    def fill(prefix: str, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        speed = float(median([item["speed_kmh"] for item in rows]))
        result[f"{prefix}_speed_kmh"] = speed
        result[f"{prefix}_pace_seconds_per_km"] = pace_seconds_from_kmh(speed)
        result[f"{prefix}_actual_hr"] = float(median([item["hr"] for item in rows]))
        result[f"{prefix}_median_grade_pct"] = float(median([item["grade"] for item in rows]))
        result[f"{prefix}_median_temperature"] = summarize_temperature(rows)["median_temperature_c"]
        result[f"{prefix}_median_session_position_seconds"] = float(
            median([item["session_position_seconds"] for item in rows])
        )
        drifts = [item["heart_rate_drift_bpm"] for item in rows if item.get("heart_rate_drift_bpm") is not None]
        result[f"{prefix}_median_heart_rate_drift_bpm"] = None if not drifts else float(median(drifts))

    fill("previous", early)
    fill("recent", late)

    weak = min(len(early), len(late))
    quality = _quality_from_count(weak)
    reasons: list[str] = []
    if weak < QUALITY_LOW_MIN:
        reasons.append("INSUFFICIENT_DATA")
    comparable = bool(early and late)
    downgrade = False
    caveats: list[str] = []
    if early and late:
        hr_gap = abs(result["recent_actual_hr"] - result["previous_actual_hr"])
        if hr_gap > SYSTEMATIC_HR_DIFF_BPM + 1e-12:
            comparable = False
            reasons.append("SYSTEMATIC_HR_DIFFERENCE")
            caveats.append(
                "Faktisk medianpuls avviker mer enn 1,5 slag mellom periodene. Sammenligningen er ikke tilstrekkelig sammenlignbar."
            )
        grade_gap = abs(result["recent_median_grade_pct"] - result["previous_median_grade_pct"])
        if grade_gap > SYSTEMATIC_GRADE_DIFF_PCT:
            reasons.append("SYSTEMATIC_GRADE_DIFFERENCE")
            downgrade = True
            caveats.append("Stigningen skiller de to tremånedersperiodene.")
        previous_temperature = summarize_temperature(early)
        recent_temperature = summarize_temperature(late)
        temperature_comparison = compare_temperature_periods(previous_temperature, recent_temperature)
        for reason in temperature_comparison["reasons"]:
            if reason not in reasons:
                reasons.append(reason)
        if temperature_comparison["downgrade"]:
            downgrade = True
        if "TEMPERATURE_DIFFERENCE" in temperature_comparison["reasons"]:
            caveats.append("Temperaturen skiller de to tremånedersperiodene.")
        if "INSUFFICIENT_TEMPERATURE_DATA" in temperature_comparison["reasons"]:
            caveats.append("For få temperaturmålinger til å vurdere om temperaturforholdene var sammenlignbare.")
        position_gap = abs(
            result["recent_median_session_position_seconds"] - result["previous_median_session_position_seconds"]
        )
        if position_gap > SESSION_POSITION_DIFF_SECONDS:
            reasons.append("SESSION_POSITION_DIFFERENCE")
            downgrade = True
            caveats.append(
                "Segmentene ligger ulikt i treningsøktene. Dette kan forklare endret fart ved samme puls, uten at farten korrigeres for pulsdrift."
            )
        previous_drift = result["previous_median_heart_rate_drift_bpm"]
        recent_drift = result["recent_median_heart_rate_drift_bpm"]
        if (
            previous_drift is not None
            and recent_drift is not None
            and abs(recent_drift - previous_drift) >= HEART_RATE_DRIFT_DIFF_BPM
        ):
            reasons.append("HEART_RATE_DRIFT_DIFFERENCE")
            caveats.append("Pulsdriften skiller periodene og kan være en mulig forklaring på endret fart.")
        for rows, label in ((early, "tidlige"), (late, "siste")):
            if (_mad([item["speed_kmh"] for item in rows]) or 0) >= HIGH_SPEED_MAD_KMH:
                if "HIGH_SPEED_SPREAD" not in reasons:
                    reasons.append("HIGH_SPEED_SPREAD")
                downgrade = True
                caveats.append(f"Farten varierer mye mellom løpeturene i den {label} perioden.")
                break
        if downgrade and quality != "INSUFFICIENT_DATA":
            quality = _downgrade(quality)

    if set(early_months) & set(late_months):
        comparable = False
        reasons.append("OVERLAPPING_PERIODS")

    previous_speed = result["previous_speed_kmh"]
    recent_speed = result["recent_speed_kmh"]
    if previous_speed is not None and recent_speed is not None and previous_speed > 0:
        result["delta_speed_kmh"] = recent_speed - previous_speed
        result["delta_speed_pct"] = 100.0 * result["delta_speed_kmh"] / previous_speed
        result["pace_improvement_seconds_per_km"] = (
            result["previous_pace_seconds_per_km"] - result["recent_pace_seconds_per_km"]
        )

    summary = None
    delta = result["delta_speed_kmh"]
    if (
        delta is not None
        and comparable
        and quality in {"MODERATE", "GOOD"}
        and result["pace_improvement_seconds_per_km"] is not None
    ):
        hr_label = f"{target:.0f}"
        if abs(delta) < SMALL_SPEED_CHANGE_KMH:
            summary = (
                f"Ved omtrent {hr_label} i puls er løpsfarten omtrent uendret sammenlignet med starten av perioden."
            )
        elif delta > 0:
            summary = (
                f"Ved omtrent {hr_label} i puls løper du nå {_nb(delta, 1)} km/t raskere enn i starten av perioden. "
                f"Dette tilsvarer {abs(round(result['pace_improvement_seconds_per_km']))} sekunder raskere per kilometer."
            )
        else:
            summary = (
                f"Ved omtrent {hr_label} i puls løper du nå {_nb(abs(delta), 1)} km/t saktere enn i starten av perioden. "
                f"Dette tilsvarer {abs(round(result['pace_improvement_seconds_per_km']))} sekunder saktere per kilometer."
            )
        summary += " Temperatur, stigning, pulsdrift, dagsform og treningsbelastning kan påvirke sammenligningen."

    result.update(
        {
            "quality": quality,
            "quality_reasons": reasons,
            "comparable": comparable and delta is not None and quality != "INSUFFICIENT_DATA",
            "summary": summary,
            "caveats": caveats,
        }
    )
    return result


def segment_speed_at_hr(db: Session, day: date, months: int = DEFAULT_HISTORY_MONTHS) -> dict[str, Any]:
    if months not in ALLOWED_HISTORY_MONTHS:
        raise ValueError("months må være 3, 6, 12, 24 eller 36")

    bounds = history_bounds(day, months)
    loaded = load_speed_observations(db, day, bounds["start"], bounds["end"])
    month_keys = _month_keys(bounds["start"], bounds["end"])

    by_hr_month: dict[tuple[float, str], list[dict[str, Any]]] = {}
    for observation in loaded["observations"]:
        local_day = observation["local_day"]
        key = (observation["target_hr_bpm"], f"{local_day.year:04d}-{local_day.month:02d}")
        by_hr_month.setdefault(key, []).append(observation)

    series = []
    for target in TARGET_HEART_RATES_BPM:
        points = [_month_point(month, target, by_hr_month.get((target, month), [])) for month in month_keys]
        comparison = None
        if months >= 6:
            early_months = month_keys[:SUMMARY_MONTHS]
            late_months = month_keys[-SUMMARY_MONTHS:]
            early = [observation for month in early_months for observation in by_hr_month.get((target, month), [])]
            late = [observation for month in late_months for observation in by_hr_month.get((target, month), [])]
            comparison = _period_comparison(target, early, late, early_months, late_months)
        usable_months = sum(1 for point in points if point["quality"] in {"MODERATE", "GOOD", "LOW"})
        series.append(
            {
                "target_hr_bpm": target,
                "hr_min_bpm": target - HR_TOLERANCE_BPM,
                "hr_max_bpm": target + HR_TOLERANCE_BPM,
                "points": points,
                "usable_month_count": usable_months,
                "comparison": comparison,
            }
        )

    usable = loaded["usable_ids"]
    stale = loaded["stale_ids"]
    if not loaded["any_state"]:
        status = "NO_HISTORICAL_SEGMENTS"
    elif stale and not usable:
        status = "STALE_SEGMENT_RESULTS"
    elif not usable:
        status = "NO_SEGMENTS_AT_HR"
    elif all(item["usable_month_count"] == 0 for item in series):
        status = "INSUFFICIENT_DATA"
    else:
        status = "VALID"

    suggested = max(series, key=lambda item: (item["usable_month_count"], item["target_hr_bpm"] == 150.0))
    return {
        "reference_day": day.isoformat(),
        "months": months,
        "start_date": bounds["start"].isoformat(),
        "end_date": bounds["end"].isoformat(),
        "algorithm_version": ALGORITHM_VERSION,
        "parameter_hash": loaded["current_hash"],
        "available_heart_rates": list(TARGET_HEART_RATES_BPM),
        "hr_tolerance_bpm": HR_TOLERANCE_BPM,
        "suggested_hr_bpm": suggested["target_hr_bpm"] if suggested["usable_month_count"] else None,
        "relevant_activity_count": loaded["relevant_count"],
        "activities_with_usable_segments": len(usable),
        "activities_with_stale_results": len(stale),
        "activities_without_calculated_segments": len(loaded["missing_ids"]),
        "status": status,
        "series": series,
        "method": METHOD,
        "limitations": LIMITATIONS,
        "parameters": {
            "high_speed_mad_kmh": HIGH_SPEED_MAD_KMH,
            "systematic_hr_diff_bpm": SYSTEMATIC_HR_DIFF_BPM,
            "systematic_grade_diff_pct": SYSTEMATIC_GRADE_DIFF_PCT,
            "session_position_diff_seconds": SESSION_POSITION_DIFF_SECONDS,
            "heart_rate_drift_diff_bpm": HEART_RATE_DRIFT_DIFF_BPM,
            "small_speed_change_kmh": SMALL_SPEED_CHANGE_KMH,
            "min_mean_speed_mps": MIN_MEAN_SPEED_MPS,
            "max_mean_speed_mps": MAX_MEAN_SPEED_MPS,
        },
    }
