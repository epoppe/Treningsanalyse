"""Konfigurerbare terskler for GPS-rutegjenkjenning.

Verdiene er innledende heuristikker, ikke statistisk sikkerhet.
"""

from __future__ import annotations

from dataclasses import dataclass


ALGORITHM_VERSION = "route-match-v2"


@dataclass(frozen=True)
class RouteMatchConfig:
    coarse_resample_m: float = 50.0
    detail_resample_m: float = 15.0
    simplify_tolerance_m: float = 10.0
    min_route_length_m: float = 300.0
    min_gps_points: int = 20
    max_speed_mps: float = 12.0
    jump_min_distance_m: float = 80.0
    gap_seconds: float = 90.0
    near_m: float = 15.0
    normal_tolerance_m: float = 30.0
    extended_tolerance_m: float = 50.0
    max_distance_ratio: float = 0.15
    short_route_m: float = 1500.0
    short_distance_ratio: float = 0.10
    geo_buffer_m: float = 150.0
    short_geo_buffer_m: float = 80.0
    start_tolerance_m: float = 200.0
    end_tolerance_m: float = 200.0
    loop_endpoint_m: float = 120.0
    max_candidates: int = 40
    min_coverage_extended: float = 0.90
    min_coverage_normal: float = 0.78
    min_sequence: float = 0.75
    min_distance_similarity: float = 0.88
    short_min_distance_similarity: float = 0.92
    same_route_score: float = 95.0
    ranking_distance_ratio: float = 0.05
    temperature_band_c: float = 3.0


DEFAULT_CONFIG = RouteMatchConfig()
