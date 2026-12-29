"""Koble registrerte skrivehendelser til endringsloggen."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from ..database.models.activity import Activity
from .activity_time import activity_local_date
from .change_explanation_service import record_cause

logger = logging.getLogger(__name__)


def _safe(action) -> None:
    try:
        action()
    except Exception:
        logger.exception("Kunne ikke registrere endringsårsak")


def record_activity_sync(db: Session, summary: dict, *, source_ref: Optional[str] = None) -> None:
    def _run() -> None:
        added = [str(item) for item in (summary.get("activity_ids") or [])]
        updated = [str(item) for item in (summary.get("updated_activity_ids") or [])]
        if not added and not updated:
            return
        rows = db.query(Activity).filter(Activity.activity_id.in_(added + updated)).all()
        dates = [activity_local_date(row) for row in rows if activity_local_date(row)]
        if not dates:
            return
        start, end = min(dates), max(dates)
        recent_cut = date.today() - timedelta(days=2)
        new_recent = [row for row in rows if str(row.activity_id) in set(added) and (activity_local_date(row) or date.min) >= recent_cut]
        historical_new = [row for row in rows if str(row.activity_id) in set(added) and (activity_local_date(row) or date.max) < recent_cut]
        ref = source_ref or summary.get("requested_start") or "activity_sync"
        if new_recent:
            record_cause(
                db,
                category="new_training",
                idempotency_key=f"activity-new:{ref}:{len(new_recent)}:{end.isoformat()}",
                source_kind="sync",
                source_ref=str(ref),
                affected_start=min(activity_local_date(row) for row in new_recent),
                affected_end=max(activity_local_date(row) for row in new_recent),
                subject_type="activity",
                subject_count=len(new_recent),
                occurred_at=datetime.utcnow(),
            )
        if historical_new:
            record_cause(
                db,
                category="historical_backfill",
                idempotency_key=f"activity-history:{ref}:{len(historical_new)}:{start.isoformat()}",
                source_kind="sync",
                source_ref=str(ref),
                affected_start=start,
                affected_end=end,
                subject_type="activity",
                subject_count=len(historical_new),
                occurred_at=datetime.utcnow(),
            )
        if updated and not added:
            record_cause(
                db,
                category="data_correction",
                idempotency_key=f"activity-update:{ref}:{len(updated)}:{end.isoformat()}",
                source_kind="sync",
                source_ref=str(ref),
                affected_start=start,
                affected_end=end,
                subject_type="activity",
                subject_count=len(updated),
                occurred_at=datetime.utcnow(),
            )
        db.commit()
    _safe(_run)


def record_fit_backfill(db: Session, activity_ids: Iterable[str], *, source_ref: str = "fit") -> None:
    def _run() -> None:
        ids = [str(item) for item in activity_ids]
        if not ids:
            return
        rows = db.query(Activity).filter(Activity.activity_id.in_(ids)).all()
        dates = [activity_local_date(row) for row in rows if activity_local_date(row)]
        if not dates:
            return
        record_cause(
            db,
            category="historical_backfill",
            idempotency_key=f"fit:{source_ref}:{len(ids)}:{min(dates).isoformat()}:{max(dates).isoformat()}",
            source_kind="sync",
            source_ref=source_ref,
            affected_start=min(dates),
            affected_end=max(dates),
            subject_type="activity_hr",
            subject_count=len(ids),
            occurred_at=datetime.utcnow(),
        )
        db.commit()
    _safe(_run)


def record_health_sync(db: Session, start: date, end: date, *, source_ref: str) -> None:
    def _run() -> None:
        category = "historical_backfill" if start < date.today() - timedelta(days=14) else "new_health"
        record_cause(
            db,
            category=category,
            idempotency_key=f"health:{source_ref}:{start.isoformat()}:{end.isoformat()}",
            source_kind="sync",
            source_ref=source_ref,
            affected_start=start,
            affected_end=end,
            subject_type="health",
            occurred_at=datetime.utcnow(),
        )
        db.commit()
    _safe(_run)


def record_repair(db: Session, *, job_id: str, start: Optional[date], end: Optional[date]) -> None:
    def _run() -> None:
        record_cause(
            db,
            category="historical_backfill" if start and start < date.today() - timedelta(days=14) else "data_correction",
            idempotency_key=f"repair:{job_id}",
            source_kind="repair",
            source_ref=job_id,
            affected_start=start,
            affected_end=end,
            subject_type="repair",
            occurred_at=datetime.utcnow(),
        )
        db.commit()
    _safe(_run)


def record_settings(db: Session, *, source_ref: str) -> None:
    def _run() -> None:
        record_cause(
            db,
            category="settings_change",
            idempotency_key=f"settings:{source_ref}",
            source_kind="settings",
            source_ref=source_ref,
            subject_type="settings",
            occurred_at=datetime.utcnow(),
        )
        db.commit()
    _safe(_run)


def record_classification(db: Session, activity_id: str, activity_day: Optional[date]) -> None:
    def _run() -> None:
        record_cause(
            db,
            category="classification",
            idempotency_key=f"classification:{activity_id}:{datetime.utcnow().strftime('%Y%m%d%H%M%S')}",
            source_kind="manual",
            source_ref=str(activity_id),
            affected_start=activity_day,
            affected_end=activity_day,
            subject_type="classification",
            subject_count=1,
            occurred_at=datetime.utcnow(),
        )
        db.commit()
    _safe(_run)
