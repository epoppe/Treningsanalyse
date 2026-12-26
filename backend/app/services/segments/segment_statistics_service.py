"""Oppdater lagret segmentstatistikk fra godkjente passeringer."""

from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
from sqlalchemy.orm import Session

from ...database.models.activity import Activity
from ...database.models.segment import Segment, SegmentEffort


def refresh_segment_stats(db: Session, segment_id: str) -> None:
    segment = db.query(Segment).filter_by(segment_id=segment_id).first()
    if segment is None:
        return
    efforts = (
        db.query(SegmentEffort)
        .filter(
            SegmentEffort.segment_id == segment_id,
            SegmentEffort.geometry_version == segment.geometry_version,
            SegmentEffort.rejected.is_(False),
        )
        .all()
    )
    comparable = [effort for effort in efforts if effort.equal_length_seconds is not None]
    approved = [effort for effort in efforts if effort.approved and effort.elapsed_seconds is not None]
    rankable = [effort for effort in approved if effort.rankable]
    basis = comparable or rankable or approved
    activity_ids = {effort.activity_id for effort in efforts}
    days = set()
    if activity_ids:
        rows = db.query(Activity.activity_id, Activity.start_time, Activity.local_start_date).filter(
            Activity.activity_id.in_(activity_ids)
        )
        for _activity_id, start_time, local_date in rows:
            if local_date is not None:
                days.add(str(local_date))
            elif start_time is not None:
                days.add(start_time.date().isoformat())
    times = [
        effort.equal_length_seconds if effort.equal_length_seconds is not None else effort.elapsed_seconds
        for effort in basis
        if (effort.equal_length_seconds if effort.equal_length_seconds is not None else effort.elapsed_seconds) is not None
    ]
    segment.effort_count = len(efforts)
    segment.approved_effort_count = len(approved)
    segment.activity_count = len(activity_ids)
    segment.day_count = len(days)
    segment.best_elapsed_seconds = min(times) if times else None
    segment.median_elapsed_seconds = float(np.median(times)) if times else None
    quality_rank = {"HIGH": 1.0, "MEDIUM": 0.66, "LOW": 0.33, "INSUFFICIENT": 0.0}
    ranked = [effort for effort in approved if effort.quality in quality_rank]
    if ranked:
        latest = max(ranked, key=lambda effort: effort.start_timestamp or datetime.min)
        segment.quality_score = quality_rank[latest.quality]
    else:
        segment.quality_score = None
    dated = [effort for effort in efforts if effort.start_timestamp is not None]
    dated.sort(key=lambda effort: effort.start_timestamp or datetime.min)
    if dated:
        segment.first_effort_at = dated[0].start_timestamp
        segment.last_effort_at = dated[-1].start_timestamp
        segment.last_elapsed_seconds = dated[-1].elapsed_seconds
    else:
        segment.first_effort_at = None
        segment.last_effort_at = None
        segment.last_elapsed_seconds = None
    segment.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)


def segment_statistics_payload(segment: Segment) -> dict:
    return {
        "segmentId": segment.segment_id,
        "effortCount": segment.effort_count,
        "approvedEffortCount": segment.approved_effort_count,
        "activityCount": segment.activity_count,
        "dayCount": segment.day_count,
        "bestElapsedSeconds": segment.best_elapsed_seconds,
        "medianElapsedSeconds": segment.median_elapsed_seconds,
        "lastElapsedSeconds": segment.last_elapsed_seconds,
        "firstEffortAt": segment.first_effort_at.isoformat() if segment.first_effort_at else None,
        "lastEffortAt": segment.last_effort_at.isoformat() if segment.last_effort_at else None,
        "timeBasis": "elapsed",
    }
