"""Fasade for skanning, plan, kjøring, gjenopptak og historikk."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from ..garmin_health_sync import GarminHealthSyncService
from .repair_executor import execute
from .repair_planner import create_plan, scan
from .repair_repository import active_job, create_job, get_job, list_history, update_job
from .repair_validation import validate


def repair_scope(params: Optional[dict[str, Any]]) -> dict[str, Any]:
    payload = params or {}
    metric_ids = payload.get("metric_ids")
    activity_ids = payload.get("activity_ids")
    return {
        "start_date": payload.get("start_date"),
        "end_date": payload.get("end_date"),
        "metric_ids": sorted(metric_ids) if metric_ids else None,
        "activity_ids": sorted(str(item) for item in activity_ids) if activity_ids else None,
        "missing_only": bool(payload.get("missing_only", True)),
        "local_only": bool(payload.get("local_only", False)),
        "allow_garmin": bool(payload.get("allow_garmin", True)) and not bool(payload.get("local_only", False)),
        "recalculate": bool(payload.get("recalculate", True)),
    }


def preview_fingerprint(plan: dict[str, Any], params: Optional[dict[str, Any]]) -> str:
    basis = {
        "scope": repair_scope(params),
        "missing_values": plan.get("missing_values"),
        "locally_repairable": plan.get("locally_repairable"),
        "garmin_needed": plan.get("garmin_needed"),
        "estimated_garmin_calls": plan.get("estimated_garmin_calls"),
        "recalculations_needed": plan.get("recalculations_needed"),
    }
    encoded = json.dumps(basis, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def summarize_repair_result(result: Optional[dict[str, Any]]) -> dict[str, Any]:
    payload = result or {}
    progress = payload.get("progress") or {}
    local = int(progress.get("locally_recovered") or 0)
    fetched = int(progress.get("fetched_from_garmin") or 0)
    calculated = int(progress.get("calculated_values") or 0)
    remaining = progress.get("remaining_missing")
    before = payload.get("coverage_before")
    after = payload.get("coverage_after")
    outcome = payload.get("outcome")
    parts = []
    if local:
        parts.append(f"{local} verdier ble gjenopprettet lokalt.")
    if fetched:
        parts.append(f"{fetched} verdier ble hentet fra Garmin.")
    if calculated:
        parts.append(f"{calculated} belastningsverdier ble beregnet.")
    if before is not None and after is not None:
        parts.append(f"Dekningen gikk fra {before} % til {after} %.")
    if remaining:
        parts.append(f"{remaining} mangler fortsatt i den valgte reparasjonen.")
        parts.append("Se datagrunnlaget for hva som fortsatt mangler og hvorfor.")
    elif outcome == "COMPLETED" and not remaining:
        parts.append("Ingen gjenstående mangler i den valgte reparasjonen.")
    if outcome in {"FAILED", "RATE_LIMITED", "AUTH_REQUIRED"}:
        parts.append("Innhentingen ble ikke fullført.")
    if not parts:
        parts.append("Reparasjonen endret ikke dekningen.")
    complete = outcome == "COMPLETED" and not remaining and outcome not in {"FAILED", "PARTIAL_SUCCESS"}
    return {
        "text": " ".join(parts),
        "locally_recovered": local,
        "fetched_from_garmin": fetched,
        "calculated_values": calculated,
        "remaining_missing": remaining,
        "coverage_before": before,
        "coverage_after": after,
        "source_updated": bool(local or fetched),
        "calculation_finished": calculated > 0 or not (payload.get("recalculation") or {}).get("tss_refreshed") is None,
        "fully_covered": bool(complete),
    }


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
        plan["preview_fingerprint"] = preview_fingerprint(plan, payload)
        plan["scope"] = repair_scope(payload)
        return plan

    def start(self, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        payload = dict(params or {})
        expected = payload.pop("preview_fingerprint", None)
        if expected:
            current = self.preview(payload)
            if current["preview_fingerprint"] != expected:
                return {
                    "basis_changed": True,
                    "reused": False,
                    "status": "basis_changed",
                    "preview_fingerprint": current["preview_fingerprint"],
                    "message": "Datagrunnlaget er endret siden forhåndsvisningen. Kontroller perioden på nytt.",
                }
        existing = active_job(self.db)
        if existing is not None:
            if repair_scope(existing.params) == repair_scope(payload):
                return {"job_id": existing.job_id, "reused": True, "status": existing.status}
            return {
                "job_id": existing.job_id,
                "reused": False,
                "blocked": True,
                "status": existing.status,
                "message": "En annen reparasjon pågår. Den nye forespørselen startet ikke.",
            }
        job_id = uuid4().hex[:16]
        create_job(self.db, job_id, payload.get("mode") or "automatic", payload)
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
            "summary": summarize_repair_result(row.result) if row.result else None,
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
