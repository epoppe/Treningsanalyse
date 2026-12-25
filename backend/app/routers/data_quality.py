"""Skrivebeskyttet API for datakvalitet og analysegrunnlag."""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..dependencies import get_data_storage, get_db
from ..services.data_quality.analysis_readiness import build_analysis_readiness
from ..services.data_quality.health_quality import build_health_quality
from ..services.data_quality.quality_report_service import (
    assess_activity_series,
    build_matrix,
    build_overview,
    list_deviations,
    record_audit,
)
from ..storage import DataStorage

router = APIRouter()


def _parse(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    return date.fromisoformat(value)


@router.get("/data-quality/overview")
def data_quality_overview(db: Session = Depends(get_db)):
    return build_overview(db)


@router.get("/data-quality/matrix")
def data_quality_matrix(
    grain: str = Query("year"),
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    activity_type: Optional[str] = None,
    value: str = Query("coverage"),
    db: Session = Depends(get_db),
):
    return build_matrix(
        db,
        grain=grain,
        date_from=_parse(date_from),
        date_to=_parse(date_to),
        activity_type=activity_type,
        value=value,
    )


@router.get("/data-quality/health")
def data_quality_health(db: Session = Depends(get_db)):
    return build_health_quality(db)


@router.get("/data-quality/readiness")
def data_quality_readiness(db: Session = Depends(get_db)):
    return build_analysis_readiness(db)


@router.get("/data-quality/deviations")
def data_quality_deviations(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    severity: Optional[str] = None,
    action: Optional[str] = None,
    db: Session = Depends(get_db),
):
    return list_deviations(db, limit=limit, offset=offset, severity=severity, action=action)


@router.get("/data-quality/activities/{activity_id}")
def data_quality_activity(
    activity_id: str,
    db: Session = Depends(get_db),
    storage: DataStorage = Depends(get_data_storage),
):
    return assess_activity_series(db, storage, activity_id)


@router.get("/data-quality/records")
def data_quality_records(db: Session = Depends(get_db)):
    return record_audit(db)
