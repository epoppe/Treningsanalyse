"""Fersk søvn, HRV og Body Battery som grunnlag for dagsrådet."""

from datetime import date

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..database.models import BodyBattery, HRV, Sleep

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


def morning_health_basis(db: Session, day: date) -> dict:
    sleep = db.query(Sleep).filter(Sleep.sleep_date == day).first()
    sleep_score = _sleep_score(sleep)
    hrv = (
        db.query(HRV.rmssd)
        .filter(HRV.measurement_date == day, HRV.rmssd.isnot(None))
        .first()
    )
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
    missing = []
    if sleep_score is None:
        missing.append("sleep")
    if hrv is None:
        missing.append("hrv")
    battery_value = _body_battery_value(battery)
    if battery_value is None:
        missing.append("body_battery")
    return {
        "ready": not missing,
        "needs_sync": day == date.today() and bool(missing),
        "missing": missing,
        "labels": [_LABELS[key] for key in missing],
        "sleep_score": sleep_score,
        "hrv_rmssd": float(hrv[0]) if hrv is not None else None,
        "body_battery": battery_value,
    }
