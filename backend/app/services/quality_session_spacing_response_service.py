"""Eksplorativ sammenheng mellom tid etter forrige kvalitetsøkt og løpsfart.

Kvalitetsøkt betyr her terskel eller VO2-intervaller. Tiden er klokketid
mellom øktene, ikke målt fysiologisk restitusjon. Skriver ingenting og
kaller ikke Garmin.
"""

from __future__ import annotations

import math
import time
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..storage import DataStorage
from .classified_session_basis import classify_running_activities, load_running_activities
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
DEFAULT_MONTHS = 36
LOOKBACK_DAYS = 8
PAIRING_HISTORY_START = date(2015, 1, 1)
MIN_PAIRS = 30
MIN_SPAN_DAYS = 90
MIN_INTERVAL_IQR_HOURS = 24.0
MIN_INTERVAL_HOURS = 12.0
MAX_INTERVAL_HOURS = 168.0
MIN_GROUP_FOR_MEDIAN = 5
MIN_GROUP_FOR_QUARTILES = 8
TEMPORAL_MEDIAN_DIFF_DAYS = 90
SESSION_TYPE_SHARE_DIFF = 0.25
INTERVENING_MINUTES_DIFF = 30.0

QUALITY_TYPES = frozenset({"threshold", "vo2_intervals"})
EASY_TYPES = frozenset({"recovery_run", "easy_aerobic"})
HARD_TYPES = frozenset({"tempo", "anaerobic", "race", "mixed", "long_aerobic", "steady"})

GROUP_SHORT = "SHORT"
GROUP_48 = "AROUND_48H"
GROUP_72 = "AROUND_72H"
GROUP_96 = "AROUND_96H"
GROUP_LONG = "LONG"
INTERVAL_GROUPS = (GROUP_SHORT, GROUP_48, GROUP_72, GROUP_96, GROUP_LONG)

METHOD = (
    "Kvalitetsøkt er i denne analysen en løpeøkt med effektiv økttype threshold eller vo2_intervals. "
    "Klassifiseringen er den eksisterende, og manuelle bekreftelser og korrigeringer brukes når de er slått på. "
    "Hver kvalitetsøkt i analyseperioden kobles til den umiddelbart foregående kvalitetsøkten, også når den forrige mangler fart ved 150 bpm. "
    "Tidsintervallet er timer fra forrige økts slutt til neste økts start, beregnet i UTC. "
    "Mangler sluttid, kan starttid pluss dokumentert elapsed_duration brukes og merkes som fallback. "
    "moving_duration brukes ikke. "
    "Primæranalysen bruker intervaller fra og med 12 til og med 168 timer. "
    "Mellomliggende rolige løpeturer registreres. Ukjent økttype eller annen belastende løpetur holder paret utenfor primæranalysen. "
    "Mangler både duration og elapsed_duration for en mellomliggende løpetur, er mellomliggende minutter ukjent og settes ikke til null. "
    "Utfallet er observert løpsfart ved målpulsen under den påfølgende kvalitetsøkten. "
    "Farten kan være målt under oppvarming eller rolige deler av økten."
)
LIMITATIONS = (
    "Analysen er individuell og eksplorativ. Tid mellom kvalitetsøkter er ikke direkte målt fysiologisk restitusjon. "
    "Fravær av registrerte løpeturer er ikke dokumentert fullstendig hvile. "
    "Korrelasjon er ikke årsakseffekt, og Spearman kan overse sammenhenger som ikke er monotone. "
    "Påfølgende øktpar kan dele en aktivitet og er derfor ikke statistisk uavhengige. "
    "Sykdom, formutvikling, søvn, annen trening og selvvalgte hviledager kan påvirke resultatene. "
    "Det gjøres ingen matematisk korreksjon. "
    "Analysen anslår ikke optimal hviletid og gir ingen treningsanbefaling."
)


def _as_utc(value: Any) -> Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _finite_positive(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def resolve_end_time(activity: Any) -> tuple[Optional[datetime], Optional[str]]:
    """Sluttid fra lagret end_time, ellers start pluss elapsed_duration."""
    start = _as_utc(getattr(activity, "start_time", None))
    end = _as_utc(getattr(activity, "end_time", None))
    if end is not None:
        return end, "END_TIME"
    elapsed = _finite_positive(getattr(activity, "elapsed_duration", None))
    if start is None or elapsed is None:
        return None, None
    return start + timedelta(seconds=elapsed), "START_PLUS_ELAPSED_DURATION"


def interval_group(hours: float) -> Optional[str]:
    if hours < MIN_INTERVAL_HOURS or hours > MAX_INTERVAL_HOURS:
        return None
    if hours < 36:
        return GROUP_SHORT
    if hours < 60:
        return GROUP_48
    if hours < 84:
        return GROUP_72
    if hours < 108:
        return GROUP_96
    return GROUP_LONG


def _median_or_none(values: list[float]) -> Optional[float]:
    if not values:
        return None
    return float(median(values))


def _known_intervening_minutes(rows: list[dict[str, Any]]) -> Optional[list[float]]:
    """Minutter bare når alle øktpar har dokumentert mellomliggende varighet."""
    values = []
    for row in rows:
        minutes = row.get("intervening_running_minutes")
        if minutes is None:
            return None
        values.append(float(minutes))
    return values


def _median_known_minutes(rows: list[dict[str, Any]]) -> Optional[float]:
    known = _known_intervening_minutes(rows)
    if known is None:
        return None
    return _median_or_none(known)


def _session_type(row: dict[str, Any]) -> str:
    return str(row.get("effective_session_type") or row.get("session_type") or "unknown")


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
    previous_counts: dict[str, int] = {}
    current_counts: dict[str, int] = {}
    for row in rows:
        previous_counts[row["previous_session_type"]] = previous_counts.get(row["previous_session_type"], 0) + 1
        current_counts[row["current_session_type"]] = current_counts.get(row["current_session_type"], 0) + 1
    return {
        "group": group,
        "session_pair_count": count,
        "median_interval_hours": _median_or_none([float(row["interval_hours"]) for row in rows]) if show_median else None,
        "median_speed_kmh": _median_or_none(speeds) if show_median else None,
        "median_pace_seconds_per_km": _median_or_none(known_paces) if show_median and len(known_paces) == count else None,
        "q1_speed_kmh": _percentile(speeds, 0.25) if show_quartiles else None,
        "q3_speed_kmh": _percentile(speeds, 0.75) if show_quartiles else None,
        "median_actual_hr": _median_or_none([float(row["hr"]) for row in rows]) if show_median else None,
        "median_temperature_c": temperature["median_temperature_c"] if show_median else None,
        "median_intervening_running_minutes": _median_known_minutes(rows) if show_median else None,
        "previous_session_type_counts": dict(sorted(previous_counts.items())),
        "current_session_type_counts": dict(sorted(current_counts.items())),
        "quality": _quality_from_count(count),
    }


def _threshold_share(rows: list[dict[str, Any]]) -> float:
    if not rows:
        return 0.0
    return sum(1 for row in rows if row["current_session_type"] == "threshold") / len(rows)


def _confounders(groups: dict[str, list[dict[str, Any]]]) -> list[str]:
    reasons: list[str] = []
    populated = [group for group in INTERVAL_GROUPS if len(groups[group]) >= MIN_GROUP_FOR_MEDIAN]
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
            if abs(_threshold_share(groups[left]) - _threshold_share(groups[right])) >= SESSION_TYPE_SHARE_DIFF:
                reasons.append("SESSION_TYPE_MIX_DIFFERENCE")
            left_minutes = _median_known_minutes(groups[left])
            right_minutes = _median_known_minutes(groups[right])
            if (
                left_minutes is not None
                and right_minutes is not None
                and abs(left_minutes - right_minutes) >= INTERVENING_MINUTES_DIFF
            ):
                reasons.append("INTERVENING_LOAD_DIFFERENCE")
            left_days = sorted(row["local_day"] for row in groups[left])
            right_days = sorted(row["local_day"] for row in groups[right])
            if abs((left_days[len(left_days) // 2] - right_days[len(right_days) // 2]).days) > TEMPORAL_MEDIAN_DIFF_DAYS:
                reasons.append("TEMPORAL_DISTRIBUTION_DIFFERENCE")
    if any(row.get("temperature") is None for rows in groups.values() for row in rows):
        reasons.append("MISSING_TEMPERATURE")
    if any(row.get("intervening_running_minutes") is None for rows in groups.values() for row in rows):
        reasons.append("MISSING_INTERVENING_DURATION")
    return list(dict.fromkeys(reasons))


def quality_session_spacing_response(
    db: Session,
    as_of: date,
    months: int = DEFAULT_MONTHS,
    target_hr_bpm: float = DEFAULT_TARGET_HR_BPM,
    storage: Optional[DataStorage] = None,
    use_fit_interval_fallback: bool = False,
    use_manual_session_reviews: bool = False,
    loaded: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    if months not in ALLOWED_HISTORY_MONTHS:
        raise ValueError("months må være 3, 6, 12, 24 eller 36")
    target = float(target_hr_bpm)
    if target not in TARGET_HEART_RATES_BPM:
        raise ValueError("target_hr_bpm må være 120, 130, 140, 150, 160 eller 170")

    window = history_window(as_of, months)
    lookback_start = window["start"] - timedelta(days=LOOKBACK_DAYS)
    pairing_start = min(PAIRING_HISTORY_START, lookback_start)
    activities = load_running_activities(db, pairing_start, window["end"])
    classifications = classify_running_activities(
        db,
        storage,
        activities,
        use_fit_interval_fallback=use_fit_interval_fallback,
        use_manual_session_reviews=use_manual_session_reviews,
        as_of_date=as_of,
    )
    if loaded is None:
        loaded = load_speed_observations(db, as_of, window["start"], window["end"])
    speed_by_id = {
        row["activity_id"]: row
        for row in loaded["observations"]
        if row["target_hr_bpm"] == target
    }

    sessions = []
    seen: set[str] = set()
    for activity in activities:
        activity_id = str(activity.activity_id)
        if activity_id in seen:
            continue
        seen.add(activity_id)
        start = _as_utc(activity.start_time)
        end, end_source = resolve_end_time(activity)
        classification = classifications.get(activity_id) or {}
        duration_seconds = _finite_positive(activity.duration)
        if duration_seconds is None:
            duration_seconds = _finite_positive(activity.elapsed_duration)
        sessions.append(
            {
                "activity_id": activity_id,
                "start": start,
                "end": end,
                "end_source": end_source,
                "local_day": classification.get("local_day"),
                "session_type": _session_type(classification),
                "duration_minutes": None if duration_seconds is None else duration_seconds / 60.0,
            }
        )
    sessions.sort(key=lambda item: (item["start"] or datetime.min.replace(tzinfo=timezone.utc), item["activity_id"]))

    quality = [item for item in sessions if item["session_type"] in QUALITY_TYPES]
    quality_in_period = [
        item
        for item in quality
        if isinstance(item["local_day"], date) and window["start"] <= item["local_day"] <= window["end"]
    ]

    exclusion_counts: dict[str, int] = {}
    valid = []
    valid_interval_count = 0
    valid_speed_count = 0
    candidate_pair_count = 0
    quality_index = {item["activity_id"]: index for index, item in enumerate(quality)}

    for current in quality_in_period:
        candidate_pair_count += 1
        index = quality_index[current["activity_id"]]
        if index == 0:
            exclusion_counts["MISSING_PREVIOUS_QUALITY_SESSION"] = exclusion_counts.get("MISSING_PREVIOUS_QUALITY_SESSION", 0) + 1
            continue
        previous = quality[index - 1]
        if current["start"] is None or previous["start"] is None or previous["end"] is None:
            exclusion_counts["MISSING_TIMESTAMP"] = exclusion_counts.get("MISSING_TIMESTAMP", 0) + 1
            continue
        if current["start"] < previous["end"]:
            exclusion_counts["OVERLAPPING_ACTIVITIES"] = exclusion_counts.get("OVERLAPPING_ACTIVITIES", 0) + 1
            continue
        interval_hours = (current["start"] - previous["end"]).total_seconds() / 3600.0
        if interval_hours < 0:
            exclusion_counts["INVALID_INTERVAL"] = exclusion_counts.get("INVALID_INTERVAL", 0) + 1
            continue
        if interval_hours < MIN_INTERVAL_HOURS or interval_hours > MAX_INTERVAL_HOURS:
            exclusion_counts["INTERVAL_OUTSIDE_BOUNDS"] = exclusion_counts.get("INTERVAL_OUTSIDE_BOUNDS", 0) + 1
            continue
        valid_interval_count += 1

        intervening = [
            item
            for item in sessions
            if item["activity_id"] not in {previous["activity_id"], current["activity_id"]}
            and item["start"] is not None
            and previous["start"] < item["start"] < current["start"]
        ]
        unknown_count = sum(1 for item in intervening if item["session_type"] == "unknown")
        hard_count = sum(1 for item in intervening if item["session_type"] in HARD_TYPES)
        if unknown_count:
            exclusion_counts["UNCERTAIN_CLASSIFICATION"] = exclusion_counts.get("UNCERTAIN_CLASSIFICATION", 0) + 1
            continue
        if hard_count:
            exclusion_counts["INTERVENING_HARD_SESSION"] = exclusion_counts.get("INTERVENING_HARD_SESSION", 0) + 1
            continue

        observation = speed_by_id.get(current["activity_id"])
        if observation is None:
            exclusion_counts["MISSING_SPEED_OBSERVATION"] = exclusion_counts.get("MISSING_SPEED_OBSERVATION", 0) + 1
            continue
        valid_speed_count += 1
        minutes = 0.0
        minutes_known = True
        for item in intervening:
            if item["duration_minutes"] is None:
                minutes_known = False
                break
            minutes += float(item["duration_minutes"])
        valid.append(
            {
                "activity_id": current["activity_id"],
                "local_day": current["local_day"],
                "interval_hours": interval_hours,
                "previous_session_type": previous["session_type"],
                "current_session_type": current["session_type"],
                "interval_time_source": previous["end_source"],
                "intervening_run_count": len(intervening),
                "intervening_running_minutes": minutes if minutes_known else None,
                "intervening_unknown_session_count": unknown_count,
                "intervening_other_hard_session_count": hard_count,
                "speed_kmh": float(observation["speed_kmh"]),
                "hr": float(observation["hr"]),
                "temperature": observation.get("temperature"),
                "temperature_source": observation.get("temperature_source"),
                "temperature_flags": observation.get("temperature_flags") or [],
            }
        )

    valid.sort(key=lambda item: (item["local_day"], item["activity_id"]))
    intervals = [float(row["interval_hours"]) for row in valid]
    speeds = [float(row["speed_kmh"]) for row in valid]
    first_day = valid[0]["local_day"] if valid else None
    last_day = valid[-1]["local_day"] if valid else None
    interval_iqr = None
    if intervals:
        q1 = _percentile(intervals, 0.25)
        q3 = _percentile(intervals, 0.75)
        if q1 is not None and q3 is not None:
            interval_iqr = float(q3 - q1)

    reasons: list[str] = []
    if len(valid) < MIN_PAIRS:
        reasons.append("INSUFFICIENT_PAIRS")
    if first_day is None or last_day is None or (last_day - first_day).days < MIN_SPAN_DAYS:
        reasons.append("INSUFFICIENT_DATE_SPAN")
    if interval_iqr is None or interval_iqr < MIN_INTERVAL_IQR_HOURS:
        reasons.append("INSUFFICIENT_INTERVAL_VARIATION")
    if len(set(speeds)) < 2:
        reasons.append("NO_SPEED_VARIATION")
    rho = None if reasons else spearman_rho(intervals, speeds)
    if not reasons and rho is None:
        reasons.append("INSUFFICIENT_DATA")

    grouped = {group: [] for group in INTERVAL_GROUPS}
    for row in valid:
        group = interval_group(float(row["interval_hours"]))
        if group:
            grouped[group].append(row)
    quality_reasons = list(dict.fromkeys(reasons + _confounders(grouped)))
    previous_type_counts: dict[str, int] = {}
    current_type_counts: dict[str, int] = {}
    group_counts = {group: len(grouped[group]) for group in INTERVAL_GROUPS}
    for row in valid:
        previous_type_counts[row["previous_session_type"]] = previous_type_counts.get(row["previous_session_type"], 0) + 1
        current_type_counts[row["current_session_type"]] = current_type_counts.get(row["current_session_type"], 0) + 1

    elapsed = time.perf_counter() - started
    excluded = candidate_pair_count - len(valid)
    return {
        "status": "VALID" if rho is not None else "INSUFFICIENT_DATA",
        "target_hr_bpm": target,
        "analysis_period": {
            "as_of_date": as_of.isoformat(),
            "months": months,
            "start": window["start"].isoformat(),
            "end": window["end"].isoformat(),
            "lookback_start": lookback_start.isoformat(),
        },
        "coverage": {
            "quality_session_count": len(quality),
            "candidate_pair_count": candidate_pair_count,
            "valid_interval_count": valid_interval_count,
            "valid_speed_observation_count": valid_speed_count,
            "valid_pair_count": len(valid),
            "excluded_pair_count": excluded,
            "pair_coverage_pct": None if candidate_pair_count == 0 else 100.0 * len(valid) / candidate_pair_count,
            "pair_coverage_denominator": "candidate_pair_count",
            "exclusion_counts": dict(sorted(exclusion_counts.items())),
            "first_observation_date": None if first_day is None else first_day.isoformat(),
            "last_observation_date": None if last_day is None else last_day.isoformat(),
            "interval_iqr_hours": interval_iqr,
            "group_counts": group_counts,
            "previous_session_type_counts": dict(sorted(previous_type_counts.items())),
            "current_session_type_counts": dict(sorted(current_type_counts.items())),
            "fit_batch_load_count": 1 if use_fit_interval_fallback else 0,
            "coverage_definition": (
                "Pardekning er gyldige øktpar delt på kvalitetsøkter i analyseperioden. "
                "Den foregående kvalitetsøkten kan ligge før periodestart."
            ),
        },
        "interval_groups": [_group_summary(group, grouped[group]) for group in INTERVAL_GROUPS],
        "correlation": {
            "status": "VALID" if rho is not None else "INSUFFICIENT_DATA",
            "spearman_rho": rho,
            "quality_reasons": reasons,
            "minimum_pairs": MIN_PAIRS,
            "minimum_span_days": MIN_SPAN_DAYS,
            "minimum_interval_iqr_hours": MIN_INTERVAL_IQR_HOURS,
            "pairs_can_share_activity": True,
        },
        "quality_reasons": quality_reasons,
        "limitations": LIMITATIONS,
        "method": METHOD,
        "parameters": {
            "default_months": DEFAULT_MONTHS,
            "lookback_days": LOOKBACK_DAYS,
            "pairing_history_start": PAIRING_HISTORY_START.isoformat(),
            "quality_session_types": sorted(QUALITY_TYPES),
            "minimum_interval_hours": MIN_INTERVAL_HOURS,
            "maximum_interval_hours": MAX_INTERVAL_HOURS,
            "min_pairs": MIN_PAIRS,
            "min_span_days": MIN_SPAN_DAYS,
            "min_interval_iqr_hours": MIN_INTERVAL_IQR_HOURS,
            "use_fit_interval_fallback": use_fit_interval_fallback,
            "use_manual_session_reviews": use_manual_session_reviews,
            "moving_duration_used_as_end": False,
        },
        "calculation_seconds": round(elapsed, 4),
    }
