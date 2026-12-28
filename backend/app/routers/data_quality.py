"""Skrivebeskyttet API for datakvalitet og analysegrunnlag."""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing import List, Optional as OptionalType

from ..database.session import SessionLocal
from ..dependencies import get_data_storage, get_db, get_garmin_client
from ..services.analysis_basis import AnalysisBasisError, build_analysis_basis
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


@router.get("/data-quality/analysis-basis")
def data_quality_analysis_basis(
    analysis: str = Query(...),
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    date: Optional[str] = None,
    db: Session = Depends(get_db),
):
    try:
        return build_analysis_basis(db, analysis, start_date=start_date, end_date=end_date, day=date)
    except AnalysisBasisError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Ugyldig dato.") from exc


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


class RepairRequest(BaseModel):
    start_date: OptionalType[str] = None
    end_date: OptionalType[str] = None
    activity_ids: OptionalType[List[str]] = None
    metric_ids: OptionalType[List[str]] = None
    missing_only: bool = True
    include_invalid: bool = True
    include_outdated: bool = True
    local_only: bool = False
    allow_garmin: bool = True
    recalculate: bool = True
    max_garmin_calls: OptionalType[int] = 40
    max_runtime_seconds: OptionalType[int] = 600
    dry_run: bool = False
    mode: str = "automatic"
    preview_fingerprint: OptionalType[str] = None


def _repair_service(db: Session, garmin_client=None, storage=None):
    from ..services.data_repair.repair_service import DataRepairService

    return DataRepairService(db, garmin_client=garmin_client, storage=storage)


@router.get("/data-quality/repair/summary")
def repair_summary(
    db: Session = Depends(get_db),
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
):
    return _repair_service(db).summary({"start_date": start_date, "end_date": end_date})


@router.post("/data-quality/repair/preview")
def repair_preview(payload: RepairRequest, db: Session = Depends(get_db)):
    return _repair_service(db).preview(payload.model_dump())


async def _run_repair_job(job_id: str, garmin_client, storage, resume: bool = False):
    db = SessionLocal()
    try:
        service = _repair_service(db, garmin_client=garmin_client, storage=storage)
        await service.execute_job(job_id, resume=resume)
    except Exception as exc:
        from ..services.data_repair.repair_repository import update_job

        update_job(db, job_id, status="failed", outcome="FAILED", error=type(exc).__name__)
    finally:
        db.close()


@router.post("/data-quality/repair/start")
async def repair_start(
    payload: RepairRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    storage=Depends(get_data_storage),
    garmin_client=Depends(get_garmin_client),
):
    if payload.dry_run:
        return _repair_service(db).preview(payload.model_dump())
    started = _repair_service(db).start(payload.model_dump())
    if started.get("basis_changed"):
        raise HTTPException(status_code=409, detail=started["message"])
    if started.get("blocked"):
        raise HTTPException(status_code=409, detail=started["message"])
    if not started.get("reused"):
        background_tasks.add_task(_run_repair_job, started["job_id"], garmin_client, storage, False)
    return started


@router.get("/data-quality/repair/status/{job_id}")
def repair_status(job_id: str, db: Session = Depends(get_db)):
    try:
        return _repair_service(db).get_status(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Fant ikke reparasjonsjobben.") from exc


@router.post("/data-quality/repair/cancel/{job_id}")
def repair_cancel(job_id: str, db: Session = Depends(get_db)):
    return _repair_service(db).cancel(job_id)


@router.post("/data-quality/repair/resume/{job_id}")
async def repair_resume(
    job_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    storage=Depends(get_data_storage),
    garmin_client=Depends(get_garmin_client),
):
    try:
        _repair_service(db).get_status(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Fant ikke reparasjonsjobben.") from exc
    from ..services.data_repair.repair_repository import update_job

    update_job(db, job_id, status="queued", outcome=None)
    background_tasks.add_task(_run_repair_job, job_id, garmin_client, storage, True)
    return {"job_id": job_id, "status": "queued"}


@router.get("/data-quality/repair/history")
def repair_history(db: Session = Depends(get_db)):
    return {"items": _repair_service(db).get_history()}


@router.get("/data-quality/repair/results/{job_id}")
def repair_results(job_id: str, db: Session = Depends(get_db)):
    try:
        status = _repair_service(db).get_status(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Fant ikke reparasjonsjobben.") from exc
    return status.get("result") or {"job_id": job_id, "status": status.get("status")}
