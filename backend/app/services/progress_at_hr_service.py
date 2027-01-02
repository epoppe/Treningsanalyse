"""Fremgang ved fast puls over lang historikk.

Sammenligner samme geografiske segment og flat stabil fart.
Leser lagrede observasjoner. Ingen FIT-lesing og ingen databaseskriving.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from statistics import median
from typing import Any, Optional

from sqlalchemy.orm import Session

from .performance_history.config import DEFAULT_CONFIG
from .performance_history.observations import exclusion_reasons, load_segment_efforts, load_steady_observations
from .performance_history.stats import finite, local_today
from .steady_running_segment_service import MAX_MEAN_SPEED_MPS, MIN_MEAN_SPEED_MPS

HR_TOLERANCE_BPM = 5.0
ROLLING_DAYS = 90
HISTORY_YEARS = 10
MIN_SEGMENT_DAYS = 2
MIN_ROLLING_ACTIVITIES = 2
MIN_SEGMENT_SECONDS = 10 * 60
YEAR_DAYS = 365

METHOD = (
    "Farten måles på godkjente segmentpasseringer som varer minst 10 minutter, der snittpulsen ligger innenfor ±5 slag fra målpulsen, "
    "etter 10 minutters oppvarming. Hver aktivitet teller én gang per segment. "
    "Kurven for samme segment viser segmentjustert fart: hver strekning måles mot sitt eget nivå, "
    "slik at bratte og flate segmenter ikke blandes. Bare segmenter som er løpt på minst to dager inngår. "
    "Flat fart er median hastighet på stabile, nesten flate løpssegmenter ved samme puls. "
    "Glidende snitt er gjennomsnittet av observasjonene i de siste 90 dagene, og vises bare når minst to aktiviteter inngår."
)


def _shift_years(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:
        return day.replace(year=day.year + years, day=28)


def history_start(as_of: date, years: int = HISTORY_YEARS) -> date:
    return _shift_years(as_of, -years) + timedelta(days=1)


def month_sample_dates(start: date, end: date) -> list[date]:
    samples: list[date] = []
    year, month = start.year, start.month
    while True:
        if month == 12:
            month_end = date(year, 12, 31)
        else:
            month_end = date(year, month + 1, 1) - timedelta(days=1)
        if month_end >= start:
            samples.append(min(month_end, end))
        if month_end >= end:
            break
        month += 1
        if month == 13:
            month = 1
            year += 1
    if not samples or samples[-1] != end:
        samples.append(end)
    return samples


def _mean(values: list[float]) -> Optional[float]:
    if not values:
        return None
    return sum(values) / len(values)


def _hr_matches(observation: dict[str, Any], target_hr: float, tolerance: float) -> bool:
    hr = finite(observation.get("averageHr"))
    return hr is not None and abs(hr - target_hr) <= tolerance


def _usable(observation: dict[str, Any], target_hr: float, tolerance: float) -> bool:
    if exclusion_reasons(observation, needs_hr=True):
        return False
    return _hr_matches(observation, target_hr, tolerance)


def _long_enough(observation: dict[str, Any]) -> bool:
    elapsed = finite(observation.get("elapsedSeconds"))
    moving = finite(observation.get("movingSeconds"))
    duration = elapsed if elapsed is not None else moving
    return duration is not None and duration >= MIN_SEGMENT_SECONDS


def _in_range(day_text: str, start: date, end: date) -> bool:
    day = date.fromisoformat(day_text)
    return start <= day <= end


def collapse_segment_points(observations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Én medianfart per aktivitet og segment."""
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in observations:
        segment_id = row.get("segmentId")
        speed = finite(row.get("speedKmh"))
        if not segment_id or speed is None or speed <= 0:
            continue
        grouped[(str(row["activityId"]), str(segment_id))].append(row)
    points = []
    for (activity_id, segment_id), members in grouped.items():
        sample = members[0]
        points.append({
            "activityId": activity_id,
            "activityDate": sample["activityDate"],
            "segmentId": segment_id,
            "segmentName": sample.get("segmentName") or segment_id,
            "distanceM": finite(sample.get("segmentDistanceM")) or finite(sample.get("distanceM")),
            "speedKmh": float(median([float(member["speedKmh"]) for member in members])),
        })
    return points


def collapse_flat_points(observations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Én medianfart per aktivitet på flate stabile segmenter."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in observations:
        speed = finite(row.get("speedKmh"))
        speed_mps = finite(row.get("speedMps"))
        if speed is None or speed_mps is None:
            continue
        if not (MIN_MEAN_SPEED_MPS <= speed_mps <= MAX_MEAN_SPEED_MPS):
            continue
        grouped[str(row["activityId"])].append(row)
    points = []
    for activity_id, members in grouped.items():
        sample = members[0]
        points.append({
            "activityId": activity_id,
            "activityDate": sample["activityDate"],
            "speedKmh": float(median([float(member["speedKmh"]) for member in members])),
        })
    return points


def _repeated_baselines(points: list[dict[str, Any]]) -> dict[str, float]:
    by_segment: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for point in points:
        by_segment[point["segmentId"]].append(point)
    baselines = {}
    for segment_id, members in by_segment.items():
        days = {member["activityDate"] for member in members}
        if len(days) < MIN_SEGMENT_DAYS:
            continue
        baselines[segment_id] = float(median([member["speedKmh"] for member in members]))
    return baselines


def same_segment_rolling(
    points: list[dict[str, Any]],
    sample_dates: list[date],
    *,
    window_days: int = ROLLING_DAYS,
) -> dict[str, Any]:
    baselines = _repeated_baselines(points)
    reference = float(median(baselines.values())) if baselines else None
    series = []
    for sample in sample_dates:
        start = sample - timedelta(days=window_days - 1)
        window = [
            point for point in points
            if point["segmentId"] in baselines and _in_range(point["activityDate"], start, sample)
        ]
        by_segment: dict[str, list[float]] = defaultdict(list)
        for point in window:
            by_segment[point["segmentId"]].append(point["speedKmh"])
        relatives = []
        for segment_id, speeds in by_segment.items():
            segment_mean = _mean(speeds)
            baseline = baselines[segment_id]
            if segment_mean is None or baseline <= 0:
                continue
            relatives.append(segment_mean / baseline)
        rolling_index = _mean(relatives)
        activities = len({point["activityId"] for point in window})
        series.append({
            "date": sample.isoformat(),
            "rollingMeanKmh": None if activities < MIN_ROLLING_ACTIVITIES or rolling_index is None or reference is None else rolling_index * reference,
            "activities": activities,
            "segments": len(by_segment),
            "observations": len(window),
        })
    return {
        "referenceSpeedKmh": reference,
        "repeatedSegments": len(baselines),
        "points": series,
    }


def flat_rolling(
    points: list[dict[str, Any]],
    sample_dates: list[date],
    *,
    window_days: int = ROLLING_DAYS,
) -> list[dict[str, Any]]:
    series = []
    for sample in sample_dates:
        start = sample - timedelta(days=window_days - 1)
        window = [point for point in points if _in_range(point["activityDate"], start, sample)]
        activities = len({point["activityId"] for point in window})
        series.append({
            "date": sample.isoformat(),
            "rollingMeanKmh": None if activities < MIN_ROLLING_ACTIVITIES else _mean([point["speedKmh"] for point in window]),
            "activities": activities,
        })
    return series


def _latest_value(points: list[dict[str, Any]], key: str = "rollingMeanKmh") -> Optional[dict[str, Any]]:
    for point in reversed(points):
        if point.get(key) is not None:
            return point
    return None


def _value_on_or_before(points: list[dict[str, Any]], day: date) -> Optional[dict[str, Any]]:
    chosen = None
    for point in points:
        if date.fromisoformat(point["date"]) <= day and point.get("rollingMeanKmh") is not None:
            chosen = point
    return chosen


def comparable_segments(
    points: list[dict[str, Any]],
    *,
    as_of: date,
    year_days: int = YEAR_DAYS,
) -> dict[str, Any]:
    current_from = as_of - timedelta(days=year_days - 1)
    reference_to = current_from - timedelta(days=1)
    reference_from = reference_to - timedelta(days=year_days - 1)
    current: dict[str, list[dict[str, Any]]] = defaultdict(list)
    reference: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for point in points:
        if _in_range(point["activityDate"], current_from, as_of):
            current[point["segmentId"]].append(point)
        elif _in_range(point["activityDate"], reference_from, reference_to):
            reference[point["segmentId"]].append(point)
    rows = []
    for segment_id in sorted(set(current) & set(reference)):
        before = float(median([item["speedKmh"] for item in reference[segment_id]]))
        after = float(median([item["speedKmh"] for item in current[segment_id]]))
        sample = current[segment_id][0]
        rows.append({
            "segmentId": segment_id,
            "name": sample["segmentName"],
            "distanceM": sample.get("distanceM"),
            "referenceSpeedKmh": before,
            "currentSpeedKmh": after,
            "changePct": None if before <= 0 else (after - before) / before * 100.0,
            "referenceObservations": len(reference[segment_id]),
            "currentObservations": len(current[segment_id]),
        })
    rows.sort(key=lambda row: (row["name"] or "", row["segmentId"]))
    changes = [row["changePct"] for row in rows if row["changePct"] is not None]
    return {
        "currentFrom": current_from.isoformat(),
        "currentTo": as_of.isoformat(),
        "referenceFrom": reference_from.isoformat(),
        "referenceTo": reference_to.isoformat(),
        "sharedCount": len(rows),
        "medianChangePct": None if not changes else float(median(changes)),
        "segments": rows,
    }


def _nb(value: Optional[float], digits: int = 1) -> str:
    if value is None:
        return "–"
    return f"{value:.{digits}f}".replace(".", ",")


def norwegian_summary(payload: dict[str, Any]) -> str:
    target = payload["targetHr"]
    same = payload["sameSegment"]
    flat = payload["flatSpeed"]
    comparable = payload["comparableSegments"]
    latest_same = _latest_value(same["points"])
    latest_flat = _latest_value(flat["points"])
    parts = [
        f"Fremgang ved {target:.0f} bpm vises for de siste {payload['years']} årene, med glidende snitt for siste 3 måneder."
    ]
    if latest_same:
        parts.append(
            f"Siste segmentjusterte snitt er {_nb(latest_same['rollingMeanKmh'])} km/t "
            f"({latest_same['date']}, {latest_same['activities']} aktiviteter)."
        )
    else:
        parts.append("Det finnes ennå ikke nok gjentatte segmentpasseringer til et glidende snitt.")
    if latest_flat:
        parts.append(
            f"Siste flate snitt er {_nb(latest_flat['rollingMeanKmh'])} km/t "
            f"({latest_flat['date']}, {latest_flat['activities']} aktiviteter)."
        )
    if comparable["sharedCount"]:
        shared_label = "felles segment" if comparable["sharedCount"] == 1 else "felles segmenter"
        parts.append(
            f"Siste 12 måneder og de 12 foregående har {comparable['sharedCount']} {shared_label}. "
            f"Median endring på disse segmentene er {_nb(comparable['medianChangePct'])} %."
        )
    else:
        parts.append("Siste 12 måneder og de 12 foregående har ingen felles segmenter ved denne pulsen.")
    return " ".join(parts)


def build_progress(
    geographic: list[dict[str, Any]],
    steady: list[dict[str, Any]],
    *,
    as_of: date,
    target_hr: float,
    years: int = HISTORY_YEARS,
    tolerance: float = HR_TOLERANCE_BPM,
) -> dict[str, Any]:
    start = history_start(as_of, years)
    matched_geo = [
        row for row in geographic
        if row.get("activityDate")
        and _in_range(str(row["activityDate"]), start, as_of)
        and _usable(row, target_hr, tolerance)
        and _long_enough(row)
    ]
    matched_steady = [
        row for row in steady
        if row.get("activityDate") and _in_range(str(row["activityDate"]), start, as_of) and _usable(row, target_hr, tolerance)
    ]
    segment_points = collapse_segment_points(matched_geo)
    flat_points = collapse_flat_points(matched_steady)
    samples = month_sample_dates(start, as_of)
    same = same_segment_rolling(segment_points, samples)
    flat_series = flat_rolling(flat_points, samples)
    comparable = comparable_segments(segment_points, as_of=as_of)
    year_ago = as_of - timedelta(days=YEAR_DAYS)
    payload = {
        "targetHr": target_hr,
        "hrToleranceBpm": tolerance,
        "years": years,
        "rollingDays": ROLLING_DAYS,
        "minSegmentSeconds": MIN_SEGMENT_SECONDS,
        "asOf": as_of.isoformat(),
        "from": start.isoformat(),
        "method": METHOD,
        "sameSegment": {
            **same,
            "latest": _latest_value(same["points"]),
            "yearAgo": _value_on_or_before(same["points"], year_ago),
        },
        "flatSpeed": {
            "points": flat_series,
            "latest": _latest_value(flat_series),
            "yearAgo": _value_on_or_before(flat_series, year_ago),
            "observationCount": len(flat_points),
        },
        "comparableSegments": comparable,
        "observationCount": len(segment_points),
    }
    payload["summary"] = norwegian_summary(payload)
    return payload


def analyze_progress_at_hr(
    db: Session,
    *,
    target_hr: float = 140.0,
    as_of: Optional[date] = None,
    years: int = HISTORY_YEARS,
) -> dict[str, Any]:
    day = as_of or local_today()
    start = history_start(day, years)
    geographic = load_segment_efforts(db)
    steady = load_steady_observations(db, day, start, day)
    payload = build_progress(geographic, steady, as_of=day, target_hr=target_hr, years=years)
    payload["warmupSeconds"] = DEFAULT_CONFIG.warmup_seconds
    return payload
