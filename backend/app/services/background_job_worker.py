"""Picklable inngang for isolerte bakgrunnsjobber.

DB-sesjon og klientobjekter opprettes i arbeiderprosessen, ikke i forelderen.
"""

from __future__ import annotations

import os
import time
from datetime import date
from typing import Any, Dict

from ..config import settings
from ..database.session import SessionLocal
from ..storage import DataStorage


def execute_job_spec(spec: Dict[str, Any]) -> Dict[str, Any]:
    kind = spec.get("kind")
    if kind == "hang_test":
        time.sleep(float(spec.get("seconds") or 30))
        return {"ok": True, "slept": spec.get("seconds")}
    if kind == "fail_test":
        raise RuntimeError(spec.get("message") or "fail_test")
    if kind == "ok_test":
        return {"ok": True, "value": spec.get("value")}
    if kind == "publish_guard_test":
        time.sleep(float(spec.get("seconds") or 0.2))
        return {"published": True, "token": spec.get("token")}
    if kind == "publish_db_test":
        import sqlite3

        time.sleep(float(spec.get("seconds") or 0.2))
        conn = sqlite3.connect(spec["db_path"])
        try:
            conn.execute(
                "INSERT INTO published (token, payload) VALUES (?, ?)",
                (spec.get("token"), spec.get("payload") or "partial"),
            )
            conn.commit()
        finally:
            conn.close()
        return {"published": True, "token": spec.get("token")}

    db = SessionLocal()
    try:
        storage = DataStorage(settings.DATA_DIR)
        if kind == "coaching":
            from .dashboard_snapshot_service import DashboardSnapshotService

            day = date.fromisoformat(spec["day"])
            persist = bool(spec.get("persist"))
            versions = spec.get("versions")
            return DashboardSnapshotService(db, storage).compute_and_store(
                day,
                persist=persist,
                versions=versions,
            )
        if kind == "analysis":
            from .analysis_result_service import AnalysisResultService

            return AnalysisResultService(db, storage).compute_and_store(spec)
        if kind == "plan":
            from .plan_dashboard_service import PlanDashboardService

            day = date.fromisoformat(spec["day"])
            weeks = int(spec.get("mesocycle_weeks") or 5)
            versions = spec.get("versions")
            return PlanDashboardService(db, storage).compute_and_store(
                day,
                mesocycle_weeks=weeks,
                versions=versions,
            )
        raise ValueError(f"ukjent jobbtype: {kind}")
    finally:
        db.close()


def process_entry(spec: Dict[str, Any], conn) -> None:
    try:
        result = execute_job_spec(spec)
        conn.send({"ok": True, "result": result})
    except Exception as exc:
        conn.send({"ok": False, "error_type": type(exc).__name__, "error": str(exc)})
    finally:
        try:
            conn.close()
        except Exception:
            pass
        # Isolerte arbeidere skal avslutte selv om SQLAlchemy/Polars etterlater tråder.
        os._exit(0)
