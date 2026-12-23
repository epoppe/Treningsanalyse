"""Lagrede dashboard-svar. Fingeravtrykket ugyldiggjør snapshot når data endres."""

from __future__ import annotations

import threading
from datetime import date, datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database.models import HRV, RestingHeartRate
from ..database.models.activity import Activity, AnalyticsSnapshot

_COMPUTE_LOCK = threading.Lock()


class DashboardSnapshotService:
    def __init__(self, db: Session):
        self.db = db

    @property
    def compute_lock(self) -> threading.Lock:
        return _COMPUTE_LOCK

    def fingerprint(self) -> str:
        activity_count, latest_start, latest_id = self.db.query(
            func.count(Activity.activity_id),
            func.max(Activity.start_time),
            func.max(Activity.activity_id),
        ).one()
        hrv_count, hrv_latest = self.db.query(
            func.count(HRV.id),
            func.max(HRV.measurement_date),
        ).one()
        rhr_count, rhr_latest = self.db.query(
            func.count(RestingHeartRate.id),
            func.max(RestingHeartRate.measurement_date),
        ).one()
        return "|".join(
            [
                str(activity_count or 0),
                str(latest_start or ""),
                str(latest_id or ""),
                str(hrv_count or 0),
                str(hrv_latest or ""),
                str(rhr_count or 0),
                str(rhr_latest or ""),
            ]
        )

    def get(self, metric_key: str, fingerprint: str) -> Optional[Dict[str, Any]]:
        row = self.db.query(AnalyticsSnapshot).filter_by(metric_key=metric_key).first()
        payload = row.payload if row is not None else None
        if not isinstance(payload, dict):
            return None
        if payload.get("fingerprint") != fingerprint:
            return None
        body = payload.get("body")
        return body if isinstance(body, dict) else None

    def put(self, metric_key: str, fingerprint: str, body: Dict[str, Any]) -> None:
        row = self.db.query(AnalyticsSnapshot).filter_by(metric_key=metric_key).first()
        if row is None:
            row = AnalyticsSnapshot(metric_key=metric_key)
            self.db.add(row)
        row.payload = {"fingerprint": fingerprint, "body": body}
        row.calculated_at = datetime.now(timezone.utc)
        self.db.commit()


def plan_snapshot_key(day: date, mesocycle_weeks: int) -> str:
    return f"dashboard_plan:{day.isoformat()}:{int(mesocycle_weeks)}"


def today_snapshot_key(day: date) -> str:
    return f"dashboard_today:{day.isoformat()}"
