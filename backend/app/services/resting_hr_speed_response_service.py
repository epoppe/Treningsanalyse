"""Eksplorativ sammenheng mellom hvilepulsavvik og løpsfart ved samme puls.

Leser lagret hvilepuls og løpssegmenter. Skriver ingenting og kaller ikke Garmin.
measurement_date er den forespurte kalenderdatoen. measurement_time lagres ikke
av synken og brukes ikke som dokumentasjon på måletidspunkt.
"""

from __future__ import annotations

import math
import time
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..database.models.activity import Activity
from ..database.models.sleep import RestingHeartRate
from .load_speed_response_service import history_window, spearman_rho
from .segment_hr_history_service import ALLOWED_HISTORY_MONTHS, _percentile
from .segment_hr_trend_service import _quality_from_count
from .segment_speed_at_hr_service import (
    SYSTEMATIC_HR_DIFF_BPM,
    TARGET_HEART_RATES_BPM,
    load_speed_observations,
    pace_seconds_from_kmh,
)
from .temperature_quality import FLAG_PERIOD_DIFFERENCE, compare_temperature_periods, summarize_temperature

DEFAULT_TARGET_HR_BPM = 150.0
DEFAULT_MONTHS = 12
MIN_OBSERVATIONS = 30
MIN_SPAN_DAYS = 60
MIN_DEVIATION_IQR_BPM = 2.0
BASELINE_DAYS = 28
HISTORY_DAYS = 29
MIN_BASELINE_DAYS = 21
MIN_RESTING_HR_BPM = 30.0
MAX_RESTING_HR_BPM = 120.0
BELOW_MAX_BPM = -2.0
ABOVE_MIN_BPM = 2.0
MIN_GROUP_FOR_MEDIAN = 5
MIN_GROUP_FOR_QUARTILES = 8
TEMPORAL_MEDIAN_DIFF_DAYS = 90
AUTOMATIC_METHOD = "automatic"
MANUAL_METHOD = "manual"
POOR_QUALITY = {"poor", "bad", "invalid", "low"}

GROUP_BELOW = "BELOW_BASELINE"
GROUP_NEAR = "NEAR_BASELINE"
GROUP_ABOVE = "ABOVE_BASELINE"
RESTING_HR_GROUPS = (GROUP_BELOW, GROUP_NEAR, GROUP_ABOVE)

METHOD = (
    "D er løpeturens lokale kalenderdato. Analysen bruker registrert hvilepuls fra D minus 1. "
    "Hvilepuls på D inngår ikke i primæranalysen. Manglende verdi erstattes ikke med D minus 2 "
    "eller nærmeste tilgjengelige dato. "
    "RestingHeartRate.measurement_date er den kalenderdatoen synken ba Garmin om, "
    "uten dokumentert faktisk måletidspunkt. measurement_time lagres ikke av den nåværende synken. "
    "Analysen antar ikke at registrert hvilepuls er målt om morgenen eller under søvn. "
    "Garmins sjudagersgjennomsnitt brukes ikke. "
    "Personlig normalnivå er medianen av gyldige automatiske hvilepulsmålinger i de 28 kalenderdagene "
    "før eksponeringsdagen, fra D minus 29 til og med D minus 2, med minst 21 gyldige dager. "
    "Eksponeringsverdien inngår ikke i sin egen referanse, og senere dager brukes ikke. "
    "Avviket er resting_hr_bpm minus baseline_median_bpm. "
    "Løpsfarten er observert fart ved målpulsen, med én løpetur per lokal kalenderdag."
)
LIMITATIONS = (
    "Analysen er individuell og eksplorativ. Korrelasjon er ikke årsakseffekt. "
    "Lavere hvilepulsavvik antas ikke alltid å være gunstig. "
    "Treningsbelastning, søvn, sykdom, temperatur, alkohol og endringer i fysisk form "
    "kan påvirke både hvilepuls og løpsprestasjon. "
    "Det gjøres ingen matematisk korreksjon. "
    "Analysen identifiserer ikke sykdom eller overtrening og gir ingen medisinsk vurdering. "
    "Gruppene er operative analysegrenser, ikke medisinske terskelverdier. "
    "Analysen gir ingen treningsanbefaling."
)
BASELINE_METHOD = (
    "Median av gyldige automatiske hvilepulsmålinger i de 28 kalenderdagene før eksponeringsdagen. "
    "For en løpetur på dato D er eksponeringen D minus 1, og referansen er D minus 29 til og med D minus 2. "
    "Minst 21 unike dager kreves. Dager uten trening inngår når hvilepuls er registrert. "
    "Eksponeringsdagen og senere dager inngår ikke."
)


def _finite(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def resting_hr_value(value: Any) -> tuple[Optional[float], Optional[str]]:
    if value is None:
        return None, "MISSING_RESTING_HR"
    number = _finite(value)
    if number is None or number <= 0:
        return None, "INVALID_RESTING_HR"
    if number < MIN_RESTING_HR_BPM or number > MAX_RESTING_HR_BPM:
        return None, "INVALID_RESTING_HR"
    return number, None


def resting_hr_group(deviation_bpm: float) -> str:
    if deviation_bpm < BELOW_MAX_BPM:
        return GROUP_BELOW
    if deviation_bpm <= ABOVE_MIN_BPM:
        return GROUP_NEAR
    return GROUP_ABOVE


def _mad(values: list[float]) -> Optional[float]:
    if not values:
        return None
    center = float(median(values))
    return float(median([abs(value - center) for value in values]))


def _field(row: Any, name: str) -> Any:
    if isinstance(row, dict):
        return row.get(name)
    return getattr(row, name, None)


def _method(row: Any) -> Optional[str]:
    raw = _field(row, "measurement_method")
    if raw is None:
        return None
    text = str(raw).strip().lower()
    return text or None


def resting_hr_by_date(rows: list[Any]) -> dict[date, dict[str, Any]]:
    """Én gyldig automatisk verdi per kalenderdato. Originale rader endres ikke.

    Ukjent målemetode klassifiseres ikke som automatisk. Nåværende Garmin-klient
    merker dailyHeartRate som automatic, og synken lagrer den merkingen eller
    faller tilbake til automatic ved manglende felt. En lagret rad uten metode
    dokumenterer likevel ikke kilden, så den brukes ikke i primæranalysen.
    """
    grouped: dict[date, list[Any]] = {}
    for row in rows:
        measurement_day = _field(row, "measurement_date")
        if not isinstance(measurement_day, date):
            continue
        grouped.setdefault(measurement_day, []).append(row)

    resolved: dict[date, dict[str, Any]] = {}
    for day, items in grouped.items():
        automatic: list[float] = []
        poor = False
        invalid_reason = None
        manual = False
        unknown = False
        missing = False
        for row in items:
            method = _method(row)
            quality = str(_field(row, "measurement_quality") or "").strip().lower()
            if method == MANUAL_METHOD:
                manual = True
                continue
            if method != AUTOMATIC_METHOD:
                unknown = True
                continue
            if quality in POOR_QUALITY:
                poor = True
                continue
            value, reason = resting_hr_value(_field(row, "resting_heart_rate"))
            if reason == "MISSING_RESTING_HR":
                missing = True
                continue
            if reason:
                invalid_reason = reason
                continue
            automatic.append(value)
        if not automatic:
            if poor:
                resolved[day] = {"value": None, "reason": "POOR_RESTING_HR_QUALITY"}
            elif invalid_reason:
                resolved[day] = {"value": None, "reason": invalid_reason}
            elif manual and not unknown:
                resolved[day] = {"value": None, "reason": "MANUAL_RESTING_HR"}
            elif unknown:
                resolved[day] = {"value": None, "reason": "UNKNOWN_MEASUREMENT_METHOD"}
            elif manual:
                resolved[day] = {"value": None, "reason": "MANUAL_RESTING_HR"}
            elif missing:
                resolved[day] = {"value": None, "reason": "MISSING_RESTING_HR"}
            else:
                resolved[day] = {"value": None, "reason": "MISSING_RESTING_HR"}
            continue
        if len(set(automatic)) > 1:
            resolved[day] = {"value": None, "reason": "CONFLICTING_RESTING_HR"}
            continue
        resolved[day] = {"value": automatic[0], "reason": None}
    return resolved


def baseline_for_exposure(exposure_day: date, daily: dict[date, dict[str, Any]]) -> dict[str, Any]:
    start = exposure_day - timedelta(days=BASELINE_DAYS)
    end = exposure_day - timedelta(days=1)
    values = []
    day = start
    while day <= end:
        item = daily.get(day)
        if item and item.get("value") is not None:
            values.append(float(item["value"]))
        day += timedelta(days=1)
    median_bpm = float(median(values)) if values else None
    return {
        "baseline_median_bpm": median_bpm,
        "baseline_mad_bpm": _mad(values),
        "baseline_valid_days": len(values),
        "baseline_coverage_pct": 100.0 * len(values) / BASELINE_DAYS,
        "baseline_start": start.isoformat(),
        "baseline_end": end.isoformat(),
        "sufficient": len(values) >= MIN_BASELINE_DAYS and median_bpm is not None,
    }


def _median_or_none(values: list[float]) -> Optional[float]:
    if not values:
        return None
    return float(median(values))


def _temperature_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "temperature": row.get("temperature"),
            "temperature_source": row.get("temperature_source"),
            "temperature_flags": row.get("temperature_flags") or [],
        }
        for row in rows
    ]


def _group_summary(group: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    count = len(rows)
    show_median = count >= MIN_GROUP_FOR_MEDIAN
    show_quartiles = count >= MIN_GROUP_FOR_QUARTILES
    speeds = [float(row["speed_kmh"]) for row in rows]
    paces = [pace_seconds_from_kmh(speed) for speed in speeds]
    known_paces = [float(value) for value in paces if value is not None]
    temperature = summarize_temperature(_temperature_rows(rows))
    return {
        "group": group,
        "activity_count": count,
        "median_resting_hr_bpm": _median_or_none([float(row["resting_hr_bpm"]) for row in rows]) if show_median else None,
        "median_baseline_hr_bpm": _median_or_none([float(row["baseline_median_bpm"]) for row in rows]) if show_median else None,
        "median_deviation_bpm": _median_or_none([float(row["resting_hr_deviation_bpm"]) for row in rows]) if show_median else None,
        "median_speed_kmh": _median_or_none(speeds) if show_median else None,
        "median_pace_seconds_per_km": _median_or_none(known_paces) if show_median and len(known_paces) == count else None,
        "q1_speed_kmh": _percentile(speeds, 0.25) if show_quartiles else None,
        "q3_speed_kmh": _percentile(speeds, 0.75) if show_quartiles else None,
        "median_actual_hr": _median_or_none([float(row["hr"]) for row in rows]) if show_median else None,
        "median_temperature_c": temperature["median_temperature_c"] if show_median else None,
        "temperature_coverage_pct": temperature["temperature_coverage_pct"],
        "quality": _quality_from_count(count),
    }


def _confounders(groups: dict[str, list[dict[str, Any]]]) -> list[str]:
    reasons: list[str] = []
    populated = [group for group in RESTING_HR_GROUPS if len(groups[group]) >= MIN_GROUP_FOR_MEDIAN]
    for index, left in enumerate(populated):
        for right in populated[index + 1 :]:
            left_hr = median([float(row["hr"]) for row in groups[left]])
            right_hr = median([float(row["hr"]) for row in groups[right]])
            if abs(left_hr - right_hr) > SYSTEMATIC_HR_DIFF_BPM + 1e-12:
                reasons.append("SYSTEMATIC_HR_DIFFERENCE")
            comparison = compare_temperature_periods(
                summarize_temperature(_temperature_rows(groups[left])),
                summarize_temperature(_temperature_rows(groups[right])),
            )
            if FLAG_PERIOD_DIFFERENCE in comparison["reasons"]:
                reasons.append(FLAG_PERIOD_DIFFERENCE)
            left_days = sorted(row["local_day"] for row in groups[left])
            right_days = sorted(row["local_day"] for row in groups[right])
            if abs((left_days[len(left_days) // 2] - right_days[len(right_days) // 2]).days) > TEMPORAL_MEDIAN_DIFF_DAYS:
                reasons.append("TEMPORAL_DISTRIBUTION_DIFFERENCE")
    if any(row.get("temperature") is None for rows in groups.values() for row in rows):
        reasons.append("MISSING_TEMPERATURE")
    return list(dict.fromkeys(reasons))


def resting_hr_speed_response(
    db: Session,
    as_of: date,
    months: int = DEFAULT_MONTHS,
    target_hr_bpm: float = DEFAULT_TARGET_HR_BPM,
    loaded: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    if months not in ALLOWED_HISTORY_MONTHS:
        raise ValueError("months må være 3, 6, 12, 24 eller 36")
    target = float(target_hr_bpm)
    if target not in TARGET_HEART_RATES_BPM:
        raise ValueError("target_hr_bpm må være 120, 130, 140, 150, 160 eller 170")

    window = history_window(as_of, months)
    if loaded is None:
        loaded = load_speed_observations(db, as_of, window["start"], window["end"])
    observations = [row for row in loaded["observations"] if row["target_hr_bpm"] == target]
    activity_ids = [row["activity_id"] for row in observations]
    starts: dict[str, datetime] = {}
    incomplete_ids: set[str] = set()
    if activity_ids:
        for activity_id, start_time, duration in (
            db.query(Activity.activity_id, Activity.start_time, Activity.duration)
            .filter(Activity.activity_id.in_(activity_ids))
            .all()
        ):
            key = str(activity_id)
            if duration is None or float(duration) <= 0:
                incomplete_ids.add(key)
                continue
            instant = start_time if isinstance(start_time, datetime) else None
            if instant is not None and instant.tzinfo is None:
                instant = instant.replace(tzinfo=timezone.utc)
            if instant is not None:
                starts[key] = instant

    exclusion_counts: dict[str, int] = {}
    if incomplete_ids:
        exclusion_counts["INCOMPLETE_ACTIVITY"] = len(incomplete_ids)
        observations = [row for row in observations if row["activity_id"] not in incomplete_ids]

    history_start = window["start"] - timedelta(days=HISTORY_DAYS)
    resting_rows = (
        db.query(RestingHeartRate)
        .filter(
            RestingHeartRate.measurement_date >= history_start,
            RestingHeartRate.measurement_date <= window["end"],
        )
        .all()
    )
    daily = resting_hr_by_date(resting_rows)
    method_counts: dict[str, int] = {}
    for row in resting_rows:
        label = _method(row) or "unknown"
        method_counts[label] = method_counts.get(label, 0) + 1

    matched_candidates = []
    for observation in observations:
        start = starts.get(observation["activity_id"])
        if start is None:
            exclusion_counts["INVALID_ACTIVITY_START"] = exclusion_counts.get("INVALID_ACTIVITY_START", 0) + 1
            continue
        local_day = observation["local_day"]
        exposure_day = local_day - timedelta(days=1)
        resting = daily.get(exposure_day)
        if resting is None:
            exclusion_counts["MISSING_RESTING_HR"] = exclusion_counts.get("MISSING_RESTING_HR", 0) + 1
            continue
        if resting.get("reason"):
            exclusion_counts[resting["reason"]] = exclusion_counts.get(resting["reason"], 0) + 1
            continue
        matched_candidates.append(
            {
                **observation,
                "start": start,
                "exposure_day": exposure_day,
                "resting_hr_bpm": float(resting["value"]),
            }
        )

    by_day: dict[date, list[dict[str, Any]]] = {}
    for row in matched_candidates:
        by_day.setdefault(row["local_day"], []).append(row)
    selected = []
    for rows in by_day.values():
        rows.sort(key=lambda item: (item["start"], item["activity_id"]))
        selected.append(rows[0])
        extra = len(rows) - 1
        if extra:
            exclusion_counts["MULTIPLE_ACTIVITIES_SAME_DAY"] = (
                exclusion_counts.get("MULTIPLE_ACTIVITIES_SAME_DAY", 0) + extra
            )

    valid = []
    baseline_ready = 0
    for row in selected:
        baseline = baseline_for_exposure(row["exposure_day"], daily)
        if not baseline["sufficient"]:
            exclusion_counts["INSUFFICIENT_BASELINE_HISTORY"] = (
                exclusion_counts.get("INSUFFICIENT_BASELINE_HISTORY", 0) + 1
            )
            continue
        baseline_ready += 1
        deviation = float(row["resting_hr_bpm"]) - float(baseline["baseline_median_bpm"])
        valid.append(
            {
                **row,
                **baseline,
                "resting_hr_deviation_bpm": deviation,
            }
        )

    valid.sort(key=lambda item: (item["local_day"], item["activity_id"]))
    deviations = [float(row["resting_hr_deviation_bpm"]) for row in valid]
    speeds = [float(row["speed_kmh"]) for row in valid]
    first_day = valid[0]["local_day"] if valid else None
    last_day = valid[-1]["local_day"] if valid else None
    deviation_iqr = None
    if deviations:
        q1 = _percentile(deviations, 0.25)
        q3 = _percentile(deviations, 0.75)
        if q1 is not None and q3 is not None:
            deviation_iqr = float(q3 - q1)

    reasons: list[str] = []
    if len(valid) < MIN_OBSERVATIONS:
        reasons.append("INSUFFICIENT_OBSERVATIONS")
    if first_day is None or last_day is None or (last_day - first_day).days < MIN_SPAN_DAYS:
        reasons.append("INSUFFICIENT_DATE_SPAN")
    if deviation_iqr is None or deviation_iqr < MIN_DEVIATION_IQR_BPM:
        reasons.append("INSUFFICIENT_RESTING_HR_VARIATION")
    if len(set(speeds)) < 2:
        reasons.append("NO_SPEED_VARIATION")
    rho = None if reasons else spearman_rho(deviations, speeds)
    if not reasons and rho is None:
        reasons.append("INSUFFICIENT_DATA")

    grouped: dict[str, list[dict[str, Any]]] = {group: [] for group in RESTING_HR_GROUPS}
    for row in valid:
        grouped[resting_hr_group(float(row["resting_hr_deviation_bpm"]))].append(row)
    quality_reasons = list(dict.fromkeys(reasons + _confounders(grouped)))
    eligible = len(observations)
    eligible_days = len({row["local_day"] for row in observations})
    valid_days = sum(1 for item in daily.values() if item.get("value") is not None)
    baseline_days = 0
    for exposure_day, item in daily.items():
        if item.get("value") is None:
            continue
        if baseline_for_exposure(exposure_day, daily)["sufficient"]:
            baseline_days += 1
    elapsed = time.perf_counter() - started
    return {
        "status": "VALID" if rho is not None else "INSUFFICIENT_DATA",
        "target_hr_bpm": target,
        "analysis_period": {
            "as_of_date": as_of.isoformat(),
            "months": months,
            "start": window["start"].isoformat(),
            "end": window["end"].isoformat(),
        },
        "coverage": {
            "eligible_activity_count": eligible,
            "eligible_day_count": eligible_days,
            "matched_resting_hr_count": len(matched_candidates),
            "valid_baseline_count": baseline_ready,
            "valid_observation_count": len(valid),
            "resting_hr_coverage_pct": None if eligible == 0 else 100.0 * len(matched_candidates) / eligible,
            "analysis_coverage_pct": None if eligible_days == 0 else 100.0 * len(valid) / eligible_days,
            "excluded_activity_count": eligible - len(valid),
            "exclusion_counts": dict(sorted(exclusion_counts.items())),
            "first_observation_date": None if first_day is None else first_day.isoformat(),
            "last_observation_date": None if last_day is None else last_day.isoformat(),
            "resting_hr_record_count": len(resting_rows),
            "valid_resting_hr_day_count": valid_days,
            "days_with_baseline_count": baseline_days,
            "measurement_method_counts": dict(sorted(method_counts.items())),
            "resting_hr_deviation_iqr_bpm": deviation_iqr,
            "resting_hr_coverage_denominator": "eligible_activity_count",
            "analysis_coverage_denominator": "eligible_day_count",
            "coverage_definition": (
                "Hvilepulsdekning er løpeturer med gyldig automatisk hvilepuls foregående lokale kalenderdag, "
                "delt på kvalifiserte løpeturer med observert fart ved målpulsen. "
                "Analysedekning er gyldige observasjoner delt på kvalifiserte løpedager. "
                "Referansetallet er valgte løpedager med tilstrekkelig 28-dagers historikk."
            ),
        },
        "baseline_method": {
            "description": BASELINE_METHOD,
            "window_days": BASELINE_DAYS,
            "minimum_valid_days": MIN_BASELINE_DAYS,
            "excludes_exposure_day": True,
            "uses_seven_day_average": False,
        },
        "correlation": {
            "status": "VALID" if rho is not None else "INSUFFICIENT_DATA",
            "spearman_rho": rho,
            "quality_reasons": reasons,
            "minimum_observations": MIN_OBSERVATIONS,
            "minimum_span_days": MIN_SPAN_DAYS,
            "minimum_deviation_iqr_bpm": MIN_DEVIATION_IQR_BPM,
        },
        "resting_hr_groups": [_group_summary(group, grouped[group]) for group in RESTING_HR_GROUPS],
        "quality_reasons": quality_reasons,
        "limitations": LIMITATIONS,
        "method": METHOD,
        "parameters": {
            "default_months": DEFAULT_MONTHS,
            "baseline_days": BASELINE_DAYS,
            "history_days": HISTORY_DAYS,
            "minimum_baseline_days": MIN_BASELINE_DAYS,
            "min_resting_hr_bpm": MIN_RESTING_HR_BPM,
            "max_resting_hr_bpm": MAX_RESTING_HR_BPM,
            "below_baseline_bpm": BELOW_MAX_BPM,
            "above_baseline_bpm": ABOVE_MIN_BPM,
            "min_observations": MIN_OBSERVATIONS,
            "min_span_days": MIN_SPAN_DAYS,
            "min_deviation_iqr_bpm": MIN_DEVIATION_IQR_BPM,
            "exposure_lag_days": 1,
            "same_day_resting_hr_used": False,
            "missing_day_replaced": False,
            "measurement_time_used_as_clock": False,
            "unknown_method_treated_as_automatic": False,
        },
        "calculation_seconds": round(elapsed, 4),
    }
