"""Fasade for skanning, plan, kjøring, gjenopptak og historikk."""

from __future__ import annotations

from typing import Any, Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from ..garmin_health_sync import GarminHealthSyncService
from .repair_executor import execute
from .repair_planner import create_plan, scan
from .repair_repository import active_job, create_job, get_job, list_history, update_job
from .repair_validation import validate


class DataRepairService:
    def __init__(self, db: Session, garmin_client: Any = None, storage: Any = None):
        self.db = db
        self.garmin_client = garmin_client
        self.storage = storage

    def scan(self, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        return scan(self.db, params or {})

    def create_plan(self, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        return create_plan(self.db, params or {})

    def estimate(self, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        plan = self.create_plan(params)
        return {
            "estimated_garmin_calls": plan["estimated_garmin_calls"],
            "estimate_is_exact": False,
            "locally_repairable": plan["locally_repairable"],
            "garmin_needed": plan["garmin_needed"],
            "recalculations_needed": plan["recalculations_needed"],
            "garmin_calls": 0,
            "read_only": True,
        }

    def preview(self, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        payload = dict(params or {})
        payload["dry_run"] = True
        plan = self.create_plan(payload)
        plan["dry_run"] = True
        plan["garmin_calls"] = 0
        return plan

    def start(self, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        existing = active_job(self.db)
        if existing is not None:
            return {"job_id": existing.job_id, "reused": True, "status": existing.status}
        job_id = uuid4().hex[:16]
        create_job(self.db, job_id, (params or {}).get("mode") or "automatic", params or {})
        return {"job_id": job_id, "reused": False, "status": "queued"}

    async def execute_job(self, job_id: str, *, resume: bool = False) -> dict[str, Any]:
        row = get_job(self.db, job_id)
        if row is None:
            raise KeyError(job_id)
        if row.status == "cancelled":
            return {"job_id": job_id, "outcome": "CANCELLED", "status": "cancelled"}
        return await execute(
            self.db,
            job_id,
            row.params or {},
            garmin_client=self.garmin_client,
            storage=self.storage,
            resume=resume,
        )

    def cancel(self, job_id: str) -> dict[str, Any]:
        dummy = type("Sync", (), {"db": self.db, "garmin_client": None})()
        GarminHealthSyncService(dummy).request_stop()
        row = update_job(self.db, job_id, status="cancelled", outcome="CANCELLED")
        return {"job_id": job_id, "status": None if row is None else row.status, "outcome": "CANCELLED"}

    async def resume(self, job_id: str) -> dict[str, Any]:
        update_job(self.db, job_id, status="queued", outcome=None)
        return await self.execute_job(job_id, resume=True)

    def validate(self, params: Optional[dict[str, Any]] = None, before: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        return validate(self.db, params or {}, before)

    def get_status(self, job_id: str) -> dict[str, Any]:
        row = get_job(self.db, job_id)
        if row is None:
            raise KeyError(job_id)
        return {
            "job_id": row.job_id,
            "status": row.status,
            "outcome": row.outcome,
            "progress": row.progress,
            "result": row.result,
            "error": row.error,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        }

    def get_history(self, limit: int = 20) -> list[dict[str, Any]]:
        return [
            {
                "job_id": row.job_id,
                "status": row.status,
                "outcome": row.outcome,
                "mode": row.mode,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "finished_at": row.finished_at.isoformat() if row.finished_at else None,
            }
            for row in list_history(self.db, limit=limit)
        ]

    def summary(self, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        from sqlalchemy import func

        from ...database.models.sync_run import SyncRun
        from ...database.models.training_load import DailyTrainingLoad
        from .repair_scheduler import next_maintenance_at

        latest = list_history(self.db, limit=1)
        scan_params = {key: value for key, value in (params or {}).items() if value}
        scan_report = self.scan(scan_params)
        last_sync = self.db.query(func.max(SyncRun.completed_at)).scalar()
        last_recalc = self.db.query(func.max(DailyTrainingLoad.calculated_at)).scalar()
        return {
            "last_checked_at": latest[0].finished_at.isoformat() if latest and latest[0].finished_at else None,
            "last_synced_at": last_sync.isoformat() if last_sync else None,
            "last_recalculated_at": last_recalc.isoformat() if last_recalc else None,
            "next_maintenance_at": next_maintenance_at(),
            "last_job": None if not latest else self.get_status(latest[0].job_id),
            "coverage": scan_report,
            "garmin_calls": 0,
            "read_only": True,
        }
