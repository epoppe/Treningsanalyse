"""Utfører lokal gjenfinning, målrettet Garmin-etterfylling og rekalkulering."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session, defer

from ...config import settings
from ...database.models.activity import Activity
from ..activity_time import activity_local_date
from ..data_quality.quality_index_service import invalidate_quality_cache
from ..garmin_health_sync import ACTIVITY_METRIC_TYPES, HEALTH_METRIC_TYPES, GarminHealthSyncService
from ..sync_lock_service import GLOBAL_SYNC_LOCK, is_locked
from ..training_effect_backfill import recover_training_effect_from_local_sources
from ..training_stress_service import TrainingStressService, persist_activity_load, tss_needs_refresh
from .dependency_graph import recalculation_plan
from .repair_planner import resolve_window, scan
from .repair_repository import get_job, record_attempt, save_checkpoint, update_job
from .repair_validation import validate

logger = logging.getLogger(__name__)

DEFAULT_MAX_GARMIN_CALLS = 40
DEFAULT_MAX_RUNTIME_SECONDS = 600


def _data_dir() -> Optional[Path]:
    return Path(settings.DATA_DIR) if getattr(settings, "DATA_DIR", None) else None


def _cancelled(db: Session, job_id: str) -> bool:
    row = get_job(db, job_id)
    if row is not None and row.status == "cancelled":
        return True
    dummy = type("Sync", (), {"db": db, "garmin_client": None})()
    return GarminHealthSyncService(dummy).stop_requested()


def recalculate_derived(db: Session, start: date, end: date, activity_ids: Optional[list[str]] = None) -> dict[str, int]:
    query = db.query(Activity).options(defer(Activity.detailed_metrics))
    if activity_ids:
        query = query.filter(Activity.activity_id.in_(list(activity_ids)))
    else:
        query = query.filter(
            Activity.start_time >= datetime.combine(start, datetime.min.time()) - timedelta(days=1),
            Activity.start_time <= datetime.combine(end, datetime.max.time()) + timedelta(days=1),
        )
    refreshed = 0
    examined = 0
    earliest = None
    for activity in query.yield_per(200):
        day = activity_local_date(activity)
        if activity_ids is None and (day < start or day > end):
            continue
        examined += 1
        if tss_needs_refresh(activity) and persist_activity_load(db, activity):
            refreshed += 1
            earliest = day if earliest is None else min(earliest, day)
    db.flush()
    load_days = TrainingStressService(db).refresh_daily_load(date.today())
    db.commit()
    return {
        "activities_examined": examined,
        "tss_refreshed": refreshed,
        "load_days_updated": load_days,
        "recalc_from": earliest.isoformat() if earliest else start.isoformat(),
    }


async def execute(
    db: Session,
    job_id: str,
    params: dict[str, Any],
    *,
    garmin_client: Any = None,
    storage: Any = None,
    resume: bool = False,
) -> dict[str, Any]:
    start, end = resolve_window(params)
    # Skanning, lokal gjenfinning, rekalkulering og validering er synkrone.
    # De kjøres utenfor hendelsesløkken, slik at andre forespørsler kan fortsette.
    before = await asyncio.to_thread(scan, db, params)
    progress = {
        "phase": "local_recovery",
        "examined_days": before["examined_days"],
        "examined_activities": before["examined_activities"],
        "locally_recovered": 0,
        "fetched_from_garmin": 0,
        "actual_garmin_requests": 0,
        "calculated_values": 0,
        "stored_values": 0,
        "remaining_missing": before["missing_values"],
        "errors": 0,
    }
    update_job(db, job_id, status="processing", started_at=datetime.utcnow(), progress=progress)
    started = datetime.utcnow()
    max_runtime = int(params.get("max_runtime_seconds") or DEFAULT_MAX_RUNTIME_SECONDS)
    # En tidligere avbrutt jobb skal ikke stoppe en ny reparasjon.
    if not resume:
        dummy = type("Sync", (), {"db": db, "garmin_client": None})()
        GarminHealthSyncService(dummy).clear_stop()

    def _timed_out() -> bool:
        return (datetime.utcnow() - started).total_seconds() > max_runtime

    if _cancelled(db, job_id):
        update_job(db, job_id, status="cancelled", outcome="CANCELLED", finished_at=datetime.utcnow(), progress=progress)
        return {"outcome": "CANCELLED", "progress": progress, "garmin_calls": 0}

    local = await asyncio.to_thread(
        recover_training_effect_from_local_sources,
        db,
        data_dir=_data_dir(),
        start_date=start,
        end_date=end,
        activity_ids=params.get("activity_ids"),
        missing_only=bool(params.get("missing_only", True)),
        dry_run=False,
    )
    progress["locally_recovered"] = int(local.get("recovered_from_local_data_count") or 0) + int(
        local.get("recovered_from_fit_count") or 0
    )
    save_checkpoint(db, job_id, "local_recovery", last_date=end, status="completed", payload=progress)
    update_job(db, job_id, progress=progress)

    if _cancelled(db, job_id) or _timed_out():
        outcome = "CANCELLED" if _cancelled(db, job_id) else "PAUSED"
        update_job(db, job_id, status="stopped", outcome=outcome, finished_at=datetime.utcnow(), progress=progress)
        return {"outcome": outcome, "progress": progress, "garmin_calls": 0, "local_recovery": local}

    garmin_result: dict[str, Any] = {"skipped": True, "garmin_calls": 0, "reason": "local_only"}
    allow_garmin = bool(params.get("allow_garmin", True)) and not bool(params.get("local_only"))
    max_calls = params.get("max_garmin_calls")
    if max_calls is None:
        max_calls = DEFAULT_MAX_GARMIN_CALLS
    if allow_garmin and garmin_client is not None:
        if is_locked(db, GLOBAL_SYNC_LOCK):
            garmin_result = {
                "skipped": True,
                "garmin_calls": 0,
                "reason": "Ordinær synkronisering pågår. Garmin-etterfylling venter.",
            }
            outcome_hint = "PARTIAL_SUCCESS"
        else:
            progress["phase"] = "garmin_backfill"
            update_job(db, job_id, progress=progress)
            from ..sync_modules.performance_sync_service import PerformanceSyncService
            from ..sync_service import SyncService

            if storage is not None:
                sync = SyncService(garmin_client, storage, db)
            else:
                dummy_sync = type("Sync", (), {"db": db, "garmin_client": garmin_client, "storage": storage, "analysis_service": None})()
                dummy_sync._apply_activity_summary_metrics = (
                    lambda activity, metrics: PerformanceSyncService(dummy_sync)._apply_activity_summary_metrics(activity, metrics)
                )
                sync = dummy_sync
            service = GarminHealthSyncService(sync)
            metric_types = params.get("metric_ids")
            mapped = []
            mapping = {
                "health.heart_rate_day": "heart_rate_day",
                "health.hrv_night": "hrv_night",
                "health.sleep": "sleep_timeline",
                "health.respiration": "respiration_day",
                "health.spo2": "spo2_day",
                "health.steps": "steps",
                "health.intensity_minutes": "intensity_minutes",
                "health.stress": "stress_detail",
                "activity.aerobic_te": "aerobic_te",
                "activity.anaerobic_te": "anaerobic_te",
                "activity.garmin_training_load": "garmin_training_load",
                "activity.explicit_epoc": "explicit_epoc",
            }
            if metric_types:
                mapped = [mapping[item] for item in metric_types if item in mapping]
            garmin_result = await service.backfill(
                metric_types=mapped or list(HEALTH_METRIC_TYPES + ACTIVITY_METRIC_TYPES),
                start_date=start,
                end_date=end,
                missing_only=bool(params.get("missing_only", True)),
                local_only=False,
                max_garmin_calls=int(max_calls),
                resume=resume,
                job_id=job_id,
            )
            progress["actual_garmin_requests"] = int(garmin_result.get("actual_garmin_requests") or garmin_result.get("garmin_calls") or 0)
            progress["fetched_from_garmin"] = int(garmin_result.get("updated_values") or 0)
            outcome_hint = garmin_result.get("outcome") or "COMPLETED"
            save_checkpoint(db, job_id, "garmin_backfill", last_date=end, status=garmin_result.get("status") or "completed", payload=progress)
            if garmin_result.get("status") in {"failed", "stopped"}:
                for metric_id in ("health.hrv_night", "health.sleep", "health.heart_rate_day"):
                    record_attempt(
                        db,
                        metric_id,
                        f"{start.isoformat()}:{end.isoformat()}",
                        source="garmin",
                        outcome=garmin_result.get("outcome") or "FAILED",
                        reason_code=str(garmin_result.get("stopped_reason") or garmin_result.get("status")),
                    )
    else:
        outcome_hint = "COMPLETED"

    if _cancelled(db, job_id):
        update_job(db, job_id, status="cancelled", outcome="CANCELLED", finished_at=datetime.utcnow(), progress=progress)
        return {"outcome": "CANCELLED", "progress": progress, "garmin": garmin_result, "garmin_calls": progress["actual_garmin_requests"]}

    recalc = {"tss_refreshed": 0, "load_days_updated": 0}
    should_recalc = bool(params.get("recalculate", True)) and (
        progress["locally_recovered"]
        or progress["fetched_from_garmin"]
        or before.get("recalculations_needed")
    )
    if should_recalc and not _timed_out():
        progress["phase"] = "recalculate"
        update_job(db, job_id, progress=progress)
        recalc = await asyncio.to_thread(recalculate_derived, db, start, end, params.get("activity_ids"))
        progress["calculated_values"] = recalc["tss_refreshed"]
        progress["stored_values"] = recalc["tss_refreshed"] + recalc["load_days_updated"]
        save_checkpoint(db, job_id, "recalculate", last_date=date.today(), status="completed", payload=recalc)

    invalidate_quality_cache()
    after = await asyncio.to_thread(validate, db, params, before)
    progress["phase"] = "validate"
    progress["remaining_missing"] = after["after"]["missing_values"]
    changed_inputs = []
    if progress["locally_recovered"] or progress["fetched_from_garmin"] or recalc.get("tss_refreshed"):
        changed_inputs.append("activity.tss")
    result = {
        "before": before,
        "after": after["after"],
        "coverage_before": before.get("coverage_pct"),
        "coverage_after": after["after"].get("coverage_pct"),
        "local_recovery": local,
        "garmin": garmin_result,
        "recalculation": recalc,
        "dependency_plan": recalculation_plan(changed_inputs),
        "progress": progress,
        "garmin_calls": progress["actual_garmin_requests"],
        "outcome": outcome_hint if outcome_hint != "COMPLETED" or progress["remaining_missing"] == 0 else "PARTIAL_SUCCESS",
    }
    from .repair_service import summarize_repair_result

    result["summary"] = summarize_repair_result(result)
    if garmin_result.get("status") == "failed":
        result["outcome"] = garmin_result.get("outcome") or "FAILED"
    elif garmin_result.get("status") == "stopped":
        result["outcome"] = garmin_result.get("outcome") or "CANCELLED"
    status = "completed"
    if result["outcome"] in {"FAILED", "RATE_LIMITED", "AUTH_REQUIRED"}:
        status = "failed"
    elif result["outcome"] in {"CANCELLED", "BUDGET_EXHAUSTED", "PAUSED"}:
        status = "stopped"
    update_job(
        db,
        job_id,
        status=status,
        outcome=result["outcome"],
        progress=progress,
        result=result,
        finished_at=datetime.utcnow(),
    )
    if status == "completed":
        try:
            from ..change_hooks import record_repair

            params = {}
            job = get_job(db, job_id)
            if job is not None and isinstance(job.params, dict):
                params = job.params
            start = date.fromisoformat(params["start_date"]) if params.get("start_date") else None
            end = date.fromisoformat(params["end_date"]) if params.get("end_date") else None
            record_repair(db, job_id=job_id, start=start, end=end)
        except Exception:
            logger.exception("Kunne ikke registrere reparasjonsårsak")
    return result
