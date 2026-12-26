"""Planlagt vedlikehold. Slår sammen overlappende jobber og laster ikke full historikk fra Garmin."""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from ...database.models.sync_state import SyncState
from ...database.session import SessionLocal
from .repair_planner import local_today
from .repair_repository import active_job
from .repair_service import DataRepairService

logger = logging.getLogger(__name__)
OSLO = ZoneInfo("Europe/Oslo")
STATE_KEY = "data_repair_maintenance"


def maintenance_enabled() -> bool:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    return os.environ.get("DATA_REPAIR_MAINTENANCE_ENABLED", "true").lower() not in {"0", "false", "no"}


def _stamp(db, key: str) -> datetime | None:
    row = db.query(SyncState).filter_by(key=key).first()
    return None if row is None else row.last_synced_at


def _mark(db, key: str) -> None:
    row = db.query(SyncState).filter_by(key=key).first()
    if row is None:
        row = SyncState(key=key)
        db.add(row)
    row.last_synced_at = datetime.now(OSLO)
    db.commit()


def due_windows(now: datetime | None = None, *, catch_up: bool = False) -> list[dict[str, Any]]:
    stamp = now or datetime.now(OSLO)
    today = stamp.date()
    windows = []
    nightly_due = (stamp.hour == 3 and stamp.minute >= 30) or stamp.hour > 3 or (catch_up and stamp.hour >= 3)
    if nightly_due:
        windows.append({"name": "nightly_30d", "start_date": (today - timedelta(days=29)).isoformat(), "end_date": today.isoformat(), "local_only": False, "max_garmin_calls": 40})
    weekly_due = stamp.weekday() == 6 and (stamp.hour > 4 or (stamp.hour == 4) or catch_up)
    if weekly_due:
        windows.append({"name": "weekly_365d", "start_date": (today - timedelta(days=364)).isoformat(), "end_date": today.isoformat(), "local_only": False, "max_garmin_calls": 80})
    if weekly_due and stamp.day <= 7:
        windows.append({"name": "monthly_history_local", "start_date": "2008-01-01", "end_date": today.isoformat(), "local_only": True, "allow_garmin": False, "max_garmin_calls": 0})
    return windows


def next_maintenance_at(now: datetime | None = None) -> str:
    stamp = now or datetime.now(OSLO)
    candidate = stamp.replace(hour=3, minute=30, second=0, microsecond=0)
    if stamp >= candidate:
        candidate = candidate + timedelta(days=1)
    return candidate.isoformat()


async def run_due_maintenance(garmin_client: Any = None, storage: Any = None) -> dict[str, Any]:
    if not maintenance_enabled():
        return {"started": False, "reason": "disabled"}
    db = SessionLocal()
    try:
        if active_job(db) is not None:
            return {"started": False, "reason": "job_active"}
        due = due_windows(catch_up=True)
        pending = []
        for window in due:
            last = _stamp(db, f"{STATE_KEY}:{window['name']}")
            if last is None or last.date() != local_today():
                pending.append(window)
        if not pending:
            return {"started": False, "reason": "not_due"}
        chosen = pending[-1]
        service = DataRepairService(db, garmin_client=garmin_client, storage=storage)
        started = service.start({**chosen, "mode": "scheduled", "allow_garmin": not chosen.get("local_only")})
        if started.get("reused"):
            return {"started": False, "reason": "reused", "job_id": started["job_id"]}
        job_id = started["job_id"]

        def _run() -> dict[str, Any]:
            worker = SessionLocal()
            try:
                worker_service = DataRepairService(worker, garmin_client=garmin_client, storage=storage)
                return asyncio.run(worker_service.execute_job(job_id))
            finally:
                worker.close()

        result = await asyncio.to_thread(_run)
        _mark(db, f"{STATE_KEY}:{chosen['name']}")
        return {"started": True, "job_id": started["job_id"], "result": result}
    finally:
        db.close()


async def maintenance_loop(app) -> None:
    await asyncio.sleep(30)
    while True:
        try:
            await run_due_maintenance(
                garmin_client=getattr(app.state, "garmin_client", None),
                storage=getattr(app.state, "data_storage", None),
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Planlagt datareparasjon feilet")
        await asyncio.sleep(60)
