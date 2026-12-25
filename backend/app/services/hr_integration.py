"""Tidsvektet puls med lineær interpolasjon mellom gyldige målinger.

Metoden skiller direkte observert dekning, tillatt interpolert dekning og
manglende dekning. Et intervall dekkes når de omsluttende gyldige målingene
ligger innenfor den konfigurerte interpolasjonsgrensen. Korte sensoravbrudd
kan derfor inngå i effektiv dekning, mens rå måledekning fortsatt viser tapet.

Når pulsen interpoleres lineært fra h0 ved t0 til h1 ved t1, er integralet
over et delintervall av lengde u:

    integral = h0 * u + 0.5 * (h1 - h0) * u^2 / dt

Prefikssummer lagres ved målepunktene. Oppslag inne i et intervall bruker den
analytiske formelen, ikke lineær interpolasjon av det kumulative integralet.

Måltall for et vindu:

- observed_sample_ratio: andel målepunkter i vinduet med gyldig puls.
- observed_time_coverage: andel av vindustiden som ligger mellom to
  påfølgende gyldige målinger.
- interpolated_time_coverage: andel av vindustiden som bare er dekket ved
  godkjent interpolasjon over ett eller flere manglende punkter.
- effective_time_coverage: observed_time_coverage + interpolated_time_coverage.
- longest_missing_gap_s: lengste tid mellom gyldige observasjoner som
  overlapper vinduet, avgrenset til vinduet. Kant uten gyldig måling telles
  fra vindusgrensen.
"""

from __future__ import annotations

from typing import Any, Optional

import numpy as np

HR_MAX_INTERPOLATION_S = 15.0
HR_GAP_MEDIAN_FACTOR = 3.0
HR_VALID_MIN = 40.0
HR_VALID_MAX = 230.0
HR_MIN_OBSERVED_SAMPLE_RATIO = 0.9


def max_interpolation_gap_s(median_dt_s: float, max_gap_s: Optional[float] = None) -> float:
    """Maksimal tid der lineær pulsinterpolasjon er tillatt."""
    if max_gap_s is not None:
        return max(float(max_gap_s), 0.0)
    median = max(float(median_dt_s or 0.0), 0.0)
    return max(HR_MAX_INTERPOLATION_S, HR_GAP_MEDIAN_FACTOR * median)


def valid_hr(value: float) -> bool:
    return bool(np.isfinite(value) and HR_VALID_MIN <= float(value) <= HR_VALID_MAX)


def partial_linear_integral(h0: float, h1: float, dt: float, u: float) -> float:
    """Integral av lineært interpolert puls fra intervallstart og u sekunder frem."""
    if dt <= 0 or u <= 0:
        return 0.0
    span = min(float(u), float(dt))
    return float(h0) * span + 0.5 * (float(h1) - float(h0)) * span * span / float(dt)


def interval_covered(h0: float, h1: float, dt: float, max_gap_s: float) -> bool:
    """Sant når to påfølgende endepunkter kan interpoleres direkte."""
    if dt <= 0:
        return False
    if dt > max_gap_s + 1e-12:
        return False
    return valid_hr(h0) and valid_hr(h1)


def attach_hr_prefixes(
    t: np.ndarray,
    hr: np.ndarray,
    median_dt_s: float,
    max_gap_s: Optional[float] = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, float]:
    """Bygg prefiks for integral, effektiv, observert og interpolert dekning.

    Returnerer
    (integral, covered, observed, interpolated, invalid, left_anchor, right_anchor, max_gap).
    left_anchor[i] og right_anchor[i] gjelder intervallet som slutter i punkt i.
    """
    n = len(t)
    integral = np.zeros(n)
    covered = np.zeros(n)
    observed = np.zeros(n)
    interpolated = np.zeros(n)
    invalid = np.zeros(n)
    left_anchor = np.full(n, -1, dtype=int)
    right_anchor = np.full(n, -1, dtype=int)
    gap_limit = max_interpolation_gap_s(median_dt_s, max_gap_s)
    valid_indices = [i for i in range(n) if valid_hr(float(hr[i]))]
    for left, right in zip(valid_indices, valid_indices[1:]):
        span = float(t[right] - t[left])
        if span <= 0 or span > gap_limit + 1e-12:
            continue
        for index in range(left + 1, right + 1):
            left_anchor[index] = left
            right_anchor[index] = right
    for i in range(n):
        if np.isfinite(hr[i]) and not valid_hr(float(hr[i])):
            invalid[i] = (invalid[i - 1] if i else 0.0) + 1.0
        elif i:
            invalid[i] = invalid[i - 1]
        if i == 0:
            continue
        left = int(left_anchor[i])
        right = int(right_anchor[i])
        dt = max(0.0, float(t[i] - t[i - 1]))
        if left < 0 or right < 0 or dt <= 0:
            integral[i] = integral[i - 1]
            covered[i] = covered[i - 1]
            observed[i] = observed[i - 1]
            interpolated[i] = interpolated[i - 1]
            continue
        bridge_dt = float(t[right] - t[left])
        u0 = float(t[i - 1] - t[left])
        u1 = float(t[i] - t[left])
        integral[i] = integral[i - 1] + (
            partial_linear_integral(float(hr[left]), float(hr[right]), bridge_dt, u1)
            - partial_linear_integral(float(hr[left]), float(hr[right]), bridge_dt, u0)
        )
        covered[i] = covered[i - 1] + dt
        if right == left + 1:
            observed[i] = observed[i - 1] + dt
            interpolated[i] = interpolated[i - 1]
        else:
            observed[i] = observed[i - 1]
            interpolated[i] = interpolated[i - 1] + dt
    return integral, covered, observed, interpolated, invalid, left_anchor, right_anchor, gap_limit


def prefix_at(
    t: np.ndarray,
    hr: np.ndarray,
    integral: np.ndarray,
    covered: np.ndarray,
    elapsed_s: float,
    median_dt_s: float,
    left_anchor: Optional[np.ndarray] = None,
    right_anchor: Optional[np.ndarray] = None,
    max_gap_s: Optional[float] = None,
) -> tuple[float, float]:
    """Returner (integral, dekket tid) ved elapsed_s med analytisk delintervall."""
    integral_at, covered_at, _observed, _interpolated = prefix_components_at(
        t,
        hr,
        integral,
        covered,
        covered,
        np.zeros_like(covered),
        elapsed_s,
        median_dt_s,
        left_anchor,
        right_anchor,
        max_gap_s,
    )
    return integral_at, covered_at


def prefix_components_at(
    t: np.ndarray,
    hr: np.ndarray,
    integral: np.ndarray,
    covered: np.ndarray,
    observed: np.ndarray,
    interpolated: np.ndarray,
    elapsed_s: float,
    median_dt_s: float,
    left_anchor: Optional[np.ndarray] = None,
    right_anchor: Optional[np.ndarray] = None,
    max_gap_s: Optional[float] = None,
) -> tuple[float, float, float, float]:
    """Returner integral og dekningsprefiks ved elapsed_s."""
    if len(t) == 0:
        return 0.0, 0.0, 0.0, 0.0
    if elapsed_s <= t[0]:
        return float(integral[0]), float(covered[0]), float(observed[0]), float(interpolated[0])
    if elapsed_s >= t[-1]:
        return float(integral[-1]), float(covered[-1]), float(observed[-1]), float(interpolated[-1])
    idx = int(np.searchsorted(t, elapsed_s, side="left"))
    return prefix_components_at_index(
        t,
        hr,
        integral,
        covered,
        observed,
        interpolated,
        elapsed_s,
        idx,
        median_dt_s,
        left_anchor,
        right_anchor,
        max_gap_s,
    )


def prefix_components_at_index(
    t: np.ndarray,
    hr: np.ndarray,
    integral: np.ndarray,
    covered: np.ndarray,
    observed: np.ndarray,
    interpolated: np.ndarray,
    elapsed_s: float,
    idx: int,
    median_dt_s: float,
    left_anchor: Optional[np.ndarray] = None,
    right_anchor: Optional[np.ndarray] = None,
    max_gap_s: Optional[float] = None,
) -> tuple[float, float, float, float]:
    """Samme oppslag som prefix_components_at, med ferdig searchsorted-indeks."""
    if len(t) == 0:
        return 0.0, 0.0, 0.0, 0.0
    if elapsed_s <= t[0]:
        return float(integral[0]), float(covered[0]), float(observed[0]), float(interpolated[0])
    if elapsed_s >= t[-1]:
        return float(integral[-1]), float(covered[-1]), float(observed[-1]), float(interpolated[-1])
    if idx <= 0:
        return float(integral[0]), float(covered[0]), float(observed[0]), float(interpolated[0])
    if idx >= len(t):
        return float(integral[-1]), float(covered[-1]), float(observed[-1]), float(interpolated[-1])
    dt = float(t[idx] - t[idx - 1])
    if dt <= 1e-12:
        return float(integral[idx]), float(covered[idx]), float(observed[idx]), float(interpolated[idx])
    gap_limit = max_interpolation_gap_s(median_dt_s, max_gap_s)
    if left_anchor is None or right_anchor is None:
        h0 = float(hr[idx - 1])
        h1 = float(hr[idx])
        if interval_covered(h0, h1, dt, gap_limit):
            u = float(elapsed_s - t[idx - 1])
            return (
                float(integral[idx - 1]) + partial_linear_integral(h0, h1, dt, u),
                float(covered[idx - 1]) + u,
                float(observed[idx - 1]) + u,
                float(interpolated[idx - 1]),
            )
        return (
            float(integral[idx - 1]),
            float(covered[idx - 1]),
            float(observed[idx - 1]),
            float(interpolated[idx - 1]),
        )
    left = int(left_anchor[idx])
    right = int(right_anchor[idx])
    if left < 0 or right < 0:
        return (
            float(integral[idx - 1]),
            float(covered[idx - 1]),
            float(observed[idx - 1]),
            float(interpolated[idx - 1]),
        )
    bridge_dt = float(t[right] - t[left])
    u = float(elapsed_s - t[left])
    covered_u = float(elapsed_s - t[idx - 1])
    integral_at = float(integral[left]) + partial_linear_integral(float(hr[left]), float(hr[right]), bridge_dt, u)
    covered_at = float(covered[idx - 1]) + covered_u
    if right == left + 1:
        observed_at = float(observed[idx - 1]) + covered_u
        interpolated_at = float(interpolated[idx - 1])
    else:
        observed_at = float(observed[idx - 1])
        interpolated_at = float(interpolated[idx - 1]) + covered_u
    return integral_at, covered_at, observed_at, interpolated_at


def window_hr(
    t: np.ndarray,
    hr: np.ndarray,
    integral: np.ndarray,
    covered: np.ndarray,
    start_t: float,
    end_t: float,
    median_dt_s: float,
    left_anchor: Optional[np.ndarray] = None,
    right_anchor: Optional[np.ndarray] = None,
    max_gap_s: Optional[float] = None,
) -> tuple[Optional[float], float]:
    """Gjennomsnittspuls og effektiv dekning. Returnerer (None, 0) når ingen tid er dekket."""
    if end_t <= start_t:
        return None, 0.0
    end_integral, end_covered = prefix_at(
        t, hr, integral, covered, end_t, median_dt_s, left_anchor, right_anchor, max_gap_s
    )
    start_integral, start_covered = prefix_at(
        t, hr, integral, covered, start_t, median_dt_s, left_anchor, right_anchor, max_gap_s
    )
    covered_s = end_covered - start_covered
    if covered_s <= 1e-9:
        return None, 0.0
    average = (end_integral - start_integral) / covered_s
    coverage = covered_s / (end_t - start_t)
    return float(average), float(coverage)


def window_hr_coverage(
    t: np.ndarray,
    hr: np.ndarray,
    integral: np.ndarray,
    covered: np.ndarray,
    observed: np.ndarray,
    interpolated: np.ndarray,
    start_t: float,
    end_t: float,
    median_dt_s: float,
    left_anchor: np.ndarray,
    right_anchor: np.ndarray,
    max_gap_s: float,
) -> dict[str, Any]:
    """Fullstendige dekningsmåltall for ett vindu."""
    duration = max(0.0, float(end_t) - float(start_t))
    empty = {
        "average_hr": None,
        "observed_sample_ratio": 0.0,
        "observed_time_coverage": 0.0,
        "interpolated_time_coverage": 0.0,
        "effective_time_coverage": 0.0,
        "longest_missing_gap_s": duration,
        "hr_coverage": 0.0,
    }
    if duration <= 0 or len(t) == 0:
        return empty
    start_parts = prefix_components_at(
        t, hr, integral, covered, observed, interpolated, start_t, median_dt_s, left_anchor, right_anchor, max_gap_s
    )
    end_parts = prefix_components_at(
        t, hr, integral, covered, observed, interpolated, end_t, median_dt_s, left_anchor, right_anchor, max_gap_s
    )
    covered_s = end_parts[1] - start_parts[1]
    observed_s = max(0.0, end_parts[2] - start_parts[2])
    interpolated_s = max(0.0, end_parts[3] - start_parts[3])
    average = None
    if covered_s > 1e-9:
        average = float((end_parts[0] - start_parts[0]) / covered_s)
    left = int(np.searchsorted(t, start_t, side="left"))
    right = int(np.searchsorted(t, end_t, side="right"))
    window_hr_values = hr[left:right]
    sample_count = int(len(window_hr_values))
    valid_mask = np.isfinite(window_hr_values) & (window_hr_values >= HR_VALID_MIN) & (window_hr_values <= HR_VALID_MAX)
    valid_count = int(np.count_nonzero(valid_mask))
    observed_sample_ratio = 0.0 if sample_count == 0 else valid_count / sample_count
    return {
        "average_hr": average,
        "observed_sample_ratio": float(observed_sample_ratio),
        "observed_time_coverage": observed_s / duration,
        "interpolated_time_coverage": interpolated_s / duration,
        "effective_time_coverage": 0.0 if duration <= 0 else max(0.0, covered_s) / duration,
        "longest_missing_gap_s": longest_missing_gap_s(t, hr, start_t, end_t),
        "hr_coverage": 0.0 if duration <= 0 else max(0.0, covered_s) / duration,
    }


def longest_missing_gap_s(t: np.ndarray, hr: np.ndarray, start_t: float, end_t: float) -> float:
    """Lengste observasjonshull som overlapper vinduet, avgrenset til vinduet.

    Hullet måles fra siste gyldige måling før avbruddet til neste gyldige
    måling. Ti manglende 1 Hz-punkter gir derfor 11 sekunder. Når vinduet
    starter eller slutter uten gyldig måling, måles hullet fra vindusgrensen.
    """
    if end_t <= start_t or len(t) == 0:
        return 0.0
    valid = np.isfinite(hr) & (hr >= HR_VALID_MIN) & (hr <= HR_VALID_MAX)
    valid_idx = np.flatnonzero(valid)
    if len(valid_idx) == 0:
        return float(end_t - start_t)
    longest = 0.0
    first = int(valid_idx[0])
    if float(t[first]) > start_t + 1e-12:
        longest = max(longest, min(float(end_t), float(t[first])) - float(start_t))
    last = int(valid_idx[-1])
    if float(t[last]) < end_t - 1e-12:
        longest = max(longest, float(end_t) - max(float(start_t), float(t[last])))
    left_idx = valid_idx[:-1]
    right_idx = valid_idx[1:]
    broken = right_idx != left_idx + 1
    for left_i, right_i in zip(left_idx[broken], right_idx[broken]):
        if float(t[right_i]) <= start_t or float(t[left_i]) >= end_t:
            continue
        gap_left = max(float(t[left_i]), float(start_t))
        gap_right = min(float(t[right_i]), float(end_t))
        if gap_right > gap_left:
            longest = max(longest, gap_right - gap_left)
    return float(longest)


def window_max_hr(t: np.ndarray, hr: np.ndarray, start_t: float, end_t: float) -> Optional[float]:
    left = int(np.searchsorted(t, start_t, side="left"))
    right = int(np.searchsorted(t, end_t, side="right"))
    if right <= left:
        return None
    window = hr[left:right]
    finite = window[np.isfinite(window)]
    if len(finite) == 0:
        return None
    return float(np.max(finite))


def window_has_invalid_hr(invalid_prefix: np.ndarray, t: np.ndarray, start_t: float, end_t: float) -> bool:
    if invalid_prefix is None or len(t) == 0:
        return False
    left = int(np.searchsorted(t, start_t, side="left"))
    right = int(np.searchsorted(t, end_t, side="right")) - 1
    if right < left:
        return False
    before = float(invalid_prefix[left - 1]) if left > 0 else 0.0
    return float(invalid_prefix[right]) - before > 0
