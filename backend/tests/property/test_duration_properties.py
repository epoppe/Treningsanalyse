"""Matematiske egenskaper for faste tidsvinduer."""

from __future__ import annotations

import unittest

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.records.record_math import best_duration_effort, series_from_constant_speed
from tests.property.series_builders import increasing_series, series_from_arrays
from tests.reference.duration_reference import best_duration_window

SETTINGS = settings(max_examples=25, deadline=None, derandomize=True)
TOLERANCE = 1e-6


class DurationPropertyTests(unittest.TestCase):
    def test_constant_speed_distance(self):
        series = series_from_constant_speed(2000, 4.0, 1.0)
        result = best_duration_effort(series, 50)
        self.assertAlmostEqual(result["distance_m"], 200.0, places=6)

    def test_pauses_count_in_elapsed_time(self):
        t = np.array([0.0, 10.0, 40.0, 50.0])
        dist = np.array([0.0, 40.0, 40.0, 80.0])
        series = series_from_arrays(t, dist)
        result = best_duration_effort(series, 20)
        self.assertAlmostEqual(result["elapsed_seconds"], 20.0, places=6)
        self.assertLess(result["distance_m"], 80.0)

    @given(increasing_series(), st.floats(8.0, 40.0, allow_nan=False, allow_infinity=False))
    @SETTINGS
    def test_duration_window_matches_reference(self, series, duration):
        if series.total_elapsed_s + 1e-6 < duration:
            self.assertIsNone(best_duration_effort(series, duration))
            return
        produced = best_duration_effort(series, duration)
        expected = best_duration_window(series.t, series.dist, duration)
        self.assertIsNotNone(produced)
        self.assertGreaterEqual(produced["distance_m"], -TOLERANCE)
        self.assertGreaterEqual(produced["start_elapsed_s"], series.t[0] - TOLERANCE)
        self.assertLessEqual(produced["end_elapsed_s"], series.t[-1] + TOLERANCE)
        self.assertAlmostEqual(produced["distance_m"], expected["distance_m"], delta=TOLERANCE)

    @given(increasing_series())
    @SETTINGS
    def test_longer_window_cannot_cover_less_distance(self, series):
        if series.total_elapsed_s < 30:
            return
        short = best_duration_effort(series, 10)
        long = best_duration_effort(series, 20)
        self.assertGreaterEqual(long["distance_m"] + TOLERANCE, short["distance_m"])

    @given(increasing_series(), st.floats(3.0, 20.0, allow_nan=False, allow_infinity=False))
    @SETTINGS
    def test_time_offset_and_irregular_resampling(self, series, offset):
        duration = min(15.0, series.total_elapsed_s * 0.4)
        base = best_duration_effort(series, duration)
        shifted = series_from_arrays(series.t + offset, series.dist, hr=series.hr)
        moved = best_duration_effort(shifted, duration)
        self.assertAlmostEqual(base["distance_m"], moved["distance_m"], delta=TOLERANCE)
        dense_t = np.unique(np.concatenate([series.t, series.t[:-1] + np.diff(series.t) / 2.0]))
        dense_d = np.interp(dense_t, series.t, series.dist)
        resampled = best_duration_effort(series_from_arrays(dense_t, dense_d), duration)
        self.assertAlmostEqual(base["distance_m"], resampled["distance_m"], delta=1e-5)
