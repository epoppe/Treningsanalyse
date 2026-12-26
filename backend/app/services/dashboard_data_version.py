"""Billig dataversjon for coaching- og dashboardsnapshots."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database.models.activity import Activity
from ..database.models.coaching_v5 import TrainingPlan
from ..database.models.sleep import HRV, RestingHeartRate, Sleep
from ..database.models.sync_job import SyncJob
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
    activity_count, activity_max = db.query(
        func.count(Activity.activity_id),
        func.max(Activity.start_time),
    ).one()
    sleep_max = db.query(func.max(Sleep.sleep_date)).scalar()
    hrv_max = db.query(func.max(HRV.measurement_date)).scalar()
    rhr_max = db.query(func.max(RestingHeartRate.measurement_date)).scalar()
    sync_max = db.query(func.max(SyncJob.updated_at)).scalar()
    plan = (
        db.query(TrainingPlan.id, TrainingPlan.current_version_id, TrainingPlan.week_start)
        .filter(TrainingPlan.is_active.is_(True))
        .order_by(TrainingPlan.id.desc())
        .first()
    )
    activity_version = f"{int(activity_count or 0)}:{_stamp(activity_max)}"
    health_version = f"{_stamp(sleep_max)}:{_stamp(hrv_max)}:{_stamp(rhr_max)}"
    plan_version = "" if plan is None else f"{plan.id}:{plan.current_version_id}:{_stamp(plan.week_start)}"
    goal_version = "default"
    data_version = payload_hash(
        {
            "activity": activity_version,
            "health": health_version,
            "plan": plan_version,
            "sync": _stamp(sync_max),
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
