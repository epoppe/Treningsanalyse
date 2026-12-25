"""Langsom referanse for rekordmatematikk.

Modulen importerer ikke produksjonsfunksjonene den skal kontrollere.
Distanse- og tidssøk bruker tett rutenett. Puls beregnes med samme
analytiske delintegral som spesifikasjonen, men med egen implementasjon.
"""

from __future__ import annotations

from typing import Optional

import numpy as np

HR_VALID_MIN = 40.0
HR_VALID_MAX = 230.0
DEFAULT_MAX_GAP_S = 15.0


def valid_hr(value: float) -> bool:
    return bool(np.isfinite(value) and HR_VALID_MIN <= float(value) <= HR_VALID_MAX)


def partial_linear_integral(h0: float, h1: float, dt: float, u: float) -> float:
    if dt <= 0 or u <= 0:
        return 0.0
    span = min(float(u), float(dt))
    return float(h0) * span + 0.5 * (float(h1) - float(h0)) * span * span / float(dt)


def time_at_distance(t: np.ndarray, dist: np.ndarray, distance_m: float, arrival: str = "first") -> Optional[float]:
    target = float(distance_m)
    if len(dist) == 0 or target < dist[0] - 1e-6 or target > dist[-1] + 1e-6:
        return None
    if arrival == "last":
        idx = int(np.searchsorted(dist, target, side="right") - 1)
        idx = max(0, min(idx, len(dist) - 1))
        if idx >= len(dist) - 1 or dist[idx + 1] <= dist[idx] + 1e-9:
            return float(t[idx])
        span = float(dist[idx + 1] - dist[idx])
        frac = 0.0 if span <= 1e-9 else (target - float(dist[idx])) / span
        return float(t[idx] + frac * (t[idx + 1] - t[idx]))
    idx = int(np.searchsorted(dist, target, side="left"))
    if idx <= 0:
        return float(t[0])
    if idx >= len(dist):
        return float(t[-1])
    if dist[idx] <= dist[idx - 1] + 1e-9:
        return float(t[idx])
    span = float(dist[idx] - dist[idx - 1])
    frac = (target - float(dist[idx - 1])) / span
    return float(t[idx - 1] + frac * (t[idx] - t[idx - 1]))


def distance_at_time(t: np.ndarray, dist: np.ndarray, elapsed_s: float) -> Optional[float]:
    target = float(elapsed_s)
    if len(t) == 0 or target < t[0] - 1e-9 or target > t[-1] + 1e-9:
        return None
    idx = int(np.searchsorted(t, target, side="left"))
    if idx <= 0:
        return float(dist[0])
    if idx >= len(t):
        return float(dist[-1])
    span = float(t[idx] - t[idx - 1])
    if span <= 1e-9:
        return float(dist[idx])
    frac = (target - float(t[idx - 1])) / span
    return float(dist[idx - 1] + frac * (dist[idx] - dist[idx - 1]))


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


def window_hr(
    t: np.ndarray,
    hr: np.ndarray,
    start_t: float,
    end_t: float,
    max_gap_s: float = DEFAULT_MAX_GAP_S,
) -> tuple[Optional[float], float]:
    if end_t <= start_t:
        return None, 0.0
    valid_idx = [i for i in range(len(t)) if valid_hr(float(hr[i]))]
    integral = 0.0
    covered = 0.0
    for left_i, right_i in zip(valid_idx, valid_idx[1:]):
        left = float(t[left_i])
        right = float(t[right_i])
        dt = right - left
        if dt <= 0 or dt > max_gap_s + 1e-12:
            continue
        overlap_start = max(left, start_t)
        overlap_end = min(right, end_t)
        if overlap_end <= overlap_start:
            continue
        integral += partial_linear_integral(float(hr[left_i]), float(hr[right_i]), dt, overlap_end - left)
        integral -= partial_linear_integral(float(hr[left_i]), float(hr[right_i]), dt, overlap_start - left)
        covered += overlap_end - overlap_start
    if covered <= 1e-9:
        return None, 0.0
    return integral / covered, covered / (end_t - start_t)


def best_distance_effort(
    t: np.ndarray,
    dist: np.ndarray,
    target_m: float,
    step_m: float = 0.25,
    start_min_d: Optional[float] = None,
    start_min_t: Optional[float] = None,
) -> Optional[dict]:
    if target_m <= 0 or float(dist[-1] - dist[0]) + 1e-6 < target_m:
        return None
    start = float(dist[0] if start_min_d is None else max(dist[0], start_min_d))
    stop = float(dist[-1] - target_m)
    best = None
    cursor = start
    starts = [start, stop]
    while cursor <= stop + 1e-9:
        starts.append(cursor)
        cursor += step_m
    for distance in dist:
        starts.append(float(distance))
        starts.append(float(distance) - target_m)
    for start_d in starts:
        if start_d + 1e-6 < start or start_d > stop + 1e-6:
            continue
        end_d = start_d + target_m
        start_t = time_at_distance(t, dist, start_d, arrival="last")
        end_time = time_at_distance(t, dist, end_d, arrival="first")
        if start_t is None or end_time is None or end_time < start_t:
            continue
        if start_min_t is not None and start_t + 1e-6 < start_min_t:
            continue
        elapsed = end_time - start_t
        if best is None or elapsed < best["elapsed_seconds"]:
            best = {
                "start_elapsed_s": start_t,
                "end_elapsed_s": end_time,
                "start_distance_m": start_d,
                "end_distance_m": end_d,
                "elapsed_seconds": elapsed,
            }
    return best


def effort_after_distance(t, dist, speed, prior_m: float, target_m: float, step_m: float = 0.25) -> Optional[dict]:
    best = best_distance_effort(t, dist, target_m, step_m=step_m, start_min_d=float(dist[0] + prior_m))
    if best is None:
        return None
    start_t = best["start_elapsed_s"]
    best["minimum_prior_distance_m"] = prior_m
    best["actual_prior_distance_m"] = best["start_distance_m"] - float(dist[0])
    best["actual_prior_elapsed_s"] = start_t - float(t[0])
    best["actual_prior_pause_s"] = pause_seconds(t, dist, speed, float(t[0]), start_t)
    best["prior_distance_m"] = best["actual_prior_distance_m"]
    best["prior_elapsed_s"] = best["actual_prior_elapsed_s"]
    best["prior_pause_seconds"] = best["actual_prior_pause_s"]
    return best
