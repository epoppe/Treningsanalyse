"""Uavhengig pulsintegrasjon.

Mellom to gyldige ankerpunkter interpoleres pulsen lineært, også når
mellomliggende målinger mangler. Et hull dekkes bare når avstanden mellom
ankrene er innenfor maksgrensen. Delintegralet over u sekunder fra venstre
anker er h0*u + 0.5*(h1-h0)*u^2/dt.

Referansen importerer ikke produksjonsalgoritmen.
"""

from __future__ import annotations

from typing import Optional

import numpy as np

HR_VALID_MIN = 40.0
HR_VALID_MAX = 230.0


def valid_hr(value: float) -> bool:
    return bool(np.isfinite(value) and HR_VALID_MIN <= float(value) <= HR_VALID_MAX)


def partial_linear_integral(h0: float, h1: float, dt: float, u: float) -> float:
    if dt <= 0 or u <= 0:
        return 0.0
    span = min(float(u), float(dt))
    return float(h0) * span + 0.5 * (float(h1) - float(h0)) * span * span / float(dt)


def _anchors(t: np.ndarray, hr: np.ndarray, max_gap_s: float) -> list[tuple[int, int]]:
    valid_idx = [i for i in range(len(t)) if valid_hr(float(hr[i]))]
    bridges = []
    for left, right in zip(valid_idx, valid_idx[1:]):
        span = float(t[right] - t[left])
        if span <= 0 or span > max_gap_s + 1e-12:
            continue
        bridges.append((left, right))
    return bridges


def window_hr(
    t: np.ndarray,
    hr: np.ndarray,
    start_t: float,
    end_t: float,
    max_gap_s: float,
) -> tuple[Optional[float], float, float]:
    """Returner gjennomsnitt, dekket tid og integral."""
    if end_t <= start_t:
        return None, 0.0, 0.0
    integral = 0.0
    covered = 0.0
    for left_i, right_i in _anchors(t, hr, max_gap_s):
        left = float(t[left_i])
        right = float(t[right_i])
        dt = right - left
        overlap_start = max(left, start_t)
        overlap_end = min(right, end_t)
        if overlap_end <= overlap_start:
            continue
        integral += partial_linear_integral(float(hr[left_i]), float(hr[right_i]), dt, overlap_end - left)
        integral -= partial_linear_integral(float(hr[left_i]), float(hr[right_i]), dt, overlap_start - left)
        covered += overlap_end - overlap_start
    if covered <= 1e-9:
        return None, 0.0, 0.0
    return integral / covered, covered, integral


def interpolated_hr_bounds(
    t: np.ndarray,
    hr: np.ndarray,
    start_t: float,
    end_t: float,
    max_gap_s: float,
) -> tuple[Optional[float], Optional[float]]:
    """Min og maks for den lineært interpolerte pulsfunksjonen i vinduet."""
    values = []
    for left_i, right_i in _anchors(t, hr, max_gap_s):
        left = float(t[left_i])
        right = float(t[right_i])
        if right < start_t or left > end_t:
            continue
        dt = right - left
        for stamp in (max(left, start_t), min(right, end_t)):
            frac = 0.0 if dt <= 0 else (stamp - left) / dt
            values.append(float(hr[left_i]) + frac * (float(hr[right_i]) - float(hr[left_i])))
    if not values:
        return None, None
    return min(values), max(values)


def coverage_parts(
    t: np.ndarray,
    hr: np.ndarray,
    start_t: float,
    end_t: float,
    max_gap_s: float,
) -> dict:
    duration = max(0.0, float(end_t) - float(start_t))
    observed = 0.0
    interpolated = 0.0
    for left_i, right_i in _anchors(t, hr, max_gap_s):
        left = float(t[left_i])
        right = float(t[right_i])
        overlap_start = max(left, start_t)
        overlap_end = min(right, end_t)
        span = max(0.0, overlap_end - overlap_start)
        if right_i == left_i + 1:
            observed += span
        else:
            interpolated += span
    covered = observed + interpolated
    return {
        "observed_time_coverage": 0.0 if duration <= 0 else observed / duration,
        "interpolated_time_coverage": 0.0 if duration <= 0 else interpolated / duration,
        "effective_time_coverage": 0.0 if duration <= 0 else covered / duration,
    }
