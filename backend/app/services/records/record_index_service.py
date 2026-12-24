"""Indeksering, historikk og idempotent rekordbehandling."""

from __future__ import annotations

import hashlib
import threading
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session, joinedload

from ...database.models.activity import Activity
from ...database.models.records import (
    RecordAchievement,
    RecordAthleteProfile,
    RecordCandidate,
    RecordDefinition,
    RecordHistory,
    RecordIndexJob,
    RecordMilestone,
    RecordOverride,
    RecordProcessingState,
)
from ...database.models.route import RouteMembership
from ...database.models.segment import Segment, SegmentEffort
from ...storage import DataStorage
from ...utils.activity_filters import is_running_activity
from ..activity_time import activity_local_date
from . import ALGORITHM_VERSION, DEFINITION_VERSION
from .record_definitions import DEFAULT_FAVORITE_DISTANCES_M, DEFAULT_MILESTONES, all_definitions
from .record_engine import extract_activity_candidates
from .record_quality import milestone_reached

ACCEPTED = {"AUTO_ACCEPTED", "VERIFIED"}
_JOB_LOCK = threading.Lock()
_JOB_THREAD: Optional[threading.Thread] = None

EVENT_PRIORITY = {
    "NEW_ALL_TIME_RECORD": 1,
    "NEW_MILESTONE": 3,
    "NEW_DURABILITY_RECORD": 4,
    "NEW_AGE_RECORD": 5,
    "NEW_YEAR_BEST": 6,
    "NEW_HR_RECORD": 7,
    "TOP_3_PERFORMANCE": 8,
    "NEW_SEGMENT_RECORD": 9,
    "NEW_ROUTE_RECORD": 9,
    "NEAR_RECORD": 10,
    "FIRST_QUALIFIED_RESULT": 11,
    "TOP_10_PERFORMANCE": 12,
    "NEW_365_DAY_BEST": 6,
}


def ensure_definitions(db: Session) -> None:
    expected = len(all_definitions())
    existing_count = db.query(RecordDefinition).count()
    milestone_count = db.query(RecordMilestone).count()
    profile = db.get(RecordAthleteProfile, 1)
    if existing_count >= expected and milestone_count >= len(DEFAULT_MILESTONES) and profile is not None:
        return
    existing = {row.record_definition_id for row in db.query(RecordDefinition.record_definition_id).all()}
    for item in all_definitions():
        if item["record_definition_id"] in existing:
            continue
        db.add(RecordDefinition(
            record_definition_id=item["record_definition_id"],
            name=item["name"],
            description=item.get("description"),
            category=item["category"],
            sport_type=item.get("sport_type") or "running",
            metric=item["metric"],
            optimization_direction=item["optimization_direction"],
            distance_m=item.get("distance_m"),
            duration_seconds=item.get("duration_seconds"),
            minimum_prior_distance_m=item.get("minimum_prior_distance_m"),
            minimum_prior_duration_seconds=item.get("minimum_prior_duration_seconds"),
            maximum_average_hr=item.get("maximum_average_hr"),
            target_speed=item.get("target_speed"),
            speed_tolerance=item.get("speed_tolerance"),
            quality_policy=item.get("quality_policy"),
            time_basis=item.get("time_basis"),
            adjustment_type=item.get("adjustment_type"),
            definition_version=item["definition_version"],
            payload=item,
        ))
    for milestone_id, distance, threshold, comparison in DEFAULT_MILESTONES:
        if db.get(RecordMilestone, milestone_id) is None:
            db.add(RecordMilestone(
                milestone_id=milestone_id,
                distance_m=distance,
                threshold_seconds=threshold,
                comparison=comparison,
                user_defined=False,
            ))
    if db.get(RecordAthleteProfile, 1) is None:
        db.add(RecordAthleteProfile(
            id=1,
            favorite_distances=DEFAULT_FAVORITE_DISTANCES_M,
            notify_categories=["distance", "milestone", "segment"],
            updated_at=datetime.utcnow(),
        ))
    db.commit()


def _active_override(db: Session, candidate_id: str) -> Optional[RecordOverride]:
    return (
        db.query(RecordOverride)
        .filter(RecordOverride.candidate_id == candidate_id, RecordOverride.active.is_(True))
        .order_by(RecordOverride.id.desc())
        .first()
    )


def effective_status(db: Session, candidate: RecordCandidate) -> str:
    override = _active_override(db, candidate.candidate_id)
    if override is None:
        return candidate.quality_status
    if override.action == "reject":
        return "REJECTED"
    if override.action == "approve":
        return "VERIFIED"
    if override.action == "exclude":
        return "REJECTED"
    if override.action == "document_test":
        return "VERIFIED"
    return candidate.quality_status


def _better(direction: str, new_value: float, old_value: Optional[float]) -> bool:
    if old_value is None:
        return True
    if direction == "MINIMIZE":
        return new_value < old_value - 1e-6
    return new_value > old_value + 1e-6


def _improvement(direction: str, previous: Optional[float], current: float) -> tuple[Optional[float], Optional[float]]:
    if previous is None:
        return None, None
    if direction == "MINIMIZE":
        delta = previous - current
        pct = None if previous == 0 else 100.0 * delta / previous
        return delta, pct
    delta = current - previous
    pct = None if previous == 0 else 100.0 * delta / previous
    return delta, pct


def process_activity(
    db: Session,
    storage: DataStorage,
    activity_id: str,
    *,
    historical: bool = False,
    force: bool = False,
    rebuild: bool = True,
) -> dict[str, Any]:
    ensure_definitions(db)
    activity = (
        db.query(Activity)
        .options(joinedload(Activity.activity_type))
        .filter(Activity.activity_id == str(activity_id))
        .first()
    )
    if activity is None:
        return {"status": "missing", "activity_id": activity_id}
    if not is_running_activity(activity, include_treadmill=True):
        state = db.get(RecordProcessingState, str(activity_id)) or RecordProcessingState(activity_id=str(activity_id))
        state.status = "SKIPPED_TYPE"
        state.algorithm_version = ALGORITHM_VERSION
        state.updated_at = datetime.utcnow()
        db.merge(state)
        db.commit()
        return {"status": "SKIPPED_TYPE", "activity_id": activity_id}

    frame = None
    try:
        frame = storage.get_activity_details(int(activity.activity_id))
    except (TypeError, ValueError):
        frame = None

    extracted = extract_activity_candidates(
        frame,
        activity_type=(activity.activity_type.type_key if activity.activity_type else ""),
        activity_distance_m=activity.distance,
        temperature=activity.temperature,
    )
    processing_hash = _processing_hash(db, str(activity_id), extracted["source_data_hash"])
    state = db.get(RecordProcessingState, str(activity_id))
    if (
        state
        and not force
        and state.source_data_hash == processing_hash
        and state.algorithm_version == ALGORITHM_VERSION
        and state.status in {"COMPLETE", "INCOMPLETE"}
    ):
        return {"status": state.status, "activity_id": activity_id, "idempotent": True}

    previous_definitions = {
        row[0]
        for row in db.query(RecordCandidate.record_definition_id)
        .filter(RecordCandidate.activity_id == str(activity_id))
        .all()
    }
    db.query(RecordCandidate).filter(RecordCandidate.activity_id == str(activity_id)).delete()
    local_day = activity_local_date(activity)
    start = activity.start_time
    stored = 0
    for item in extracted["candidates"]:
        effort = item["effort"]
        quality = item["quality"]
        candidate_id = hashlib.sha1(f"{activity_id}:{item['record_definition_id']}:best".encode()).hexdigest()[:16]
        start_ts = None
        end_ts = None
        if start is not None and effort.get("start_elapsed_s") is not None:
            start_ts = start + timedelta(seconds=float(effort["start_elapsed_s"]))
            end_ts = start + timedelta(seconds=float(effort["end_elapsed_s"]))
        db.add(RecordCandidate(
            candidate_id=candidate_id,
            record_definition_id=item["record_definition_id"],
            activity_id=str(activity_id),
            effort_key="best",
            activity_date=local_day,
            start_timestamp=start_ts,
            end_timestamp=end_ts,
            start_elapsed_s=effort.get("start_elapsed_s"),
            end_elapsed_s=effort.get("end_elapsed_s"),
            start_distance_m=effort.get("start_distance_m"),
            end_distance_m=effort.get("end_distance_m"),
            elapsed_seconds=effort.get("elapsed_seconds"),
            moving_seconds=None if effort.get("elapsed_seconds") is None else effort["elapsed_seconds"] - effort.get("pause_seconds", 0),
            distance_m=effort.get("distance_m"),
            metric_value=item["metric_value"],
            average_hr=effort.get("average_hr"),
            maximum_hr=effort.get("maximum_hr"),
            average_speed=effort.get("average_speed_mps"),
            temperature=activity.temperature,
            elevation_gain=effort.get("elevation_gain_m"),
            elevation_loss=effort.get("elevation_loss_m"),
            quality_status=quality["quality_status"],
            quality_flags=quality["quality_flags"],
            source_type=item["source_type"],
            source_data_hash=processing_hash,
            algorithm_version=ALGORITHM_VERSION,
            definition_version=DEFINITION_VERSION,
            prior_distance_m=effort.get("prior_distance_m"),
            prior_elapsed_s=effort.get("prior_elapsed_s"),
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        ))
        stored += 1

    _store_segment_and_route_candidates(db, activity, local_day)
    status = "INCOMPLETE" if extracted["incomplete"] else "COMPLETE"
    state = state or RecordProcessingState(activity_id=str(activity_id))
    state.status = status
    state.source_data_hash = processing_hash
    state.algorithm_version = ALGORITHM_VERSION
    state.candidate_count = stored
    state.error = None
    state.updated_at = datetime.utcnow()
    db.merge(state)
    db.commit()
    if rebuild:
        touched = previous_definitions | {item["record_definition_id"] for item in extracted["candidates"]}
        touched.update(
            row[0]
            for row in db.query(RecordCandidate.record_definition_id)
            .filter(RecordCandidate.activity_id == str(activity_id))
            .all()
        )
        if touched:
            rebuild_history(
                db,
                historical=historical,
                definition_ids=touched,
                trigger_activity_id=None if historical else str(activity_id),
            )
    from .record_query_service import invalidate_query_cache
    invalidate_query_cache(db)
    return {
        "status": status,
        "activity_id": activity_id,
        "candidates": stored,
        "splits": extracted["splits"],
    }


def _processing_hash(db: Session, activity_id: str, series_hash: str) -> str:
    digest = hashlib.sha256()
    digest.update(series_hash.encode())
    efforts = (
        db.query(SegmentEffort.effort_id, SegmentEffort.geometry_version, SegmentEffort.elapsed_seconds, SegmentEffort.rejected)
        .filter(SegmentEffort.activity_id == activity_id)
        .all()
    )
    for effort_id, geometry_version, elapsed_seconds, rejected in sorted(efforts, key=lambda row: str(row[0])):
        digest.update(f"{effort_id}:{geometry_version}:{elapsed_seconds}:{int(bool(rejected))}".encode())
    membership = (
        db.query(RouteMembership.route_id, RouteMembership.direction, RouteMembership.secure, RouteMembership.excluded)
        .filter(RouteMembership.activity_id == activity_id)
        .first()
    )
    if membership is not None:
        digest.update(f"{membership.route_id}:{membership.direction}:{int(bool(membership.secure))}:{int(bool(membership.excluded))}".encode())
    return digest.hexdigest()


def _ensure_dynamic_definition(db: Session, definition_id: str, name: str, category: str, segment_id: Optional[str] = None, route_id: Optional[str] = None) -> None:
    if db.get(RecordDefinition, definition_id) is not None:
        return
    db.add(RecordDefinition(
        record_definition_id=definition_id,
        name=name,
        description="Geografisk rekord fra eksisterende segment- eller rutepassering.",
        category=category,
        sport_type="running",
        metric="elapsed_seconds",
        optimization_direction="MINIMIZE",
        segment_id=segment_id,
        route_id=route_id,
        definition_version=DEFINITION_VERSION,
        time_basis="elapsed",
        adjustment_type="observed",
    ))
    db.flush()


def _store_segment_and_route_candidates(db: Session, activity: Activity, local_day: date) -> None:
    efforts = (
        db.query(SegmentEffort)
        .filter(SegmentEffort.activity_id == str(activity.activity_id), SegmentEffort.rejected.is_(False))
        .all()
    )
    best_by_segment: dict[str, SegmentEffort] = {}
    for effort in efforts:
        if effort.elapsed_seconds is None:
            continue
        current = best_by_segment.get(effort.segment_id)
        if current is None or effort.elapsed_seconds < current.elapsed_seconds:
            best_by_segment[effort.segment_id] = effort
        segment = db.get(Segment, effort.segment_id)
        definition_id = f"seg_{effort.segment_id}_v{effort.geometry_version}"
        _ensure_dynamic_definition(
            db,
            definition_id,
            f"Segment {segment.name if segment else effort.segment_id}",
            "hill" if segment and (segment.topography or "").upper() in {"UPHILL", "CLIMB"} else "segment",
            segment_id=effort.segment_id,
        )
        status = "AUTO_ACCEPTED" if effort.approved or effort.rankable else "REVIEW_REQUIRED"
        db.add(RecordCandidate(
            candidate_id=hashlib.sha1(f"{activity.activity_id}:{definition_id}:passage_{effort.passage_number}".encode()).hexdigest()[:16],
            record_definition_id=definition_id,
            activity_id=str(activity.activity_id),
            effort_id=effort.effort_id,
            effort_key=f"passage_{effort.passage_number}",
            activity_date=local_day,
            start_timestamp=effort.start_timestamp,
            end_timestamp=effort.end_timestamp,
            start_distance_m=effort.start_distance_m,
            end_distance_m=effort.end_distance_m,
            elapsed_seconds=effort.elapsed_seconds,
            distance_m=effort.actual_distance_m,
            metric_value=effort.elapsed_seconds,
            average_hr=effort.average_hr,
            maximum_hr=effort.maximum_hr,
            temperature=effort.temperature,
            elevation_gain=effort.elevation_gain_m,
            elevation_loss=effort.elevation_loss_m,
            quality_status=status,
            quality_flags=effort.quality_flags or [],
            source_type="SEGMENT_EFFORT",
            algorithm_version=ALGORITHM_VERSION,
            definition_version=DEFINITION_VERSION,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        ))
    membership = (
        db.query(RouteMembership)
        .filter(RouteMembership.activity_id == str(activity.activity_id), RouteMembership.excluded.is_(False))
        .first()
    )
    if membership and activity.duration:
        definition_id = f"route_{membership.route_id}_{membership.direction or 'ANY'}"
        _ensure_dynamic_definition(db, definition_id, f"Rute {membership.route_id}", "route", route_id=membership.route_id)
        db.add(RecordCandidate(
            candidate_id=hashlib.sha1(f"{activity.activity_id}:{definition_id}:route".encode()).hexdigest()[:16],
            record_definition_id=definition_id,
            activity_id=str(activity.activity_id),
            effort_key="route",
            activity_date=local_day,
            elapsed_seconds=activity.duration,
            distance_m=activity.distance,
            metric_value=activity.duration,
            average_hr=activity.average_heart_rate,
            quality_status="AUTO_ACCEPTED" if membership.secure else "REVIEW_REQUIRED",
            quality_flags=[] if membership.secure else ["UNCERTAIN_ROUTE_MATCH"],
            source_type="ROUTE_MEMBERSHIP",
            algorithm_version=ALGORITHM_VERSION,
            definition_version=DEFINITION_VERSION,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        ))


def _override_lookup(db: Session) -> dict[str, str]:
    mapped: dict[str, str] = {}
    rows = (
        db.query(RecordOverride)
        .filter(RecordOverride.active.is_(True))
        .order_by(RecordOverride.id.asc())
        .all()
    )
    for row in rows:
        mapped[row.candidate_id] = row.action
    return mapped


def _status_from_lookup(candidate: RecordCandidate, overrides: dict[str, str]) -> str:
    action = overrides.get(candidate.candidate_id)
    if action in {"reject", "exclude"}:
        return "REJECTED"
    if action in {"approve", "document_test"}:
        return "VERIFIED"
    return candidate.quality_status


def rebuild_history(
    db: Session,
    *,
    historical: bool = False,
    definition_ids: Optional[set[str]] = None,
    trigger_activity_id: Optional[str] = None,
) -> None:
    ensure_definitions(db)
    history_query = db.query(RecordHistory)
    achievement_query = db.query(RecordAchievement)
    candidate_query = db.query(RecordCandidate)
    if definition_ids:
        history_query = history_query.filter(RecordHistory.record_definition_id.in_(definition_ids))
        achievement_query = achievement_query.filter(RecordAchievement.record_definition_id.in_(definition_ids))
        candidate_query = candidate_query.filter(RecordCandidate.record_definition_id.in_(definition_ids))
    history_query.delete(synchronize_session=False)
    achievement_query.delete(synchronize_session=False)
    db.flush()
    definitions = {row.record_definition_id: row for row in db.query(RecordDefinition).all()}
    candidates = candidate_query.order_by(RecordCandidate.activity_date.asc(), RecordCandidate.activity_id.asc()).all()
    overrides = _override_lookup(db)
    best: dict[str, float] = {}
    year_best: dict[tuple[str, int], float] = {}
    for candidate in candidates:
        status = _status_from_lookup(candidate, overrides)
        if status not in ACCEPTED or candidate.metric_value is None:
            continue
        definition = definitions.get(candidate.record_definition_id)
        if definition is None:
            continue
        event_historical = historical or (
            trigger_activity_id is not None and candidate.activity_id != trigger_activity_id
        )
        direction = definition.optimization_direction
        previous = best.get(candidate.record_definition_id)
        year_key = (candidate.record_definition_id, candidate.activity_date.year)
        previous_year = year_best.get(year_key)
        is_record = _better(direction, candidate.metric_value, previous)
        is_year = _better(direction, candidate.metric_value, previous_year)
        if is_record:
            improvement, pct = _improvement(direction, previous, candidate.metric_value)
            event = "FIRST_QUALIFIED_RESULT" if previous is None else "NEW_ALL_TIME_RECORD"
            db.add(RecordHistory(
                record_definition_id=candidate.record_definition_id,
                candidate_id=candidate.candidate_id,
                activity_id=candidate.activity_id,
                achieved_date=candidate.activity_date,
                metric_value=candidate.metric_value,
                previous_value=previous,
                improvement=improvement,
                improvement_pct=pct,
                event_type=event,
                created_at=datetime.utcnow(),
            ))
            best[candidate.record_definition_id] = candidate.metric_value
            _add_achievement(db, candidate, definition, event, event_historical, improvement)
        elif is_year:
            year_best[year_key] = candidate.metric_value
            _add_achievement(db, candidate, definition, "NEW_YEAR_BEST", event_historical, None)
        if is_year:
            year_best[year_key] = candidate.metric_value
        if previous is not None and not is_record:
            gap = abs(candidate.metric_value - previous) / previous if previous else None
            if gap is not None and gap <= 0.02:
                _add_achievement(db, candidate, definition, "NEAR_RECORD", event_historical, None)
    _rebuild_milestones(db, historical=historical, definition_ids=definition_ids, trigger_activity_id=trigger_activity_id)
    db.commit()


def _add_achievement(db, candidate, definition, event, historical, improvement, suffix: str = "") -> None:
    if definition.category == "adjusted":
        return
    event_key = f"{event}:{candidate.record_definition_id}:{candidate.activity_id}:{candidate.candidate_id}:{suffix}"
    if db.query(RecordAchievement).filter(RecordAchievement.event_key == event_key).first() is not None:
        return
    title = definition.name
    if event == "NEW_ALL_TIME_RECORD":
        title = f"Ny personlig rekord: {definition.name}"
    elif event == "FIRST_QUALIFIED_RESULT":
        title = f"Første kvalifiserte resultat: {definition.name}"
    detail = None
    if improvement is not None and definition.metric == "elapsed_seconds":
        detail = f"Forbedring {improvement:.1f} s"
    db.add(RecordAchievement(
        event_key=event_key,
        event_type=event,
        record_definition_id=definition.record_definition_id,
        candidate_id=candidate.candidate_id,
        activity_id=candidate.activity_id,
        achieved_date=candidate.activity_date,
        priority=EVENT_PRIORITY.get(event, 20),
        title=title,
        detail=detail,
        historical=historical or event == "FIRST_QUALIFIED_RESULT",
        dashboard_visible=(not historical) and event in {"NEW_ALL_TIME_RECORD", "NEW_YEAR_BEST", "NEW_MILESTONE"},
        badges=[event],
        created_at=datetime.utcnow(),
    ))


def _rebuild_milestones(
    db: Session,
    *,
    historical: bool,
    definition_ids: Optional[set[str]] = None,
    trigger_activity_id: Optional[str] = None,
) -> None:
    milestones = db.query(RecordMilestone).all()
    overrides = _override_lookup(db)
    for milestone in milestones:
        definition_id = f"dist_{milestone.distance_m:g}"
        if definition_ids is not None and definition_id not in definition_ids:
            continue
        milestone.first_candidate_id = None
        milestone.first_activity_id = None
        milestone.first_date = None
        milestone.uncertain = False
        rows = (
            db.query(RecordCandidate)
            .filter(RecordCandidate.record_definition_id == definition_id)
            .order_by(RecordCandidate.activity_date.asc())
            .all()
        )
        for candidate in rows:
            if _status_from_lookup(candidate, overrides) not in ACCEPTED or candidate.elapsed_seconds is None:
                continue
            result = milestone_reached(candidate.elapsed_seconds, milestone.threshold_seconds, milestone.comparison, 1.0)
            if result["reached"]:
                milestone.first_candidate_id = candidate.candidate_id
                milestone.first_activity_id = candidate.activity_id
                milestone.first_date = candidate.activity_date
                milestone.uncertain = result["uncertain"]
                definition = db.get(RecordDefinition, definition_id)
                event_historical = historical or (
                    trigger_activity_id is not None and candidate.activity_id != trigger_activity_id
                )
                if definition is not None:
                    _add_achievement(db, candidate, definition, "NEW_MILESTONE", event_historical, None, suffix=milestone.milestone_id)
                break


def apply_override(db: Session, candidate_id: str, action: str, comment: Optional[str] = None, start_type: Optional[str] = None) -> dict[str, Any]:
    candidate = db.get(RecordCandidate, candidate_id)
    if candidate is None:
        return {"ok": False, "error": "not_found"}
    if action == "reset":
        db.query(RecordOverride).filter(RecordOverride.candidate_id == candidate_id, RecordOverride.active.is_(True)).update({"active": False})
    else:
        db.add(RecordOverride(
            candidate_id=candidate_id,
            action=action,
            start_type=start_type,
            comment=comment,
            active=True,
            created_at=datetime.utcnow(),
        ))
        if action == "document_test":
            candidate.quality_status = "VERIFIED"
    db.commit()
    rebuild_history(db, historical=True, definition_ids={candidate.record_definition_id})
    from .record_query_service import invalidate_query_cache
    invalidate_query_cache(db)
    return {"ok": True, "candidate_id": candidate_id, "action": action}


def start_rebuild(db: Session, storage: DataStorage) -> dict[str, Any]:
    global _JOB_THREAD
    with _JOB_LOCK:
        running = db.query(RecordIndexJob).filter(RecordIndexJob.status == "RUNNING").first()
        if running:
            return job_status(db)
        job = RecordIndexJob(
            job_id=uuid.uuid4().hex[:12],
            status="RUNNING",
            processed=0,
            remaining=0,
            candidates=0,
            accepted=0,
            review=0,
            failed=0,
            started_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
            message="Historisk rekordanalyse startet",
        )
        db.add(job)
        db.commit()
        job_id = job.job_id

    def runner() -> None:
        from ...database.session import SessionLocal
        session = SessionLocal()
        try:
            _run_rebuild(session, storage, job_id)
        finally:
            session.close()

    _JOB_THREAD = threading.Thread(target=runner, daemon=True)
    _JOB_THREAD.start()
    return job_status(db)


def _run_rebuild(db: Session, storage: DataStorage, job_id: str) -> None:
    ensure_definitions(db)
    activities = (
        db.query(Activity)
        .options(joinedload(Activity.activity_type))
        .order_by(Activity.start_time.asc())
        .all()
    )
    running = [activity for activity in activities if is_running_activity(activity, include_treadmill=True)]
    job = db.get(RecordIndexJob, job_id)
    job.remaining = len(running)
    db.commit()
    for activity in running:
        try:
            result = process_activity(db, storage, activity.activity_id, historical=True, force=True, rebuild=False)
            job.processed += 1
            job.candidates += int(result.get("candidates") or 0)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            job.failed += 1
            job.message = str(exc)
        job.remaining = max(0, len(running) - job.processed - job.failed)
        job.updated_at = datetime.utcnow()
        db.commit()
    rebuild_history(db, historical=True)
    from .record_query_service import invalidate_response_cache
    invalidate_response_cache()
    job.status = "COMPLETE"
    job.message = "Historisk analyse fullført uten dashboardvarsler"
    job.updated_at = datetime.utcnow()
    db.commit()


def job_status(db: Session) -> dict[str, Any]:
    job = db.query(RecordIndexJob).order_by(RecordIndexJob.started_at.desc()).first()
    processed_states = db.query(RecordProcessingState).count()
    if job is None:
        return {
            "status": "IDLE",
            "processed": processed_states,
            "remaining": None,
            "candidates": db.query(RecordCandidate).count(),
        }
    return {
        "status": job.status,
        "job_id": job.job_id,
        "processed": job.processed,
        "remaining": job.remaining,
        "candidates": job.candidates,
        "accepted": job.accepted,
        "review": job.review,
        "failed": job.failed,
        "message": job.message,
        "started_at": None if job.started_at is None else job.started_at.isoformat(),
        "updated_at": None if job.updated_at is None else job.updated_at.isoformat(),
    }
