"""Uavhengig referanse for prestasjon etter tidligere belastning.

Minimumsgrensen er bare en nedre skranke. Faktisk tidligere belastning måles
fra seriens start til det valgte vinduets start. Platåer og interpolerte
avgrensninger håndteres av distansereferansen.
"""

from __future__ import annotations

from typing import Optional

import numpy as np

from .distance_reference import best_distance_window, distance_at_time


def pause_seconds(t: np.ndarray, dist: np.ndarray, speed: np.ndarray, start_t: float, end_t: float) -> float:
    pause = 0.0
    for i in range(1, len(t)):
        left = float(t[i - 1])
        right = float(t[i])
        overlap_start = max(left, start_t)
        overlap_end = min(right, end_t)
        if overlap_end <= overlap_start:
            continue
        spd = float(speed[i - 1]) if np.isfinite(speed[i - 1]) else 0.0
        paused = spd < 0.5 or (float(dist[i]) - float(dist[i - 1])) <= 0.2
        if paused:
            pause += overlap_end - overlap_start
    return pause


def effort_after_distance(t, dist, speed, prior_m: float, target_m: float) -> Optional[dict]:
    best = best_distance_window(t, dist, target_m, minimum_start_m=float(dist[0] + prior_m))
    if best is None:
        return None
    return _with_prior(t, dist, speed, best, prior_m, None)


def effort_after_duration(t, dist, speed, prior_s: float, target_m: float) -> Optional[dict]:
    prior_end = float(t[0] + prior_s)
    prior_dist = distance_at_time(t, dist, prior_end)
    if prior_dist is None:
        return None
    best = best_distance_window(
        t,
        dist,
        target_m,
        minimum_start_m=float(prior_dist),
        minimum_start_t=prior_end,
    )
    if best is None:
        return None
    return _with_prior(t, dist, speed, best, float(prior_dist) - float(dist[0]), prior_s)


def _with_prior(t, dist, speed, best: dict, minimum_distance: Optional[float], minimum_duration: Optional[float]) -> dict:
    start_t = float(best["start_elapsed_s"])
    start_d = float(best["start_distance_m"])
    actual_pause = pause_seconds(t, dist, speed, float(t[0]), start_t)
    actual_elapsed = start_t - float(t[0])
    best = dict(best)
    best["minimum_prior_distance_m"] = minimum_distance
    best["minimum_prior_duration_s"] = minimum_duration
    best["actual_prior_distance_m"] = start_d - float(dist[0])
    best["actual_prior_elapsed_s"] = actual_elapsed
    best["actual_prior_pause_s"] = actual_pause
    best["actual_prior_moving_s"] = max(0.0, actual_elapsed - actual_pause)
    return best
