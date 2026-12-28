"""Billig dataversjon for coaching- og dashboardsnapshots."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..database.models.activity import Activity
from ..database.models.coaching_v5 import TrainingPlan
from ..database.models.metric_provenance import MetricProvenance
from ..database.models.sleep import HRV, RestingHeartRate, Sleep
from ..database.models.training_load import ActivityLoadEstimate, DailyTrainingLoad
from .payload_hash import payload_hash

ALGORITHM_VERSION = "dashboard-snapshot-1"
MODEL_VERSION = "coaching-standard-1"


def _stamp(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def collect_versions(db: Session) -> Dict[str, str]:
    activity_count, activity_max, activity_duration, activity_distance = db.query(
        func.count(Activity.activity_id),
        func.max(Activity.start_time),
        func.sum(Activity.duration),
        func.sum(Activity.distance),
    ).one()
    load_max = db.query(func.max(DailyTrainingLoad.calculated_at)).scalar()
    estimate_max = db.query(func.max(ActivityLoadEstimate.calculated_at)).scalar()
    provenance_max = db.query(func.max(MetricProvenance.updated_at)).scalar()

    sleep_count, sleep_max, sleep_updated = db.query(
        func.count(Sleep.id),
        func.max(Sleep.sleep_date),
        func.max(Sleep.updated_at),
    ).one()
    hrv_count, hrv_max, hrv_updated = db.query(
        func.count(HRV.id),
        func.max(HRV.measurement_date),
        func.max(HRV.updated_at),
    ).one()
    rhr_count, rhr_max, rhr_updated = db.query(
        func.count(RestingHeartRate.id),
        func.max(RestingHeartRate.measurement_date),
        func.max(RestingHeartRate.updated_at),
    ).one()

    plan = (
        db.query(TrainingPlan.id, TrainingPlan.current_version_id, TrainingPlan.week_start)
        .filter(TrainingPlan.is_active.is_(True))
        .order_by(TrainingPlan.id.desc())
        .first()
    )
    activity_version = (
        f"{int(activity_count or 0)}:{_stamp(activity_max)}:"
        f"{round(float(activity_duration or 0), 3)}:{round(float(activity_distance or 0), 3)}:"
        f"{_stamp(load_max)}:{_stamp(estimate_max)}:{_stamp(provenance_max)}"
    )
    health_version = (
        f"{int(sleep_count or 0)}:{_stamp(sleep_max)}:{_stamp(sleep_updated)}:"
        f"{int(hrv_count or 0)}:{_stamp(hrv_max)}:{_stamp(hrv_updated)}:"
        f"{int(rhr_count or 0)}:{_stamp(rhr_max)}:{_stamp(rhr_updated)}"
    )
    plan_version = "" if plan is None else f"{plan.id}:{plan.current_version_id}:{_stamp(plan.week_start)}"
    goal_version = payload_hash(
        {
            "type": settings.ATHLETE_GOAL_TYPE,
            "event": settings.ATHLETE_GOAL_EVENT,
            "target_date": settings.ATHLETE_GOAL_TARGET_DATE,
            "target_time_sec": settings.ATHLETE_GOAL_TARGET_TIME_SEC,
            "priority": settings.ATHLETE_GOAL_PRIORITY,
        }
    )
    data_version = payload_hash(
        {
            "activity": activity_version,
            "health": health_version,
            "plan": plan_version,
            "goal": goal_version,
            "algorithm": ALGORITHM_VERSION,
            "model": MODEL_VERSION,
        }
    )
    return {
        "data_version": data_version,
        "activity_version": activity_version,
        "health_version": health_version,
        "goal_version": goal_version,
        "plan_version": plan_version,
        "model_version": MODEL_VERSION,
        "algorithm_version": ALGORITHM_VERSION,
        "as_of_date": date.today().isoformat(),
    }
