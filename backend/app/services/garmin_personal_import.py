"""Eksplisitt import av kontekstdata. Stoppbar, gjenopptakbar og idempotent."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..config import settings
from .garmin_personal_client import GarminPersonalClient
from .garmin_personal_errors import GarminPersonalError, GarminPersonalMissingDataError
from .garmin_personal_store import store_sleep_extra, store_weights, store_workouts, store_zones

MAX_IMPORT_DAYS = 7
MAX_WORKOUT_ACTIVITIES = 5


def checkpoint_path() -> Path:
    return Path(settings.DATA_DIR) / "garmin_personal_import_checkpoint.json"


def read_checkpoint() -> dict[str, Any]:
    path = checkpoint_path()
    if not path.exists():
        return {"status": "idle", "completed_dates": [], "completed_activities": []}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"status": "idle", "completed_dates": [], "completed_activities": []}
    if not isinstance(payload, dict):
        return {"status": "idle", "completed_dates": [], "completed_activities": []}
    return payload


def write_checkpoint(payload: dict[str, Any]) -> None:
    path = checkpoint_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def request_stop() -> dict[str, Any]:
    payload = read_checkpoint()
    payload["stop_requested"] = True
    write_checkpoint(payload)
    return {"status": "stop_requested"}


def import_context(
    db: Session,
    client: GarminPersonalClient,
    *,
    start: date,
    end: date,
    activity_ids: Optional[list[str]] = None,
    resume: bool = False,
) -> dict[str, Any]:
    if start > end:
        raise ValueError("Startdato etter sluttdato")
    if (end - start).days + 1 > MAX_IMPORT_DAYS:
        raise ValueError(f"Import er begrenset til {MAX_IMPORT_DAYS} dager")
    activity_ids = [str(item) for item in (activity_ids or [])][:MAX_WORKOUT_ACTIVITIES]
    checkpoint = read_checkpoint() if resume else {
        "status": "running",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "completed_dates": [],
        "completed_activities": [],
        "stop_requested": False,
        "errors": [],
    }
    checkpoint["status"] = "running"
    checkpoint["stop_requested"] = False
    write_checkpoint(checkpoint)

    zones = client.get_heart_rate_zones()
    store_zones(db, zones, snapshot_key=date.today().isoformat())

    weights = client.get_weight_all(start.isoformat(), end.isoformat())
    store_weights(db, weights if isinstance(weights, list) else [])

    completed_dates = set(checkpoint.get("completed_dates") or [])
    errors: list[dict[str, str]] = list(checkpoint.get("errors") or [])
    cursor = start
    partial = False
    while cursor <= end:
        if read_checkpoint().get("stop_requested"):
            checkpoint["status"] = "stopped"
            checkpoint["completed_dates"] = sorted(completed_dates)
            checkpoint["errors"] = errors
            db.commit()
            write_checkpoint(checkpoint)
            return {"status": "stopped", "partial": True, "checkpoint": checkpoint}
        day = cursor.isoformat()
        if day not in completed_dates:
            try:
                payload = client.get_daily_sleep(day)
                store_sleep_extra(db, payload)
                completed_dates.add(day)
                errors = [item for item in errors if item.get("date") != day]
            except GarminPersonalMissingDataError:
                completed_dates.add(day)
                errors = [item for item in errors if item.get("date") != day]
            except GarminPersonalError as exc:
                partial = True
                errors = [item for item in errors if item.get("date") != day]
                errors.append({"date": day, "category": exc.category})
                break
        cursor += timedelta(days=1)

    completed_activities = set(checkpoint.get("completed_activities") or [])
    if not partial and read_checkpoint().get("stop_requested") is not True:
        for activity_id in activity_ids:
            if activity_id in completed_activities:
                continue
            if read_checkpoint().get("stop_requested"):
                partial = True
                break
            try:
                rows = client.get_activity_workouts(int(activity_id))
                store_workouts(db, activity_id, rows)
                completed_activities.add(activity_id)
                errors = [item for item in errors if item.get("activity_id") != activity_id]
            except GarminPersonalMissingDataError:
                store_workouts(db, activity_id, [])
                completed_activities.add(activity_id)
                errors = [item for item in errors if item.get("activity_id") != activity_id]
            except GarminPersonalError as exc:
                partial = True
                errors = [item for item in errors if item.get("activity_id") != activity_id]
                errors.append({"activity_id": activity_id, "category": exc.category})
                break

    status = "partial" if partial or errors else "completed"
    if read_checkpoint().get("stop_requested"):
        status = "stopped"
        partial = True
    checkpoint.update({
        "status": status,
        "completed_dates": sorted(completed_dates),
        "completed_activities": sorted(completed_activities),
        "errors": errors,
        "stop_requested": False,
    })
    # Fullføring lagres først når radene faktisk er committet.
    db.commit()
    write_checkpoint(checkpoint)
    return {
        "status": status,
        "partial": partial or status != "completed",
        "writes_production_metrics": False,
        "updates_data_version": False,
        "checkpoint": {
            "status": status,
            "completed_dates": checkpoint["completed_dates"],
            "completed_activities": checkpoint["completed_activities"],
            "error_count": len(errors),
        },
    }
