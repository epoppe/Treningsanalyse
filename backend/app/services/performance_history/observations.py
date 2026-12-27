"""Bygg analyseobservasjoner fra GPS-segmentpasseringer og stabile løpssegmenter."""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

from sqlalchemy.orm import Session, defer

from ...database.models.activity import Activity
from ...database.models.route import RouteMembership
from ...database.models.segment import Segment, SegmentEffort
from ..activity_time import activity_local_date
from ..segment_hr_trend_service import load_stored_segment_rows
from ..segment_speed_at_hr_service import _segment_usable
from .config import DEFAULT_CONFIG, PerformanceConfig
from .stats import finite, pace_from_speed_kmh


def _speed_kmh(effort: SegmentEffort) -> Optional[float]:
    stored = finite(effort.average_speed_kmh)
    if stored is not None and stored > 0:
        return stored
    distance = finite(effort.actual_distance_m)
    elapsed = finite(effort.elapsed_seconds)
    if distance and elapsed and elapsed > 0:
        return (distance / elapsed) * 3.6
    return None


def load_segment_efforts(db: Session) -> list[dict[str, Any]]:
    rows = (
        db.query(SegmentEffort, Segment, Activity)
        .options(defer(Activity.detailed_metrics))
        .join(Segment, Segment.segment_id == SegmentEffort.segment_id)
        .join(Activity, Activity.activity_id == SegmentEffort.activity_id)
        .filter(SegmentEffort.rejected.is_(False), Segment.is_hidden.is_(False))
        .all()
    )
    memberships = {
        row.activity_id: row.route_id
        for row in db.query(RouteMembership).filter(RouteMembership.excluded.is_(False), RouteMembership.secure.is_(True)).all()
    }
    observations = []
    for effort, segment, activity in rows:
        speed = _speed_kmh(effort)
        day = activity_local_date(activity)
        observations.append({
            "observationId": effort.effort_id,
            "kind": "segment_effort",
            "activityId": effort.activity_id,
            "activityDate": day.isoformat(),
            "routeId": memberships.get(effort.activity_id),
            "segmentId": effort.segment_id,
            "segmentName": segment.custom_name or segment.name,
            "effortId": effort.effort_id,
            "geometryVersion": effort.geometry_version,
            "direction": segment.direction,
            "topography": segment.topography,
            "sourceType": segment.source_type,
            "distanceM": finite(effort.actual_distance_m) or finite(segment.distance_m),
            "segmentDistanceM": finite(segment.distance_m),
            "elapsedSeconds": finite(effort.elapsed_seconds),
            "movingSeconds": finite(effort.moving_seconds),
            "pausedSeconds": finite(effort.paused_seconds),
            "speedKmh": speed,
            "speedMps": None if speed is None else speed / 3.6,
            "paceSecondsPerKm": finite(effort.average_pace) or pace_from_speed_kmh(speed),
            "averageHr": finite(effort.average_hr),
            "medianHr": finite(effort.median_hr),
            "maximumHr": finite(effort.maximum_hr),
            "heartRateCoverage": finite(effort.hr_coverage),
            "averagePower": finite(effort.average_power),
            "averageCadence": finite(effort.average_cadence),
            "elevationGainM": finite(effort.elevation_gain_m) if effort.elevation_gain_m is not None else finite(segment.elevation_gain_m),
            "averageGrade": finite(effort.average_grade) if effort.average_grade is not None else finite(segment.average_grade),
            "temperature": finite(effort.temperature),
            "distanceBeforeM": finite(effort.distance_before_m),
            "durationBeforeS": finite(effort.time_before_s),
            "passageNumber": effort.passage_number,
            "activityType": effort.activity_type,
            "gpsCoverage": finite(effort.gps_coverage),
            "timingQuality": effort.timing_quality,
            "matchQuality": finite(effort.match_score),
            "quality": effort.quality,
            "approved": bool(effort.approved),
            "rankable": bool(effort.rankable),
            "qualityFlags": list(effort.quality_flags or []),
            "valueKind": "observed",
            "sensorSource": None,
        })
    return observations


def load_steady_observations(db: Session, as_of: date, start: date, end: date) -> list[dict[str, Any]]:
    # Eksisterende laster ekskluderer as_of-dagen. Flytt grensen én dag for å inkludere sluttdatoen.
    loaded = load_stored_segment_rows(db, date.fromordinal(as_of.toordinal() + 1), start, end)
    observations = []
    for row in loaded["segments"]:
        activity_id = str(row.activity_id)
        day = loaded["local_day_by_activity"].get(activity_id)
        if day is None or activity_id not in loaded["current_ids"] or not _segment_usable(row):
            continue
        speed_mps = finite(row.mean_speed_mps)
        hr = finite(row.mean_heart_rate)
        observations.append({
            "observationId": f"steady-{activity_id}-{row.segment_index}",
            "kind": "steady_window",
            "activityId": activity_id,
            "activityDate": day.isoformat() if hasattr(day, "isoformat") else str(day),
            "routeId": None,
            "segmentId": None,
            "effortId": None,
            "direction": None,
            "distanceM": finite(getattr(row, "distance_m", None)),
            "elapsedSeconds": finite(row.duration_seconds),
            "speedMps": speed_mps,
            "speedKmh": None if speed_mps is None else speed_mps * 3.6,
            "paceSecondsPerKm": pace_from_speed_kmh(None if speed_mps is None else speed_mps * 3.6),
            "averageHr": hr,
            "heartRateCoverage": _coverage_fraction(getattr(row, "heart_rate_coverage_pct", None)) if hr is not None else None,
            "averageGrade": finite(getattr(row, "mean_grade_pct", None)),
            "temperature": finite(getattr(row, "mean_temperature", None)),
            "durationBeforeS": finite(getattr(row, "start_offset_seconds", None)),
            "quality": "MEDIUM",
            "approved": True,
            "valueKind": "observed",
            "sourceModel": "steady-run-v3",
        })
    return observations


def _coverage_fraction(value: Any) -> Optional[float]:
    number = finite(value)
    if number is None:
        return None
    if number > 1:
        return number / 100.0
    return number


def exclusion_reasons(observation: dict[str, Any], *, needs_hr: bool, config: PerformanceConfig = DEFAULT_CONFIG) -> list[str]:
    reasons = []
    if observation.get("kind") == "segment_effort" and not observation.get("approved"):
        reasons.append("NOT_APPROVED")
    if observation.get("speedKmh") is None:
        reasons.append("MISSING_SPEED")
    if needs_hr:
        if observation.get("averageHr") is None:
            reasons.append("MISSING_HEART_RATE")
        coverage = observation.get("heartRateCoverage")
        if coverage is None or coverage < config.min_hr_coverage:
            reasons.append("LOW_HEART_RATE_COVERAGE")
        gps = observation.get("gpsCoverage")
        if observation.get("kind") == "segment_effort" and (gps is None or gps < config.min_gps_coverage):
            reasons.append("LOW_GPS_COVERAGE")
        before = observation.get("durationBeforeS")
        if before is not None and before < config.warmup_seconds:
            reasons.append("WARMUP")
    elapsed = observation.get("elapsedSeconds")
    paused = observation.get("pausedSeconds")
    if elapsed and paused and paused / elapsed > config.max_pause_share:
        reasons.append("PAUSE")
    if observation.get("quality") == "INSUFFICIENT":
        reasons.append("LOW_QUALITY")
    return reasons
