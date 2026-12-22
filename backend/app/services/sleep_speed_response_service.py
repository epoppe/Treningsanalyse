"""Eksplorativ sammenheng mellom søvnvarighet og løpsfart ved samme puls.

Leser lagret søvn og lagrede løpssegmenter. Skriver ingenting, leser ikke FIT
og kaller ikke Garmin. Søvnvarighet erstattes ikke med tid mellom leggetid
og oppvåkning.
"""

from __future__ import annotations

import math
import time
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..database.models.activity import Activity
from ..database.models.sleep import Sleep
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
MIN_SLEEP_IQR_HOURS = 0.5
MIN_SLEEP_HOURS = 2.0
MAX_SLEEP_HOURS = 14.0
MAX_WAKE_TO_START = timedelta(hours=24)
SHORT_MAX_HOURS = 6.5
LONG_MIN_HOURS = 7.5
MIN_GROUP_FOR_MEDIAN = 5
MIN_GROUP_FOR_QUARTILES = 8
TEMPORAL_MEDIAN_DIFF_DAYS = 90
SLEEP_MARGIN_DAYS = 2
SLEEP_HISTORY_DAYS = 40

GROUP_SHORT = "SHORT"
GROUP_INTERMEDIATE = "INTERMEDIATE"
GROUP_LONG = "LONG"
SLEEP_GROUPS = (GROUP_SHORT, GROUP_INTERMEDIATE, GROUP_LONG)

METHOD = (
    "Hver kvalifisert løpetur kobles til siste avsluttede hovedsøvn med dokumentert oppvåkning før aktivitetsstart, "
    "og høyst 24 timer mellom oppvåkning og start. Søvnvarighet er lagret total_sleep_time omregnet fra sekunder til timer. "
    "Løpsfarten er observert fart ved målpulsen fra lagrede segmenter, med én observasjon per aktivitet. "
    "Når flere kvalifiserte løpeturer følger samme søvnperiode, brukes den første. "
    "Spearman-korrelasjon beregnes bare ved minst 30 observasjoner, minst 60 dager mellom første og siste observasjon, "
    "interkvartilbredde i søvn på minst 30 minutter og variasjon i løpsfart."
)
LIMITATIONS = (
    "Analysen er individuell, historisk og eksplorativ. Korrelasjon er ikke årsakseffekt. "
    "Søvndato alene dokumenterer ikke oppvåkning før løpeturen, og slike koblinger inngår ikke i primæranalysen. "
    "Garmin-søvndato forskyves ikke automatisk med én dag. "
    "Fysisk form, temperatur, faktisk puls og når i perioden løpeturene ligger kan påvirke sammenhengen. "
    "Det gjøres ingen matematisk korreksjon. "
    "Søvngruppene er deskriptive analyseintervaller, ikke medisinske anbefalinger. "
    "Analysen gir ingen søvn- eller treningsanbefaling og søker ikke optimal søvnvarighet."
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


def _as_utc(value: Any) -> Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def sleep_hours(total_sleep_time: Any) -> tuple[Optional[float], Optional[str]]:
    """Konverter lagrede sekunder til timer. Manglende varighet erstattes ikke."""
    if total_sleep_time is None:
        return None, "MISSING_SLEEP_DURATION"
    number = _finite(total_sleep_time)
    if number is None:
        return None, "INVALID_SLEEP_DURATION"
    if number < 0:
        return None, "INVALID_SLEEP_DURATION"
    if number == 0:
        return None, "ZERO_SLEEP_DURATION"
    hours = number / 3600.0
    if hours < MIN_SLEEP_HOURS or hours > MAX_SLEEP_HOURS:
        return None, "SLEEP_DURATION_OUT_OF_RANGE"
    return hours, None


def sleep_group(hours: float) -> str:
    if hours < SHORT_MAX_HOURS:
        return GROUP_SHORT
    if hours < LONG_MIN_HOURS:
        return GROUP_INTERMEDIATE
    return GROUP_LONG


def _sleep_record(row: Sleep) -> dict[str, Any]:
    wake = _as_utc(row.wake_time) if row.wake_time is not None else None
    bedtime = _as_utc(row.bedtime) if row.bedtime is not None else None
    invalid_timestamp = (row.wake_time is not None and wake is None) or (row.bedtime is not None and bedtime is None)
    conflicting = bedtime is not None and wake is not None and bedtime >= wake
    return {
        "id": row.id,
        "sleep_date": row.sleep_date,
        "wake_time": wake,
        "bedtime": bedtime,
        "total_sleep_time": row.total_sleep_time,
        "invalid_timestamp": invalid_timestamp,
        "conflicting": conflicting,
        "date_only": row.wake_time is None,
    }


def match_sleep_for_activity(
    activity_start: datetime,
    local_day: date,
    sleeps: list[dict[str, Any]],
) -> dict[str, Any]:
    """Finn siste avsluttede hovedsøvn før aktivitetsstart."""
    verified = []
    later_wake = False
    too_early = False
    date_only = False
    invalid_timestamp = False
    conflicting = False
    for sleep in sleeps:
        if sleep["invalid_timestamp"]:
            invalid_timestamp = True
            continue
        if sleep["date_only"]:
            if sleep["sleep_date"] in {local_day, local_day - timedelta(days=1)}:
                date_only = True
            continue
        wake = sleep["wake_time"]
        if wake is None:
            continue
        if sleep["conflicting"]:
            if wake < activity_start:
                conflicting = True
            continue
        if wake >= activity_start:
            later_wake = True
            continue
        if activity_start - wake > MAX_WAKE_TO_START:
            too_early = True
            continue
        verified.append(sleep)
    if verified:
        chosen = max(verified, key=lambda item: (item["wake_time"], item["id"] or 0))
        return {"sleep": chosen, "reason": None, "match": "WAKE_TIME"}
    if conflicting:
        return {"sleep": None, "reason": "CONFLICTING_SLEEP_TIMES", "match": None}
    if invalid_timestamp and not date_only:
        return {"sleep": None, "reason": "INVALID_SLEEP_TIMESTAMP", "match": None}
    if date_only:
        return {"sleep": None, "reason": "DATE_ONLY_SLEEP_MATCH", "match": "DATE_ONLY"}
    if later_wake:
        return {"sleep": None, "reason": "WAKE_AFTER_ACTIVITY_START", "match": None}
    if too_early:
        return {"sleep": None, "reason": "SLEEP_MATCH_OUTSIDE_24H", "match": None}
    return {"sleep": None, "reason": "MISSING_SLEEP_DATA", "match": None}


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
        [{"temperature": row.get("temperature"), "temperature_source": row.get("temperature_source"), "temperature_flags": row.get("temperature_flags") or []} for row in rows]
    )
    return {
        "group": group,
        "activity_count": count,
        "median_sleep_hours": _median_or_none([float(row["sleep_hours"]) for row in rows]) if show_median else None,
        "median_speed_kmh": _median_or_none(speeds) if show_median else None,
        "median_pace_seconds_per_km": _median_or_none(known_paces) if show_median and len(known_paces) == count else None,
        "q1_speed_kmh": _percentile(speeds, 0.25) if show_quartiles else None,
        "q3_speed_kmh": _percentile(speeds, 0.75) if show_quartiles else None,
        "median_actual_hr": _median_or_none([float(row["hr"]) for row in rows]) if show_median else None,
        "median_temperature_c": temperature["median_temperature_c"] if show_median else None,
        "temperature_coverage_pct": None if count == 0 else 100.0 * len(temperatures) / count,
        "quality": _quality_from_count(count),
        "temperature_quality": temperature["temperature_quality"],
    }


def _confounders(groups: dict[str, list[dict[str, Any]]]) -> list[str]:
    reasons: list[str] = []
    populated = [group for group in SLEEP_GROUPS if len(groups[group]) >= MIN_GROUP_FOR_MEDIAN]
    for index, left in enumerate(populated):
        for right in populated[index + 1 :]:
            left_hr = median([float(row["hr"]) for row in groups[left]])
            right_hr = median([float(row["hr"]) for row in groups[right]])
            if abs(left_hr - right_hr) > SYSTEMATIC_HR_DIFF_BPM + 1e-12:
                reasons.append("SYSTEMATIC_HR_DIFFERENCE")
            left_temp = summarize_temperature(
                [{"temperature": row.get("temperature"), "temperature_source": row.get("temperature_source"), "temperature_flags": row.get("temperature_flags") or []} for row in groups[left]]
            )
            right_temp = summarize_temperature(
                [{"temperature": row.get("temperature"), "temperature_source": row.get("temperature_source"), "temperature_flags": row.get("temperature_flags") or []} for row in groups[right]]
            )
            comparison = compare_temperature_periods(left_temp, right_temp)
            if FLAG_PERIOD_DIFFERENCE in comparison["reasons"]:
                reasons.append(FLAG_PERIOD_DIFFERENCE)
            left_days = sorted(row["local_day"] for row in groups[left])
            right_days = sorted(row["local_day"] for row in groups[right])
            left_median = left_days[len(left_days) // 2]
            right_median = right_days[len(right_days) // 2]
            if abs((left_median - right_median).days) > TEMPORAL_MEDIAN_DIFF_DAYS:
                reasons.append("TEMPORAL_DISTRIBUTION_DIFFERENCE")
    if any(row.get("temperature") is None for rows in groups.values() for row in rows):
        reasons.append("MISSING_TEMPERATURE")
    return list(dict.fromkeys(reasons))


def sleep_speed_response(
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
            instant = _as_utc(start_time)
            if instant is not None:
                starts[key] = instant

    exclusion_counts: dict[str, int] = {}
    if incomplete_ids:
        exclusion_counts["INCOMPLETE_ACTIVITY"] = len(incomplete_ids)
        observations = [row for row in observations if row["activity_id"] not in incomplete_ids]

    sleep_rows = (
        db.query(Sleep)
        .filter(
            Sleep.sleep_date >= window["start"] - timedelta(days=SLEEP_HISTORY_DAYS),
            Sleep.sleep_date <= window["end"] + timedelta(days=1),
        )
        .all()
    )
    history_sleeps = [_sleep_record(row) for row in sleep_rows]
    last_night_start = window["start"] - timedelta(days=SLEEP_MARGIN_DAYS)
    sleeps = [
        row
        for row in history_sleeps
        if isinstance(row.get("sleep_date"), date) and row["sleep_date"] >= last_night_start
    ]

    matched_candidates = []
    for observation in observations:
        activity_id = observation["activity_id"]
        start = starts.get(activity_id)
        if start is None:
            exclusion_counts["INVALID_ACTIVITY_START"] = exclusion_counts.get("INVALID_ACTIVITY_START", 0) + 1
            continue
        matched = match_sleep_for_activity(start, observation["local_day"], sleeps)
        if matched["reason"]:
            exclusion_counts[matched["reason"]] = exclusion_counts.get(matched["reason"], 0) + 1
            if matched["reason"] == "DATE_ONLY_SLEEP_MATCH":
                exclusion_counts["UNCERTAIN_TIME_MATCH"] = exclusion_counts.get("UNCERTAIN_TIME_MATCH", 0) + 1
            continue
        matched_candidates.append(
            {
                **observation,
                "start": start,
                "sleep": matched["sleep"],
            }
        )

    by_sleep: dict[Any, list[dict[str, Any]]] = {}
    for row in matched_candidates:
        by_sleep.setdefault(row["sleep"]["id"], []).append(row)
    selected = []
    for rows in by_sleep.values():
        rows.sort(key=lambda item: (item["start"], item["activity_id"]))
        selected.append(rows[0])
        extra = len(rows) - 1
        if extra:
            exclusion_counts["MULTIPLE_ACTIVITIES_AFTER_SAME_SLEEP"] = (
                exclusion_counts.get("MULTIPLE_ACTIVITIES_AFTER_SAME_SLEEP", 0) + extra
            )

    valid = []
    for row in selected:
        hours, reason = sleep_hours(row["sleep"]["total_sleep_time"])
        if reason:
            exclusion_counts[reason] = exclusion_counts.get(reason, 0) + 1
            continue
        valid.append({**row, "sleep_hours": hours})

    valid.sort(key=lambda item: (item["local_day"], item["activity_id"]))
    sleep_values = [float(row["sleep_hours"]) for row in valid]
    speed_values = [float(row["speed_kmh"]) for row in valid]
    first_day = valid[0]["local_day"] if valid else None
    last_day = valid[-1]["local_day"] if valid else None
    sleep_iqr = None
    if sleep_values:
        q1 = _percentile(sleep_values, 0.25)
        q3 = _percentile(sleep_values, 0.75)
        if q1 is not None and q3 is not None:
            sleep_iqr = float(q3 - q1)

    reasons: list[str] = []
    if len(valid) < MIN_OBSERVATIONS:
        reasons.append("INSUFFICIENT_OBSERVATIONS")
    if first_day is None or last_day is None or (last_day - first_day).days < MIN_SPAN_DAYS:
        reasons.append("INSUFFICIENT_DATE_SPAN")
    if sleep_iqr is None or sleep_iqr < MIN_SLEEP_IQR_HOURS:
        reasons.append("INSUFFICIENT_SLEEP_VARIATION")
    if len(set(speed_values)) < 2:
        reasons.append("NO_SPEED_VARIATION")
    rho = None if reasons else spearman_rho(sleep_values, speed_values)
    if not reasons and rho is None:
        reasons.append("INSUFFICIENT_DATA")

    grouped: dict[str, list[dict[str, Any]]] = {group: [] for group in SLEEP_GROUPS}
    for row in valid:
        grouped[sleep_group(float(row["sleep_hours"]))].append(row)
    confounders = _confounders(grouped)
    quality_reasons = list(dict.fromkeys(reasons + confounders))
    eligible = len(observations)
    excluded = eligible - len(valid)
    from .cumulative_sleep_deviation import cumulative_sleep_response

    cumulative = cumulative_sleep_response(observations, starts, history_sleeps, match_sleep_for_activity)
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
            "matched_sleep_count": len(matched_candidates),
            "valid_observation_count": len(valid),
            "sleep_coverage_pct": None if eligible == 0 else 100.0 * len(valid) / eligible,
            "excluded_activity_count": excluded,
            "exclusion_counts": dict(sorted(exclusion_counts.items())),
            "first_observation_date": None if first_day is None else first_day.isoformat(),
            "last_observation_date": None if last_day is None else last_day.isoformat(),
            "median_sleep_hours": _median_or_none(sleep_values),
            "sleep_iqr_hours": sleep_iqr,
            "coverage_denominator": "eligible_activity_count",
            "coverage_definition": (
                "Søvndekning er gyldige primærobservasjoner delt på kvalifiserte løpeturer med observert fart ved målpulsen."
            ),
        },
        "correlation": {
            "status": "VALID" if rho is not None else "INSUFFICIENT_DATA",
            "spearman_rho": rho,
            "quality_reasons": reasons,
            "minimum_observations": MIN_OBSERVATIONS,
            "minimum_span_days": MIN_SPAN_DAYS,
            "minimum_sleep_iqr_hours": MIN_SLEEP_IQR_HOURS,
        },
        "sleep_groups": [_group_summary(group, grouped[group]) for group in SLEEP_GROUPS],
        "quality_reasons": quality_reasons,
        "limitations": LIMITATIONS,
        "method": METHOD,
        "parameters": {
            "default_months": DEFAULT_MONTHS,
            "min_observations": MIN_OBSERVATIONS,
            "min_span_days": MIN_SPAN_DAYS,
            "min_sleep_iqr_hours": MIN_SLEEP_IQR_HOURS,
            "min_sleep_hours": MIN_SLEEP_HOURS,
            "max_sleep_hours": MAX_SLEEP_HOURS,
            "max_wake_to_start_hours": 24,
            "short_max_hours": SHORT_MAX_HOURS,
            "long_min_hours": LONG_MIN_HOURS,
            "min_group_for_median": MIN_GROUP_FOR_MEDIAN,
            "min_group_for_quartiles": MIN_GROUP_FOR_QUARTILES,
            "sleep_margin_days": SLEEP_MARGIN_DAYS,
            "sleep_history_days": SLEEP_HISTORY_DAYS,
            "date_only_in_primary_analysis": False,
        },
        "cumulative_sleep_response": cumulative,
        "calculation_seconds": round(elapsed, 4),
    }
