"""Kontrollert historisk rekordanalyse mot lokal database.

Standard og --report-only er skrivebeskyttet. Historisk rekalkulering krever --rebuild.
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path

from sqlalchemy.orm import joinedload

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import settings
from app.database.models import Activity
from app.database.models.records import RecordAchievement, RecordCandidate, RecordHistory, RecordProcessingState
from app.database.readonly_session import readonly_session
from app.database.session import SessionLocal
from app.services.records.record_index_service import ACCEPTED, process_activity, rebuild_history
from app.services.records.record_query_service import effective_quality_status, override_map
from app.storage import DataStorage
from app.utils.activity_filters import is_running_activity


def report_only() -> dict:
    db, engine = readonly_session()
    try:
        activities = (
            db.query(Activity)
            .options(joinedload(Activity.activity_type))
            .all()
        )
        runs = [activity for activity in activities if is_running_activity(activity, include_treadmill=True)]
        candidates = db.query(RecordCandidate).all()
        overrides = override_map(db)
        effective = [effective_quality_status(row, overrides) for row in candidates]
        by_status = Counter(effective)
        by_prefix = Counter(row.record_definition_id.split("_")[0] for row in candidates)
        report = {
            "mode": "report_only",
            "read_only": True,
            "garmin_calls": 0,
            "data_dir": str(settings.DATA_DIR),
            "activities_total": len(activities),
            "running_activities": len(runs),
            "processed": db.query(RecordProcessingState).count(),
            "complete": db.query(RecordProcessingState).filter(RecordProcessingState.status == "COMPLETE").count(),
            "incomplete": db.query(RecordProcessingState).filter(RecordProcessingState.status == "INCOMPLETE").count(),
            "candidates": len(candidates),
            "quality": dict(by_status),
            "categories": dict(by_prefix),
            "history_rows": db.query(RecordHistory).count(),
            "history_improvements": db.query(RecordHistory).filter(RecordHistory.event_type == "NEW_ALL_TIME_RECORD").count(),
            "dashboard_visible": db.query(RecordAchievement).filter(RecordAchievement.dashboard_visible.is_(True)).count(),
        }
        for definition_id in ("dist_600", "dist_1000", "dist_5000", "dist_10000", "dist_21097.5"):
            accepted = [
                row for row in candidates
                if row.record_definition_id == definition_id and effective_quality_status(row, overrides) in ACCEPTED
            ]
            review = [
                row for row in candidates
                if row.record_definition_id == definition_id and effective_quality_status(row, overrides) == "REVIEW_REQUIRED"
            ]
            payload = {"accepted_count": len(accepted), "review_count": len(review)}
            if accepted:
                best = min(accepted, key=lambda row: row.metric_value)
                payload.update({
                    "elapsed_seconds": best.elapsed_seconds,
                    "activity_id": best.activity_id,
                    "date": best.activity_date.isoformat(),
                    "quality_status": best.quality_status,
                    "effective_quality_status": effective_quality_status(best, overrides),
                    "start_distance_m": best.start_distance_m,
                    "end_distance_m": best.end_distance_m,
                })
            elif review:
                best = min(review, key=lambda row: row.metric_value or 1e18)
                payload["best_review"] = {
                    "elapsed_seconds": best.elapsed_seconds,
                    "activity_id": best.activity_id,
                    "date": best.activity_date.isoformat(),
                    "quality_flags": best.quality_flags,
                    "effective_quality_status": effective_quality_status(best, overrides),
                }
            report[definition_id] = payload
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return report
    finally:
        db.close()
        if engine is not None:
            engine.dispose()


def rebuild() -> dict:
    db = SessionLocal()
    storage = DataStorage(settings.DATA_DIR)
    try:
        activities = (
            db.query(Activity)
            .options(joinedload(Activity.activity_type))
            .order_by(Activity.start_time.asc())
            .all()
        )
        runs = [activity for activity in activities if is_running_activity(activity, include_treadmill=True)]
        started = time.perf_counter()
        failed = 0
        series_ok = 0
        for index, activity in enumerate(runs, start=1):
            try:
                result = process_activity(
                    db,
                    storage,
                    activity.activity_id,
                    historical=True,
                    force=True,
                    rebuild=False,
                )
                if result.get("status") == "COMPLETE":
                    series_ok += 1
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                failed += 1
                print(f"FEIL {activity.activity_id}: {exc}")
            if index % 50 == 0:
                print(f"analysert {index}/{len(runs)}")
        rebuild_history(db, historical=True)
        elapsed = time.perf_counter() - started
        candidates = db.query(RecordCandidate).all()
        overrides = override_map(db)
        by_status = Counter(effective_quality_status(row, overrides) for row in candidates)
        by_prefix = Counter(row.record_definition_id.split("_")[0] for row in candidates)
        report = {
            "mode": "rebuild",
            "activities_total": len(activities),
            "running_activities": len(runs),
            "activities_with_series": series_ok,
            "failed": failed,
            "candidates": len(candidates),
            "quality": dict(by_status),
            "categories": dict(by_prefix),
            "history_improvements": db.query(RecordHistory).filter(RecordHistory.event_type == "NEW_ALL_TIME_RECORD").count(),
            "processed": db.query(RecordProcessingState).count(),
            "elapsed_seconds": round(elapsed, 1),
        }
        for definition_id in ("dist_600", "dist_1000", "dist_5000", "dist_10000", "dist_21097.5"):
            rows = [
                row for row in candidates
                if row.record_definition_id == definition_id and effective_quality_status(row, overrides) in ACCEPTED
            ]
            if rows:
                best = min(rows, key=lambda row: row.metric_value)
                report[definition_id] = {
                    "elapsed_seconds": best.elapsed_seconds,
                    "activity_id": best.activity_id,
                    "date": best.activity_date.isoformat(),
                    "quality_status": best.quality_status,
                    "effective_quality_status": effective_quality_status(best, overrides),
                }
            else:
                report[definition_id] = None
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return report
    finally:
        db.close()


def main() -> None:
    if "--rebuild" in sys.argv:
        rebuild()
        return
    report_only()


if __name__ == "__main__":
    main()
