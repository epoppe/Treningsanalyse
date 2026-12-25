"""Durability-par skal velges etter filtrering av oppvarming og manglende puls."""

from __future__ import annotations

import unittest

from app.services.performance_history.analysis import _paired_durability
from app.services.performance_history.config import DEFAULT_CONFIG


def _row(passage, minutes, hr, speed=12.0):
    return {
        "activityId": "a1",
        "segmentId": "s1",
        "durationBeforeS": minutes * 60,
        "averageHr": hr,
        "speedKmh": speed,
        "direction": "FORWARD",
    }


class DurabilityPairTests(unittest.TestCase):
    def test_warmup_passage_does_not_block_later_pair(self):
        rows = [
            _row(1, 5, 140),
            _row(2, 20, 148),
            _row(3, 45, 152),
            _row(4, 75, 158),
        ]
        result = _paired_durability(rows, 12.0, DEFAULT_CONFIG)
        self.assertEqual(result["pairs"], 1)
        self.assertEqual(result["activities"], 1)
        self.assertAlmostEqual(result["medianHrChangeBpm"], 10.0)

    def test_missing_hr_on_first_passage_keeps_later_pair(self):
        rows = [
            _row(1, 20, None),
            _row(2, 45, 150),
            _row(3, 75, 156),
        ]
        result = _paired_durability(rows, 12.0, DEFAULT_CONFIG)
        self.assertEqual(result["pairs"], 1)
        self.assertAlmostEqual(result["medianHrChangeBpm"], 6.0)

    def test_missing_prior_duration_is_not_treated_as_zero(self):
        rows = [
            {"activityId": "a1", "segmentId": "s1", "durationBeforeS": None, "averageHr": 140, "speedKmh": 12.0},
            _row(2, 40, 150),
            _row(3, 80, 155),
        ]
        result = _paired_durability(rows, 12.0, DEFAULT_CONFIG)
        self.assertEqual(result["pairs"], 1)
        self.assertAlmostEqual(result["medianHrChangeBpm"], 5.0)
