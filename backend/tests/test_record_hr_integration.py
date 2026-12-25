"""Tester for tidsvektet pulsintegrasjon i rekordarkivet."""

from __future__ import annotations

import unittest

import numpy as np
import pandas as pd

from app.services.records.record_math import (
    best_hr_capped_distance,
    hr_mean_and_coverage,
    prepare_series,
    series_from_constant_speed,
    time_weighted_hr,
)


def _series(times, hrs, distance_step=3.0):
    frame = pd.DataFrame({
        "timestamp": pd.to_datetime(times, unit="s", utc=True),
        "distance": [index * distance_step for index in range(len(times))],
        "speed": [distance_step] * len(times),
        "heart_rate": hrs,
        "altitude": [10] * len(times),
        "latitude": [59.9] * len(times),
        "longitude": [10.7] * len(times),
    })
    return prepare_series(frame)


class RecordHrIntegrationTests(unittest.TestCase):
    def test_linear_interpolation_partial_windows(self):
        series = _series([0, 10], [140, 160], distance_step=30)
        avg, _max_hr, coverage = time_weighted_hr(series, 0, 10)
        self.assertAlmostEqual(avg, 150.0, places=6)
        self.assertAlmostEqual(coverage, 1.0, places=6)
        first, _coverage = hr_mean_and_coverage(series, 0, 5)
        second, _coverage = hr_mean_and_coverage(series, 5, 10)
        self.assertAlmostEqual(first, 145.0, places=6)
        self.assertAlmostEqual(second, 155.0, places=6)

    def test_constant_hr_irregular_sampling(self):
        series = _series([0, 2, 9, 10, 18], [145, 145, 145, 145, 145], distance_step=8)
        avg, coverage = hr_mean_and_coverage(series, 0, 18)
        self.assertAlmostEqual(avg, 145.0, places=6)
        self.assertAlmostEqual(coverage, 1.0, places=6)
        mid, _coverage = hr_mean_and_coverage(series, 3, 12)
        self.assertAlmostEqual(mid, 145.0, places=6)

    def test_long_gap_reduces_coverage(self):
        series = _series([0, 5, 40, 45], [140, 142, 150, 152], distance_step=10)
        _avg, coverage = hr_mean_and_coverage(series, 0, 45)
        self.assertLess(coverage, 0.5)

    def test_missing_hr_has_zero_coverage(self):
        series = _series([0, 5, 10], [np.nan, np.nan, np.nan], distance_step=10)
        avg, coverage = hr_mean_and_coverage(series, 0, 10)
        self.assertIsNone(avg)
        self.assertEqual(coverage, 0.0)

    def test_unrounded_cap_rejects_145_4(self):
        over = series_from_constant_speed(5000, 3.0, hr=145.4)
        self.assertIsNone(best_hr_capped_distance(over, 5000, 145))

    def test_corrupt_hr_segment_does_not_create_cap_record(self):
        series = series_from_constant_speed(5000, 3.0, hr=140.0)
        hr = series.hr.copy()
        hr[len(hr) // 2] = 12.0
        series.hr = hr
        series.hr_integral = None
        from app.services.records.record_math import _attach_prefixes
        _attach_prefixes(series)
        self.assertIsNone(best_hr_capped_distance(series, 5000, 145))
