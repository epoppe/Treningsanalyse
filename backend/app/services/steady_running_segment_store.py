"""Inkrementell lagring av stabile løpssegmenter for én aktivitet.

Beregning, lagring og lesing er skilt. Valideringsscriptet bruker fortsatt
bare den rene beregningsfunksjonen og skriver ikke hit.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from ..database.models.steady_running_segment import SteadyRunningSegmentRecord, SteadyRunningSegmentState
from ..utils.activity_filters import RUNNING_TYPE_KEYS
from .comparable_session_service import pace_seconds_per_km, speed_kmh
from .metric_provenance_service import compute_source_hash
from .steady_running_segment_service import (
    ALGORITHM_VERSION,
    algorithm_parameters,
    identify_steady_running_segments,
)

logger = logging.getLogger(__name__)

SOURCE_HASH_VERSION = "steady-running-source-v1"
SOURCE_VALUE_COLUMNS = ("speed", "heart_rate", "distance", "altitude", "cadence", "temperature")

OUTCOME_CALCULATED = "CALCULATED"
OUTCOME_CACHE_HIT = "CACHE_HIT"
OUTCOME_RECALCULATED = "RECALCULATED"
OUTCOME_NO_VALID_SEGMENTS = "NO_VALID_SEGMENTS"
OUTCOME_MISSING_FIT_DATA = "MISSING_FIT_DATA"
OUTCOME_NOT_APPLICABLE = "NOT_APPLICABLE"
OUTCOME_FAILED = "FAILED"

STATUS_CALCULATED = "CALCULATED"
STATUS_NO_VALID_SEGMENTS = "NO_VALID_SEGMENTS"
STATUS_NOT_APPLICABLE = "NOT_APPLICABLE"
STATUS_MISSING_FIT_DATA = "MISSING_FIT_DATA"
STATUS_STALE = "STALE"
STATUS_FAILED = "FAILED"

REUSABLE_STATUSES = frozenset(
    {
        STATUS_CALCULATED,
        STATUS_NO_VALID_SEGMENTS,
        STATUS_NOT_APPLICABLE,
        STATUS_MISSING_FIT_DATA,
    }
)
CURRENT_RESULT_STATUSES = frozenset(
    {
        STATUS_CALCULATED,
        STATUS_NO_VALID_SEGMENTS,
        STATUS_NOT_APPLICABLE,
    }
)

_LOCKS_GUARD = threading.Lock()
_ACTIVITY_LOCKS: Dict[str, threading.Lock] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _activity_lock(activity_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _ACTIVITY_LOCKS.get(activity_id)
        if lock is None:
            lock = threading.Lock()
            _ACTIVITY_LOCKS[activity_id] = lock
        return lock


def parameter_hash() -> str:
    """Hash av gjeldende terskler. Endring gjør lagrede resultater foreldet."""
    return compute_source_hash(
        {
            "algorithm_parameters": algorithm_parameters(),
            "running_type_keys": sorted(RUNNING_TYPE_KEYS),
        }
    )


def _finite_numeric(series: pd.Series) -> np.ndarray:
    numeric = pd.to_numeric(series, errors="coerce")
    values = numeric.to_numpy(dtype=float, copy=True)
    values[~np.isfinite(values)] = np.nan
    return values


def compute_steady_running_source_hash(
    fit_series: Optional[pd.DataFrame],
    activity_type_key: Optional[str],
) -> str:
    """Deterministisk hash av de normaliserte feltene segmenteringen bruker."""
    digest = hashlib.sha256()
    digest.update(SOURCE_HASH_VERSION.encode("utf-8"))
    type_key = (activity_type_key or "").strip().lower().encode("utf-8")
    digest.update(len(type_key).to_bytes(4, "little"))
    digest.update(type_key)

    if fit_series is None or getattr(fit_series, "empty", True):
        digest.update(b"\x00missing")
        return digest.hexdigest()
    if "timestamp" not in fit_series.columns:
        digest.update(b"\x00invalid")
        return digest.hexdigest()

    columns: Dict[str, Any] = {"timestamp": fit_series["timestamp"]}
    for name in SOURCE_VALUE_COLUMNS:
        columns[name] = fit_series[name] if name in fit_series.columns else np.nan
    frame = pd.DataFrame(columns)
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True)
    frame = frame.dropna(subset=["timestamp"]).sort_values("timestamp")
    frame = frame.drop_duplicates(subset=["timestamp"], keep="last").reset_index(drop=True)
    if frame.empty:
        digest.update(b"\x00invalid")
        return digest.hexdigest()

    timestamps = frame["timestamp"].astype("int64").to_numpy(dtype="<i8", copy=False)
    digest.update(len(timestamps).to_bytes(8, "little"))
    digest.update(timestamps.tobytes())
    for name in SOURCE_VALUE_COLUMNS:
        values = _finite_numeric(frame[name])
        missing = ~np.isfinite(values)
        digest.update(missing.astype(np.uint8).tobytes())
        stored = values.copy()
        stored[missing] = 0.0
        digest.update(stored.astype("<f8", copy=False).tobytes())
    return digest.hexdigest()


def _fit_series_missing(fit_series: Optional[pd.DataFrame]) -> bool:
    return fit_series is None or getattr(fit_series, "empty", True)


def _state_payload(row: Optional[SteadyRunningSegmentState]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    return {
        "activity_id": row.activity_id,
        "algorithm_version": row.algorithm_version,
        "source_hash": row.source_hash,
        "parameter_hash": row.parameter_hash,
        "calculated_at": None if row.calculated_at is None else _as_utc(row.calculated_at).isoformat(),
        "status": row.status,
        "segment_count": row.segment_count,
        "grade_unknown_count": row.grade_unknown_count,
        "approved_duration_seconds": row.approved_duration_seconds,
        "approved_distance_m": row.approved_distance_m,
        "diagnostics": row.diagnostics_json,
        "last_attempt_at": None if row.last_attempt_at is None else _as_utc(row.last_attempt_at).isoformat(),
        "last_error": row.last_error,
        "last_attempt_status": row.last_attempt_status,
        "is_current": row.status in CURRENT_RESULT_STATUSES,
    }


def _segment_payload(row: SteadyRunningSegmentRecord) -> Dict[str, Any]:
    mean_speed = row.mean_speed_mps
    pace = None if mean_speed is None else pace_seconds_per_km(mean_speed)
    flags = row.quality_flags or []
    return {
        "activity_id": row.activity_id,
        "segment_index": row.segment_index,
        "start_timestamp": row.start_timestamp,
        "end_timestamp": row.end_timestamp,
        "start_offset_seconds": row.start_offset_seconds,
        "end_offset_seconds": row.end_offset_seconds,
        "duration_seconds": row.duration_seconds,
        "distance_m": row.distance_m,
        "mean_speed_mps": mean_speed,
        "mean_speed_kmh": None if mean_speed is None else round(speed_kmh(mean_speed), 3),
        "pace_seconds_per_km": None if pace is None else round(float(pace), 2),
        "speed_cv_pct": row.speed_cv_pct,
        "mean_heart_rate": row.mean_heart_rate,
        "median_heart_rate": row.median_heart_rate,
        "heart_rate_mad": row.heart_rate_mad,
        "heart_rate_drift_bpm": row.heart_rate_drift_bpm,
        "mean_grade_pct": row.mean_grade_pct,
        "median_grade_pct": row.median_grade_pct,
        "grade_variability": row.grade_variability,
        "elevation_gain_m": row.elevation_gain_m,
        "elevation_loss_m": row.elevation_loss_m,
        "mean_cadence": row.mean_cadence,
        "mean_temperature": row.mean_temperature,
        "heart_rate_coverage_pct": row.heart_rate_coverage_pct,
        "speed_coverage_pct": row.speed_coverage_pct,
        "grade_unknown": bool(row.grade_unknown),
        "quality_flags": list(flags),
        "algorithm_version": row.algorithm_version,
    }


def get_segment_state(db: Session, activity_id: Any) -> Optional[Dict[str, Any]]:
    row = db.get(SteadyRunningSegmentState, str(activity_id))
    return _state_payload(row)


def get_segments(db: Session, activity_id: Any) -> Dict[str, Any]:
    """Les lagrede segmenter. Foreldede rader returneres ikke som gjeldende resultat."""
    state = db.get(SteadyRunningSegmentState, str(activity_id))
    if state is None or state.status not in CURRENT_RESULT_STATUSES:
        return {
            "state": _state_payload(state),
            "segments": [],
            "grade_unknown_segments": [],
            "current": False,
        }
    rows = (
        db.query(SteadyRunningSegmentRecord)
        .filter(SteadyRunningSegmentRecord.activity_id == str(activity_id))
        .order_by(SteadyRunningSegmentRecord.segment_index)
        .all()
    )
    approved = [_segment_payload(row) for row in rows if not row.grade_unknown]
    unknown = [_segment_payload(row) for row in rows if row.grade_unknown]
    return {
        "state": _state_payload(state),
        "segments": approved,
        "grade_unknown_segments": unknown,
        "current": True,
    }


def _hashes_match(state: SteadyRunningSegmentState, source_hash: str, params_hash: str) -> bool:
    return (
        state.status in REUSABLE_STATUSES
        and state.source_hash == source_hash
        and state.parameter_hash == params_hash
        and state.algorithm_version == ALGORITHM_VERSION
    )


def needs_recalculation(
    db: Session,
    activity_id: Any,
    fit_series: Optional[pd.DataFrame],
    *,
    activity_type_key: str = "running",
    source_hash: Optional[str] = None,
    params_hash: Optional[str] = None,
) -> bool:
    state = db.get(SteadyRunningSegmentState, str(activity_id))
    if state is None:
        return True
    digest = source_hash or compute_steady_running_source_hash(fit_series, activity_type_key)
    return not _hashes_match(state, digest, params_hash or parameter_hash())


def _record_from_segment(activity_id: str, segment: Dict[str, Any], grade_unknown: bool) -> SteadyRunningSegmentRecord:
    return SteadyRunningSegmentRecord(
        activity_id=activity_id,
        segment_index=int(segment["segment_index"]),
        start_timestamp=str(segment["start_timestamp"]),
        end_timestamp=str(segment["end_timestamp"]),
        start_offset_seconds=float(segment["start_offset_seconds"]),
        end_offset_seconds=float(segment["end_offset_seconds"]),
        duration_seconds=float(segment["duration_seconds"]),
        distance_m=segment.get("distance_m"),
        mean_speed_mps=segment.get("mean_speed_mps"),
        speed_cv_pct=segment.get("speed_cv_pct"),
        mean_heart_rate=segment.get("mean_heart_rate"),
        median_heart_rate=segment.get("median_heart_rate"),
        heart_rate_mad=segment.get("heart_rate_mad"),
        heart_rate_drift_bpm=segment.get("heart_rate_drift_bpm"),
        mean_grade_pct=segment.get("mean_grade_pct"),
        median_grade_pct=segment.get("median_grade_pct"),
        grade_variability=segment.get("grade_variability"),
        elevation_gain_m=segment.get("elevation_gain_m"),
        elevation_loss_m=segment.get("elevation_loss_m"),
        mean_cadence=segment.get("mean_cadence"),
        mean_temperature=segment.get("mean_temperature"),
        heart_rate_coverage_pct=segment.get("heart_rate_coverage_pct"),
        speed_coverage_pct=segment.get("speed_coverage_pct"),
        grade_unknown=grade_unknown,
        quality_flags=list(segment.get("quality_flags") or []),
        algorithm_version=str(segment.get("algorithm_version") or ALGORITHM_VERSION),
    )


def _result(
    outcome: str,
    db: Session,
    activity_id: str,
) -> Dict[str, Any]:
    stored = get_segments(db, activity_id)
    stored["outcome"] = outcome
    return stored


def _newer_result_already_stored(
    state: Optional[SteadyRunningSegmentState],
    *,
    started_at: datetime,
    source_hash: str,
    params_hash: str,
) -> bool:
    if state is None or state.status not in REUSABLE_STATUSES:
        return False
    calculated_at = _as_utc(state.calculated_at) or _as_utc(state.last_attempt_at)
    if calculated_at is None or calculated_at < started_at:
        return False
    return not (
        state.source_hash == source_hash
        and state.parameter_hash == params_hash
        and state.algorithm_version == ALGORITHM_VERSION
    )


def _mark_attempt_failure(
    db: Session,
    activity_id: str,
    *,
    source_hash: Optional[str],
    error: str,
    attempted_at: datetime,
) -> None:
    state = db.get(SteadyRunningSegmentState, activity_id)
    if state is None:
        state = SteadyRunningSegmentState(
            activity_id=activity_id,
            status=STATUS_FAILED,
            segment_count=0,
            grade_unknown_count=0,
            approved_duration_seconds=0.0,
            approved_distance_m=0.0,
        )
        db.add(state)
    elif state.status in CURRENT_RESULT_STATUSES and source_hash is not None and state.source_hash != source_hash:
        state.status = STATUS_STALE
    state.last_attempt_at = attempted_at
    state.last_attempt_status = OUTCOME_FAILED
    state.last_error = error
    db.commit()


def _store_missing_fit(
    db: Session,
    activity_id: str,
    *,
    source_hash: str,
    params_hash: str,
    attempted_at: datetime,
) -> Dict[str, Any]:
    """Manglende FIT er ikke et vellykket resultat med null segmenter."""
    state = db.get(SteadyRunningSegmentState, activity_id)
    if state is not None and state.status in CURRENT_RESULT_STATUSES:
        state.status = STATUS_STALE
        state.last_attempt_at = attempted_at
        state.last_attempt_status = OUTCOME_MISSING_FIT_DATA
        state.last_error = None
        db.commit()
        return _result(OUTCOME_MISSING_FIT_DATA, db, activity_id)

    if state is None:
        state = SteadyRunningSegmentState(
            activity_id=activity_id,
            segment_count=0,
            grade_unknown_count=0,
            approved_duration_seconds=0.0,
            approved_distance_m=0.0,
        )
        db.add(state)
    state.algorithm_version = ALGORITHM_VERSION
    state.source_hash = source_hash
    state.parameter_hash = params_hash
    state.calculated_at = None
    state.status = STATUS_MISSING_FIT_DATA
    state.segment_count = 0
    state.grade_unknown_count = 0
    state.approved_duration_seconds = 0.0
    state.approved_distance_m = 0.0
    state.diagnostics_json = None
    state.last_attempt_at = attempted_at
    state.last_attempt_status = OUTCOME_MISSING_FIT_DATA
    state.last_error = None
    db.commit()
    return _result(OUTCOME_MISSING_FIT_DATA, db, activity_id)


def calculate_and_store_segments(
    db: Session,
    activity_id: Any,
    fit_series: Optional[pd.DataFrame],
    activity_type_key: str = "running",
    *,
    force: bool = False,
    source_hash: Optional[str] = None,
    params_hash: Optional[str] = None,
    timings: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """Beregn ved behov og lagre segmenter for én aktivitet."""
    activity_key = str(activity_id)
    with _activity_lock(activity_key):
        return _calculate_and_store_locked(
            db,
            activity_key,
            fit_series,
            activity_type_key,
            force=force,
            source_hash=source_hash,
            params_hash=params_hash,
            timings=timings,
        )


def _calculate_and_store_locked(
    db: Session,
    activity_id: str,
    fit_series: Optional[pd.DataFrame],
    activity_type_key: str,
    *,
    force: bool,
    source_hash: Optional[str] = None,
    params_hash: Optional[str] = None,
    timings: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    import time

    started_at = _utcnow()
    hash_started = time.perf_counter()
    params_hash = params_hash or parameter_hash()
    source_hash = source_hash or compute_steady_running_source_hash(fit_series, activity_type_key)
    if timings is not None:
        timings["hash_seconds"] = timings.get("hash_seconds", 0.0) + (time.perf_counter() - hash_started)
    state = db.get(SteadyRunningSegmentState, activity_id)

    if not force and state is not None and _hashes_match(state, source_hash, params_hash):
        return _result(OUTCOME_CACHE_HIT, db, activity_id)

    if _fit_series_missing(fit_series):
        try:
            return _store_missing_fit(
                db,
                activity_id,
                source_hash=source_hash,
                params_hash=params_hash,
                attempted_at=_utcnow(),
            )
        except Exception as exc:
            db.rollback()
            _mark_attempt_failure(
                db,
                activity_id,
                source_hash=source_hash,
                error=str(exc),
                attempted_at=_utcnow(),
            )
            return _result(OUTCOME_FAILED, db, activity_id)

    type_key = (activity_type_key or "").lower()
    if type_key not in RUNNING_TYPE_KEYS:
        try:
            computed = identify_steady_running_segments(
                activity_id,
                fit_series,
                activity_type_key=activity_type_key,
            )
            return _persist_calculation(
                db,
                activity_id,
                computed,
                source_hash=source_hash,
                params_hash=params_hash,
                started_at=started_at,
                status=STATUS_NOT_APPLICABLE,
                outcome=OUTCOME_NOT_APPLICABLE,
                force=force,
            )
        except Exception as exc:
            db.rollback()
            logger.warning("Kunne ikke lagre ikke-aktuell aktivitet %s: %s", activity_id, exc)
            _mark_attempt_failure(
                db,
                activity_id,
                source_hash=source_hash,
                error=str(exc),
                attempted_at=_utcnow(),
            )
            return _result(OUTCOME_FAILED, db, activity_id)

    calc_started = time.perf_counter()
    try:
        computed = identify_steady_running_segments(
            activity_id,
            fit_series,
            activity_type_key=activity_type_key,
        )
    except Exception as exc:
        db.rollback()
        logger.warning("Segmentberegning feilet for %s: %s", activity_id, exc)
        _mark_attempt_failure(
            db,
            activity_id,
            source_hash=source_hash,
            error=str(exc),
            attempted_at=_utcnow(),
        )
        return _result(OUTCOME_FAILED, db, activity_id)
    if timings is not None:
        timings["calculation_seconds"] = time.perf_counter() - calc_started

    approved = list(computed.get("segments") or [])
    status = STATUS_CALCULATED if approved else STATUS_NO_VALID_SEGMENTS
    had_previous = state is not None and state.calculated_at is not None
    if status == STATUS_NO_VALID_SEGMENTS:
        outcome = OUTCOME_NO_VALID_SEGMENTS
    elif had_previous:
        outcome = OUTCOME_RECALCULATED
    else:
        outcome = OUTCOME_CALCULATED

    store_started = time.perf_counter()
    try:
        stored = _persist_calculation(
            db,
            activity_id,
            computed,
            source_hash=source_hash,
            params_hash=params_hash,
            started_at=started_at,
            status=status,
            outcome=outcome,
            force=force,
        )
        if timings is not None:
            timings["storage_seconds"] = time.perf_counter() - store_started
        return stored
    except Exception as exc:
        db.rollback()
        logger.warning("Lagring av løpssegmenter feilet for %s: %s", activity_id, exc)
        _mark_attempt_failure(
            db,
            activity_id,
            source_hash=source_hash,
            error=str(exc),
            attempted_at=_utcnow(),
        )
        return _result(OUTCOME_FAILED, db, activity_id)


def _persist_calculation(
    db: Session,
    activity_id: str,
    computed: Dict[str, Any],
    *,
    source_hash: str,
    params_hash: str,
    started_at: datetime,
    status: str,
    outcome: str,
    force: bool,
) -> Dict[str, Any]:
    db.expire_all()
    current = db.get(SteadyRunningSegmentState, activity_id)
    if _newer_result_already_stored(
        current,
        started_at=started_at,
        source_hash=source_hash,
        params_hash=params_hash,
    ):
        stored_outcome = current.last_attempt_status if current is not None else outcome
        return _result(stored_outcome or OUTCOME_CACHE_HIT, db, activity_id)

    if not force and current is not None and _hashes_match(current, source_hash, params_hash):
        # En parallell skriver rakk å lagre samme resultat.
        return _result(OUTCOME_CACHE_HIT, db, activity_id)

    approved = list(computed.get("segments") or [])
    unknown = list(computed.get("grade_unknown_segments") or [])
    diagnostics = dict(computed.get("diagnostics") or {})
    now = _utcnow()

    db.query(SteadyRunningSegmentRecord).filter(
        SteadyRunningSegmentRecord.activity_id == activity_id
    ).delete(synchronize_session=False)

    for segment in approved:
        db.add(_record_from_segment(activity_id, segment, False))
    for segment in unknown:
        db.add(_record_from_segment(activity_id, segment, True))

    if current is None:
        current = SteadyRunningSegmentState(activity_id=activity_id)
        db.add(current)
    current.algorithm_version = ALGORITHM_VERSION
    current.source_hash = source_hash
    current.parameter_hash = params_hash
    current.calculated_at = now
    current.status = status
    current.segment_count = len(approved)
    current.grade_unknown_count = len(unknown)
    current.approved_duration_seconds = float(diagnostics.get("approved_duration_seconds") or 0.0)
    current.approved_distance_m = float(diagnostics.get("approved_distance_m") or 0.0)
    current.diagnostics_json = diagnostics
    current.last_attempt_at = now
    current.last_attempt_status = outcome
    current.last_error = None
    db.flush()
    db.commit()
    return _result(outcome, db, activity_id)
