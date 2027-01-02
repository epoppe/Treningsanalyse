"""Eksplorativ sammenheng mellom treningsbelastning og fart ved samme puls.

Leser eksisterende daglig TSS og observerte hastighetsobservasjoner.
Skriver ingenting, leser ikke FIT-filer og kaller ikke Garmin.
"""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database.models.activity import Activity
from .analysis_read_cache import cached_analysis, database_cache_token
from .individual_load_range_service import analyze_individual_load_ranges
from .load_dose_response_service import analyze_load_dose_response
from .segment_hr_history_service import ALLOWED_HISTORY_MONTHS
from .segment_speed_at_hr_service import (
    HR_TOLERANCE_BPM,
    SYSTEMATIC_HR_DIFF_BPM,
    TARGET_HEART_RATES_BPM,
    _period_comparison,
    load_speed_observations,
    pace_seconds_from_kmh,
)
from .training_stress_service import TrainingStressService

DEFAULT_TARGET_HR_BPM = 150.0
DEFAULT_MONTHS = 36
REFERENCE_DAYS = 21
LOAD_DAYS = 28
FOLLOW_UP_DAYS = 21
BLOCK_DAYS = REFERENCE_DAYS + LOAD_DAYS + FOLLOW_UP_DAYS
MIN_PERIOD_ACTIVITIES = 3
MIN_BLOCKS_FOR_CORRELATION = 8
MIN_LOAD_LEVELS = 3
LOAD_WEEKS = LOAD_DAYS / 7

METHOD = (
    "Historikken deles i komplette, ikke-overlappende blokker på 70 dager, forankret bakover fra siste komplette kalenderdag. "
    "Hver blokk har 21 dagers referanse, 28 dagers belastning og 21 dagers oppfølging. "
    "Belastningen er gjennomsnittlig ukentlig TSS i belastningsperioden, beregnet fra TrainingStressService.daily_load. "
    "Bekreftet hvile teller som 0. Ukjent eller ufullstendig belastning erstattes ikke med null, og slike blokker inngår ikke i sammenhengen. "
    "Farten er observert median løpsfart ved målpulsen, med én observasjon per aktivitet. "
    "Prosentvis fartsendring er positiv når farten er høyere i oppfølgingsperioden. "
    "pace_change_seconds_per_km er tempo etter minus tempo før, så negativ verdi betyr raskere tempo. "
    "Spearman-rangkorrelasjon beregnes bare ved minst 8 gyldige blokker, minst 3 belastningsnivåer og variasjon i fartsendringen. "
    "Like verdier får gjennomsnittlig rang."
)
LIMITATIONS = (
    "Analysen er eksplorativ og beskriver historisk samvariasjon, ikke en dokumentert treningseffekt. "
    "Den kan påvirkes av langsiktig formutvikling, sesongvariasjon, temperatur og terreng, tidligere treningsbelastning, "
    "restitusjon, sykdom og skade, endret sammensetning av treningen, begrenset antall observasjoner og trening i referanse- og oppfølgingsperiodene. "
    "Det gjøres ingen statistisk korreksjon for disse forholdene. "
    "Analysen beregner ikke optimal treningsbelastning og gir ingen treningsanbefaling."
)


def _add_months(day: date, delta: int) -> date:
    month_index = day.year * 12 + (day.month - 1) + delta
    year, month = divmod(month_index, 12)
    month += 1
    if month == 2:
        leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
        last = 29 if leap else 28
    elif month in {4, 6, 9, 11}:
        last = 30
    else:
        last = 31
    return date(year, month, min(day.day, last))


def history_window(as_of: date, months: int) -> dict[str, date]:
    """Siste komplette kalenderdag er dagen før referansedagen."""
    end = as_of - timedelta(days=1)
    start = _add_months(as_of, -months)
    return {"start": start, "end": end}


def analysis_blocks(start: date, end: date) -> list[dict[str, date]]:
    """Komplette 70-dagersblokker, bakover fra sluttdatoen, uten overlapp."""
    blocks: list[dict[str, date]] = []
    block_end = end
    while True:
        block_start = block_end - timedelta(days=BLOCK_DAYS - 1)
        if block_start < start:
            break
        reference_start = block_start
        reference_end = reference_start + timedelta(days=REFERENCE_DAYS - 1)
        load_start = reference_end + timedelta(days=1)
        load_end = load_start + timedelta(days=LOAD_DAYS - 1)
        follow_start = load_end + timedelta(days=1)
        follow_end = follow_start + timedelta(days=FOLLOW_UP_DAYS - 1)
        blocks.append(
            {
                "start": block_start,
                "end": block_end,
                "reference_start": reference_start,
                "reference_end": reference_end,
                "load_start": load_start,
                "load_end": load_end,
                "follow_start": follow_start,
                "follow_end": follow_end,
            }
        )
        block_end = block_start - timedelta(days=1)
    blocks.reverse()
    return blocks


def _period_rows(
    observations: list[dict[str, Any]],
    target: float,
    start: date,
    end: date,
) -> list[dict[str, Any]]:
    return [
        row
        for row in observations
        if row["target_hr_bpm"] == target and start <= row["local_day"] <= end
    ]


def _load_summary(days: list[dict[str, Any]]) -> dict[str, Any]:
    training_days = sum(1 for row in days if row["coverage_status"] == "activity")
    rest_days = sum(1 for row in days if row["coverage_status"] == "rest")
    unknown_days = sum(1 for row in days if row["coverage_status"] == "unknown")
    incomplete_days = sum(1 for row in days if row["coverage_status"] == "incomplete")
    known = [row["tss"] for row in days if row["tss"] is not None]
    complete = len(days) == LOAD_DAYS and len(known) == LOAD_DAYS and unknown_days == 0 and incomplete_days == 0
    total = float(sum(known)) if complete else None
    return {
        "total_tss": total,
        "average_weekly_tss": None if total is None else total / LOAD_WEEKS,
        "training_days": training_days,
        "rest_days": rest_days,
        "unknown_days": unknown_days,
        "incomplete_days": incomplete_days,
        "load_coverage_pct": None if not days else 100.0 * len(known) / len(days),
        "load_complete": complete,
    }


def _average_ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda index: values[index])
    ranks = [0.0] * len(values)
    index = 0
    while index < len(order):
        end = index
        while end + 1 < len(order) and values[order[end + 1]] == values[order[index]]:
            end += 1
        rank = (index + end) / 2 + 1
        for position in range(index, end + 1):
            ranks[order[position]] = rank
        index = end + 1
    return ranks


def _pearson(xs: list[float], ys: list[float]) -> Optional[float]:
    count = len(xs)
    if count < 2 or count != len(ys):
        return None
    mean_x = sum(xs) / count
    mean_y = sum(ys) / count
    var_x = sum((value - mean_x) ** 2 for value in xs)
    var_y = sum((value - mean_y) ** 2 for value in ys)
    if var_x <= 0 or var_y <= 0:
        return None
    covariance = sum((xs[index] - mean_x) * (ys[index] - mean_y) for index in range(count))
    return covariance / (var_x ** 0.5 * var_y ** 0.5)


def spearman_rho(xs: list[float], ys: list[float]) -> Optional[float]:
    if len(xs) != len(ys) or len(xs) < 2:
        return None
    return _pearson(_average_ranks(xs), _average_ranks(ys))


def _sign(value: float) -> int:
    if value > 0:
        return 1
    if value < 0:
        return -1
    return 0


def _correlation(
    blocks: list[dict[str, Any]],
    *,
    exposure_key: str = "average_weekly_tss",
    outcome_key: str = "speed_change_pct",
    min_levels: int = MIN_LOAD_LEVELS,
    insufficient_levels_reason: str = "INSUFFICIENT_LOAD_LEVELS",
    minimum_levels_key: str = "minimum_load_levels",
) -> dict[str, Any]:
    xs = [float(block[exposure_key]) for block in blocks]
    ys = [float(block[outcome_key]) for block in blocks]
    reasons: list[str] = []
    if len(blocks) < MIN_BLOCKS_FOR_CORRELATION:
        reasons.append("INSUFFICIENT_BLOCKS")
    if len(set(xs)) < min_levels:
        reasons.append(insufficient_levels_reason)
    if len(set(ys)) < 2:
        reasons.append("NO_SPEED_CHANGE_VARIATION")
    rho = None if reasons else spearman_rho(xs, ys)
    if not reasons and rho is None:
        reasons.append("INSUFFICIENT_DATA")
    leave_one_out: list[float] = []
    if rho is not None:
        for index in range(len(blocks)):
            reduced_x = xs[:index] + xs[index + 1 :]
            reduced_y = ys[:index] + ys[index + 1 :]
            reduced = spearman_rho(reduced_x, reduced_y)
            if reduced is not None:
                leave_one_out.append(reduced)
    direction_stable = None
    if rho is not None:
        direction_stable = bool(leave_one_out) and len(leave_one_out) == len(blocks) and all(
            _sign(value) == _sign(rho) for value in leave_one_out
        )
    return {
        "status": "INSUFFICIENT_DATA" if rho is None else "VALID",
        "spearman_rho": rho,
        "quality_reasons": [] if rho is not None else (reasons or ["INSUFFICIENT_DATA"]),
        "leave_one_out_min_rho": None if not leave_one_out else min(leave_one_out),
        "leave_one_out_max_rho": None if not leave_one_out else max(leave_one_out),
        "direction_stable": direction_stable,
        "minimum_blocks": MIN_BLOCKS_FOR_CORRELATION,
        minimum_levels_key: min_levels,
    }


def _block_payload(
    index: int,
    window: dict[str, date],
    observations: list[dict[str, Any]],
    daily_by_date: dict[str, dict[str, Any]],
    target: float,
) -> dict[str, Any]:
    reference = _period_rows(observations, target, window["reference_start"], window["reference_end"])
    follow = _period_rows(observations, target, window["follow_start"], window["follow_end"])
    load_days = []
    cursor = window["load_start"]
    while cursor <= window["load_end"]:
        load_days.append(daily_by_date[cursor.isoformat()])
        cursor += timedelta(days=1)
    load = _load_summary(load_days)
    comparison = _period_comparison(
        target,
        reference,
        follow,
        [window["reference_start"].isoformat()],
        [window["follow_start"].isoformat()],
    )
    reasons: list[str] = []
    if not load["load_complete"]:
        reasons.append("INCOMPLETE_LOAD")
    if len(reference) < MIN_PERIOD_ACTIVITIES:
        reasons.append("INSUFFICIENT_REFERENCE_ACTIVITIES")
    if len(follow) < MIN_PERIOD_ACTIVITIES:
        reasons.append("INSUFFICIENT_FOLLOW_UP_ACTIVITIES")
    if not comparison["comparable"]:
        for reason in comparison["quality_reasons"]:
            if reason not in reasons:
                reasons.append(reason)
    before = comparison["previous_speed_kmh"]
    after = comparison["recent_speed_kmh"]
    speed_change = None if before is None or after is None else after - before
    speed_change_pct = None if speed_change is None or not before else 100.0 * speed_change / before
    pace_before = pace_seconds_from_kmh(before)
    pace_after = pace_seconds_from_kmh(after)
    pace_change = None if pace_before is None or pace_after is None else pace_after - pace_before
    valid = not reasons and comparison["comparable"] and speed_change_pct is not None and load["average_weekly_tss"] is not None
    return {
        "block_index": index,
        "start_date": window["start"].isoformat(),
        "end_date": window["end"].isoformat(),
        "reference_start": window["reference_start"].isoformat(),
        "reference_end": window["reference_end"].isoformat(),
        "load_start": window["load_start"].isoformat(),
        "load_end": window["load_end"].isoformat(),
        "follow_start": window["follow_start"].isoformat(),
        "follow_end": window["follow_end"].isoformat(),
        "total_tss": load["total_tss"],
        "average_weekly_tss": load["average_weekly_tss"],
        "training_days": load["training_days"],
        "rest_days": load["rest_days"],
        "unknown_days": load["unknown_days"],
        "incomplete_days": load["incomplete_days"],
        "load_coverage_pct": load["load_coverage_pct"],
        "speed_before_kmh": before,
        "speed_after_kmh": after,
        "speed_change_kmh": speed_change,
        "speed_change_pct": speed_change_pct,
        "pace_before_seconds_per_km": pace_before,
        "pace_after_seconds_per_km": pace_after,
        "pace_change_seconds_per_km": pace_change,
        "median_hr_before": None if not reference else float(median([row["hr"] for row in reference])),
        "median_hr_after": None if not follow else float(median([row["hr"] for row in follow])),
        "reference_activity_count": len(reference),
        "follow_up_activity_count": len(follow),
        "quality": comparison["quality"],
        "quality_reasons": comparison["quality_reasons"],
        "comparable": comparison["comparable"],
        "valid": valid,
        "exclusion_reasons": reasons,
    }


def load_speed_response(
    db: Session,
    as_of: date,
    months: int = DEFAULT_MONTHS,
    target_hr_bpm: float = DEFAULT_TARGET_HR_BPM,
    history: Optional[list] = None,
) -> dict[str, Any]:
    if months not in ALLOWED_HISTORY_MONTHS:
        raise ValueError("months må være 3, 6, 12, 24 eller 36")
    target = float(target_hr_bpm)
    if target not in TARGET_HEART_RATES_BPM:
        raise ValueError("target_hr_bpm må være 120, 130, 140, 150, 160 eller 170")

    if history is None:
        stamp = db.query(
            func.count(Activity.activity_id),
            func.max(Activity.start_time),
            func.sum(Activity.duration),
            func.sum(Activity.average_heart_rate),
            func.sum(Activity.training_stress_score),
        ).one()
        key = (
            "load-speed",
            database_cache_token(db),
            as_of.isoformat(),
            months,
            target,
            tuple(stamp),
        )
        return cached_analysis(
            key,
            lambda: _load_speed_response(db, as_of, months, target, history),
        )
    return _load_speed_response(db, as_of, months, target, history)


def _load_speed_response(
    db: Session,
    as_of: date,
    months: int,
    target: float,
    history: Optional[list],
) -> dict[str, Any]:
    window = history_window(as_of, months)
    blocks = analysis_blocks(window["start"], window["end"])
    observations = load_speed_observations(db, as_of, window["start"], window["end"])["observations"]
    daily = (
        TrainingStressService(db).daily_load(window["start"], window["end"], history=history)
        if blocks
        else []
    )
    daily_by_date = {row["date"]: row for row in daily}

    payloads = [
        _block_payload(index, block, observations, daily_by_date, target)
        for index, block in enumerate(blocks)
    ]
    valid_blocks = [block for block in payloads if block["valid"]]
    exclusion_counts: dict[str, int] = {}
    for block in payloads:
        for reason in block["exclusion_reasons"]:
            exclusion_counts[reason] = exclusion_counts.get(reason, 0) + 1
    correlation = _correlation(valid_blocks)
    quality = "VALID" if correlation["status"] == "VALID" else "INSUFFICIENT_DATA"
    dose_response = analyze_load_dose_response(valid_blocks)
    return {
        "as_of_date": as_of.isoformat(),
        "target_hr_bpm": target,
        "months": months,
        "start_date": window["start"].isoformat(),
        "end_date": window["end"].isoformat(),
        "hr_tolerance_bpm": HR_TOLERANCE_BPM,
        "available_heart_rates": list(TARGET_HEART_RATES_BPM),
        "reference_days": REFERENCE_DAYS,
        "load_days": LOAD_DAYS,
        "follow_up_days": FOLLOW_UP_DAYS,
        "block_days": BLOCK_DAYS,
        "possible_block_count": len(payloads),
        "valid_block_count": len(valid_blocks),
        "excluded_block_count": len(payloads) - len(valid_blocks),
        "exclusion_counts": dict(sorted(exclusion_counts.items())),
        "quality": quality,
        "quality_reasons": correlation["quality_reasons"],
        "correlation": correlation,
        "dose_response": dose_response,
        "individual_load_ranges": analyze_individual_load_ranges(
            valid_blocks,
            dose_response,
            {"start": window["start"], "end": window["end"]},
        ),
        "blocks": payloads,
        "method": METHOD,
        "limitations": LIMITATIONS,
        "parameters": {
            "systematic_hr_diff_bpm": SYSTEMATIC_HR_DIFF_BPM,
            "min_period_activities": MIN_PERIOD_ACTIVITIES,
            "min_blocks_for_correlation": MIN_BLOCKS_FOR_CORRELATION,
            "min_load_levels": MIN_LOAD_LEVELS,
            "observed_speed_only": True,
        },
    }
