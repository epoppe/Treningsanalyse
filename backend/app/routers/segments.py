"""API for personlig segmentbibliotek."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import settings
from ..database.session import get_db
from ..dependencies import get_data_storage
from ..services.segments.segment_index_service import SegmentIndexService
from ..storage import DataStorage

router = APIRouter(tags=["segments"])


class SegmentCreate(BaseModel):
    activityId: str
    startDistanceM: float = Field(..., ge=0)
    endDistanceM: Optional[float] = Field(None, ge=0)
    distanceM: Optional[float] = Field(None, ge=100)
    name: Optional[str] = Field(None, max_length=160)
    favorite: bool = False
    searchHistory: bool = True


class SegmentPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=160)
    favorite: Optional[bool] = None
    hidden: Optional[bool] = None


class EffortReject(BaseModel):
    note: Optional[str] = None


def get_segment_index(storage: DataStorage = Depends(get_data_storage)) -> SegmentIndexService:
    return SegmentIndexService(storage)


@router.get("/activities/{activity_id}/segments")
def activity_segments(
    activity_id: str,
    service: SegmentIndexService = Depends(get_segment_index),
    db: Session = Depends(get_db),
):
    return service.activity_segments(activity_id, db)


@router.get("/activities/{activity_id}/comparable-segments")
def activity_comparable_segments(
    activity_id: str,
    service: SegmentIndexService = Depends(get_segment_index),
    db: Session = Depends(get_db),
):
    return service.activity_comparable_segments(activity_id, db)


@router.get("/segments/discovery/status")
def discovery_status(
    service: SegmentIndexService = Depends(get_segment_index),
    db: Session = Depends(get_db),
):
    return service.status(db)


@router.post("/segments/discover")
def discover_segments(service: SegmentIndexService = Depends(get_segment_index)):
    return service.start_discovery(settings.DATA_DIR)


@router.get("/segments/validation")
def segment_validation(
    service: SegmentIndexService = Depends(get_segment_index),
    db: Session = Depends(get_db),
):
    return service.validation(db)


@router.get("/segments/compare")
def compare_efforts(
    effortIds: str = Query(..., min_length=1),
    service: SegmentIndexService = Depends(get_segment_index),
    db: Session = Depends(get_db),
):
    ids = [item.strip() for item in effortIds.split(",") if item.strip()]
    try:
        return service.compare_efforts(ids, db)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/segments/preview")
def preview_segment(
    body: SegmentCreate,
    service: SegmentIndexService = Depends(get_segment_index),
    db: Session = Depends(get_db),
):
    try:
        return service.preview_manual(body.activityId, db, body.startDistanceM, body.distanceM, body.endDistanceM)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/segments")
def list_segments(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    favorite: bool = False,
    topography: Optional[str] = None,
    source: Optional[str] = None,
    q: Optional[str] = None,
    minEfforts: Optional[int] = Query(None, ge=0),
    minDistance: Optional[float] = None,
    maxDistance: Optional[float] = None,
    sort: str = Query("recent"),
    service: SegmentIndexService = Depends(get_segment_index),
    db: Session = Depends(get_db),
):
    return service.list_segments(
        db,
        limit=limit,
        offset=offset,
        favorite=favorite,
        topography=topography,
        source=source,
        q=q,
        min_efforts=minEfforts,
        min_distance=minDistance,
        max_distance=maxDistance,
        sort=sort,
    )


@router.post("/segments")
def create_segment(
    body: SegmentCreate,
    service: SegmentIndexService = Depends(get_segment_index),
    db: Session = Depends(get_db),
):
    try:
        return service.create_manual(
            db,
            activity_id=body.activityId,
            start_m=body.startDistanceM,
            distance_m=body.distanceM,
            end_m=body.endDistanceM,
            name=body.name,
            favorite=body.favorite,
            search_history=body.searchHistory,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/segments/{segment_id}")
def segment_detail(
    segment_id: str,
    service: SegmentIndexService = Depends(get_segment_index),
    db: Session = Depends(get_db),
):
    payload = service.segment_detail(segment_id, db)
    if payload is None:
        raise HTTPException(status_code=404, detail="Segmentet finnes ikke")
    return payload


@router.patch("/segments/{segment_id}")
def patch_segment(
    segment_id: str,
    body: SegmentPatch,
    service: SegmentIndexService = Depends(get_segment_index),
    db: Session = Depends(get_db),
):
    payload = service.patch_segment(
        segment_id,
        db,
        name=body.name,
        favorite=body.favorite,
        hidden=body.hidden,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="Segmentet finnes ikke")
    return payload


@router.get("/segments/{segment_id}/efforts")
def segment_efforts(
    segment_id: str,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    service: SegmentIndexService = Depends(get_segment_index),
    db: Session = Depends(get_db),
):
    if service.segment_detail(segment_id, db) is None:
        raise HTTPException(status_code=404, detail="Segmentet finnes ikke")
    return service.segment_efforts(segment_id, db, limit=limit, offset=offset)


@router.get("/segments/{segment_id}/geometry")
def segment_geometry(
    segment_id: str,
    service: SegmentIndexService = Depends(get_segment_index),
    db: Session = Depends(get_db),
):
    payload = service.segment_geometry(segment_id, db)
    if payload is None:
        raise HTTPException(status_code=404, detail="Segmentet finnes ikke")
    return payload


@router.get("/segments/{segment_id}/statistics")
def segment_statistics(
    segment_id: str,
    service: SegmentIndexService = Depends(get_segment_index),
    db: Session = Depends(get_db),
):
    payload = service.segment_detail(segment_id, db)
    if payload is None:
        raise HTTPException(status_code=404, detail="Segmentet finnes ikke")
    return payload["statistics"]


@router.post("/segments/efforts/{effort_id}/reject")
def reject_effort(
    effort_id: str,
    body: EffortReject,
    service: SegmentIndexService = Depends(get_segment_index),
    db: Session = Depends(get_db),
):
    if not service.reject_effort(effort_id, db, body.note):
        raise HTTPException(status_code=404, detail="Passeringen finnes ikke")
    return {"status": "rejected", "effortId": effort_id}
