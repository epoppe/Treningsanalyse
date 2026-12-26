from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, defer, joinedload

from ..database.models import Activity
from ..database.session import get_db
from ..services.activity_time import activity_local_date
from ..services.training_stress_service import (
    Smoothing,
    TrainingStressService,
    _history_threshold,
    activity_load,
)

router = APIRouter(prefix="/training-stress", tags=["Training Stress Score"])
MAX_DAYS = 36600


@router.get("/test")
def test_training_stress():
    return {"message": "Training Stress router fungerer", "status": "ok"}


@router.get("/summary")
def get_training_stress_summary(
    days: int = Query(30, ge=1, le=MAX_DAYS),
    db: Session = Depends(get_db),
    smoothing: Smoothing = "tau-v1",
):
    return TrainingStressService(db, smoothing=smoothing).get_training_load_summary(days)


@router.get("/metrics")
def get_training_stress_metrics(
    start_date: date,
    end_date: date,
    db: Session = Depends(get_db),
    smoothing: Smoothing = "tau-v1",
):
    if not 0 <= (end_date - start_date).days < MAX_DAYS:
        raise HTTPException(422, f"Velg mellom 1 og {MAX_DAYS} kalenderdager")
    return TrainingStressService(db, smoothing=smoothing).calculate_training_load_metrics(start_date, end_date)


def _details(activity: Activity, db: Session) -> dict:
    return {
        "activity_id": activity.activity_id,
        "activity_name": activity.activity_name,
        "activity_type": activity.activity_type.type_key if activity.activity_type else None,
        "date": activity_local_date(activity).isoformat() if activity.start_time else None,
        "duration": activity.duration,
        "distance": activity.distance,
        "training_effect": activity.total_training_effect,
        "anaerobic_training_effect": activity.total_anaerobic_training_effect,
        "average_heart_rate": activity.average_heart_rate,
        "vo2_max": activity.vo2_max,
        **activity_load(activity, _history_threshold(db, activity)),
    }


def _activities(db: Session):
    return db.query(Activity).options(defer(Activity.detailed_metrics), joinedload(Activity.activity_type))


@router.get("/activity/{activity_id}")
def get_activity_tss(activity_id: str, db: Session = Depends(get_db)):
    activity = _activities(db).filter_by(activity_id=activity_id).one_or_none()
    if activity is None:
        raise HTTPException(404, "Aktivitet ikke funnet")
    return _details(activity, db)


@router.get("/recent-activities")
def get_recent_activities_tss(
    limit: int = Query(20, ge=1, le=500),
    db: Session = Depends(get_db),
):
    rows = _activities(db).order_by(Activity.start_time.desc(), Activity.activity_id).limit(limit)
    results = [_details(activity, db) for activity in rows]
    return {"activities": results, "total_count": len(results)}
