"""Matematiske egenskaper for distansevinduer."""

from __future__ import annotations

import unittest

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.records.record_math import best_distance_effort, series_from_constant_speed
from tests.property.series_builders import increasing_series, invalid_series, series_from_arrays
from tests.reference.distance_reference import best_distance_window

SETTINGS = settings(max_examples=25, deadline=None, derandomize=True)
TOLERANCE = 1e-6


class DistancePropertyTests(unittest.TestCase):
    def test_constant_speed_matches_distance_over_speed(self):
        series = series_from_constant_speed(2000, 4.0, 1.0)
        result = best_distance_effort(series, 400)
        self.assertAlmostEqual(result["elapsed_seconds"], 100.0, places=6)

    def test_distance_longer_than_activity_has_no_candidate(self):
        series = series_from_constant_speed(300, 3.0, 1.0)
        self.assertIsNone(best_distance_effort(series, 400))

    @given(increasing_series(), st.floats(80.0, 400.0, allow_nan=False, allow_infinity=False))
    @SETTINGS
    def test_valid_windows_are_positive_and_match_reference(self, series, target):
        if series.total_distance_m + 1e-6 < target:
            self.assertIsNone(best_distance_effort(series, target))
            return
        produced = best_distance_effort(series, target)
        expected = best_distance_window(series.t, series.dist, target)
        self.assertIsNotNone(produced)
        self.assertGreater(produced["elapsed_seconds"], 0)
        self.assertAlmostEqual(produced["elapsed_seconds"], expected["elapsed_seconds"], delta=TOLERANCE)

    @given(increasing_series())
    @SETTINGS
    def test_longer_distance_cannot_be_faster(self, series):
        short = min(200.0, series.total_distance_m * 0.4)
        long = min(series.total_distance_m, short + 80.0)
        if long <= short + 1:
            return
        first = best_distance_effort(series, short)
        second = best_distance_effort(series, long)
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertGreaterEqual(second["elapsed_seconds"] + TOLERANCE, first["elapsed_seconds"])

    @given(increasing_series(), st.floats(5.0, 40.0, allow_nan=False, allow_infinity=False))
    @SETTINGS
    def test_absolute_time_and_distance_offsets_do_not_change_interval(self, series, offset):
        target = min(250.0, series.total_distance_m * 0.5)
        base = best_distance_effort(series, target)
        shifted = series_from_arrays(series.t + offset, series.dist + 1000.0, hr=series.hr)
        moved = best_distance_effort(shifted, target)
        self.assertAlmostEqual(base["elapsed_seconds"], moved["elapsed_seconds"], delta=TOLERANCE)

    def test_extra_points_on_same_piecewise_line_keep_result(self):
        t = np.array([0.0, 10.0, 20.0, 40.0])
        dist = np.array([0.0, 40.0, 70.0, 150.0])
        dense_t = np.array([0.0, 5.0, 10.0, 15.0, 20.0, 30.0, 40.0])
        dense_d = np.interp(dense_t, t, dist)
        base = best_distance_effort(series_from_arrays(t, dist), 60)
        dense = best_distance_effort(series_from_arrays(dense_t, dense_d), 60)
        self.assertAlmostEqual(base["elapsed_seconds"], dense["elapsed_seconds"], delta=TOLERANCE)

    @given(invalid_series())
    @SETTINGS
    def test_invalid_inputs_are_not_treated_as_valid_windows(self, payload):
        if isinstance(payload, dict):
            self.assertTrue(np.any(np.diff(payload["t"]) <= 0) or np.any(payload["dist"] < 0))
            return
        self.assertIsNone(best_distance_effort(payload, 50))
