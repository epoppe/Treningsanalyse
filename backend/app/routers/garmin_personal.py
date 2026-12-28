"""Lokal lesing, eksplisitt sammenligning og avgrenset kontekstimport for Personal API."""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import settings
from ..dependencies import get_db
from ..services.garmin_personal_auth import GarminPersonalAuth, resolve_personal_api_key
from ..services.garmin_personal_client import GarminPersonalClient
from ..services.garmin_personal_compare import build_comparison_report
from ..services.garmin_personal_errors import GarminPersonalError, GarminPersonalNotConfiguredError
from ..services.garmin_personal_import import import_context, read_checkpoint, request_stop
from ..services.garmin_personal_store import read_sleep_extra, read_weights, read_workouts, read_zones
from ..database.models.lactate_threshold_history import LactateThresholdHistory
from ..services.garmin_provider import provider_diagnostics

router = APIRouter()


class CompareRequest(BaseModel):
    training_date: date
    rest_date: date
    overnight_date: date
    older_date: Optional[date] = None
    activity_id: Optional[str] = None


class ImportRequest(BaseModel):
    start_date: date
    end_date: date
    activity_ids: list[str] = Field(default_factory=list)
    resume: bool = False


def _client() -> GarminPersonalClient:
    resolve_personal_api_key()
    return GarminPersonalClient(GarminPersonalAuth())


@router.get("/garmin/personal/status")
def personal_status():
    return {
        "configured": settings.personal_api_key_configured(),
        "default_provider": "garminconnect",
        "production_provider": "garminconnect",
        "live_verified": False,
        "provider": provider_diagnostics(),
    }


@router.get("/garmin/personal/zones")
def personal_zones(db: Session = Depends(get_db)):
    latest = (
        db.query(LactateThresholdHistory)
        .order_by(LactateThresholdHistory.observed_at.desc())
        .first()
    )
    return {
        "source": "local",
        "zones": read_zones(db),
        "overwrites_app_zones": False,
        "applies_to_historical_activities": False,
        "app_reference": {
            "model": "lactate_threshold",
            "lactate_threshold_heart_rate": None if latest is None else latest.lactate_threshold_heart_rate,
            "observed_at": None if latest is None or latest.observed_at is None else latest.observed_at.isoformat(),
            "source": None if latest is None else latest.source,
            "note": (
                "Appen bruker historisk terskelpuls. Garmin-soner er et gjeldende øyeblikksbilde "
                "og brukes ikke som fasit for gamle økter."
            ),
        },
    }


@router.get("/garmin/personal/weight")
def personal_weight(
    start_date: date = Query(...),
    end_date: date = Query(...),
    db: Session = Depends(get_db),
):
    if start_date > end_date:
        raise HTTPException(status_code=422, detail="Startdato etter sluttdato")
    return {
        "source": "local",
        "measurements": read_weights(db, start_date, end_date),
        "used_by_performance_calculations": False,
    }


@router.get("/garmin/personal/workouts/{activity_id}")
def personal_workouts(activity_id: str, db: Session = Depends(get_db)):
    return read_workouts(db, activity_id)


@router.get("/garmin/personal/sleep-extras/{calendar_date}")
def personal_sleep_extras(calendar_date: date, db: Session = Depends(get_db)):
    payload = read_sleep_extra(db, calendar_date)
    if payload is None:
        return {"calendar_date": calendar_date.isoformat(), "status": "not_synced", "source": "local"}
    return payload


@router.post("/garmin/personal/compare")
def personal_compare(body: CompareRequest, db: Session = Depends(get_db)):
    client = None
    if settings.personal_api_key_configured():
        try:
            client = _client()
        except GarminPersonalNotConfiguredError:
            client = None
    report = build_comparison_report(
        db,
        client,
        training_date=body.training_date,
        rest_date=body.rest_date,
        overnight_date=body.overnight_date,
        older_date=body.older_date,
        activity_id=body.activity_id,
    )
    db.rollback()
    return report


@router.post("/garmin/personal/import-context")
def personal_import(body: ImportRequest, db: Session = Depends(get_db)):
    try:
        client = _client()
        return import_context(
            db,
            client,
            start=body.start_date,
            end=body.end_date,
            activity_ids=body.activity_ids,
            resume=body.resume,
        )
    except GarminPersonalNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GarminPersonalError as exc:
        db.rollback()
        raise HTTPException(status_code=502, detail={"category": exc.category, "message": str(exc)}) from exc


@router.post("/garmin/personal/import-context/stop")
def personal_import_stop():
    return request_stop()


@router.get("/garmin/personal/import-context/checkpoint")
def personal_import_checkpoint():
    payload = read_checkpoint()
    return {
        "status": payload.get("status"),
        "completed_dates": payload.get("completed_dates") or [],
        "completed_activities": payload.get("completed_activities") or [],
        "error_count": len(payload.get("errors") or []),
    }
