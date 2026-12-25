"""Samlede egenskaper for rekordkandidater."""

from __future__ import annotations

import unittest

from hypothesis import given, settings

from app.services.records.record_math import best_distance_effort, best_duration_effort, effort_after_distance
from tests.property.series_builders import historical_activity, increasing_series, series_from_arrays
from tests.reference.distance_reference import best_distance_window
import numpy as np


SETTINGS = settings(max_examples=8, deadline=None, derandomize=True)


class RecordPropertyTests(unittest.TestCase):
    def test_seeded_subset_matches_reference(self):
        rng = np.random.default_rng(7119)
        for _ in range(5):
            t, dist = historical_activity(rng)
            series = series_from_arrays(t, dist)
            produced = best_distance_effort(series, 600)
            expected = best_distance_window(t, dist, 600)
            self.assertAlmostEqual(produced["elapsed_seconds"], expected["elapsed_seconds"], places=6)
            duration = best_duration_effort(series, 600)
            self.assertGreater(duration["distance_m"], 0)
            after = effort_after_distance(series, 5000, 600)
            self.assertGreaterEqual(after["actual_prior_distance_m"], 5000 - 1e-6)

    @given(series=increasing_series())
    @SETTINGS
    def test_candidate_bounds_stay_inside_series(self, series):
        result = best_distance_effort(series, min(120.0, series.total_distance_m))
        if result is None:
            return
        self.assertGreaterEqual(result["start_distance_m"], series.dist[0] - 1e-6)
        self.assertLessEqual(result["end_distance_m"], series.dist[-1] + 1e-6)
        self.assertGreaterEqual(result["start_elapsed_s"], series.t[0] - 1e-6)
        self.assertLessEqual(result["end_elapsed_s"], series.t[-1] + 1e-6)
