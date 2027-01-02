"""API for historisk formutvikling."""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..database.session import get_db
from ..services.performance_history.service import PerformanceHistoryService
from ..services.progress_at_hr_service import analyze_progress_at_hr

router = APIRouter(tags=["performance-history"])


def _date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    return date.fromisoformat(value)


def _params(
    preset: str,
    as_of: Optional[str],
    date_from: Optional[str],
    date_to: Optional[str],
    reference_from: Optional[str],
    reference_to: Optional[str],
    route_id: Optional[str],
    segment_id: Optional[str],
    target_hr: Optional[float],
    target_speed: Optional[float],
    target_pace: Optional[str],
    activity_type: Optional[str],
    method: Optional[str],
    direction: Optional[str],
    grouping: Optional[str] = None,
    distance_m: Optional[float] = None,
    window_days: Optional[int] = None,
    offset: int = 0,
    limit: int = 50,
) -> dict:
    return {
        "preset": preset,
        "asOf": _date(as_of),
        "dateFrom": _date(date_from),
        "dateTo": _date(date_to),
        "referenceFrom": _date(reference_from),
        "referenceTo": _date(reference_to),
        "routeId": route_id,
        "segmentId": segment_id,
        "targetHr": target_hr,
        "targetSpeed": target_speed,
        "targetPace": target_pace,
        "activityType": activity_type,
        "method": method,
        "direction": direction,
        "grouping": grouping,
        "distanceM": distance_m,
        "windowDays": window_days,
        "offset": offset,
        "limit": limit,
    }


Common = dict


@router.get("/performance/overview")
def performance_overview(
    preset: str = Query("90"),
    as_of: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    reference_from: Optional[str] = Query(None),
    reference_to: Optional[str] = Query(None),
    route_id: Optional[str] = Query(None),
    segment_id: Optional[str] = Query(None),
    target_hr: Optional[float] = Query(145),
    target_speed: Optional[float] = Query(12),
    activity_type: Optional[str] = Query(None),
    method: Optional[str] = Query("direct"),
    direction: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    return PerformanceHistoryService(db).overview(_params(
        preset, as_of, date_from, date_to, reference_from, reference_to,
        route_id, segment_id, target_hr, target_speed, None, activity_type, method, direction,
    ))


@router.get("/performance/progress-at-hr")
def performance_progress_at_hr(
    target_hr: float = Query(140, ge=100, le=210),
    as_of: Optional[str] = Query(None),
    years: int = Query(10, ge=1, le=15),
    db: Session = Depends(get_db),
):
    return analyze_progress_at_hr(db, target_hr=target_hr, as_of=_date(as_of), years=years)


@router.get("/performance/fixed-hr")
def performance_fixed_hr(
    preset: str = Query("90"),
    as_of: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    reference_from: Optional[str] = Query(None),
    reference_to: Optional[str] = Query(None),
    route_id: Optional[str] = Query(None),
    segment_id: Optional[str] = Query(None),
    target_hr: Optional[float] = Query(145),
    activity_type: Optional[str] = Query(None),
    method: Optional[str] = Query("direct"),
    direction: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    return PerformanceHistoryService(db).fixed_hr(_params(
        preset, as_of, date_from, date_to, reference_from, reference_to,
        route_id, segment_id, target_hr, None, None, activity_type, method, direction,
    ))


@router.get("/performance/fixed-speed")
def performance_fixed_speed(
    preset: str = Query("90"),
    as_of: Optional[str] = Query(None),
    target_speed: Optional[float] = Query(None),
    target_pace: Optional[str] = Query(None),
    method: Optional[str] = Query("direct"),
    segment_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    return PerformanceHistoryService(db).fixed_speed(_params(
        preset, as_of, None, None, None, None, None, segment_id, None, target_speed, target_pace, None, method, None,
    ))


@router.get("/performance/intensity-profile")
def performance_intensity(preset: str = Query("90"), as_of: Optional[str] = Query(None), db: Session = Depends(get_db)):
    return PerformanceHistoryService(db).intensity(_params(preset, as_of, None, None, None, None, None, None, None, None, None, None, None, None))


@router.get("/performance/durability")
def performance_durability(
    preset: str = Query("90"),
    as_of: Optional[str] = Query(None),
    grouping: str = Query("distance"),
    target_hr: float = Query(145),
    target_speed: float = Query(12),
    segment_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    return PerformanceHistoryService(db).durability_view(_params(
        preset, as_of, None, None, None, None, None, segment_id, target_hr, target_speed, None, None, None, None, grouping,
    ))


@router.get("/performance/hills")
def performance_hills(preset: str = Query("90"), as_of: Optional[str] = Query(None), segment_id: Optional[str] = Query(None), db: Session = Depends(get_db)):
    return PerformanceHistoryService(db).hills_view(_params(preset, as_of, None, None, None, None, None, segment_id, None, None, None, None, None, None))


@router.get("/performance/distances")
def performance_distances(
    preset: str = Query("90"),
    as_of: Optional[str] = Query(None),
    distance_m: float = Query(600),
    db: Session = Depends(get_db),
):
    return PerformanceHistoryService(db).distances_view(_params(
        preset, as_of, None, None, None, None, None, None, None, None, None, None, None, None, None, distance_m,
    ))


@router.get("/performance/historical-peaks")
def performance_peaks(
    preset: str = Query("90"),
    as_of: Optional[str] = Query(None),
    target_hr: float = Query(145),
    window_days: int = Query(90),
    db: Session = Depends(get_db),
):
    return PerformanceHistoryService(db).peaks_view(_params(
        preset, as_of, None, None, None, None, None, None, target_hr, None, None, None, None, None, None, None, window_days,
    ))


@router.get("/performance/observations")
def performance_observations(
    preset: str = Query("custom"),
    as_of: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    reference_from: Optional[str] = Query(None),
    reference_to: Optional[str] = Query(None),
    segment_id: Optional[str] = Query(None),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return PerformanceHistoryService(db).observations_view(_params(
        preset, as_of, date_from, date_to, reference_from, reference_to,
        None, segment_id, None, None, None, None, None, None, None, None, None, offset, limit,
    ))


@router.get("/performance/data-quality")
def performance_quality(preset: str = Query("90"), as_of: Optional[str] = Query(None), db: Session = Depends(get_db)):
    return PerformanceHistoryService(db).quality_view(_params(preset, as_of, None, None, None, None, None, None, None, None, None, None, None, None))
