"""Regresjonstester for bekreftede matematiske feil i rekordberegningene."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

import numpy as np

from app.services.records.record_engine import PRIOR_PAUSE_LIMIT_S, extract_activity_candidates
from app.services.records.record_math import (
    _attach_prefixes,
    best_distance_effort,
    best_hr_capped_distance,
    effort_after_distance,
    effort_after_duration,
    hr_coverage_metrics,
    lowest_hr_at_speed,
    pause_seconds,
    series_from_constant_speed,
    time_at_distance,
    time_weighted_hr,
)
from app.services.records.record_quality import assess_candidate

_REFERENCE_PATH = Path(__file__).resolve().parent / "reference" / "record_math_reference.py"
_SPEC = importlib.util.spec_from_file_location("record_math_reference", _REFERENCE_PATH)
reference = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(reference)


def _rebuild(series):
    series.speed = np.gradient(series.dist, series.t, edge_order=1)
    _attach_prefixes(series)
    return series


def _series_with_pauses(segments):
    """segments: list of ('run', meters, speed) eller ('pause', seconds)."""
    t = [0.0]
    dist = [0.0]
    elapsed = 0.0
    distance = 0.0
    for kind, *rest in segments:
        if kind == "pause":
            for _ in range(int(rest[0])):
                elapsed += 1.0
                t.append(elapsed)
                dist.append(distance)
        else:
            meters, speed = rest
            target = distance + meters
            while distance + 1e-9 < target:
                elapsed += 1.0
                distance = min(target, distance + speed)
                t.append(elapsed)
                dist.append(distance)
    series = series_from_constant_speed(1000, 4, 1)
    series.t = np.array(t, dtype=float)
    series.dist = np.array(dist, dtype=float)
    series.hr = np.full(len(t), 140.0)
    series.altitude = np.full(len(t), 100.0)
    series.latitude = np.full(len(t), 59.9)
    series.longitude = np.full(len(t), 10.7)
    series.sample_count = len(t)
    series.median_dt_s = 1.0
    return _rebuild(series)


def _prior_fixture():
    series = series_from_constant_speed(3500, 1, 1)
    series.dist = np.interp(
        series.t,
        [0, 2000, 3000, 3200, 3500],
        [0, 5000, 7500, 7500, 8500],
    )
    return _rebuild(series)


def _boundary_fixture():
    series = series_from_constant_speed(2400, 3, 1)
    series.dist = np.interp(series.t, [0, 200, 800], [0, 1001, 2201])
    return _rebuild(series)


def _frame_from_series(series):
    import pandas as pd

    return pd.DataFrame({
        "timestamp": pd.to_datetime(series.t, unit="s", utc=True),
        "distance": series.dist,
        "speed": series.speed,
        "heart_rate": series.hr,
        "altitude": series.altitude,
        "latitude": series.latitude,
        "longitude": series.longitude,
    })


class PriorLoadTests(unittest.TestCase):
    def test_actual_prior_load_uses_record_window_start(self):
        series = _prior_fixture()
        result = effort_after_distance(series, 5000, 1000)
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result["start_elapsed_s"], 3200, places=6)
        self.assertAlmostEqual(result["end_elapsed_s"], 3500, places=6)
        self.assertAlmostEqual(result["elapsed_seconds"], 300, places=6)
        self.assertAlmostEqual(result["start_distance_m"], 7500, places=6)
        self.assertAlmostEqual(result["end_distance_m"], 8500, places=6)
        self.assertAlmostEqual(result["minimum_prior_distance_m"], 5000, places=6)
        self.assertAlmostEqual(result["actual_prior_distance_m"], 7500, places=6)
        self.assertAlmostEqual(result["actual_prior_elapsed_s"], 3200, places=6)
        self.assertAlmostEqual(result["actual_prior_pause_s"], 200, places=6)
        self.assertAlmostEqual(result["prior_distance_m"], 7500, places=6)
        self.assertAlmostEqual(result["prior_elapsed_s"], 3200, places=6)
        self.assertAlmostEqual(result["prior_pause_seconds"], 200, places=6)
        self.assertAlmostEqual(result["actual_prior_moving_s"], 3000, places=6)

    def test_pause_before_minimum_is_included_in_actual_prior_load(self):
        series = _series_with_pauses([
            ("run", 1000, 4),
            ("pause", 40),
            ("run", 7000, 4),
        ])
        result = effort_after_distance(series, 5000, 1000)
        self.assertGreaterEqual(result["prior_pause_seconds"], 40 - 1e-6)
        self.assertAlmostEqual(result["minimum_prior_distance_m"], 5000, places=6)
        self.assertGreaterEqual(result["prior_distance_m"], 5000 - 1e-6)

    def test_pause_after_minimum_before_window_counts(self):
        series = _prior_fixture()
        result = effort_after_distance(series, 5000, 1000)
        self.assertAlmostEqual(result["prior_pause_seconds"], 200, places=6)
        minimum_t = time_at_distance(series, 5000, arrival="first")
        self.assertAlmostEqual(pause_seconds(series, 0, minimum_t), 0, places=6)

    def test_pause_immediately_before_record_window(self):
        series = _series_with_pauses([
            ("run", 5000, 4),
            ("run", 1000, 3),
            ("pause", 30),
            ("run", 1000, 5),
        ])
        result = effort_after_distance(series, 5000, 1000)
        self.assertAlmostEqual(result["start_distance_m"], 6000, places=3)
        self.assertGreaterEqual(result["prior_pause_seconds"], 30 - 1e-6)

    def test_multiple_pauses_accumulate(self):
        series = _series_with_pauses([
            ("run", 1000, 4),
            ("pause", 25),
            ("run", 4000, 4),
            ("pause", 15),
            ("run", 1000, 5),
        ])
        result = effort_after_distance(series, 5000, 1000)
        self.assertGreaterEqual(result["prior_pause_seconds"], 40 - 1e-3)

    def test_pause_inside_record_window(self):
        series = _series_with_pauses([
            ("run", 5500, 5),
            ("pause", 20),
            ("run", 500, 5),
        ])
        result = effort_after_distance(series, 5000, 1000)
        self.assertAlmostEqual(result["start_distance_m"], 5000, places=3)
        self.assertGreaterEqual(result["pause_seconds"], 20 - 1e-6)
        self.assertLess(result["prior_pause_seconds"], 1)

    def test_no_pauses(self):
        series = series_from_constant_speed(8000, 4, 1)
        result = effort_after_distance(series, 5000, 1000)
        self.assertAlmostEqual(result["prior_pause_seconds"], 0, places=6)
        self.assertAlmostEqual(result["prior_distance_m"], result["start_distance_m"], places=6)
        self.assertGreaterEqual(result["prior_distance_m"], 5000 - 1e-6)

    def test_duration_prior_uses_actual_window_start(self):
        series = _series_with_pauses([
            ("run", 800, 4),
            ("pause", 50),
            ("run", 3200, 4),
        ])
        result = effort_after_duration(series, 100, 1000)
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result["minimum_prior_duration_s"], 100, places=6)
        self.assertGreaterEqual(result["start_elapsed_s"], 100 - 1e-6)
        self.assertAlmostEqual(result["prior_elapsed_s"], result["start_elapsed_s"] - series.t[0], places=6)
        self.assertGreaterEqual(result["prior_elapsed_s"], 100 - 1e-6)
        self.assertGreaterEqual(result["prior_pause_seconds"], 50 - 1e-6)

    def test_nonzero_start_time_and_distance(self):
        series = series_from_constant_speed(8000, 4, 1)
        series.t = series.t + 15
        series.dist = series.dist + 250
        _rebuild(series)
        result = effort_after_distance(series, 5000, 1000)
        self.assertAlmostEqual(result["prior_distance_m"], result["start_distance_m"] - 250, places=6)
        self.assertAlmostEqual(result["prior_elapsed_s"], result["start_elapsed_s"] - 15, places=6)
        self.assertGreaterEqual(result["start_distance_m"], 5250 - 1e-6)

    def test_continuous_search_skips_long_prior_pause(self):
        # 5 km rolig, kort pause, 1 km, lang pause, rask 1 km.
        t = [0.0]
        dist = [0.0]
        speed = [4.0]
        elapsed = 0.0
        distance = 0.0

        def run_until(target, spd):
            nonlocal elapsed, distance
            while distance + 1e-9 < target:
                elapsed += 1
                distance = min(target, distance + spd)
                t.append(elapsed)
                dist.append(distance)
                speed.append(spd)

        def pause(seconds):
            nonlocal elapsed
            for _ in range(seconds):
                elapsed += 1
                t.append(elapsed)
                dist.append(distance)
                speed.append(0.0)

        run_until(5000, 4.0)
        pause(20)
        run_until(6000, 3.0)
        pause(180)
        run_until(7000, 5.0)
        series = series_from_constant_speed(1000, 4, 1)
        series.t = np.array(t, dtype=float)
        series.dist = np.array(dist, dtype=float)
        series.speed = np.array(speed, dtype=float)
        series.hr = np.full(len(t), 140.0)
        series.altitude = np.full(len(t), 100.0)
        series.latitude = np.full(len(t), 59.9)
        series.longitude = np.full(len(t), 10.7)
        series.sample_count = len(t)
        series.median_dt_s = 1.0
        _attach_prefixes(series)
        fastest = effort_after_distance(series, 5000, 1000)
        continuous = effort_after_distance(series, 5000, 1000, max_prior_pause_s=PRIOR_PAUSE_LIMIT_S)
        self.assertGreater(fastest["prior_pause_seconds"], PRIOR_PAUSE_LIMIT_S)
        self.assertIsNotNone(continuous)
        self.assertLessEqual(continuous["prior_pause_seconds"], PRIOR_PAUSE_LIMIT_S)
        self.assertGreater(continuous["elapsed_seconds"], fastest["elapsed_seconds"] - 1e-9)
        extracted = extract_activity_candidates(
            _frame_from_series(series),
            activity_type="running",
            activity_distance_m=7000,
        )
        chosen = next(item for item in extracted["candidates"] if item["record_definition_id"] == "dur_1k_after_5k")
        self.assertTrue(chosen["effort"]["continuous_load"])
        self.assertLessEqual(chosen["effort"]["prior_pause_seconds"], PRIOR_PAUSE_LIMIT_S)

    def test_pause_inside_window_is_not_continuous_record(self):
        series = _series_with_pauses([
            ("run", 5000, 4),
            ("pause", 40),
            ("run", 200, 4),
            ("pause", 200),
            ("run", 3000, 5),
        ])
        fastest = effort_after_duration(series, 1800, 1000)
        continuous = effort_after_duration(
            series,
            1800,
            1000,
            max_prior_pause_s=PRIOR_PAUSE_LIMIT_S,
            max_window_pause_s=20,
        )
        self.assertIsNotNone(fastest)
        self.assertTrue(continuous is None or continuous["pause_seconds"] <= 20 + 1e-6)
        extracted = extract_activity_candidates(
            _frame_from_series(series),
            activity_type="running",
            activity_distance_m=float(series.dist[-1]),
        )
        chosen = next(item for item in extracted["candidates"] if item["record_definition_id"] == "dur_1k_after_30min")
        if chosen["effort"].get("continuous_load"):
            self.assertLessEqual(chosen["effort"]["pause_seconds"], 20 + 1e-6)
        else:
            self.assertEqual(chosen["quality"]["quality_status"], "REVIEW_REQUIRED")


class DomainBoundTests(unittest.TestCase):
    def test_effort_after_distance_includes_exact_minimum_start(self):
        series = _boundary_fixture()
        result = effort_after_distance(series, 1000, 1000)
        expected = time_at_distance(series, 2000) - time_at_distance(series, 1000)
        self.assertAlmostEqual(expected, 499.6998001998, places=9)
        self.assertAlmostEqual(result["start_distance_m"], 1000, places=6)
        self.assertAlmostEqual(result["elapsed_seconds"], expected, places=6)

    def test_best_distance_effort_keeps_interpolated_optimum(self):
        series = _boundary_fixture()
        result = best_distance_effort(series, 1000)
        reference_best = reference.best_distance_effort(series.t, series.dist, 1000, step_m=0.5)
        self.assertAlmostEqual(result["elapsed_seconds"], reference_best["elapsed_seconds"], delta=0.3)

    def test_duration_and_hr_searches_see_domain_bounds(self):
        series = _boundary_fixture()
        capped = best_hr_capped_distance(series, 1000, 180)
        self.assertIsNotNone(capped)
        self.assertGreaterEqual(capped["start_distance_m"], series.dist[0] - 1e-6)
        low = lowest_hr_at_speed(series, 1000, 10.0, tolerance_kmh=8.0)
        self.assertIsNotNone(low)


class HeartRateMathTests(unittest.TestCase):
    def test_linear_partial_windows_on_constant_speed_fixture(self):
        series = series_from_constant_speed(30, 3, 10)
        series.hr = np.array([140.0, 160.0])
        _attach_prefixes(series)
        first = time_weighted_hr(series, 0, 5)
        second = time_weighted_hr(series, 5, 10)
        whole = time_weighted_hr(series, 0, 10)
        self.assertAlmostEqual(first[0], 145.0, places=6)
        self.assertAlmostEqual(second[0], 155.0, places=6)
        self.assertAlmostEqual(whole[0], 150.0, places=6)
        ref_first, _coverage = reference.window_hr(series.t, series.hr, 0, 5, series.hr_max_gap_s)
        self.assertAlmostEqual(ref_first, 145.0, places=6)

    def test_alternating_missing_hr_separates_observed_and_interpolated_coverage(self):
        series = series_from_constant_speed(3600, 3, 1)
        series.hr[1::2] = np.nan
        _attach_prefixes(series)
        metrics = hr_coverage_metrics(series, 0, 1200)
        self.assertAlmostEqual(metrics["average_hr"], 140.0, places=6)
        self.assertLess(metrics["observed_sample_ratio"], 0.6)
        self.assertLess(metrics["observed_time_coverage"], 0.05)
        self.assertGreater(metrics["interpolated_time_coverage"], 0.9)
        self.assertGreater(metrics["effective_time_coverage"], 0.99)
        quality = assess_candidate(
            series,
            {
                "average_hr": metrics["average_hr"],
                "maximum_hr": 140.0,
                "minimum_hr": 140.0,
                "hr_coverage": metrics["hr_coverage"],
                "effective_time_coverage": metrics["effective_time_coverage"],
                "observed_sample_ratio": metrics["observed_sample_ratio"],
                "interpolated_time_coverage": metrics["interpolated_time_coverage"],
                "longest_missing_gap_s": metrics["longest_missing_gap_s"],
                "average_speed_mps": 3.0,
                "pause_seconds": 0.0,
            },
            activity_type="running",
            activity_distance_m=3600,
            definition={"category": "heart_rate_cap", "distance_m": 1000},
        )
        self.assertEqual(quality["quality_status"], "REVIEW_REQUIRED")
        self.assertIn("HR_OBSERVED_COVERAGE_LOW", quality["quality_flags"])

    def test_gap_lengths_and_edge_cases(self):
        def metrics_for(missing_slice=None, hr_fill=140.0, times=None):
            series = series_from_constant_speed(1200, 3, 1)
            if times is not None:
                series.t = np.array(times, dtype=float)
                series.dist = np.minimum(series.t * 3, 1200)
                series.hr = np.full(len(series.t), hr_fill)
                series.speed = np.full(len(series.t), 3.0)
                series.sample_count = len(series.t)
                series.median_dt_s = float(np.median(np.diff(series.t)))
            series.hr = series.hr.astype(float)
            if missing_slice is not None:
                series.hr[missing_slice] = np.nan
            _attach_prefixes(series)
            return hr_coverage_metrics(series, float(series.t[0]), float(series.t[-1]))

        ten = metrics_for(slice(50, 60))
        self.assertGreaterEqual(ten["longest_missing_gap_s"], 10)
        self.assertGreater(ten["effective_time_coverage"], 0.9)

        sixty = metrics_for(slice(50, 110))
        self.assertGreaterEqual(sixty["longest_missing_gap_s"], 60)
        self.assertLess(sixty["effective_time_coverage"], 0.9)

        five_min = metrics_for(slice(20, 320))
        self.assertGreaterEqual(five_min["longest_missing_gap_s"], 300)
        self.assertLess(five_min["effective_time_coverage"], 0.5)

        one = series_from_constant_speed(30, 3, 1)
        one.hr[:] = np.nan
        one.hr[5] = 150
        _attach_prefixes(one)
        one_metrics = hr_coverage_metrics(one, 0, float(one.t[-1]))
        self.assertIsNone(one_metrics["average_hr"])
        self.assertEqual(one_metrics["effective_time_coverage"], 0.0)

        none = series_from_constant_speed(30, 3, 1)
        none.hr[:] = np.nan
        _attach_prefixes(none)
        none_metrics = hr_coverage_metrics(none, 0, float(none.t[-1]))
        self.assertIsNone(none_metrics["average_hr"])
        self.assertAlmostEqual(none_metrics["longest_missing_gap_s"], float(none.t[-1]), places=6)

        edges = series_from_constant_speed(30, 3, 1)
        edges.hr[0] = np.nan
        edges.hr[-1] = np.nan
        _attach_prefixes(edges)
        edge_metrics = hr_coverage_metrics(edges, 0, float(edges.t[-1]))
        self.assertGreater(edge_metrics["longest_missing_gap_s"], 0)
        self.assertLess(edge_metrics["effective_time_coverage"], 1.0)

        irregular = metrics_for(times=[0, 1, 2, 4, 7, 8, 12, 15, 20])
        self.assertGreater(irregular["effective_time_coverage"], 0.9)


class ReferenceSweepTests(unittest.TestCase):
    def test_thousand_deterministic_small_series(self):
        rng = np.random.default_rng(711911)
        checked = 0
        for case in range(1000):
            n = int(rng.integers(12, 28))
            dt = rng.uniform(0.8, 1.6, size=n - 1)
            t = np.concatenate([[0.0], np.cumsum(dt)])
            mode = case % 4
            if mode == 0:
                speed = np.full(n, 3.0)
            elif mode == 1:
                speed = np.linspace(2.2, 4.2, n)
            elif mode == 2:
                speed = np.linspace(4.2, 2.2, n)
            else:
                speed = rng.uniform(2.0, 4.5, size=n)
            if case % 5 == 0:
                speed[n // 2] = 0.0
            dist = np.zeros(n)
            for i in range(1, n):
                dist[i] = dist[i - 1] + max(speed[i - 1], 0.0) * (t[i] - t[i - 1])
            hr = 140 + 8 * np.sin(np.linspace(0, 3, n))
            if case % 7 == 0:
                hr[3] = np.nan
            if dist[-1] < 16:
                continue
            target = 8.0
            series = series_from_constant_speed(max(target + 1, 20), 3, 1)
            series.t = t
            series.dist = dist
            series.speed = speed
            series.hr = hr
            series.sample_count = n
            series.median_dt_s = float(np.median(np.diff(t)))
            series.altitude = np.full(n, 10.0)
            series.latitude = np.full(n, 59.9)
            series.longitude = np.full(n, 10.7)
            _attach_prefixes(series)
            produced = best_distance_effort(series, target)
            expected = reference.best_distance_effort(t, dist, target, step_m=0.25)
            self.assertIsNotNone(produced)
            self.assertIsNotNone(expected)
            # Rutenettet er 0,25 m. Ved laveste fart 2 m/s er tidsoppløsningen 0,125 s.
            self.assertAlmostEqual(produced["elapsed_seconds"], expected["elapsed_seconds"], delta=0.2)
            coverage = hr_coverage_metrics(series, float(t[0]), float(t[-1]))
            ref_avg, ref_cov = reference.window_hr(t, hr, float(t[0]), float(t[-1]), series.hr_max_gap_s)
            if ref_avg is None:
                self.assertIsNone(coverage["average_hr"])
            else:
                self.assertAlmostEqual(coverage["average_hr"], ref_avg, places=5)
                self.assertAlmostEqual(coverage["effective_time_coverage"], ref_cov, places=5)
            checked += 1
        self.assertGreaterEqual(checked, 1000)
