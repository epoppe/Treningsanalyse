"""Historisk sammenligning av puls ved standardiserte løpshastigheter.

Leser bare lagrede stabile løpssegmenter. Ingen FIT-lesing, ingen ny
segmentberegning og ingen databaseskriving.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from statistics import median
from typing import Any, Optional

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from ..database.models.activity import Activity, ActivityType
from ..database.models.steady_running_segment import SteadyRunningSegmentRecord, SteadyRunningSegmentState
from ..utils.activity_filters import RUNNING_TYPE_KEYS
from .activity_time import local_date_from_utc
from .comparable_session_service import format_pace_min_per_km, speed_kmh
from .steady_running_segment_service import ALGORITHM_VERSION
from .steady_running_segment_store import STATUS_CALCULATED, STATUS_STALE, parameter_hash
from .temperature_quality import assess_temperature, compare_temperature_periods, finite_temperature, summarize_temperature

ALLOWED_WINDOW_DAYS = (28, 42, 90, 180)
DEFAULT_WINDOW_DAYS = 42
TARGET_SPEEDS_KMH = (9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0)
SPEED_TOLERANCE_KMH = 0.2
MAX_ABS_GRADE_PCT = 1.0
MIN_HEART_RATE_COVERAGE_PCT = 90.0
MIN_SPEED_COVERAGE_PCT = 95.0
MIN_HEART_RATE_BPM = 40.0
MAX_HEART_RATE_BPM = 230.0
QUALITY_LOW_MIN = 3
QUALITY_MODERATE_MIN = 5
QUALITY_GOOD_MIN = 8
HIGH_HR_MAD_BPM = 6.0
SYSTEMATIC_SPEED_DIFF_KMH = 0.2
SYSTEMATIC_GRADE_DIFF_PCT = 0.5
METHOD = (
    "For hver standardiserte fart aggregeres først medianpuls per aktivitet, "
    "deretter median av aktivitetsverdiene i hver periode. Hver aktivitet teller én gang "
    "per hastighetsintervall. Endringen er medianpuls i siste periode minus medianpuls "
    "i foregående periode. Negativ verdi betyr lavere observert puls nå."
)
LIMITATIONS = (
    "Kvalitetsgrensene er operative heuristikker, ikke kalibrerte sannsynligheter. "
    "Temperatur, vind, dagsform, treningsbelastning og andre forhold kan påvirke pulsen. "
    "Analysen er ikke en direkte måling av løpsøkonomi eller VO2max, og den gir ingen treningsanbefaling."
)


def _kmh_to_mps(speed_kmh_value: float) -> float:
    return float(speed_kmh_value) / 3.6


def _mad(values: list[float]) -> Optional[float]:
    if not values:
        return None
    center = median(values)
    return float(median([abs(value - center) for value in values]))


def _period_bounds(day: date, window_days: int) -> dict[str, date]:
    recent_end = day - timedelta(days=1)
    recent_start = day - timedelta(days=window_days)
    previous_end = recent_start - timedelta(days=1)
    previous_start = recent_start - timedelta(days=window_days)
    return {
        "recent_start": recent_start,
        "recent_end": recent_end,
        "previous_start": previous_start,
        "previous_end": previous_end,
    }


def _window_filter(day: date, start: date, end: date):
    utc_start = datetime.combine(start - timedelta(days=1), time.min)
    utc_end = datetime.combine(day + timedelta(days=1), time.min)
    return or_(
        and_(
            Activity.local_start_date.isnot(None),
            Activity.local_start_date >= start,
            Activity.local_start_date <= end,
        ),
        and_(
            Activity.local_start_date.is_(None),
            Activity.start_time >= utc_start,
            Activity.start_time < utc_end,
        ),
    )


def _quality_from_count(count: int) -> str:
    if count < QUALITY_LOW_MIN:
        return "INSUFFICIENT_DATA"
    if count < QUALITY_MODERATE_MIN:
        return "LOW"
    if count < QUALITY_GOOD_MIN:
        return "MODERATE"
    return "GOOD"


def _downgrade(quality: str) -> str:
    order = ["GOOD", "MODERATE", "LOW", "INSUFFICIENT_DATA"]
    index = order.index(quality)
    return order[min(index + 1, len(order) - 1)]


def _speed_bucket(speed_mps: float) -> Optional[float]:
    actual = speed_kmh(speed_mps)
    for target in TARGET_SPEEDS_KMH:
        if abs(actual - target) <= SPEED_TOLERANCE_KMH + 1e-9:
            return target
    return None


def _segment_ok(row: Any) -> bool:
    if row.grade_unknown:
        return False
    if row.mean_speed_mps is None or row.mean_heart_rate is None or row.mean_grade_pct is None:
        return False
    if not (MIN_HEART_RATE_BPM <= float(row.mean_heart_rate) <= MAX_HEART_RATE_BPM):
        return False
    if float(row.mean_speed_mps) <= 0:
        return False
    if abs(float(row.mean_grade_pct)) > MAX_ABS_GRADE_PCT:
        return False
    if row.heart_rate_coverage_pct is None or float(row.heart_rate_coverage_pct) < MIN_HEART_RATE_COVERAGE_PCT:
        return False
    if row.speed_coverage_pct is None or float(row.speed_coverage_pct) < MIN_SPEED_COVERAGE_PCT:
        return False
    return True


def _empty_speed(target: float) -> dict[str, Any]:
    return {
        "target_speed_kmh": target,
        "pace_min_per_km": format_pace_min_per_km(_kmh_to_mps(target)),
        "previous_median_hr": None,
        "recent_median_hr": None,
        "delta_hr_bpm": None,
        "previous_hr_mad": None,
        "recent_hr_mad": None,
        "previous_activity_count": 0,
        "recent_activity_count": 0,
        "previous_segment_count": 0,
        "recent_segment_count": 0,
        "previous_duration_seconds": 0.0,
        "recent_duration_seconds": 0.0,
        "previous_actual_speed_kmh": None,
        "recent_actual_speed_kmh": None,
        "previous_median_grade_pct": None,
        "recent_median_grade_pct": None,
        "previous_temperature_activity_count": 0,
        "recent_temperature_activity_count": 0,
        "previous_temperature_coverage_pct": None,
        "recent_temperature_coverage_pct": None,
        "previous_median_temperature_c": None,
        "recent_median_temperature_c": None,
        "previous_temperature_mad_c": None,
        "recent_temperature_mad_c": None,
        "previous_temperature_source_counts": {},
        "recent_temperature_source_counts": {},
        "previous_temperature_quality": "MISSING",
        "recent_temperature_quality": "MISSING",
        "previous_temperature_quality_reasons": [],
        "recent_temperature_quality_reasons": [],
        "temperature_delta_c": None,
        "quality": "INSUFFICIENT_DATA",
        "quality_reasons": ["NO_SEGMENTS_AT_SPEED"],
        "comparable": False,
        "status": "NO_SEGMENTS_AT_SPEED",
        "interpretation": None,
    }


def _interpretation(target: float, delta: Optional[float], quality: str, comparable: bool) -> Optional[str]:
    if delta is None or not comparable or quality not in {"MODERATE", "GOOD"}:
        return None
    speed = f"{target:.0f}"
    rounded = abs(round(delta))
    if abs(delta) < 2:
        return (
            f"Ved omtrent {speed} km/t er medianpulsen omtrent uendret mot foregående periode. "
            "Temperatur, vind, dagsform og treningsbelastning kan også påvirke pulsen."
        )
    direction = "lavere" if delta < 0 else "høyere"
    suffix = (
        "Dette er forenlig med forbedret aerob effektivitet."
        if delta < 0
        else "Dette alene dokumenterer ikke redusert aerob effektivitet."
    )
    return (
        f"Ved omtrent {speed} km/t er medianpulsen {rounded} slag {direction} enn i foregående periode. "
        f"{suffix} Temperatur, vind, dagsform og treningsbelastning kan også påvirke pulsen."
    )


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
    return {
        "hr": float(median([float(item.mean_heart_rate) for item in rows])),
        "speed_kmh": float(median([speed_kmh(float(item.mean_speed_mps)) for item in rows])),
        "grade": float(median([float(item.mean_grade_pct) for item in rows])),
        "duration": float(sum(float(item.duration_seconds or 0.0) for item in rows)),
        "segments": len(rows),
        "temperature": assessment["temperature_c"],
        "temperature_source": assessment["temperature_source"],
        "temperature_flags": assessment["temperature_flags"],
        "fit_temperature_c": assessment["fit_temperature_c"],
        "activity_temperature_c": assessment["activity_temperature_c"],
        "source_difference_c": assessment["source_difference_c"],
    }


def load_stored_segment_rows(db: Session, day: date, start: date, end: date) -> dict[str, Any]:
    """Les lagrede segmenter på segmentnivå før aggregering per aktivitet."""
    current_hash = parameter_hash()
    any_state = db.query(SteadyRunningSegmentState.activity_id).limit(1).first() is not None
    window_filter = _window_filter(day, start, end)

    activity_rows = (
        db.query(
            Activity.activity_id,
            Activity.start_time,
            Activity.local_start_date,
            Activity.temperature,
            Activity.weather_condition,
            Activity.weather_source,
            SteadyRunningSegmentState.status,
            SteadyRunningSegmentState.algorithm_version,
            SteadyRunningSegmentState.parameter_hash,
        )
        .join(ActivityType, Activity.activity_type_id == ActivityType.id)
        .outerjoin(SteadyRunningSegmentState, SteadyRunningSegmentState.activity_id == Activity.activity_id)
        .filter(ActivityType.type_key.in_(tuple(RUNNING_TYPE_KEYS)))
        .filter(Activity.start_time.isnot(None))
        .filter(window_filter)
        .all()
    )

    relevant = []
    current_ids = set()
    stale_ids = set()
    missing_ids = set()
    local_day_by_activity: dict[str, date] = {}
    activity_temperature_by_id: dict[str, Any] = {}
    weather_condition_by_id: dict[str, Optional[str]] = {}
    weather_source_by_id: dict[str, Optional[str]] = {}
    for row in activity_rows:
        local_day = row.local_start_date or local_date_from_utc(row.start_time)
        if local_day >= day or local_day < start or local_day > end:
            continue
        relevant.append(row)
        activity_id = str(row.activity_id)
        local_day_by_activity[activity_id] = local_day
        activity_temperature_by_id[activity_id] = row.temperature
        weather_condition_by_id[activity_id] = row.weather_condition
        weather_source_by_id[activity_id] = row.weather_source
        current = (
            row.status == STATUS_CALCULATED
            and row.algorithm_version == ALGORITHM_VERSION
            and row.parameter_hash == current_hash
        )
        stale = row.status == STATUS_STALE or (
            row.status is not None
            and (
                row.algorithm_version != ALGORITHM_VERSION
                or row.parameter_hash != current_hash
            )
        )
        if stale:
            stale_ids.add(activity_id)
        elif row.status is None or row.status != STATUS_CALCULATED:
            missing_ids.add(activity_id)
        if current:
            current_ids.add(activity_id)

    segment_rows = []
    if current_ids:
        segment_rows = (
            db.query(
                SteadyRunningSegmentRecord.activity_id,
                SteadyRunningSegmentRecord.segment_index,
                SteadyRunningSegmentRecord.start_offset_seconds,
                SteadyRunningSegmentRecord.end_offset_seconds,
                SteadyRunningSegmentRecord.mean_speed_mps,
                SteadyRunningSegmentRecord.mean_heart_rate,
                SteadyRunningSegmentRecord.mean_grade_pct,
                SteadyRunningSegmentRecord.median_grade_pct,
                SteadyRunningSegmentRecord.grade_variability,
                SteadyRunningSegmentRecord.elevation_gain_m,
                SteadyRunningSegmentRecord.elevation_loss_m,
                SteadyRunningSegmentRecord.distance_m,
                SteadyRunningSegmentRecord.duration_seconds,
                SteadyRunningSegmentRecord.heart_rate_coverage_pct,
                SteadyRunningSegmentRecord.speed_coverage_pct,
                SteadyRunningSegmentRecord.grade_unknown,
                SteadyRunningSegmentRecord.mean_temperature,
                SteadyRunningSegmentRecord.heart_rate_drift_bpm,
            )
            .join(
                SteadyRunningSegmentState,
                SteadyRunningSegmentState.activity_id == SteadyRunningSegmentRecord.activity_id,
            )
            .join(Activity, Activity.activity_id == SteadyRunningSegmentRecord.activity_id)
            .join(ActivityType, Activity.activity_type_id == ActivityType.id)
            .filter(ActivityType.type_key.in_(tuple(RUNNING_TYPE_KEYS)))
            .filter(window_filter)
            .filter(SteadyRunningSegmentState.status == STATUS_CALCULATED)
            .filter(SteadyRunningSegmentState.algorithm_version == ALGORITHM_VERSION)
            .filter(SteadyRunningSegmentState.parameter_hash == current_hash)
            .filter(SteadyRunningSegmentRecord.algorithm_version == ALGORITHM_VERSION)
            .all()
        )

    segments = []
    for row in segment_rows:
        activity_id = str(row.activity_id)
        if activity_id not in local_day_by_activity or activity_id not in current_ids:
            continue
        segments.append(row)

    return {
        "any_state": any_state,
        "current_hash": current_hash,
        "relevant_count": len(relevant),
        "stale_ids": stale_ids,
        "missing_ids": missing_ids,
        "local_day_by_activity": local_day_by_activity,
        "activity_temperature_by_id": activity_temperature_by_id,
        "weather_condition_by_id": weather_condition_by_id,
        "weather_source_by_id": weather_source_by_id,
        "current_ids": current_ids,
        "segments": segments,
    }


def load_segment_observations(db: Session, day: date, start: date, end: date) -> dict[str, Any]:
    """Les relevante aktiviteter og segmenter én gang for et lukket datovindu."""
    loaded = load_stored_segment_rows(db, day, start, end)
    local_day_by_activity = loaded["local_day_by_activity"]
    activity_temperature_by_id = loaded["activity_temperature_by_id"]
    weather_condition_by_id = loaded["weather_condition_by_id"]
    weather_source_by_id = loaded["weather_source_by_id"]
    current_ids = loaded["current_ids"]

    grouped: dict[tuple[str, float], list[Any]] = defaultdict(list)
    activities_with_usable_segments = set()
    for row in loaded["segments"]:
        activity_id = str(row.activity_id)
        if activity_id not in local_day_by_activity or activity_id not in current_ids:
            continue
        if not _segment_ok(row):
            continue
        target = _speed_bucket(float(row.mean_speed_mps))
        if target is None:
            continue
        grouped[(activity_id, target)].append(row)
        activities_with_usable_segments.add(activity_id)

    observations = []
    for (activity_id, target), rows in grouped.items():
        observation = _activity_observation(
            rows,
            activity_temperature=activity_temperature_by_id.get(activity_id),
            weather_condition=weather_condition_by_id.get(activity_id),
            weather_source=weather_source_by_id.get(activity_id),
        )
        observation["activity_id"] = activity_id
        observation["target_speed_kmh"] = target
        observation["local_day"] = local_day_by_activity[activity_id]
        observations.append(observation)

    return {
        "any_state": loaded["any_state"],
        "current_hash": loaded["current_hash"],
        "relevant_count": loaded["relevant_count"],
        "stale_ids": loaded["stale_ids"],
        "missing_ids": loaded["missing_ids"],
        "usable_ids": activities_with_usable_segments,
        "observations": observations,
    }


def segment_hr_trend(db: Session, day: date, window_days: int = DEFAULT_WINDOW_DAYS) -> dict[str, Any]:
    if window_days not in ALLOWED_WINDOW_DAYS:
        raise ValueError("window_days må være 28, 42, 90 eller 180")

    bounds = _period_bounds(day, window_days)
    loaded = load_segment_observations(db, day, bounds["previous_start"], bounds["recent_end"])
    current_hash = loaded["current_hash"]
    any_state = loaded["any_state"]
    stale_ids = loaded["stale_ids"]
    missing_ids = loaded["missing_ids"]
    activities_with_usable_segments = loaded["usable_ids"]

    speeds = []
    for target in TARGET_SPEEDS_KMH:
        period_obs: dict[str, list[dict[str, Any]]] = {"previous": [], "recent": []}
        for observation in loaded["observations"]:
            if observation["target_speed_kmh"] != target:
                continue
            local_day = observation["local_day"]
            if bounds["previous_start"] <= local_day <= bounds["previous_end"]:
                period_obs["previous"].append(observation)
            elif bounds["recent_start"] <= local_day <= bounds["recent_end"]:
                period_obs["recent"].append(observation)
        speeds.append(_summarize_speed(target, period_obs["previous"], period_obs["recent"]))

    if not any_state:
        status = "NO_HISTORICAL_SEGMENTS"
    elif stale_ids and not activities_with_usable_segments:
        status = "STALE_SEGMENT_RESULTS"
    elif not activities_with_usable_segments:
        status = "NO_SEGMENTS_AT_SPEED"
    elif all(item["quality"] == "INSUFFICIENT_DATA" for item in speeds):
        status = "INSUFFICIENT_DATA"
    else:
        status = "VALID"

    return {
        "reference_day": day.isoformat(),
        "window_days": window_days,
        "recent_period": {
            "start": bounds["recent_start"].isoformat(),
            "end": bounds["recent_end"].isoformat(),
        },
        "previous_period": {
            "start": bounds["previous_start"].isoformat(),
            "end": bounds["previous_end"].isoformat(),
        },
        "algorithm_version": ALGORITHM_VERSION,
        "parameter_hash": current_hash,
        "relevant_activity_count": loaded["relevant_count"],
        "activities_with_usable_segments": len(activities_with_usable_segments),
        "activities_with_stale_results": len(stale_ids),
        "activities_without_calculated_segments": len(missing_ids),
        "status": status,
        "speeds": speeds,
        "method": METHOD,
        "limitations": LIMITATIONS,
    }


def _summarize_speed(target: float, previous: list[dict], recent: list[dict]) -> dict[str, Any]:
    result = _empty_speed(target)
    result["previous_activity_count"] = len(previous)
    result["recent_activity_count"] = len(recent)
    result["previous_segment_count"] = sum(item["segments"] for item in previous)
    result["recent_segment_count"] = sum(item["segments"] for item in recent)
    result["previous_duration_seconds"] = sum(item["duration"] for item in previous)
    result["recent_duration_seconds"] = sum(item["duration"] for item in recent)
    if not previous and not recent:
        return result
    result["quality_reasons"] = []

    def fill(prefix: str, rows: list[dict]) -> None:
        if not rows:
            return
        result[f"{prefix}_median_hr"] = float(median([item["hr"] for item in rows]))
        result[f"{prefix}_hr_mad"] = _mad([item["hr"] for item in rows])
        result[f"{prefix}_actual_speed_kmh"] = float(median([item["speed_kmh"] for item in rows]))
        result[f"{prefix}_median_grade_pct"] = float(median([item["grade"] for item in rows]))
        temperature = summarize_temperature(rows)
        result[f"{prefix}_temperature_activity_count"] = temperature["temperature_activity_count"]
        result[f"{prefix}_temperature_coverage_pct"] = temperature["temperature_coverage_pct"]
        result[f"{prefix}_median_temperature_c"] = temperature["median_temperature_c"]
        result[f"{prefix}_temperature_mad_c"] = temperature["temperature_mad_c"]
        result[f"{prefix}_temperature_source_counts"] = temperature["temperature_source_counts"]
        result[f"{prefix}_temperature_quality"] = temperature["temperature_quality"]
        result[f"{prefix}_temperature_quality_reasons"] = temperature["temperature_quality_reasons"]

    fill("previous", previous)
    fill("recent", recent)
    previous_temperature = summarize_temperature(previous) if previous else summarize_temperature([])
    recent_temperature = summarize_temperature(recent) if recent else summarize_temperature([])

    weak = min(len(previous), len(recent))
    quality = _quality_from_count(weak)
    reasons: list[str] = []
    if weak < QUALITY_LOW_MIN:
        reasons.append("INSUFFICIENT_DATA")
    comparable = bool(previous and recent)
    downgrade = False
    if previous and recent:
        speed_gap = abs(result["recent_actual_speed_kmh"] - result["previous_actual_speed_kmh"])
        if speed_gap > SYSTEMATIC_SPEED_DIFF_KMH:
            comparable = False
            reasons.append("SYSTEMATIC_SPEED_DIFFERENCE")
        grade_gap = abs(result["recent_median_grade_pct"] - result["previous_median_grade_pct"])
        if grade_gap > SYSTEMATIC_GRADE_DIFF_PCT:
            reasons.append("SYSTEMATIC_GRADE_DIFFERENCE")
            downgrade = True
        if (result["previous_hr_mad"] or 0) >= HIGH_HR_MAD_BPM or (result["recent_hr_mad"] or 0) >= HIGH_HR_MAD_BPM:
            reasons.append("HIGH_HR_SPREAD")
            downgrade = True
        temperature_comparison = compare_temperature_periods(previous_temperature, recent_temperature)
        result["temperature_delta_c"] = temperature_comparison["temperature_delta_c"]
        for reason in temperature_comparison["reasons"]:
            if reason not in reasons:
                reasons.append(reason)
        if temperature_comparison["downgrade"]:
            downgrade = True
        if downgrade and quality != "INSUFFICIENT_DATA":
            quality = _downgrade(quality)

    delta = None
    if (
        comparable
        and quality != "INSUFFICIENT_DATA"
        and result["previous_median_hr"] is not None
        and result["recent_median_hr"] is not None
    ):
        delta = result["recent_median_hr"] - result["previous_median_hr"]

    if weak < QUALITY_LOW_MIN:
        status = "INSUFFICIENT_DATA"
    elif not comparable:
        status = "NOT_COMPARABLE"
    else:
        status = "VALID"

    result.update(
        {
            "delta_hr_bpm": delta,
            "quality": quality,
            "quality_reasons": reasons,
            "comparable": comparable and delta is not None,
            "status": status,
            "interpretation": _interpretation(target, delta, quality, comparable),
        }
    )
    return result
