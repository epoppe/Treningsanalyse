"""API for GPS-basert rutegjenkjenning."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import settings
from ..database.session import get_db
from ..dependencies import get_data_storage
from ..services.routes.route_index_service import RouteIndexService
from ..storage import DataStorage

router = APIRouter(tags=["routes"])


class RouteNamePatch(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


class RouteMembershipPatch(BaseModel):
    activityId: str
    action: str = Field(..., pattern="^(exclude|include|reject_match)$")


class RouteMergeRequest(BaseModel):
    sourceRouteId: str
    targetRouteId: str


def get_route_index(storage: DataStorage = Depends(get_data_storage)) -> RouteIndexService:
    return RouteIndexService(storage)


@router.get("/activities/{activity_id}/route-matches")
def get_route_matches(
    activity_id: str,
    limit: int = Query(50, ge=1, le=200),
    service: RouteIndexService = Depends(get_route_index),
    db: Session = Depends(get_db),
):
    return service.activity_matches(activity_id, db, limit=limit)


@router.get("/activities/{activity_id}/route-geometry")
def get_route_geometry(
    activity_id: str,
    compare_id: Optional[str] = Query(None),
    service: RouteIndexService = Depends(get_route_index),
    db: Session = Depends(get_db),
):
    return service.geometry(activity_id, db, compare_id)


@router.get("/routes/index/status")
def route_index_status(
    service: RouteIndexService = Depends(get_route_index),
    db: Session = Depends(get_db),
):
    return service.status(db)


@router.post("/routes/index/rebuild")
def rebuild_route_index(
    service: RouteIndexService = Depends(get_route_index),
):
    return service.start_rebuild(settings.DATA_DIR)


@router.get("/routes")
def list_routes(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    service: RouteIndexService = Depends(get_route_index),
    db: Session = Depends(get_db),
):
    return service.list_routes(db, limit=limit, offset=offset)


@router.get("/routes/{route_id}")
def get_route(
    route_id: str,
    service: RouteIndexService = Depends(get_route_index),
    db: Session = Depends(get_db),
):
    payload = service.route_detail(route_id, db)
    if payload.get("status") == "not_found":
        raise HTTPException(status_code=404, detail="Ruten finnes ikke")
    return payload


@router.get("/routes/{route_id}/activities")
def get_route_activities(
    route_id: str,
    service: RouteIndexService = Depends(get_route_index),
    db: Session = Depends(get_db),
):
    payload = service.route_activities(route_id, db)
    if payload.get("status") == "not_found":
        raise HTTPException(status_code=404, detail="Ruten finnes ikke")
    return payload


@router.get("/routes/{route_id}/statistics")
def get_route_statistics(
    route_id: str,
    activity_id: Optional[str] = Query(None),
    include_reverse: bool = Query(False),
    service: RouteIndexService = Depends(get_route_index),
    db: Session = Depends(get_db),
):
    payload = service.route_statistics(route_id, db, activity_id=activity_id, include_reverse=include_reverse)
    if payload.get("status") == "not_found":
        raise HTTPException(status_code=404, detail="Ruten finnes ikke")
    return payload


@router.patch("/routes/{route_id}")
def patch_route(
    route_id: str,
    body: RouteNamePatch,
    service: RouteIndexService = Depends(get_route_index),
    db: Session = Depends(get_db),
):
    payload = service.rename_route(route_id, body.name, db)
    if payload.get("status") == "not_found":
        raise HTTPException(status_code=404, detail="Ruten finnes ikke")
    return payload


@router.post("/routes/{route_id}/membership")
def patch_membership(
    route_id: str,
    body: RouteMembershipPatch,
    service: RouteIndexService = Depends(get_route_index),
    db: Session = Depends(get_db),
):
    return service.set_membership(body.activityId, route_id, body.action, db)


@router.post("/routes/merge")
def merge_routes(
    body: RouteMergeRequest,
    service: RouteIndexService = Depends(get_route_index),
    db: Session = Depends(get_db),
):
    payload = service.merge_routes(body.sourceRouteId, body.targetRouteId, db)
    if payload.get("status") != "ok":
        raise HTTPException(status_code=400, detail="Kunne ikke slå sammen rutene")
    return payload
