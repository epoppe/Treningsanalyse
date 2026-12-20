"""Valideringsrapport etter synkronisering."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from ..database.models.activity import Activity
from ..database.models.sleep import HRV
from ..storage import DataStorage
from .activity_time import activity_local_date


def build_sync_validation_report(
    db: Session,
    storage: DataStorage,
    start_date: datetime,
    end_date: datetime,
    activity_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Bygg kort kvalitetsrapport for økter i synkperioden."""
    if start_date.tzinfo is None:
        start_date = start_date.replace(tzinfo=timezone.utc)
    if end_date.tzinfo is None:
        end_date = end_date.replace(tzinfo=timezone.utc)

    query = db.query(
        Activity.activity_id, Activity.activity_name, Activity.start_time, Activity.local_start_date,
        Activity.fatigue_resistance_score, Activity.decoupling_percent,
    )
    if activity_ids is not None:
        query = query.filter(Activity.activity_id.in_(activity_ids))
    else:
        query = query.filter(Activity.start_time >= start_date, Activity.start_time <= end_date)
    activities = query.order_by(Activity.start_time.desc()).all()
    days = {activity_local_date(row) for row in activities if row.start_time}
    hrv_days = {
        row.measurement_date for row in db.query(HRV.measurement_date).filter(
            HRV.measurement_date.between(min(days), max(days))
        )
    } if days else set()
    fit_ids = storage.existing_fit_ids() if activities else set()

    rows: List[Dict[str, Any]] = []
    with_fit = 0
    with_fatigue = 0
    with_decoupling = 0
    with_hrv = 0

    for act in activities:
        aid = str(act.activity_id)
        has_fit = aid in fit_ids
        has_fatigue = act.fatigue_resistance_score is not None
        has_decoupling = act.decoupling_percent is not None
        local_day = activity_local_date(act) if act.start_time else None
        has_hrv = local_day in hrv_days

        if has_fit:
            with_fit += 1
        if has_fatigue:
            with_fatigue += 1
        if has_decoupling:
            with_decoupling += 1
        if has_hrv:
            with_hrv += 1

        rows.append(
            {
                "activity_id": aid,
                "name": act.activity_name,
                "date": local_day.isoformat() if local_day else None,
                "has_fit": has_fit,
                "has_fatigue": has_fatigue,
                "has_decoupling": has_decoupling,
                "has_hrv": has_hrv,
            }
        )

    total = len(activities)
    return {
        "total_activities": total,
        "with_fit": with_fit,
        "with_fatigue": with_fatigue,
        "with_decoupling": with_decoupling,
        "with_hrv": with_hrv,
        "summary_text": (
            f"Kontrollert {total} økt(er): {with_fit} med FIT, {with_fatigue} med tretthetsanalyse, "
            f"{with_decoupling} med aerob dekobling, {with_hrv} med HRV på øktdato"
        ),
        "activities": rows,
    }
