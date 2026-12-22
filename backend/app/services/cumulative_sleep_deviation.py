"""Akkumulert søvnavvik over tre netter mot personlig søvnmedian.

Bruker allerede innlastede søvnrader. Skriver ingenting og kaller ikke Garmin.
Personlig median er historisk søvnmengde, ikke dokumentert søvnbehov.
"""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median
from typing import Any, Optional

from .activity_time import local_date_from_utc
from .load_speed_response_service import spearman_rho
from .segment_hr_history_service import _percentile
from .segment_hr_trend_service import _quality_from_count
from .segment_speed_at_hr_service import (
    SYSTEMATIC_HR_DIFF_BPM,
    pace_seconds_from_kmh,
)
from .temperature_quality import FLAG_PERIOD_DIFFERENCE, compare_temperature_periods, summarize_temperature

NIGHTS = 3
BASELINE_DAYS = 28
BASELINE_END_OFFSET = 3
BASELINE_START_OFFSET = 30
MIN_BASELINE_NIGHTS = 21
MIN_OBSERVATIONS = 30
MIN_SPAN_DAYS = 60
MIN_DEVIATION_IQR_HOURS = 1.0
BELOW_MAX_HOURS = -1.5
ABOVE_MIN_HOURS = 1.5
MIN_GROUP_FOR_MEDIAN = 5
MIN_GROUP_FOR_QUARTILES = 8
TEMPORAL_MEDIAN_DIFF_DAYS = 90
LAST_NIGHT_DIFF_HOURS = 1.0
SLEEP_HISTORY_DAYS = 40

GROUP_BELOW = "BELOW_USUAL"
GROUP_NEAR = "NEAR_USUAL"
GROUP_ABOVE = "ABOVE_USUAL"
SLEEP_GROUPS = (GROUP_BELOW, GROUP_NEAR, GROUP_ABOVE)

METHOD = (
    "Siste dokumenterte oppvåkning før løpeturen gir lokal oppvåkningsdato D. "
    "Trenettersvinduet er D, D minus 1 og D minus 2. "
    "Hver natt må ha én entydig hovedsøvn med dokumentert oppvåkning og gyldig varighet. "
    "Manglende natt erstattes ikke. "
    "Personlig referanse er median søvnvarighet fra D minus 30 til og med D minus 3, "
    "med minst 21 gyldige netter. De tre aktuelle nettene inngår ikke. "
    "Samlet søvnavvik er summen av de tre nettene minus tre ganger referansemedianen. "
    "Dette er et deskriptivt nettomål. "
    "Løpsfarten er observert fart ved målpulsen. Én løpetur brukes per oppvåkningsdato, den første."
)
LIMITATIONS = (
    "Analysen er individuell og eksplorativ. Korrelasjon er ikke årsakseffekt. "
    "Personlig normalnivå er ikke dokumentert fysiologisk søvnbehov. "
    "Trenettersmålet inkluderer søvnen siste natt, og kan derfor ikke alene fastslå "
    "en selvstendig effekt av de to tidligere nettene. "
    "Overlappende trenettersvinduer kan gjøre observasjonene statistisk avhengige. "
    "Ekstra søvn antas ikke å kompensere for tidligere underskudd i et bestemt forhold. "
    "Det gjøres ingen matematisk korreksjon. "
    "Analysen gir ingen søvn- eller treningsanbefaling og beregner ikke optimalt søvnbehov."
)
BASELINE_METHOD = (
    "Median av gyldige søvnnetter i de 28 kalenderdagene fra D minus 30 til og med D minus 3. "
    "Minst 21 unike netter kreves. Treningsfrie dager inngår når søvn er registrert. "
    "Ingen av de tre aktuelle nettene og ingen senere natt inngår."
)


def deviation_group(hours: float) -> str:
    if hours < BELOW_MAX_HOURS:
        return GROUP_BELOW
    if hours <= ABOVE_MIN_HOURS:
        return GROUP_NEAR
    return GROUP_ABOVE


def _mad(values: list[float]) -> Optional[float]:
    if not values:
        return None
    center = float(median(values))
    return float(median([abs(value - center) for value in values]))


def _median_or_none(values: list[float]) -> Optional[float]:
    if not values:
        return None
    return float(median(values))


def _night_hours(total_sleep_time: Any) -> tuple[Optional[float], Optional[str]]:
    from .sleep_speed_response_service import sleep_hours

    return sleep_hours(total_sleep_time)


def index_sleep_nights(sleeps: list[dict[str, Any]]) -> dict[date, dict[str, Any]]:
    """Én natt per lokal oppvåkningsdato. sleep_date brukes ikke som oppvåkningsdato."""
    grouped: dict[date, list[dict[str, Any]]] = {}
    for sleep in sleeps:
        if sleep.get("date_only"):
            continue
        wake = sleep.get("wake_time")
        if wake is None or sleep.get("invalid_timestamp"):
            continue
        grouped.setdefault(local_date_from_utc(wake), []).append(sleep)

    resolved: dict[date, dict[str, Any]] = {}
    for wake_day, rows in grouped.items():
        if any(row.get("conflicting") or row.get("invalid_timestamp") for row in rows):
            resolved[wake_day] = {"hours": None, "reason": "CONFLICTING_SLEEP_RECORDS"}
            continue
        periods = []
        invalid_reason = None
        for row in rows:
            value, reason = _night_hours(row.get("total_sleep_time"))
            if reason:
                invalid_reason = reason
                continue
            periods.append((row.get("wake_time"), row.get("bedtime"), float(value)))
        if not periods:
            resolved[wake_day] = {"hours": None, "reason": invalid_reason or "INVALID_SLEEP_DURATION"}
            continue
        if len(set(periods)) > 1 or invalid_reason:
            resolved[wake_day] = {"hours": None, "reason": "CONFLICTING_SLEEP_RECORDS"}
            continue
        resolved[wake_day] = {"hours": periods[0][2], "reason": None, "duplicate_count": len(periods)}
    return resolved


def baseline_before_window(wake_day: date, nights: dict[date, dict[str, Any]]) -> dict[str, Any]:
    start = wake_day - timedelta(days=BASELINE_START_OFFSET)
    end = wake_day - timedelta(days=BASELINE_END_OFFSET)
    values = []
    day = start
    while day <= end:
        item = nights.get(day)
        if item and item.get("hours") is not None:
            values.append(float(item["hours"]))
        day += timedelta(days=1)
    median_hours = float(median(values)) if values else None
    return {
        "baseline_median_sleep_hours": median_hours,
        "baseline_valid_nights": len(values),
        "baseline_coverage_pct": 100.0 * len(values) / BASELINE_DAYS,
        "baseline_sleep_mad_hours": _mad(values),
        "baseline_start": start.isoformat(),
        "baseline_end": end.isoformat(),
        "sufficient": len(values) >= MIN_BASELINE_NIGHTS and median_hours is not None,
    }


def three_night_window(wake_day: date, nights: dict[date, dict[str, Any]]) -> dict[str, Any]:
    days = [wake_day - timedelta(days=offset) for offset in range(NIGHTS)]
    hours = []
    for index, day in enumerate(days):
        item = nights.get(day)
        if item is None:
            reason = "MISSING_LAST_NIGHT_SLEEP" if index == 0 else "MISSING_EARLIER_NIGHTS"
            return {"hours": None, "reason": reason, "last_night_hours": None}
        if item.get("reason"):
            return {"hours": None, "reason": item["reason"], "last_night_hours": None}
        hours.append(float(item["hours"]))
    return {
        "hours": hours,
        "reason": None,
        "last_night_hours": hours[0],
        "actual_sleep_3d_hours": float(sum(hours)),
    }


def _group_summary(group: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    count = len(rows)
    show_median = count >= MIN_GROUP_FOR_MEDIAN
    show_quartiles = count >= MIN_GROUP_FOR_QUARTILES
    speeds = [float(row["speed_kmh"]) for row in rows]
    paces = [pace_seconds_from_kmh(speed) for speed in speeds]
    known_paces = [float(value) for value in paces if value is not None]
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
    return {
        "group": group,
        "activity_count": count,
        "median_sleep_deviation_3d_hours": (
            _median_or_none([float(row["sleep_deviation_3d_hours"]) for row in rows]) if show_median else None
        ),
        "median_actual_sleep_3d_hours": (
            _median_or_none([float(row["actual_sleep_3d_hours"]) for row in rows]) if show_median else None
        ),
        "median_last_night_sleep_hours": (
            _median_or_none([float(row["last_night_sleep_hours"]) for row in rows]) if show_median else None
        ),
        "median_baseline_sleep_hours": (
            _median_or_none([float(row["baseline_median_sleep_hours"]) for row in rows]) if show_median else None
        ),
        "median_speed_kmh": _median_or_none(speeds) if show_median else None,
        "median_pace_seconds_per_km": _median_or_none(known_paces) if show_median and len(known_paces) == count else None,
        "q1_speed_kmh": _percentile(speeds, 0.25) if show_quartiles else None,
        "q3_speed_kmh": _percentile(speeds, 0.75) if show_quartiles else None,
        "median_actual_hr": _median_or_none([float(row["hr"]) for row in rows]) if show_median else None,
        "median_temperature_c": temperature["median_temperature_c"] if show_median else None,
        "quality": _quality_from_count(count),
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
            if FLAG_PERIOD_DIFFERENCE in compare_temperature_periods(left_temp, right_temp)["reasons"]:
                reasons.append(FLAG_PERIOD_DIFFERENCE)
            left_sleep = median([float(row["last_night_sleep_hours"]) for row in groups[left]])
            right_sleep = median([float(row["last_night_sleep_hours"]) for row in groups[right]])
            if abs(left_sleep - right_sleep) >= LAST_NIGHT_DIFF_HOURS:
                reasons.append("LAST_NIGHT_SLEEP_DIFFERENCE")
            left_days = sorted(row["local_day"] for row in groups[left])
            right_days = sorted(row["local_day"] for row in groups[right])
            if abs((left_days[len(left_days) // 2] - right_days[len(right_days) // 2]).days) > TEMPORAL_MEDIAN_DIFF_DAYS:
                reasons.append("TEMPORAL_DISTRIBUTION_DIFFERENCE")
    if any(row.get("temperature") is None for rows in groups.values() for row in rows):
        reasons.append("MISSING_TEMPERATURE")
    return list(dict.fromkeys(reasons))


def _map_last_night_reason(reason: Optional[str]) -> str:
    if reason in {"DATE_ONLY_SLEEP_MATCH", "UNCERTAIN_TIME_MATCH"}:
        return "UNCERTAIN_DATE_MATCH"
    if reason in {"CONFLICTING_SLEEP_TIMES", "INVALID_SLEEP_TIMESTAMP"}:
        return "CONFLICTING_SLEEP_RECORDS"
    if reason in {None, "MISSING_SLEEP_DATA", "SLEEP_MATCH_OUTSIDE_24H", "WAKE_AFTER_ACTIVITY_START"}:
        return "MISSING_LAST_NIGHT_SLEEP"
    return reason or "MISSING_LAST_NIGHT_SLEEP"


def cumulative_sleep_response(
    observations: list[dict[str, Any]],
    starts: dict[str, Any],
    sleeps: list[dict[str, Any]],
    match_sleep_for_activity,
) -> dict[str, Any]:
    nights = index_sleep_nights(sleeps)
    exclusion_counts: dict[str, int] = {}
    matched = []
    for observation in observations:
        start = starts.get(observation["activity_id"])
        if start is None:
            exclusion_counts["MISSING_LAST_NIGHT_SLEEP"] = exclusion_counts.get("MISSING_LAST_NIGHT_SLEEP", 0) + 1
            continue
        matched_sleep = match_sleep_for_activity(start, observation["local_day"], sleeps)
        if matched_sleep["reason"] or matched_sleep["sleep"] is None:
            reason = _map_last_night_reason(matched_sleep["reason"])
            exclusion_counts[reason] = exclusion_counts.get(reason, 0) + 1
            continue
        wake = matched_sleep["sleep"]["wake_time"]
        matched.append(
            {
                **observation,
                "start": start,
                "wake_day": local_date_from_utc(wake),
            }
        )

    by_wake: dict[date, list[dict[str, Any]]] = {}
    for row in matched:
        by_wake.setdefault(row["wake_day"], []).append(row)
    selected = []
    for rows in by_wake.values():
        rows.sort(key=lambda item: (item["start"], item["activity_id"]))
        selected.append(rows[0])
        extra = len(rows) - 1
        if extra:
            exclusion_counts["MULTIPLE_ACTIVITIES_ON_SAME_WAKE_DATE"] = (
                exclusion_counts.get("MULTIPLE_ACTIVITIES_ON_SAME_WAKE_DATE", 0) + extra
            )

    complete = []
    valid_baseline = []
    valid = []
    for row in selected:
        window = three_night_window(row["wake_day"], nights)
        if window["reason"]:
            exclusion_counts[window["reason"]] = exclusion_counts.get(window["reason"], 0) + 1
            continue
        complete.append(row)
        baseline = baseline_before_window(row["wake_day"], nights)
        if not baseline["sufficient"]:
            exclusion_counts["INSUFFICIENT_BASELINE_HISTORY"] = (
                exclusion_counts.get("INSUFFICIENT_BASELINE_HISTORY", 0) + 1
            )
            continue
        valid_baseline.append(row)
        expected = NIGHTS * float(baseline["baseline_median_sleep_hours"])
        actual = float(window["actual_sleep_3d_hours"])
        valid.append(
            {
                **row,
                "last_night_sleep_hours": window["last_night_hours"],
                "actual_sleep_3d_hours": actual,
                "expected_sleep_3d_hours": expected,
                "sleep_deviation_3d_hours": actual - expected,
                "baseline_median_sleep_hours": baseline["baseline_median_sleep_hours"],
                "baseline_valid_nights": baseline["baseline_valid_nights"],
                "baseline_coverage_pct": baseline["baseline_coverage_pct"],
                "baseline_sleep_mad_hours": baseline["baseline_sleep_mad_hours"],
            }
        )

    valid.sort(key=lambda item: (item["local_day"], item["activity_id"]))
    deviations = [float(row["sleep_deviation_3d_hours"]) for row in valid]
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
    if deviation_iqr is None or deviation_iqr < MIN_DEVIATION_IQR_HOURS:
        reasons.append("INSUFFICIENT_DEVIATION_VARIATION")
    if len(set(speeds)) < 2:
        reasons.append("NO_SPEED_VARIATION")
    rho = None if reasons else spearman_rho(deviations, speeds)
    if not reasons and rho is None:
        reasons.append("INSUFFICIENT_DATA")

    grouped = {group: [] for group in SLEEP_GROUPS}
    for row in valid:
        grouped[deviation_group(float(row["sleep_deviation_3d_hours"]))].append(row)
    quality_reasons = list(dict.fromkeys(reasons + _confounders(grouped)))
    eligible = len(observations)
    return {
        "status": "VALID" if rho is not None else "INSUFFICIENT_DATA",
        "coverage": {
            "eligible_activity_count": eligible,
            "matched_last_night_count": len(matched),
            "complete_three_night_count": len(complete),
            "valid_baseline_count": len(valid_baseline),
            "valid_observation_count": len(valid),
            "three_night_coverage_pct": None if eligible == 0 else 100.0 * len(complete) / eligible,
            "analysis_coverage_pct": None if eligible == 0 else 100.0 * len(valid) / eligible,
            "excluded_activity_count": eligible - len(valid),
            "exclusion_counts": dict(sorted(exclusion_counts.items())),
            "first_observation_date": None if first_day is None else first_day.isoformat(),
            "last_observation_date": None if last_day is None else last_day.isoformat(),
            "deviation_iqr_hours": deviation_iqr,
            "median_baseline_valid_nights": _median_or_none(
                [float(row["baseline_valid_nights"]) for row in valid]
            ),
            "three_night_coverage_denominator": "eligible_activity_count",
            "analysis_coverage_denominator": "eligible_activity_count",
            "coverage_definition": (
                "Trenettersdekning er komplette trenettersvinduer delt på kvalifiserte løpeturer. "
                "Analysedekning er gyldige observasjoner med tilstrekkelig referanse delt på samme nevner."
            ),
        },
        "baseline_method": {
            "description": BASELINE_METHOD,
            "window_days": BASELINE_DAYS,
            "start_offset_days": BASELINE_START_OFFSET,
            "end_offset_days": BASELINE_END_OFFSET,
            "minimum_valid_nights": MIN_BASELINE_NIGHTS,
            "excludes_current_three_nights": True,
            "uses_future_nights": False,
        },
        "correlation": {
            "status": "VALID" if rho is not None else "INSUFFICIENT_DATA",
            "spearman_rho": rho,
            "quality_reasons": reasons,
            "minimum_observations": MIN_OBSERVATIONS,
            "minimum_span_days": MIN_SPAN_DAYS,
            "minimum_deviation_iqr_hours": MIN_DEVIATION_IQR_HOURS,
            "overlapping_windows": True,
        },
        "sleep_groups": [_group_summary(group, grouped[group]) for group in SLEEP_GROUPS],
        "quality_reasons": quality_reasons,
        "limitations": LIMITATIONS,
        "method": METHOD,
        "parameters": {
            "nights": NIGHTS,
            "baseline_days": BASELINE_DAYS,
            "minimum_baseline_nights": MIN_BASELINE_NIGHTS,
            "below_usual_hours": BELOW_MAX_HOURS,
            "above_usual_hours": ABOVE_MIN_HOURS,
            "sleep_history_days": SLEEP_HISTORY_DAYS,
            "interpolates_missing_nights": False,
            "replaces_missing_with_median": False,
        },
    }
