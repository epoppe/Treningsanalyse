"""Felles lagring av beregnede snapshots med fingeravtrykk."""

from __future__ import annotations

import json
import os
from datetime import date, datetime, time, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database.models.activity import Activity, AnalyticsSnapshot
from ..database.models.lactate_threshold_history import LactateThresholdHistory
from .dashboard_snapshot_service import DashboardSnapshotService


def parquet_mtime(storage: Optional[Any]) -> float:
    path = getattr(storage, "activity_details_file", None) if storage is not None else None
    if not path:
        return 0.0
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def effort_fingerprint(db: Session, storage: Optional[Any] = None) -> str:
    count, latest = db.query(
        func.count(Activity.activity_id),
        func.max(Activity.start_time),
    ).one()
    return f"{count or 0}|{latest or ''}|{parquet_mtime(storage)}"


def analysis_fingerprint(db: Session, storage: Optional[Any] = None) -> str:
    latest_lt = (
        db.query(
            LactateThresholdHistory.observed_at,
            LactateThresholdHistory.lactate_threshold_heart_rate,
        )
        .order_by(LactateThresholdHistory.observed_at.desc())
        .first()
    )
    lt_part = ""
    if latest_lt is not None:
        lt_part = f"{latest_lt[0] or ''}|{latest_lt[1] or ''}"
    return "|".join(
        [
            DashboardSnapshotService(db).fingerprint(),
            effort_fingerprint(db, storage),
            lt_part,
        ]
    )


def asof_fingerprint(db: Session, day: date, storage: Optional[Any] = None) -> str:
    cutoff = datetime.combine(day, time.max)
    latest = (
        db.query(func.max(Activity.start_time))
        .filter(Activity.start_time <= cutoff)
        .scalar()
    )
    count = (
        db.query(func.count(Activity.activity_id))
        .filter(Activity.start_time <= cutoff)
        .scalar()
    )
    return f"{day.isoformat()}|{count or 0}|{latest or ''}|{parquet_mtime(storage)}"


def _json_default(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if hasattr(value, "item"):
        return value.item()
    return str(value)


def json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, default=_json_default))


def load_snapshot_body(db: Session, metric_key: str, fingerprint: str) -> Optional[Any]:
    row = db.query(AnalyticsSnapshot).filter_by(metric_key=metric_key).first()
    payload = row.payload if row is not None else None
    if not isinstance(payload, dict):
        return None
    if payload.get("fingerprint") != fingerprint:
        return None
    if "body" not in payload:
        return None
    return payload.get("body")


def store_snapshot_body(db: Session, metric_key: str, fingerprint: str, body: Any) -> None:
    try:
        row = db.query(AnalyticsSnapshot).filter_by(metric_key=metric_key).first()
        if row is None:
            row = AnalyticsSnapshot(metric_key=metric_key)
            db.add(row)
        row.payload = {"fingerprint": fingerprint, "body": json_safe(body)}
        row.calculated_at = datetime.now(timezone.utc)
        db.commit()
    except Exception:
        db.rollback()


def snapshot_payload_is_current(payload: Optional[Dict[str, Any]], fingerprint: str) -> bool:
    return isinstance(payload, dict) and payload.get("fingerprint") == fingerprint
