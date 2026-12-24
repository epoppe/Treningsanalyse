"""Indeksering, matching og oppslag for GPS-ruter."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ...database.models.activity import Activity, ActivityRouteFingerprint, ActivityRouteMatch, ActivityType
from ...database.models.route import RouteGroup, RouteIndexJob, RouteMatchOverride, RouteMembership
from ...database.session import SessionLocal
from ...storage import DataStorage
from ...utils.activity_filters import TREADMILL_TYPE_KEYS, apply_running_activity_filter, is_indoor_type_key
from .config import ALGORITHM_VERSION, DEFAULT_CONFIG
from .geo import distances_to_segments
from .route_candidate_service import delete_rtree, ensure_rtree, find_candidates, upsert_rtree
from .route_clustering_service import assign_group, refresh_group
from .route_fingerprint import fingerprint_values, track_from_fingerprint
from .route_matching_service import compare_tracks
from .route_preprocessing import prepare_track
from .route_quality_service import quality_label
from .route_statistics_service import route_statistics

logger = logging.getLogger(__name__)

_job_lock = threading.Lock()
_job_thread: threading.Thread | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _display_points(fingerprint: ActivityRouteFingerprint, limit: int = 300) -> list:
    """Kartgeometri fra det grove, resamplede sporet. Rå GPS-punkter returneres ikke."""
    points = [point for segment in (fingerprint.coarse_segments or []) for point in segment]
    if len(points) < 2:
        points = list(fingerprint.simplified_geometry or [])
    if len(points) <= limit:
        return points
    step = max(1, (len(points) - 1) // (limit - 1))
    sampled = points[::step]
    if sampled[-1] != points[-1]:
        sampled.append(points[-1])
    return sampled


def _sport_type(activity: Activity) -> Optional[str]:
    if activity.activity_type is not None:
        return activity.activity_type.type_key
    return None


class RouteIndexService:
    def __init__(self, storage: DataStorage):
        self.storage = storage
        self._track_cache: dict[tuple[str, str], Any] = {}

    def _details(self, activity_id: str):
        try:
            return self.storage.get_activity_details(int(activity_id))
        except (TypeError, ValueError):
            return self.storage.get_activity_details(activity_id)  # type: ignore[arg-type]

    def remove_activity(self, activity_id: str, db: Session) -> None:
        fingerprint = db.query(ActivityRouteFingerprint).filter_by(activity_id=activity_id).first()
        if fingerprint is not None:
            delete_rtree(db, fingerprint.rtree_id)
            db.delete(fingerprint)
        db.query(ActivityRouteMatch).filter(
            or_(
                ActivityRouteMatch.activity_id == activity_id,
                ActivityRouteMatch.matched_activity_id == activity_id,
            )
        ).delete(synchronize_session=False)
        membership = db.query(RouteMembership).filter_by(activity_id=activity_id).first()
        route_id = membership.route_id if membership else None
        if membership:
            db.delete(membership)
        db.query(RouteMatchOverride).filter(
            or_(
                RouteMatchOverride.activity_id == activity_id,
                RouteMatchOverride.other_activity_id == activity_id,
            )
        ).delete(synchronize_session=False)
        if route_id:
            refresh_group(db, route_id)

    def index_activity(self, activity_id: str | int, db: Session, *, force: bool = False) -> dict[str, Any]:
        activity = db.query(Activity).filter_by(activity_id=str(activity_id)).first()
        if activity is None:
            self.remove_activity(str(activity_id), db)
            db.commit()
            return {"status": "not_found", "activityId": str(activity_id)}

        sport = _sport_type(activity)
        if sport in TREADMILL_TYPE_KEYS or is_indoor_type_key(sport) or (
            sport and sport not in {"running", "trail_running", "street_running", "track_running"}
        ):
            self.remove_activity(str(activity.activity_id), db)
            db.commit()
            return {"status": "skipped", "activityId": str(activity.activity_id), "reason": "not_outdoor_run"}

        details = self._details(str(activity.activity_id))
        track = prepare_track(str(activity.activity_id), details, activity.distance)
        existing = db.query(ActivityRouteFingerprint).filter_by(activity_id=str(activity.activity_id)).first()
        if (
            not force
            and existing is not None
            and existing.source_data_hash == track.source_hash
            and existing.method_version == ALGORITHM_VERSION
            and existing.coarse_segments
        ):
            return {
                "status": "unchanged",
                "activityId": str(activity.activity_id),
                "routeId": existing.route_group_key,
                "qualityScore": existing.quality_score,
            }

        if not track.usable:
            self.remove_activity(str(activity.activity_id), db)
            db.commit()
            return {
                "status": "skipped",
                "activityId": str(activity.activity_id),
                "reason": track.reason or "insufficient_gps",
                "qualityScore": track.quality_score,
            }

        if existing is None:
            existing = ActivityRouteFingerprint(activity_id=str(activity.activity_id))
            db.add(existing)
            db.flush()
        if existing.rtree_id is None:
            max_id = db.query(ActivityRouteFingerprint.rtree_id).order_by(ActivityRouteFingerprint.rtree_id.desc()).first()
            existing.rtree_id = (max_id[0] or 0) + 1 if max_id and max_id[0] else 1

        for key, value in fingerprint_values(track, sport or "running").items():
            setattr(existing, key, value)
        db.flush()
        upsert_rtree(db, existing)
        db.query(ActivityRouteMatch).filter(
            or_(
                ActivityRouteMatch.activity_id == str(activity.activity_id),
                ActivityRouteMatch.matched_activity_id == str(activity.activity_id),
            )
        ).delete(synchronize_session=False)
        db.flush()

        rejected = {
            row.other_activity_id
            for row in db.query(RouteMatchOverride).filter_by(activity_id=str(activity.activity_id), action="reject_match")
            if row.other_activity_id
        }
        candidates = find_candidates(db, existing)
        candidate_ids = [candidate.activity_id for candidate in candidates]
        existing_matches = {}
        if candidate_ids:
            for row in db.query(ActivityRouteMatch).filter(
                or_(
                    (ActivityRouteMatch.activity_id == str(activity.activity_id))
                    & (ActivityRouteMatch.matched_activity_id.in_(candidate_ids)),
                    (ActivityRouteMatch.matched_activity_id == str(activity.activity_id))
                    & (ActivityRouteMatch.activity_id.in_(candidate_ids)),
                )
            ):
                other_id = row.matched_activity_id if row.activity_id == str(activity.activity_id) else row.activity_id
                existing_matches[other_id] = row
        comparisons = 0
        for candidate in candidates:
            if candidate.activity_id in rejected:
                continue
            cache_key = (candidate.activity_id, candidate.source_data_hash or "")
            other_track = self._track_cache.get(cache_key)
            if other_track is None:
                other_track = track_from_fingerprint(candidate, candidate.route_distance_m)
                self._track_cache[cache_key] = other_track
            match = compare_tracks(track, other_track)
            self._store_match(
                str(activity.activity_id),
                candidate.activity_id,
                match,
                db,
                existing_matches.get(candidate.activity_id),
            )
            comparisons += 1

        db.flush()
        route_id = assign_group(db, str(activity.activity_id))
        db.commit()
        return {
            "status": "ok",
            "activityId": str(activity.activity_id),
            "routeId": route_id,
            "candidateCount": len(candidates),
            "comparisonCount": comparisons,
            "qualityScore": track.quality_score,
        }

    def _store_match(self, first_id: str, second_id: str, match, db: Session, row: ActivityRouteMatch | None = None) -> None:
        activity_id, matched_id = sorted([first_id, second_id])
        coverage_a = match.coverage_a
        coverage_b = match.coverage_b
        if first_id != activity_id:
            coverage_a, coverage_b = coverage_b, coverage_a
        if row is None:
            row = (
                db.query(ActivityRouteMatch)
                .filter_by(activity_id=activity_id, matched_activity_id=matched_id)
                .first()
            )
        if row is None:
            row = ActivityRouteMatch(activity_id=activity_id, matched_activity_id=matched_id, similarity_score=0.0)
            db.add(row)
        row.same_route = bool(match.same_route)
        row.similarity_score = round(match.similarity / 100.0, 4)
        row.similarity_pct = match.similarity
        row.reverse_direction = match.direction == "REVERSE_DIRECTION"
        row.mean_distance_m = match.median_distance_m
        row.median_distance_m = match.median_distance_m
        row.p90_distance_m = match.p90_distance_m
        row.p95_distance_m = match.p95_distance_m
        row.max_distance_m = match.max_distance_m
        row.start_distance_m = match.start_distance_m
        row.end_distance_m = match.end_distance_m
        row.distance_ratio = round(1.0 - match.distance_similarity, 4)
        row.distance_similarity = match.distance_similarity
        row.overlap_quality = min(match.coverage_a, match.coverage_b)
        row.coverage_a = coverage_a
        row.coverage_b = coverage_b
        row.sequence_score = match.sequence_score
        row.direction = match.direction
        row.category = match.category
        row.secure = match.secure
        row.comparable = match.comparable
        row.warnings = match.warnings
        row.calculated_at = _now()
        row.method_version = ALGORITHM_VERSION

    def activity_matches(self, activity_id: str, db: Session, *, limit: int = 50) -> dict[str, Any]:
        activity = db.query(Activity).filter_by(activity_id=str(activity_id)).first()
        if activity is None:
            return {"status": "not_found", "activityId": str(activity_id)}
        job = self.status(db)
        fingerprint = db.query(ActivityRouteFingerprint).filter_by(activity_id=str(activity_id)).first()
        sport = _sport_type(activity)
        if sport in TREADMILL_TYPE_KEYS or is_indoor_type_key(sport):
            return {
                "status": "missing_gps",
                "activityId": str(activity_id),
                "message": "Denne aktiviteten mangler tilstrekkelige GPS-data for rutegjenkjenning.",
                "index": job,
            }
        if fingerprint is None or fingerprint.method_version != ALGORITHM_VERSION:
            if job.get("status") == "running":
                return {
                    "status": "indexing",
                    "activityId": str(activity_id),
                    "message": "Historiske løperuter analyseres.",
                    "index": job,
                }
            details = self._details(str(activity_id))
            track = prepare_track(str(activity_id), details, activity.distance)
            if not track.usable:
                return {
                    "status": "missing_gps",
                    "activityId": str(activity_id),
                    "message": "Denne aktiviteten mangler tilstrekkelige GPS-data for rutegjenkjenning.",
                    "index": job,
                }
            return {
                "status": "not_indexed",
                "activityId": str(activity_id),
                "message": "Historiske løperuter er ikke analysert ennå.",
                "index": job,
            }

        membership = db.query(RouteMembership).filter_by(activity_id=str(activity_id), excluded=False).first()
        group = db.query(RouteGroup).filter_by(route_id=membership.route_id).first() if membership else None
        matches = (
            db.query(ActivityRouteMatch)
            .filter(
                or_(
                    ActivityRouteMatch.activity_id == str(activity_id),
                    ActivityRouteMatch.matched_activity_id == str(activity_id),
                ),
                ActivityRouteMatch.same_route.is_(True),
            )
            .order_by(ActivityRouteMatch.similarity_pct.desc())
            .limit(limit)
            .all()
        )
        other_ids = [
            match.matched_activity_id if match.activity_id == str(activity_id) else match.activity_id
            for match in matches
        ]
        activities = {
            item.activity_id: item
            for item in db.query(Activity).filter(Activity.activity_id.in_(other_ids or [""])).all()
        }
        fingerprints = {
            activity_id: (quality_score, sport_type)
            for activity_id, quality_score, sport_type in db.query(
                ActivityRouteFingerprint.activity_id,
                ActivityRouteFingerprint.quality_score,
                ActivityRouteFingerprint.sport_type,
            ).filter(ActivityRouteFingerprint.activity_id.in_(other_ids or [""]))
        }
        rejected = {
            row.other_activity_id
            for row in db.query(RouteMatchOverride).filter_by(activity_id=str(activity_id), action="reject_match")
        }
        excluded_ids = {
            row.activity_id
            for row in db.query(RouteMembership).filter(RouteMembership.excluded.is_(True))
        }
        payload_matches = []
        for match in matches:
            other_id = match.matched_activity_id if match.activity_id == str(activity_id) else match.activity_id
            if other_id in rejected or other_id in excluded_ids:
                continue
            other = activities.get(other_id)
            other_fp = fingerprints.get(other_id)
            payload_matches.append(self._match_payload(activity_id, match, other, other_fp))

        if membership:
            listed = {item["activityId"] for item in payload_matches}
            members = (
                db.query(RouteMembership)
                .filter(
                    RouteMembership.route_id == membership.route_id,
                    RouteMembership.activity_id != str(activity_id),
                    RouteMembership.excluded.is_(False),
                )
                .all()
            )
            member_ids = [item.activity_id for item in members if item.activity_id not in listed and item.activity_id not in rejected]
            member_activities = {
                item.activity_id: item
                for item in db.query(Activity).filter(Activity.activity_id.in_(member_ids or [""])).all()
            }
            member_fingerprints = {
                activity_key: (quality_score, sport_type)
                for activity_key, quality_score, sport_type in db.query(
                    ActivityRouteFingerprint.activity_id,
                    ActivityRouteFingerprint.quality_score,
                    ActivityRouteFingerprint.sport_type,
                ).filter(ActivityRouteFingerprint.activity_id.in_(member_ids or [""]))
            }
            for member in members:
                if member.activity_id in listed or member.activity_id in rejected:
                    continue
                other = member_activities.get(member.activity_id)
                other_fp = member_fingerprints.get(member.activity_id)
                payload_matches.append(
                    {
                        "activityId": member.activity_id,
                        "activityName": None if other is None else other.activity_name,
                        "startTime": None if other is None or other.start_time is None else other.start_time.isoformat(),
                        "distanceM": None if other is None else other.distance,
                        "durationS": None if other is None else other.duration,
                        "elapsedDurationS": None if other is None else other.elapsed_duration,
                        "movingDurationS": None if other is None else other.moving_duration,
                        "averagePace": None if other is None else other.average_pace,
                        "averageHeartRate": None if other is None else other.average_heart_rate,
                        "maxHeartRate": None if other is None else other.max_heart_rate,
                        "temperature": None if other is None else other.temperature,
                        "elevationGainM": None if other is None else other.total_ascent,
                        "similarity": member.similarity,
                        "category": "same_route" if member.secure else None,
                        "direction": member.direction,
                        "coverage": None,
                        "medianDistanceM": None,
                        "distanceSimilarity": None,
                        "secure": bool(member.secure),
                        "comparable": bool(member.secure),
                        "gpsQuality": None if other_fp is None else quality_label(other_fp[0] or 0.0),
                        "sportType": None if other_fp is None else other_fp[1],
                        "coverageA": None,
                        "coverageB": None,
                        "warnings": [],
                        "sameRoute": True,
                        "reverseDirection": member.direction == "REVERSE_DIRECTION",
                    }
                )
        stats = route_statistics(db, membership.route_id, activity_id=str(activity_id)) if membership else None
        previous = [
            item
            for item in payload_matches
            if item.get("startTime") and activity.start_time and item["startTime"] < activity.start_time.isoformat()
        ]
        previous.sort(key=lambda item: item["startTime"] or "", reverse=True)
        return {
            "status": "ok",
            "activityId": str(activity_id),
            "routeId": None if group is None else group.route_id,
            "routeName": None if group is None else (group.user_name or group.auto_name),
            "routeQuality": quality_label(fingerprint.quality_score or 0.0),
            "qualityScore": fingerprint.quality_score,
            "gpsCoverage": fingerprint.gps_coverage,
            "matchCount": len(payload_matches),
            "direction": None if membership is None else membership.direction,
            "warnings": fingerprint.quality_flags or [],
            "matches": payload_matches,
            "statistics": stats,
            "previousActivityId": previous[0]["activityId"] if previous else None,
            "previousActivityAt": previous[0]["startTime"] if previous else None,
            "referenceTemperature": activity.temperature,
            "index": job,
            "message": None if payload_matches else "Ingen tidligere gjennomføringer av denne ruten funnet.",
        }

    def _match_payload(self, activity_id: str, match: ActivityRouteMatch, other: Activity | None, fingerprint) -> dict:
        other_id = match.matched_activity_id if match.activity_id == str(activity_id) else match.activity_id
        quality_score = None if fingerprint is None else fingerprint[0]
        sport_type = None if fingerprint is None else fingerprint[1]
        return {
            "activityId": other_id,
            "activityName": None if other is None else other.activity_name,
            "startTime": None if other is None or other.start_time is None else other.start_time.isoformat(),
            "distanceM": None if other is None else other.distance,
            "durationS": None if other is None else other.duration,
            "elapsedDurationS": None if other is None else other.elapsed_duration,
            "movingDurationS": None if other is None else other.moving_duration,
            "averagePace": None if other is None else other.average_pace,
            "averageHeartRate": None if other is None else other.average_heart_rate,
            "maxHeartRate": None if other is None else other.max_heart_rate,
            "temperature": None if other is None else other.temperature,
            "elevationGainM": None if other is None else other.total_ascent,
            "similarity": match.similarity_pct if match.similarity_pct is not None else round((match.similarity_score or 0) * 100, 2),
            "category": match.category,
            "direction": match.direction or ("REVERSE_DIRECTION" if match.reverse_direction else "SAME_DIRECTION"),
            "coverage": match.overlap_quality,
            "medianDistanceM": match.median_distance_m or match.mean_distance_m,
            "distanceSimilarity": match.distance_similarity,
            "secure": bool(match.secure),
            "comparable": bool(match.comparable),
            "gpsQuality": None if quality_score is None else quality_label(quality_score or 0.0),
            "sportType": sport_type,
            "coverageA": match.coverage_a,
            "coverageB": match.coverage_b,
            "warnings": match.warnings or [],
            "sameRoute": bool(match.same_route),
            "reverseDirection": bool(match.reverse_direction),
        }

    def list_routes(self, db: Session, *, limit: int = 50, offset: int = 0) -> dict:
        query = db.query(RouteGroup).order_by(RouteGroup.activity_count.desc(), RouteGroup.route_id.asc())
        total = query.count()
        groups = query.offset(offset).limit(limit).all()
        return {
            "total": total,
            "routes": [
                {
                    "routeId": group.route_id,
                    "name": group.user_name or group.auto_name,
                    "userName": group.user_name,
                    "activityCount": group.activity_count,
                    "typicalDistanceM": group.typical_distance_m,
                    "firstActivityAt": group.first_activity_at.isoformat() if group.first_activity_at else None,
                    "lastActivityAt": group.last_activity_at.isoformat() if group.last_activity_at else None,
                    "meanSimilarity": group.mean_similarity,
                    "representativeActivityId": group.representative_activity_id,
                }
                for group in groups
            ],
        }

    def route_detail(self, route_id: str, db: Session) -> dict:
        group = db.query(RouteGroup).filter_by(route_id=route_id).first()
        if group is None:
            return {"status": "not_found", "routeId": route_id}
        representative = None
        if group.representative_activity_id:
            fingerprint = db.query(ActivityRouteFingerprint).filter_by(activity_id=group.representative_activity_id).first()
            representative = None if fingerprint is None else fingerprint.simplified_geometry
        return {
            "status": "ok",
            "routeId": group.route_id,
            "name": group.user_name or group.auto_name,
            "userName": group.user_name,
            "autoName": group.auto_name,
            "representativeActivityId": group.representative_activity_id,
            "typicalDistanceM": group.typical_distance_m,
            "activityCount": group.activity_count,
            "firstActivityAt": group.first_activity_at.isoformat() if group.first_activity_at else None,
            "lastActivityAt": group.last_activity_at.isoformat() if group.last_activity_at else None,
            "meanSimilarity": group.mean_similarity,
            "algorithmVersion": group.algorithm_version,
            "geometry": representative,
        }

    def route_statistics(self, route_id: str, db: Session, **kwargs) -> dict:
        return route_statistics(db, route_id, **kwargs)

    def route_activities(self, route_id: str, db: Session) -> dict:
        group = db.query(RouteGroup).filter_by(route_id=route_id).first()
        if group is None:
            return {"status": "not_found", "routeId": route_id}
        memberships = db.query(RouteMembership).filter_by(route_id=route_id).all()
        activities = {
            activity.activity_id: activity
            for activity in db.query(Activity).filter(
                Activity.activity_id.in_([item.activity_id for item in memberships] or [""])
            )
        }
        rows = []
        for membership in memberships:
            activity = activities.get(membership.activity_id)
            fingerprint = db.query(ActivityRouteFingerprint).filter_by(activity_id=membership.activity_id).first()
            rows.append(
                {
                    "activityId": membership.activity_id,
                    "startTime": None if activity is None or activity.start_time is None else activity.start_time.isoformat(),
                    "distanceM": None if activity is None else activity.distance,
                    "durationS": None if activity is None else activity.duration,
                    "elapsedDurationS": None if activity is None else activity.elapsed_duration,
                    "movingDurationS": None if activity is None else activity.moving_duration,
                    "averagePace": None if activity is None else activity.average_pace,
                    "averageHeartRate": None if activity is None else activity.average_heart_rate,
                    "maxHeartRate": None if activity is None else activity.max_heart_rate,
                    "temperature": None if activity is None else activity.temperature,
                    "elevationGainM": None if activity is None else activity.total_ascent,
                    "similarity": membership.similarity,
                    "direction": membership.direction,
                    "secure": membership.secure,
                    "excluded": membership.excluded,
                    "membershipSource": membership.membership_source,
                    "gpsQuality": None if fingerprint is None else quality_label(fingerprint.quality_score or 0.0),
                }
            )
        rows.sort(key=lambda item: item["startTime"] or "", reverse=True)
        return {"status": "ok", "routeId": route_id, "activities": rows}

    def geometry(self, activity_id: str, db: Session, compare_id: Optional[str] = None) -> dict:
        fingerprint = db.query(ActivityRouteFingerprint).filter_by(activity_id=str(activity_id)).first()
        if fingerprint is None:
            return {"status": "missing_gps", "activityId": str(activity_id)}
        reference = _display_points(fingerprint)
        payload = {
            "status": "ok",
            "activityId": str(activity_id),
            "points": reference,
            "start": None if not reference else reference[0],
            "end": None if not reference else reference[-1],
        }
        if compare_id:
            other = db.query(ActivityRouteFingerprint).filter_by(activity_id=str(compare_id)).first()
            points = [] if other is None else _display_points(other)
            deviations = []
            if reference and points:
                import numpy as np

                ref = np.asarray(reference, dtype=float)
                cmp = np.asarray(points, dtype=float)
                lat0 = float(ref[:, 0].mean())
                lon0 = float(ref[:, 1].mean())
                deviations = [round(float(value), 1) for value in distances_to_segments(cmp, [ref], lat0, lon0)]
            payload["comparison"] = {
                "activityId": str(compare_id),
                "points": points,
                "deviationsM": deviations,
                "start": None if not points else points[0],
                "end": None if not points else points[-1],
            }
        return payload

    def rename_route(self, route_id: str, name: str, db: Session) -> dict:
        group = db.query(RouteGroup).filter_by(route_id=route_id).first()
        if group is None:
            return {"status": "not_found"}
        group.user_name = name.strip() or None
        group.updated_at = _now()
        db.commit()
        return {"status": "ok", "routeId": route_id, "name": group.user_name or group.auto_name}

    def set_membership(self, activity_id: str, route_id: str, action: str, db: Session) -> dict:
        membership = db.query(RouteMembership).filter_by(activity_id=activity_id).first()
        if action == "exclude":
            if membership:
                membership.excluded = True
                membership.membership_source = "manual"
            db.add(
                RouteMatchOverride(
                    activity_id=activity_id,
                    route_id=route_id,
                    action="exclude",
                    created_at=_now(),
                )
            )
        elif action == "include":
            if membership:
                db.delete(membership)
                db.flush()
            db.add(
                RouteMembership(
                    route_id=route_id,
                    activity_id=activity_id,
                    direction="SAME_DIRECTION",
                    similarity=None,
                    secure=True,
                    membership_source="manual",
                    excluded=False,
                )
            )
            fingerprint = db.query(ActivityRouteFingerprint).filter_by(activity_id=activity_id).first()
            if fingerprint:
                fingerprint.route_group_key = route_id
        elif action == "reject_match":
            db.add(
                RouteMatchOverride(
                    activity_id=activity_id,
                    other_activity_id=route_id,
                    action="reject_match",
                    created_at=_now(),
                )
            )
        refresh_group(db, route_id)
        db.commit()
        return {"status": "ok", "activityId": activity_id, "action": action}

    def merge_routes(self, source_id: str, target_id: str, db: Session) -> dict:
        source = db.query(RouteGroup).filter_by(route_id=source_id).first()
        target = db.query(RouteGroup).filter_by(route_id=target_id).first()
        if source is None or target is None or source_id == target_id:
            return {"status": "invalid"}
        for membership in db.query(RouteMembership).filter_by(route_id=source_id).all():
            membership.route_id = target_id
            membership.membership_source = "manual"
            fingerprint = db.query(ActivityRouteFingerprint).filter_by(activity_id=membership.activity_id).first()
            if fingerprint:
                fingerprint.route_group_key = target_id
        if not target.user_name and source.user_name:
            target.user_name = source.user_name
        db.flush()
        db.expire(source, ["memberships"])
        db.delete(source)
        db.flush()
        refresh_group(db, target_id)
        db.commit()
        return {"status": "ok", "routeId": target_id}

    def status(self, db: Session) -> dict:
        job = db.query(RouteIndexJob).order_by(RouteIndexJob.id.desc()).first()
        fingerprint_count = db.query(ActivityRouteFingerprint).filter(
            ActivityRouteFingerprint.method_version == ALGORITHM_VERSION
        ).count()
        route_count = db.query(RouteGroup).count()
        matched = db.query(RouteMembership).filter(RouteMembership.secure.is_(True)).count()
        if job is None:
            return {
                "status": "idle",
                "processed": fingerprint_count,
                "total": 0,
                "validGps": fingerprint_count,
                "routeCount": route_count,
                "matchedActivities": matched,
                "errors": 0,
                "algorithmVersion": ALGORITHM_VERSION,
            }
        return {
            "status": job.status,
            "processed": job.processed,
            "total": job.total,
            "validGps": job.valid_gps,
            "routeCount": job.route_count or route_count,
            "matchedActivities": job.matched_activities or matched,
            "errors": job.errors,
            "cursorActivityId": job.cursor_activity_id,
            "message": job.message,
            "algorithmVersion": job.algorithm_version or ALGORITHM_VERSION,
            "updatedAt": job.updated_at.isoformat() if job.updated_at else None,
        }

    def rebuild(self, db: Session, *, resume: bool = True, limit: Optional[int] = None) -> dict:
        ensure_rtree(db)
        job = db.query(RouteIndexJob).order_by(RouteIndexJob.id.desc()).first()
        if job is None or job.status not in {"running", "interrupted"} or not resume:
            job = RouteIndexJob(
                status="running",
                processed=0,
                valid_gps=0,
                errors=0,
                algorithm_version=ALGORITHM_VERSION,
                started_at=_now(),
                updated_at=_now(),
            )
            db.add(job)
            db.commit()
            resume_cursor = None
        else:
            resume_cursor = job.cursor_activity_id
            job.status = "running"
            job.updated_at = _now()
            db.commit()

        query = apply_running_activity_filter(db.query(Activity).order_by(Activity.start_time.asc(), Activity.activity_id.asc()))
        activities = query.all()
        if limit:
            activities = activities[:limit]
        job.total = len(activities)
        if resume_cursor is None:
            job.processed = 0
            job.valid_gps = 0
            job.errors = 0
        db.commit()

        passed_cursor = resume_cursor is None
        for activity in activities:
            if not passed_cursor:
                if str(activity.activity_id) == str(resume_cursor):
                    passed_cursor = True
                continue
            try:
                result = self.index_activity(activity.activity_id, db, force=False)
                if result.get("status") in {"ok", "unchanged"}:
                    job.valid_gps += 1
                job.processed += 1
                job.cursor_activity_id = activity.activity_id
                if job.processed % 25 == 0 or job.processed == job.total:
                    job.route_count = db.query(RouteGroup).count()
                    job.matched_activities = (
                        db.query(RouteMembership.activity_id)
                        .filter(RouteMembership.secure.is_(True))
                        .count()
                    )
                job.updated_at = _now()
                db.commit()
            except Exception as exc:
                logger.warning("Ruteindeks feilet for %s: %s", activity.activity_id, exc)
                db.rollback()
                job = db.query(RouteIndexJob).order_by(RouteIndexJob.id.desc()).first()
                if job is None:
                    break
                job.errors += 1
                job.processed += 1
                job.cursor_activity_id = activity.activity_id
                job.message = str(exc)
                job.updated_at = _now()
                db.commit()

        job = db.query(RouteIndexJob).order_by(RouteIndexJob.id.desc()).first()
        if job:
            job.status = "completed"
            job.route_count = db.query(RouteGroup).count()
            job.updated_at = _now()
            db.commit()
        return self.status(db)

    def start_rebuild(self, storage_dir: str) -> dict:
        global _job_thread
        with _job_lock:
            if _job_thread is not None and _job_thread.is_alive():
                db = SessionLocal()
                try:
                    return self.status(db)
                finally:
                    db.close()

            def _run() -> None:
                db = SessionLocal()
                try:
                    RouteIndexService(DataStorage(storage_dir)).rebuild(db, resume=True)
                except Exception:
                    logger.exception("Bakgrunnsindeksering av ruter feilet")
                    job = db.query(RouteIndexJob).order_by(RouteIndexJob.id.desc()).first()
                    if job:
                        job.status = "interrupted"
                        job.updated_at = _now()
                        db.commit()
                finally:
                    db.close()

            _job_thread = threading.Thread(target=_run, name="route-index", daemon=True)
            _job_thread.start()
        db = SessionLocal()
        try:
            job = db.query(RouteIndexJob).order_by(RouteIndexJob.id.desc()).first()
            if job is None or job.status not in {"running"}:
                # Tråden kan være i ferd med å opprette jobben.
                return {"status": "running", "message": "Historiske løperuter analyseres."}
            return self.status(db)
        finally:
            db.close()
