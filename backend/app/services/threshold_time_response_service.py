"""Eksplorativ sammenheng mellom registrert tid nær LT2 og fart ved samme puls.

Gjenbruker analyseblokkene fra load-speed-response og aktivitetsmålingen
calculate_threshold_time. Leser lagrede tidsserier i batch. Skriver ingenting
og kaller ikke Garmin. Gruppegrensene er beskrivende, ikke treningsdoser.
"""

from __future__ import annotations

import time
from datetime import date, datetime, time as time_of_day, timedelta
from statistics import median
from typing import Any, Optional

from sqlalchemy.orm import Session, joinedload

from ..database.models.activity import Activity
from ..storage import DataStorage
from ..utils.activity_filters import is_running_activity
from .activity_time import activity_local_date
from .classified_session_basis import (
    daterange_contains,
    threshold_history_rows,
    thresholds_on_local_day,
    validated_duration_minutes,
)
from .load_dose_response_service import _finite_number
from .load_speed_response_service import (
    DEFAULT_MONTHS,
    DEFAULT_TARGET_HR_BPM,
    LOAD_DAYS,
    MIN_BLOCKS_FOR_CORRELATION,
    _correlation,
    load_speed_response,
    spearman_rho,
)
from .segment_hr_history_service import _percentile
from .session_frequency_dose_response import data_quality
from .threshold_time_service import (
    QUALITY_GOOD,
    QUALITY_LOW,
    QUALITY_MISSING,
    QUALITY_MODERATE,
    QUALITY_UNCERTAIN,
    calculate_threshold_time,
)

LOAD_WEEKS = LOAD_DAYS / 7
FIT_BATCH_SIZE = 40
MIN_THRESHOLD_TIME_LEVELS = 3
HIGH_LOAD_CONFOUNDING_ABS_RHO = 0.7

MIN_ACTIVITY_COVERAGE_PCT = 90.0
MIN_DURATION_COVERAGE_PCT = 95.0
MIN_BLOCK_HR_COVERAGE_PCT = 90.0
USABLE_ACTIVITY_QUALITIES = frozenset({QUALITY_GOOD, QUALITY_MODERATE})

GROUP_BOUNDS = (
    ("UNDER_15", 0.0, 15.0),
    ("FROM_15_TO_30", 15.0, 30.0),
    ("FROM_30_TO_45", 30.0, 45.0),
    ("FROM_45_TO_60", 45.0, 60.0),
    ("FROM_60", 60.0, None),
)

METHOD = (
    "Analyseblokkene er de samme 70-dagersblokkene som load-speed-response. "
    "En blokk må allerede være gyldig der. I belastningsperioden summeres registrert tid "
    "med puls mellom 92 og 100 prosent av historisk LT2 for alle relevante løpeaktiviteter, "
    "uavhengig av økttype. Hver aktivitet beregnes med calculate_threshold_time og samme "
    "historiske LT2-oppslag som enkeltaktivitetsanalysen. "
    "near_lt2_minutes_per_week er samlet registrert tid delt på 60 og deretter på 4. "
    "Bare aktiviteter med kvalitet GOOD eller MODERATE inngår som brukbare målinger. "
    "Manglende dekning skaleres ikke opp. "
    "Spearman-rangkorrelasjon krever minst 8 gyldige blokker, minst 3 ulike eksponeringsnivåer "
    "og variasjon i fartsendringen."
)
LIMITATIONS = (
    "Analysen er eksplorativ og beskriver historisk samvariasjon, ikke en dokumentert effekt "
    "av tid nær terskelpuls. Puls reagerer med forsinkelse, så registrert tid kan avvike fra "
    "faktisk arbeidstid ved terskelintensitet. Perioder med flere minutter nær LT2 kan også ha "
    "høyere samlet treningsbelastning. Det gjøres ingen statistisk korreksjon for TSS. "
    "Kvalitetsgrensene for dekning er operative heuristikker. "
    "Analysen beregner ikke optimal terskeldose og gir ingen treningsanbefaling."
)


def minutes_group(minutes_per_week: float) -> Optional[str]:
    """Plasser en uavrundet, ikke-negativ minuttverdi i de faste intervallene."""
    if isinstance(minutes_per_week, bool) or minutes_per_week is None:
        return None
    try:
        value = float(minutes_per_week)
    except (TypeError, ValueError):
        return None
    if value != value or value < 0:
        return None
    for group_id, lower, upper in GROUP_BOUNDS:
        if value >= lower and (upper is None or value < upper):
            return group_id
    return None


def load_period_running_activities(db: Session, start: date, end: date) -> list[Activity]:
    """Løpeaktiviteter i belastningsvinduet, uten runder og uten hele historikken."""
    window_start = start - timedelta(days=1)
    window_end = end + timedelta(days=1)
    rows = (
        db.query(Activity)
        .options(joinedload(Activity.activity_type))
        .filter(
            Activity.start_time >= datetime.combine(window_start, time_of_day.min),
            Activity.start_time < datetime.combine(window_end + timedelta(days=1), time_of_day.min),
        )
        .all()
    )
    selected = []
    seen: set[str] = set()
    for activity in rows:
        activity_id = str(activity.activity_id)
        if activity_id in seen or not is_running_activity(activity, include_treadmill=False):
            continue
        if not daterange_contains(activity_local_date(activity), start, end):
            continue
        seen.add(activity_id)
        selected.append(activity)
    return selected


def _numeric_ids(activities: list[Activity]) -> list[int]:
    ids = []
    seen = set()
    for activity in activities:
        try:
            numeric = int(str(activity.activity_id))
        except (TypeError, ValueError):
            continue
        if numeric in seen:
            continue
        seen.add(numeric)
        ids.append(numeric)
    return ids


def load_fit_series_map(storage: DataStorage, activity_ids: list[int]) -> tuple[dict[str, Any], int]:
    """Filtrert batchinnlesing. Returnerer serier og antall parquet-oppslag."""
    found: dict[str, Any] = {}
    reads = 0
    for offset in range(0, len(activity_ids), FIT_BATCH_SIZE):
        batch = activity_ids[offset : offset + FIT_BATCH_SIZE]
        if not batch:
            continue
        reads += 1
        series, _status = storage.get_activity_details_map(batch)
        found.update(series)
    return found, reads


def measure_activity(
    activity: Activity,
    history: list[Any],
    series: Any,
) -> dict[str, Any]:
    local_day = activity_local_date(activity)
    _lt1, lt2 = thresholds_on_local_day(history, local_day)
    duration_minutes = validated_duration_minutes(activity.duration)
    duration_seconds = None if duration_minutes is None else duration_minutes * 60.0
    measurement = calculate_threshold_time(
        series,
        lt2,
        activity.duration,
        elapsed_duration_seconds=activity.elapsed_duration,
    )
    quality = measurement.get("quality") or QUALITY_MISSING
    usable = (
        quality in USABLE_ACTIVITY_QUALITIES
        and measurement.get("near_lt2_time_seconds") is not None
        and duration_seconds is not None
    )
    return {
        "activity_id": str(activity.activity_id),
        "local_date": local_day.isoformat(),
        "duration_seconds": duration_seconds,
        "has_fit": series is not None,
        "has_historical_lt2": lt2 is not None,
        "lt2_hr_bpm": lt2,
        "quality": quality,
        "usable": usable,
        "near_lt2_time_seconds": measurement.get("near_lt2_time_seconds") if usable else None,
        "valid_hr_seconds": measurement.get("valid_hr_seconds"),
        "hr_coverage_pct": measurement.get("hr_coverage_pct"),
        "quality_flags": list(measurement.get("quality_flags") or []),
    }


def _block_activities(block: dict[str, Any], activities: list[Activity]) -> list[Activity]:
    start = date.fromisoformat(block["load_start"])
    end = date.fromisoformat(block["load_end"])
    return [
        activity
        for activity in activities
        if daterange_contains(activity_local_date(activity), start, end)
    ]


def summarize_load_period(
    block: dict[str, Any],
    activities: list[Activity],
    measurements: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    rows = _block_activities(block, activities)
    running_count = len(rows)
    fit_count = 0
    lt2_count = 0
    measurable_count = 0
    low_count = 0
    uncertain_count = 0
    missing_duration = False
    total_duration = 0.0
    measured_duration = 0.0
    valid_hr = 0.0
    near_seconds = 0.0
    known_duration_count = 0

    for activity in rows:
        measured = measurements[str(activity.activity_id)]
        if measured["has_fit"]:
            fit_count += 1
        if measured["has_historical_lt2"]:
            lt2_count += 1
        if measured["quality"] == QUALITY_LOW:
            low_count += 1
        if measured["quality"] == QUALITY_UNCERTAIN:
            uncertain_count += 1
        duration = measured["duration_seconds"]
        if duration is None:
            missing_duration = True
        else:
            known_duration_count += 1
            total_duration += duration
        valid = _finite_number(measured.get("valid_hr_seconds"))
        if valid is not None and valid > 0:
            valid_hr += valid
        if measured["usable"]:
            measurable_count += 1
            if duration is not None:
                measured_duration += duration
            near_seconds += float(measured["near_lt2_time_seconds"])

    missing_count = running_count - measurable_count
    activity_coverage = None if running_count == 0 else 100.0 * measurable_count / running_count
    duration_coverage = None if missing_duration or total_duration <= 0 else 100.0 * measured_duration / total_duration
    hr_coverage = None if missing_duration or total_duration <= 0 else 100.0 * valid_hr / total_duration
    minutes_total = near_seconds / 60.0
    minutes_per_week = minutes_total / LOAD_WEEKS

    reasons: list[str] = []
    if not block.get("valid"):
        reasons.extend(block.get("exclusion_reasons") or ["LOAD_SPEED_BLOCK_EXCLUDED"])
    if running_count < 1:
        reasons.append("NO_RUNNING_ACTIVITIES")
    if missing_duration:
        reasons.append("MISSING_ACTIVITY_DURATION")
    if activity_coverage is None or activity_coverage < MIN_ACTIVITY_COVERAGE_PCT:
        reasons.append("INSUFFICIENT_ACTIVITY_COVERAGE")
    if duration_coverage is None or duration_coverage < MIN_DURATION_COVERAGE_PCT:
        reasons.append("INSUFFICIENT_DURATION_COVERAGE")
    if hr_coverage is None or hr_coverage < MIN_BLOCK_HR_COVERAGE_PCT:
        reasons.append("INSUFFICIENT_HR_COVERAGE")
    if lt2_count < running_count and running_count > 0:
        reasons.append("MISSING_HISTORICAL_LT2")
    if fit_count < running_count and running_count > 0:
        reasons.append("MISSING_FIT_TIMESERIES")

    incomplete = (
        activity_coverage is None
        or activity_coverage < 100.0
        or duration_coverage is None
        or duration_coverage < 100.0
        or missing_duration
    )
    if near_seconds == 0 and incomplete and running_count > 0:
        reasons.append("ZERO_OBSERVED_WITH_INCOMPLETE_COVERAGE")

    valid = (
        bool(block.get("valid"))
        and running_count >= 1
        and not missing_duration
        and activity_coverage is not None
        and activity_coverage >= MIN_ACTIVITY_COVERAGE_PCT
        and duration_coverage is not None
        and duration_coverage >= MIN_DURATION_COVERAGE_PCT
        and hr_coverage is not None
        and hr_coverage >= MIN_BLOCK_HR_COVERAGE_PCT
        and block.get("speed_change_pct") is not None
        and block.get("average_weekly_tss") is not None
    )
    if valid:
        quality = QUALITY_GOOD if hr_coverage >= 95.0 else QUALITY_MODERATE
    elif running_count == 0 or measurable_count == 0:
        quality = QUALITY_MISSING
    elif missing_duration or uncertain_count:
        quality = QUALITY_UNCERTAIN
    else:
        quality = QUALITY_LOW

    # Diagnostiske minutter returneres også når blokken er ugyldig, men bare fra brukbare målinger.
    return {
        **block,
        "running_activity_count": running_count,
        "activities_with_fit_count": fit_count,
        "activities_with_historical_lt2_count": lt2_count,
        "measurable_activity_count": measurable_count,
        "missing_activity_count": missing_count,
        "low_quality_activity_count": low_count,
        "uncertain_activity_count": uncertain_count,
        "total_running_duration_seconds": None if missing_duration else total_duration,
        "measured_running_duration_seconds": None if missing_duration else measured_duration,
        "valid_hr_seconds": valid_hr,
        "near_lt2_time_seconds": near_seconds,
        "near_lt2_minutes_total": minutes_total,
        "near_lt2_minutes_per_week": minutes_per_week,
        "activity_coverage_pct": activity_coverage,
        "duration_coverage_pct": duration_coverage,
        "hr_coverage_pct": hr_coverage,
        "threshold_time_valid": valid,
        "threshold_time_quality": quality,
        "threshold_time_quality_reasons": list(dict.fromkeys(reasons)),
        "threshold_time_exclusion_reasons": [] if valid else list(dict.fromkeys(reasons)),
    }


def _confounding(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    if len(blocks) < 2:
        return {
            "status": "INSUFFICIENT_DATA",
            "spearman_rho": None,
            "quality_reasons": ["INSUFFICIENT_BLOCKS"],
            "high_load_confounding_risk": False,
            "heuristic_threshold": HIGH_LOAD_CONFOUNDING_ABS_RHO,
        }
    xs = [float(block["near_lt2_minutes_per_week"]) for block in blocks]
    ys = [float(block["average_weekly_tss"]) for block in blocks]
    rho = spearman_rho(xs, ys)
    risk = rho is not None and abs(rho) >= HIGH_LOAD_CONFOUNDING_ABS_RHO
    return {
        "status": "VALID" if rho is not None else "INSUFFICIENT_DATA",
        "spearman_rho": rho,
        "quality_reasons": [] if rho is not None else ["INSUFFICIENT_DATA"],
        "high_load_confounding_risk": risk,
        "heuristic_threshold": HIGH_LOAD_CONFOUNDING_ABS_RHO,
        "note": (
            "Diagnostisk heuristikk. Perioder med mer registrert tid nær terskelpuls kan også ha "
            "høyere samlet treningsbelastning. En svak korrelasjon med TSS dokumenterer ikke en "
            "uavhengig effekt. Det gjøres ingen statistisk korreksjon."
        ),
    }


def _empty_group(group_id: str, lower: float, upper: Optional[float]) -> dict[str, Any]:
    return {
        "group_id": group_id,
        "lower_bound_minutes": lower,
        "upper_bound_minutes": upper,
        "block_count": 0,
        "median_near_lt2_minutes_per_week": None,
        "median_weekly_tss": None,
        "median_speed_change_pct": None,
        "q1_speed_change_pct": None,
        "q3_speed_change_pct": None,
        "improved_block_count": 0,
        "improvement_rate_pct": None,
        "median_hr_coverage_pct": None,
        "block_ids": [],
        "data_quality": "NO_DATA",
    }


def analyze_threshold_time_dose_response(valid_blocks: list[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = {group_id: [] for group_id, _lower, _upper in GROUP_BOUNDS}
    seen: set[str] = set()
    for block in valid_blocks:
        if block.get("threshold_time_valid") is not True:
            continue
        minutes = _finite_number(block.get("near_lt2_minutes_per_week"))
        change = _finite_number(block.get("speed_change_pct"))
        tss = _finite_number(block.get("average_weekly_tss"))
        if minutes is None or minutes < 0 or change is None or tss is None or tss < 0:
            continue
        group_id = minutes_group(minutes)
        if group_id is None:
            continue
        identity = f"{block.get('start_date')}|{block.get('end_date')}"
        if identity in seen:
            continue
        seen.add(identity)
        grouped[group_id].append(block)

    groups = []
    for group_id, lower, upper in GROUP_BOUNDS:
        rows = grouped[group_id]
        if not rows:
            groups.append(_empty_group(group_id, lower, upper))
            continue
        changes = [float(row["speed_change_pct"]) for row in rows]
        improved = sum(1 for value in changes if value > 0)
        coverages = [
            float(row["hr_coverage_pct"])
            for row in rows
            if _finite_number(row.get("hr_coverage_pct")) is not None
        ]
        show_spread = len(rows) >= 2
        groups.append(
            {
                "group_id": group_id,
                "lower_bound_minutes": lower,
                "upper_bound_minutes": upper,
                "block_count": len(rows),
                "median_near_lt2_minutes_per_week": float(
                    median([float(row["near_lt2_minutes_per_week"]) for row in rows])
                ),
                "median_weekly_tss": float(median([float(row["average_weekly_tss"]) for row in rows])),
                "median_speed_change_pct": float(median(changes)),
                "q1_speed_change_pct": _percentile(changes, 0.25) if show_spread else None,
                "q3_speed_change_pct": _percentile(changes, 0.75) if show_spread else None,
                "improved_block_count": improved,
                "improvement_rate_pct": 100.0 * improved / len(rows),
                "median_hr_coverage_pct": None if not coverages else float(median(coverages)),
                "block_ids": [f"{row.get('start_date')}|{row.get('end_date')}" for row in rows],
                "data_quality": data_quality(len(rows)),
            }
        )
    nonempty = sum(1 for group in groups if group["block_count"] > 0)
    return {
        "status": "INSUFFICIENT_DATA" if not valid_blocks else "DESCRIPTIVE_ONLY",
        "groups": groups,
        "group_count_with_data": nonempty,
        "limitations": (
            "Gruppene er faste beskrivende intervaller for registrerte minutter per uke. "
            "De er ikke anbefalte treningsdoser og er ikke tilpasset observert fremgang."
        ),
    }


def threshold_time_response(
    db: Session,
    storage: DataStorage,
    as_of: date,
    months: int = DEFAULT_MONTHS,
    target_hr_bpm: float = DEFAULT_TARGET_HR_BPM,
) -> dict[str, Any]:
    started = time.perf_counter()
    base = load_speed_response(db, as_of, months, target_hr_bpm)
    blocks_in = base["blocks"]
    activities: list[Activity] = []
    if blocks_in:
        load_start = min(date.fromisoformat(block["load_start"]) for block in blocks_in)
        load_end = max(date.fromisoformat(block["load_end"]) for block in blocks_in)
        activities = load_period_running_activities(db, load_start, load_end)
        load_days = {
            day
            for block in blocks_in
            for day in _days(date.fromisoformat(block["load_start"]), date.fromisoformat(block["load_end"]))
        }
        activities = [activity for activity in activities if activity_local_date(activity) in load_days]

    history = threshold_history_rows(db) if activities else []
    series_map, parquet_reads = load_fit_series_map(storage, _numeric_ids(activities))
    measurements: dict[str, dict[str, Any]] = {}
    for activity in activities:
        activity_id = str(activity.activity_id)
        if activity_id in measurements:
            continue
        measurements[activity_id] = measure_activity(activity, history, series_map.get(activity_id))

    blocks = [summarize_load_period(block, activities, measurements) for block in blocks_in]
    valid_blocks = [block for block in blocks if block["threshold_time_valid"]]
    exclusion_counts: dict[str, int] = {}
    for block in blocks:
        for reason in block["threshold_time_exclusion_reasons"]:
            exclusion_counts[reason] = exclusion_counts.get(reason, 0) + 1

    correlation = _correlation(
        valid_blocks,
        exposure_key="near_lt2_minutes_per_week",
        min_levels=MIN_THRESHOLD_TIME_LEVELS,
        insufficient_levels_reason="INSUFFICIENT_THRESHOLD_TIME_LEVELS",
        minimum_levels_key="minimum_threshold_time_levels",
    )
    correlation["valid_block_count"] = len(valid_blocks)
    correlation["excluded_block_count"] = len(blocks) - len(valid_blocks)
    confounding = _confounding(valid_blocks)
    dose_response = analyze_threshold_time_dose_response(valid_blocks)
    quality_reasons = list(correlation["quality_reasons"])
    if confounding["high_load_confounding_risk"]:
        quality_reasons.append("HIGH_LOAD_CONFOUNDING_RISK")

    running_total = len({str(activity.activity_id) for activity in activities})
    fit_total = sum(1 for activity in activities if measurements[str(activity.activity_id)]["has_fit"])
    lt2_total = sum(1 for activity in activities if measurements[str(activity.activity_id)]["has_historical_lt2"])
    measurable_total = sum(1 for activity in activities if measurements[str(activity.activity_id)]["usable"])
    duration_values = [
        measurements[str(activity.activity_id)]["duration_seconds"]
        for activity in activities
        if measurements[str(activity.activity_id)]["duration_seconds"] is not None
    ]
    valid_hr_total = sum(
        float(measurements[str(activity.activity_id)]["valid_hr_seconds"] or 0)
        for activity in activities
        if _finite_number(measurements[str(activity.activity_id)].get("valid_hr_seconds"))
    )
    duration_total = sum(duration_values) if len(duration_values) == len(activities) and activities else None
    elapsed = time.perf_counter() - started
    return {
        "as_of_date": base["as_of_date"],
        "target_hr_bpm": base["target_hr_bpm"],
        "months": base["months"],
        "start_date": base["start_date"],
        "end_date": base["end_date"],
        "reference_days": base["reference_days"],
        "load_days": base["load_days"],
        "follow_up_days": base["follow_up_days"],
        "block_days": base["block_days"],
        "possible_block_count": len(blocks),
        "valid_block_count": len(valid_blocks),
        "excluded_block_count": len(blocks) - len(valid_blocks),
        "exclusion_counts": dict(sorted(exclusion_counts.items())),
        "running_activity_count": running_total,
        "activities_with_fit_count": fit_total,
        "activities_with_historical_lt2_count": lt2_total,
        "measurable_activity_count": measurable_total,
        "fit_coverage_pct": None if running_total == 0 else 100.0 * fit_total / running_total,
        "historical_lt2_coverage_pct": None if running_total == 0 else 100.0 * lt2_total / running_total,
        "hr_coverage_pct": None if not duration_total else 100.0 * valid_hr_total / duration_total,
        "median_near_lt2_minutes_per_week": (
            None
            if not valid_blocks
            else float(median([block["near_lt2_minutes_per_week"] for block in valid_blocks]))
        ),
        "quality": "VALID" if correlation["status"] == "VALID" else "INSUFFICIENT_DATA",
        "quality_reasons": quality_reasons,
        "status": correlation["status"],
        "correlation": correlation,
        "load_confounding": confounding,
        "dose_response": dose_response,
        "blocks": blocks,
        "method": METHOD,
        "limitations": LIMITATIONS,
        "calculation_seconds": round(elapsed, 4),
        "fit_batch_reads": parquet_reads,
        "parameters": {
            "min_activity_coverage_pct": MIN_ACTIVITY_COVERAGE_PCT,
            "min_duration_coverage_pct": MIN_DURATION_COVERAGE_PCT,
            "min_block_hr_coverage_pct": MIN_BLOCK_HR_COVERAGE_PCT,
            "usable_activity_qualities": sorted(USABLE_ACTIVITY_QUALITIES),
            "min_blocks_for_correlation": MIN_BLOCKS_FOR_CORRELATION,
            "min_threshold_time_levels": MIN_THRESHOLD_TIME_LEVELS,
            "high_load_confounding_abs_rho": HIGH_LOAD_CONFOUNDING_ABS_RHO,
            "fit_batch_size": FIT_BATCH_SIZE,
            "load_weeks": LOAD_WEEKS,
            "observed_speed_only": True,
        },
    }


def _days(start: date, end: date) -> list[date]:
    days = []
    cursor = start
    while cursor <= end:
        days.append(cursor)
        cursor += timedelta(days=1)
    return days
