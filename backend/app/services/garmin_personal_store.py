"""Lokal lagring og lesing av Personal API-kontekst. Skriver ikke produksjonstabeller."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..database.models.garmin_personal import (
    GarminPersonalActivityWorkoutCheck,
    GarminPersonalHrZone,
    GarminPersonalSleepExtra,
    GarminPersonalWeight,
    GarminPersonalWorkout,
)
from .garmin_personal_normalize import normalize_sleep, normalize_weight, normalize_workout, normalize_zones

SOURCE = "garmin_personal"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def store_zones(db: Session, payload: Any, *, snapshot_key: str) -> int:
    written = 0
    for row in normalize_zones(payload):
        sport = str(row.get("sport") or "UNKNOWN")
        existing = (
            db.query(GarminPersonalHrZone)
            .filter(GarminPersonalHrZone.sport == sport, GarminPersonalHrZone.snapshot_key == snapshot_key)
            .one_or_none()
        )
        floors = row.get("zone_floors") or [None] * 5
        values = dict(
            training_method=row.get("training_method"),
            zone1_floor=floors[0],
            zone2_floor=floors[1],
            zone3_floor=floors[2],
            zone4_floor=floors[3],
            zone5_floor=floors[4],
            max_heart_rate_used=row.get("max_heart_rate_used"),
            resting_heart_rate_used=row.get("resting_heart_rate_used"),
            lactate_threshold_heart_rate_used=row.get("lactate_threshold_heart_rate_used"),
            unit=None,
            unit_status="undocumented",
            source=SOURCE,
            source_endpoint="/biometric-service/heartRateZones/v2",
            fetched_at=_now(),
            payload=row,
        )
        if existing is None:
            db.add(GarminPersonalHrZone(sport=sport, snapshot_key=snapshot_key, **values))
            written += 1
        else:
            for key, value in values.items():
                setattr(existing, key, value)
    db.flush()
    return written


def store_weights(db: Session, rows: list) -> int:
    written = 0
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        item = normalize_weight(raw)
        if not item.get("calendar_date"):
            continue
        existing = (
            db.query(GarminPersonalWeight)
            .filter(
                GarminPersonalWeight.source == SOURCE,
                GarminPersonalWeight.record_key == item["record_key"],
            )
            .one_or_none()
        )
        measured = None
        if item.get("measured_at_utc"):
            measured = datetime.fromisoformat(item["measured_at_utc"]).replace(tzinfo=None)
        values = dict(
            calendar_date=date.fromisoformat(item["calendar_date"]),
            measured_at_utc=measured,
            weight_kg=item.get("weight_kg"),
            bmi=item.get("bmi"),
            body_fat=item.get("body_fat"),
            body_water=item.get("body_water"),
            bone_mass_raw=item.get("bone_mass_raw"),
            muscle_mass_raw=item.get("muscle_mass_raw"),
            visceral_fat=item.get("visceral_fat"),
            metabolic_age=item.get("metabolic_age"),
            composition_unit_status="undocumented",
            source=SOURCE,
            source_endpoint="/weight-service/weight/all/{startDate}/{endDate}",
            fetched_at=_now(),
        )
        if existing is None:
            db.add(GarminPersonalWeight(record_key=item["record_key"], **values))
            written += 1
        else:
            for key, value in values.items():
                setattr(existing, key, value)
    db.flush()
    return written


def store_workouts(db: Session, activity_id: str, rows: list) -> int:
    db.query(GarminPersonalWorkout).filter(GarminPersonalWorkout.activity_id == str(activity_id)).delete()
    written = 0
    for index, raw in enumerate(rows):
        if not isinstance(raw, dict):
            continue
        item = normalize_workout(str(activity_id), raw, index)
        db.add(
            GarminPersonalWorkout(
                activity_id=str(activity_id),
                workout_index=item["workout_index"],
                workout_name=item.get("workout_name"),
                sport=item.get("sport"),
                manufacturer=item.get("manufacturer"),
                time_created=item.get("time_created"),
                workout_phrase=item.get("workout_phrase"),
                steps=item.get("steps"),
                link_status="linked",
                source=SOURCE,
                source_endpoint="/activity-service/activity/{activityId}/workouts",
                fetched_at=_now(),
            )
        )
        written += 1
    check = db.query(GarminPersonalActivityWorkoutCheck).filter(
        GarminPersonalActivityWorkoutCheck.activity_id == str(activity_id)
    ).one_or_none()
    if check is None:
        db.add(
            GarminPersonalActivityWorkoutCheck(
                activity_id=str(activity_id),
                workout_count=written,
                source=SOURCE,
                source_endpoint="/activity-service/activity/{activityId}/workouts",
                fetched_at=_now(),
            )
        )
    else:
        check.workout_count = written
        check.fetched_at = _now()
    db.flush()
    return written


def store_sleep_extra(db: Session, payload: Any) -> bool:
    item = normalize_sleep(payload if isinstance(payload, dict) else None)
    if not item or not item.get("calendar_date"):
        return False
    day = date.fromisoformat(item["calendar_date"])
    row = db.query(GarminPersonalSleepExtra).filter(GarminPersonalSleepExtra.calendar_date == day).one_or_none()
    values = dict(
        sleep_time_seconds=item.get("sleep_time_seconds"),
        nap_time_seconds=item.get("nap_time_seconds"),
        sleep_need_baseline=item.get("sleep_need_baseline"),
        sleep_need_actual=item.get("sleep_need_actual"),
        sleep_need_unit_status="undocumented",
        sleep_window_confirmation=item.get("sleep_window_confirmation"),
        sleep_from_device=None if item.get("sleep_from_device") is None else int(bool(item.get("sleep_from_device"))),
        naps=item.get("naps"),
        source=SOURCE,
        source_endpoint="/sleep-service/sleep/dailySleep",
        fetched_at=_now(),
    )
    if row is None:
        db.add(GarminPersonalSleepExtra(calendar_date=day, **values))
    else:
        for key, value in values.items():
            setattr(row, key, value)
    db.flush()
    return True


def read_sleep_extra(db: Session, calendar_date: date) -> Optional[dict[str, Any]]:
    row = db.query(GarminPersonalSleepExtra).filter(GarminPersonalSleepExtra.calendar_date == calendar_date).one_or_none()
    if row is None:
        return None
    naps = row.naps if isinstance(row.naps, list) else []
    return {
        "calendar_date": row.calendar_date.isoformat(),
        "sleep_time_seconds": row.sleep_time_seconds,
        "nap_time_seconds": row.nap_time_seconds,
        "night_sleep_excludes_naps": True,
        "sleep_need_baseline": row.sleep_need_baseline,
        "sleep_need_actual": row.sleep_need_actual,
        "sleep_need_unit_status": row.sleep_need_unit_status,
        "sleep_window_confirmation": row.sleep_window_confirmation,
        "sleep_from_device": None if row.sleep_from_device is None else bool(row.sleep_from_device),
        "naps": naps,
        "source": row.source,
        "status": "available",
    }


def read_workouts(db: Session, activity_id: str) -> dict[str, Any]:
    check = (
        db.query(GarminPersonalActivityWorkoutCheck)
        .filter(GarminPersonalActivityWorkoutCheck.activity_id == str(activity_id))
        .one_or_none()
    )
    rows = (
        db.query(GarminPersonalWorkout)
        .filter(GarminPersonalWorkout.activity_id == str(activity_id))
        .order_by(GarminPersonalWorkout.workout_index.asc())
        .all()
    )
    if check is None and not rows:
        return {"activity_id": str(activity_id), "status": "not_synced", "workouts": []}
    return {
        "activity_id": str(activity_id),
        "status": "available" if rows else "garmin_reported_none",
        "workouts": [
            {
                "workout_index": row.workout_index,
                "workout_name": row.workout_name,
                "sport": row.sport,
                "steps": row.steps or [],
                "kind": "planned_steps",
                "source": row.source,
            }
            for row in rows
        ],
    }


def read_zones(db: Session) -> list[dict[str, Any]]:
    rows = db.query(GarminPersonalHrZone).order_by(GarminPersonalHrZone.fetched_at.desc(), GarminPersonalHrZone.sport.asc()).all()
    latest: dict[str, GarminPersonalHrZone] = {}
    for row in rows:
        latest.setdefault(row.sport, row)
    return [
        {
            "sport": row.sport,
            "training_method": row.training_method,
            "zone_floors": [row.zone1_floor, row.zone2_floor, row.zone3_floor, row.zone4_floor, row.zone5_floor],
            "max_heart_rate_used": row.max_heart_rate_used,
            "resting_heart_rate_used": row.resting_heart_rate_used,
            "lactate_threshold_heart_rate_used": row.lactate_threshold_heart_rate_used,
            "unit_status": row.unit_status,
            "source": row.source,
            "fetched_at": row.fetched_at.isoformat() if row.fetched_at else None,
            "applies_to_historical_sessions": False,
        }
        for row in latest.values()
    ]


def read_weights(db: Session, start: date, end: date) -> list[dict[str, Any]]:
    rows = (
        db.query(GarminPersonalWeight)
        .filter(GarminPersonalWeight.calendar_date >= start, GarminPersonalWeight.calendar_date <= end)
        .order_by(GarminPersonalWeight.calendar_date.asc(), GarminPersonalWeight.measured_at_utc.asc())
        .all()
    )
    return [
        {
            "calendar_date": row.calendar_date.isoformat(),
            "measured_at_utc": row.measured_at_utc.isoformat() if row.measured_at_utc else None,
            "weight_kg": row.weight_kg,
            "bmi": row.bmi,
            "body_fat": row.body_fat,
            "body_water": row.body_water,
            "bone_mass_raw": row.bone_mass_raw,
            "muscle_mass_raw": row.muscle_mass_raw,
            "composition_unit_status": row.composition_unit_status,
            "source": row.source,
        }
        for row in rows
    ]
