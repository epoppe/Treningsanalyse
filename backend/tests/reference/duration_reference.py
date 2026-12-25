"""Uavhengig referanse for faste tidsvinduer.

For stykkevis lineær distanse mot tid ligger største tilbakelagte distanse
når vindusstart eller vindusslutt faller på et målepunkt, eller på
aktivitetens første eller siste mulige start. Pauser inngår i elapsed time.
"""

from __future__ import annotations

from typing import Optional

import numpy as np

from .distance_reference import distance_at_time


def best_duration_window(t: np.ndarray, dist: np.ndarray, duration_s: float) -> Optional[dict]:
    if duration_s <= 0 or float(t[-1] - t[0]) + 1e-6 < duration_s:
        return None
    starts = {float(t[0]), float(t[-1] - duration_s)}
    for stamp in t:
        starts.add(float(stamp))
        starts.add(float(stamp) - duration_s)
    best = None
    for start_t in starts:
        end_t = start_t + duration_s
        if start_t + 1e-9 < float(t[0]) or end_t > float(t[-1]) + 1e-9:
            continue
        start_d = distance_at_time(t, dist, start_t)
        end_d = distance_at_time(t, dist, end_t)
        if start_d is None or end_d is None:
            continue
        distance = float(end_d - start_d)
        if best is None or distance > best["distance_m"]:
            best = {
                "start_elapsed_s": start_t,
                "end_elapsed_s": end_t,
                "start_distance_m": float(start_d),
                "end_distance_m": float(end_d),
                "distance_m": distance,
                "elapsed_seconds": duration_s,
            }
    return best
