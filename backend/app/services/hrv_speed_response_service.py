"""Eksplorativ sammenheng mellom nattlig HRV-avvik og løpsfart ved samme puls.

Leser lagret HRV, søvn og løpssegmenter. Skriver ingenting, endrer ikke
Garmin-baseline og kaller ikke Garmin. measurement_time ved midnatt brukes
ikke som dokumentasjon på måletidspunkt.
"""

from __future__ import annotations

import math
import time
from datetime import date, datetime, time as dt_time, timedelta, timezone
from statistics import median
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..database.models.activity import Activity
from ..database.models.sleep import HRV, Sleep
from .activity_time import local_date_from_utc
from .load_speed_response_service import history_window, spearman_rho
from .segment_hr_history_service import ALLOWED_HISTORY_MONTHS, _percentile
from .segment_hr_trend_service import _quality_from_count
from .segment_speed_at_hr_service import (
    SYSTEMATIC_HR_DIFF_BPM,
    TARGET_HEART_RATES_BPM,
    load_speed_observations,
    pace_seconds_from_kmh,
)
from .sleep_speed_response_service import (
    SLEEP_MARGIN_DAYS,
    _sleep_record,
    match_sleep_for_activity,
    sleep_hours,
)
from .temperature_quality import FLAG_PERIOD_DIFFERENCE, compare_temperature_periods, summarize_temperature

DEFAULT_TARGET_HR_BPM = 150.0
DEFAULT_MONTHS = 12
MIN_OBSERVATIONS = 30
MIN_SPAN_DAYS = 60
MIN_DEVIATION_IQR_PCT = 5.0
BASELINE_DAYS = 28
MIN_BASELINE_NIGHTS = 21
MIN_HRV_MS = 5.0
MAX_HRV_MS = 250.0
BELOW_MAX_PCT = -10.0
ABOVE_MIN_PCT = 10.0
MIN_GROUP_FOR_MEDIAN = 5
MIN_GROUP_FOR_QUARTILES = 8
TEMPORAL_MEDIAN_DIFF_DAYS = 90
SLEEP_DURATION_DIFF_HOURS = 1.0
NIGHTLY_TYPE = "during_sleep"
POOR_QUALITY = {"poor", "bad", "invalid", "low"}

GROUP_BELOW = "BELOW_BASELINE"
GROUP_NEAR = "NEAR_BASELINE"
GROUP_ABOVE = "ABOVE_BASELINE"
HRV_GROUPS = (GROUP_BELOW, GROUP_NEAR, GROUP_ABOVE)

METHOD = (
    "Nattlig HRV er lagret rmssd fra Garmin lastNightAvg med measurement_type during_sleep. "
    "measurement_time settes av synken til midnatt UTC og brukes ikke som måletidspunkt. "
    "Garmin-dokumentasjonen knytter lastNightAvg for en kalenderdato til natten som ble avsluttet den morgenen. "
    "Løpeturen kobles først til siste avsluttede søvn med dokumentert oppvåkning. "
    "HRV-datoen må være den lokale oppvåkningsdatoen. Datoforskyvning velges ikke ut fra korrelasjon. "
    "Personlig normalnivå er medianen av gyldige nattlige HRV-verdier de foregående 28 kalenderdagene, "
    "med minst 21 gyldige netter. Den aktuelle natten inngår ikke i sin egen referanse. "
    "Avvik i prosent er 100 * (nattlig HRV - baseline-median) / baseline-median. "
    "Løpsfarten er observert fart ved målpulsen, med én løpetur per natt."
)
LIMITATIONS = (
    "Analysen er individuell og eksplorativ. Korrelasjon er ikke årsakseffekt. "
    "Høyere HRV antas ikke å være bedre. "
    "Treningsbelastning, sykdom, søvn, temperatur og endringer i fysisk form kan påvirke både HRV og løpsfart. "
    "Det gjøres ingen matematisk korreksjon og ingen medisinsk vurdering. "
    "Gruppene er operative analysegrenser, ikke fysiologiske klassifikasjoner. "
    "Analysen gir ingen treningsanbefaling."
)
BASELINE_METHOD = (
    "Rullerende median av gyldige nattlige HRV-målinger i de 28 kalenderdagene før den aktuelle natten. "
    "Minst 21 unike netter kreves. Garmin sine lagrede baseline-verdier brukes ikke og overskrives ikke."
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


def hrv_value(rmssd: Any) -> tuple[Optional[float], Optional[str]]:
    if rmssd is None:
        return None, "MISSING_HRV"
    number = _finite(rmssd)
    if number is None or number < 0:
        return None, "INVALID_HRV"
    if number == 0:
        return None, "INVALID_HRV"
    if number < MIN_HRV_MS or number > MAX_HRV_MS:
        return None, "INVALID_HRV"
    return number, None


def hrv_group(deviation_pct: float) -> str:
    if deviation_pct < BELOW_MAX_PCT:
        return GROUP_BELOW
    if deviation_pct <= ABOVE_MIN_PCT:
        return GROUP_NEAR
    return GROUP_ABOVE


def _mad(values: list[float]) -> Optional[float]:
    if not values:
        return None
    center = float(median(values))
    return float(median([abs(value - center) for value in values]))


def _synthetic_midnight(value: Any) -> bool:
    if not isinstance(value, datetime):
        return False
    instant = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    instant = instant.astimezone(timezone.utc)
    return instant.timetz().replace(tzinfo=None) == dt_time(0, 0)


def nightly_hrv_by_date(rows: list[HRV]) -> dict[date, dict[str, Any]]:
    """Én nattlig verdi per dato. Originale rader endres ikke."""
    grouped: dict[date, list[HRV]] = {}
    for row in rows:
        measurement_day = row.measurement_date
        if not isinstance(measurement_day, date):
            continue
        grouped.setdefault(measurement_day, []).append(row)

    resolved: dict[date, dict[str, Any]] = {}
    for day, items in grouped.items():
        nightly = []
        unknown = False
        poor = False
        invalid_reason = None
        for row in items:
            measurement_type = (row.measurement_type or "").strip().lower() or None
            if measurement_type is None:
                unknown = True
                continue
            if measurement_type != NIGHTLY_TYPE:
                continue
            quality = (row.measurement_quality or "").strip().lower()
            if quality in POOR_QUALITY:
                poor = True
                continue
            value, reason = hrv_value(row.rmssd)
            if reason:
                invalid_reason = reason
                continue
            nightly.append(
                {
                    "value": value,
                    "synthetic_midnight": _synthetic_midnight(row.measurement_time),
                }
            )
        if not nightly:
            if poor:
                resolved[day] = {"value": None, "reason": "POOR_HRV_QUALITY"}
            elif unknown:
                resolved[day] = {"value": None, "reason": "UNKNOWN_HRV_SOURCE"}
            elif invalid_reason:
                resolved[day] = {"value": None, "reason": invalid_reason}
            elif any((row.measurement_type or "").strip() for row in items):
                resolved[day] = {"value": None, "reason": "UNKNOWN_HRV_SOURCE"}
            else:
                resolved[day] = {"value": None, "reason": "MISSING_HRV"}
            continue
        values = {item["value"] for item in nightly}
        if len(values) > 1:
            resolved[day] = {"value": None, "reason": "CONFLICTING_HRV_MEASUREMENTS"}
            continue
        resolved[day] = {
            "value": nightly[0]["value"],
            "reason": None,
            "synthetic_midnight": all(item["synthetic_midnight"] for item in nightly),
        }
    return resolved


def baseline_for_night(night: date, nightly: dict[date, dict[str, Any]]) -> dict[str, Any]:
    start = night - timedelta(days=BASELINE_DAYS)
    end = night - timedelta(days=1)
    values = []
    day = start
    while day <= end:
        item = nightly.get(day)
        if item and item.get("value") is not None:
            values.append(float(item["value"]))
        day += timedelta(days=1)
    median_ms = float(median(values)) if values else None
    return {
        "baseline_median_ms": median_ms,
        "baseline_mad_ms": _mad(values),
        "baseline_valid_nights": len(values),
        "baseline_coverage_pct": 100.0 * len(values) / BASELINE_DAYS,
        "baseline_start": start.isoformat(),
        "baseline_end": end.isoformat(),
        "sufficient": len(values) >= MIN_BASELINE_NIGHTS and median_ms is not None and median_ms > 0,
    }


def _median_or_none(values: list[float]) -> Optional[float]:
    if not values:
        return None
    return float(median(values))


def _group_summary(group: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    count = len(rows)
    show_median = count >= MIN_GROUP_FOR_MEDIAN
    show_quartiles = count >= MIN_GROUP_FOR_QUARTILES
    speeds = [float(row["speed_kmh"]) for row in rows]
    paces = [pace_seconds_from_kmh(speed) for speed in speeds]
    known_paces = [float(value) for value in paces if value is not None]
    temperatures = [row for row in rows if row.get("temperature") is not None]
    temperature = summarize_temperature(
        [
            {
                "temperature": row.get("temperature"),
                "temperature_source": row.get("temperature_source"),
                "temperature_flags": row.get("temperature_flags") or [],
            }
            for row in rows
        ]
    )
    sleep_values = [float(row["sleep_hours"]) for row in rows if row.get("sleep_hours") is not None]
    return {
        "group": group,
        "activity_count": count,
        "median_hrv_ms": _median_or_none([float(row["hrv_ms"]) for row in rows]) if show_median else None,
        "median_baseline_hrv_ms": _median_or_none([float(row["baseline_median_ms"]) for row in rows]) if show_median else None,
        "median_hrv_deviation_pct": _median_or_none([float(row["hrv_deviation_pct"]) for row in rows]) if show_median else None,
        "median_speed_kmh": _median_or_none(speeds) if show_median else None,
        "median_pace_seconds_per_km": _median_or_none(known_paces) if show_median and len(known_paces) == count else None,
        "q1_speed_kmh": _percentile(speeds, 0.25) if show_quartiles else None,
        "q3_speed_kmh": _percentile(speeds, 0.75) if show_quartiles else None,
        "median_actual_hr": _median_or_none([float(row["hr"]) for row in rows]) if show_median else None,
        "median_temperature_c": temperature["median_temperature_c"] if show_median else None,
        "median_sleep_hours": _median_or_none(sleep_values) if show_median and sleep_values else None,
        "quality": _quality_from_count(count),
    }


def _confounders(groups: dict[str, list[dict[str, Any]]]) -> list[str]:
    reasons: list[str] = []
    populated = [group for group in HRV_GROUPS if len(groups[group]) >= MIN_GROUP_FOR_MEDIAN]
    for index, left in enumerate(populated):
        for right in populated[index + 1 :]:
            left_hr = median([float(row["hr"]) for row in groups[left]])
            right_hr = median([float(row["hr"]) for row in groups[right]])
            if abs(left_hr - right_hr) > SYSTEMATIC_HR_DIFF_BPM + 1e-12:
                reasons.append("SYSTEMATIC_HR_DIFFERENCE")
            left_temp = summarize_temperature(
                [
                    {
                        "temperature": row.get("temperature"),
                        "temperature_source": row.get("temperature_source"),
                        "temperature_flags": row.get("temperature_flags") or [],
                    }
                    for row in groups[left]
                ]
            )
            right_temp = summarize_temperature(
                [
                    {
                        "temperature": row.get("temperature"),
                        "temperature_source": row.get("temperature_source"),
                        "temperature_flags": row.get("temperature_flags") or [],
                    }
                    for row in groups[right]
                ]
            )
            comparison = compare_temperature_periods(left_temp, right_temp)
            if FLAG_PERIOD_DIFFERENCE in comparison["reasons"]:
                reasons.append(FLAG_PERIOD_DIFFERENCE)
            left_sleep = [float(row["sleep_hours"]) for row in groups[left] if row.get("sleep_hours") is not None]
            right_sleep = [float(row["sleep_hours"]) for row in groups[right] if row.get("sleep_hours") is not None]
            if len(left_sleep) >= MIN_GROUP_FOR_MEDIAN and len(right_sleep) >= MIN_GROUP_FOR_MEDIAN:
                if abs(median(left_sleep) - median(right_sleep)) >= SLEEP_DURATION_DIFF_HOURS:
                    reasons.append("SLEEP_DURATION_DIFFERENCE")
            elif len(left_sleep) < len(groups[left]) or len(right_sleep) < len(groups[right]):
                reasons.append("MISSING_SLEEP_DURATION")
            left_days = sorted(row["local_day"] for row in groups[left])
            right_days = sorted(row["local_day"] for row in groups[right])
            if abs((left_days[len(left_days) // 2] - right_days[len(right_days) // 2]).days) > TEMPORAL_MEDIAN_DIFF_DAYS:
                reasons.append("TEMPORAL_DISTRIBUTION_DIFFERENCE")
    if any(row.get("temperature") is None for rows in groups.values() for row in rows):
        reasons.append("MISSING_TEMPERATURE")
    if any(row.get("sleep_hours") is None for rows in groups.values() for row in rows):
        reasons.append("MISSING_SLEEP_DURATION")
    return list(dict.fromkeys(reasons))


def hrv_speed_response(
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

    sleep_rows = (
        db.query(Sleep)
        .filter(
            Sleep.sleep_date >= window["start"] - timedelta(days=SLEEP_MARGIN_DAYS + BASELINE_DAYS),
            Sleep.sleep_date <= window["end"] + timedelta(days=1),
        )
        .all()
    )
    sleeps = [_sleep_record(row) for row in sleep_rows]
    hrv_rows = (
        db.query(HRV)
        .filter(
            HRV.measurement_date >= window["start"] - timedelta(days=BASELINE_DAYS + SLEEP_MARGIN_DAYS),
            HRV.measurement_date <= window["end"] + timedelta(days=1),
        )
        .all()
    )
    nightly = nightly_hrv_by_date(hrv_rows)

    matched_candidates = []
    for observation in observations:
        start = starts.get(observation["activity_id"])
        if start is None:
            exclusion_counts["INVALID_ACTIVITY_START"] = exclusion_counts.get("INVALID_ACTIVITY_START", 0) + 1
            continue
        sleep_match = match_sleep_for_activity(start, observation["local_day"], sleeps)
        if sleep_match["reason"] or not sleep_match["sleep"] or sleep_match["sleep"].get("wake_time") is None:
            exclusion_counts["UNCERTAIN_DATE_MATCH"] = exclusion_counts.get("UNCERTAIN_DATE_MATCH", 0) + 1
            continue
        wake = sleep_match["sleep"]["wake_time"]
        night = local_date_from_utc(wake)
        hrv = nightly.get(night)
        if hrv is None:
            # HRV på en annen dato forskyves ikke for å passe løpeturen.
            other_dates = {observation["local_day"], sleep_match["sleep"].get("sleep_date")}
            if any(nightly.get(day) and nightly[day].get("value") is not None for day in other_dates if day != night):
                exclusion_counts["UNCERTAIN_DATE_MATCH"] = exclusion_counts.get("UNCERTAIN_DATE_MATCH", 0) + 1
            else:
                exclusion_counts["MISSING_HRV"] = exclusion_counts.get("MISSING_HRV", 0) + 1
            continue
        if hrv.get("reason"):
            exclusion_counts[hrv["reason"]] = exclusion_counts.get(hrv["reason"], 0) + 1
            continue
        hours, _sleep_reason = sleep_hours(sleep_match["sleep"].get("total_sleep_time"))
        matched_candidates.append(
            {
                **observation,
                "start": start,
                "night": night,
                "hrv_ms": float(hrv["value"]),
                "sleep_hours": hours,
                "synthetic_midnight": bool(hrv.get("synthetic_midnight")),
            }
        )

    by_night: dict[date, list[dict[str, Any]]] = {}
    for row in matched_candidates:
        by_night.setdefault(row["night"], []).append(row)
    selected = []
    for rows in by_night.values():
        rows.sort(key=lambda item: (item["start"], item["activity_id"]))
        selected.append(rows[0])
        extra = len(rows) - 1
        if extra:
            exclusion_counts["MULTIPLE_ACTIVITIES_AFTER_SAME_NIGHT"] = (
                exclusion_counts.get("MULTIPLE_ACTIVITIES_AFTER_SAME_NIGHT", 0) + extra
            )

    valid = []
    baseline_ready = 0
    for row in selected:
        baseline = baseline_for_night(row["night"], nightly)
        if not baseline["sufficient"]:
            exclusion_counts["INSUFFICIENT_BASELINE_HISTORY"] = exclusion_counts.get("INSUFFICIENT_BASELINE_HISTORY", 0) + 1
            continue
        baseline_ready += 1
        deviation_ms = float(row["hrv_ms"]) - float(baseline["baseline_median_ms"])
        deviation_pct = 100.0 * deviation_ms / float(baseline["baseline_median_ms"])
        valid.append(
            {
                **row,
                **baseline,
                "hrv_deviation_ms": deviation_ms,
                "hrv_deviation_pct": deviation_pct,
            }
        )

    valid.sort(key=lambda item: (item["local_day"], item["activity_id"]))
    deviations = [float(row["hrv_deviation_pct"]) for row in valid]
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
    if deviation_iqr is None or deviation_iqr < MIN_DEVIATION_IQR_PCT:
        reasons.append("INSUFFICIENT_HRV_VARIATION")
    if len(set(speeds)) < 2:
        reasons.append("NO_SPEED_VARIATION")
    rho = None if reasons else spearman_rho(deviations, speeds)
    if not reasons and rho is None:
        reasons.append("INSUFFICIENT_DATA")

    grouped: dict[str, list[dict[str, Any]]] = {group: [] for group in HRV_GROUPS}
    for row in valid:
        grouped[hrv_group(float(row["hrv_deviation_pct"]))].append(row)
    quality_reasons = list(dict.fromkeys(reasons + _confounders(grouped)))
    eligible = len(observations)
    valid_nights = sum(1 for item in nightly.values() if item.get("value") is not None)
    baseline_nights = 0
    for night, item in nightly.items():
        if item.get("value") is None:
            continue
        if baseline_for_night(night, nightly)["sufficient"]:
            baseline_nights += 1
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
            "matched_hrv_count": len(matched_candidates),
            "selected_night_count": len(selected),
            "valid_baseline_count": baseline_ready,
            "valid_observation_count": len(valid),
            "hrv_coverage_pct": None if eligible == 0 else 100.0 * len(matched_candidates) / eligible,
            "baseline_coverage_pct": None if not matched_candidates else 100.0 * baseline_ready / len(selected) if selected else None,
            "excluded_activity_count": eligible - len(valid),
            "exclusion_counts": dict(sorted(exclusion_counts.items())),
            "first_observation_date": None if first_day is None else first_day.isoformat(),
            "last_observation_date": None if last_day is None else last_day.isoformat(),
            "nightly_hrv_count": valid_nights,
            "nights_with_baseline_count": baseline_nights,
            "hrv_deviation_iqr_pct": deviation_iqr,
            "hrv_coverage_denominator": "eligible_activity_count",
            "baseline_coverage_denominator": "selected_night_count",
            "coverage_definition": (
                "HRV-dekning er løpeturer med dokumentert nattlig HRV delt på kvalifiserte løpeturer. "
                "Referansedekning er netter med tilstrekkelig 28-dagers historikk delt på valgte netter etter regelen om én løpetur per natt."
            ),
        },
        "baseline_method": {
            "description": BASELINE_METHOD,
            "window_days": BASELINE_DAYS,
            "minimum_valid_nights": MIN_BASELINE_NIGHTS,
            "excludes_current_night": True,
            "uses_garmin_baseline": False,
        },
        "correlation": {
            "status": "VALID" if rho is not None else "INSUFFICIENT_DATA",
            "spearman_rho": rho,
            "quality_reasons": reasons,
            "minimum_observations": MIN_OBSERVATIONS,
            "minimum_span_days": MIN_SPAN_DAYS,
            "minimum_deviation_iqr_pct": MIN_DEVIATION_IQR_PCT,
        },
        "hrv_groups": [_group_summary(group, grouped[group]) for group in HRV_GROUPS],
        "quality_reasons": quality_reasons,
        "limitations": LIMITATIONS,
        "method": METHOD,
        "parameters": {
            "default_months": DEFAULT_MONTHS,
            "baseline_days": BASELINE_DAYS,
            "minimum_baseline_nights": MIN_BASELINE_NIGHTS,
            "min_hrv_ms": MIN_HRV_MS,
            "max_hrv_ms": MAX_HRV_MS,
            "below_baseline_pct": BELOW_MAX_PCT,
            "above_baseline_pct": ABOVE_MIN_PCT,
            "min_observations": MIN_OBSERVATIONS,
            "min_span_days": MIN_SPAN_DAYS,
            "min_deviation_iqr_pct": MIN_DEVIATION_IQR_PCT,
            "measurement_time_used_as_clock": False,
            "date_shift_selected_by_correlation": False,
        },
        "calculation_seconds": round(elapsed, 4),
    }
