"""Matematiske egenskaper for tidsvektet puls."""

from __future__ import annotations

import unittest

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.records.record_math import best_hr_capped_distance, hr_coverage_metrics, time_weighted_hr
from tests.property.series_builders import series_from_arrays
from tests.reference.heart_rate_reference import interpolated_hr_bounds, window_hr

SETTINGS = settings(max_examples=20, deadline=None, derandomize=True)
TOLERANCE = 1e-6


def _series(hr, dt=1.0):
    t = np.arange(0, len(hr) * dt, dt, dtype=float)
    dist = t * 3.0
    return series_from_arrays(t, dist, hr=np.asarray(hr, dtype=float))


class HeartRatePropertyTests(unittest.TestCase):
    def test_constant_hr_is_independent_of_sampling(self):
        dense = _series(np.full(21, 150.0), 1.0)
        coarse = _series(np.full(11, 150.0), 2.0)
        first = time_weighted_hr(dense, 0.0, 20.0)
        second = time_weighted_hr(coarse, 0.0, 20.0)
        self.assertAlmostEqual(first[0], 150.0, places=6)
        self.assertAlmostEqual(second[0], 150.0, places=6)

    def test_partial_interval_uses_analytic_integral(self):
        series = _series([100.0, 120.0], 10.0)
        average, _max_hr, coverage = time_weighted_hr(series, 2.5, 7.5)
        expected, covered, integral = window_hr(series.t, series.hr, 2.5, 7.5, series.hr_max_gap_s)
        self.assertAlmostEqual(average, expected, places=6)
        self.assertAlmostEqual(average, 110.0, places=6)
        self.assertAlmostEqual(coverage, 1.0, places=6)
        self.assertAlmostEqual(integral / covered, expected, places=6)

    def test_missing_hr_gives_null_average_and_zero_coverage(self):
        series = _series(np.full(12, np.nan))
        metrics = hr_coverage_metrics(series, 0.0, 10.0)
        self.assertIsNone(metrics["average_hr"])
        self.assertEqual(metrics["effective_time_coverage"], 0.0)
        self.assertEqual(metrics["observed_time_coverage"], 0.0)

    def test_invalid_sensor_break_is_not_full_coverage(self):
        hr = np.array([140.0, 142.0, 0.0, 0.0, 0.0, 145.0])
        series = _series(hr, 10.0)
        metrics = hr_coverage_metrics(series, 0.0, 50.0)
        self.assertLess(metrics["observed_time_coverage"], 1.0)
        self.assertLess(metrics["effective_time_coverage"], 1.0)

    def test_average_stays_unrounded(self):
        series = _series([140.2, 140.8, 141.1])
        average, _max_hr, _coverage = time_weighted_hr(series, 0.0, 2.0)
        self.assertNotEqual(average, round(average))

    def test_cap_rejects_excess_of_one_hundredth(self):
        series = _series(np.full(40, 150.01))
        self.assertIsNone(best_hr_capped_distance(series, 60.0, 150.0))
        accepted = best_hr_capped_distance(series, 60.0, 150.01)
        self.assertIsNotNone(accepted)

    def test_higher_cap_cannot_worsen_time(self):
        hr = np.linspace(140.0, 160.0, 80)
        series = _series(hr)
        strict = best_hr_capped_distance(series, 90.0, 148.0)
        loose = best_hr_capped_distance(series, 90.0, 155.0)
        if strict is not None and loose is not None:
            self.assertLessEqual(loose["elapsed_seconds"], strict["elapsed_seconds"] + 1e-4)

    @given(st.lists(st.floats(110.0, 170.0, allow_nan=False, allow_infinity=False), min_size=6, max_size=18))
    @SETTINGS
    def test_window_average_stays_inside_interpolated_bounds(self, values):
        series = _series(values)
        start, end = 0.5, float(series.t[-1] - 0.5)
        average, _max_hr, coverage = time_weighted_hr(series, start, end)
        low, high = interpolated_hr_bounds(series.t, series.hr, start, end, series.hr_max_gap_s)
        self.assertGreaterEqual(coverage, 0.0)
        self.assertLessEqual(coverage, 1.0 + TOLERANCE)
        self.assertIsNotNone(average)
        self.assertGreaterEqual(average + 1e-6, low)
        self.assertLessEqual(average - 1e-6, high)

    def test_integrals_add_over_adjacent_windows(self):
        series = _series([120.0, 130.0, 140.0, 150.0, 145.0])
        first = window_hr(series.t, series.hr, 0.0, 2.0, 15.0)
        second = window_hr(series.t, series.hr, 2.0, 4.0, 15.0)
        whole = window_hr(series.t, series.hr, 0.0, 4.0, 15.0)
        self.assertAlmostEqual(first[2] + second[2], whole[2], places=6)
        self.assertAlmostEqual(first[1] + second[1], whole[1], places=6)
        weighted = (first[0] * first[1] + second[0] * second[1]) / whole[1]
        self.assertAlmostEqual(weighted, whole[0], places=6)
        produced = time_weighted_hr(series, 0.0, 4.0)
        self.assertAlmostEqual(produced[0], whole[0], places=6)
