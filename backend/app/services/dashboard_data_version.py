"""Billig dataversjon for coaching- og dashboardsnapshots."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..database.models.activity import Activity
from ..database.models.body_battery import BodyBattery
from ..database.models.coaching_v5 import AthleteFeedback, DailyCheck, TrainingPlan
from ..database.models.metric_provenance import MetricProvenance
from ..database.models.session_type_review import SessionTypeReview
from ..database.models.sleep import HRV, RestingHeartRate, Sleep
from ..database.models.stress import Stress
from ..database.models.training_load import ActivityLoadEstimate, DailyTrainingLoad
from .coaching_clock import local_now
from .payload_hash import payload_hash


def local_assessment_hour() -> str:
    now = local_now()
    return f"{now.date().isoformat()}T{now.hour:02d}"

ALGORITHM_VERSION = "dashboard-snapshot-1"
MODEL_VERSION = "coaching-standard-4"


def _stamp(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def collect_versions(db: Session) -> Dict[str, str]:
    (
        activity_count,
        activity_max,
        activity_duration,
        activity_distance,
        activity_hr,
        activity_class,
        activity_type,
        activity_tss,
    ) = db.query(
        func.count(Activity.activity_id),
        func.max(Activity.start_time),
        func.sum(Activity.duration),
        func.sum(Activity.distance),
        func.sum(Activity.average_heart_rate),
        func.max(Activity.training_effect_label),
        func.sum(Activity.activity_type_id),
        func.sum(Activity.training_stress_score),
    ).one()
    load_max = db.query(func.max(DailyTrainingLoad.calculated_at)).scalar()
    estimate_max = db.query(func.max(ActivityLoadEstimate.calculated_at)).scalar()
    provenance_max = db.query(func.max(MetricProvenance.updated_at)).scalar()
    review_count, review_max = db.query(
        func.count(SessionTypeReview.id),
        func.max(SessionTypeReview.reviewed_at),
    ).one()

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
    stress_count, stress_max, stress_updated = db.query(
        func.count(Stress.id),
        func.max(Stress.stress_date),
        func.max(Stress.updated_at),
    ).one()
    battery_count, battery_max, battery_updated = db.query(
        func.count(BodyBattery.id),
        func.max(BodyBattery.date),
        func.max(BodyBattery.updated_at),
    ).one()

    feedback_count, feedback_max = db.query(
        func.count(AthleteFeedback.id),
        func.max(AthleteFeedback.recorded_at),
    ).one()
    check_count, check_max = db.query(
        func.count(DailyCheck.id),
        func.max(DailyCheck.recorded_at),
    ).one()
    plan = (
        db.query(TrainingPlan.id, TrainingPlan.current_version_id, TrainingPlan.week_start)
        .filter(TrainingPlan.is_active.is_(True))
        .order_by(TrainingPlan.id.desc())
        .first()
    )
    activity_version = payload_hash(
        {
            "count": int(activity_count or 0),
            "max": _stamp(activity_max),
            "duration": round(float(activity_duration or 0), 3),
            "distance": round(float(activity_distance or 0), 3),
            "hr": round(float(activity_hr or 0), 3),
            "training_effect_label": _stamp(activity_class),
            "reviews": [int(review_count or 0), _stamp(review_max)],
            "type": int(activity_type or 0),
            "tss": round(float(activity_tss or 0), 3),
            "load": _stamp(load_max),
            "estimate": _stamp(estimate_max),
            "provenance": _stamp(provenance_max),
        },
        length=32,
    )
    health_version = payload_hash(
        {
            "sleep": [int(sleep_count or 0), _stamp(sleep_max), _stamp(sleep_updated)],
            "hrv": [int(hrv_count or 0), _stamp(hrv_max), _stamp(hrv_updated)],
            "rhr": [int(rhr_count or 0), _stamp(rhr_max), _stamp(rhr_updated)],
            "stress": [int(stress_count or 0), _stamp(stress_max), _stamp(stress_updated)],
            "battery": [int(battery_count or 0), _stamp(battery_max), _stamp(battery_updated)],
        },
        length=32,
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
            "feedback": [int(feedback_count or 0), _stamp(feedback_max)],
            "daily_check": [int(check_count or 0), _stamp(check_max)],
            "assessment_hour": local_assessment_hour(),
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
