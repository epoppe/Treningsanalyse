"""Fersk søvn, HRV og Body Battery som grunnlag for dagsrådet."""

from datetime import date, timedelta

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..database.models import Activity, BodyBattery, HRV, RestingHeartRate, Sleep, Stress

_LABELS = {
    "sleep": "søvn",
    "hrv": "HRV",
    "body_battery": "Body Battery",
}


def _sleep_score(row: Sleep | None) -> float | None:
    if row is None:
        return None
    score = row.overall_score if row.overall_score is not None else row.sleep_score
    return float(score) if score is not None else None


def _body_battery_value(row: BodyBattery | None) -> float | None:
    if row is None:
        return None
    for value in (
        row.body_battery_charged_start,
        row.max_body_battery,
        row.body_battery_charged,
    ):
        if value is not None:
            return float(value)
    return None


def _stress_coverage(row: Stress | None) -> dict | None:
    if row is None:
        return None
    measured = float(row.total_time) if row.total_time is not None else None
    coverage = None if not measured else round(min(1.0, measured / 86400.0), 2)
    outside = None
    if row.stress_time is not None and row.activity_stress_duration is not None:
        outside = max(0.0, float(row.stress_time) - float(row.activity_stress_duration))
    return {
        "stress_level": float(row.stress_level) if row.stress_level is not None else None,
        "measured_seconds": measured,
        "coverage": coverage,
        "outside_activity_seconds": outside,
        "source": "Garmin",
        "unit": "0–100",
    }


def morning_health_basis(db: Session, day: date) -> dict:
    sleep = db.query(Sleep).filter(Sleep.sleep_date == day).first()
    sleep_score = _sleep_score(sleep)
    recent_sleep = (
        db.query(Sleep)
        .filter(Sleep.sleep_date <= day, Sleep.sleep_date >= day - timedelta(days=6))
        .order_by(Sleep.sleep_date.desc())
        .all()
    )
    night_scores = [score for score in (_sleep_score(row) for row in recent_sleep) if score is not None]
    hrv = (
        db.query(HRV)
        .filter(HRV.measurement_date == day, HRV.rmssd.isnot(None))
        .first()
    )
    rhr = db.query(RestingHeartRate).filter(RestingHeartRate.measurement_date == day).first()
    battery = (
        db.query(BodyBattery)
        .filter(
            BodyBattery.date == day,
            or_(
                BodyBattery.body_battery_charged.isnot(None),
                BodyBattery.body_battery_charged_start.isnot(None),
                BodyBattery.max_body_battery.isnot(None),
                BodyBattery.min_body_battery.isnot(None),
            ),
        )
        .first()
    )
    stress = db.query(Stress).filter(Stress.stress_date == day).first()
    latest = (
        db.query(Activity)
        .filter(Activity.start_time.isnot(None))
        .order_by(Activity.start_time.desc())
        .first()
    )
    missing = []
    if sleep_score is None:
        missing.append("sleep")
    if hrv is None:
        missing.append("hrv")
    battery_value = _body_battery_value(battery)
    if battery_value is None:
        missing.append("body_battery")
    wake = None if battery is None or battery.body_battery_charged_start is None else float(battery.body_battery_charged_start)
    latest_bb = None if battery is None or battery.body_battery_charged is None else float(battery.body_battery_charged)
    recovery_minutes = None
    if latest is not None and latest.recovery_time:
        recovery_minutes = int(latest.recovery_time)
    return {
        "ready": not missing,
        "needs_sync": day == date.today() and bool(missing),
        "missing": missing,
        "labels": [_LABELS[key] for key in missing],
        "sleep_score": sleep_score,
        "sleep_duration_hours": None if sleep is None or sleep.total_sleep_time is None else round(float(sleep.total_sleep_time) / 3600.0, 2),
        "sleep_nights": len(night_scores),
        "sleep_recent_avg": None if not night_scores else round(sum(night_scores) / len(night_scores), 1),
        "hrv_rmssd": float(hrv.rmssd) if hrv is not None else None,
        "hrv_baseline_low": None if hrv is None or hrv.baseline_balanced_lower is None else float(hrv.baseline_balanced_lower),
        "hrv_baseline_high": None if hrv is None or hrv.baseline_balanced_upper is None else float(hrv.baseline_balanced_upper),
        "hrv_measured_at": None if hrv is None or hrv.measurement_time is None else hrv.measurement_time.isoformat(),
        "resting_hr": None if rhr is None or rhr.resting_heart_rate is None else float(rhr.resting_heart_rate),
        "body_battery": battery_value,
        "body_battery_wake": wake,
        "body_battery_latest": latest_bb,
        "body_battery_change": None if wake is None or latest_bb is None else round(latest_bb - wake, 1),
        "body_battery_updated_at": None if battery is None or battery.updated_at is None else battery.updated_at.isoformat(),
        "stress": _stress_coverage(stress),
        "last_activity": None if latest is None else {
            "activity_id": latest.activity_id,
            "aerobic_training_effect": latest.total_training_effect,
            "anaerobic_training_effect": latest.total_anaerobic_training_effect,
            "garmin_training_load": latest.garmin_training_load,
            "recovery_time_minutes": recovery_minutes,
            "recovery_time_note": (
                "Historisk estimat ved aktivitetsslutt, lagret i minutter."
                if recovery_minutes is not None
                else "Restitusjonstid er ikke lagret for siste aktivitet."
            ),
        },
        "garmin_training_readiness": None,
        "sleep_need": None,
        "source_note": "Lokale lagrede målinger. Ingen Garmin-kall ved vanlig sideåpning.",
    }
