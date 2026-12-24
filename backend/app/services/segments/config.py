"""Sentrale terskler for segmentoppdagelse og passeringer."""

from __future__ import annotations

from dataclasses import dataclass

ALGORITHM_VERSION = "segment-v1"

STANDARD_DISTANCES_M = (200, 400, 600, 800, 1000, 1500, 2000, 3000, 5000, 10000)


@dataclass(frozen=True)
class SegmentConfig:
    min_auto_length_m: float = 300.0
    min_climb_length_m: float = 200.0
    min_manual_length_m: float = 100.0
    min_activities: int = 3
    min_activity_days: int = 3
    tolerance_m: float = 25.0
    extended_tolerance_m: float = 40.0
    min_coverage: float = 0.95
    show_coverage: float = 0.90
    min_sequence: float = 0.90
    max_distance_ratio: float = 0.05
    show_distance_ratio: float = 0.10
    detail_resample_m: float = 10.0
    discovery_step_m: float = 30.0
    cell_m: float = 40.0
    max_gap_seconds: float = 90.0
    short_segment_m: float = 300.0
    short_max_spacing_m: float = 20.0
    corridor_m: float = 40.0
    approach_m: float = 8.0
    leave_m: float = 25.0
    detour_fail_m: float = 80.0
    climb_min_grade: float = 0.03
    climb_min_gain_m: float = 10.0
    climb_flat_gap_m: float = 40.0
    elevation_smooth_m: float = 50.0
    duplicate_overlap: float = 0.95
    duplicate_length_ratio: float = 0.05
    duplicate_endpoint_m: float = 40.0
    child_min_extra_ratio: float = 0.15
    moving_speed_mps: float = 0.5
    pause_seconds: float = 8.0


DEFAULT_CONFIG = SegmentConfig()
