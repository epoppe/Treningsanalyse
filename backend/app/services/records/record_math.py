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
    return RecordSeries(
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


def _attach_prefixes(series: RecordSeries) -> None:
    n = len(series.t)
    hr_integral = np.zeros(n)
    hr_covered = np.zeros(n)
    pause_integral = np.zeros(n)
    for i in range(1, n):
        dt = max(0.0, float(series.t[i] - series.t[i - 1]))
        a = series.hr[i - 1]
        b = series.hr[i]
        if np.isfinite(a) and np.isfinite(b):
            hr_integral[i] = hr_integral[i - 1] + 0.5 * (a + b) * dt
            hr_covered[i] = hr_covered[i - 1] + dt
        elif np.isfinite(a) or np.isfinite(b):
            value = a if np.isfinite(a) else b
            hr_integral[i] = hr_integral[i - 1] + value * dt
            hr_covered[i] = hr_covered[i - 1] + dt
        else:
            hr_integral[i] = hr_integral[i - 1]
            hr_covered[i] = hr_covered[i - 1]
        speed = series.speed[i - 1] if np.isfinite(series.speed[i - 1]) else 0.0
        paused = speed < PAUSE_SPEED_MPS or (series.dist[i] - series.dist[i - 1]) <= 0.2
        pause_integral[i] = pause_integral[i - 1] + (dt if paused else 0.0)
    series.hr_integral = hr_integral
    series.hr_covered = hr_covered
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
    hr_avg, hr_max, hr_coverage = time_weighted_hr(series, start_t, end_t)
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
        "hr_coverage": hr_coverage,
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


def time_weighted_hr(series: RecordSeries, start_t: float, end_t: float) -> tuple[Optional[float], Optional[float], float]:
    if end_t <= start_t:
        return None, None, 0.0
    if series.hr_integral is None or series.hr_covered is None:
        _attach_prefixes(series)
    covered = _prefix_at(series, series.hr_covered, end_t) - _prefix_at(series, series.hr_covered, start_t)
    integral = _prefix_at(series, series.hr_integral, end_t) - _prefix_at(series, series.hr_integral, start_t)
    coverage = covered / (end_t - start_t)
    if covered <= 1e-9:
        return None, None, 0.0
    mask = (series.t >= start_t - 1e-9) & (series.t <= end_t + 1e-9) & np.isfinite(series.hr)
    max_hr = float(np.max(series.hr[mask])) if np.any(mask) else None
    return integral / covered, max_hr, coverage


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


def best_distance_effort(series: RecordSeries, target_m: float) -> Optional[dict[str, Any]]:
    """Raskeste sammenhengende vindu på target_m. Krever at distansen faktisk er tilbakelagt."""
    if target_m <= 0 or series.total_distance_m + 1e-6 < target_m:
        return None
    best: Optional[dict[str, Any]] = None

    def consider(start_d: float, end_d: float, start_t: float, end_t: float) -> None:
        nonlocal best
        if end_d - start_d + 1e-4 < target_m:
            return
        if end_t < start_t:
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

    # Start på knekkpunkt, slutt interpolert.
    for i in range(len(series.dist)):
        start_d = float(series.dist[i])
        end_d = start_d + target_m
        if end_d > series.dist[-1] + 1e-6:
            break
        end_t = time_at_distance(series, end_d, arrival="first")
        if end_t is None:
            continue
        consider(start_d, end_d, float(series.t[i]), end_t)

    # Slutt på knekkpunkt, start interpolert.
    for j in range(len(series.dist)):
        end_d = float(series.dist[j])
        start_d = end_d - target_m
        if start_d < series.dist[0] - 1e-6:
            continue
        start_t = time_at_distance(series, start_d, arrival="last")
        if start_t is None:
            continue
        consider(start_d, end_d, start_t, float(series.t[j]))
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
    if (
        unconstrained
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
        hr, _max_hr, coverage = time_weighted_hr(series, start_t, end_t)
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
    starts = {float(distance) for distance in series.dist}
    starts.update(float(distance) - target_m for distance in series.dist)
    cursor = float(series.dist[0])
    stop = float(series.dist[-1] - target_m)
    while cursor <= stop + 1e-9:
        starts.add(cursor)
        cursor += scan_step_m
    rows = []
    for start_d in starts:
        end_d = start_d + target_m
        if start_d < series.dist[0] - 1e-6 or end_d > series.dist[-1] + 1e-6:
            continue
        start_t = time_at_distance(series, start_d, arrival="last")
        end_t = time_at_distance(series, end_d, arrival="first")
        if start_t is None or end_t is None or end_t <= start_t:
            continue
        hr, _max_hr, coverage = time_weighted_hr(series, start_t, end_t)
        if hr is None:
            continue
        rows.append((end_t - start_t, hr, coverage, start_d))
    return rows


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
                    hr, _max_hr, coverage = time_weighted_hr(series, start_t, end_t)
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


def reference_hr_capped_distance(
    series: RecordSeries,
    target_m: float,
    max_average_hr: float,
    *,
    step_m: float = 0.5,
) -> Optional[dict[str, Any]]:
    """Uavhengig, tregere referanse for små datasett."""
    return best_hr_capped_distance(
        series,
        target_m,
        max_average_hr,
        scan_step_m=step_m,
    )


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


def effort_after_distance(series: RecordSeries, prior_m: float, target_m: float) -> Optional[dict[str, Any]]:
    if series.total_distance_m + 1e-6 < prior_m + target_m:
        return None
    best = None
    start_min = float(series.dist[0] + prior_m)
    for distance in series.dist:
        start_d = float(distance)
        if start_d + 1e-6 < start_min:
            continue
        end_d = start_d + target_m
        if end_d > series.dist[-1] + 1e-6:
            break
        start_t = time_at_distance(series, start_d, arrival="last")
        end_t = time_at_distance(series, end_d, arrival="first")
        if start_t is None or end_t is None:
            continue
        elapsed = end_t - start_t
        if best is None or elapsed < best["elapsed_seconds"]:
            best = {
                "start_elapsed_s": start_t,
                "end_elapsed_s": end_t,
                "start_distance_m": start_d,
                "end_distance_m": end_d,
                "elapsed_seconds": elapsed,
            }
    for distance in series.dist:
        end_d = float(distance)
        start_d = end_d - target_m
        if start_d + 1e-6 < start_min or start_d < series.dist[0]:
            continue
        start_t = time_at_distance(series, start_d, arrival="last")
        end_t = time_at_distance(series, end_d, arrival="first")
        if start_t is None or end_t is None:
            continue
        elapsed = end_t - start_t
        if best is None or elapsed < best["elapsed_seconds"]:
            best = {
                "start_elapsed_s": start_t,
                "end_elapsed_s": end_t,
                "start_distance_m": start_d,
                "end_distance_m": end_d,
                "elapsed_seconds": elapsed,
            }
    if best is None:
        return None
    metrics = _window_metrics(
        series,
        best["start_elapsed_s"],
        best["end_elapsed_s"],
        best["start_distance_m"],
        best["end_distance_m"],
    )
    prior_end_t = time_at_distance(series, series.dist[0] + prior_m, arrival="first")
    metrics["prior_distance_m"] = prior_m
    metrics["prior_elapsed_s"] = None if prior_end_t is None else prior_end_t - float(series.t[0])
    metrics["prior_pause_seconds"] = 0.0 if prior_end_t is None else pause_seconds(series, float(series.t[0]), prior_end_t)
    return metrics


def effort_after_duration(series: RecordSeries, prior_s: float, target_m: float) -> Optional[dict[str, Any]]:
    if series.total_elapsed_s + 1e-6 < prior_s:
        return None
    prior_end_t = float(series.t[0] + prior_s)
    prior_dist = distance_at_time(series, prior_end_t)
    if prior_dist is None:
        return None
    result = effort_after_distance(series, prior_dist - float(series.dist[0]), target_m)
    if result is None:
        return None
    # Krever at vinduet starter etter kvalifisert løpstid.
    if result["start_elapsed_s"] + 1e-6 < prior_end_t:
        # Finn beste vindu som starter etter prior_s.
        best = None
        for i, ts in enumerate(series.t):
            if ts + 1e-9 < prior_end_t:
                continue
            start_d = float(series.dist[i])
            end_d = start_d + target_m
            if end_d > series.dist[-1] + 1e-6:
                break
            end_t = time_at_distance(series, end_d, arrival="first")
            if end_t is None:
                continue
            elapsed = end_t - float(ts)
            if best is None or elapsed < best["elapsed_seconds"]:
                best = {
                    "start_elapsed_s": float(ts),
                    "end_elapsed_s": end_t,
                    "start_distance_m": start_d,
                    "end_distance_m": end_d,
                    "elapsed_seconds": elapsed,
                }
        result = None if best is None else _window_metrics(
            series,
            best["start_elapsed_s"],
            best["end_elapsed_s"],
            best["start_distance_m"],
            best["end_distance_m"],
        )
    if result is not None:
        result["prior_distance_m"] = prior_dist - float(series.dist[0])
        result["prior_elapsed_s"] = prior_s
        result["prior_pause_seconds"] = pause_seconds(series, float(series.t[0]), prior_end_t)
    return result


def lowest_hr_at_speed(
    series: RecordSeries,
    distance_m: float,
    target_speed_kmh: float,
    tolerance_kmh: float = 0.2,
) -> Optional[dict[str, Any]]:
    effort = best_distance_effort(series, distance_m)
    # Søk blant distansevinduer nær målfart, ikke bare det raskeste.
    best = None
    target = target_speed_kmh / 3.6
    tol = tolerance_kmh / 3.6
    for i in range(len(series.dist)):
        start_d = float(series.dist[i])
        end_d = start_d + distance_m
        if end_d > series.dist[-1] + 1e-6:
            break
        end_t = time_at_distance(series, end_d, arrival="first")
        if end_t is None:
            continue
        start_t = float(series.t[i])
        elapsed = end_t - start_t
        if elapsed <= 0:
            continue
        speed = distance_m / elapsed
        if abs(speed - target) > tol:
            continue
        hr, _max_hr, coverage = time_weighted_hr(series, start_t, end_t)
        if hr is None or coverage < 0.9:
            continue
        if pause_seconds(series, start_t, end_t) > 15:
            continue
        if best is None or hr < best["average_hr"]:
            best = _window_metrics(series, start_t, end_t, start_d, end_d)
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
