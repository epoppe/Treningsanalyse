"""API for personlig rekordarkiv."""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..dependencies import get_data_storage, get_db
from ..services.records import record_query_service as query
from ..services.records.record_definitions import all_definitions
from ..services.records.record_index_service import (
    apply_override,
    ensure_definitions,
    job_status,
    process_activity,
    start_rebuild,
)
from ..storage import DataStorage

router = APIRouter()


class OverrideBody(BaseModel):
    action: str
    comment: Optional[str] = None
    start_type: Optional[str] = None


class ProfileBody(BaseModel):
    birth_date: Optional[date] = None
    favorite_distances: Optional[list[float]] = None


class MilestoneBody(BaseModel):
    milestone_id: str
    distance_m: float
    threshold_seconds: float
    comparison: str = "UNDER"


def _parse_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    return date.fromisoformat(value)


@router.get("/records/overview")
def records_overview(db: Session = Depends(get_db), period: str = "ALL_TIME"):
    return query.overview(db, period=period)


@router.get("/records/definitions")
def records_definitions(db: Session = Depends(get_db)):
    ensure_definitions(db)
    return {"definitions": all_definitions(), "definition_version": "records-def-v1"}


@router.get("/records/distances")
def records_distances(
    db: Session = Depends(get_db),
    period: str = "ALL_TIME",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    quality_status: Optional[str] = None,
):
    return query.distance_table(
        db,
        period=period,
        date_from=_parse_date(date_from),
        date_to=_parse_date(date_to),
        quality_status=quality_status,
    )


@router.get("/records/durations")
def records_durations(
    db: Session = Depends(get_db),
    period: str = "ALL_TIME",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
):
    return query.category_table(db, "duration", period=period, date_from=_parse_date(date_from), date_to=_parse_date(date_to))


@router.get("/records/heart-rate")
def records_heart_rate(
    db: Session = Depends(get_db),
    period: str = "ALL_TIME",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
):
    kwargs = {"period": period, "date_from": _parse_date(date_from), "date_to": _parse_date(date_to)}
    caps = query.category_table(db, "heart_rate_cap", **kwargs)
    low = query.category_table(db, "lowest_hr", **kwargs)
    return {"heart_rate_cap": caps, "lowest_hr": low}


@router.get("/records/durability")
def records_durability(
    db: Session = Depends(get_db),
    period: str = "ALL_TIME",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
):
    kwargs = {"period": period, "date_from": _parse_date(date_from), "date_to": _parse_date(date_to)}
    durability = query.category_table(db, "durability", **kwargs)
    closing = query.category_table(db, "closing", **kwargs)
    return {"durability": durability, "closing": closing}


@router.get("/records/segments")
def records_segments(
    db: Session = Depends(get_db),
    period: str = "ALL_TIME",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
):
    kwargs = {"period": period, "date_from": _parse_date(date_from), "date_to": _parse_date(date_to)}
    return {
        "segments": query.category_table(db, "segment", **kwargs),
        "routes": query.category_table(db, "route", **kwargs),
        "hills": query.category_table(db, "hill", **kwargs),
    }


@router.get("/records/age")
def records_age(db: Session = Depends(get_db)):
    return query.age_records(db)


@router.get("/records/milestones")
def records_milestones(db: Session = Depends(get_db)):
    return query.milestones(db)


@router.post("/records/milestones")
def records_milestone_create(body: MilestoneBody, db: Session = Depends(get_db)):
    ensure_definitions(db)
    from ..database.models.records import RecordMilestone
    from ..services.records.record_index_service import rebuild_history

    if body.comparison not in {"UNDER", "UNDER_OR_EQUAL"}:
        raise HTTPException(status_code=400, detail="invalid_comparison")
    row = db.get(RecordMilestone, body.milestone_id)
    if row is None:
        row = RecordMilestone(
            milestone_id=body.milestone_id,
            distance_m=body.distance_m,
            threshold_seconds=body.threshold_seconds,
            comparison=body.comparison,
            user_defined=True,
        )
        db.add(row)
    else:
        row.distance_m = body.distance_m
        row.threshold_seconds = body.threshold_seconds
        row.comparison = body.comparison
        row.user_defined = True
    db.commit()
    rebuild_history(db, historical=True, definition_ids={f"dist_{body.distance_m:g}"})
    return query.milestones(db)


@router.get("/records/matrix")
def records_matrix(db: Session = Depends(get_db), by: str = "year"):
    return query.matrix(db, by=by)


@router.get("/records/volume")
def records_volume(db: Session = Depends(get_db)):
    return query.volume_records(db)


@router.get("/records/history-list")
def records_history_list(db: Session = Depends(get_db)):
    return query.overview(db)


@router.get("/records/review")
def records_review(db: Session = Depends(get_db)):
    return query.review_queue(db)


@router.get("/records/recent")
def records_recent(db: Session = Depends(get_db), limit: int = Query(5, ge=1, le=20)):
    return query.recent_achievements(db, limit=limit)


@router.get("/records/index/status")
def records_index_status(db: Session = Depends(get_db)):
    return job_status(db)


@router.post("/records/index/rebuild")
def records_index_rebuild(db: Session = Depends(get_db), storage: DataStorage = Depends(get_data_storage)):
    return start_rebuild(db, storage)


@router.post("/records/index/retry-failed")
def records_index_retry_failed(db: Session = Depends(get_db), storage: DataStorage = Depends(get_data_storage)):
    return start_rebuild(db, storage, retry_failed=True)


@router.post("/records/activities/{activity_id}/process")
def records_process_activity(
    activity_id: str,
    db: Session = Depends(get_db),
    storage: DataStorage = Depends(get_data_storage),
):
    return process_activity(db, storage, activity_id, historical=True, force=True)


@router.get("/records/profile")
def records_profile(db: Session = Depends(get_db)):
    profile = query._profile(db)
    return {
        "birth_date": None if profile.birth_date is None else profile.birth_date.isoformat(),
        "birth_date_source": profile.birth_date_source,
        "favorite_distances": profile.favorite_distances,
        "age_grading": query.age_grading_contract(),
    }


@router.patch("/records/profile")
def records_profile_update(body: ProfileBody, db: Session = Depends(get_db)):
    profile = query._profile(db)
    if body.birth_date is not None:
        profile.birth_date = body.birth_date
        profile.birth_date_source = "user_entered"
    if body.favorite_distances is not None:
        profile.favorite_distances = body.favorite_distances
    db.commit()
    query.invalidate_query_cache(db)
    return records_profile(db)


@router.get("/records/{record_id}/history")
def records_history(record_id: str, db: Session = Depends(get_db)):
    return query.history(db, record_id)


@router.get("/records/{record_id}/ranking")
def records_ranking(
    record_id: str,
    db: Session = Depends(get_db),
    limit: int = Query(25, ge=1, le=100),
    ranking_mode: str = "BEST_PER_ACTIVITY",
    period: str = "ALL_TIME",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
):
    return query.ranking(
        db,
        record_id,
        limit=limit,
        mode=ranking_mode,
        period=period,
        date_from=_parse_date(date_from),
        date_to=_parse_date(date_to),
    )


@router.get("/records/candidates/{candidate_id}")
def records_candidate(candidate_id: str, db: Session = Depends(get_db)):
    payload = query.candidate_detail(db, candidate_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="candidate_not_found")
    return payload


@router.patch("/records/candidates/{candidate_id}")
def records_candidate_override(candidate_id: str, body: OverrideBody, db: Session = Depends(get_db)):
    result = apply_override(db, candidate_id, body.action, body.comment, body.start_type)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail="candidate_not_found")
    return result


@router.get("/activities/{activity_id}/achievements")
def activity_achievements(activity_id: str, db: Session = Depends(get_db)):
    return query.activity_achievements(db, activity_id)
