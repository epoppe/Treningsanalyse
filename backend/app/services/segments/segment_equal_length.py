"""Tid over nøyaktig segmentlengde, målt langs referanselinjen."""

from __future__ import annotations

import math
from datetime import timezone
from typing import Optional

import numpy as np

from ..routes.geo import haversine_m, project_xy
from .config import DEFAULT_CONFIG
from .segment_track import SegmentTrack


def reference_progress_m(geometry: list[list[float]]) -> list[float]:
    progress = [0.0]
    for left, right in zip(geometry, geometry[1:]):
        progress.append(progress[-1] + haversine_m(left[0], left[1], right[0], right[1]))
    return progress


def project_progress_m(
    lat: float,
    lon: float,
    geometry: list[list[float]],
    progress: list[float],
    lat0: float,
    lon0: float,
    previous_progress: float = 0.0,
) -> Optional[float]:
    """Projiser ett punkt fremover langs referansen, slik at en rund løype ikke hopper til mål."""
    if len(geometry) < 2 or len(progress) != len(geometry):
        return None
    point = project_xy(np.asarray([[lat, lon]], dtype=float), lat0, lon0)[0]
    line = project_xy(np.asarray(geometry, dtype=float), lat0, lon0)
    best = None
    fallback = None
    back_limit = previous_progress - DEFAULT_CONFIG.tolerance_m
    forward_limit = previous_progress + max(250.0, DEFAULT_CONFIG.extended_tolerance_m * 4)
    for index in range(len(line) - 1):
        if progress[index + 1] < back_limit or progress[index] > forward_limit:
            continue
        start = line[index]
        vector = line[index + 1] - start
        denom = float(np.dot(vector, vector))
        fraction = 0.0 if denom <= 1e-9 else float(np.clip(np.dot(point - start, vector) / denom, 0.0, 1.0))
        projected = start + fraction * vector
        distance = float(np.linalg.norm(point - projected))
        candidate = progress[index] + fraction * (progress[index + 1] - progress[index])
        if candidate + 1e-6 < back_limit or candidate > forward_limit + 1e-6:
            continue
        if fallback is None or distance < fallback[0]:
            fallback = (distance, candidate)
        if distance <= DEFAULT_CONFIG.extended_tolerance_m and (best is None or distance < best[0]):
            best = (distance, candidate)
    chosen = best[1] if best is not None else (None if fallback is None else fallback[1])
    if chosen is None:
        return None
    return max(previous_progress, chosen)


def equal_length_seconds(
    track: Optional[SegmentTrack],
    geometry: list[list[float]],
    segment_length_m: float,
    start_epoch: Optional[float],
    end_epoch: Optional[float],
) -> Optional[float]:
    """Returner tiden fra start til løperen har dekket nøyaktig segmentlengden."""
    if (
        track is None
        or not track.usable
        or len(geometry) < 2
        or segment_length_m <= 0
        or start_epoch is None
    ):
        return None
    progress = reference_progress_m(geometry)
    if not progress or progress[-1] <= 0:
        return None
    target = min(segment_length_m, progress[-1])
    window = []
    for point in track.points:
        if point.epoch is None or point.epoch + 1e-6 < start_epoch:
            continue
        if end_epoch is not None and point.epoch > end_epoch + 5:
            break
        window.append(point)
    if len(window) < 2:
        return None
    lat0 = float(geometry[0][0])
    lon0 = float(geometry[0][1])
    start_limit = max(DEFAULT_CONFIG.extended_tolerance_m, DEFAULT_CONFIG.corridor_m)
    previous_epoch = None
    previous_progress = 0.0
    reached_start = False
    for point in window:
        value = project_progress_m(
            point.lat,
            point.lon,
            geometry,
            progress,
            lat0,
            lon0,
            previous_progress,
        )
        if value is None or point.epoch is None:
            continue
        if not reached_start and value > start_limit:
            return None
        current_progress = value if not reached_start else max(previous_progress, value)
        reached_start = True
        if previous_epoch is not None and previous_progress < target <= current_progress and current_progress > previous_progress:
            fraction = (target - previous_progress) / (current_progress - previous_progress)
            epoch = previous_epoch + (point.epoch - previous_epoch) * fraction
            elapsed = epoch - start_epoch
            return elapsed if elapsed > 0 else None
        if current_progress + 1e-6 >= target and point.epoch >= start_epoch:
            elapsed = point.epoch - start_epoch
            return elapsed if elapsed > 0 else None
        previous_epoch = point.epoch
        previous_progress = current_progress
    return None


def effort_epoch(value) -> Optional[float]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc).timestamp()
    return value.timestamp()
