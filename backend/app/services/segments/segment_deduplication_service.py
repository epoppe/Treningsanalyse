"""Slå sammen nesten identiske segmenter og behold meningsfulle undersegmenter."""

from __future__ import annotations

import numpy as np

from ..routes.geo import distances_to_segments, haversine_m
from .config import DEFAULT_CONFIG, SegmentConfig
from .segment_discovery_service import DiscoveredSegment


def _coverage(first: list[list[float]], second: list[list[float]], tolerance_m: float) -> float:
    if len(first) < 2 or len(second) < 2:
        return 0.0
    points = np.asarray(first, dtype=float)
    line = np.asarray(second, dtype=float)
    lat0 = float(np.mean(line[:, 0]))
    lon0 = float(np.mean(line[:, 1]))
    distances = distances_to_segments(points, [line], lat0, lon0)
    return float(np.mean(distances <= tolerance_m))


def _priority(segment: DiscoveredSegment) -> tuple:
    kind_rank = 0 if segment.kind == "user" else 1 if segment.kind == "climb" else 2
    return (kind_rank, -len(segment.day_keys), -segment.distance_m)


def deduplicate(segments: list[DiscoveredSegment], config: SegmentConfig = DEFAULT_CONFIG) -> tuple[list[DiscoveredSegment], int]:
    ordered = sorted(segments, key=_priority)
    kept: list[DiscoveredSegment] = []
    removed = 0
    for candidate in ordered:
        duplicate_of = None
        for existing in kept:
            if candidate.direction != existing.direction:
                continue
            length_ratio = abs(candidate.distance_m - existing.distance_m) / max(existing.distance_m, 1.0)
            start_gap = haversine_m(
                candidate.points[0][0], candidate.points[0][1], existing.points[0][0], existing.points[0][1]
            )
            end_gap = haversine_m(
                candidate.points[-1][0], candidate.points[-1][1], existing.points[-1][0], existing.points[-1][1]
            )
            mutual = min(
                _coverage(candidate.points, existing.points, config.tolerance_m),
                _coverage(existing.points, candidate.points, config.tolerance_m),
            )
            if (
                mutual >= config.duplicate_overlap
                and length_ratio <= config.duplicate_length_ratio
                and start_gap <= config.duplicate_endpoint_m
                and end_gap <= config.duplicate_endpoint_m
            ):
                duplicate_of = existing
                break
        if duplicate_of is None:
            kept.append(candidate)
        else:
            removed += 1
    return kept, removed


def parent_child_pairs(segments: list[DiscoveredSegment], config: SegmentConfig = DEFAULT_CONFIG) -> list[tuple[int, int]]:
    pairs = []
    for child_index, child in enumerate(segments):
        for parent_index, parent in enumerate(segments):
            if child_index == parent_index or child.direction != parent.direction:
                continue
            if parent.distance_m < child.distance_m * (1.0 + config.child_min_extra_ratio):
                continue
            covered = _coverage(child.points, parent.points, config.extended_tolerance_m)
            if covered >= 0.9:
                pairs.append((parent_index, child_index))
    return pairs
