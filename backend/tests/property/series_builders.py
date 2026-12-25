"""Syntetiske tidsserier for property-tester. Fasiten kommer ikke fra produksjonskode."""

from __future__ import annotations

import numpy as np
from hypothesis import strategies as st

from app.services.records.record_math import RecordSeries, _attach_prefixes, series_from_constant_speed


def series_from_arrays(t, dist, hr=None, speed=None) -> RecordSeries:
    t = np.asarray(t, dtype=float)
    dist = np.asarray(dist, dtype=float)
    n = len(t)
    series = series_from_constant_speed(max(float(dist[-1] - dist[0]), 1.0), 3.0, 1.0)
    series.t = t
    series.dist = dist
    series.hr = np.full(n, 140.0) if hr is None else np.asarray(hr, dtype=float)
    if len(series.hr) != n:
        series.hr = np.full(n, np.nan)
    series.speed = np.gradient(dist, t, edge_order=1) if speed is None else np.asarray(speed, dtype=float)
    series.altitude = np.full(n, 100.0)
    series.latitude = np.full(n, 59.9)
    series.longitude = np.full(n, 10.7)
    series.timestamps = list(t)
    series.sample_count = n
    series.median_dt_s = float(np.median(np.diff(t))) if n > 1 else 1.0
    series.gps_point_count = n
    _attach_prefixes(series)
    return series


def historical_activity(rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    t = np.arange(0, 2401, 10, dtype=float)
    dist = np.r_[0.0, np.cumsum(10 * rng.uniform(2.5, 4.5, 240))]
    return t, dist


def boundary_series() -> RecordSeries:
    series = series_from_constant_speed(2400, 1, 7)
    series.dist = np.interp(series.t, [0, 1806, 2400], [0, 7224, 8412])
    series.speed = np.gradient(series.dist)
    _attach_prefixes(series)
    return series


@st.composite
def increasing_series(draw, min_points=8, max_points=36):
    n = draw(st.integers(min_points, max_points))
    dts = draw(st.lists(st.floats(0.5, 8.0, allow_nan=False, allow_infinity=False), min_size=n - 1, max_size=n - 1))
    speeds = draw(st.lists(st.floats(2.0, 5.5, allow_nan=False, allow_infinity=False), min_size=n - 1, max_size=n - 1))
    t = np.concatenate([[0.0], np.cumsum(dts)])
    dist = np.concatenate([[0.0], np.cumsum(np.array(dts) * np.array(speeds))])
    return series_from_arrays(t, dist)


@st.composite
def plateau_series(draw):
    base = draw(increasing_series())
    if len(base.t) < 6:
        return base
    mid = len(base.t) // 2
    dist = base.dist.copy()
    hold = dist[mid]
    dist[mid:mid + 2] = hold
    dist[mid + 2:] = dist[mid + 2:] - (base.dist[mid + 2] - hold) + (base.dist[mid + 1] - hold)
    dist = np.maximum.accumulate(dist)
    return series_from_arrays(base.t, dist, hr=base.hr)


@st.composite
def invalid_series(draw):
    kind = draw(st.sampled_from(["time_backwards", "negative_speed_span", "too_short"]))
    if kind == "too_short":
        return series_from_arrays([0.0, 1.0], [0.0, 0.2])
    if kind == "time_backwards":
        return {"t": np.array([0.0, 2.0, 1.0]), "dist": np.array([0.0, 4.0, 6.0])}
    return {"t": np.array([0.0, 1.0, 2.0]), "dist": np.array([0.0, -1.0, -2.0])}


finite_hr = st.floats(90.0, 180.0, allow_nan=False, allow_infinity=False)
distance_target = st.floats(50.0, 800.0, allow_nan=False, allow_infinity=False)
