"""Deterministiske differansetester mot uavhengige referanser.

De 1000 aktivitetene bruker samme generator som den uavhengige gjennomgangen
av commit 7119a7653c48a526999fdb19e52289d4e945c830.
"""

from __future__ import annotations

import unittest

import numpy as np

from app.services.records.record_math import (
    best_distance_effort,
    best_duration_effort,
    effort_after_distance,
    effort_after_duration,
)
from tests.property.series_builders import boundary_series, historical_activity, series_from_arrays
from tests.reference.distance_reference import best_distance_window, reference_best_600
from tests.reference.durability_reference import effort_after_distance as ref_after_distance
from tests.reference.durability_reference import effort_after_duration as ref_after_duration
from tests.reference.duration_reference import best_duration_window

TOLERANCE = 1e-6
HISTORICAL_SEED = 7119
HISTORICAL_CASES = 1000


class MathematicalDifferentialTests(unittest.TestCase):
    def test_interpolated_boundary_starts_at_exact_limit(self):
        series = boundary_series()
        duration = effort_after_duration(series, 1800, 600)
        distance = effort_after_distance(series, 7200, 600)
        for result in (duration, distance):
            self.assertIsNotNone(result)
            self.assertAlmostEqual(result["start_elapsed_s"], 1800, places=6)
            self.assertAlmostEqual(result["start_distance_m"], 7200, places=6)
            self.assertAlmostEqual(result["end_distance_m"], 7800, places=6)
            self.assertAlmostEqual(result["end_elapsed_s"], 2094, places=6)
            self.assertAlmostEqual(result["elapsed_seconds"], 294, places=6)

    def test_historical_seed_7119_matches_independent_references(self):
        rng = np.random.default_rng(HISTORICAL_SEED)
        failures = {"distance": 0, "duration": 0, "after_distance": 0, "after_duration": 0}
        max_dev = {key: 0.0 for key in failures}
        comparisons = 0
        for _ in range(HISTORICAL_CASES):
            t, dist = historical_activity(rng)
            series = series_from_arrays(t, dist)
            expected_dist = reference_best_600(t, dist, float(dist[0]))
            produced_dist = best_distance_effort(series, 600)
            comparisons += 1
            if produced_dist is None or expected_dist is None:
                failures["distance"] += 1
            else:
                deviation = abs(produced_dist["elapsed_seconds"] - expected_dist)
                max_dev["distance"] = max(max_dev["distance"], deviation)
                if deviation > TOLERANCE:
                    failures["distance"] += 1

            expected_duration = best_duration_window(t, dist, 600)
            produced_duration = best_duration_effort(series, 600)
            comparisons += 1
            if produced_duration is None or expected_duration is None:
                failures["duration"] += 1
            else:
                deviation = abs(produced_duration["distance_m"] - expected_duration["distance_m"])
                max_dev["duration"] = max(max_dev["duration"], deviation)
                if deviation > TOLERANCE:
                    failures["duration"] += 1

            expected_after_d = ref_after_distance(t, dist, series.speed, 5000, 600)
            produced_after_d = effort_after_distance(series, 5000, 600)
            comparisons += 1
            if produced_after_d is None or expected_after_d is None:
                failures["after_distance"] += 1
            else:
                deviation = abs(produced_after_d["elapsed_seconds"] - expected_after_d["elapsed_seconds"])
                max_dev["after_distance"] = max(max_dev["after_distance"], deviation)
                if deviation > TOLERANCE:
                    failures["after_distance"] += 1

            expected_after_t = ref_after_duration(t, dist, series.speed, 1800, 600)
            produced_after_t = effort_after_duration(series, 1800, 600)
            comparisons += 1
            if produced_after_t is None or expected_after_t is None:
                failures["after_duration"] += 1
            else:
                deviation = abs(produced_after_t["elapsed_seconds"] - expected_after_t["elapsed_seconds"])
                max_dev["after_duration"] = max(max_dev["after_duration"], deviation)
                if deviation > TOLERANCE:
                    failures["after_duration"] += 1

        self.assertEqual(comparisons, 4000)
        self.assertEqual(failures, {key: 0 for key in failures}, msg=str({"failures": failures, "max_dev": max_dev}))

    def test_plateau_reference_matches_production(self):
        t = np.array([0.0, 10.0, 40.0, 50.0, 80.0])
        dist = np.array([0.0, 40.0, 40.0, 90.0, 200.0])
        series = series_from_arrays(t, dist)
        produced = best_distance_effort(series, 50)
        expected = best_distance_window(t, dist, 50)
        self.assertIsNotNone(produced)
        self.assertIsNotNone(expected)
        self.assertAlmostEqual(produced["elapsed_seconds"], expected["elapsed_seconds"], places=6)
        self.assertAlmostEqual(produced["start_elapsed_s"], expected["start_elapsed_s"], places=6)
