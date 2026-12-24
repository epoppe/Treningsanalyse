"""Konfigurerbare terskler for historisk formutvikling."""

from __future__ import annotations

from dataclasses import dataclass

MODEL_VERSION = "performance-history-v1"

HR_TARGETS = (120, 130, 140, 145, 150, 155, 160, 165, 170)
SPEED_TARGETS_KMH = (9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0)
PACE_TARGETS = ("5:00", "4:58", "4:45", "4:30", "4:15", "4:00")
STANDARD_DISTANCES_M = (200, 400, 600, 800, 1000, 1500, 3000, 5000, 10000)

DISTANCE_BANDS = (
    (0, 3000, "0–3 km"),
    (3000, 6000, "3–6 km"),
    (6000, 9000, "6–9 km"),
    (9000, 12000, "9–12 km"),
    (12000, 15000, "12–15 km"),
    (15000, 18000, "15–18 km"),
    (18000, 21000, "18–21 km"),
    (21000, None, "Over 21 km"),
)
TIME_BANDS = (
    (0, 900, "0–15 min"),
    (900, 1800, "15–30 min"),
    (1800, 2700, "30–45 min"),
    (2700, 3600, "45–60 min"),
    (3600, 4500, "60–75 min"),
    (4500, 5400, "75–90 min"),
    (5400, None, "Over 90 min"),
)
GRADE_BANDS = (
    (0.01, 0.03, "1–3 %"),
    (0.03, 0.05, "3–5 %"),
    (0.05, 0.08, "5–8 %"),
    (0.08, None, "Over 8 %"),
)


@dataclass(frozen=True)
class PerformanceConfig:
    hr_tolerance_bpm: float = 3.0
    speed_tolerance_kmh: float = 0.2
    min_hr_coverage: float = 0.90
    min_gps_coverage: float = 0.90
    max_pause_share: float = 0.05
    warmup_seconds: float = 600.0
    speed_change_pct: float = 1.5
    hr_change_bpm: float = 2.0
    efficiency_change_pct: float = 2.0
    durability_change_pp: float = 2.0
    temperature_gap_c: float = 5.0
    bootstrap_samples: int = 200
    bootstrap_seed: int = 7
    min_hill_gain_m: float = 10.0
    distance_match_ratio: float = 0.03
    peak_window_days: int = 90
    trend_gap_days: int = 45


DEFAULT_CONFIG = PerformanceConfig()
