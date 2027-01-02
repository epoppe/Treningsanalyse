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
from ..ranking_qualification import ranking_time, route_rank_eligible, segment_record_status
from . import ALGORITHM_VERSION, DEFINITION_VERSION
from .record_definitions import DEFAULT_FAVORITE_DISTANCES_M, DEFAULT_MILESTONES, all_definitions
from .record_engine import extract_activity_candidates, source_hash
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
    previous_definitions = {
        row[0]
        for row in db.query(RecordCandidate.record_definition_id)
        .filter(RecordCandidate.activity_id == str(activity_id))
        .all()
    }
    if not is_running_activity(activity, include_treadmill=True):
        if previous_definitions:
            db.query(RecordCandidate).filter(RecordCandidate.activity_id == str(activity_id)).delete()
        state = db.get(RecordProcessingState, str(activity_id)) or RecordProcessingState(activity_id=str(activity_id))
        state.status = "SKIPPED_TYPE"
        state.algorithm_version = ALGORITHM_VERSION
        state.candidate_count = 0
        state.updated_at = datetime.utcnow()
        db.merge(state)
        db.flush()
        if rebuild and previous_definitions:
            rebuild_history(
                db,
                historical=True,
                definition_ids=previous_definitions,
                trigger_activity_id=None,
                commit=False,
            )
        db.commit()
        from .record_query_service import invalidate_query_cache
        invalidate_query_cache(db)
        return {"status": "SKIPPED_TYPE", "activity_id": activity_id}

    frame = None
    try:
        frame = storage.get_activity_details(int(activity.activity_id))
    except (TypeError, ValueError):
        frame = None

    activity_type = activity.activity_type.type_key if activity.activity_type else ""
    series_hash = source_hash(
        frame,
        activity.distance,
        activity_type=activity_type,
        start_time=activity.start_time,
        elapsed_duration=activity.elapsed_duration,
        duration=activity.duration,
        temperature=activity.temperature,
    )
    processing_hash = _processing_hash(db, str(activity_id), series_hash)
    state = db.get(RecordProcessingState, str(activity_id))
    algorithm_changed = bool(state and state.algorithm_version != ALGORITHM_VERSION)
    if (
        state
        and not force
        and state.source_data_hash == processing_hash
        and state.algorithm_version == ALGORITHM_VERSION
        and state.status in {"COMPLETE", "INCOMPLETE"}
    ):
        return {"status": state.status, "activity_id": activity_id, "idempotent": True}

    try:
        extracted = extract_activity_candidates(
            frame,
            activity_type=activity_type,
            activity_distance_m=activity.distance,
            temperature=activity.temperature,
            start_time=activity.start_time,
            elapsed_duration=activity.elapsed_duration,
            duration=activity.duration,
        )
    except Exception:
        db.rollback()
        raise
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
    try:
        db.flush()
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
                    historical=historical or algorithm_changed,
                    definition_ids=touched,
                    trigger_activity_id=None if historical or algorithm_changed else str(activity_id),
                    commit=False,
                )
        db.commit()
    except Exception as exc:
        db.rollback()
        failed = db.get(RecordProcessingState, str(activity_id)) or RecordProcessingState(activity_id=str(activity_id))
        failed.status = "FAILED"
        failed.error = str(exc)
        failed.algorithm_version = ALGORITHM_VERSION
        failed.updated_at = datetime.utcnow()
        db.merge(failed)
        db.commit()
        raise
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
    digest.update(ALGORITHM_VERSION.encode())
    digest.update(DEFINITION_VERSION.encode())
    efforts = (
        db.query(
            SegmentEffort.effort_id,
            SegmentEffort.segment_id,
            SegmentEffort.geometry_version,
            SegmentEffort.passage_number,
            SegmentEffort.elapsed_seconds,
            SegmentEffort.actual_distance_m,
            SegmentEffort.approved,
            SegmentEffort.rankable,
            SegmentEffort.rejected,
            SegmentEffort.quality,
            SegmentEffort.quality_flags,
            SegmentEffort.timing_quality,
            SegmentEffort.source_data_hash,
            Segment.direction,
            Segment.geometry_version,
        )
        .outerjoin(Segment, Segment.segment_id == SegmentEffort.segment_id)
        .filter(SegmentEffort.activity_id == activity_id)
        .all()
    )
    for row in sorted(efforts, key=lambda item: str(item[0])):
        digest.update("|".join("" if value is None else str(value) for value in row).encode())
    memberships = (
        db.query(
            RouteMembership.route_id,
            RouteMembership.direction,
            RouteMembership.secure,
            RouteMembership.excluded,
            RouteMembership.membership_source,
            RouteMembership.similarity,
        )
        .filter(RouteMembership.activity_id == activity_id)
        .all()
    )
    for membership in sorted(memberships, key=lambda item: str(item[0])):
        digest.update("|".join("" if value is None else str(value) for value in membership).encode())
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
        status = segment_record_status(
            approved=bool(effort.approved),
            rankable=bool(effort.rankable),
            rejected=bool(effort.rejected),
        )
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
    group = None
    if membership:
        from ...database.models.route import RouteGroup
        group = db.get(RouteGroup, membership.route_id)
    qualification = None if membership is None else route_rank_eligible(
        activity,
        membership,
        None if group is None else group.typical_distance_m,
        include_reverse=True,
    )
    if membership and qualification and qualification["time_s"] is not None:
        definition_id = f"route_{membership.route_id}_{membership.direction or 'ANY'}"
        _ensure_dynamic_definition(db, definition_id, f"Rute {membership.route_id}", "route", route_id=membership.route_id)
        flags = list(qualification["reasons"])
        status = "AUTO_ACCEPTED" if qualification["eligible"] and qualification["time_basis"] == "elapsed" else "REVIEW_REQUIRED"
        if qualification["time_basis"] == "duration_fallback":
            flags.append("TIME_BASIS_DURATION_FALLBACK")
        db.add(RecordCandidate(
            candidate_id=hashlib.sha1(f"{activity.activity_id}:{definition_id}:route".encode()).hexdigest()[:16],
            record_definition_id=definition_id,
            activity_id=str(activity.activity_id),
            effort_key="route",
            activity_date=local_day,
            elapsed_seconds=qualification["time_s"],
            distance_m=activity.distance,
            metric_value=qualification["time_s"],
            average_hr=activity.average_heart_rate,
            quality_status=status,
            quality_flags=flags,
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
    commit: bool = True,
) -> None:
    ensure_definitions(db)
    history_query = db.query(RecordHistory)
    achievement_query = db.query(RecordAchievement)
    candidate_query = db.query(RecordCandidate)
    if definition_ids:
        history_query = history_query.filter(RecordHistory.record_definition_id.in_(definition_ids))
        achievement_query = achievement_query.filter(RecordAchievement.record_definition_id.in_(definition_ids))
        candidate_query = candidate_query.filter(RecordCandidate.record_definition_id.in_(definition_ids))
    previous_best = {
        row.record_definition_id: row.metric_value
        for row in history_query.order_by(RecordHistory.id.asc()).all()
    }
    previous_achievements = {
        row.event_key: {
            "historical": row.historical,
            "dashboard_visible": row.dashboard_visible,
            "created_at": row.created_at,
            "detected_at": getattr(row, "detected_at", None),
        }
        for row in achievement_query.all()
    }
    history_query.delete(synchronize_session=False)
    achievement_query.delete(synchronize_session=False)
    db.flush()
    db.info["record_previous_achievements"] = previous_achievements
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
    try:
        from ..change_explanation_service import publish_change

        detected = datetime.utcnow()
        for definition_id, metric_value in best.items():
            previous_value = previous_best.get(definition_id)
            if previous_value is None or metric_value == previous_value:
                continue
            history_row = (
                db.query(RecordHistory)
                .filter(RecordHistory.record_definition_id == definition_id)
                .order_by(RecordHistory.id.desc())
                .first()
            )
            achieved = None if history_row is None else history_row.achieved_date
            publish_change(
                db,
                result_type="record",
                result_id=definition_id,
                idempotency_key=f"record:{definition_id}:{previous_value}:{metric_value}:{achieved}",
                previous_version=str(previous_value),
                new_version=str(metric_value),
                previous_value=previous_value,
                new_value=metric_value,
                unit="record",
                achieved_at=achieved,
                detected_at=detected,
                historical_record=bool(historical or (achieved is not None and achieved < date.today())),
                calculated_at=detected,
            )
    except Exception:
        pass
    db.info.pop("record_previous_achievements", None)
    if commit:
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
    previous = (db.info.get("record_previous_achievements") or {}).get(event_key)
    if previous is not None:
        event_historical = bool(previous["historical"])
        dashboard_visible = bool(previous["dashboard_visible"])
        created_at = previous["created_at"] or datetime.utcnow()
        detected_at = previous.get("detected_at") or created_at
    else:
        event_historical = historical or event == "FIRST_QUALIFIED_RESULT"
        dashboard_visible = (not event_historical) and event in {"NEW_ALL_TIME_RECORD", "NEW_YEAR_BEST", "NEW_MILESTONE"}
        created_at = datetime.utcnow()
        detected_at = created_at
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
        historical=event_historical,
        dashboard_visible=dashboard_visible,
        badges=[event],
        created_at=created_at,
        detected_at=detected_at,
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
    db.flush()
    rebuild_history(db, historical=True, definition_ids={candidate.record_definition_id}, commit=False)
    db.commit()
    from .record_query_service import invalidate_query_cache
    invalidate_query_cache(db)
    return {"ok": True, "candidate_id": candidate_id, "action": action}


def mark_interrupted_jobs(db: Session) -> int:
    rows = db.query(RecordIndexJob).filter(RecordIndexJob.status.in_(["RUNNING", "PENDING"])).all()
    for job in rows:
        job.status = "INTERRUPTED"
        job.message = "Jobben ble avbrutt før den ble ferdig."
        job.updated_at = datetime.utcnow()
        job.finished_at = datetime.utcnow()
    if rows:
        db.commit()
    return len(rows)


def start_rebuild(db: Session, storage: DataStorage, *, retry_failed: bool = False) -> dict[str, Any]:
    global _JOB_THREAD
    with _JOB_LOCK:
        if _JOB_THREAD is not None and _JOB_THREAD.is_alive():
            return job_status(db)
        running = db.query(RecordIndexJob).filter(RecordIndexJob.status.in_(["RUNNING", "PENDING"])).first()
        if running:
            running.status = "INTERRUPTED"
            running.message = "Tidligere jobb var ikke lenger aktiv og er merket avbrutt."
            running.updated_at = datetime.utcnow()
            db.commit()
        previous = db.query(RecordIndexJob).order_by(RecordIndexJob.started_at.desc()).first()
        retry_ids = []
        if retry_failed and previous is not None:
            retry_ids = list(previous.failed_activity_ids or [])
        job = RecordIndexJob(
            job_id=uuid.uuid4().hex[:12],
            status="RUNNING",
            processed=0,
            remaining=0,
            skipped=0,
            candidates=0,
            accepted=0,
            review=0,
            failed=0,
            failed_activity_ids=retry_ids or None,
            algorithm_version=ALGORITHM_VERSION,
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
    retry_ids = set(job.failed_activity_ids or [])
    if retry_ids:
        running = [activity for activity in running if str(activity.activity_id) in retry_ids]
    job.remaining = len(running)
    job.skipped = max(0, len(activities) - len([activity for activity in activities if is_running_activity(activity, include_treadmill=True)]))
    db.commit()
    failed_ids: list[str] = []
    error_categories: dict[str, int] = {}
    for activity in running:
        if job.status == "CANCELLED":
            break
        try:
            result = process_activity(db, storage, activity.activity_id, historical=True, force=True, rebuild=False)
            job.processed += 1
            job.candidates += int(result.get("candidates") or 0)
            job.checkpoint_activity_id = str(activity.activity_id)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            job = db.get(RecordIndexJob, job_id)
            job.failed += 1
            failed_ids.append(str(activity.activity_id))
            category = type(exc).__name__
            error_categories[category] = error_categories.get(category, 0) + 1
            job.message = str(exc)
        job.failed_activity_ids = failed_ids
        job.error_categories = error_categories
        job.remaining = max(0, len(running) - job.processed - job.failed)
        job.updated_at = datetime.utcnow()
        db.commit()
    try:
        rebuild_history(db, historical=True)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        job = db.get(RecordIndexJob, job_id)
        job.status = "FAILED"
        job.message = str(exc)
        job.finished_at = datetime.utcnow()
        job.updated_at = datetime.utcnow()
        db.commit()
        return
    from .record_query_service import invalidate_response_cache
    invalidate_response_cache()
    job = db.get(RecordIndexJob, job_id)
    if job.failed:
        job.status = "COMPLETE_WITH_ERRORS"
        job.message = "Historisk analyse fullført med feil på enkeltaktiviteter"
    else:
        job.status = "COMPLETE"
        job.message = "Historisk analyse fullført uten dashboardvarsler"
    job.finished_at = datetime.utcnow()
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
        "skipped": getattr(job, "skipped", 0),
        "failed_activity_ids": getattr(job, "failed_activity_ids", None) or [],
        "error_categories": getattr(job, "error_categories", None) or {},
        "checkpoint_activity_id": getattr(job, "checkpoint_activity_id", None),
        "algorithm_version": getattr(job, "algorithm_version", None),
        "message": job.message,
        "started_at": None if job.started_at is None else job.started_at.isoformat(),
        "updated_at": None if job.updated_at is None else job.updated_at.isoformat(),
        "finished_at": None if getattr(job, "finished_at", None) is None else job.finished_at.isoformat(),
    }
