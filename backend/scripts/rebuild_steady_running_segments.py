#!/usr/bin/env python3
"""Kontrollert historisk oppbygging av stabile løpssegmenter.

Dry-run er standard. Permanent lagring krever --apply. Ingen Garmin-kall.
"""

from __future__ import annotations

import argparse
import json
import signal
import sqlite3
import sys
import time
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import and_, create_engine, event, or_
from sqlalchemy.orm import contains_eager, load_only, sessionmaker

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.database.models import SyncState  # noqa: E402
from app.database.models.activity import Activity, ActivityType  # noqa: E402
from app.database.models.steady_running_segment import SteadyRunningSegmentState  # noqa: E402
from app.layers.normalized import load_fit_series  # noqa: E402
from app.services.activity_time import activity_local_date  # noqa: E402
from app.services import steady_running_segment_service as segment_service  # noqa: E402
from app.services.steady_running_segment_store import (  # noqa: E402
    OUTCOME_CACHE_HIT,
    OUTCOME_CALCULATED,
    OUTCOME_FAILED,
    OUTCOME_MISSING_FIT_DATA,
    OUTCOME_NO_VALID_SEGMENTS,
    OUTCOME_NOT_APPLICABLE,
    OUTCOME_RECALCULATED,
    STATUS_CALCULATED,
    STATUS_MISSING_FIT_DATA,
    STATUS_NO_VALID_SEGMENTS,
    STATUS_NOT_APPLICABLE,
    STATUS_STALE,
    calculate_and_store_segments,
    compute_steady_running_source_hash,
    get_segment_state,
    needs_recalculation,
    parameter_hash,
)
from app.services.sync_lock_service import heartbeat_lock, release_lock, try_acquire_lock  # noqa: E402
from app.services.training_stress_service import activity_date_bounds  # noqa: E402
from app.utils.activity_filters import apply_running_activity_filter  # noqa: E402
from scripts.validate_steady_running_segments import (  # noqa: E402
    ReadOnlyFitStorage,
    _atomic_write_text,
    validate_output_paths,
)

CHECKPOINT_KEY = "steady_segment_rebuild"
JOB_TYPE = "steady_segment_rebuild"
LOCK_NAME = "steady_segment_rebuild"
LOCK_TTL_SECONDS = 3600
DEFAULT_BATCH_SIZE = 25
MAX_RETRY_ATTEMPTS = 3
GLOBAL_SOURCE_STATUSES = {"PARQUET_NOT_FOUND", "INVALID_SCHEMA", "PARQUET_READ_ERROR"}
LOCAL_READ_FAILURES = {"INVALID_ACTIVITY_ID", "INVALID_TIMESERIES", "PARQUET_READ_ERROR"}

_STOP_REQUESTED = False


class RebuildError(Exception):
    """Global feil som stopper jobben uten å miste tidligere fremdrift."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _request_stop(_signum, _frame) -> None:
    global _STOP_REQUESTED
    _STOP_REQUESTED = True


def _readonly_session(database_path: Path):
    def creator():
        return sqlite3.connect(f"file:{database_path}?mode=ro", uri=True)

    engine = create_engine("sqlite://", creator=creator)
    return sessionmaker(bind=engine)(), engine


def _writable_session(database_path: Path):
    engine = create_engine(
        f"sqlite:///{database_path.resolve().as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()

    return sessionmaker(bind=engine, autoflush=False, autocommit=False)(), engine


def _format_nb(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _remaining_text(seconds: Optional[float]) -> str:
    if seconds is None or seconds < 0:
        return "ukjent"
    total = int(round(seconds))
    minutes, secs = divmod(total, 60)
    return f"{minutes} min {secs} sek"


def _empty_counters() -> Dict[str, Any]:
    return {
        "examined": 0,
        "calculated": 0,
        "recalculated": 0,
        "cache_hits": 0,
        "missing_fit": 0,
        "no_valid_segments": 0,
        "not_applicable": 0,
        "failed": 0,
        "approved_segments": 0,
        "approved_distance_m": 0.0,
        "approved_duration_seconds": 0.0,
        "calculation_seconds": 0.0,
        "calculation_count": 0,
        "errors": {},
    }


def _checkpoint_compatible(meta: Dict[str, Any], start: date, end: date, params: str) -> bool:
    return (
        meta.get("job_type") == JOB_TYPE
        and meta.get("start") == start.isoformat()
        and meta.get("end") == end.isoformat()
        and meta.get("algorithm_version") == segment_service.ALGORITHM_VERSION
        and meta.get("parameter_hash") == params
    )


def load_checkpoint(db) -> Optional[Dict[str, Any]]:
    row = db.query(SyncState).filter_by(key=CHECKPOINT_KEY).one_or_none()
    if row is None or not row.meta:
        return None
    return dict(row.meta)


def save_checkpoint(db, meta: Dict[str, Any]) -> None:
    row = db.query(SyncState).filter_by(key=CHECKPOINT_KEY).one_or_none()
    if row is None:
        row = SyncState(key=CHECKPOINT_KEY)
        db.add(row)
    row.meta = meta
    row.last_synced_at = _utcnow().replace(tzinfo=None)
    db.commit()


def reset_checkpoint(db) -> None:
    row = db.query(SyncState).filter_by(key=CHECKPOINT_KEY).one_or_none()
    if row is not None:
        db.delete(row)
        db.commit()


def _activity_query(db, start: date, end: date, activity_id: Optional[str]):
    query = (
        db.query(Activity)
        .options(
            load_only(Activity.activity_id, Activity.start_time, Activity.local_start_date, Activity.activity_type_id),
            contains_eager(Activity.activity_type).load_only(ActivityType.id, ActivityType.type_key),
        )
    )
    query = apply_running_activity_filter(query, include_treadmill=False)
    query = query.filter(activity_date_bounds(start, end), Activity.start_time.isnot(None))
    if activity_id is not None:
        query = query.filter(Activity.activity_id == str(activity_id))
    return query.order_by(Activity.start_time, Activity.activity_id)


def _in_local_range(activity: Activity, start: date, end: date) -> bool:
    return start <= activity_local_date(activity) <= end


def count_activities(db, start: date, end: date, activity_id: Optional[str]) -> int:
    total = 0
    cursor = None
    while True:
        rows = _fetch_page(db, start, end, activity_id, cursor, 200)
        if not rows:
            break
        for activity in rows:
            cursor = (activity.start_time, str(activity.activity_id))
            if _in_local_range(activity, start, end):
                total += 1
        if len(rows) < 200:
            break
    return total


def _fetch_page(db, start: date, end: date, activity_id: Optional[str], cursor, limit: int) -> List[Activity]:
    query = _activity_query(db, start, end, activity_id)
    if cursor is not None:
        cursor_time, cursor_id = cursor
        query = query.filter(
            or_(
                Activity.start_time > cursor_time,
                and_(Activity.start_time == cursor_time, Activity.activity_id > cursor_id),
            )
        )
    return query.limit(limit).all()


def _read_fit(storage: ReadOnlyFitStorage, activity_id: str) -> Tuple[Optional[Any], str, Optional[str]]:
    if storage.source_status in GLOBAL_SOURCE_STATUSES:
        raise RebuildError(storage.source_error or storage.source_status)
    frame, status, message = storage.read_activity_details(activity_id)
    if status in GLOBAL_SOURCE_STATUSES and storage.source_status != "SUCCESS":
        raise RebuildError(message or status)
    if status == "SUCCESS":
        series = load_fit_series(
            int(activity_id),
            storage,
            allow_raw_materialize=False,
            fit_series=frame,
        )
        return series, status, None
    return None, status, message


def _classify_dry_run(db, activity_id: str, fit_series, activity_type_key: str, source_hash: str, params: str) -> str:
    state = get_segment_state(db, activity_id)
    if fit_series is None:
        if state and state["status"] == STATUS_MISSING_FIT_DATA and not needs_recalculation(
            db, activity_id, None, activity_type_key=activity_type_key, source_hash=source_hash, params_hash=params
        ):
            return "missing_basis"
        return "missing_basis"
    if state is None or state.get("calculated_at") is None:
        return "first"
    if needs_recalculation(
        db,
        activity_id,
        fit_series,
        activity_type_key=activity_type_key,
        source_hash=source_hash,
        params_hash=params,
    ):
        return "recalculate"
    return "current"


def _record_error(counters: Dict[str, Any], outstanding: Dict[str, Dict[str, Any]], activity_id: str, category: str) -> None:
    if activity_id not in outstanding:
        counters["failed"] += 1
        counters["errors"][category] = counters["errors"].get(category, 0) + 1
    previous = outstanding.get(activity_id) or {"attempts": 0}
    outstanding[activity_id] = {
        "activity_id": activity_id,
        "category": category,
        "attempts": int(previous.get("attempts") or 0) + 1,
    }


def _clear_error(outstanding: Dict[str, Dict[str, Any]], counters: Dict[str, Any], activity_id: str) -> None:
    if activity_id in outstanding:
        outstanding.pop(activity_id, None)
        counters["failed"] = max(0, counters["failed"] - 1)


def _add_stored_totals(db, counters: Dict[str, Any], activity_id: str) -> None:
    state = db.get(SteadyRunningSegmentState, str(activity_id))
    if state is None or state.status not in {STATUS_CALCULATED, STATUS_NO_VALID_SEGMENTS, STATUS_NOT_APPLICABLE}:
        return
    counters["approved_segments"] += int(state.segment_count or 0)
    counters["approved_distance_m"] += float(state.approved_distance_m or 0.0)
    counters["approved_duration_seconds"] += float(state.approved_duration_seconds or 0.0)


def _note_outcome(counters: Dict[str, Any], outcome: str) -> None:
    if outcome == OUTCOME_CALCULATED:
        counters["calculated"] += 1
    elif outcome == OUTCOME_RECALCULATED:
        counters["recalculated"] += 1
    elif outcome == OUTCOME_CACHE_HIT:
        counters["cache_hits"] += 1
    elif outcome == OUTCOME_MISSING_FIT_DATA:
        counters["missing_fit"] += 1
    elif outcome == OUTCOME_NO_VALID_SEGMENTS:
        counters["no_valid_segments"] += 1
    elif outcome == OUTCOME_NOT_APPLICABLE:
        counters["not_applicable"] += 1
    elif outcome == OUTCOME_FAILED:
        counters["failed"] += 1


def process_activity(
    db,
    storage: ReadOnlyFitStorage,
    activity: Activity,
    *,
    apply: bool,
    params: str,
    counters: Dict[str, Any],
    outstanding: Dict[str, Dict[str, Any]],
    dry_run_counts: Dict[str, int],
    count_examined: bool = True,
) -> str:
    activity_id = str(activity.activity_id)
    type_key = activity.activity_type.type_key if activity.activity_type is not None else ""
    started = time.perf_counter()
    try:
        fit_series, read_status, message = _read_fit(storage, activity_id)
    except RebuildError:
        raise
    except Exception as exc:
        _record_error(counters, outstanding, activity_id, "PARQUET_READ_ERROR")
        if count_examined:
            counters["examined"] += 1
        return f"PARQUET_READ_ERROR:{exc}"

    if read_status in LOCAL_READ_FAILURES:
        _record_error(counters, outstanding, activity_id, read_status)
        if count_examined:
            counters["examined"] += 1
        return read_status

    source_hash = compute_steady_running_source_hash(fit_series, type_key)
    if not apply:
        category = _classify_dry_run(db, activity_id, fit_series, type_key, source_hash, params)
        dry_run_counts[category] = dry_run_counts.get(category, 0) + 1
        if count_examined:
            counters["examined"] += 1
        if category == "current":
            counters["cache_hits"] += 1
            _add_stored_totals(db, counters, activity_id)
        elif category == "missing_basis":
            counters["missing_fit"] += 1
        return category

    try:
        result = calculate_and_store_segments(
            db,
            activity_id,
            fit_series,
            type_key,
            source_hash=source_hash,
            params_hash=params,
        )
    except Exception:
        _record_error(counters, outstanding, activity_id, "CALCULATION_ERROR")
        if count_examined:
            counters["examined"] += 1
        return OUTCOME_FAILED

    outcome = result["outcome"]
    elapsed = time.perf_counter() - started
    if count_examined:
        counters["examined"] += 1
    if outcome == OUTCOME_FAILED:
        _record_error(counters, outstanding, activity_id, "CALCULATION_ERROR")
        return outcome

    _clear_error(outstanding, counters, activity_id)
    _note_outcome(counters, outcome)
    if outcome in {OUTCOME_CALCULATED, OUTCOME_RECALCULATED, OUTCOME_NO_VALID_SEGMENTS}:
        counters["calculation_seconds"] += elapsed
        counters["calculation_count"] += 1
    if outcome != OUTCOME_MISSING_FIT_DATA:
        _add_stored_totals(db, counters, activity_id)
    elif result.get("state", {}).get("status") == STATUS_STALE:
        counters["errors"]["MISSING_FIT_DATA"] = counters["errors"].get("MISSING_FIT_DATA", 0)
    return outcome


def _print_progress(
    *,
    start: date,
    end: date,
    total: int,
    counters: Dict[str, Any],
    run_counters: Dict[str, Any],
    resumed: bool,
    elapsed: float,
) -> None:
    examined = counters["examined"]
    share = 0.0 if total <= 0 else 100.0 * examined / total
    rate = 0.0 if elapsed <= 0 else run_counters["examined"] / elapsed
    remaining = None if rate <= 0 else max(0, total - examined) / rate
    hours = counters["approved_duration_seconds"] / 3600.0
    print("Historisk segmentberegning")
    print(f"Periode: {start.isoformat()} til {end.isoformat()}")
    print()
    print(f"Behandlet:          {examined} av {total}")
    print(f"Fremdrift:          {_format_nb(share)} %")
    if resumed:
        print(f"Denne kjøringen:    {run_counters['examined']}")
    print(f"Nye beregninger:    {counters['calculated'] + counters['recalculated'] + counters['no_valid_segments']}")
    print(f"Gjenbrukt:          {counters['cache_hits']}")
    print(f"Uten FIT-data:      {counters['missing_fit']}")
    print(f"Feil:               {counters['failed']}")
    print(f"Godkjente segmenter: {counters['approved_segments']}")
    print(f"Godkjent løpetid:   {_format_nb(hours)} timer")
    print(f"Hastighet:          {_format_nb(rate)} aktiviteter/sek")
    print(f"Estimert gjenstående tid: {_remaining_text(remaining)}")
    print()


def _checkpoint_payload(
    *,
    start: date,
    end: date,
    params: str,
    cursor_time: Optional[datetime],
    cursor_id: Optional[str],
    counters: Dict[str, Any],
    outstanding: Dict[str, Dict[str, Any]],
    started_at: str,
    status: str,
) -> Dict[str, Any]:
    return {
        "job_type": JOB_TYPE,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "algorithm_version": segment_service.ALGORITHM_VERSION,
        "parameter_hash": params,
        "last_start_time": None if cursor_time is None else cursor_time.isoformat(),
        "last_activity_id": cursor_id,
        "processed": counters["examined"],
        "successful": counters["examined"] - counters["failed"],
        "failed": counters["failed"],
        "started_at": started_at,
        "updated_at": _utcnow().isoformat(),
        "status": status,
        "counters": counters,
        "outstanding": list(outstanding.values()),
    }


def run_rebuild(
    *,
    database_path: Path,
    data_dir: Path,
    start: date,
    end: date,
    apply: bool = False,
    resume: bool = False,
    batch_size: int = DEFAULT_BATCH_SIZE,
    max_batches: Optional[int] = None,
    activity_id: Optional[str] = None,
    acquire_lock: bool = True,
) -> Dict[str, Any]:
    if end < start or batch_size < 1 or (max_batches is not None and max_batches < 1):
        raise ValueError("Ugyldig datointervall, batchstørrelse eller antall batcher")
    if resume and not apply:
        raise ValueError("--resume krever --apply")

    global _STOP_REQUESTED
    _STOP_REQUESTED = False
    started_clock = time.perf_counter()
    params = parameter_hash()
    storage = ReadOnlyFitStorage(data_dir)
    if storage.source_status in GLOBAL_SOURCE_STATUSES:
        raise RebuildError(storage.source_error or storage.source_status)

    if apply:
        db, engine = _writable_session(database_path)
    else:
        db, engine = _readonly_session(database_path)

    owner = f"rebuild-{uuid.uuid4().hex[:12]}"
    locked = False
    counters = _empty_counters()
    run_counters = _empty_counters()
    outstanding: Dict[str, Dict[str, Any]] = {}
    dry_run_counts = {"current": 0, "first": 0, "recalculate": 0, "missing_basis": 0}
    cursor = None
    started_at = _utcnow().isoformat()
    resumed = False
    batches = 0
    status = "RUNNING"
    try:
        if apply and acquire_lock:
            if not try_acquire_lock(db, LOCK_NAME, owner, ttl_seconds=LOCK_TTL_SECONDS):
                raise RebuildError("En annen historisk segmentjobb kjører allerede")
            locked = True

        if apply and resume:
            meta = load_checkpoint(db)
            if meta is None:
                raise RebuildError("Fant ikke noe sjekkpunkt å gjenoppta")
            if not _checkpoint_compatible(meta, start, end, params):
                raise RebuildError("Sjekkpunktet matcher ikke datointervall, algoritmeversjon eller parameterhash")
            counters = dict(meta.get("counters") or _empty_counters())
            counters["errors"] = dict(counters.get("errors") or {})
            outstanding = {item["activity_id"]: item for item in meta.get("outstanding") or []}
            if meta.get("last_start_time") and meta.get("last_activity_id"):
                cursor = (datetime.fromisoformat(meta["last_start_time"]), str(meta["last_activity_id"]))
            started_at = meta.get("started_at") or started_at
            resumed = True
        elif apply and not resume:
            # Ny kjøring starter forfra. Lagrede segmenter beholdes og gjenbrukes via cache.
            pass

        total = count_activities(db, start, end, activity_id)

        if apply and resume and outstanding:
            for activity_key, failure in list(outstanding.items()):
                if _STOP_REQUESTED:
                    break
                if int(failure.get("attempts") or 0) >= MAX_RETRY_ATTEMPTS:
                    continue
                activity = (
                    _activity_query(db, start, end, activity_key)
                    .filter(Activity.activity_id == activity_key)
                    .one_or_none()
                )
                if activity is None:
                    continue
                category = failure.get("category") or "CALCULATION_ERROR"
                outcome = process_activity(
                    db,
                    storage,
                    activity,
                    apply=True,
                    params=params,
                    counters=counters,
                    outstanding=outstanding,
                    dry_run_counts=dry_run_counts,
                    count_examined=False,
                )
                if activity_key not in outstanding:
                    counters["errors"][category] = max(0, counters["errors"].get(category, 1) - 1)
                    run_counters["examined"] += 1

        while max_batches is None or batches < max_batches:
            if _STOP_REQUESTED:
                status = "INTERRUPTED"
                break
            page = _fetch_page(db, start, end, activity_id, cursor, batch_size)
            if not page:
                status = "COMPLETE"
                break
            batch_last = None
            processed_in_batch = 0
            for activity in page:
                if _STOP_REQUESTED:
                    status = "INTERRUPTED"
                    break
                cursor_candidate = (activity.start_time, str(activity.activity_id))
                if not _in_local_range(activity, start, end):
                    batch_last = cursor_candidate
                    continue
                before = dict(run_counters)
                before["errors"] = dict(run_counters["errors"])
                process_activity(
                    db,
                    storage,
                    activity,
                    apply=apply,
                    params=params,
                    counters=run_counters,
                    outstanding=outstanding,
                    dry_run_counts=dry_run_counts,
                )
                for key, value in run_counters.items():
                    if key == "errors":
                        continue
                    counters[key] = counters.get(key, 0) + (value - before.get(key, 0))
                for category, count in run_counters["errors"].items():
                    previous = before["errors"].get(category, 0)
                    if count > previous:
                        counters["errors"][category] = counters["errors"].get(category, 0) + (count - previous)
                batch_last = cursor_candidate
                processed_in_batch += 1
            if batch_last is not None:
                cursor = batch_last
            batches += 1
            if apply and batch_last is not None:
                if locked:
                    heartbeat_lock(db, LOCK_NAME, owner, ttl_seconds=LOCK_TTL_SECONDS)
                save_checkpoint(
                    db,
                    _checkpoint_payload(
                        start=start,
                        end=end,
                        params=params,
                        cursor_time=cursor[0],
                        cursor_id=cursor[1],
                        counters=counters,
                        outstanding=outstanding,
                        started_at=started_at,
                        status="INTERRUPTED" if _STOP_REQUESTED else "RUNNING",
                    ),
                )
            _print_progress(
                start=start,
                end=end,
                total=total,
                counters=counters,
                run_counters=run_counters,
                resumed=resumed,
                elapsed=time.perf_counter() - started_clock,
            )
            if status == "INTERRUPTED":
                break
            if len(page) < batch_size:
                status = "COMPLETE"
                break
            if processed_in_batch == 0 and len(page) < batch_size:
                status = "COMPLETE"
                break
        else:
            if status == "RUNNING":
                status = "PAUSED"

        if apply and status in {"COMPLETE", "INTERRUPTED", "PAUSED"} and cursor is not None:
            save_checkpoint(
                db,
                _checkpoint_payload(
                    start=start,
                    end=end,
                    params=params,
                    cursor_time=cursor[0],
                    cursor_id=cursor[1],
                    counters=counters,
                    outstanding=outstanding,
                    started_at=started_at,
                    status=status,
                ),
            )
        elif apply and status == "COMPLETE" and cursor is None:
            save_checkpoint(
                db,
                _checkpoint_payload(
                    start=start,
                    end=end,
                    params=params,
                    cursor_time=None,
                    cursor_id=None,
                    counters=counters,
                    outstanding=outstanding,
                    started_at=started_at,
                    status=status,
                ),
            )

        elapsed = time.perf_counter() - started_clock
        examined = counters["examined"]
        saved = None
        if counters["calculation_count"] and counters["cache_hits"]:
            average = counters["calculation_seconds"] / counters["calculation_count"]
            saved = round(average * counters["cache_hits"], 4)
        report = {
            "job_status": "DRY_RUN" if not apply else status,
            "dry_run": not apply,
            "resumed": resumed,
            "algorithm_version": segment_service.ALGORITHM_VERSION,
            "parameter_hash": params,
            "examined_activities": examined,
            "calculated": counters["calculated"],
            "recalculated": counters["recalculated"],
            "cache_hits": counters["cache_hits"],
            "missing_fit_activities": counters["missing_fit"],
            "no_valid_segment_activities": counters["no_valid_segments"],
            "not_applicable_activities": counters["not_applicable"],
            "errors_by_category": counters["errors"],
            "outstanding_activities": len(outstanding) if apply else max(0, total - examined),
            "approved_segments": counters["approved_segments"],
            "approved_distance_m": round(counters["approved_distance_m"], 2),
            "approved_duration_seconds": round(counters["approved_duration_seconds"], 3),
            "elapsed_seconds": round(elapsed, 4),
            "seconds_per_activity": None if examined <= 0 else round(elapsed / examined, 4),
            "estimated_saved_seconds": saved,
            "parquet_read_count": storage.parquet_read_count,
            "batches": batches,
            "dry_run_counts": dry_run_counts if not apply else None,
            "run_examined": run_counters["examined"],
        }
        return report
    except Exception:
        if apply:
            db.rollback()
        raise
    finally:
        if locked:
            try:
                release_lock(db, LOCK_NAME, owner)
            except Exception:
                db.rollback()
        db.close()
        engine.dispose()


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Historisk oppbygging av stabile løpssegmenter")
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--max-batches", type=int)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--reset-checkpoint", action="store_true")
    parser.add_argument("--activity-id", default=None)
    parser.add_argument("--output-json", default=None)
    parser.add_argument("--database", default=None)
    parser.add_argument("--data-dir", default=None)
    return parser.parse_args(argv)


def _resolve_paths(args: argparse.Namespace) -> Tuple[Path, Path]:
    if args.database and args.data_dir:
        return Path(args.database), Path(args.data_dir)
    from app.config import get_settings

    settings = get_settings()
    database = Path(args.database) if args.database else Path(settings.sqlite_db_path)
    data_dir = Path(args.data_dir) if args.data_dir else Path(settings.DATA_DIR)
    return database, data_dir


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    if args.apply and args.dry_run:
        print("--apply og --dry-run kan ikke brukes samtidig.", file=sys.stderr)
        return 2
    if args.resume and args.reset_checkpoint:
        print("--resume og --reset-checkpoint kan ikke brukes samtidig.", file=sys.stderr)
        return 2
    if args.resume and not args.apply:
        print("--resume krever --apply.", file=sys.stderr)
        return 2
    database_path, data_dir = _resolve_paths(args)
    if args.reset_checkpoint and not args.apply and not args.dry_run and args.start is None:
        db, engine = _writable_session(database_path)
        try:
            reset_checkpoint(db)
        finally:
            db.close()
            engine.dispose()
        print("Sjekkpunktet er nullstilt. Lagrede segmenter er beholdt.")
        return 0
    if args.start is None or args.end is None:
        print("--start og --end er påkrevd.", file=sys.stderr)
        return 2
    if args.output_json:
        try:
            validate_output_paths(
                output_json=args.output_json,
                output_csv=None,
                database_path=database_path,
                data_dir=data_dir,
            )
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2

    signal.signal(signal.SIGINT, _request_stop)
    apply = bool(args.apply)
    if args.reset_checkpoint:
        db, engine = _writable_session(database_path)
        try:
            reset_checkpoint(db)
        finally:
            db.close()
            engine.dispose()
    try:
        report = run_rebuild(
            database_path=database_path,
            data_dir=data_dir,
            start=args.start,
            end=args.end,
            apply=apply,
            resume=bool(args.resume),
            batch_size=args.batch_size,
            max_batches=args.max_batches,
            activity_id=args.activity_id,
        )
    except (RebuildError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False))
    if args.output_json:
        _atomic_write_text(Path(args.output_json), json.dumps(report, indent=2, ensure_ascii=False))
    if report["job_status"] in {"INTERRUPTED"} or report["errors_by_category"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
