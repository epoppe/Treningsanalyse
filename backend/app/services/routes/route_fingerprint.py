"""Bygger og leser lagrede rutefingeravtrykk."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import numpy as np

from ...database.models.activity import ActivityRouteFingerprint
from .config import ALGORITHM_VERSION
from .route_preprocessing import PreparedTrack


def fingerprint_values(track: PreparedTrack, sport_type: Optional[str]) -> dict:
    coarse = [
        [[round(float(lat), 6), round(float(lon), 6)] for lat, lon in segment]
        for segment in track.coarse_segments
    ]
    flat = [point for segment in coarse for point in segment]
    return {
        "sport_type": sport_type,
        "point_count": track.raw_point_count,
        "gps_point_count": track.valid_point_count,
        "sampled_point_count": len(flat),
        "route_distance_m": track.recorded_distance_m or track.match_distance_m,
        "observed_distance_m": track.observed_distance_m,
        "match_distance_m": track.match_distance_m,
        "start_latitude": None if track.start is None else track.start[0],
        "start_longitude": None if track.start is None else track.start[1],
        "end_latitude": None if track.end is None else track.end[0],
        "end_longitude": None if track.end is None else track.end[1],
        "centroid_latitude": None if track.centroid is None else track.centroid[0],
        "centroid_longitude": None if track.centroid is None else track.centroid[1],
        "bbox_min_latitude": None if track.bbox is None else track.bbox[0],
        "bbox_min_longitude": None if track.bbox is None else track.bbox[1],
        "bbox_max_latitude": None if track.bbox is None else track.bbox[2],
        "bbox_max_longitude": None if track.bbox is None else track.bbox[3],
        "quality_score": track.quality_score,
        "gps_coverage": track.gps_coverage,
        "is_loop": track.is_loop,
        "route_shape": track.shape,
        "sampled_points": flat,
        "coarse_segments": coarse,
        "simplified_geometry": track.simplified_points,
        "source_data_hash": track.source_hash,
        "route_hash": track.source_hash[:40],
        "quality_flags": track.quality_flags,
        "calculated_at": datetime.now(timezone.utc),
        "method_version": ALGORITHM_VERSION,
    }


def track_from_fingerprint(row: ActivityRouteFingerprint, recorded_distance_m: Optional[float] = None) -> PreparedTrack:
    segments = [np.asarray(segment, dtype=float) for segment in (row.coarse_segments or []) if segment]
    if not segments and row.sampled_points:
        segments = [np.asarray(row.sampled_points, dtype=float)]
    start = None if row.start_latitude is None else (row.start_latitude, row.start_longitude)
    end = None if row.end_latitude is None else (row.end_latitude, row.end_longitude)
    centroid = None if row.centroid_latitude is None else (row.centroid_latitude, row.centroid_longitude)
    bbox = None
    if row.bbox_min_latitude is not None:
        bbox = (row.bbox_min_latitude, row.bbox_min_longitude, row.bbox_max_latitude, row.bbox_max_longitude)
    match_distance = row.match_distance_m or row.route_distance_m or 0.0
    usable = bool(segments) and (row.gps_point_count or 0) >= 20 and match_distance >= 300
    return PreparedTrack(
        activity_id=row.activity_id,
        raw_point_count=row.point_count or 0,
        valid_point_count=row.gps_point_count or 0,
        segments=segments,
        observed_distance_m=row.observed_distance_m or match_distance,
        match_distance_m=match_distance,
        recorded_distance_m=recorded_distance_m if recorded_distance_m is not None else row.route_distance_m,
        gps_distance_ratio=None,
        gps_coverage=row.gps_coverage,
        start=start,
        end=end,
        centroid=centroid,
        bbox=bbox,
        is_loop=bool(row.is_loop),
        shape=row.route_shape or "unknown",
        lap_count=None,
        quality_score=row.quality_score or 0.0,
        quality_flags=list(row.quality_flags or []),
        coarse_segments=segments,
        detail_segments=segments,
        simplified_points=list(row.simplified_geometry or []),
        source_hash=row.source_data_hash or "",
        usable=usable,
        reason=None if usable else "insufficient_gps",
        elevation_profile=[],
    )
