"""Best-effort-beregning på tidsserier.

Avstandsvinduer bruker elapsed time og lineær interpolasjon.
Start- og sluttknekkpunkter vurderes med topekere, ikke kvadratisk søk.
Eksisterende duration-curve i PerformanceMetricsService beholdes uendret.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

import numpy as np
import pandas as pd

from ..hr_integration import (
    attach_hr_prefixes,
    window_has_invalid_hr,
    window_hr,
    window_hr_coverage,
    window_max_hr,
)

MAX_SAMPLE_SPEED_MPS = 12.0
PAUSE_SPEED_MPS = 0.5
HR_SCAN_STEP_M = 8.0
HR_REFINE_STEP_M = 0.5


@dataclass
class RecordSeries:
    t: np.ndarray
    dist: np.ndarray
    hr: np.ndarray
    speed: np.ndarray
    altitude: np.ndarray
    latitude: np.ndarray
    longitude: np.ndarray
    timestamps: list[Any]
    distance_source: str
    sample_count: int
    median_dt_s: float
    gps_point_count: int
    flags: list[str] = field(default_factory=list)
    hr_integral: Optional[np.ndarray] = None
    hr_covered: Optional[np.ndarray] = None
    hr_observed: Optional[np.ndarray] = None
    hr_interpolated: Optional[np.ndarray] = None
    hr_invalid: Optional[np.ndarray] = None
    hr_left_anchor: Optional[np.ndarray] = None
    hr_right_anchor: Optional[np.ndarray] = None
    hr_max_gap_s: float = 15.0
    pause_integral: Optional[np.ndarray] = None

    @property
    def total_distance_m(self) -> float:
        if len(self.dist) == 0:
            return 0.0
        return float(self.dist[-1] - self.dist[0])

    @property
    def total_elapsed_s(self) -> float:
        if len(self.t) == 0:
            return 0.0
        return float(self.t[-1] - self.t[0])


def _as_float_array(values: Any, length: int) -> np.ndarray:
    if values is None:
        return np.full(length, np.nan)
    arr = pd.to_numeric(pd.Series(values), errors="coerce").to_numpy(dtype=float)
    if len(arr) != length:
        out = np.full(length, np.nan)
        out[: min(length, len(arr))] = arr[: min(length, len(arr))]
        return out
    return arr


def prepare_series(frame: Optional[pd.DataFrame]) -> Optional[RecordSeries]:
    """Bygg monoton elapsed/distanse-serie uten å fjerne oppvarming."""
    if frame is None or frame.empty or "timestamp" not in frame.columns:
        return None
    df = frame.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce", utc=True)
    df = df.dropna(subset=["timestamp"]).sort_values("timestamp")
    df = df.drop_duplicates(subset=["timestamp"], keep="last").reset_index(drop=True)
    if len(df) < 2:
        return None

    n = len(df)
    speed = _as_float_array(df["speed"] if "speed" in df.columns else None, n)
    # FIT-fart kan være km/t i eldre parquet.
    positive = speed[np.isfinite(speed) & (speed > 0)]
    if len(positive) and float(np.median(positive)) > 8:
        speed = speed / 3.6

    hr = _as_float_array(df["heart_rate"] if "heart_rate" in df.columns else None, n)
    altitude = _as_float_array(df["altitude"] if "altitude" in df.columns else None, n)
    latitude = _as_float_array(df["latitude"] if "latitude" in df.columns else None, n)
    longitude = _as_float_array(df["longitude"] if "longitude" in df.columns else None, n)
    fit_distance = _as_float_array(df["distance"] if "distance" in df.columns else None, n)

    t0 = df["timestamp"].iloc[0]
    t = (df["timestamp"] - t0).dt.total_seconds().to_numpy(dtype=float)
    dt = np.diff(t, prepend=t[0])
    dt[0] = 0.0

    flags: list[str] = []
    use_fit = np.isfinite(fit_distance).sum() >= max(2, int(0.8 * n))
    dist = np.zeros(n, dtype=float)
    source = "FIT_DISTANCE" if use_fit else "SPEED_INTEGRATED"
    if use_fit:
        raw = fit_distance.copy()
        first = next((float(v) for v in raw if np.isfinite(v)), 0.0)
        last_valid = first
        dist[0] = 0.0
        for i in range(1, n):
            value = raw[i]
            if not np.isfinite(value):
                dist[i] = dist[i - 1]
                flags.append("MISSING_DISTANCE_POINT")
                continue
            delta = float(value) - last_valid
            step_dt = max(dt[i], 1e-6)
            if delta < -2.0:
                flags.append("NON_MONOTONIC_DISTANCE")
                dist[i] = dist[i - 1]
                continue
            if delta < 0:
                dist[i] = dist[i - 1]
                last_valid = float(value)
                continue
            if delta / step_dt > MAX_SAMPLE_SPEED_MPS:
                flags.append("GPS_JUMP")
                dist[i] = dist[i - 1]
                continue
            dist[i] = dist[i - 1] + delta
            last_valid = float(value)
    else:
        for i in range(1, n):
            step_dt = max(float(dt[i]), 0.0)
            spd = speed[i - 1] if np.isfinite(speed[i - 1]) else 0.0
            if spd < 0:
                spd = 0.0
            if spd > MAX_SAMPLE_SPEED_MPS:
                flags.append("GPS_JUMP")
                spd = 0.0
            dist[i] = dist[i - 1] + spd * step_dt

    gps_points = int(np.sum(np.isfinite(latitude) & np.isfinite(longitude)))
    positive_dt = dt[dt > 0]
    median_dt = float(np.median(positive_dt)) if len(positive_dt) else 1.0
    unique_flags = sorted(set(flags))
    series = RecordSeries(
        t=t,
        dist=dist,
        hr=hr,
        speed=speed,
        altitude=altitude,
        latitude=latitude,
        longitude=longitude,
        timestamps=list(df["timestamp"]),
        distance_source=source,
        sample_count=n,
        median_dt_s=median_dt,
        gps_point_count=gps_points,
        flags=unique_flags,
    )
    _attach_prefixes(series)
    return series


def _attach_prefixes(series: RecordSeries, max_hr_gap_s: Optional[float] = None) -> None:
    n = len(series.t)
    (
        hr_integral,
        hr_covered,
        hr_observed,
        hr_interpolated,
        hr_invalid,
        hr_left_anchor,
        hr_right_anchor,
        gap_limit,
    ) = attach_hr_prefixes(series.t, series.hr, series.median_dt_s, max_hr_gap_s)
    pause_integral = np.zeros(n)
    for i in range(1, n):
        dt = max(0.0, float(series.t[i] - series.t[i - 1]))
        speed = series.speed[i - 1] if np.isfinite(series.speed[i - 1]) else 0.0
        paused = speed < PAUSE_SPEED_MPS or (series.dist[i] - series.dist[i - 1]) <= 0.2
        pause_integral[i] = pause_integral[i - 1] + (dt if paused else 0.0)
    series.hr_integral = hr_integral
    series.hr_covered = hr_covered
    series.hr_observed = hr_observed
    series.hr_interpolated = hr_interpolated
    series.hr_invalid = hr_invalid
    series.hr_left_anchor = hr_left_anchor
    series.hr_right_anchor = hr_right_anchor
    series.hr_max_gap_s = gap_limit
    series.pause_integral = pause_integral


def time_at_distance(series: RecordSeries, distance_m: float, *, arrival: str = "first") -> Optional[float]:
    """Interpoler tid ved kumulativ distanse.

    arrival=first: første gyldige ankomst (intervallslutt).
    arrival=last: siste gyldige avgang (intervallstart på platå).
    """
    dist = series.dist
    t = series.t
    if len(dist) == 0:
        return None
    target = float(distance_m)
    if target < dist[0] - 1e-6 or target > dist[-1] + 1e-6:
        return None
    if arrival == "last":
        idx = int(np.searchsorted(dist, target, side="right") - 1)
        idx = max(0, min(idx, len(dist) - 1))
        if idx >= len(dist) - 1 or dist[idx + 1] <= dist[idx] + 1e-9:
            return float(t[idx])
        span = dist[idx + 1] - dist[idx]
        frac = 0.0 if span <= 1e-9 else (target - dist[idx]) / span
        return float(t[idx] + frac * (t[idx + 1] - t[idx]))
    idx = int(np.searchsorted(dist, target, side="left"))
    if idx <= 0:
        return float(t[0])
    if idx >= len(dist):
        return float(t[-1])
    if dist[idx] <= dist[idx - 1] + 1e-9:
        return float(t[idx])
    span = dist[idx] - dist[idx - 1]
    frac = (target - dist[idx - 1]) / span
    return float(t[idx - 1] + frac * (t[idx] - t[idx - 1]))


def distance_at_time(series: RecordSeries, elapsed_s: float) -> Optional[float]:
    t = series.t
    dist = series.dist
    if len(t) == 0:
        return None
    target = float(elapsed_s)
    if target < t[0] - 1e-9 or target > t[-1] + 1e-9:
        return None
    idx = int(np.searchsorted(t, target, side="left"))
    if idx <= 0:
        return float(dist[0])
    if idx >= len(t):
        return float(dist[-1])
    span = t[idx] - t[idx - 1]
    if span <= 1e-9:
        return float(dist[idx])
    frac = (target - t[idx - 1]) / span
    return float(dist[idx - 1] + frac * (dist[idx] - dist[idx - 1]))


def _window_metrics(series: RecordSeries, start_t: float, end_t: float, start_d: float, end_d: float) -> dict[str, Any]:
    elapsed = max(0.0, end_t - start_t)
    distance = max(0.0, end_d - start_d)
    coverage = hr_coverage_metrics(series, start_t, end_t)
    hr_avg = coverage["average_hr"]
    hr_max = None if hr_avg is None else window_max_hr(series.t, series.hr, start_t, end_t)
    left = int(np.searchsorted(series.t, start_t, side="left"))
    right = int(np.searchsorted(series.t, end_t, side="right"))
    window_hr_values = series.hr[left:right]
    finite_hr = window_hr_values[np.isfinite(window_hr_values)]
    hr_min = float(np.min(finite_hr)) if len(finite_hr) else None
    speed = distance / elapsed if elapsed > 0 else None
    elev_gain, elev_loss, grade = elevation_stats(series, start_t, end_t, distance)
    return {
        "start_elapsed_s": start_t,
        "end_elapsed_s": end_t,
        "start_distance_m": start_d,
        "end_distance_m": end_d,
        "elapsed_seconds": elapsed,
        "distance_m": distance,
        "average_speed_mps": speed,
        "average_hr": hr_avg,
        "maximum_hr": hr_max,
        "minimum_hr": hr_min,
        "hr_coverage": coverage["hr_coverage"],
        "observed_sample_ratio": coverage["observed_sample_ratio"],
        "observed_time_coverage": coverage["observed_time_coverage"],
        "interpolated_time_coverage": coverage["interpolated_time_coverage"],
        "effective_time_coverage": coverage["effective_time_coverage"],
        "longest_missing_gap_s": coverage["longest_missing_gap_s"],
        "elevation_gain_m": elev_gain,
        "elevation_loss_m": elev_loss,
        "average_grade": grade,
        "pause_seconds": pause_seconds(series, start_t, end_t),
    }


def _prefix_at(series: RecordSeries, values: np.ndarray, elapsed_s: float) -> float:
    t = series.t
    if elapsed_s <= t[0]:
        return float(values[0])
    if elapsed_s >= t[-1]:
        return float(values[-1])
    idx = int(np.searchsorted(t, elapsed_s, side="left"))
    if idx <= 0:
        return float(values[0])
    span = t[idx] - t[idx - 1]
    if span <= 1e-9:
        return float(values[idx])
    frac = (elapsed_s - t[idx - 1]) / span
    return float(values[idx - 1] + frac * (values[idx] - values[idx - 1]))


def hr_mean_and_coverage(series: RecordSeries, start_t: float, end_t: float) -> tuple[Optional[float], float]:
    """Gjennomsnitt og effektiv dekning fra prefiks. Brukes under kandidatsøk."""
    if series.hr_integral is None or series.hr_covered is None:
        _attach_prefixes(series)
    return window_hr(
        series.t,
        series.hr,
        series.hr_integral,
        series.hr_covered,
        start_t,
        end_t,
        series.median_dt_s,
        series.hr_left_anchor,
        series.hr_right_anchor,
        series.hr_max_gap_s,
    )


def hr_coverage_metrics(series: RecordSeries, start_t: float, end_t: float) -> dict[str, Any]:
    """Observerte og interpolerte dekningsmåltall for ett vindu."""
    if (
        series.hr_integral is None
        or series.hr_covered is None
        or series.hr_observed is None
        or series.hr_interpolated is None
        or series.hr_left_anchor is None
        or series.hr_right_anchor is None
    ):
        _attach_prefixes(series)
    return window_hr_coverage(
        series.t,
        series.hr,
        series.hr_integral,
        series.hr_covered,
        series.hr_observed,
        series.hr_interpolated,
        start_t,
        end_t,
        series.median_dt_s,
        series.hr_left_anchor,
        series.hr_right_anchor,
        series.hr_max_gap_s,
    )


def time_weighted_hr(series: RecordSeries, start_t: float, end_t: float) -> tuple[Optional[float], Optional[float], float]:
    """Fullstendige pulsmåltall for et valgt vindu, inkludert makspuls.

    Tredje verdi er effektiv tidsdekning etter godkjent interpolasjon.
    """
    average, coverage = hr_mean_and_coverage(series, start_t, end_t)
    if average is None:
        return None, None, coverage
    max_hr = window_max_hr(series.t, series.hr, start_t, end_t)
    return average, max_hr, coverage


def pause_seconds(series: RecordSeries, start_t: float, end_t: float) -> float:
    if series.pause_integral is None:
        _attach_prefixes(series)
    return max(0.0, _prefix_at(series, series.pause_integral, end_t) - _prefix_at(series, series.pause_integral, start_t))


def elevation_stats(series: RecordSeries, start_t: float, end_t: float, distance_m: float) -> tuple[Optional[float], Optional[float], Optional[float]]:
    alt = series.altitude
    if not np.isfinite(alt).any():
        return None, None, None
    start_alt = float(np.interp(start_t, series.t, alt))
    end_alt = float(np.interp(end_t, series.t, alt))
    gain = 0.0
    loss = 0.0
    prev = start_alt
    left = int(np.searchsorted(series.t, start_t, side="left"))
    right = int(np.searchsorted(series.t, end_t, side="right"))
    for i in range(left, right):
        if not np.isfinite(alt[i]):
            continue
        delta = float(alt[i]) - prev
        if delta > 0:
            gain += delta
        else:
            loss += -delta
        prev = float(alt[i])
    grade = None
    if distance_m > 1:
        grade = 100.0 * (end_alt - start_alt) / distance_m
    return gain, loss, grade


def _distance_start_candidates(
    series: RecordSeries,
    target_m: float,
    start_min_d: float,
    start_min_t: Optional[float] = None,
) -> list[float]:
    """Knekkpunkter og eksakte domenegrenser for distansevinduer."""
    last_start = float(series.dist[-1] - target_m)
    starts = {float(series.dist[0]), float(start_min_d), last_start}
    for distance in series.dist:
        starts.add(float(distance))
        starts.add(float(distance) - target_m)
    if start_min_t is not None:
        boundary_d = distance_at_time(series, start_min_t)
        if boundary_d is not None:
            starts.add(float(boundary_d))
    valid = [
        start_d
        for start_d in starts
        if start_d + 1e-6 >= start_min_d
        and start_d + 1e-6 >= float(series.dist[0])
        and start_d <= last_start + 1e-6
    ]
    valid.sort()
    return valid


def _best_fixed_distance_window(
    series: RecordSeries,
    target_m: float,
    *,
    start_min_d: Optional[float] = None,
    start_min_t: Optional[float] = None,
    max_prior_pause_s: Optional[float] = None,
    max_window_pause_s: Optional[float] = None,
) -> Optional[dict[str, Any]]:
    if target_m <= 0 or series.total_distance_m + 1e-6 < target_m:
        return None
    minimum_d = float(series.dist[0] if start_min_d is None else start_min_d)
    best: Optional[dict[str, Any]] = None

    def consider(start_d: float, start_t: float, end_d: float, end_t: float) -> None:
        nonlocal best
        if end_d - start_d + 1e-4 < target_m or end_t < start_t:
            return
        if start_min_t is not None and start_t + 1e-6 < start_min_t:
            return
        if max_prior_pause_s is not None:
            prior_pause = pause_seconds(series, float(series.t[0]), start_t)
            if prior_pause > max_prior_pause_s + 1e-9:
                return
        if max_window_pause_s is not None and pause_seconds(series, start_t, end_t) > max_window_pause_s + 1e-9:
            return
        elapsed = end_t - start_t
        if best is None or elapsed < best["elapsed_seconds"] - 1e-9:
            best = {
                "start_elapsed_s": start_t,
                "end_elapsed_s": end_t,
                "start_distance_m": start_d,
                "end_distance_m": end_d,
                "elapsed_seconds": elapsed,
            }

    for start_d in _distance_start_candidates(series, target_m, minimum_d, start_min_t):
        end_d = start_d + target_m
        start_t = time_at_distance(series, start_d, arrival="last")
        end_t = time_at_distance(series, end_d, arrival="first")
        if start_t is None or end_t is None:
            continue
        consider(start_d, start_t, end_d, end_t)

    if start_min_t is not None:
        start_d = distance_at_time(series, start_min_t)
        if start_d is not None and start_d + 1e-6 >= minimum_d:
            end_d = float(start_d) + target_m
            end_t = time_at_distance(series, end_d, arrival="first")
            if end_t is not None:
                consider(float(start_d), float(start_min_t), end_d, end_t)
    return best


def _with_prior_load(
    series: RecordSeries,
    effort: dict[str, Any],
    *,
    minimum_prior_distance_m: Optional[float],
    minimum_prior_duration_s: Optional[float],
) -> dict[str, Any]:
    """Fest faktisk tidligere belastning frem til vinduets start.

    prior_distance_m, prior_elapsed_s og prior_pause_seconds er faktiske verdier
    fra aktivitetens start. Minimumskravene ligger i minimum_prior_*.
    """
    start_t = float(effort["start_elapsed_s"])
    start_d = float(effort["start_distance_m"])
    actual_distance = start_d - float(series.dist[0])
    actual_elapsed = start_t - float(series.t[0])
    actual_pause = pause_seconds(series, float(series.t[0]), start_t)
    effort["minimum_prior_distance_m"] = minimum_prior_distance_m
    effort["minimum_prior_duration_s"] = minimum_prior_duration_s
    effort["actual_prior_distance_m"] = actual_distance
    effort["actual_prior_elapsed_s"] = actual_elapsed
    effort["actual_prior_moving_s"] = max(0.0, actual_elapsed - actual_pause)
    effort["actual_prior_pause_s"] = actual_pause
    effort["prior_distance_m"] = actual_distance
    effort["prior_elapsed_s"] = actual_elapsed
    effort["prior_pause_seconds"] = actual_pause
    return effort


def best_distance_effort(series: RecordSeries, target_m: float) -> Optional[dict[str, Any]]:
    """Raskeste sammenhengende vindu på target_m. Krever at distansen faktisk er tilbakelagt."""
    best = _best_fixed_distance_window(series, target_m)
    if best is None:
        return None
    return _window_metrics(
        series,
        best["start_elapsed_s"],
        best["end_elapsed_s"],
        best["start_distance_m"],
        best["end_distance_m"],
    )


def best_duration_effort(series: RecordSeries, duration_s: float) -> Optional[dict[str, Any]]:
    if duration_s <= 0 or series.total_elapsed_s + 1e-6 < duration_s:
        return None
    best: Optional[dict[str, Any]] = None

    def consider(start_t: float, end_t: float) -> None:
        nonlocal best
        start_d = distance_at_time(series, start_t)
        end_d = distance_at_time(series, end_t)
        if start_d is None or end_d is None:
            return
        distance = end_d - start_d
        if best is None or distance > best["distance_m"] + 1e-6:
            best = {
                "start_elapsed_s": start_t,
                "end_elapsed_s": end_t,
                "start_distance_m": start_d,
                "end_distance_m": end_d,
                "distance_m": distance,
                "elapsed_seconds": end_t - start_t,
            }

    consider(float(series.t[0]), float(series.t[0]) + duration_s)
    consider(float(series.t[-1]) - duration_s, float(series.t[-1]))
    for i in range(len(series.t)):
        end_t = float(series.t[i]) + duration_s
        if end_t <= series.t[-1] + 1e-9:
            consider(float(series.t[i]), end_t)
        start_t = float(series.t[i]) - duration_s
        if start_t >= series.t[0] - 1e-9:
            consider(start_t, float(series.t[i]))
    if best is None:
        return None
    return _window_metrics(
        series,
        best["start_elapsed_s"],
        best["end_elapsed_s"],
        best["start_distance_m"],
        best["end_distance_m"],
    )


def best_hr_capped_distance(
    series: RecordSeries,
    target_m: float,
    max_average_hr: float,
    *,
    min_hr_coverage: float = 0.9,
    scan_step_m: float = HR_SCAN_STEP_M,
) -> Optional[dict[str, Any]]:
    """Raskeste vindu der uavrundet tidsvektet snittpuls er <= grensen.

    Kandidater evalueres på knekkpunkter og med avstandsskritt.
    Dokumentert oppløsning: HR_SCAN_STEP_M, lokal forfining HR_REFINE_STEP_M.
    Maksimal forventet tidsfeil er omtrent skritt / lokal hastighet.
    """
    if series.total_distance_m + 1e-6 < target_m:
        return None
    unconstrained = best_distance_effort(series, target_m)
    unconstrained_invalid = bool(
        unconstrained
        and series.hr_invalid is not None
        and window_has_invalid_hr(
            series.hr_invalid,
            series.t,
            unconstrained["start_elapsed_s"],
            unconstrained["end_elapsed_s"],
        )
    )
    if (
        unconstrained
        and not unconstrained_invalid
        and unconstrained.get("average_hr") is not None
        and unconstrained.get("hr_coverage", 0) >= min_hr_coverage
        and unconstrained["average_hr"] <= max_average_hr + 1e-9
    ):
        return unconstrained
    best: Optional[dict[str, Any]] = None

    def consider_start(start_d: float) -> None:
        nonlocal best
        end_d = start_d + target_m
        if start_d < series.dist[0] - 1e-6 or end_d > series.dist[-1] + 1e-6:
            return
        start_t = time_at_distance(series, start_d, arrival="last")
        end_t = time_at_distance(series, end_d, arrival="first")
        if start_t is None or end_t is None or end_t <= start_t:
            return
        if series.hr_invalid is not None and window_has_invalid_hr(series.hr_invalid, series.t, start_t, end_t):
            return
        hr, coverage = hr_mean_and_coverage(series, start_t, end_t)
        if hr is None or coverage < min_hr_coverage:
            return
        if hr > max_average_hr + 1e-9:
            return
        elapsed = end_t - start_t
        if best is None or elapsed < best["elapsed_seconds"] - 1e-9:
            best = {
                "start_elapsed_s": start_t,
                "end_elapsed_s": end_t,
                "start_distance_m": start_d,
                "end_distance_m": end_d,
                "elapsed_seconds": elapsed,
            }

    for distance in series.dist:
        consider_start(float(distance))
        consider_start(float(distance) - target_m)

    start = float(series.dist[0])
    stop = float(series.dist[-1] - target_m)
    consider_start(start)
    consider_start(stop)
    cursor = start
    while cursor <= stop + 1e-9:
        consider_start(cursor)
        cursor += scan_step_m

    if best is not None:
        center = best["start_distance_m"]
        refine = max(series.dist[0], center - scan_step_m)
        refine_stop = min(stop, center + scan_step_m)
        while refine <= refine_stop + 1e-9:
            consider_start(refine)
            refine += HR_REFINE_STEP_M
    if best is None:
        return None
    return _window_metrics(
        series,
        best["start_elapsed_s"],
        best["end_elapsed_s"],
        best["start_distance_m"],
        best["end_distance_m"],
    )


def hr_cap_curve(series: RecordSeries, target_m: float, scan_step_m: float = HR_SCAN_STEP_M) -> list[tuple[float, float, float, float]]:
    """Returner (elapsed, average_hr, coverage, start_distance) for kandidatvinduer."""
    if series.total_distance_m + 1e-6 < target_m:
        return []
    if series.hr_integral is None or series.hr_covered is None:
        _attach_prefixes(series)
    starts = {float(series.dist[0]), float(series.dist[-1] - target_m)}
    starts.update(float(distance) for distance in series.dist)
    starts.update(float(distance) - target_m for distance in series.dist)
    cursor = float(series.dist[0])
    stop = float(series.dist[-1] - target_m)
    while cursor <= stop + 1e-9:
        starts.add(cursor)
        cursor += scan_step_m
    ordered = np.array(sorted(
        start_d
        for start_d in starts
        if start_d + 1e-6 >= float(series.dist[0]) and start_d <= stop + 1e-6
    ), dtype=float)
    if len(ordered) == 0:
        return []
    start_times = _times_at_distances(series.dist, series.t, ordered, arrival="last")
    end_times = _times_at_distances(series.dist, series.t, ordered + target_m, arrival="first")
    valid_window = np.isfinite(start_times) & np.isfinite(end_times) & (end_times > start_times)
    if series.hr_invalid is not None:
        left = np.searchsorted(series.t, start_times, side="left")
        right = np.searchsorted(series.t, end_times, side="right") - 1
        before = np.where(left > 0, series.hr_invalid[np.clip(left - 1, 0, len(series.t) - 1)], 0.0)
        after = np.where(right >= left, series.hr_invalid[np.clip(right, 0, len(series.t) - 1)], before)
        valid_window &= ~((right >= left) & ((after - before) > 0))
    start_integral, start_covered = _prefix_hr_at(series, start_times)
    end_integral, end_covered = _prefix_hr_at(series, end_times)
    covered = end_covered - start_covered
    duration = end_times - start_times
    usable = valid_window & (covered > 1e-9) & (duration > 0)
    rows = []
    for start_d, start_t, end_t, covered_s, integral_delta, ok in zip(
        ordered,
        start_times,
        end_times,
        covered,
        end_integral - start_integral,
        usable,
    ):
        if not ok:
            continue
        rows.append((float(end_t - start_t), float(integral_delta / covered_s), float(covered_s / (end_t - start_t)), float(start_d)))
    return rows


def _prefix_hr_at(series: RecordSeries, queries: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Vektorisert pulsintegral og dekket tid ved hvert tidspunkt."""
    t = series.t
    queries = np.asarray(queries, dtype=float)
    integral = np.zeros(len(queries))
    covered = np.zeros(len(queries))
    if len(t) == 0:
        return integral, covered
    idx = np.searchsorted(t, queries, side="left")
    at_start = queries <= t[0]
    at_end = queries >= t[-1]
    integral[at_start] = series.hr_integral[0]
    covered[at_start] = series.hr_covered[0]
    integral[at_end] = series.hr_integral[-1]
    covered[at_end] = series.hr_covered[-1]
    mid = ~(at_start | at_end)
    if not np.any(mid):
        return integral, covered
    mid_idx = np.clip(idx[mid], 1, len(t) - 1)
    left = series.hr_left_anchor[mid_idx]
    right = series.hr_right_anchor[mid_idx]
    covered_mid = left >= 0
    q = queries[mid]
    prev = mid_idx - 1
    integral_mid = series.hr_integral[prev].astype(float)
    covered_mid_values = series.hr_covered[prev].astype(float)
    if np.any(covered_mid):
        chosen_left = left[covered_mid]
        chosen_right = right[covered_mid]
        bridge_dt = t[chosen_right] - t[chosen_left]
        u = q[covered_mid] - t[chosen_left]
        h0 = series.hr[chosen_left]
        h1 = series.hr[chosen_right]
        integral_mid[covered_mid] = series.hr_integral[chosen_left] + h0 * u + 0.5 * (h1 - h0) * u * u / bridge_dt
        covered_mid_values[covered_mid] = series.hr_covered[prev[covered_mid]] + (q[covered_mid] - t[prev[covered_mid]])
    integral[mid] = integral_mid
    covered[mid] = covered_mid_values
    return integral, covered


def _times_at_distances(dist: np.ndarray, times: np.ndarray, targets: np.ndarray, arrival: str) -> np.ndarray:
    """Vektorisert tid ved distanse, med samme platåregler som time_at_distance."""
    targets = np.asarray(targets, dtype=float)
    out = np.full(len(targets), np.nan)
    if len(dist) == 0:
        return out
    inside = (targets >= dist[0] - 1e-6) & (targets <= dist[-1] + 1e-6)
    if arrival == "last":
        idx = np.searchsorted(dist, targets, side="right") - 1
        idx = np.clip(idx, 0, len(dist) - 1)
        plateau = (idx >= len(dist) - 1) | (dist[np.minimum(idx + 1, len(dist) - 1)] <= dist[idx] + 1e-9)
        nxt = np.minimum(idx + 1, len(dist) - 1)
        span = dist[nxt] - dist[idx]
        frac = np.zeros(len(targets))
        movable = (~plateau) & (span > 1e-9)
        frac[movable] = (targets[movable] - dist[idx[movable]]) / span[movable]
        values = times[idx] + frac * (times[nxt] - times[idx])
        out[inside] = values[inside]
        return out
    idx = np.searchsorted(dist, targets, side="left")
    values = np.empty(len(targets))
    left_edge = idx <= 0
    right_edge = idx >= len(dist)
    mid = ~(left_edge | right_edge)
    values[left_edge] = times[0]
    values[right_edge] = times[-1]
    mid_idx = idx[mid]
    plateau = dist[mid_idx] <= dist[mid_idx - 1] + 1e-9
    mid_values = np.empty(len(mid_idx))
    mid_values[plateau] = times[mid_idx[plateau]]
    moving = ~plateau
    if np.any(moving):
        chosen = mid_idx[moving]
        span = dist[chosen] - dist[chosen - 1]
        frac = (targets[mid][moving] - dist[chosen - 1]) / span
        mid_values[moving] = times[chosen - 1] + frac * (times[chosen] - times[chosen - 1])
    values[mid] = mid_values
    out[inside] = values[inside]
    return out


def _time_at_known_index(
    dist: np.ndarray,
    times: np.ndarray,
    distance_m: float,
    index: int,
    *,
    arrival: str,
) -> Optional[float]:
    """Interpoler tid når et nærliggende indeks allerede er funnet ved sortert sveip."""
    target = float(distance_m)
    if target < dist[0] - 1e-6 or target > dist[-1] + 1e-6:
        return None
    if arrival == "last":
        idx = min(max(index, 0), len(dist) - 1)
        while idx + 1 < len(dist) and float(dist[idx + 1]) <= target + 1e-12:
            idx += 1
        while idx > 0 and float(dist[idx]) > target + 1e-12:
            idx -= 1
        if idx >= len(dist) - 1 or dist[idx + 1] <= dist[idx] + 1e-9:
            return float(times[idx])
        span = float(dist[idx + 1] - dist[idx])
        frac = 0.0 if span <= 1e-9 else (target - float(dist[idx])) / span
        return float(times[idx] + frac * (times[idx + 1] - times[idx]))
    idx = min(max(index, 0), len(dist) - 1)
    while idx > 0 and float(dist[idx - 1]) >= target - 1e-12:
        idx -= 1
    while idx < len(dist) and float(dist[idx]) < target - 1e-12:
        idx += 1
    if idx <= 0:
        return float(times[0])
    if idx >= len(dist):
        return float(times[-1])
    if dist[idx] <= dist[idx - 1] + 1e-9:
        return float(times[idx])
    span = float(dist[idx] - dist[idx - 1])
    frac = (target - float(dist[idx - 1])) / span
    return float(times[idx - 1] + frac * (times[idx] - times[idx - 1]))


def best_hr_caps_for_distance(
    series: RecordSeries,
    target_m: float,
    caps: list[float],
    *,
    min_hr_coverage: float = 0.9,
) -> dict[float, Optional[dict[str, Any]]]:
    """Finn raskeste gyldige vindu for flere pulsgrenser med ett felles søk."""
    curve = hr_cap_curve(series, target_m)
    result: dict[float, Optional[dict[str, Any]]] = {}
    for cap in caps:
        best = None
        for elapsed, hr, coverage, start_d in curve:
            if coverage < min_hr_coverage or hr > cap + 1e-9:
                continue
            if best is None or elapsed < best[0]:
                best = (elapsed, start_d)
        if best is None:
            result[cap] = None
            continue
        start_d = best[1]
        # Lokal forfining rundt beste start.
        refine_best = best
        refine = start_d - HR_SCAN_STEP_M
        stop = start_d + HR_SCAN_STEP_M
        while refine <= stop + 1e-9:
            end_d = refine + target_m
            if refine >= series.dist[0] - 1e-6 and end_d <= series.dist[-1] + 1e-6:
                start_t = time_at_distance(series, refine, arrival="last")
                end_t = time_at_distance(series, end_d, arrival="first")
                if start_t is not None and end_t is not None and end_t > start_t:
                    if series.hr_invalid is not None and window_has_invalid_hr(series.hr_invalid, series.t, start_t, end_t):
                        hr, coverage = None, 0.0
                    else:
                        hr, coverage = hr_mean_and_coverage(series, start_t, end_t)
                    if hr is not None and coverage >= min_hr_coverage and hr <= cap + 1e-9:
                        elapsed = end_t - start_t
                        if elapsed < refine_best[0]:
                            refine_best = (elapsed, refine)
            refine += HR_REFINE_STEP_M
        start_d = refine_best[1]
        start_t = time_at_distance(series, start_d, arrival="last")
        end_t = time_at_distance(series, start_d + target_m, arrival="first")
        result[cap] = _window_metrics(series, start_t, end_t, start_d, start_d + target_m)
    return result


def _independent_window_hr(series: RecordSeries, start_t: float, end_t: float) -> tuple[Optional[float], float]:
    """Uavhengig integral uten prefiks. Brukes bare som fasit for små serier."""
    from ..hr_integration import partial_linear_integral, valid_hr

    if end_t <= start_t:
        return None, 0.0
    if series.hr_left_anchor is None:
        _attach_prefixes(series)
    max_gap = series.hr_max_gap_s
    valid_idx = [i for i in range(len(series.t)) if valid_hr(float(series.hr[i]))]
    integral = 0.0
    covered = 0.0
    for left_i, right_i in zip(valid_idx, valid_idx[1:]):
        left = float(series.t[left_i])
        right = float(series.t[right_i])
        dt = right - left
        if dt <= 0 or dt > max_gap + 1e-12:
            continue
        overlap_start = max(left, start_t)
        overlap_end = min(right, end_t)
        if overlap_end <= overlap_start:
            continue
        u0 = overlap_start - left
        u1 = overlap_end - left
        integral += partial_linear_integral(float(series.hr[left_i]), float(series.hr[right_i]), dt, u1)
        integral -= partial_linear_integral(float(series.hr[left_i]), float(series.hr[right_i]), dt, u0)
        covered += overlap_end - overlap_start
    if covered <= 1e-9:
        return None, 0.0
    return integral / covered, covered / (end_t - start_t)


def reference_hr_capped_distance(
    series: RecordSeries,
    target_m: float,
    max_average_hr: float,
    *,
    step_m: float = 0.25,
) -> Optional[dict[str, Any]]:
    """Uavhengig, tregere referanse. Søker et tett avstandsnett og regner puls uten prefiks."""
    if series.total_distance_m + 1e-6 < target_m:
        return None
    best = None
    start = float(series.dist[0])
    stop = float(series.dist[-1] - target_m)
    cursor = start
    while cursor <= stop + 1e-9:
        end_d = cursor + target_m
        start_t = time_at_distance(series, cursor, arrival="last")
        end_t = time_at_distance(series, end_d, arrival="first")
        if start_t is not None and end_t is not None and end_t > start_t:
            hr, coverage = _independent_window_hr(series, start_t, end_t)
            if hr is not None and coverage >= 0.9 and hr <= max_average_hr + 1e-9:
                elapsed = end_t - start_t
                if best is None or elapsed < best["elapsed_seconds"]:
                    best = {
                        "start_elapsed_s": start_t,
                        "end_elapsed_s": end_t,
                        "start_distance_m": cursor,
                        "end_distance_m": end_d,
                        "elapsed_seconds": elapsed,
                        "average_hr": hr,
                        "hr_coverage": coverage,
                    }
        cursor += step_m
    return best


def closing_effort(series: RecordSeries, target_m: float) -> Optional[dict[str, Any]]:
    if series.total_distance_m + 1e-6 < target_m:
        return None
    end_d = float(series.dist[-1])
    start_d = end_d - target_m
    start_t = time_at_distance(series, start_d, arrival="last")
    end_t = float(series.t[-1])
    if start_t is None:
        return None
    return _window_metrics(series, start_t, end_t, start_d, end_d)


def effort_after_distance(
    series: RecordSeries,
    prior_m: float,
    target_m: float,
    *,
    max_prior_pause_s: Optional[float] = None,
    max_window_pause_s: Optional[float] = None,
) -> Optional[dict[str, Any]]:
    if series.total_distance_m + 1e-6 < prior_m + target_m:
        return None
    best = _best_fixed_distance_window(
        series,
        target_m,
        start_min_d=float(series.dist[0] + prior_m),
        max_prior_pause_s=max_prior_pause_s,
        max_window_pause_s=max_window_pause_s,
    )
    if best is None:
        return None
    metrics = _window_metrics(
        series,
        best["start_elapsed_s"],
        best["end_elapsed_s"],
        best["start_distance_m"],
        best["end_distance_m"],
    )
    return _with_prior_load(
        series,
        metrics,
        minimum_prior_distance_m=prior_m,
        minimum_prior_duration_s=None,
    )


def effort_after_duration(
    series: RecordSeries,
    prior_s: float,
    target_m: float,
    *,
    max_prior_pause_s: Optional[float] = None,
    max_window_pause_s: Optional[float] = None,
) -> Optional[dict[str, Any]]:
    if series.total_elapsed_s + 1e-6 < prior_s or series.total_distance_m + 1e-6 < target_m:
        return None
    prior_end_t = float(series.t[0] + prior_s)
    prior_dist = distance_at_time(series, prior_end_t)
    if prior_dist is None:
        return None
    best = _best_fixed_distance_window(
        series,
        target_m,
        start_min_d=float(prior_dist),
        start_min_t=prior_end_t,
        max_prior_pause_s=max_prior_pause_s,
        max_window_pause_s=max_window_pause_s,
    )
    if best is None:
        return None
    metrics = _window_metrics(
        series,
        best["start_elapsed_s"],
        best["end_elapsed_s"],
        best["start_distance_m"],
        best["end_distance_m"],
    )
    return _with_prior_load(
        series,
        metrics,
        minimum_prior_distance_m=float(prior_dist) - float(series.dist[0]),
        minimum_prior_duration_s=prior_s,
    )


def lowest_hr_at_speed(
    series: RecordSeries,
    distance_m: float,
    target_speed_kmh: float,
    tolerance_kmh: float = 0.2,
    scan_step_m: float = HR_SCAN_STEP_M,
) -> Optional[dict[str, Any]]:
    """Laveste gyldige snittpuls på distance_m innenfor hastighetskravet.

    Søket bruker knekkpunkter, interpolerte sluttgrenser, eksakte domenegrenser
    og et avstandsskritt på scan_step_m. Innenfor ett skritt kan en lavere puls
    ligge uoppdaget. Forventet hastighetsavvik er omtrent skritt / lokal tid,
    og pulsfeilen er begrenset av hvor raskt snittpulsen endrer seg over skrittet.
    """
    if distance_m <= 0 or series.total_distance_m + 1e-6 < distance_m:
        return None
    best = None
    target = target_speed_kmh / 3.6
    tol = tolerance_kmh / 3.6
    starts = set(_distance_start_candidates(series, distance_m, float(series.dist[0])))
    cursor = float(series.dist[0])
    stop = float(series.dist[-1] - distance_m)
    while cursor <= stop + 1e-9:
        starts.add(cursor)
        cursor += scan_step_m
    for start_d in starts:
        end_d = start_d + distance_m
        if start_d < series.dist[0] - 1e-6 or end_d > series.dist[-1] + 1e-6:
            continue
        start_t = time_at_distance(series, start_d, arrival="last")
        end_t = time_at_distance(series, end_d, arrival="first")
        if start_t is None or end_t is None or end_t <= start_t:
            continue
        elapsed = end_t - start_t
        speed = distance_m / elapsed
        if abs(speed - target) > tol:
            continue
        if series.hr_invalid is not None and window_has_invalid_hr(series.hr_invalid, series.t, start_t, end_t):
            continue
        hr, coverage = hr_mean_and_coverage(series, start_t, end_t)
        if hr is None or coverage < 0.9:
            continue
        if pause_seconds(series, start_t, end_t) > 15:
            continue
        if best is None or hr < best["average_hr"]:
            best = _window_metrics(series, start_t, end_t, start_d, end_d)
    if best is None:
        return None
    center = best["start_distance_m"]
    refine = max(float(series.dist[0]), center - scan_step_m)
    refine_stop = min(stop, center + scan_step_m)
    while refine <= refine_stop + 1e-9:
        end_d = refine + distance_m
        start_t = time_at_distance(series, refine, arrival="last")
        end_t = time_at_distance(series, end_d, arrival="first")
        if start_t is not None and end_t is not None and end_t > start_t:
            elapsed = end_t - start_t
            speed = distance_m / elapsed
            hr, coverage = hr_mean_and_coverage(series, start_t, end_t)
            invalid = series.hr_invalid is not None and window_has_invalid_hr(
                series.hr_invalid, series.t, start_t, end_t
            )
            if (
                not invalid
                and hr is not None
                and coverage >= 0.9
                and abs(speed - target) <= tol
                and pause_seconds(series, start_t, end_t) <= 15
                and hr < best["average_hr"]
            ):
                best = _window_metrics(series, start_t, end_t, refine, end_d)
        refine += HR_REFINE_STEP_M
    return best


def split_stats(series: RecordSeries) -> Optional[dict[str, Any]]:
    total = series.total_distance_m
    if total < 1000:
        return None
    mid = float(series.dist[0] + total / 2.0)
    mid_t = time_at_distance(series, mid, arrival="first")
    if mid_t is None:
        return None
    first = mid_t - float(series.t[0])
    second = float(series.t[-1]) - mid_t
    diff = second - first
    pct = None if first <= 0 else 100.0 * diff / first
    return {
        "first_half_seconds": first,
        "second_half_seconds": second,
        "difference_seconds": diff,
        "difference_pct": pct,
        "split_type": "negative" if diff < 0 else "positive" if diff > 0 else "even",
    }


def series_from_constant_speed(distance_m: float, speed_mps: float, dt: float = 1.0, hr: float = 140.0) -> RecordSeries:
    duration = distance_m / speed_mps
    times = np.arange(0.0, duration + 1e-9, dt)
    if times[-1] < duration:
        times = np.append(times, duration)
    dist = np.minimum(times * speed_mps, distance_m)
    n = len(times)
    series = RecordSeries(
        t=times,
        dist=dist,
        hr=np.full(n, hr),
        speed=np.full(n, speed_mps),
        altitude=np.full(n, 100.0),
        latitude=np.full(n, 59.9),
        longitude=np.full(n, 10.7),
        timestamps=list(times),
        distance_source="SYNTHETIC",
        sample_count=n,
        median_dt_s=dt,
        gps_point_count=n,
    )
    _attach_prefixes(series)
    return series


def series_from_kilometer_times(km_seconds: list[float], hr: float = 150.0) -> RecordSeries:
    times = [0.0]
    dists = [0.0]
    elapsed = 0.0
    dist = 0.0
    for seconds in km_seconds:
        elapsed += seconds
        dist += 1000.0
        times.append(elapsed)
        dists.append(dist)
    n = len(times)
    t = np.array(times, dtype=float)
    d = np.array(dists, dtype=float)
    speed = np.zeros(n)
    for i in range(1, n):
        speed[i] = 1000.0 / km_seconds[i - 1]
    speed[0] = speed[1]
    series = RecordSeries(
        t=t,
        dist=d,
        hr=np.full(n, hr),
        speed=speed,
        altitude=np.full(n, 50.0),
        latitude=np.full(n, 59.9),
        longitude=np.full(n, 10.7),
        timestamps=list(t),
        distance_source="SYNTHETIC",
        sample_count=n,
        median_dt_s=float(np.median(np.diff(t))),
        gps_point_count=n,
    )
    _attach_prefixes(series)
    return series
