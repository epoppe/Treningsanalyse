"""Deterministisk forbehandling av GPS-spor. Originale punkter endres ikke."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

import numpy as np
import pandas as pd

from .config import DEFAULT_CONFIG, RouteMatchConfig
from .geo import haversine_m, haversine_pairs_m, path_length_m, project_xy


@dataclass
class PreparedTrack:
    activity_id: str
    raw_point_count: int
    valid_point_count: int
    segments: list[np.ndarray]
    observed_distance_m: float
    match_distance_m: float
    recorded_distance_m: Optional[float]
    gps_distance_ratio: Optional[float]
    gps_coverage: Optional[float]
    start: Optional[tuple[float, float]]
    end: Optional[tuple[float, float]]
    centroid: Optional[tuple[float, float]]
    bbox: Optional[tuple[float, float, float, float]]
    is_loop: bool
    shape: str
    lap_count: Optional[int]
    quality_score: float
    quality_flags: list[str] = field(default_factory=list)
    coarse_segments: list[np.ndarray] = field(default_factory=list)
    detail_segments: list[np.ndarray] = field(default_factory=list)
    simplified_points: list[list[float]] = field(default_factory=list)
    source_hash: str = ""
    usable: bool = False
    reason: Optional[str] = None
    elevation_profile: list[Optional[float]] = field(default_factory=list)


def _as_datetime(value: Any) -> Optional[datetime]:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, datetime):
        return value
    try:
        parsed = pd.to_datetime(value, utc=True)
    except (TypeError, ValueError):
        return None
    if pd.isna(parsed):
        return None
    return parsed.to_pydatetime()


def _valid_coord(lat: Any, lon: Any) -> bool:
    try:
        lat_f = float(lat)
        lon_f = float(lon)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(lat_f) or not math.isfinite(lon_f):
        return False
    if lat_f == 0.0 and lon_f == 0.0:
        return False
    return -90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0


def _resample_segment(points: np.ndarray, step_m: float) -> np.ndarray:
    if len(points) == 0:
        return points
    if len(points) == 1:
        return points.copy()
    step = haversine_pairs_m(points[:-1], points[1:])
    cumulative = np.concatenate(([0.0], np.cumsum(step)))
    total = float(cumulative[-1])
    if total <= 0:
        return points[:1].copy()
    targets = np.arange(0.0, total, step_m)
    if len(targets) == 0 or targets[-1] < total:
        targets = np.append(targets, total)
    lat = np.interp(targets, cumulative, points[:, 0])
    lon = np.interp(targets, cumulative, points[:, 1])
    return np.column_stack((lat, lon))


def _douglas_peucker(points: np.ndarray, tolerance_m: float) -> np.ndarray:
    if len(points) <= 2:
        return points
    lat0 = float(np.mean(points[:, 0]))
    lon0 = float(np.mean(points[:, 1]))
    xy = project_xy(points, lat0, lon0)

    def _simplify(start: int, end: int, keep: set[int]) -> None:
        if end <= start + 1:
            return
        segment = xy[end] - xy[start]
        denom = float(np.dot(segment, segment))
        max_dist = -1.0
        max_idx = start
        for idx in range(start + 1, end):
            if denom <= 1e-9:
                dist = float(np.linalg.norm(xy[idx] - xy[start]))
            else:
                t = float(np.clip(np.dot(xy[idx] - xy[start], segment) / denom, 0.0, 1.0))
                proj = xy[start] + t * segment
                dist = float(np.linalg.norm(xy[idx] - proj))
            if dist > max_dist:
                max_dist = dist
                max_idx = idx
        if max_dist > tolerance_m:
            keep.add(max_idx)
            _simplify(start, max_idx, keep)
            _simplify(max_idx, end, keep)

    kept = {0, len(points) - 1}
    _simplify(0, len(points) - 1, kept)
    return points[sorted(kept)]


def _shape(segments: list[np.ndarray], observed_m: float, is_loop: bool, config: RouteMatchConfig) -> tuple[str, Optional[int]]:
    if not segments:
        return "unknown", None
    points = np.vstack(segments)
    if is_loop:
        half = max(1, len(points) // 2)
        # Flere runder: start og et punkt midtveis ligger nær start, og lengden er stor.
        if observed_m >= 1500 and len(points) >= 40:
            start = points[0]
            near_start = [
                idx
                for idx, point in enumerate(points[half // 2 :], start=half // 2)
                if haversine_m(start[0], start[1], float(point[0]), float(point[1])) <= config.loop_endpoint_m
            ]
            if near_start and near_start[0] < len(points) * 0.7:
                return "loop", 2
        return "loop", 1
    if len(points) >= 20:
        mid = len(points) // 2
        outbound = points[: mid + 1]
        inbound = points[mid:][::-1]
        count = min(len(outbound), len(inbound))
        if count >= 8:
            distances = haversine_pairs_m(outbound[:count], inbound[:count])
            if float(np.median(distances)) <= config.extended_tolerance_m:
                return "out_and_back", None
    return "point_to_point", None


def prepare_track(
    activity_id: str,
    records: pd.DataFrame | list[dict[str, Any]] | None,
    recorded_distance_m: Optional[float],
    config: RouteMatchConfig = DEFAULT_CONFIG,
) -> PreparedTrack:
    empty = PreparedTrack(
        activity_id=str(activity_id),
        raw_point_count=0,
        valid_point_count=0,
        segments=[],
        observed_distance_m=0.0,
        match_distance_m=0.0,
        recorded_distance_m=recorded_distance_m,
        gps_distance_ratio=None,
        gps_coverage=None,
        start=None,
        end=None,
        centroid=None,
        bbox=None,
        is_loop=False,
        shape="unknown",
        lap_count=None,
        quality_score=0.0,
        reason="missing_gps",
    )
    if records is None:
        return empty
    frame = records if isinstance(records, pd.DataFrame) else pd.DataFrame(records)
    if frame.empty or not {"latitude", "longitude"}.issubset(frame.columns):
        empty.raw_point_count = int(len(frame))
        return empty

    empty.raw_point_count = int(len(frame))
    rows: list[tuple[Optional[datetime], float, float, Optional[float]]] = []
    for record in frame.itertuples(index=False):
        lat = getattr(record, "latitude", None)
        lon = getattr(record, "longitude", None)
        if not _valid_coord(lat, lon):
            continue
        altitude = getattr(record, "altitude", None) if hasattr(record, "altitude") else None
        try:
            altitude_f = float(altitude) if altitude is not None and math.isfinite(float(altitude)) else None
        except (TypeError, ValueError):
            altitude_f = None
        rows.append((_as_datetime(getattr(record, "timestamp", None)), float(lat), float(lon), altitude_f))

    rows.sort(key=lambda item: (item[0] is None, item[0] or datetime.min))
    deduped: list[tuple[Optional[datetime], float, float, Optional[float]]] = []
    seen_timestamps: set[datetime] = set()
    for row in rows:
        stamp = row[0]
        if stamp is not None and stamp in seen_timestamps:
            continue
        if stamp is not None:
            seen_timestamps.add(stamp)
        if deduped and deduped[-1][1] == row[1] and deduped[-1][2] == row[2] and deduped[-1][0] == row[0]:
            continue
        deduped.append(row)

    segments: list[list[tuple[float, float]]] = []
    altitudes: list[Optional[float]] = []
    current: list[tuple[float, float]] = []
    jumps = 0
    gaps = 0
    previous: Optional[tuple[Optional[datetime], float, float, Optional[float]]] = None
    hash_parts: list[str] = []

    for row in deduped:
        stamp, lat, lon, altitude = row
        hash_parts.append(f"{stamp.isoformat() if stamp else ''}:{lat:.5f}:{lon:.5f}")
        if previous is None:
            current = [(lat, lon)]
            altitudes.append(altitude)
            previous = row
            continue
        prev_stamp, prev_lat, prev_lon, _prev_alt = previous
        distance = haversine_m(prev_lat, prev_lon, lat, lon)
        dt = None
        if stamp is not None and prev_stamp is not None:
            dt = (stamp - prev_stamp).total_seconds()
        broken = False
        if dt is not None and dt > config.gap_seconds:
            gaps += 1
            broken = True
        elif distance >= 300 or (
            dt is not None
            and 0 < dt <= 8
            and distance >= config.jump_min_distance_m
            and distance / dt > config.max_speed_mps
        ):
            jumps += 1
            broken = True
        if broken:
            if current:
                segments.append(current)
            current = [(lat, lon)]
        else:
            current.append((lat, lon))
        altitudes.append(altitude)
        previous = row
    if current:
        segments.append(current)

    arrays = [np.asarray(segment, dtype=float) for segment in segments if len(segment) >= 1]
    arrays = [segment for segment in arrays if len(segment) >= 2] or arrays
    valid_count = sum(len(segment) for segment in arrays)
    observed = sum(path_length_m(segment) for segment in arrays)
    flags: list[str] = []
    if jumps:
        flags.append("gps_jump")
    if gaps:
        flags.append("gps_gap")
    coverage = None
    ratio = None
    if recorded_distance_m and recorded_distance_m > 0:
        ratio = observed / recorded_distance_m
        coverage = max(0.0, min(1.0, ratio))
        if coverage < 0.8:
            flags.append("partial_gps")
    if valid_count < config.min_gps_points:
        flags.append("few_points")
    if observed < config.min_route_length_m:
        flags.append("short_track")

    usable = valid_count >= config.min_gps_points and observed >= config.min_route_length_m
    reason = None if usable else ("missing_gps" if valid_count == 0 else "insufficient_gps")

    start = end = centroid = bbox = None
    is_loop = False
    shape = "unknown"
    lap_count = None
    if arrays:
        points = np.vstack(arrays)
        start = (float(points[0][0]), float(points[0][1]))
        end = (float(points[-1][0]), float(points[-1][1]))
        centroid = (float(np.mean(points[:, 0])), float(np.mean(points[:, 1])))
        bbox = (
            float(np.min(points[:, 0])),
            float(np.min(points[:, 1])),
            float(np.max(points[:, 0])),
            float(np.max(points[:, 1])),
        )
        is_loop = haversine_m(start[0], start[1], end[0], end[1]) <= max(config.loop_endpoint_m, observed * 0.03)
        shape, lap_count = _shape(arrays, observed, is_loop, config)

    coverage_score = coverage if coverage is not None else (1.0 if valid_count else 0.0)
    quality = coverage_score
    quality *= max(0.0, 1.0 - 0.08 * jumps)
    quality *= max(0.0, 1.0 - 0.08 * gaps)
    if valid_count < config.min_gps_points:
        quality *= 0.4
    quality = float(max(0.0, min(1.0, quality)))

    coarse = [_resample_segment(segment, config.coarse_resample_m) for segment in arrays if len(segment) >= 2]
    detail = [_resample_segment(segment, config.detail_resample_m) for segment in arrays if len(segment) >= 2]
    match_distance = sum(path_length_m(segment) for segment in coarse) or observed
    simplified: list[list[float]] = []
    for segment in arrays:
        simplified_segment = _douglas_peucker(segment, config.simplify_tolerance_m)
        simplified.extend([[round(float(lat), 6), round(float(lon), 6)] for lat, lon in simplified_segment])

    elevation: list[Optional[float]] = []
    if coarse and any(value is not None for value in altitudes):
        # Høyde følger ikke resamplingen punkt for punkt; lagre observert profil separat ved behov.
        elevation = altitudes

    source_hash = hashlib.sha256("|".join(hash_parts).encode("utf-8")).hexdigest()
    return PreparedTrack(
        activity_id=str(activity_id),
        raw_point_count=int(len(frame)),
        valid_point_count=valid_count,
        segments=arrays,
        observed_distance_m=float(observed),
        match_distance_m=float(match_distance),
        recorded_distance_m=recorded_distance_m,
        gps_distance_ratio=ratio,
        gps_coverage=coverage,
        start=start,
        end=end,
        centroid=centroid,
        bbox=bbox,
        is_loop=is_loop,
        shape=shape,
        lap_count=lap_count,
        quality_score=quality,
        quality_flags=flags,
        coarse_segments=coarse,
        detail_segments=detail,
        simplified_points=simplified[:400],
        source_hash=source_hash,
        usable=usable,
        reason=reason,
        elevation_profile=elevation[:500],
    )


def flatten_segments(segments: list[np.ndarray]) -> np.ndarray:
    if not segments:
        return np.zeros((0, 2), dtype=float)
    return np.vstack(segments)
