"""Inkrementell beregning av stabile løpssegmenter under ordinær synkronisering.

Kjøres etter at FIT-data er lagret og ordinære metrikker er forsøkt.
Segmentfeil endrer ikke metrikk-confidence.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import defer

from ...database.models.activity import Activity, ActivityType
from ...database.models.sync_state import SyncState
from ...layers.normalized import load_fit_series
from ...utils.activity_filters import is_running_activity
from ..phase_timing import measure_phase
from ..steady_running_segment_service import ALGORITHM_VERSION
from ..steady_running_segment_store import (
    OUTCOME_CACHE_HIT,
    OUTCOME_CALCULATED,
    OUTCOME_FAILED,
    OUTCOME_MISSING_FIT_DATA,
    OUTCOME_NO_VALID_SEGMENTS,
    OUTCOME_RECALCULATED,
    calculate_and_store_segments,
    compute_steady_running_source_hash,
    parameter_hash,
)
from .metric_isolation import IsolatedMetricCalculator, metric_timeout_seconds

logger = logging.getLogger(__name__)

STATE_KEY = "steady_running_segment_sync"
MAX_SEGMENT_ATTEMPTS = 3
SEGMENT_RETRY_DELAY = timedelta(hours=1)
DEFAULT_RETRY_LIMIT = 5

_EMPTY_SUMMARY = {
    "activities_checked": 0,
    "calculated": 0,
    "recalculated": 0,
    "cache_hits": 0,
    "no_valid_segments": 0,
    "missing_fit_data": 0,
    "failed": 0,
    "timed_out": 0,
    "pending_retry": 0,
    "approved_segments": 0,
    "grade_unknown_segments": 0,
    "approved_duration_seconds": 0.0,
    "approved_distance_m": 0.0,
    "elapsed_seconds": 0.0,
    "segment_analysis_incomplete": False,
}


def empty_segment_summary() -> dict:
    return dict(_EMPTY_SUMMARY)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _database_url(db) -> str:
    bind = db.get_bind()
    return bind.url.render_as_string(hide_password=False)


def _data_dir(storage) -> str:
    data_dir = getattr(storage, "data_dir", None)
    if isinstance(data_dir, (str, Path)):
        return str(data_dir)
    from ...config import settings

    return str(settings.DATA_DIR)


def _read_retry_meta(db) -> dict:
    state = db.query(SyncState).filter_by(key=STATE_KEY).one_or_none()
    if state is None or not isinstance(state.meta, dict):
        return {"retry_by_activity_id": {}}
    meta = dict(state.meta)
    meta["retry_by_activity_id"] = dict(meta.get("retry_by_activity_id") or {})
    return meta


def _write_retry_meta(db, meta: dict) -> None:
    state = db.query(SyncState).filter_by(key=STATE_KEY).one_or_none()
    if state is None:
        state = SyncState(key=STATE_KEY, meta={})
        db.add(state)
    meta["updated_at"] = _now().isoformat()
    state.meta = meta
    db.commit()


def _ready_for_retry(record: dict, now: datetime) -> bool:
    if record.get("quarantined"):
        return False
    retry_at = record.get("next_retry_at")
    if not retry_at:
        return True
    try:
        when = datetime.fromisoformat(retry_at)
    except ValueError:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when <= now


def select_segment_activity_ids(
    db,
    fresh_ids: list[str],
    *,
    retry_limit: int = DEFAULT_RETRY_LIMIT,
) -> list[str]:
    """Nye og oppdaterte løp først, deretter et begrenset antall eldre forsøk."""
    ordered = list(dict.fromkeys(str(key) for key in fresh_ids if key))
    selected: list[str] = []
    if ordered:
        rows = (
            db.query(Activity)
            .options(defer(Activity.detailed_metrics))
            .join(ActivityType, Activity.activity_type_id == ActivityType.id)
            .filter(Activity.activity_id.in_(ordered))
            .all()
        )
        eligible = {
            str(activity.activity_id)
            for activity in rows
            if is_running_activity(activity, include_treadmill=False)
        }
        selected.extend(key for key in ordered if key in eligible)

    retries = _read_retry_meta(db).get("retry_by_activity_id") or {}
    now = _now()
    older = []
    for key in sorted(retries):
        if key in selected or not _ready_for_retry(retries[key], now):
            continue
        older.append(key)
    if older:
        rows = (
            db.query(Activity)
            .options(defer(Activity.detailed_metrics))
            .join(ActivityType, Activity.activity_type_id == ActivityType.id)
            .filter(Activity.activity_id.in_(older[: max(retry_limit * 4, retry_limit)]))
            .all()
        )
        eligible = {
            str(activity.activity_id)
            for activity in rows
            if is_running_activity(activity, include_treadmill=False)
        }
        added = 0
        for key in older:
            if key not in eligible:
                continue
            selected.append(key)
            added += 1
            if added >= retry_limit:
                break
    return selected


def _segment_process_entry(task: dict, conn) -> None:
    """Barneprosess med egen DB-sesjon. Sender bare aggregerte tall."""
    activity_id = str(task.get("activity_id"))
    started = time.perf_counter()
    db = None
    engine = None
    try:
        from sqlalchemy.orm import sessionmaker

        from ...database.session import create_db_engine
        from ...storage import DataStorage

        engine = create_db_engine(task["database_url"])
        db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
        storage = DataStorage(task["data_dir"])
        from sqlalchemy.orm import joinedload

        activity = (
            db.query(Activity)
            .options(defer(Activity.detailed_metrics), joinedload(Activity.activity_type))
            .filter(Activity.activity_id == activity_id)
            .one_or_none()
        )
        if activity is None or not is_running_activity(activity, include_treadmill=False):
            conn.send(_child_result(activity_id, outcome="NOT_APPLICABLE", elapsed=time.perf_counter() - started))
            return

        type_key = activity.activity_type.type_key if activity.activity_type is not None else "running"
        read_started = time.perf_counter()
        fit_series, read_error = _read_normalized_series(storage, activity_id)
        read_seconds = time.perf_counter() - read_started
        if read_error:
            conn.send(
                _child_result(
                    activity_id,
                    outcome=OUTCOME_FAILED,
                    error=read_error,
                    error_category="parquet_read_error",
                    fit_read_seconds=read_seconds,
                    elapsed=time.perf_counter() - started,
                )
            )
            return

        hash_started = time.perf_counter()
        source_hash = compute_steady_running_source_hash(fit_series, type_key)
        params = parameter_hash()
        hash_seconds = time.perf_counter() - hash_started
        timings: dict[str, float] = {}
        stored = calculate_and_store_segments(
            db,
            activity_id,
            fit_series,
            type_key,
            force=False,
            source_hash=source_hash,
            params_hash=params,
            timings=timings,
        )
        state = stored.get("state") or {}
        conn.send(
            _child_result(
                activity_id,
                outcome=stored.get("outcome") or OUTCOME_FAILED,
                state=state,
                fit_read_seconds=read_seconds,
                hash_seconds=hash_seconds,
                calculation_seconds=float(timings.get("calculation_seconds") or 0.0),
                storage_seconds=float(timings.get("storage_seconds") or 0.0),
                elapsed=time.perf_counter() - started,
                algorithm_version=ALGORITHM_VERSION,
            )
        )
    except Exception as exc:
        try:
            conn.send(
                _child_result(
                    activity_id,
                    outcome=OUTCOME_FAILED,
                    error=str(exc),
                    error_category=_error_category(exc),
                    elapsed=time.perf_counter() - started,
                )
            )
        except Exception:
            logger.debug("Kunne ikke sende segmentfeil for %s", activity_id, exc_info=True)
    finally:
        if db is not None:
            db.close()
        if engine is not None:
            engine.dispose()
        try:
            conn.close()
        except Exception:
            pass


def _read_normalized_series(storage, activity_id: str):
    parquet = Path(storage.activity_details_file)
    if not parquet.exists():
        return None, None
    if not str(activity_id).isdecimal():
        return None, "INVALID_ACTIVITY_ID"
    try:
        import pyarrow.parquet as pq

        table = pq.read_table(parquet, filters=[("activity_id", "==", int(activity_id))])
        if table.num_rows == 0:
            frame = None
        else:
            frame = table.to_pandas()
            if "timestamp" not in frame.columns and frame.index.name == "timestamp":
                frame = frame.reset_index()
            if "timestamp" in frame.columns:
                import pandas as pd

                frame["timestamp"] = pd.to_datetime(
                    frame["timestamp"], errors="coerce", utc=True
                ).dt.tz_convert(None)
            frame = frame.reset_index(drop=True)
    except Exception as exc:
        return None, f"PARQUET_READ_ERROR:{exc}"
    series = load_fit_series(
        int(activity_id),
        storage,
        allow_raw_materialize=False,
        fit_series=frame,
    )
    return series, None


def _error_category(exc: Exception) -> str:
    text = str(exc).lower()
    if "database is locked" in text or "disk i/o" in text or "unable to open" in text:
        return "database_error"
    return "calculation_error"


def _child_result(activity_id: str, *, outcome: str, state: Optional[dict] = None, **extra) -> dict:
    state = state or {}
    current = outcome in {
        OUTCOME_CALCULATED,
        OUTCOME_RECALCULATED,
        OUTCOME_CACHE_HIT,
        OUTCOME_NO_VALID_SEGMENTS,
    }
    return {
        "activity_id": str(activity_id),
        "outcome": outcome,
        "approved_segments": int(state.get("segment_count") or 0) if current else 0,
        "grade_unknown_segments": int(state.get("grade_unknown_count") or 0) if current else 0,
        "approved_duration_seconds": float(state.get("approved_duration_seconds") or 0.0) if current else 0.0,
        "approved_distance_m": float(state.get("approved_distance_m") or 0.0) if current else 0.0,
        "timed_out": False,
        "error": extra.get("error"),
        "error_category": extra.get("error_category"),
        "fit_read_seconds": round(float(extra.get("fit_read_seconds") or 0.0), 4),
        "hash_seconds": round(float(extra.get("hash_seconds") or 0.0), 4),
        "calculation_seconds": round(float(extra.get("calculation_seconds") or 0.0), 4),
        "storage_seconds": round(float(extra.get("storage_seconds") or 0.0), 4),
        "elapsed_seconds": round(float(extra.get("elapsed") or 0.0), 4),
        "algorithm_version": extra.get("algorithm_version") or ALGORITHM_VERSION,
    }


def _timeout_result(activity_id: str, timeout_seconds: float) -> dict:
    result = _child_result(activity_id, outcome=OUTCOME_FAILED, error=f"Segmentberegning timet ut etter {timeout_seconds:.0f}s")
    result["timed_out"] = True
    result["error_category"] = "timeout"
    return result


def _record_outcome(meta: dict, activity_id: str, result: dict) -> None:
    retries = meta.setdefault("retry_by_activity_id", {})
    outcome = result.get("outcome")
    if outcome in {
        OUTCOME_CALCULATED,
        OUTCOME_RECALCULATED,
        OUTCOME_CACHE_HIT,
        OUTCOME_NO_VALID_SEGMENTS,
        OUTCOME_MISSING_FIT_DATA,
        "NOT_APPLICABLE",
    }:
        retries.pop(activity_id, None)
        return
    previous = retries.get(activity_id) or {}
    attempts = int(previous.get("attempts") or 0) + 1
    now = _now()
    retries[activity_id] = {
        "attempts": attempts,
        "status": "failed" if attempts >= MAX_SEGMENT_ATTEMPTS else "pending",
        "quarantined": attempts >= MAX_SEGMENT_ATTEMPTS,
        "error_category": result.get("error_category") or "calculation_error",
        "last_error": str(result.get("error") or outcome)[:256],
        "next_retry_at": None if attempts >= MAX_SEGMENT_ATTEMPTS else (
            now.isoformat() if attempts == 1 else (now + SEGMENT_RETRY_DELAY).isoformat()
        ),
        "updated_at": now.isoformat(),
    }


def _accumulate(summary: dict, result: dict) -> None:
    summary["activities_checked"] += 1
    outcome = result.get("outcome")
    if result.get("timed_out"):
        summary["timed_out"] += 1
        summary["failed"] += 1
    elif outcome == OUTCOME_CALCULATED:
        summary["calculated"] += 1
    elif outcome == OUTCOME_RECALCULATED:
        summary["recalculated"] += 1
    elif outcome == OUTCOME_CACHE_HIT:
        summary["cache_hits"] += 1
    elif outcome == OUTCOME_NO_VALID_SEGMENTS:
        summary["no_valid_segments"] += 1
    elif outcome == OUTCOME_MISSING_FIT_DATA:
        summary["missing_fit_data"] += 1
    elif outcome == OUTCOME_FAILED:
        summary["failed"] += 1
    summary["approved_segments"] += int(result.get("approved_segments") or 0)
    summary["grade_unknown_segments"] += int(result.get("grade_unknown_segments") or 0)
    summary["approved_duration_seconds"] += float(result.get("approved_duration_seconds") or 0.0)
    summary["approved_distance_m"] += float(result.get("approved_distance_m") or 0.0)
    logger.info(
        "steady segment timing activity=%s read=%.4fs hash=%.4fs calc=%.4fs store=%.4fs total=%.4fs outcome=%s",
        result.get("activity_id"),
        float(result.get("fit_read_seconds") or 0.0),
        float(result.get("hash_seconds") or 0.0),
        float(result.get("calculation_seconds") or 0.0),
        float(result.get("storage_seconds") or 0.0),
        float(result.get("elapsed_seconds") or 0.0),
        outcome,
    )


async def run_steady_segment_batch(
    db,
    storage,
    fresh_ids: list[str],
    *,
    retry_limit: int = DEFAULT_RETRY_LIMIT,
    timeout_seconds: Optional[float] = None,
    activity_target=None,
) -> dict:
    """Beregn segmenter for valgte aktiviteter i isolerte prosesser."""
    started = time.perf_counter()
    summary = empty_segment_summary()
    calculator = None
    if not isinstance(getattr(storage, "data_dir", None), (str, Path)):
        summary["elapsed_seconds"] = round(time.perf_counter() - started, 4)
        return summary
    try:
        db.commit()
    except Exception:
        db.rollback()
    try:
        selected = select_segment_activity_ids(db, fresh_ids, retry_limit=retry_limit)
        timeout = timeout_seconds if timeout_seconds is not None else metric_timeout_seconds()
        calculator = IsolatedMetricCalculator(
            db,
            timeout_seconds=timeout,
            activity_target=activity_target or _segment_process_entry,
        )
        database_url = _database_url(db)
        data_dir = _data_dir(storage)
        meta = _read_retry_meta(db)
        seen = set()
        with measure_phase("steady_segments"):
            for activity_id in selected:
                if activity_id in seen:
                    continue
                seen.add(activity_id)
                calculator._release_parent_transaction()
                payload = await calculator._run_async(
                    calculator._activity_target,
                    ({
                        "activity_id": activity_id,
                        "database_url": database_url,
                        "data_dir": data_dir,
                    },),
                    timeout,
                )
                if payload is None:
                    result = _timeout_result(activity_id, timeout)
                elif str(payload.get("activity_id")) != activity_id or payload.get("outcome") is None:
                    result = _child_result(
                        activity_id,
                        outcome=OUTCOME_FAILED,
                        error=str(payload.get("error") or "ugyldig segmentresultat"),
                        error_category=payload.get("error_category") or "calculation_error",
                    )
                else:
                    result = dict(payload)
                _accumulate(summary, result)
                _record_outcome(meta, activity_id, result)
        _write_retry_meta(db, meta)
        pending = meta.get("retry_by_activity_id") or {}
        summary["pending_retry"] = sum(
            1 for record in pending.values() if not record.get("quarantined")
        )
        summary["approved_duration_seconds"] = round(summary["approved_duration_seconds"], 3)
        summary["approved_distance_m"] = round(summary["approved_distance_m"], 2)
        summary["segment_analysis_incomplete"] = bool(
            summary["failed"] or summary["timed_out"] or summary["pending_retry"]
        )
    except Exception:
        logger.exception("Segmentberegning feilet etter lagring av aktivitet og metrikker")
        try:
            db.rollback()
        except Exception:
            pass
        summary["failed"] = max(summary["failed"], 1)
        summary["segment_analysis_incomplete"] = True
    finally:
        if calculator is not None:
            calculator.close()
        summary["elapsed_seconds"] = round(time.perf_counter() - started, 4)
    return summary
