"""Indeksering, oppdagelse og oppslag for personlige segmenter."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ...database.models.activity import Activity, ActivityType
from ...database.models.segment import (
    Segment,
    SegmentActivityState,
    SegmentDiscoveryJob,
    SegmentEffort,
    SegmentGeometry,
    SegmentOverride,
    SegmentRelation,
    SegmentTrackCell,
)
from ...database.models.sleep import Weight
from ...database.session import SessionLocal
from ...storage import DataStorage
from ...utils.activity_filters import RUNNING_TYPE_KEYS
from .config import ALGORITHM_VERSION, DEFAULT_CONFIG, STANDARD_DISTANCES_M
from .segment_candidate_service import candidate_segment_ids, delete_segment_rtree, ensure_segment_rtree, upsert_segment_rtree
from .segment_classification_service import classify_segment, steepest_window
from .segment_deduplication_service import deduplicate, parent_child_pairs
from .segment_discovery_service import discover_from_sequences, track_cells
from .segment_effort_service import effort_metrics
from .segment_equal_length import effort_epoch, equal_length_seconds, project_progress_m, reference_progress_m
from .segment_matching_service import find_passages
from .segment_statistics_service import refresh_segment_stats, segment_statistics_payload
from .segment_track import SegmentTrack, load_segment_track

logger = logging.getLogger(__name__)

_job_lock = threading.Lock()
_job_thread: threading.Thread | None = None
_equal_length_lock = threading.Lock()
_equal_length_pending: set[str] = set()
_equal_length_running = False


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _quality_label(score: Optional[float]) -> Optional[str]:
    if score is None:
        return None
    if score >= 0.9:
        return "HIGH"
    if score >= 0.5:
        return "MEDIUM"
    if score >= 0.2:
        return "LOW"
    return "INSUFFICIENT"


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


class SegmentIndexService:
    def __init__(self, storage: DataStorage):
        self.storage = storage

    def _details(self, activity_id: str):
        try:
            return self.storage.get_activity_details(int(activity_id))
        except (TypeError, ValueError):
            return self.storage.get_activity_details(activity_id)  # type: ignore[arg-type]

    def _sport(self, activity: Activity) -> Optional[str]:
        if activity.activity_type is not None:
            return activity.activity_type.type_key
        return None

    def _eligible(self, activity: Activity) -> bool:
        sport = self._sport(activity)
        return sport in RUNNING_TYPE_KEYS

    def load_track(self, activity: Activity) -> SegmentTrack:
        details = self._details(activity.activity_id)
        return load_segment_track(activity.activity_id, details, activity.distance)

    def _weight_kg(self, db: Session, when: Optional[datetime]) -> Optional[float]:
        query = db.query(Weight).filter(Weight.weight.isnot(None))
        if when is not None:
            query = query.filter(Weight.measurement_date <= when.date())
        row = query.order_by(Weight.measurement_date.desc()).first()
        if row is None or row.weight is None:
            return None
        return float(row.weight)

    def _max_effort_seq(self, db: Session) -> int:
        last = db.query(SegmentEffort.effort_id).order_by(SegmentEffort.effort_id.desc()).first()
        if not last or not last[0]:
            return 0
        try:
            return int(str(last[0]).split("-")[1])
        except (IndexError, ValueError):
            return db.query(func.count(SegmentEffort.effort_id)).scalar() or 0

    def _next_ids(self, db: Session) -> tuple[str, str, int]:
        count = db.query(func.count(Segment.segment_id)).scalar() or 0
        rtree = db.query(func.max(Segment.rtree_id)).scalar() or 0
        number = int(count) + 1
        return f"segment-{number:04d}", f"family-{number:04d}", int(rtree) + 1

    def _bbox(self, points: list[list[float]]) -> tuple[float, float, float, float]:
        lats = [point[0] for point in points]
        lons = [point[1] for point in points]
        return min(lats), max(lats), min(lons), max(lons)

    def index_cells(self, activity: Activity, track: SegmentTrack, db: Session) -> None:
        db.query(SegmentTrackCell).filter_by(activity_id=activity.activity_id).delete(synchronize_session=False)
        for row in track_cells(track):
            db.add(SegmentTrackCell(activity_id=activity.activity_id, **row))

    def match_activity(self, activity_id: str, db: Session, *, force: bool = False) -> dict[str, Any]:
        activity = db.query(Activity).filter_by(activity_id=str(activity_id)).first()
        if activity is None:
            return {"status": "missing_activity", "activityId": str(activity_id)}
        if not self._eligible(activity):
            self.remove_activity(activity.activity_id, db)
            db.commit()
            return {"status": "skipped", "activityId": activity.activity_id}
        track = self.load_track(activity)
        state = db.query(SegmentActivityState).filter_by(activity_id=activity.activity_id).first()
        if (
            not force
            and state is not None
            and state.source_data_hash == track.source_hash
            and state.algorithm_version == ALGORITHM_VERSION
            and state.status == "matched"
        ):
            return {"status": "unchanged", "activityId": activity.activity_id}
        if not track.usable:
            self.remove_activity(activity.activity_id, db, keep_state=True)
            db.merge(
                SegmentActivityState(
                    activity_id=activity.activity_id,
                    source_data_hash=track.source_hash,
                    algorithm_version=ALGORITHM_VERSION,
                    status="missing_gps",
                    updated_at=_now(),
                )
            )
            db.commit()
            return {"status": "missing_gps", "activityId": activity.activity_id}

        self.index_cells(activity, track, db)
        rejected_keys = {
            (effort.segment_id, effort.passage_number)
            for effort in db.query(SegmentEffort).filter_by(activity_id=activity.activity_id, rejected=True)
        }
        db.query(SegmentEffort).filter_by(activity_id=activity.activity_id).delete(synchronize_session=False)
        coords = track.coords()
        bbox = (
            float(coords[:, 0].min()),
            float(coords[:, 0].max()),
            float(coords[:, 1].min()),
            float(coords[:, 1].max()),
        )
        segment_ids = candidate_segment_ids(db, bbox)
        weight = self._weight_kg(db, activity.start_time)
        touched = set()
        effort_seq = self._max_effort_seq(db)
        for segment_id in segment_ids:
            segment = db.query(Segment).filter_by(segment_id=segment_id).first()
            geometry = db.query(SegmentGeometry).filter_by(
                segment_id=segment_id, geometry_version=segment.geometry_version if segment else 1
            ).first()
            if segment is None or geometry is None:
                continue
            passages = find_passages(track, geometry.points, segment.distance_m)
            for passage in passages:
                effort_seq += 1
                metrics = effort_metrics(
                    track,
                    passage,
                    segment.distance_m,
                    activity_type=self._sport(activity),
                    activity_distance_m=activity.distance,
                    weight_kg=weight,
                )
                db.add(
                    SegmentEffort(
                        effort_id=f"effort-{effort_seq:06d}",
                        segment_id=segment.segment_id,
                        geometry_version=segment.geometry_version,
                        activity_id=activity.activity_id,
                        passage_number=passage.passage_number,
                        start_timestamp=passage.start_time,
                        end_timestamp=passage.end_time,
                        start_distance_m=passage.start_distance_m,
                        end_distance_m=passage.end_distance_m,
                        elapsed_seconds=passage.elapsed_seconds,
                        equal_length_seconds=equal_length_seconds(
                            track,
                            geometry.points,
                            segment.distance_m,
                            passage.start_epoch,
                            passage.end_epoch,
                        ),
                        equal_length_computed=True,
                        moving_seconds=metrics["movingSeconds"],
                        paused_seconds=metrics["pausedSeconds"],
                        actual_distance_m=passage.actual_distance_m,
                        average_pace=metrics["averagePace"],
                        average_speed_kmh=metrics["averageSpeedKmh"],
                        average_hr=metrics["averageHr"],
                        median_hr=metrics["medianHr"],
                        maximum_hr=metrics["maximumHr"],
                        start_hr=metrics["startHr"],
                        end_hr=metrics["endHr"],
                        hr_change=metrics["hrChange"],
                        hr_coverage=metrics["hrCoverage"],
                        average_cadence=metrics["averageCadence"],
                        average_power=metrics["averagePower"],
                        power_per_kg=metrics["powerPerKg"],
                        temperature=metrics["temperature"],
                        elevation_gain_m=metrics["elevationGainM"],
                        elevation_loss_m=metrics["elevationLossM"],
                        net_elevation_m=metrics["netElevationM"],
                        average_grade=metrics["averageGrade"],
                        distance_before_m=metrics["distanceBeforeM"],
                        time_before_s=metrics["timeBeforeS"],
                        activity_fraction_before=metrics["activityFractionBefore"],
                        activity_type=metrics["activityType"],
                        match_score=passage.match_score,
                        gps_coverage=passage.coverage,
                        sequence_score=passage.sequence_score,
                        timing_quality=metrics["timingQuality"],
                        timing_precision_s=passage.timing_precision_s,
                        quality=metrics["quality"],
                        quality_flags=metrics["qualityFlags"],
                        approved=passage.approved,
                        rankable=metrics["rankable"],
                        rejected=(segment.segment_id, passage.passage_number) in rejected_keys,
                        source_data_hash=track.source_hash,
                        algorithm_version=ALGORITHM_VERSION,
                        created_at=_now(),
                    )
                )
            touched.add(segment.segment_id)
        db.flush()
        for segment_id in touched:
            refresh_segment_stats(db, segment_id)
        db.merge(
            SegmentActivityState(
                activity_id=activity.activity_id,
                source_data_hash=track.source_hash,
                algorithm_version=ALGORITHM_VERSION,
                status="matched",
                updated_at=_now(),
            )
        )
        db.commit()
        return {"status": "matched", "activityId": activity.activity_id, "segments": len(touched)}

    def remove_activity(self, activity_id: str, db: Session, *, keep_state: bool = False) -> None:
        efforts = db.query(SegmentEffort).filter_by(activity_id=str(activity_id)).all()
        touched = {effort.segment_id for effort in efforts}
        db.query(SegmentEffort).filter_by(activity_id=str(activity_id)).delete(synchronize_session=False)
        db.query(SegmentTrackCell).filter_by(activity_id=str(activity_id)).delete(synchronize_session=False)
        if not keep_state:
            db.query(SegmentActivityState).filter_by(activity_id=str(activity_id)).delete(synchronize_session=False)
        db.flush()
        for segment_id in touched:
            refresh_segment_stats(db, segment_id)

    def discover(self, db: Session, *, resume: bool = True) -> dict[str, Any]:
        started = time.perf_counter()
        ensure_segment_rtree(db)
        job = db.query(SegmentDiscoveryJob).order_by(SegmentDiscoveryJob.id.desc()).first()
        if job is None or not resume or job.status in {"completed", "idle"}:
            job = SegmentDiscoveryJob(
                status="running",
                phase="cells",
                algorithm_version=ALGORITHM_VERSION,
                started_at=_now(),
                updated_at=_now(),
            )
            db.add(job)
            db.commit()
        else:
            job.status = "running"
            job.updated_at = _now()
            db.commit()

        activities = (
            db.query(Activity)
            .join(ActivityType, Activity.activity_type_id == ActivityType.id)
            .filter(ActivityType.type_key.in_(RUNNING_TYPE_KEYS))
            .order_by(Activity.activity_id)
            .all()
        )
        job.total = len(activities)
        resume_phase = job.phase if resume else "cells"
        indexed_activities = db.query(func.count(func.distinct(SegmentTrackCell.activity_id))).scalar() or 0
        # Når cellesøket allerede er ferdig, skal en ny start fortsette med korridorsøket.
        skip_cells = bool(resume and resume_phase in {"discover", "match"} and indexed_activities > 0)
        valid = 0
        if skip_cells:
            valid = (
                db.query(SegmentActivityState)
                .filter(SegmentActivityState.status.in_(("celled", "matched")))
                .count()
            )
            job.processed = 0
            job.valid_gps = valid
            job.phase = "discover"
            job.updated_at = _now()
            db.commit()
        else:
            job.processed = 0
            cursor = job.cursor_activity_id if resume and resume_phase == "cells" else None
            for activity in activities:
                if cursor and activity.activity_id <= cursor:
                    state = db.query(SegmentActivityState).filter_by(activity_id=activity.activity_id).first()
                    if state and state.status in {"matched", "missing_gps", "celled"}:
                        valid += 1 if state.status != "missing_gps" else 0
                        continue
                try:
                    track = self.load_track(activity)
                    if not track.usable:
                        self.remove_activity(activity.activity_id, db, keep_state=True)
                        db.merge(
                            SegmentActivityState(
                                activity_id=activity.activity_id,
                                source_data_hash=track.source_hash,
                                algorithm_version=ALGORITHM_VERSION,
                                status="missing_gps",
                                updated_at=_now(),
                            )
                        )
                    else:
                        self.index_cells(activity, track, db)
                        db.merge(
                            SegmentActivityState(
                                activity_id=activity.activity_id,
                                source_data_hash=track.source_hash,
                                algorithm_version=ALGORITHM_VERSION,
                                status="celled",
                                updated_at=_now(),
                            )
                        )
                        valid += 1
                    job.processed += 1
                    job.valid_gps = valid
                    job.cursor_activity_id = activity.activity_id
                    job.updated_at = _now()
                    db.commit()
                except Exception as exc:
                    db.rollback()
                    job = db.query(SegmentDiscoveryJob).order_by(SegmentDiscoveryJob.id.desc()).first()
                    job.errors += 1
                    job.message = str(exc)
                    job.updated_at = _now()
                    db.commit()

            job.phase = "discover"
            db.commit()
        sequences: dict[str, list[tuple[int, int]]] = {}
        coordinates: dict[str, list[tuple[float, float, Optional[float]]]] = {}
        days: dict[str, str] = {}
        cell_rows = db.query(SegmentTrackCell).order_by(SegmentTrackCell.activity_id, SegmentTrackCell.seq).all()
        for row in cell_rows:
            sequences.setdefault(row.activity_id, []).append((row.cell_x, row.cell_y))
            coordinates.setdefault(row.activity_id, []).append((row.latitude, row.longitude, row.altitude))
        for activity in activities:
            if activity.local_start_date is not None:
                days[activity.activity_id] = str(activity.local_start_date)
            elif activity.start_time is not None:
                days[activity.activity_id] = activity.start_time.date().isoformat()
            else:
                days[activity.activity_id] = activity.activity_id

        def _discover_progress(done: int, total: int) -> None:
            current = db.query(SegmentDiscoveryJob).order_by(SegmentDiscoveryJob.id.desc()).first()
            if current is None:
                return
            current.processed = done
            current.total = total
            current.updated_at = _now()
            db.commit()

        discovered = discover_from_sequences(sequences, coordinates, days, progress=_discover_progress)
        job.candidate_count = len(discovered)
        kept, duplicates = deduplicate(discovered)
        job.duplicate_count = duplicates
        job.rejected_count = max(0, len(discovered) - len(kept))

        existing = db.query(Segment).filter(Segment.source_type == "AUTO_DISCOVERED").all()
        created = 0
        for candidate in kept:
            if self._existing_match(existing, candidate.points, candidate.distance_m):
                continue
            self._store_segment(db, candidate.points, candidate.altitudes, candidate.distance_m, "AUTO_DISCOVERED")
            created += 1
        db.flush()
        self._link_families_and_children(db)
        db.commit()

        job.phase = "match"
        job.cursor_activity_id = None
        db.commit()
        matched_efforts = 0
        for activity in activities:
            state = db.query(SegmentActivityState).filter_by(activity_id=activity.activity_id).first()
            if state and state.status == "missing_gps":
                continue
            result = self.match_activity(activity.activity_id, db, force=True)
            if result.get("status") == "matched":
                matched_efforts += 1
            job = db.query(SegmentDiscoveryJob).order_by(SegmentDiscoveryJob.id.desc()).first()
            job.cursor_activity_id = activity.activity_id
            job.updated_at = _now()
            db.commit()

        elapsed = time.perf_counter() - started
        job = db.query(SegmentDiscoveryJob).order_by(SegmentDiscoveryJob.id.desc()).first()
        job.status = "completed"
        job.phase = "done"
        job.segment_count = db.query(Segment).count()
        job.effort_count = db.query(SegmentEffort).count()
        job.valid_gps = valid
        job.metrics = {
            "wallSeconds": round(elapsed, 3),
            "createdSegments": created,
            "matchedActivities": matched_efforts,
        }
        job.updated_at = _now()
        db.commit()
        return self.status(db)

    def _existing_match(self, existing: list[Segment], points: list[list[float]], distance_m: float) -> bool:
        from .segment_deduplication_service import _coverage

        for segment in existing:
            geometry = segment.geometry
            if geometry is None:
                continue
            length_ratio = abs(segment.distance_m - distance_m) / max(segment.distance_m, 1.0)
            if length_ratio > 0.08:
                continue
            mutual = min(
                _coverage(points, geometry.points, DEFAULT_CONFIG.tolerance_m),
                _coverage(geometry.points, points, DEFAULT_CONFIG.tolerance_m),
            )
            if mutual >= 0.9:
                return True
        return False

    def _store_segment(
        self,
        db: Session,
        points: list[list[float]],
        altitudes: list[Optional[float]],
        distance_m: float,
        source_type: str,
        *,
        custom_name: Optional[str] = None,
        favorite: bool = False,
        direction: str = "FORWARD",
        family_id: Optional[str] = None,
    ) -> Segment:
        segment_id, new_family, rtree_id = self._next_ids(db)
        # next_ids uses count, which can collide after deletes; bump until free.
        while db.query(Segment).filter_by(segment_id=segment_id).first() is not None:
            number = int(segment_id.split("-")[1]) + 1
            segment_id = f"segment-{number:04d}"
            new_family = f"family-{number:04d}"
            rtree_id += 1
        classified = classify_segment(points, altitudes, distance_m)
        bbox = self._bbox(points)
        segment = Segment(
            segment_id=segment_id,
            family_id=family_id or new_family,
            name=classified["name"],
            custom_name=custom_name,
            source_type=source_type,
            length_class=classified["lengthClass"],
            topography=classified["topography"],
            grade_class=classified["gradeClass"],
            geometry_type=classified["geometryType"],
            direction=direction,
            distance_m=distance_m,
            elevation_gain_m=classified["elevationGainM"],
            elevation_loss_m=classified["elevationLossM"],
            average_grade=classified["averageGrade"],
            start_lat=points[0][0],
            start_lon=points[0][1],
            end_lat=points[-1][0],
            end_lon=points[-1][1],
            bbox_min_lat=bbox[0],
            bbox_max_lat=bbox[1],
            bbox_min_lon=bbox[2],
            bbox_max_lon=bbox[3],
            geometry_version=1,
            quality_score=None,
            is_favorite=favorite,
            is_hidden=False,
            rtree_id=rtree_id,
            algorithm_version=ALGORITHM_VERSION,
            created_at=_now(),
            updated_at=_now(),
        )
        db.add(segment)
        db.flush()
        db.add(
            SegmentGeometry(
                segment_id=segment_id,
                geometry_version=1,
                points=points,
                elevation_profile=[
                    {"distanceM": None, "altitudeM": alt} for alt in altitudes
                ],
                created_at=_now(),
            )
        )
        db.flush()
        upsert_segment_rtree(db, segment)
        return segment

    def _link_families_and_children(self, db: Session) -> None:
        segments = db.query(Segment).all()
        geometries = {
            row.segment_id: row.points
            for row in db.query(SegmentGeometry).all()
        }
        for left in segments:
            for right in segments:
                if left.segment_id >= right.segment_id:
                    continue
                left_points = geometries.get(left.segment_id) or []
                right_points = geometries.get(right.segment_id) or []
                if len(left_points) < 2 or len(right_points) < 2:
                    continue
                reversed_right = list(reversed(right_points))
                from .segment_deduplication_service import _coverage

                if (
                    _coverage(left_points, reversed_right, DEFAULT_CONFIG.extended_tolerance_m) >= 0.9
                    and abs(left.distance_m - right.distance_m) / max(left.distance_m, 1) <= 0.08
                ):
                    right.family_id = left.family_id
                    left.direction = "FORWARD"
                    right.direction = "REVERSE"
        discovered_like = []
        # Parent/child among stored geometries.
        items = [(segment, geometries.get(segment.segment_id) or []) for segment in segments]
        for parent, parent_points in items:
            for child, child_points in items:
                if parent.segment_id == child.segment_id or not parent_points or not child_points:
                    continue
                if parent.distance_m < child.distance_m * 1.15:
                    continue
                from .segment_deduplication_service import _coverage

                if _coverage(child_points, parent_points, DEFAULT_CONFIG.extended_tolerance_m) >= 0.9:
                    child.parent_segment_id = parent.segment_id
                    exists = (
                        db.query(SegmentRelation)
                        .filter_by(
                            parent_segment_id=parent.segment_id,
                            child_segment_id=child.segment_id,
                            relation_type="contains",
                        )
                        .first()
                    )
                    if exists is None:
                        db.add(
                            SegmentRelation(
                                parent_segment_id=parent.segment_id,
                                child_segment_id=child.segment_id,
                                relation_type="contains",
                            )
                        )

    def status(self, db: Session) -> dict[str, Any]:
        job = db.query(SegmentDiscoveryJob).order_by(SegmentDiscoveryJob.id.desc()).first()
        if job is None:
            return {
                "status": "idle",
                "segmentCount": db.query(Segment).count(),
                "effortCount": db.query(SegmentEffort).count(),
                "algorithmVersion": ALGORITHM_VERSION,
            }
        return {
            "status": job.status,
            "phase": job.phase,
            "total": job.total,
            "processed": job.processed,
            "validGps": job.valid_gps,
            "candidateCount": job.candidate_count,
            "segmentCount": job.segment_count or db.query(Segment).count(),
            "effortCount": job.effort_count or db.query(SegmentEffort).count(),
            "duplicateCount": job.duplicate_count,
            "rejectedCount": job.rejected_count,
            "errors": job.errors,
            "cursorActivityId": job.cursor_activity_id,
            "message": job.message,
            "metrics": job.metrics,
            "algorithmVersion": job.algorithm_version,
        }

    def start_discovery(self, storage_dir: str) -> dict[str, Any]:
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
                    SegmentIndexService(DataStorage(storage_dir)).discover(db, resume=True)
                except Exception:
                    logger.exception("Segmentoppdagelse feilet")
                    job = db.query(SegmentDiscoveryJob).order_by(SegmentDiscoveryJob.id.desc()).first()
                    if job:
                        job.status = "interrupted"
                        job.updated_at = _now()
                        db.commit()
                finally:
                    db.close()

            _job_thread = threading.Thread(target=_run, name="segment-discovery", daemon=True)
            _job_thread.start()
        db = SessionLocal()
        try:
            return self.status(db)
        finally:
            db.close()

    def activity_segments(self, activity_id: str, db: Session) -> dict[str, Any]:
        activity = db.query(Activity).filter_by(activity_id=str(activity_id)).first()
        if activity is None:
            return {"status": "missing_activity", "activityId": str(activity_id), "segments": []}
        state = db.query(SegmentActivityState).filter_by(activity_id=str(activity_id)).first()
        if state is None:
            track = self.load_track(activity)
            if not track.usable:
                return {"status": "missing_gps", "activityId": str(activity_id), "segments": []}
            return {"status": "not_indexed", "activityId": str(activity_id), "segments": []}
        if state.status == "missing_gps":
            return {"status": "missing_gps", "activityId": str(activity_id), "segments": []}
        efforts = (
            db.query(SegmentEffort)
            .filter_by(activity_id=str(activity_id), rejected=False)
            .order_by(SegmentEffort.start_timestamp, SegmentEffort.passage_number)
            .all()
        )
        grouped: dict[str, list[SegmentEffort]] = {}
        for effort in efforts:
            grouped.setdefault(effort.segment_id, []).append(effort)
        rows = []
        high = 0
        limited = 0
        for segment_id, items in grouped.items():
            segment = db.query(Segment).filter_by(segment_id=segment_id).first()
            if segment is None or segment.is_hidden:
                continue
            best = next((item for item in items if item.approved), items[0])
            if best.quality == "HIGH":
                high += 1
            elif best.quality in {"LOW", "INSUFFICIENT", "MEDIUM"}:
                limited += 1
            rows.append(self._activity_row(segment, items))
        return {
            "status": "ok",
            "activityId": str(activity_id),
            "segmentCount": len(rows),
            "highQualityCount": high,
            "limitedQualityCount": limited,
            "segments": rows,
        }

    def activity_comparable_segments(self, activity_id: str, db: Session) -> dict[str, Any]:
        """Segmenter på økten som også er passert med nøyaktig samme lengde."""
        activity = db.query(Activity).filter_by(activity_id=str(activity_id)).first()
        if activity is None:
            return {"status": "missing_activity", "activityId": str(activity_id), "segments": []}
        state = db.query(SegmentActivityState).filter_by(activity_id=str(activity_id)).first()
        if state is None:
            track = self.load_track(activity)
            if not track.usable:
                return {"status": "missing_gps", "activityId": str(activity_id), "segments": []}
            return {"status": "not_indexed", "activityId": str(activity_id), "segments": []}
        if state.status == "missing_gps":
            return {"status": "missing_gps", "activityId": str(activity_id), "segments": []}

        current_efforts = (
            db.query(SegmentEffort)
            .filter_by(activity_id=str(activity_id), rejected=False)
            .order_by(SegmentEffort.start_timestamp, SegmentEffort.passage_number)
            .all()
        )
        segment_ids = []
        for effort in current_efforts:
            if effort.segment_id not in segment_ids:
                segment_ids.append(effort.segment_id)

        segments = []
        for segment_id in segment_ids:
            segment = db.query(Segment).filter_by(segment_id=segment_id).first()
            if segment is None or segment.is_hidden or segment.distance_m is None or segment.distance_m <= 0:
                continue
            segments.append(segment)
        pending = 0
        if segments:
            pending = (
                db.query(SegmentEffort)
                .filter(
                    SegmentEffort.segment_id.in_([segment.segment_id for segment in segments]),
                    SegmentEffort.equal_length_computed.is_(False),
                )
                .count()
            )
        if pending:
            self.request_equal_lengths([segment.segment_id for segment in segments])

        rows = []
        for segment in segments:
            segment_id = segment.segment_id
            efforts = (
                db.query(SegmentEffort)
                .filter_by(segment_id=segment_id, rejected=False)
                .filter(SegmentEffort.equal_length_seconds.isnot(None))
                .order_by(
                    SegmentEffort.equal_length_seconds.asc(),
                    SegmentEffort.start_timestamp.desc(),
                )
                .all()
            )
            current = [effort for effort in efforts if effort.activity_id == str(activity_id)]
            others = [effort for effort in efforts if effort.activity_id != str(activity_id)]
            if not current or not others:
                continue
            activity_ids = sorted({effort.activity_id for effort in efforts})
            activities = {
                row.activity_id: row
                for row in db.query(Activity).filter(Activity.activity_id.in_(activity_ids)).all()
            }
            passages = [
                self._comparable_passage(effort, activities.get(effort.activity_id), str(activity_id), segment.distance_m)
                for effort in efforts
            ]
            primary = min(current, key=lambda effort: (effort.equal_length_seconds, effort.passage_number))
            rows.append({
                "segmentId": segment.segment_id,
                "name": segment.custom_name or segment.name,
                "distanceM": segment.distance_m,
                "currentEffortId": primary.effort_id,
                "currentEqualLengthSeconds": primary.equal_length_seconds,
                "passageCount": len(passages),
                "passages": passages,
            })
        return {
            "status": "computing" if pending else "ok",
            "activityId": str(activity_id),
            "segmentCount": len(rows),
            "segments": rows,
        }

    def _comparable_passage(
        self,
        effort: SegmentEffort,
        activity: Optional[Activity],
        current_activity_id: str,
        distance_m: float,
    ) -> dict[str, Any]:
        seconds = effort.equal_length_seconds
        pace = None
        if seconds is not None and distance_m > 0:
            pace = seconds / (distance_m / 1000.0)
        date_value = None
        if activity is not None and activity.local_start_date is not None:
            date_value = activity.local_start_date.isoformat()
        elif effort.start_timestamp is not None:
            date_value = effort.start_timestamp.date().isoformat()
        return {
            "effortId": effort.effort_id,
            "activityId": effort.activity_id,
            "activityName": None if activity is None else activity.activity_name,
            "date": date_value,
            "passageNumber": effort.passage_number,
            "equalLengthSeconds": seconds,
            "distanceM": distance_m,
            "pace": pace,
            "current": effort.activity_id == current_activity_id,
        }

    def _activity_row(self, segment: Segment, efforts: list[SegmentEffort]) -> dict[str, Any]:
        primary = next((effort for effort in efforts if effort.approved), efforts[0])
        return {
            "segmentId": segment.segment_id,
            "name": segment.custom_name or segment.name,
            "distanceM": segment.distance_m,
            "averageGrade": segment.average_grade,
            "topography": segment.topography,
            "direction": segment.direction,
            "passageCount": len(efforts),
            "elapsedSeconds": primary.elapsed_seconds,
            "pace": primary.average_pace,
            "averageHr": primary.average_hr,
            "historicalPassages": segment.effort_count,
            "quality": primary.quality,
            "approved": primary.approved,
            "flags": primary.quality_flags or [],
            "startTimestamp": _iso(primary.start_timestamp),
            "endTimestamp": _iso(primary.end_timestamp),
            "efforts": [self._effort_payload(effort) for effort in efforts],
        }

    def _effort_payload(self, effort: SegmentEffort) -> dict[str, Any]:
        return {
            "effortId": effort.effort_id,
            "segmentId": effort.segment_id,
            "activityId": effort.activity_id,
            "passageNumber": effort.passage_number,
            "startTimestamp": _iso(effort.start_timestamp),
            "endTimestamp": _iso(effort.end_timestamp),
            "startDistanceM": effort.start_distance_m,
            "endDistanceM": effort.end_distance_m,
            "elapsedSeconds": effort.elapsed_seconds,
            "equalLengthSeconds": effort.equal_length_seconds,
            "comparisonDistanceM": None,
            "movingSeconds": effort.moving_seconds,
            "pausedSeconds": effort.paused_seconds,
            "actualDistanceM": effort.actual_distance_m,
            "pace": effort.average_pace,
            "speedKmh": effort.average_speed_kmh,
            "averageHr": effort.average_hr,
            "medianHr": effort.median_hr,
            "maximumHr": effort.maximum_hr,
            "startHr": effort.start_hr,
            "endHr": effort.end_hr,
            "hrChange": effort.hr_change,
            "hrCoverage": effort.hr_coverage,
            "cadence": effort.average_cadence,
            "power": effort.average_power,
            "powerPerKg": effort.power_per_kg,
            "temperature": effort.temperature,
            "elevationGainM": effort.elevation_gain_m,
            "distanceBeforeM": effort.distance_before_m,
            "timeBeforeS": effort.time_before_s,
            "quality": effort.quality,
            "timingQuality": effort.timing_quality,
            "timingPrecisionS": effort.timing_precision_s,
            "gpsCoverage": effort.gps_coverage,
            "matchScore": effort.match_score,
            "flags": effort.quality_flags or [],
            "approved": effort.approved,
            "rankable": effort.rankable,
        }

    def list_segments(self, db: Session, **filters: Any) -> dict[str, Any]:
        query = db.query(Segment).filter(Segment.is_hidden.is_(False))
        if filters.get("favorite"):
            query = query.filter(Segment.is_favorite.is_(True))
        if filters.get("topography"):
            query = query.filter(Segment.topography == filters["topography"])
        if filters.get("source"):
            query = query.filter(Segment.source_type == filters["source"])
        if filters.get("q"):
            like = f"%{filters['q']}%"
            query = query.filter((Segment.name.ilike(like)) | (Segment.custom_name.ilike(like)))
        if filters.get("min_efforts"):
            query = query.filter(Segment.effort_count >= int(filters["min_efforts"]))
        if filters.get("min_distance") is not None:
            query = query.filter(Segment.distance_m >= float(filters["min_distance"]))
        if filters.get("max_distance") is not None:
            query = query.filter(Segment.distance_m <= float(filters["max_distance"]))
        sort = filters.get("sort") or "recent"
        if sort == "frequent":
            query = query.order_by(Segment.effort_count.desc())
        elif sort == "name":
            query = query.order_by(Segment.name)
        else:
            query = query.order_by(Segment.last_effort_at.desc())
        total = query.count()
        limit = int(filters.get("limit") or 50)
        offset = int(filters.get("offset") or 0)
        rows = query.offset(offset).limit(limit).all()
        favorites = db.query(Segment).filter(Segment.is_favorite.is_(True), Segment.is_hidden.is_(False)).count()
        climbs = db.query(Segment).filter(Segment.topography == "UPHILL", Segment.is_hidden.is_(False)).count()
        flats = db.query(Segment).filter(Segment.topography == "FLAT", Segment.is_hidden.is_(False)).count()
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "summary": {
                "segmentCount": db.query(Segment).filter(Segment.is_hidden.is_(False)).count(),
                "favoriteCount": favorites,
                "climbCount": climbs,
                "flatCount": flats,
                "effortCount": db.query(SegmentEffort).filter(SegmentEffort.rejected.is_(False)).count(),
            },
            "segments": [self._segment_summary(segment) for segment in rows],
        }

    def _segment_summary(self, segment: Segment) -> dict[str, Any]:
        return {
            "segmentId": segment.segment_id,
            "familyId": segment.family_id,
            "name": segment.custom_name or segment.name,
            "autoName": segment.name,
            "customName": segment.custom_name,
            "sourceType": segment.source_type,
            "distanceM": segment.distance_m,
            "averageGrade": segment.average_grade,
            "elevationGainM": segment.elevation_gain_m,
            "topography": segment.topography,
            "direction": segment.direction,
            "activityCount": segment.activity_count,
            "dayCount": segment.day_count,
            "effortCount": segment.effort_count,
            "bestElapsedSeconds": segment.best_elapsed_seconds,
            "medianElapsedSeconds": segment.median_elapsed_seconds,
            "lastElapsedSeconds": segment.last_elapsed_seconds,
            "lastEffortAt": _iso(segment.last_effort_at),
            "favorite": segment.is_favorite,
            "qualityScore": segment.quality_score,
            "quality": _quality_label(segment.quality_score),
            "parentSegmentId": segment.parent_segment_id,
        }

    def segment_detail(self, segment_id: str, db: Session) -> Optional[dict[str, Any]]:
        segment = db.query(Segment).filter_by(segment_id=segment_id).first()
        if segment is None:
            return None
        self.ensure_equal_lengths(segment, db)
        db.refresh(segment)
        geometry = db.query(SegmentGeometry).filter_by(segment_id=segment_id, geometry_version=segment.geometry_version).first()
        payload = self._segment_summary(segment)
        efforts = (
            db.query(SegmentEffort)
            .filter_by(segment_id=segment_id, rejected=False)
            .all()
        )
        approved = [effort for effort in efforts if effort.approved and effort.elapsed_seconds is not None]
        comparable = [effort for effort in efforts if effort.equal_length_seconds is not None]
        heart_rates = [effort.average_hr for effort in approved if effort.average_hr is not None]
        times = [effort.equal_length_seconds for effort in comparable]
        payload.update(
            {
                "lengthClass": segment.length_class,
                "averageElapsedSeconds": float(sum(times) / len(times)) if times else None,
                "averageHr": float(sum(heart_rates) / len(heart_rates)) if heart_rates else None,
                "geometryType": segment.geometry_type,
                "gradeClass": segment.grade_class,
                "elevationLossM": segment.elevation_loss_m,
                "start": [segment.start_lat, segment.start_lon],
                "end": [segment.end_lat, segment.end_lon],
                "geometryVersion": segment.geometry_version,
                "firstEffortAt": _iso(segment.first_effort_at),
                "elevationProfile": geometry.elevation_profile if geometry else [],
                "steepest100m": steepest_window(geometry.points, [item.get("altitudeM") for item in (geometry.elevation_profile or [])], 100)
                if geometry
                else None,
                "statistics": segment_statistics_payload(segment),
                "standardDistancesM": list(STANDARD_DISTANCES_M),
            }
        )
        return payload

    def segment_geometry(self, segment_id: str, db: Session) -> Optional[dict[str, Any]]:
        segment = db.query(Segment).filter_by(segment_id=segment_id).first()
        if segment is None:
            return None
        geometry = db.query(SegmentGeometry).filter_by(segment_id=segment_id, geometry_version=segment.geometry_version).first()
        points = geometry.points if geometry else []
        if len(points) > 300:
            step = max(1, (len(points) - 1) // 299)
            sampled = points[::step]
            if sampled[-1] != points[-1]:
                sampled.append(points[-1])
            points = sampled
        return {
            "segmentId": segment_id,
            "geometryVersion": segment.geometry_version,
            "points": points,
            "start": [segment.start_lat, segment.start_lon],
            "end": [segment.end_lat, segment.end_lon],
        }

    def segment_efforts(self, segment_id: str, db: Session, *, limit: int = 100, offset: int = 0) -> dict[str, Any]:
        segment = db.query(Segment).filter_by(segment_id=segment_id).first()
        if segment is not None:
            self.ensure_equal_lengths(segment, db)
        query = (
            db.query(SegmentEffort)
            .filter_by(segment_id=segment_id, rejected=False)
            .order_by(
                SegmentEffort.equal_length_seconds.is_(None),
                SegmentEffort.equal_length_seconds.asc(),
                SegmentEffort.elapsed_seconds.is_(None),
                SegmentEffort.elapsed_seconds.asc(),
                SegmentEffort.start_timestamp.desc(),
            )
        )
        total = query.count()
        rows = query.offset(offset).limit(limit).all()
        distance_m = None if segment is None else segment.distance_m
        efforts = []
        for row in rows:
            payload = self._effort_payload(row)
            payload["comparisonDistanceM"] = distance_m if row.equal_length_seconds is not None else None
            efforts.append(payload)
        return {"total": total, "efforts": efforts, "comparisonDistanceM": distance_m}

    def patch_segment(self, segment_id: str, db: Session, *, name: Optional[str] = None, favorite: Optional[bool] = None, hidden: Optional[bool] = None) -> Optional[dict]:
        segment = db.query(Segment).filter_by(segment_id=segment_id).first()
        if segment is None:
            return None
        if name is not None:
            segment.custom_name = name
        if favorite is not None:
            segment.is_favorite = favorite
        if hidden is not None:
            segment.is_hidden = hidden
        segment.updated_at = _now()
        db.commit()
        return self.segment_detail(segment_id, db)

    def reject_effort(self, effort_id: str, db: Session, note: Optional[str] = None) -> bool:
        effort = db.query(SegmentEffort).filter_by(effort_id=effort_id).first()
        if effort is None:
            return False
        effort.rejected = True
        effort.approved = False
        effort.rankable = False
        db.add(
            SegmentOverride(
                segment_id=effort.segment_id,
                effort_id=effort_id,
                activity_id=effort.activity_id,
                action="reject_effort",
                note=note,
                created_at=_now(),
            )
        )
        refresh_segment_stats(db, effort.segment_id)
        db.commit()
        return True

    def preview_manual(self, activity_id: str, db: Session, start_m: float, distance_m: Optional[float], end_m: Optional[float]) -> dict:
        activity = db.query(Activity).filter_by(activity_id=str(activity_id)).first()
        if activity is None:
            raise ValueError("Aktiviteten finnes ikke")
        track = self.load_track(activity)
        if not track.usable:
            raise ValueError("Aktiviteten mangler GPS")
        points, altitudes, length = self._slice_by_distance(track, start_m, distance_m, end_m)
        if length < DEFAULT_CONFIG.min_manual_length_m:
            raise ValueError("Segmentet er kortere enn 100 meter")
        classified = classify_segment(points, altitudes, length)
        hits = self._estimate_hits(db, points, length, exclude_activity_id=str(activity_id))
        return {
            "points": points,
            "distanceM": length,
            "elevationProfile": altitudes,
            "classification": classified,
            "estimatedHistoricalHits": hits,
            "approximate": True,
        }

    def _estimate_hits(
        self,
        db: Session,
        points: list[list[float]],
        length: float,
        exclude_activity_id: Optional[str] = None,
    ) -> int:
        hits = 0
        fit_ids = self.storage.existing_fit_ids()
        for activity in db.query(Activity).all():
            if activity.activity_id == exclude_activity_id:
                continue
            if activity.activity_id not in fit_ids or not self._eligible(activity):
                continue
            track = self.load_track(activity)
            if not track.usable:
                continue
            if any(passage.approved for passage in find_passages(track, points, length)):
                hits += 1
        return hits

    def create_manual(
        self,
        db: Session,
        *,
        activity_id: str,
        start_m: float,
        distance_m: Optional[float],
        end_m: Optional[float],
        name: Optional[str],
        favorite: bool,
        search_history: bool,
    ) -> dict:
        preview = self.preview_manual(activity_id, db, start_m, distance_m, end_m)
        source = "STANDARD_DISTANCE" if distance_m in STANDARD_DISTANCES_M else "USER_DEFINED"
        existing = self._matching_stored_segment(db, preview["points"], preview["distanceM"])
        if existing is not None:
            if name:
                existing.custom_name = name
            if favorite:
                existing.is_favorite = True
            existing.is_hidden = False
            existing.updated_at = _now()
            db.commit()
            if search_history:
                self._search_history(db)
            return self.segment_detail(existing.segment_id, db) or {}
        segment = self._store_segment(
            db,
            preview["points"],
            preview["elevationProfile"],
            preview["distanceM"],
            source,
            custom_name=name,
            favorite=favorite,
        )
        db.commit()
        if search_history:
            self._search_history(db)
        return self.segment_detail(segment.segment_id, db) or {}

    def _search_history(self, db: Session) -> None:
        fit_ids = self.storage.existing_fit_ids()
        for activity in db.query(Activity).all():
            if activity.activity_id in fit_ids and self._eligible(activity):
                self.match_activity(activity.activity_id, db, force=True)

    def _matching_stored_segment(self, db: Session, points: list[list[float]], distance_m: float) -> Optional[Segment]:
        from .segment_deduplication_service import _coverage

        for segment in db.query(Segment).all():
            geometry = db.query(SegmentGeometry).filter_by(
                segment_id=segment.segment_id, geometry_version=segment.geometry_version
            ).first()
            if geometry is None or len(geometry.points) < 2 or len(points) < 2:
                continue
            length_ratio = abs(segment.distance_m - distance_m) / max(segment.distance_m, 1.0)
            start_gap = __import__("app.services.routes.geo", fromlist=["haversine_m"]).haversine_m(
                points[0][0], points[0][1], geometry.points[0][0], geometry.points[0][1]
            )
            end_gap = __import__("app.services.routes.geo", fromlist=["haversine_m"]).haversine_m(
                points[-1][0], points[-1][1], geometry.points[-1][0], geometry.points[-1][1]
            )
            mutual = min(
                _coverage(points, geometry.points, DEFAULT_CONFIG.tolerance_m),
                _coverage(geometry.points, points, DEFAULT_CONFIG.tolerance_m),
            )
            if (
                mutual >= DEFAULT_CONFIG.duplicate_overlap
                and length_ratio <= 0.02
                and start_gap <= DEFAULT_CONFIG.tolerance_m
                and end_gap <= DEFAULT_CONFIG.tolerance_m
            ):
                return segment
        return None

    def _slice_by_distance(self, track: SegmentTrack, start_m: float, distance_m: Optional[float], end_m: Optional[float]):
        from ..routes.geo import haversine_m

        target_end = end_m if end_m is not None else start_m + float(distance_m or 0)
        if target_end <= start_m:
            raise ValueError("Slutt må være etter start")
        if len(track.points) < 2:
            raise ValueError("Fant ikke nok GPS-punkter på den valgte strekningen")

        cumulative = [0.0]
        for previous, point in zip(track.points, track.points[1:]):
            cumulative.append(
                cumulative[-1] + haversine_m(previous.lat, previous.lon, point.lat, point.lon)
            )
        if start_m >= cumulative[-1]:
            raise ValueError("Start ligger etter aktivitetens GPS-spor")
        target_end = min(target_end, cumulative[-1])

        def sample_at(distance_m_value: float) -> tuple[list[float], Optional[float]]:
            if distance_m_value <= 0:
                point = track.points[0]
                return [point.lat, point.lon], point.altitude
            for index in range(1, len(track.points)):
                if cumulative[index] + 1e-6 < distance_m_value:
                    continue
                span = cumulative[index] - cumulative[index - 1]
                fraction = 0.0 if span <= 0 else (distance_m_value - cumulative[index - 1]) / span
                start = track.points[index - 1]
                end = track.points[index]
                altitude = None
                if start.altitude is not None and end.altitude is not None:
                    altitude = start.altitude + (end.altitude - start.altitude) * fraction
                elif start.altitude is not None:
                    altitude = start.altitude
                else:
                    altitude = end.altitude
                return [
                    start.lat + (end.lat - start.lat) * fraction,
                    start.lon + (end.lon - start.lon) * fraction,
                ], altitude
            point = track.points[-1]
            return [point.lat, point.lon], point.altitude

        chosen = []
        altitudes = []
        start_point, start_alt = sample_at(start_m)
        chosen.append(start_point)
        altitudes.append(start_alt)
        for index, point in enumerate(track.points):
            if start_m < cumulative[index] < target_end:
                chosen.append([point.lat, point.lon])
                altitudes.append(point.altitude)
        end_point, end_alt = sample_at(target_end)
        if chosen[-1] != end_point:
            chosen.append(end_point)
            altitudes.append(end_alt)
        if len(chosen) < 2:
            raise ValueError("Fant ikke nok GPS-punkter på den valgte strekningen")
        length = 0.0
        for left, right in zip(chosen, chosen[1:]):
            length += haversine_m(left[0], left[1], right[0], right[1])
        return chosen, altitudes, length

    def request_equal_lengths(self, segment_ids: list[str]) -> None:
        global _equal_length_running
        with _equal_length_lock:
            _equal_length_pending.update(segment_ids)
            if _equal_length_running:
                return
            _equal_length_running = True
        thread = threading.Thread(target=self._run_equal_length_job, daemon=True)
        thread.start()

    def _run_equal_length_job(self) -> None:
        global _equal_length_running
        while True:
            with _equal_length_lock:
                segment_ids = list(_equal_length_pending)
                _equal_length_pending.clear()
                if not segment_ids:
                    _equal_length_running = False
                    return
            db = SessionLocal()
            try:
                segments = db.query(Segment).filter(Segment.segment_id.in_(segment_ids)).all()
                self.ensure_equal_lengths_for_segments(segments, db)
            except Exception:
                logger.exception("Kunne ikke beregne nøyaktig segmentlengde")
            finally:
                db.close()

    def ensure_equal_lengths(self, segment: Segment, db: Session) -> None:
        self.ensure_equal_lengths_for_segments([segment], db)

    def ensure_equal_lengths_for_segments(self, segments: list[Segment], db: Session) -> None:
        if not segments:
            return
        segment_by_id = {segment.segment_id: segment for segment in segments}
        pending = (
            db.query(SegmentEffort)
            .filter(
                SegmentEffort.segment_id.in_(list(segment_by_id)),
                SegmentEffort.equal_length_computed.is_(False),
            )
            .all()
        )
        if not pending:
            return
        wanted_geometry = {(segment.segment_id, segment.geometry_version) for segment in segments}
        geometries = {}
        for row in db.query(SegmentGeometry).filter(SegmentGeometry.segment_id.in_(list(segment_by_id))).all():
            if (row.segment_id, row.geometry_version) in wanted_geometry:
                geometries[row.segment_id] = row.points or []
        activity_ids = sorted({effort.activity_id for effort in pending})
        details, _status = self.storage.get_activity_details_map(activity_ids)
        activities = {
            activity.activity_id: activity
            for activity in db.query(Activity).filter(Activity.activity_id.in_(activity_ids)).all()
        }
        tracks = {}
        for activity_id in activity_ids:
            activity = activities.get(activity_id)
            frame = details.get(str(activity_id))
            if activity is None or frame is None:
                tracks[activity_id] = None
                continue
            tracks[activity_id] = load_segment_track(activity_id, frame, activity.distance)
        touched = set()
        for effort in pending:
            segment = segment_by_id[effort.segment_id]
            effort.equal_length_seconds = equal_length_seconds(
                tracks.get(effort.activity_id),
                geometries.get(segment.segment_id, []),
                segment.distance_m,
                effort_epoch(effort.start_timestamp),
                effort_epoch(effort.end_timestamp),
            )
            effort.equal_length_computed = True
            touched.add(segment.segment_id)
        for segment_id in touched:
            refresh_segment_stats(db, segment_id)
        db.commit()

    def compare_efforts(self, effort_ids: list[str], db: Session) -> dict:
        if not effort_ids or len(effort_ids) > 5:
            raise ValueError("Velg mellom én og fem passeringer")
        efforts = db.query(SegmentEffort).filter(SegmentEffort.effort_id.in_(effort_ids)).all()
        if len(efforts) != len(set(effort_ids)):
            raise ValueError("Ukjent passering")
        segment_ids = {effort.segment_id for effort in efforts}
        if len(segment_ids) != 1:
            raise ValueError("Sammenligning krever passeringer av samme segment")
        segment = db.query(Segment).filter_by(segment_id=efforts[0].segment_id).first()
        self.ensure_equal_lengths(segment, db)
        efforts = db.query(SegmentEffort).filter(SegmentEffort.effort_id.in_(effort_ids)).all()
        if any(effort.equal_length_seconds is None for effort in efforts):
            raise ValueError("Sammenligning krever passeringer som dekker nøyaktig segmentlengden")
        geometry = db.query(SegmentGeometry).filter_by(segment_id=segment.segment_id, geometry_version=segment.geometry_version).first()
        reference = geometry.points if geometry else []
        reference_progress = reference_progress_m(reference) if reference else [0.0]
        from ..routes.geo import haversine_m

        series = []
        lat0 = float(reference[0][0]) if reference else 0.0
        lon0 = float(reference[0][1]) if reference else 0.0
        for effort in efforts:
            activity = db.query(Activity).filter_by(activity_id=effort.activity_id).first()
            track = self.load_track(activity) if activity else None
            samples = []
            if track and effort.start_timestamp and effort.equal_length_seconds is not None:
                start_epoch = effort_epoch(effort.start_timestamp)
                measured = 0.0
                previous = None
                projected = 0.0
                for point in track.points:
                    if point.epoch is None or start_epoch is None or point.epoch < start_epoch:
                        continue
                    elapsed = point.epoch - start_epoch
                    if elapsed > effort.equal_length_seconds + 1e-6:
                        break
                    if previous is not None:
                        measured += haversine_m(previous.lat, previous.lon, point.lat, point.lon)
                    nearest_gap = None
                    if reference:
                        projected_now = project_progress_m(
                            point.lat,
                            point.lon,
                            reference,
                            reference_progress,
                            lat0,
                            lon0,
                            projected,
                        )
                        if projected_now is not None:
                            projected = max(projected, projected_now)
                        nearest_gap = min(
                            haversine_m(point.lat, point.lon, ref[0], ref[1])
                            for ref in reference
                        )
                    samples.append(
                        {
                            "t": elapsed,
                            "distanceM": min(projected, segment.distance_m) if reference else measured,
                            "measuredDistanceM": measured,
                            "heartRate": point.heart_rate,
                            "cadence": point.cadence,
                            "power": point.power,
                            "altitude": point.altitude,
                            "speed": point.speed_mps,
                            "projectionUncertain": bool(nearest_gap is not None and nearest_gap > DEFAULT_CONFIG.tolerance_m),
                        }
                    )
                    previous = point
                if samples and samples[-1]["t"] < effort.equal_length_seconds - 1e-6:
                    last = dict(samples[-1])
                    last["t"] = effort.equal_length_seconds
                    last["distanceM"] = segment.distance_m
                    samples.append(last)
                elif samples:
                    samples[-1]["distanceM"] = segment.distance_m
                    samples[-1]["t"] = effort.equal_length_seconds
            effort_payload = self._effort_payload(effort)
            effort_payload["comparisonDistanceM"] = segment.distance_m
            effort_payload["elapsedSeconds"] = effort.equal_length_seconds
            series.append({"effort": effort_payload, "samples": samples})
        return {
            "segmentId": segment.segment_id,
            "name": segment.custom_name or segment.name,
            "distanceM": segment.distance_m,
            "referencePoints": (geometry.points[:300] if geometry else []),
            "series": series,
            "timeScaled": False,
            "equalLength": True,
        }

    def validation(self, db: Session) -> dict:
        segments = db.query(Segment).all()
        efforts = db.query(SegmentEffort).all()
        uncertain = [effort for effort in efforts if not effort.approved]
        return {
            "segmentCount": len(segments),
            "effortCount": len(efforts),
            "uncertainCount": len(uncertain),
            "segments": [
                {
                    "segmentId": segment.segment_id,
                    "name": segment.custom_name or segment.name,
                    "distanceM": segment.distance_m,
                    "effortCount": segment.effort_count,
                    "start": [segment.start_lat, segment.start_lon],
                    "end": [segment.end_lat, segment.end_lon],
                }
                for segment in segments[:100]
            ],
            "uncertain": [self._effort_payload(effort) for effort in uncertain[:100]],
        }
