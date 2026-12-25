"""API for temperatur- og terrengjustering. GET trener ikke en ny modellversjon."""

from __future__ import annotations

from threading import Thread
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..database.session import SessionLocal, get_db
from ..services.adjustments.adjustment_registry import begin_job, finish_job, job_status, rollback
from ..services.adjustments.adjustment_observation_service import coverage_report
from ..services.adjustments.adjustment_service import (
    activity_adjustment,
    batch_activity_adjustments,
    build_snapshot,
    overview,
    simulate,
    validation,
)

router = APIRouter(tags=["adjustments"])


@router.get("/analysis/adjustments/overview")
def get_overview(db: Session = Depends(get_db)) -> dict:
    return overview(db)


@router.get("/analysis/adjustments/coverage")
def get_coverage(db: Session = Depends(get_db)) -> dict:
    return coverage_report(db, include_fit=True)


@router.get("/analysis/adjustments/temperature")
def get_temperature(db: Session = Depends(get_db)) -> dict:
    payload = overview(db)
    return {
        "model_status": payload["temperature_status"],
        "reference_temperature_c": payload["reference_temperature_c"],
        "warnings": payload["warnings"],
        "coverage": payload["coverage"],
        "profile": payload["temperature_profile"],
        "sensitivity": [],
        "message": payload["temperature_profile"]["message"],
    }


@router.get("/analysis/adjustments/grade")
def get_grade(db: Session = Depends(get_db)) -> dict:
    payload = overview(db)
    return {
        "model_status": payload["grade_status"],
        "reference_grade_pct": payload["reference_grade_pct"],
        "warnings": payload["warnings"],
        "profile": payload["grade_profile"],
        "message": payload["grade_profile"]["message"],
    }


@router.get("/analysis/adjustments/combined")
def get_combined(db: Session = Depends(get_db)) -> dict:
    payload = overview(db)
    return {
        "model_status": payload["combined_status"],
        "reference_temperature_c": payload["reference_temperature_c"],
        "reference_grade_pct": payload["reference_grade_pct"],
        "warnings": payload["warnings"],
    }


@router.get("/analysis/adjustments/validation")
def get_validation(db: Session = Depends(get_db)) -> dict:
    payload = validation(db)
    payload["job"] = job_status()
    return payload


@router.get("/analysis/adjustments/simulate")
def get_simulate(
    speed_kmh: float = Query(...),
    temperature_c: float = Query(...),
    grade_pct: float = Query(0),
    reference_temperature_c: float = Query(10),
    db: Session = Depends(get_db),
) -> dict:
    return simulate(db, speed_kmh, temperature_c, grade_pct, reference_temperature_c)


@router.get("/analysis/adjustments/activities")
def get_activity_adjustment_batch(
    activity_ids: str = Query(..., description="Kommaseparerte aktivitets-ID-er"),
    adjustment_type: str = Query("combined"),
    reference_temperature_c: float = Query(10),
    db: Session = Depends(get_db),
) -> dict:
    ids = [item.strip() for item in activity_ids.split(",") if item.strip()]
    if not ids:
        raise HTTPException(status_code=400, detail="Minst én aktivitets-ID må oppgis.")
    if len(ids) > 25:
        raise HTTPException(status_code=400, detail="Maks 25 aktiviteter kan justeres i samme forespørsel.")
    return batch_activity_adjustments(
        db,
        ids,
        adjustment_type=adjustment_type,
        reference_temperature_c=reference_temperature_c,
    )


@router.get("/activities/{activity_id}/adjustments")
def get_activity_adjustments(
    activity_id: str,
    reference_temperature_c: float = Query(10),
    adjustment_type: str = Query("combined"),
    db: Session = Depends(get_db),
) -> dict:
    payload = activity_adjustment(db, activity_id, reference_temperature_c, adjustment_type=adjustment_type)
    if payload.get("error"):
        raise HTTPException(status_code=404, detail=payload["error"])
    return payload


@router.get("/segments/{segment_id}/adjusted-efforts")
def get_adjusted_efforts(segment_id: str, db: Session = Depends(get_db)) -> dict:
    payload = overview(db)
    return {
        "segment_id": segment_id,
        "model_status": payload["combined_status"],
        "efforts": [],
        "warnings": payload["warnings"] + ["Justerte segmentpasseringer vises bare når modellen er validert."],
        "personal_records_unchanged": True,
    }


def _retrain() -> None:
    db = SessionLocal()
    try:
        snapshot = build_snapshot(db)
        finish_job(snapshot)
    except Exception as exc:  # noqa: BLE001 - jobben skal rapportere feil uten å felle API-et
        finish_job(None, str(exc))
    finally:
        db.close()


@router.post("/analysis/adjustments/retrain")
def post_retrain() -> dict:
    if not begin_job():
        raise HTTPException(status_code=409, detail="En modelljobb kjører allerede.")
    Thread(target=_retrain, daemon=True).start()
    return {"status": "RUNNING"}


@router.post("/analysis/adjustments/rollback")
def post_rollback() -> dict:
    if not rollback():
        raise HTTPException(status_code=409, detail="Ingen tidligere modellversjon er tilgjengelig.")
    return {"status": "RESTORED"}
