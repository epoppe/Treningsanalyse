"""Lokal lesing av lagrede helsedata. Vanlig GET skal ikke kalle Garmin."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from ..database.models.activity import Activity, GarminPerformanceMetric
from ..database.models.body_battery import BodyBattery
from ..database.models.sleep import HRV, RestingHeartRate, Sleep
from ..database.models.stress import Stress
from .sleep_range_read import sleep_row_to_range_dict


def seconds_to_minutes(value: Optional[float]) -> Optional[float]:
    """Bevar gyldig 0. None forblir None."""
    if value is None:
        return None
    return float(value) / 60.0


def stress_row_to_dict(stress: Stress) -> Dict[str, Any]:
    return {
        "date": stress.stress_date.isoformat(),
        "stress_level": stress.stress_level,
        "total_time": seconds_to_minutes(stress.total_time),
        "stress_time": seconds_to_minutes(stress.stress_time),
        "rest_time": seconds_to_minutes(stress.rest_time),
        "low_stress_time": seconds_to_minutes(stress.low_stress_time),
        "medium_stress_time": seconds_to_minutes(stress.medium_stress_time),
        "high_stress_time": seconds_to_minutes(stress.high_stress_time),
    }


def read_stress_range(db: Session, start_date: date, end_date: date) -> List[Dict[str, Any]]:
    rows = (
        db.query(Stress)
        .filter(Stress.stress_date >= start_date, Stress.stress_date <= end_date)
        .order_by(Stress.stress_date)
        .all()
    )
    return [stress_row_to_dict(row) for row in rows]


def read_stress_day(db: Session, day: date) -> Optional[Dict[str, Any]]:
    row = db.query(Stress).filter(Stress.stress_date == day).first()
    return stress_row_to_dict(row) if row is not None else None


def read_body_battery_range(db: Session, start_date: date, end_date: date) -> List[Dict[str, Any]]:
    rows = (
        db.query(BodyBattery)
        .filter(BodyBattery.date >= start_date, BodyBattery.date <= end_date)
        .order_by(BodyBattery.date)
        .all()
    )
    return [row.to_dict() for row in rows]


def read_body_battery_day(db: Session, day: date) -> Optional[Dict[str, Any]]:
    row = db.query(BodyBattery).filter(BodyBattery.date == day).first()
    return row.to_dict() if row is not None else None


def read_sleep_day(db: Session, day: date) -> Optional[Dict[str, Any]]:
    row = db.query(Sleep).filter(Sleep.sleep_date == day).first()
    return sleep_row_to_range_dict(row) if row is not None else None


def read_resting_heart_rate(db: Session, day: date) -> Optional[Dict[str, Any]]:
    row = db.query(RestingHeartRate).filter(RestingHeartRate.measurement_date == day).first()
    if row is None:
        return None
    return {
        "date": day.isoformat(),
        "resting_heart_rate": row.resting_heart_rate,
        "measurement_method": row.measurement_method,
        "source": "local",
    }


def read_heart_rate_day(db: Session, day: date) -> Dict[str, Any]:
    resting = read_resting_heart_rate(db, day)
    sleep = db.query(Sleep).filter(Sleep.sleep_date == day).first()
    return {
        "date": day.isoformat(),
        "source": "local",
        "heart_rate": {
            "resting_heart_rate": None if resting is None else resting["resting_heart_rate"],
            "sleep_average": None if sleep is None else sleep.average_heart_rate,
            "sleep_lowest": None if sleep is None else sleep.lowest_heart_rate,
            "sleep_highest": None if sleep is None else sleep.highest_heart_rate,
        },
    }


def _metric_row(row: GarminPerformanceMetric) -> Dict[str, Any]:
    stamp = row.date
    day = stamp.date().isoformat() if isinstance(stamp, datetime) else str(stamp)
    return {
        "date": day,
        "vo2_max": row.vo2_max,
        "vo2_max_precise": row.vo2_max_precise,
        "training_status": row.training_status,
        "training_status_feedback_phrase": row.training_status_feedback_phrase,
        "daily_training_load_acute": row.daily_training_load_acute,
        "daily_training_load_chronic": row.daily_training_load_chronic,
        "endurance_score": row.endurance_score,
        "hill_score": row.hill_score,
    }


def read_training_status(db: Session, days: int, *, end: Optional[date] = None) -> Dict[str, Any]:
    end_day = end or date.today()
    start_day = end_day - timedelta(days=max(days, 1) - 1)
    start_dt = datetime.combine(start_day, time.min)
    end_dt = datetime.combine(end_day, time.max)
    rows = (
        db.query(GarminPerformanceMetric)
        .filter(GarminPerformanceMetric.date >= start_dt, GarminPerformanceMetric.date <= end_dt)
        .order_by(GarminPerformanceMetric.date)
        .all()
    )
    return {
        "source": "local",
        "start_date": start_day.isoformat(),
        "end_date": end_day.isoformat(),
        "metrics": [_metric_row(row) for row in rows],
    }


def read_metrics_summary(db: Session, day: date) -> Dict[str, Any]:
    sleep = read_sleep_day(db, day)
    hrv = db.query(HRV).filter(HRV.measurement_date == day).first()
    return {
        "date": day.isoformat(),
        "source": "local",
        "sleep": sleep,
        "hrv": None if hrv is None else {"rmssd": hrv.rmssd, "status": hrv.status},
        "stress": read_stress_day(db, day),
        "body_battery": read_body_battery_day(db, day),
        "resting_heart_rate": read_resting_heart_rate(db, day),
    }


def read_local_overview(db: Session, days: int, *, end: Optional[date] = None) -> Dict[str, Any]:
    end_day = end or date.today()
    start_day = end_day - timedelta(days=max(days, 1))
    start_dt = datetime.combine(start_day, time.min, tzinfo=timezone.utc)
    end_dt = datetime.combine(end_day, time.max, tzinfo=timezone.utc)
    activities = (
        db.query(Activity)
        .filter(Activity.start_time >= start_dt, Activity.start_time <= end_dt)
        .order_by(Activity.start_time)
        .all()
    )
    resting = (
        db.query(RestingHeartRate)
        .filter(RestingHeartRate.measurement_date >= start_day, RestingHeartRate.measurement_date <= end_day)
        .order_by(RestingHeartRate.measurement_date)
        .all()
    )
    return {
        "source": "local",
        "aktiviteter": [
            {
                "activity_id": row.activity_id,
                "activity_name": row.activity_name,
                "start_time": row.start_time.isoformat() if row.start_time else None,
                "distance": row.distance,
                "duration": row.duration,
            }
            for row in activities
        ],
        "puls": [
            {
                "date": row.measurement_date.isoformat() if row.measurement_date else None,
                "resting_heart_rate": row.resting_heart_rate,
            }
            for row in resting
        ],
        "stress": read_stress_range(db, start_day, end_day),
        "treningsstatus": read_training_status(db, days + 1, end=end_day)["metrics"],
        "periode": {"fra": start_day.isoformat(), "til": end_day.isoformat()},
    }
