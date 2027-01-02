from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query
from pydantic import BaseModel
from datetime import date, datetime, timezone, timedelta
import logging
from sqlalchemy.orm import Session
import pytz
import asyncio
from fastapi import status
import uuid
from typing import Dict, Optional, Any, List

from ..services.garmin_client import GarminClient
from ..storage import DataStorage
from ..services.sync_service import SyncService
from ..dependencies import get_garmin_client, get_data_storage, get_db
from ..database.session import SessionLocal
from ..database.models.activity import Activity
from ..services.garmin_auth import (
    GarminAuthError,
    GarminRateLimitError,
    GarminReauthRequiredError,
)
from ..config import settings
from ..services.hrv_service import HRVService
from ..services.body_battery_service import BodyBatteryService
from ..services.sync_job_store import (
    ACTIVE_JOB_STATUSES,
    SyncInfrastructureError,
    acquire_job_slot,
    get_job as _store_get_job,
    get_sync_jobs_store,
    mark_job_processing as _store_mark_job_processing,
    set_job_phase,
)
from ..services.sync_garmin_readiness import assert_garmin_sync_ready, build_garmin_sync_status
from ..services.sync_validation import build_sync_validation_report
from ..services.sync_outcome import activity_outcome, base_result
from ..services.activity_time import local_date_from_utc

logger = logging.getLogger(__name__)
router = APIRouter()

sync_jobs = get_sync_jobs_store()

NEW_ACTIVITIES_PHASES = 4
FULL_SYNC_PHASES = 4

# Synk som konkurrerer om samme aktivitetsspor — ikke kjør samtidig
ACTIVITY_QUEUE_JOB_TYPES = frozenset({"activities_sync", "new_activities_sync"})


def _enqueue_sync_job(
    job_type: str,
    queue_message: str,
    *,
    shared_job_types: Optional[frozenset[str]] = None,
) -> tuple[str, Dict[str, Any], bool]:
    """Atomisk deduplisering + global sync-lås. Returnerer (job_id, job, reused)."""
    try:
        return acquire_job_slot(
            job_type,
            queue_message,
            shared_job_types=shared_job_types,
        )
    except SyncInfrastructureError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _mark_job_processing(job_id: str, message: Optional[str] = None, phase: Optional[int] = None, total_phases: Optional[int] = None):
    _store_mark_job_processing(job_id, message)
    if phase is not None and total_phases is not None and message:
        set_job_phase(job_id, phase, total_phases, message)


def _completed_job_response(message: str, job_id: str) -> Dict[str, Any]:
    job = get_sync_jobs_store().get(job_id, {})
    return {
        "message": message,
        "job_id": job_id,
        "status": job.get("status", "queued"),
        "job_type": job.get("job_type"),
        "reused_existing_job": False,
    }


def _existing_job_response(message: str, job_id: str, job: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "message": message,
        "job_id": job_id,
        "status": job.get("status", "unknown"),
        "job_type": job.get("job_type"),
        "reused_existing_job": True,
    }

class SyncRequest(BaseModel):
    start_date: date
    end_date: date
    ignore_sync_state: Optional[bool] = False
    fit_download_mode: Optional[str] = "chunked"  # "auto" | "chunked"
    list_only: Optional[bool] = False  # Kun aktivitetsliste, uten FIT/helsedata

def _job_sync_run_id(job_id: str) -> Optional[int]:
    job = sync_jobs.get(job_id) or {}
    run_id = job.get("sync_run_id")
    try:
        return int(run_id) if run_id is not None else None
    except (TypeError, ValueError):
        return None


async def run_activity_sync_with_fit_data(job_id: str, garmin_client: GarminClient, storage: DataStorage, start_date: datetime, end_date: datetime, force_refresh_recent: bool = False, fit_data_limit: int = 100, ignore_sync_state: bool = False, fit_download_mode: str = "chunked"):
    """Kjører aktivitetssynkronisering i bakgrunnen med automatisk FIT-data nedlasting."""
    db_session = None
    try:
        _mark_job_processing(job_id, "Synkroniserer aktiviteter med FIT-data...")
        db_session = SessionLocal()
        sync_service = SyncService(garmin_client, storage, db_session)
        result = await sync_service.sync_activities_with_fit_data(
            start_date,
            end_date,
            force_refresh_recent,
            fit_data_limit,
            ignore_sync_state,
            fit_download_mode,
            sync_run_id=_job_sync_run_id(job_id),
        )
        await _finalize_sync_job(job_id, result, storage, start_date, end_date)
    except Exception as e:
        logger.critical(f"Feil i utvidet aktivitetssynk (jobb {job_id}): {e}", exc_info=True)
        sync_jobs[job_id].update({"status": "failed", "error": str(e), "end_time": datetime.now(timezone.utc)})
    finally:
        if db_session:
            db_session.close()

async def run_activity_sync(
    job_id: str,
    garmin_client: GarminClient,
    storage: DataStorage,
    start_date: datetime,
    end_date: datetime,
    ignore_sync_state: bool = False,
    skip_fit_download: bool = False,
):
    """Kjører aktivitetssynkronisering i bakgrunnen."""
    db_session = None
    try:
        label = "Synkroniserer aktivitetsliste..." if skip_fit_download else "Synkroniserer aktiviteter..."
        _mark_job_processing(job_id, label)
        db_session = SessionLocal()
        sync_service = SyncService(garmin_client, storage, db_session)
        result = await sync_service.sync_activities(
            start_date,
            end_date,
            ignore_sync_state=ignore_sync_state,
            skip_fit_download=skip_fit_download,
            sync_run_id=_job_sync_run_id(job_id),
        )
        await _finalize_sync_job(job_id, result, storage, start_date, end_date)
    except Exception as e:
        logger.critical(f"Feil i aktivitetssynk (jobb {job_id}): {e}", exc_info=True)
        sync_jobs[job_id].update({"status": "failed", "error": str(e), "end_time": datetime.now(timezone.utc)})
    finally:
        if db_session:
            db_session.close()

async def run_activity_sync_with_force(job_id: str, garmin_client: GarminClient, storage: DataStorage, start_date: datetime, end_date: datetime, force_refresh_recent: bool):
    """Kjører aktivitetssynkronisering i bakgrunnen med mulighet for force refresh av nylige data."""
    db_session = None
    try:
        _mark_job_processing(job_id, "Synkroniserer aktiviteter (force refresh)...")
        db_session = SessionLocal()
        sync_service = SyncService(garmin_client, storage, db_session)
        result = await sync_service.sync_activities(
            start_date,
            end_date,
            force_refresh_recent,
            sync_run_id=_job_sync_run_id(job_id),
        )
        await _finalize_sync_job(job_id, result, storage, start_date, end_date)
    except Exception as e:
        logger.critical(f"Feil i aktivitetssynk (jobb {job_id}): {e}", exc_info=True)
        sync_jobs[job_id].update({"status": "failed", "error": str(e), "end_time": datetime.now(timezone.utc)})
    finally:
        if db_session:
            db_session.close()

async def run_health_sync(job_id: str, garmin_client: GarminClient, storage: DataStorage, start_date: datetime, end_date: datetime):
    """Kjører helsedatasynkronisering i bakgrunnen."""
    db_session = None
    try:
        _mark_job_processing(job_id, "Synkroniserer helsedata...")
        db_session = SessionLocal()
        sync_service = SyncService(garmin_client, storage, db_session)
        await sync_service.sync_health_data(start_date, end_date)
        from ..services.change_hooks import record_health_sync
        record_health_sync(db_session, start_date.date(), end_date.date(), source_ref=job_id)
        sync_jobs[job_id].update({"status": "completed", "result": "OK", "end_time": datetime.now(timezone.utc)})
    except Exception as e:
        logger.critical(f"Feil i helsesynk (jobb {job_id}): {e}", exc_info=True)
        sync_jobs[job_id].update({"status": "failed", "error": str(e), "end_time": datetime.now(timezone.utc)})
    finally:
        if db_session:
            db_session.close()

async def run_health_sync_with_force(job_id: str, garmin_client: GarminClient, storage: DataStorage, start_date: datetime, end_date: datetime, force_refresh_recent: bool):
    """Kjører helsedatasynkronisering i bakgrunnen med mulighet for force refresh av nylige data."""
    db_session = None
    try:
        _mark_job_processing(job_id, "Synkroniserer helsedata (force refresh)...")
        db_session = SessionLocal()
        sync_service = SyncService(garmin_client, storage, db_session)
        await sync_service.sync_health_data(start_date, end_date, force_refresh_recent)
        from ..services.change_hooks import record_health_sync
        record_health_sync(db_session, start_date.date(), end_date.date(), source_ref=job_id)
        sync_jobs[job_id].update({"status": "completed", "result": "OK", "end_time": datetime.now(timezone.utc)})
    except Exception as e:
        logger.critical(f"Feil i helsesynk (jobb {job_id}): {e}", exc_info=True)
        sync_jobs[job_id].update({"status": "failed", "error": str(e), "end_time": datetime.now(timezone.utc)})
    finally:
        if db_session:
            db_session.close()

async def run_garmin_performance_metrics_sync(
    job_id: str,
    garmin_client: GarminClient,
    storage: DataStorage,
    start_date: datetime,
    end_date: datetime,
    force_refresh_recent: bool = False,
    ignore_sync_state: bool = False,
):
    """Kjører synk av dagsbaserte Garmin performance-metrikker i bakgrunnen."""
    db_session = None
    try:
        _mark_job_processing(job_id, "Synkroniserer Garmin performance metrics...")
        db_session = SessionLocal()
        sync_service = SyncService(garmin_client, storage, db_session)
        result = await sync_service.sync_garmin_performance_metrics(
            start_date,
            end_date,
            force_refresh_recent=force_refresh_recent,
            ignore_sync_state=ignore_sync_state,
        )
        sync_jobs[job_id].update({"status": "completed", "result": result, "end_time": datetime.now(timezone.utc)})
    except Exception as e:
        logger.critical(f"Feil i Garmin performance metrics-synk (jobb {job_id}): {e}", exc_info=True)
        sync_jobs[job_id].update({"status": "failed", "error": str(e), "end_time": datetime.now(timezone.utc)})
    finally:
        if db_session:
            db_session.close()

async def run_fit_data_download(job_id: str, garmin_client: GarminClient, storage: DataStorage, activity_ids: list = None, limit: int = None):
    """Kjører FIT-data nedlasting i bakgrunnen."""
    db_session = None
    try:
        _mark_job_processing(job_id, "Laster ned FIT-data...")
        db_session = SessionLocal()
        sync_service = SyncService(garmin_client, storage, db_session)
        result = await sync_service.download_fit_data_for_activities(activity_ids, limit)
        sync_jobs[job_id].update({"status": "completed", "result": result, "end_time": datetime.now(timezone.utc)})
    except Exception as e:
        logger.critical(f"Feil i FIT-data nedlasting (jobb {job_id}): {e}", exc_info=True)
        sync_jobs[job_id].update({"status": "failed", "error": str(e), "end_time": datetime.now(timezone.utc)})
    finally:
        if db_session:
            db_session.close()

async def run_training_effect_refresh(job_id: str, garmin_client: GarminClient, storage: DataStorage, force: bool = False):
    """Kjører Training Effect-henting for aktiviteter som mangler eller har 0."""
    db_session = None
    try:
        _mark_job_processing(job_id, "Synkroniserer Training Effect...")
        db_session = SessionLocal()
        sync_service = SyncService(garmin_client, storage, db_session)
        result = await sync_service.sync_training_effect_for_missing(force=force)
        sync_jobs[job_id].update({"status": "completed", "result": result, "end_time": datetime.now(timezone.utc)})
    except Exception as e:
        logger.critical(f"Feil i Training Effect refresh (jobb {job_id}): {e}", exc_info=True)
        sync_jobs[job_id].update({"status": "failed", "error": str(e), "end_time": datetime.now(timezone.utc)})
    finally:
        if db_session:
            db_session.close()

async def run_fit_data_download_period(job_id: str, garmin_client: GarminClient, storage: DataStorage, start_date: datetime, end_date: datetime):
    """Kjører FIT-data nedlasting for en periode i bakgrunnen."""
    db_session = None
    try:
        _mark_job_processing(job_id, "Laster ned FIT-data for periode...")
        db_session = SessionLocal()
        sync_service = SyncService(garmin_client, storage, db_session)
        result = await sync_service.download_fit_data_for_period(start_date, end_date)
        sync_jobs[job_id].update({"status": "completed", "result": result, "end_time": datetime.now(timezone.utc)})
    except Exception as e:
        logger.critical(f"Feil i FIT-data nedlasting for periode (jobb {job_id}): {e}", exc_info=True)
        sync_jobs[job_id].update({"status": "failed", "error": str(e), "end_time": datetime.now(timezone.utc)})
    finally:
        if db_session:
            db_session.close()

def _dt_to_iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _activity_ids_from_sync_result(activity_result: dict) -> list[str]:
    sync_part = base_result(activity_result)
    ids = list(sync_part.get("activity_ids") or []) + list(sync_part.get("updated_activity_ids") or [])
    return list(dict.fromkeys(str(aid) for aid in ids))


async def _finalize_sync_job(
    job_id: str,
    combined_result: dict,
    storage: DataStorage,
    start_date: datetime,
    end_date: datetime,
) -> None:
    activity_ids = _activity_ids_from_sync_result(combined_result)
    outcome = activity_outcome(combined_result)
    combined_result.update(outcome)

    def validate():
        with SessionLocal() as db:
            return build_sync_validation_report(db, storage, start_date, end_date, activity_ids)

    try:
        validation = await asyncio.to_thread(validate)
    except Exception:
        logger.exception("Kontroll av synkresultatet feilet")
        validation = {"summary_text": "Kunne ikke kontrollere datadekningen.", "available": False}
        if outcome["base_sync_success"]:
            outcome["sync_status"] = "PARTIAL_SUCCESS"
            combined_result.update(outcome)
    validation.update(outcome)
    combined_result["validation"] = validation
    combined_result["synced_activity_ids"] = activity_ids
    ok = outcome["base_sync_success"]
    sync_jobs[job_id].update({
        "status": "completed" if ok else "failed",
        "error": None if ok else outcome["message"],
        "result": combined_result,
        "end_time": datetime.now(timezone.utc),
        "message": outcome["message"],
        "progress": {
            "phase": combined_result.get("_total_phases", 1),
            "total_phases": combined_result.get("_total_phases", 1),
            "percent": 100,
            "label": "Delvis fullført" if outcome["sync_status"] == "PARTIAL_SUCCESS" else "Fullført",
        } if ok else None,
    })
    if ok:
        asyncio.create_task(_schedule_post_sync_repair(activity_ids, start_date, end_date, storage))


async def _schedule_post_sync_repair(activity_ids, start_date, end_date, storage) -> None:
    """Lokal reparasjon etter synk. Starter ikke en ny reparasjon hvis én allerede kjører."""
    from ..services.data_repair.repair_repository import active_job
    from ..services.data_repair.repair_service import DataRepairService

    db = SessionLocal()
    try:
        if active_job(db) is not None:
            return
        from ..main import app
        from ..services.sync_lock_service import GLOBAL_SYNC_LOCK, is_locked

        garmin_client = getattr(app.state, "garmin_client", None)
        lock_held = is_locked(db, GLOBAL_SYNC_LOCK)
        service = DataRepairService(db, garmin_client=None if lock_held else garmin_client, storage=storage)
        started = service.start({
            "start_date": start_date.date().isoformat() if hasattr(start_date, "date") else str(start_date)[:10],
            "end_date": end_date.date().isoformat() if hasattr(end_date, "date") else str(end_date)[:10],
            "activity_ids": activity_ids or None,
            "local_only": lock_held or garmin_client is None,
            "allow_garmin": not lock_held and garmin_client is not None,
            "max_garmin_calls": 20,
            "recalculate": True,
            "mode": "post_sync",
        })
        if not started.get("reused"):
            job_id = started["job_id"]

            worker = SessionLocal()
            try:
                worker_service = DataRepairService(
                    worker,
                    garmin_client=None if lock_held else garmin_client,
                    storage=storage,
                )
                await worker_service.execute_job(job_id)
            finally:
                worker.close()
    except Exception:
        logger.exception("Etterfølgende datareparasjon feilet")
    finally:
        db.close()


@router.get("/garmin-status")
async def get_garmin_sync_status(
    garmin_client: GarminClient = Depends(get_garmin_client),
):
    """Garmin-konfigurasjon og auth-status for synkroniseringssiden."""
    return build_garmin_sync_status(garmin_client)


@router.get("/last")
def get_last_successful_sync(db: Session = Depends(get_db)):
    """Sist vellykkede Garmin-synkronisering. Leser bare lokale lagrede tider."""
    from ..services.last_sync_service import last_sync_payload

    return last_sync_payload(db)


@router.get("/status/{job_id}")
def get_sync_status(job_id: str):
    """Henter status for en spesifikk bakgrunnsjobb."""
    job = _store_get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Fant ikke synkroniseringen.")
    return {
        "job_id": job_id,
        "job_type": job.get("job_type"),
        "status": job.get("status"),
        "is_active": job.get("status") in ACTIVE_JOB_STATUSES,
        "message": job.get("message"),
        "progress": job.get("progress"),
        "created_at": _dt_to_iso(job.get("created_at")),
        "start_time": _dt_to_iso(job.get("start_time")),
        "end_time": _dt_to_iso(job.get("end_time")),
        "result": job.get("result"),
        "error": job.get("error"),
        "sync_run_id": job.get("sync_run_id"),
    }


@router.get("/runs")
def list_sync_runs(
    limit: int = Query(50, ge=1, le=200),
    job_type: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """List siste SyncRun-rader (audit/statistikk)."""
    from ..database.models.sync_run import SyncRun

    query = db.query(SyncRun).order_by(SyncRun.id.desc())
    if job_type:
        query = query.filter(SyncRun.job_type == job_type)
    rows = query.limit(limit).all()
    return [
        {
            "id": row.id,
            "job_id": row.job_id,
            "job_type": row.job_type,
            "status": row.status,
            "started_at": _dt_to_iso(row.started_at),
            "completed_at": _dt_to_iso(row.completed_at),
            "inserted": row.inserted,
            "updated": row.updated,
            "skipped": row.skipped,
            "failed": row.failed,
            "last_error": row.last_error,
            "checkpoint": row.checkpoint,
            "code_version": row.code_version,
        }
        for row in rows
    ]


@router.get("/lock")
def get_sync_lock_status(db: Session = Depends(get_db)):
    """Vis status for global synk-lås."""
    from ..services.sync_lock_service import GLOBAL_SYNC_LOCK, get_lock, is_locked

    row = get_lock(db, GLOBAL_SYNC_LOCK)
    if row is None:
        return {"lock_name": GLOBAL_SYNC_LOCK, "locked": False, "owner": None}
    return {
        "lock_name": row.lock_name,
        "locked": is_locked(db, GLOBAL_SYNC_LOCK),
        "owner": row.owner,
        "heartbeat": _dt_to_iso(row.heartbeat),
        "expires": _dt_to_iso(row.expires),
    }

@router.post("/sync/database", status_code=200)
async def trigger_db_sync(
    storage: DataStorage = Depends(get_data_storage),
    db: Session = Depends(get_db)
):
    """
    Synkroniserer data fra lokale JSON-filer til databasen.
    """
    # GarminClient er ikke nødvendig her, så vi kan sette den til None
    sync_service = SyncService(garmin_client=None, storage=storage, db_session=db)
    result = await sync_service.sync_json_to_db()
    return result

@router.post("/activities", status_code=202)
async def trigger_activity_sync(
    request: SyncRequest,
    background_tasks: BackgroundTasks,
    storage: DataStorage = Depends(get_data_storage),
    garmin_client: GarminClient = Depends(get_garmin_client)
):
    """Starter synkronisering av aktiviteter for en gitt periode med automatisk FIT-data nedlasting og force refresh for nylige aktiviteter."""
    start_datetime = datetime.combine(request.start_date, datetime.min.time(), tzinfo=timezone.utc)
    end_datetime = datetime.combine(request.end_date, datetime.max.time(), tzinfo=timezone.utc)
    
    job_id, job, reused = _enqueue_sync_job(
        "activities_sync",
        "Aktivitetssynk er køet.",
        shared_job_types=ACTIVITY_QUEUE_JOB_TYPES,
    )
    if reused:
        return _existing_job_response(
            "Aktivitetssynk er allerede i gang. Returnerer eksisterende jobb.",
            job_id,
            job,
        )
    if request.list_only:
        background_tasks.add_task(
            run_activity_sync,
            job_id,
            garmin_client,
            storage,
            start_datetime,
            end_datetime,
            request.ignore_sync_state,
            True,
        )
        return _completed_job_response(
            "Synkronisering av aktivitetsliste startet (uten FIT-nedlasting).",
            job_id,
        )
    # Bruk force_refresh_recent=True for å sikre at nylige aktiviteter oppdateres
    background_tasks.add_task(
        run_activity_sync_with_fit_data,
        job_id,
        garmin_client,
        storage,
        start_datetime,
        end_datetime,
        True,  # force_refresh_recent
        100,   # fit_data_limit
        request.ignore_sync_state,
        request.fit_download_mode or "chunked",
    )
    
    return _completed_job_response(
        "Synkronisering av aktiviteter startet (inkluderer automatisk FIT-data nedlasting og force refresh for nylige aktiviteter).",
        job_id,
    )

@router.post("/activities/historical", status_code=202)
async def trigger_activity_sync_historical(
    start_date: date = Query(..., description="Startdato (YYYY-MM-DD)"),
    end_date: date = Query(..., description="Sluttdato (YYYY-MM-DD)"),
    background_tasks: BackgroundTasks = None,
    storage: DataStorage = Depends(get_data_storage),
    garmin_client: GarminClient = Depends(get_garmin_client)
):
    """Starter synkronisering for en gitt periode med ignore_sync_state=true og chunket FIT.
    Dette gjør det enkelt å trigge fra frontend uten JSON-body."""
    start_datetime = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc)
    end_datetime = datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc)

    job_id, job, reused = _enqueue_sync_job(
        "activities_sync",
        "Historisk aktivitetssynk er køet.",
        shared_job_types=ACTIVITY_QUEUE_JOB_TYPES,
    )
    if reused:
        return _existing_job_response(
            "Historisk aktivitetssynk er allerede i gang. Returnerer eksisterende jobb.",
            job_id,
            job,
        )

    background_tasks.add_task(
        run_activity_sync_with_fit_data,
        job_id,
        garmin_client,
        storage,
        start_datetime,
        end_datetime,
        True,      # force_refresh_recent
        150,       # fit_data_limit
        True,      # ignore_sync_state
        "chunked"  # fit_download_mode
    )

    return _completed_job_response("Historisk synkronisering startet (ignore_sync_state, chunked FIT)", job_id)


@router.post("/fit-data/download/missing", status_code=202)
async def trigger_missing_fit_download(
    background_tasks: BackgroundTasks,
    storage: DataStorage = Depends(get_data_storage),
    garmin_client: GarminClient = Depends(get_garmin_client),
    limit: int = Query(50, ge=1, le=500, description="Maks antall manglende aktiviteter per kjøring")
):
    """Fortsetter nedlasting av manglende FIT-data i batcher."""
    job_id, job, reused = _enqueue_sync_job(
        "fit_download",
        "FIT-nedlasting (manglende) er køet.",
    )
    if reused:
        return _existing_job_response(
            "FIT-nedlasting er allerede i gang. Returnerer eksisterende jobb.",
            job_id,
            job,
        )

    async def _run_missing_fit_job():
        db_session = None
        try:
            _mark_job_processing(job_id, "Laster ned manglende FIT-data...")
            db_session = SessionLocal()
            sync_service = SyncService(garmin_client, storage, db_session)
            result = await sync_service.download_fit_data_for_activities(limit=limit)
            sync_jobs[job_id].update({"status": "completed", "result": result, "end_time": datetime.now(timezone.utc)})
        except Exception as e:
            logger.critical(f"Feil i missing FIT-jobb {job_id}: {e}", exc_info=True)
            sync_jobs[job_id].update({"status": "failed", "error": str(e), "end_time": datetime.now(timezone.utc)})
        finally:
            if db_session:
                db_session.close()

    background_tasks.add_task(_run_missing_fit_job)
    res = _completed_job_response("Nedlasting av manglende FIT-data startet", job_id)
    res["limit"] = limit
    return res

@router.post("/activities/recent", status_code=202)
async def trigger_recent_activity_sync(
    background_tasks: BackgroundTasks,
    storage: DataStorage = Depends(get_data_storage),
    garmin_client: GarminClient = Depends(get_garmin_client)
):
    """Starter synkronisering av aktiviteter for de siste 30 dagene med force refresh og automatisk FIT-data nedlasting."""
    end_datetime = datetime.now(timezone.utc)
    start_datetime = (end_datetime - timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)
    
    job_id, job, reused = _enqueue_sync_job(
        "activities_sync",
        "Synk av nye aktiviteter er køet.",
        shared_job_types=ACTIVITY_QUEUE_JOB_TYPES,
    )
    if reused:
        return _existing_job_response(
            "Aktivitetssynk er allerede i gang. Returnerer eksisterende jobb.",
            job_id,
            job,
        )
    background_tasks.add_task(
        run_activity_sync_with_fit_data,
        job_id,
        garmin_client,
        storage,
        start_datetime,
        end_datetime,
        True,   # force_refresh_recent
        150,    # fit_data_limit
        False,  # ignore_sync_state
        "chunked",  # fit_download_mode
    )
    
    return _completed_job_response(
        "Synkronisering av siste 30 dagers aktiviteter startet (med force refresh og automatisk FIT-data nedlasting).",
        job_id,
    )

@router.post("/health", status_code=202)
async def trigger_health_sync(
    request: SyncRequest,
    background_tasks: BackgroundTasks,
    storage: DataStorage = Depends(get_data_storage),
    garmin_client: GarminClient = Depends(get_garmin_client)
):
    """Starter synkronisering av helsedata for en gitt periode."""
    start_datetime = datetime.combine(request.start_date, datetime.min.time(), tzinfo=timezone.utc)
    end_datetime = datetime.combine(request.end_date, datetime.max.time(), tzinfo=timezone.utc)

    job_id, job, reused = _enqueue_sync_job(
        "health_sync",
        "Helsesynk er køet.",
    )
    if reused:
        return _existing_job_response(
            "Helsesynk er allerede i gang. Returnerer eksisterende jobb.",
            job_id,
            job,
        )
    background_tasks.add_task(run_health_sync, job_id, garmin_client, storage, start_datetime, end_datetime)
    
    return _completed_job_response("Synkronisering av helsedata startet.", job_id)

@router.post("/health/recent", status_code=202)
async def trigger_recent_health_sync(
    background_tasks: BackgroundTasks,
    storage: DataStorage = Depends(get_data_storage),
    garmin_client: GarminClient = Depends(get_garmin_client)
):
    """Starter synkronisering av helsedata for de siste 90 dagene med force refresh for siste 30 dager."""
    end_datetime = datetime.now(timezone.utc)
    start_datetime = end_datetime - timedelta(days=90)
    
    job_id, job, reused = _enqueue_sync_job(
        "health_sync",
        "Helsesynk (recent) er køet.",
    )
    if reused:
        return _existing_job_response(
            "Helsesynk er allerede i gang. Returnerer eksisterende jobb.",
            job_id,
            job,
        )
    background_tasks.add_task(run_health_sync_with_force, job_id, garmin_client, storage, start_datetime, end_datetime, True)
    
    return _completed_job_response(
        "Synkronisering av siste 90 dagers helsedata startet (med force refresh for siste 2 dager).",
        job_id,
    )

@router.post("/garmin-performance", status_code=202)
async def trigger_garmin_performance_metrics_sync(
    request: SyncRequest,
    background_tasks: BackgroundTasks,
    storage: DataStorage = Depends(get_data_storage),
    garmin_client: GarminClient = Depends(get_garmin_client)
):
    """Starter synkronisering av Garmin VO2max/status/load/endurance/hill-metrikker."""
    start_datetime = datetime.combine(request.start_date, datetime.min.time(), tzinfo=timezone.utc)
    end_datetime = datetime.combine(request.end_date, datetime.max.time(), tzinfo=timezone.utc)

    job_id, job, reused = _enqueue_sync_job(
        "garmin_performance_metrics_sync",
        "Garmin performance metrics-synk er køet.",
    )
    if reused:
        return _existing_job_response(
            "Garmin performance metrics-synk er allerede i gang. Returnerer eksisterende jobb.",
            job_id,
            job,
        )
    background_tasks.add_task(
        run_garmin_performance_metrics_sync,
        job_id,
        garmin_client,
        storage,
        start_datetime,
        end_datetime,
        True,
        request.ignore_sync_state,
    )
    return _completed_job_response("Synkronisering av Garmin performance metrics startet.", job_id)

@router.post("/garmin-performance/recent", status_code=202)
async def trigger_recent_garmin_performance_metrics_sync(
    background_tasks: BackgroundTasks,
    storage: DataStorage = Depends(get_data_storage),
    garmin_client: GarminClient = Depends(get_garmin_client)
):
    """Starter synkronisering av Garmin performance metrics for de siste 90 dagene."""
    end_datetime = datetime.now(timezone.utc)
    start_datetime = end_datetime - timedelta(days=90)

    job_id, job, reused = _enqueue_sync_job(
        "garmin_performance_metrics_sync",
        "Garmin performance metrics recent-synk er køet.",
    )
    if reused:
        return _existing_job_response(
            "Garmin performance metrics-synk er allerede i gang. Returnerer eksisterende jobb.",
            job_id,
            job,
        )
    background_tasks.add_task(
        run_garmin_performance_metrics_sync,
        job_id,
        garmin_client,
        storage,
        start_datetime,
        end_datetime,
        True,
        False,
    )
    return _completed_job_response("Synkronisering av siste 90 dagers Garmin performance metrics startet.", job_id)

@router.post("/fit-data/download", status_code=202)
async def trigger_fit_data_download(
    background_tasks: BackgroundTasks,
    limit: int = 50,
    storage: DataStorage = Depends(get_data_storage),
    garmin_client: GarminClient = Depends(get_garmin_client)
):
    """Starter nedlasting av FIT-data for aktiviteter som mangler detaljerte data."""
    job_id, job, reused = _enqueue_sync_job(
        "fit_download",
        "FIT-nedlasting er køet.",
    )
    if reused:
        return _existing_job_response(
            "FIT-nedlasting er allerede i gang. Returnerer eksisterende jobb.",
            job_id,
            job,
        )
    background_tasks.add_task(run_fit_data_download, job_id, garmin_client, storage, None, limit)
    
    return _completed_job_response(f"FIT-data nedlasting startet for opptil {limit} aktiviteter.", job_id)

@router.post("/fit-data/download/period", status_code=202)
async def trigger_fit_data_download_period_endpoint(
    request: SyncRequest,
    background_tasks: BackgroundTasks,
    storage: DataStorage = Depends(get_data_storage),
    garmin_client: GarminClient = Depends(get_garmin_client)
):
    """Starter nedlasting av FIT-data for en spesifikk periode."""
    start_datetime = datetime.combine(request.start_date, datetime.min.time(), tzinfo=timezone.utc)
    end_datetime = datetime.combine(request.end_date, datetime.max.time(), tzinfo=timezone.utc)

    job_id, job, reused = _enqueue_sync_job(
        "fit_download",
        "FIT-periode-nedlasting er køet.",
    )
    if reused:
        return _existing_job_response(
            "FIT-nedlasting er allerede i gang. Returnerer eksisterende jobb.",
            job_id,
            job,
        )
    background_tasks.add_task(run_fit_data_download_period, job_id, garmin_client, storage, start_datetime, end_datetime)
    
    return _completed_job_response(
        f"FIT-data nedlasting for periode {request.start_date} til {request.end_date} startet.",
        job_id,
    )

@router.post("/training-effect/refresh", status_code=202)
async def trigger_training_effect_refresh(
    background_tasks: BackgroundTasks,
    force: bool = Query(False, description="Oppdater ALLE aktiviteter (også de med verdier)"),
    storage: DataStorage = Depends(get_data_storage),
    garmin_client: GarminClient = Depends(get_garmin_client),
):
    """Henter aerob/anaerob effekt fra Garmin for aktiviteter som mangler eller viser 0."""
    job_id, job, reused = _enqueue_sync_job(
        "training_effect_sync",
        "Training Effect-synk er køet.",
    )
    if reused:
        return _existing_job_response(
            "Training Effect-synk er allerede i gang. Returnerer eksisterende jobb.",
            job_id,
            job,
        )
    background_tasks.add_task(run_training_effect_refresh, job_id, garmin_client, storage, force)
    msg = "Henter Training Effect for aktiviteter som mangler eller har 0."
    if force:
        msg = "Henter Training Effect for ALLE aktiviteter (force)."
    return _completed_job_response(msg, job_id)

@router.post("/sync/historical/{start_year}")
async def sync_historical_data(
    start_year: int, 
    garmin_client: GarminClient = Depends(get_garmin_client),
    storage: DataStorage = Depends(get_data_storage)
):
    """Start synkronisering av historiske data (aktiviteter) fra et gitt år."""
    try:
        if start_year < 2010 or start_year > datetime.now().year:
            raise HTTPException(
                status_code=400,
                detail=f"Start-år må være mellom 2010 og {datetime.now().year}"
            )
        
        logger.info(f"Starter historisk datasynkroniseringsjobb for år {start_year} via API-endepunkt.")

        sync_result = await garmin_client.sync_historical_data(start_year)

        activities_to_save = sync_result.get("all_activities", [])


        if activities_to_save:
            logger.info(f"Lagrer {len(activities_to_save)} aktiviteter fra historisk synkronisering for {start_year}.")
            storage.save_activities(activities_to_save)
        else:
            logger.info(f"Ingen nye aktiviteter å lagre fra historisk synkronisering for {start_year}.")



        response_stats = {
            "year": sync_result.get("year"),
            "total_activities_synced": sync_result.get("total_activities_synced"),

        }

        logger.info(f"Historisk datasynkroniseringsjobb for år {start_year} fullført. Statistikk: {response_stats}")
        return {
            "message": f"Synkronisering for {start_year} fullført",
            "statistics": response_stats
        }

    except AttributeError as ae: 
        logger.error(f"Metoden sync_historical_data mangler sannsynligvis i GarminClient: {ae}", exc_info=True)
        raise HTTPException(status_code=501, detail="Funksjonalitet for historisk synkronisering er ikke korrekt implementert i klienten.")
    except GarminRateLimitError as ge:
        logger.error(f"Garmin rate limit under historisk synkronisering for {start_year}: {ge}", exc_info=True)
        raise HTTPException(
            status_code=429,
            detail="For mange forespørsler til Garmin Connect under historisk synk. Vennligst vent og prøv igjen."
        )
    except GarminReauthRequiredError as ge:
        logger.error(f"Garmin krever ny innlogging under historisk synk for {start_year}: {ge}", exc_info=True)
        raise HTTPException(status_code=503, detail=f"Garmin krever ny innlogging: {str(ge)}")
    except GarminAuthError as ge:
        logger.error(f"Garmin API feil under historisk synkronisering for {start_year}: {ge}", exc_info=True)
        raise HTTPException(status_code=503, detail=f"Feil ved kommunikasjon med Garmin Connect under historisk synk: {str(ge)}")
    except Exception as e:
        logger.error(f"Uventet feil under historisk synkronisering for {start_year}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"En intern feil oppstod under historisk synkronisering: {str(e)}")

@router.post("/sync-json-to-db", status_code=status.HTTP_200_OK)
async def sync_json_to_db_endpoint(db: Session = Depends(get_db)):
    """
    Et endepunkt for manuelt å trigge synkronisering fra JSON-filer til databasen.
    """
    # Denne funksjonen er nå mindre relevant, men beholdes for eventuell fremtidig bruk.
    sync_service = SyncService(None, get_data_storage(), db) # GarminClient er ikke nødvendig her
    result = await sync_service.sync_json_to_db()
    return result

async def run_full_sync(job_id: str, garmin_client: GarminClient, storage: DataStorage, start_date: datetime, end_date: datetime, ignore_sync_state: bool = False):
    """Kjører full synkronisering av alle data i bakgrunnen.
    
    Aktiviteter og FIT-data synkroniseres fra start_date.
    Helsedata (HRV, Body Battery, Training Effect) begrenses til 2020 eller senere.
    """
    db_session = None
    try:
        _mark_job_processing(
            job_id,
            "Steg 1/4: Aktiviteter, FIT, helse og TE…",
            phase=0,
            total_phases=FULL_SYNC_PHASES,
        )

        db_session = SessionLocal()
        sync_service = SyncService(garmin_client, storage, db_session)
        
        # Begrens helsedata, HRV og Body Battery til 2020 eller senere
        # (Aktiviteter og FIT-data kan gå tilbake til 2008)
        health_data_cutoff = datetime(2020, 1, 1, tzinfo=timezone.utc)
        health_start_date = max(start_date, health_data_cutoff)
        
        if start_date < health_data_cutoff:
            logger.info(f"Full sync: Aktiviteter fra {start_date.date()}, helsedata fra {health_start_date.date()}")
        
        activity_result = await sync_service.sync_activities_with_fit_data(
            start_date, 
            end_date,
            force_refresh_recent=True,
            fit_data_limit=150,
            ignore_sync_state=ignore_sync_state,
            fit_download_mode="chunked",
            sync_run_id=_job_sync_run_id(job_id),
        )

        if not activity_outcome(activity_result)["base_sync_success"]:
            await _finalize_sync_job(job_id, {"activities": activity_result}, storage, start_date, end_date)
            return
        set_job_phase(job_id, 1, FULL_SYNC_PHASES, "Steg 2/4: Prestasjonsdata fra Garmin…")
        performance_result = await sync_service.sync_garmin_performance_metrics(
            health_start_date,
            end_date,
            force_refresh_recent=True,
            ignore_sync_state=ignore_sync_state,
        )

        set_job_phase(job_id, 2, FULL_SYNC_PHASES, "Steg 3/4: HRV til database…")
        hrv_result = await asyncio.to_thread(_store_hrv, storage, health_start_date, end_date)
        body_battery_result = {"message": "Allerede synket via helsedata i steg 1"}

        # Aktivitetssynken har allerede beregnet endrede økter i isolerte prosesser.
        set_job_phase(job_id, 3, FULL_SYNC_PHASES, "Steg 4/4: Kontrollerer synkroniseringen…")
        combined_result = {
            "_total_phases": FULL_SYNC_PHASES,
            "activities": activity_result,
            "garmin_performance_metrics": performance_result,
            "hrv_sync": hrv_result,
            "body_battery_sync": body_battery_result,
            "message": "Full synkronisering fullført",
        }
        await _finalize_sync_job(job_id, combined_result, storage, start_date, end_date)
        logger.info(f"Full synkronisering fullført for jobb {job_id}")
        
    except Exception as e:
        logger.critical(f"Feil i full synkronisering (jobb {job_id}): {e}", exc_info=True)
        sync_jobs[job_id].update({
            "status": "failed", 
            "error": str(e), 
            "end_time": datetime.now(timezone.utc)
        })
    finally:
        if db_session:
            db_session.close()

def _store_hrv(storage: DataStorage, start_date: datetime, end_date: datetime):
    with SessionLocal() as db:
        return HRVService(storage).sync_hrv_data_to_database(
            db, start_date.date().isoformat(), end_date.date().isoformat()
        )


def run_calculations_and_caching(job_id: str, db_session: Session, start_date: datetime, end_date: datetime, storage: DataStorage):
    """Kjører alle nødvendige beregninger og caching for raskere datahenting."""
    try:
        from ..services.power_service import PowerService
        from ..services.training_stress_service import persist_activity_load
        from sqlalchemy.orm import defer
        
        # 1. Beregn power for alle løpeaktiviteter i perioden
        sync_jobs[job_id]["message"] = "Beregner power for løpeaktiviteter..."
        power_service = PowerService(storage)
        
        # Hent løpeaktiviteter i perioden som mangler power
        from sqlalchemy import and_
        from ..database.models.activity import Activity
        from ..utils.activity_filters import apply_running_activity_filter
        
        running_activities = apply_running_activity_filter(
            db_session.query(Activity.activity_id).filter(
                and_(
                    Activity.start_time >= start_date,
                    Activity.start_time <= end_date,
                    Activity.average_power.is_(None),
                )
            )
        ).all()
        
        power_calculated = 0
        for activity in running_activities:
            try:
                result = power_service.calculate_activity_power(int(activity.activity_id), db_session)
                if result:
                    power_calculated += 1
            except Exception as e:
                logger.warning(f"Kunne ikke beregne power for aktivitet {activity.activity_id}: {e}")
        
        # 2. Beregn Training Stress Score for perioden
        sync_jobs[job_id]["message"] = "Beregner Training Stress Score..."
        activities_in_period = db_session.query(Activity).options(defer(Activity.detailed_metrics)).filter(
            and_(
                Activity.start_time >= start_date,
                Activity.start_time <= end_date,
            )
        ).all()

        tss_calculated = 0
        for activity in activities_in_period:
            if persist_activity_load(db_session, activity):
                tss_calculated += 1
        
        # 3. Lagre endringer til database
        if power_calculated > 0 or tss_calculated > 0:
            db_session.commit()
            logger.info(f"Beregninger fullført: {power_calculated} power-beregninger, {tss_calculated} TSS-beregninger")
        
        # 4. Oppdater cache for raskere datahenting
        sync_jobs[job_id]["message"] = "Oppdaterer cache..."
        # Her kan vi legge til mer caching-logikk hvis nødvendig
        
        return {
            "power_calculated": power_calculated,
            "tss_calculated": tss_calculated
        }
        
    except Exception as e:
        logger.error(f"Feil under beregninger og caching: {e}")
        raise

@router.post("/full-sync", status_code=202)
async def trigger_full_sync(
    request: SyncRequest,
    background_tasks: BackgroundTasks,
    storage: DataStorage = Depends(get_data_storage),
    garmin_client: GarminClient = Depends(get_garmin_client)
):
    """
    Starter full synkronisering av alle data for en gitt periode.
    - Aktiviteter og FIT-data: Fra start_date til end_date
    - Helsedata (HRV, Body Battery, Training Effect): Kun fra 2020-01-01 eller senere
    """
    start_datetime = datetime.combine(request.start_date, datetime.min.time(), tzinfo=timezone.utc)
    end_datetime = datetime.combine(request.end_date, datetime.max.time(), tzinfo=timezone.utc)
    
    job_id, job, reused = _enqueue_sync_job(
        "full_sync",
        "Full synkronisering er køet.",
    )
    if reused:
        return _existing_job_response(
            "Full synkronisering er allerede i gang. Returnerer eksisterende jobb.",
            job_id,
            job,
        )
    background_tasks.add_task(
        run_full_sync, 
        job_id, 
        garmin_client, 
        storage, 
        start_datetime, 
        end_datetime,
        request.ignore_sync_state  # Send ignore_sync_state videre!
    )
    
    return _completed_job_response(
        f"Full synkronisering startet for perioden {request.start_date} til {request.end_date}. Dette inkluderer aktiviteter, FIT-data, helsedata og Training Effect data.",
        job_id,
    )

def run_calculations_only(job_id: str, storage: DataStorage, start_date: datetime, end_date: datetime):
    """Kjører kun beregninger og caching for eksisterende data."""
    db_session = None
    try:
        _mark_job_processing(job_id, "Starter beregninger og caching...")
        db_session = SessionLocal()
        
        result = run_calculations_and_caching(job_id, db_session, start_date, end_date, storage)
        
        sync_jobs[job_id].update({
            "status": "completed", 
            "result": result, 
            "end_time": datetime.now(timezone.utc)
        })
        
    except Exception as e:
        logger.critical(f"Feil i beregninger (jobb {job_id}): {e}", exc_info=True)
        sync_jobs[job_id].update({
            "status": "failed", 
            "error": str(e), 
            "end_time": datetime.now(timezone.utc)
        })
    finally:
        if db_session:
            db_session.close()

async def run_new_activities_sync(job_id: str, garmin_client: GarminClient, storage: DataStorage):
    """
    Kjører synkronisering av nye aktiviteter i bakgrunnen.

    Viktig:
    - Når vi synkroniserer nye aktiviteter, skal vi alltid hente ALLE treningsaktiviteter
      fra og med datoen til siste lagrede aktivitet og frem til i dag.
    - Vi baserer oss kun på faktisk lagrede aktiviteter i databasen, ikke på SyncState
      for aktiviteter eller helsedata, slik at vi ikke risikerer å hoppe over økter
      hvis SyncState er kommet lenger enn dataene i databasen.
    """
    db_session = None
    try:
        _mark_job_processing(job_id, "Forbereder synk…", phase=0, total_phases=NEW_ACTIVITIES_PHASES)

        db_session = SessionLocal()
        
        latest = db_session.query(Activity.start_time, Activity.local_start_date).filter(
            Activity.start_time.isnot(None)
        ).order_by(Activity.start_time.desc()).first()
        today = local_date_from_utc(datetime.now(timezone.utc))
        first = today - timedelta(days=29)
        if latest:
            local_day = latest.local_start_date or local_date_from_utc(latest.start_time)
            first = min(today, local_day) - timedelta(days=settings.ACTIVITY_SYNC_OVERLAP_DAYS)
        # Garmin leser kalenderdatoer, også mens UTC fremdeles er i går.
        start_date = datetime.combine(first, datetime.min.time(), tzinfo=timezone.utc)
        end_date = datetime.combine(today, datetime.max.time(), tzinfo=timezone.utc)
        
        sync_service = SyncService(garmin_client, storage, db_session)
        
        set_job_phase(
            job_id,
            0,
            NEW_ACTIVITIES_PHASES,
            f"Steg 1/{NEW_ACTIVITIES_PHASES}: Aktiviteter, FIT, helse og TE…",
        )
        activity_result = await sync_service.sync_activities_with_fit_data(
            start_date,
            end_date,
            force_refresh_recent=True,
            fit_data_limit=150,
            ignore_sync_state=True,
            fit_download_mode="chunked",
            sync_run_id=_job_sync_run_id(job_id),
        )

        if not activity_outcome(activity_result)["base_sync_success"]:
            await _finalize_sync_job(job_id, {"activities": activity_result}, storage, start_date, end_date)
            return
        set_job_phase(job_id, 1, NEW_ACTIVITIES_PHASES, f"Steg 2/{NEW_ACTIVITIES_PHASES}: Prestasjonsdata fra Garmin…")
        performance_result = await sync_service.sync_garmin_performance_metrics(
            start_date,
            end_date,
            force_refresh_recent=True,
            ignore_sync_state=True,
        )

        set_job_phase(job_id, 2, NEW_ACTIVITIES_PHASES, f"Steg 3/{NEW_ACTIVITIES_PHASES}: HRV til database…")
        hrv_result = await asyncio.to_thread(_store_hrv, storage, start_date, end_date)
        body_battery_result = {"message": "Allerede synket via helsedata i steg 1"}

        set_job_phase(job_id, 3, NEW_ACTIVITIES_PHASES, "Steg 4/4: Kontrollerer synkroniseringen…")
        combined_result = {
            "_total_phases": NEW_ACTIVITIES_PHASES,
            "activities": activity_result,
            "garmin_performance_metrics": performance_result,
            "hrv_sync": hrv_result,
            "body_battery_sync": body_battery_result,
            "period": {
                "start": start_date.strftime('%Y-%m-%d %H:%M'),
                "end": end_date.strftime('%Y-%m-%d %H:%M'),
            },
            "message": "Synkronisering av nye aktiviteter fullført",
        }
        await _finalize_sync_job(job_id, combined_result, storage, start_date, end_date)
        logger.info(f"Synkronisering av nye aktiviteter fullført for jobb {job_id}")
        
    except Exception as e:
        logger.critical(f"Feil i synkronisering av nye aktiviteter (jobb {job_id}): {e}", exc_info=True)
        sync_jobs[job_id].update({
            "status": "failed", 
            "error": str(e), 
            "end_time": datetime.now(timezone.utc)
        })
    finally:
        if db_session:
            db_session.close()

async def _retry_metrics(job_id: str):
    from ..services.sync_modules.metric_isolation import retry_pending_metrics

    _mark_job_processing(job_id, "Prøver manglende beregninger på nytt…")
    try:
        with SessionLocal() as db:
            batch = await retry_pending_metrics(db)
        summary = batch["summary"]
        failed = summary["metrics_confidence"] == "reduced"
        message = "Noen beregninger mangler fortsatt." if failed else "Ingen beregninger gjenstår i denne jobben."
        sync_jobs[job_id].update(status="failed" if failed else "completed", message=message,
                                 error=message if failed else None, result={"summary": summary},
                                 end_time=datetime.now(timezone.utc))
    except Exception:
        logger.exception("Ny beregning feilet")
        sync_jobs[job_id].update(status="failed", error="Kunne ikke fullføre beregningene.",
                                 end_time=datetime.now(timezone.utc))


@router.post("/metrics/retry", status_code=202)
def trigger_metrics_retry(background_tasks: BackgroundTasks):
    job_id, job, reused = _enqueue_sync_job("metrics_retry", "Nytt beregningsforsøk er lagt i kø.")
    if reused:
        if job.get("job_type") != "metrics_retry":
            raise HTTPException(status_code=409, detail="Vent til pågående synkronisering er ferdig.")
        return _existing_job_response("Beregningen er allerede i gang.", job_id, job)
    background_tasks.add_task(_retry_metrics, job_id)
    return _completed_job_response("Prøver manglende beregninger på nytt.", job_id)


@router.post("/calculations", status_code=202)
async def trigger_calculations(
    request: SyncRequest,
    background_tasks: BackgroundTasks,
    storage: DataStorage = Depends(get_data_storage)
):
    """
    Starter beregninger og caching for eksisterende data for en gitt periode.
    Dette inkluderer power-beregninger og Training Stress Score.
    """
    start_datetime = datetime.combine(request.start_date, datetime.min.time(), tzinfo=timezone.utc)
    end_datetime = datetime.combine(request.end_date, datetime.max.time(), tzinfo=timezone.utc)
    
    job_id, job, reused = _enqueue_sync_job(
        "calculations",
        "Beregninger/caching er køet.",
    )
    if reused:
        return _existing_job_response(
            "Beregninger/caching er allerede i gang. Returnerer eksisterende jobb.",
            job_id,
            job,
        )
    background_tasks.add_task(run_calculations_only, job_id, storage, start_datetime, end_datetime)
    
    return _completed_job_response(
        f"Beregninger og caching startet for perioden {request.start_date} til {request.end_date}.",
        job_id,
    )

@router.post("/new-activities", status_code=202)
async def trigger_new_activities_sync(
    background_tasks: BackgroundTasks,
    storage: DataStorage = Depends(get_data_storage),
    garmin_client: GarminClient = Depends(get_garmin_client)
):
    """
    Starter synkronisering av nye aktiviteter fra siste lagrede aktivitet.
    Dette inkluderer aktiviteter, FIT-data, helsedata, Training Effect data og beregninger.
    """
    assert_garmin_sync_ready(garmin_client)
    job_id, job, reused = _enqueue_sync_job(
        "new_activities_sync",
        "Synk av nye aktiviteter er køet.",
        shared_job_types=ACTIVITY_QUEUE_JOB_TYPES,
    )
    if reused:
        return _existing_job_response(
            "Aktivitetssynk er allerede i gang. Returnerer eksisterende jobb.",
            job_id,
            job,
        )
    background_tasks.add_task(run_new_activities_sync, job_id, garmin_client, storage)
    
    return _completed_job_response(
        "Synkronisering av nye aktiviteter startet. Dette vil synkronisere fra siste lagrede aktivitet til nå.",
        job_id,
    )

def run_hrv_sync(start_date: Optional[str] = None, end_date: Optional[str] = None, db_session: Session = None) -> Dict[str, Any]:
    """Synkroniserer HRV-data fra parquet-filer til databasen."""
    try:
        storage = DataStorage(settings.DATA_DIR)
        hrv_service = HRVService(storage)
        
        result = hrv_service.sync_hrv_data_to_database(db_session, start_date, end_date)
        
        if result["success"]:
            return {
                "status": "completed",
                "message": result["message"],
                "synced_records": result["synced_records"],
                "skipped_records": result["skipped_records"],
                "total_records": result.get("total_records", 0)
            }
        else:
            return {
                "status": "failed",
                "message": result["message"]
            }
            
    except Exception as e:
        logger.error(f"Feil ved HRV-synkronisering: {e}")
        return {
            "status": "failed",
            "message": f"Feil ved HRV-synkronisering: {str(e)}"
        }

@router.post("/hrv-sync")
async def sync_hrv_data(
    start_date: Optional[str] = Query(None, description="Startdato for HRV-synkronisering (YYYY-MM-DD)"),
    end_date: Optional[str] = Query(None, description="Sluttdato for HRV-synkronisering (YYYY-MM-DD)"),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: Session = Depends(get_db)
):
    """Synkroniserer HRV-data fra parquet-filer til databasen for raskere tilgang."""
    try:
        job_id, job, reused = _enqueue_sync_job(
            "hrv_sync",
            "HRV-synk er køet.",
        )
        if reused:
            return _existing_job_response(
                "HRV-synk er allerede i gang. Returnerer eksisterende jobb.",
                job_id,
                job,
            )
        
        # Start synkronisering som bakgrunnsjobb
        background_tasks.add_task(
            run_hrv_sync_task,
            job_id=job_id,
            start_date=start_date,
            end_date=end_date
        )
        
        _mark_job_processing(job_id, "Starter HRV-synkronisering...")
        
        logger.info(f"HRV-synkronisering startet med jobb-ID: {job_id}")
        
        job = sync_jobs[job_id]
        return {
            "job_id": job_id,
            "message": "HRV-synkronisering startet",
            "status": job["status"],
            "job_type": job.get("job_type"),
            "reused_existing_job": False,
        }
        
    except Exception as e:
        logger.error(f"Feil ved start av HRV-synkronisering: {e}")
        raise HTTPException(status_code=500, detail=f"Feil ved start av HRV-synkronisering: {str(e)}")

def run_hrv_sync_task(job_id: str, start_date: Optional[str] = None, end_date: Optional[str] = None):
    """Bakgrunnsjobb for HRV-synkronisering."""
    try:
        # Opprett ny database session for bakgrunnsjobb
        db = SessionLocal()
        try:
            result = run_hrv_sync(start_date, end_date, db)
            
            # Oppdater jobb-status
            sync_jobs[job_id].update({
                "status": result["status"],
                "message": result["message"],
                "result": result,
                "end_time": datetime.now(timezone.utc)
            })
            
            logger.info(f"HRV-synkronisering fullført for jobb {job_id}: {result['message']}")
            
        finally:
            db.close()
            
    except Exception as e:
        logger.error(f"Feil i HRV-synkroniseringsjobb {job_id}: {e}")
        sync_jobs[job_id].update({
            "status": "failed",
            "message": f"Feil ved HRV-synkronisering: {str(e)}",
            "error": str(e),
            "end_time": datetime.now(timezone.utc)
        })

async def run_body_battery_sync(start_date: Optional[str] = None, end_date: Optional[str] = None, db_session: Session = None) -> Dict[str, Any]:
    """Synkroniserer Body Battery-data fra Garmin til databasen."""
    try:
        garmin_client = GarminClient(
            email=settings.GARMIN_EMAIL,
            password=settings.GARMIN_PASSWORD,
            token_dir=settings.TOKEN_DIR
        )
        body_battery_service = BodyBatteryService(garmin_client)
        
        # Bruk standard tidsperiode hvis ikke spesifisert
        if not start_date:
            start_date = (datetime.now() - timedelta(days=30)).strftime('%Y-%m-%d')
        if not end_date:
            end_date = datetime.now().strftime('%Y-%m-%d')
        
        result = await body_battery_service.sync_body_battery_data_to_database(db_session, start_date, end_date)
        
        return {
            "status": "completed",
            "message": result["message"],
            "synced_records": result["synced_records"],
            "updated_records": result.get("updated_records", 0),
            "total_processed": result.get("total_processed", 0)
        }
            
    except Exception as e:
        logger.error(f"Feil ved Body Battery-synkronisering: {e}")
        return {
            "status": "failed",
            "message": f"Feil ved Body Battery-synkronisering: {str(e)}"
        }

@router.post("/body-battery-sync")
async def sync_body_battery_data(
    start_date: Optional[str] = Query(None, description="Startdato for Body Battery-synkronisering (YYYY-MM-DD)"),
    end_date: Optional[str] = Query(None, description="Sluttdato for Body Battery-synkronisering (YYYY-MM-DD)"),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: Session = Depends(get_db)
):
    """Synkroniserer Body Battery-data fra Garmin til databasen."""
    try:
        job_id, job, reused = _enqueue_sync_job(
            "body_battery_sync",
            "Body Battery-synk er køet.",
        )
        if reused:
            return _existing_job_response(
                "Body Battery-synk er allerede i gang. Returnerer eksisterende jobb.",
                job_id,
                job,
            )
        
        # Start synkronisering som bakgrunnsjobb
        background_tasks.add_task(
            run_body_battery_sync_task,
            job_id=job_id,
            start_date=start_date,
            end_date=end_date
        )
        
        _mark_job_processing(job_id, "Starter Body Battery-synkronisering...")
        
        logger.info(f"Body Battery-synkronisering startet med jobb-ID: {job_id}")
        
        job = sync_jobs[job_id]
        return {
            "job_id": job_id,
            "message": "Body Battery-synkronisering startet",
            "status": job["status"],
            "job_type": job.get("job_type"),
            "reused_existing_job": False,
        }
        
    except Exception as e:
        logger.error(f"Feil ved start av Body Battery-synkronisering: {e}")
        raise HTTPException(status_code=500, detail=f"Feil ved start av Body Battery-synkronisering: {str(e)}")

async def run_body_battery_sync_task(
    job_id: str, start_date: Optional[str] = None, end_date: Optional[str] = None
):
    """Bakgrunnsjobb for Body Battery-synkronisering (async — ingen asyncio.run)."""
    try:
        db = SessionLocal()
        try:
            result = await run_body_battery_sync(start_date, end_date, db)

            sync_jobs[job_id].update({
                "status": result["status"],
                "message": result["message"],
                "result": result,
                "end_time": datetime.now(timezone.utc)
            })

            logger.info(
                f"Body Battery-synkronisering fullført for jobb {job_id}: {result['message']}"
            )

        finally:
            db.close()

    except Exception as e:
        logger.error(f"Feil i Body Battery-synkroniseringsjobb {job_id}: {e}")
        sync_jobs[job_id].update({
            "status": "failed",
            "message": f"Feil ved Body Battery-synkronisering: {str(e)}",
            "error": str(e),
            "end_time": datetime.now(timezone.utc)
        })


@router.get("/stress-details/coverage")
def get_stress_detail_coverage(db: Session = Depends(get_db)):
    """Lokal dekning for detaljerte stressmålinger. Returnerer ikke rå tidsserier."""
    from ..services.stress_detail_coverage import build_stress_detail_coverage

    return build_stress_detail_coverage(db)


async def run_stress_detail_backfill(
    job_id: str,
    garmin_client: GarminClient,
    storage: DataStorage,
    start_date: Optional[date],
    end_date: Optional[date],
    batch_size: Optional[int],
):
    db_session = None
    try:
        _mark_job_processing(job_id, "Henter manglende stressdetaljer...")
        db_session = SessionLocal()
        sync_service = SyncService(garmin_client, storage, db_session)

        def _progress(summary: dict) -> None:
            sync_jobs[job_id].update({
                "message": (
                    f"Stressdetaljer {summary.get('examined_days', 0)} undersøkt, "
                    f"{summary.get('remaining_days', 0)} gjenstår"
                ),
                "progress": summary,
                "result": summary,
            })

        result = await sync_service.backfill_detailed_stress(
            start_date=start_date,
            end_date=end_date,
            batch_size=batch_size,
            progress_callback=_progress,
        )
        status = "failed" if result.get("status") == "failed" else "completed"
        sync_jobs[job_id].update({
            "status": status,
            "message": result.get("stopped_reason") or "Etterfylling av stressdetaljer fullført",
            "result": result,
            "progress": result,
            "error": result.get("stopped_reason") if status == "failed" else None,
            "end_time": datetime.now(timezone.utc),
        })
    except Exception as e:
        logger.error("Feil i etterfylling av stressdetaljer: %s", type(e).__name__)
        sync_jobs[job_id].update({
            "status": "failed",
            "error": str(e),
            "end_time": datetime.now(timezone.utc),
        })
    finally:
        if db_session:
            db_session.close()


@router.post("/stress-details/backfill", status_code=202)
async def trigger_stress_detail_backfill(
    background_tasks: BackgroundTasks,
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    batch_size: Optional[int] = Query(None, ge=1, le=90),
    storage: DataStorage = Depends(get_data_storage),
    garmin_client: GarminClient = Depends(get_garmin_client),
):
    """Eksplisitt historisk etterfylling av detaljerte stressmålinger."""
    assert_garmin_sync_ready(garmin_client)
    job_id, job, reused = _enqueue_sync_job(
        "stress_detail_backfill",
        "Etterfylling av stressdetaljer er køet.",
    )
    if reused:
        return _existing_job_response(
            "Etterfylling av stressdetaljer er allerede i gang.",
            job_id,
            job,
        )
    background_tasks.add_task(
        run_stress_detail_backfill,
        job_id,
        garmin_client,
        storage,
        start_date,
        end_date,
        batch_size,
    )
    return _completed_job_response("Etterfylling av stressdetaljer startet.", job_id)


class GarminHistoryBackfillRequest(BaseModel):
    metric_types: Optional[List[str]] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    full_history: bool = False
    missing_only: bool = True
    complete_existing: bool = False
    local_only: bool = False
    max_garmin_calls: Optional[int] = None
    resume: bool = False


@router.get("/garmin-coverage")
def get_garmin_coverage(db: Session = Depends(get_db)):
    """Lokal dekningsrapport. Gjør ingen Garmin-kall."""
    from ..services.garmin_coverage_report import build_garmin_coverage_report

    return build_garmin_coverage_report(db)


@router.post("/garmin-coverage/estimate")
def estimate_garmin_history_backfill(payload: GarminHistoryBackfillRequest, db: Session = Depends(get_db)):
    from ..services.garmin_health_sync import ALL_METRIC_TYPES, GarminHealthSyncService, normalize_metric_types, resolve_backfill_window

    dummy = type("Sync", (), {"db": db, "garmin_client": None})()
    service = GarminHealthSyncService(dummy)
    start, end = resolve_backfill_window(payload.start_date, payload.end_date, payload.full_history)
    metrics = normalize_metric_types(payload.metric_types or list(ALL_METRIC_TYPES))
    estimated = 0 if payload.local_only else service.estimate_garmin_calls(metrics, start, end, payload.missing_only)
    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "metric_types": metrics,
        "estimated_garmin_calls": estimated,
        "local_only": payload.local_only,
    }


@router.post("/garmin-coverage/local-recover")
def recover_garmin_local_sources(db: Session = Depends(get_db)):
    from pathlib import Path
    from ..config import settings
    from ..services.training_effect_backfill import recover_training_effect_from_local_sources

    data_dir = Path(settings.DATA_DIR) if getattr(settings, "DATA_DIR", None) else None
    return recover_training_effect_from_local_sources(db, data_dir=data_dir)


@router.post("/garmin-coverage/backfill/stop")
def stop_garmin_history_backfill(db: Session = Depends(get_db)):
    from ..services.garmin_health_sync import GarminHealthSyncService

    dummy = type("Sync", (), {"db": db, "garmin_client": None})()
    GarminHealthSyncService(dummy).request_stop()
    return {"status": "stop_requested"}


async def run_garmin_history_backfill(
    job_id: str,
    garmin_client: GarminClient,
    storage: DataStorage,
    payload: dict,
):
    db_session = None
    try:
        _mark_job_processing(job_id, "Historisk Garmin-etterfylling...")
        db_session = SessionLocal()
        sync_service = SyncService(garmin_client, storage, db_session)
        if not payload.get("local_only"):
            assert_garmin_sync_ready(garmin_client)
            if not await garmin_client.initialize():
                raise RuntimeError("Garmin-innlogging feilet. Etterfyllingen ble ikke startet.")

        def _progress(summary: dict) -> None:
            sync_jobs[job_id].update({
                "message": (
                    f"Etterfylling {summary.get('examined_days', 0)} dager undersøkt, "
                    f"{summary.get('garmin_calls', 0)} Garmin-kall"
                ),
                "progress": summary,
                "result": summary,
            })

        result = await sync_service.garmin_health_sync.backfill(
            metric_types=payload.get("metric_types"),
            start_date=payload.get("start_date"),
            end_date=payload.get("end_date"),
            full_history=bool(payload.get("full_history")),
            missing_only=bool(payload.get("missing_only", True)),
            complete_existing=bool(payload.get("complete_existing")),
            local_only=bool(payload.get("local_only")),
            max_garmin_calls=payload.get("max_garmin_calls"),
            resume=bool(payload.get("resume")),
            progress_callback=_progress,
        )
        if result.get("status") == "failed":
            status = "failed"
        elif result.get("status") == "stopped":
            status = "stopped"
        else:
            status = "completed"
        sync_jobs[job_id].update({
            "status": status,
            "message": result.get("stopped_reason") or "Historisk etterfylling fullført",
            "result": result,
            "progress": result,
            "error": result.get("stopped_reason") if status == "failed" else None,
            "end_time": datetime.now(timezone.utc),
        })
    except Exception as e:
        logger.error("Feil i historisk Garmin-etterfylling: %s", type(e).__name__)
        sync_jobs[job_id].update({
            "status": "failed",
            "error": str(e),
            "end_time": datetime.now(timezone.utc),
        })
    finally:
        if db_session:
            db_session.close()


@router.post("/garmin-coverage/backfill", status_code=202)
async def trigger_garmin_history_backfill(
    payload: GarminHistoryBackfillRequest,
    background_tasks: BackgroundTasks,
    storage: DataStorage = Depends(get_data_storage),
    garmin_client: GarminClient = Depends(get_garmin_client),
):
    if not payload.local_only:
        assert_garmin_sync_ready(garmin_client)
    job_id, job, reused = _enqueue_sync_job(
        "garmin_history_backfill",
        "Historisk Garmin-etterfylling er køet.",
    )
    if reused:
        return _existing_job_response(
            "Historisk Garmin-etterfylling er allerede i gang.",
            job_id,
            job,
        )
    background_tasks.add_task(
        run_garmin_history_backfill,
        job_id,
        garmin_client,
        storage,
        payload.model_dump(),
    )
    return _completed_job_response("Historisk Garmin-etterfylling startet.", job_id)
