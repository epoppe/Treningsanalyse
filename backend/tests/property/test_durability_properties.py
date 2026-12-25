"""Matematiske egenskaper for utholdenhet etter tidligere belastning."""

from __future__ import annotations

import unittest

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.records.record_engine import CONTINUOUS_WINDOW_PAUSE_LIMIT_S, PRIOR_PAUSE_LIMIT_S
from app.services.records.record_math import effort_after_distance, effort_after_duration, pause_seconds
from tests.property.series_builders import increasing_series, series_from_arrays
from tests.reference.durability_reference import effort_after_distance as ref_after_distance
from tests.reference.durability_reference import effort_after_duration as ref_after_duration

SETTINGS = settings(max_examples=20, deadline=None, derandomize=True)
TOLERANCE = 1e-6


class DurabilityPropertyTests(unittest.TestCase):
    def test_prior_load_is_measured_to_actual_window_start(self):
        series = increasing_example()
        result = effort_after_distance(series, 400, 200)
        self.assertIsNotNone(result)
        self.assertGreaterEqual(result["actual_prior_distance_m"] + TOLERANCE, 400)
        self.assertAlmostEqual(result["start_distance_m"], series.dist[0] + result["actual_prior_distance_m"], places=6)
        self.assertAlmostEqual(result["actual_prior_elapsed_s"], result["start_elapsed_s"] - series.t[0], places=6)
        self.assertAlmostEqual(
            result["actual_prior_pause_s"],
            pause_seconds(series, float(series.t[0]), result["start_elapsed_s"]),
            places=5,
        )

    def test_stricter_prior_distance_cannot_improve_time(self):
        series = increasing_example()
        easy = effort_after_distance(series, 200, 200)
        hard = effort_after_distance(series, 500, 200)
        self.assertGreaterEqual(hard["elapsed_seconds"] + TOLERANCE, easy["elapsed_seconds"])

    def test_stricter_prior_duration_cannot_improve_time(self):
        series = increasing_example()
        easy = effort_after_duration(series, 40, 200)
        hard = effort_after_duration(series, 80, 200)
        self.assertGreaterEqual(hard["elapsed_seconds"] + TOLERANCE, easy["elapsed_seconds"])
        self.assertGreaterEqual(hard["start_elapsed_s"] + TOLERANCE, series.t[0] + 80)

    @given(increasing_series(), st.floats(50.0, 250.0, allow_nan=False, allow_infinity=False))
    @SETTINGS
    def test_duration_and_distance_prior_match_reference(self, series, prior):
        target = min(180.0, series.total_distance_m * 0.25)
        if series.total_distance_m < prior + target:
            self.assertIsNone(effort_after_distance(series, prior, target))
        else:
            produced = effort_after_distance(series, prior, target)
            expected = ref_after_distance(series.t, series.dist, series.speed, prior, target)
            self.assertAlmostEqual(produced["elapsed_seconds"], expected["elapsed_seconds"], delta=TOLERANCE)
            self.assertGreaterEqual(produced["actual_prior_distance_m"] + TOLERANCE, prior)
        prior_s = min(prior / 3.0, series.total_elapsed_s * 0.3)
        if series.total_elapsed_s > prior_s + 5 and series.total_distance_m > target:
            produced_t = effort_after_duration(series, prior_s, target)
            expected_t = ref_after_duration(series.t, series.dist, series.speed, prior_s, target)
            if produced_t is not None and expected_t is not None:
                self.assertAlmostEqual(produced_t["elapsed_seconds"], expected_t["elapsed_seconds"], delta=TOLERANCE)
                self.assertGreaterEqual(produced_t["actual_prior_elapsed_s"] + TOLERANCE, prior_s)

    def test_continuous_filter_keeps_a_valid_candidate_when_fastest_is_rejected(self):
        t = []
        dist = []
        elapsed = 0.0
        distance = 0.0
        segments = [("run", 800, 5.0), ("pause", 40), ("run", 400, 2.5), ("run", 800, 4.0)]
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
        if t[0] != 0:
            t = [0.0] + t
            dist = [0.0] + dist
        series = series_from_arrays(t, dist)
        unconstrained = effort_after_distance(series, 800, 400)
        continuous = effort_after_distance(
            series,
            800,
            400,
            max_prior_pause_s=PRIOR_PAUSE_LIMIT_S,
            max_window_pause_s=CONTINUOUS_WINDOW_PAUSE_LIMIT_S,
        )
        self.assertIsNotNone(unconstrained)
        self.assertIsNotNone(continuous)
        self.assertGreaterEqual(continuous["elapsed_seconds"] + TOLERANCE, unconstrained["elapsed_seconds"])
        self.assertLessEqual(pause_seconds(series, continuous["start_elapsed_s"], continuous["end_elapsed_s"]), CONTINUOUS_WINDOW_PAUSE_LIMIT_S + 1e-6)


def increasing_example():
    t = np.arange(0, 401, 2, dtype=float)
    dist = t * 3.5
    return series_from_arrays(t, dist)
