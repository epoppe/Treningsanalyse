"""Uavhengig referanse for distansevinduer.

Modellen er stykkevis lineær mellom registrerte punkter. Når distansen står
stille, er starttidspunktet siste tid på startdistansen og sluttidspunktet
første tid på sluttdistansen. Kandidater er registrerte startdistanser,
startdistanser der slutten treffer et knekkpunkt, og domenets første og siste
gyldige start. Referansen importerer ikke produksjonsalgoritmen.
"""

from __future__ import annotations

from typing import Optional

import numpy as np


def time_at_distance(t: np.ndarray, dist: np.ndarray, distance_m: float, arrival: str = "first") -> Optional[float]:
    target = float(distance_m)
    if len(dist) == 0 or target < float(dist[0]) - 1e-6 or target > float(dist[-1]) + 1e-6:
        return None
    if arrival == "last":
        idx = int(np.searchsorted(dist, target, side="right") - 1)
        idx = max(0, min(idx, len(dist) - 1))
        if idx >= len(dist) - 1 or float(dist[idx + 1]) <= float(dist[idx]) + 1e-9:
            return float(t[idx])
        span = float(dist[idx + 1] - dist[idx])
        frac = 0.0 if span <= 1e-9 else (target - float(dist[idx])) / span
        return float(t[idx] + frac * (t[idx + 1] - t[idx]))
    idx = int(np.searchsorted(dist, target, side="left"))
    if idx <= 0:
        return float(t[0])
    if idx >= len(dist):
        return float(t[-1])
    if float(dist[idx]) <= float(dist[idx - 1]) + 1e-9:
        return float(t[idx])
    span = float(dist[idx] - dist[idx - 1])
    frac = (target - float(dist[idx - 1])) / span
    return float(t[idx - 1] + frac * (t[idx] - t[idx - 1]))


def distance_at_time(t: np.ndarray, dist: np.ndarray, elapsed_s: float) -> Optional[float]:
    target = float(elapsed_s)
    if len(t) == 0 or target < float(t[0]) - 1e-9 or target > float(t[-1]) + 1e-9:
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


def reference_best_600(t: np.ndarray, d: np.ndarray, minimum_start: float) -> Optional[float]:
    """Historisk referanse for strengt stigende distanse uten pauser."""
    starts = np.r_[minimum_start, d, d - 600.0]
    starts = starts[(starts >= minimum_start) & (starts <= d[-1] - 600.0)]
    if len(starts) == 0:
        return None
    durations = np.interp(starts + 600.0, d, t) - np.interp(starts, d, t)
    return float(np.min(durations))


def best_distance_window(
    t: np.ndarray,
    dist: np.ndarray,
    target_m: float,
    *,
    minimum_start_m: Optional[float] = None,
    minimum_start_t: Optional[float] = None,
) -> Optional[dict]:
    """Raskeste vindu på target_m. Platåer bruker siste start og første slutt."""
    if target_m <= 0 or float(dist[-1] - dist[0]) + 1e-6 < target_m:
        return None
    start_floor = float(dist[0] if minimum_start_m is None else max(float(dist[0]), minimum_start_m))
    last_start = float(dist[-1] - target_m)
    starts = {float(dist[0]), start_floor, last_start}
    for distance in dist:
        starts.add(float(distance))
        starts.add(float(distance) - target_m)
    if minimum_start_t is not None:
        boundary = distance_at_time(t, dist, minimum_start_t)
        if boundary is not None:
            starts.add(float(boundary))
    best = None

    def consider(start_d: float, start_t: float, end_t: float) -> None:
        nonlocal best
        if end_t < start_t:
            return
        if minimum_start_t is not None and start_t + 1e-6 < minimum_start_t:
            return
        elapsed = end_t - start_t
        if best is None or elapsed < best["elapsed_seconds"]:
            best = {
                "start_elapsed_s": start_t,
                "end_elapsed_s": end_t,
                "start_distance_m": start_d,
                "end_distance_m": start_d + target_m,
                "elapsed_seconds": elapsed,
            }

    for start_d in starts:
        if start_d + 1e-6 < start_floor or start_d > last_start + 1e-6:
            continue
        start_t = time_at_distance(t, dist, start_d, arrival="last")
        end_t = time_at_distance(t, dist, start_d + target_m, arrival="first")
        if start_t is None or end_t is None:
            continue
        consider(start_d, start_t, end_t)

    if minimum_start_t is not None:
        start_d = distance_at_time(t, dist, minimum_start_t)
        if start_d is not None and float(start_d) + 1e-6 >= start_floor and float(start_d) <= last_start + 1e-6:
            end_t = time_at_distance(t, dist, float(start_d) + target_m, arrival="first")
            if end_t is not None:
                consider(float(start_d), float(minimum_start_t), end_t)
    return best
