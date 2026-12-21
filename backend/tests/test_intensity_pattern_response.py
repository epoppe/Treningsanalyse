"""Historisk sammenligning av intensitetsfordelinger."""

from __future__ import annotations

import math
import unittest

import tests.test_threshold_time_response as threshold_time_tests
from app.services.intensity_pattern_service import (
    PATTERN_INSUFFICIENT,
    PATTERN_LOW,
    PATTERN_MIXED,
    PATTERN_POLARIZED,
    PATTERN_PYRAMIDAL,
    analyze_intensity_patterns,
    classify_intensity_pattern,
)
from app.services.threshold_time_response_service import threshold_time_response


def _block(pattern_pcts, speed, *, valid=True, duration_seconds=480.0):
    low, moderate, high = pattern_pcts
    return {
        "speed_change_pct": speed,
        "total_running_duration_seconds": duration_seconds,
        "intensity_distribution": {
            "valid": valid,
            "low_intensity_pct": low,
            "moderate_intensity_pct": moderate,
            "high_intensity_pct": high,
        },
    }


class IntensityPatternClassificationTests(unittest.TestCase):
    def test_named_examples(self):
        self.assertEqual(classify_intensity_pattern(80, 5, 15, valid=True), PATTERN_POLARIZED)
        self.assertEqual(classify_intensity_pattern(80, 15, 5, valid=True), PATTERN_PYRAMIDAL)
        self.assertEqual(classify_intensity_pattern(95, 4, 1, valid=True), PATTERN_LOW)
        self.assertEqual(classify_intensity_pattern(80, 10, 10, valid=True), PATTERN_MIXED)

    def test_exact_boundaries(self):
        self.assertEqual(classify_intensity_pattern(70, 10, 20, valid=True), PATTERN_POLARIZED)
        self.assertEqual(classify_intensity_pattern(70, 12.5, 17.5, valid=True), PATTERN_POLARIZED)
        self.assertEqual(classify_intensity_pattern(70, 15, 15, valid=True), PATTERN_MIXED)
        self.assertEqual(classify_intensity_pattern(75, 15, 10, valid=True), PATTERN_PYRAMIDAL)
        self.assertEqual(classify_intensity_pattern(90, 6, 4, valid=True), PATTERN_LOW)
        self.assertEqual(classify_intensity_pattern(90, 5, 5, valid=True), PATTERN_MIXED)
        self.assertEqual(classify_intensity_pattern(80, 20, 0, valid=True), PATTERN_MIXED)

    def test_low_dominant_precedes_overlapping_rules(self):
        self.assertEqual(classify_intensity_pattern(90, 8, 2, valid=True), PATTERN_LOW)
        self.assertEqual(classify_intensity_pattern(92, 3, 5, valid=True), PATTERN_MIXED)

    def test_missing_and_invalid_percentages(self):
        self.assertEqual(classify_intensity_pattern(None, 10, 10, valid=True), PATTERN_INSUFFICIENT)
        self.assertEqual(classify_intensity_pattern(math.nan, 10, 10, valid=True), PATTERN_INSUFFICIENT)
        self.assertEqual(classify_intensity_pattern(math.inf, 0, 0, valid=True), PATTERN_INSUFFICIENT)
        self.assertEqual(classify_intensity_pattern(-1, 50, 51, valid=True), PATTERN_INSUFFICIENT)
        self.assertEqual(classify_intensity_pattern(80, 10, 5, valid=True), PATTERN_INSUFFICIENT)
        self.assertEqual(classify_intensity_pattern(80, 5, 15, valid=False), PATTERN_INSUFFICIENT)


class IntensityPatternComparisonTests(unittest.TestCase):
    def test_each_valid_block_gets_one_category(self):
        blocks = [
            _block((80, 5, 15), 1.0),
            _block((80, 15, 5), 0.5),
            _block((95, 4, 1), 0.2),
            _block((80, 10, 10), 0.1),
            _block((80, 5, 15), 1.2, valid=False),
        ]
        payload = analyze_intensity_patterns(blocks)
        patterns = [block["intensity_distribution"]["intensity_pattern"] for block in blocks]
        self.assertEqual(patterns, [PATTERN_POLARIZED, PATTERN_PYRAMIDAL, PATTERN_LOW, PATTERN_MIXED, PATTERN_INSUFFICIENT])
        self.assertEqual(payload["valid_block_count"], 4)
        self.assertEqual(sum(group["block_count"] for group in payload["groups"]), 4)

    def test_three_against_five_is_not_compared(self):
        blocks = [_block((80, 5, 15), 2.0) for _ in range(3)] + [_block((80, 15, 5), 1.0) for _ in range(5)]
        payload = analyze_intensity_patterns(blocks)
        self.assertEqual(payload["status"], "INSUFFICIENT_DATA")
        self.assertIsNone(payload["primary_comparison"]["median_difference_percentage_points"])
        self.assertEqual(payload["primary_comparison"]["polarized_block_count"], 3)
        self.assertEqual(payload["primary_comparison"]["pyramidal_block_count"], 5)
        self.assertIn("INSUFFICIENT_POLARIZED_BLOCKS", payload["quality_reasons"])

    def test_four_against_four_compares_median_difference(self):
        blocks = (
            [_block((80, 5, 15), speed) for speed in (1.0, 2.0, 3.0, 4.0)]
            + [_block((80, 15, 5), speed) for speed in (0.0, 1.0, 1.0, 2.0)]
        )
        payload = analyze_intensity_patterns(blocks)
        self.assertEqual(payload["valid_block_count"], 8)
        self.assertEqual(payload["status"], "VALID")
        self.assertAlmostEqual(payload["primary_comparison"]["median_difference_percentage_points"], 1.5)
        polarized = next(group for group in payload["groups"] if group["pattern"] == PATTERN_POLARIZED)
        self.assertAlmostEqual(polarized["median_speed_change_pct"], 2.5)
        self.assertIsNone(polarized["q1_speed_change_pct"])

    def test_quartiles_require_five_blocks(self):
        blocks = [_block((80, 5, 15), float(index)) for index in range(5)]
        payload = analyze_intensity_patterns(blocks)
        polarized = next(group for group in payload["groups"] if group["pattern"] == PATTERN_POLARIZED)
        self.assertIsNotNone(polarized["q1_speed_change_pct"])
        self.assertIsNotNone(polarized["q3_speed_change_pct"])

    def test_result_median_hidden_below_three_blocks(self):
        blocks = [_block((80, 5, 15), 1.0), _block((80, 5, 15), 2.0)]
        payload = analyze_intensity_patterns(blocks)
        polarized = next(group for group in payload["groups"] if group["pattern"] == PATTERN_POLARIZED)
        self.assertEqual(polarized["block_count"], 2)
        self.assertIsNone(polarized["median_speed_change_pct"])

    def test_volume_mismatch_and_unknown_volume(self):
        polarized = [_block((80, 5, 15), 2.0, duration_seconds=2400) for _ in range(4)]
        pyramidal = [_block((80, 15, 5), 1.0, duration_seconds=4800) for _ in range(4)]
        mismatch = analyze_intensity_patterns(polarized + pyramidal)
        self.assertEqual(mismatch["status"], "VALID")
        self.assertIn("TRAINING_VOLUME_MISMATCH", mismatch["quality_reasons"])

        unknown = [_block((80, 5, 15), 2.0, duration_seconds=None) for _ in range(4)]
        unknown += [_block((80, 15, 5), 1.0, duration_seconds=2400) for _ in range(4)]
        missing = analyze_intensity_patterns(unknown)
        self.assertIn("TRAINING_VOLUME_UNKNOWN", missing["quality_reasons"])

    def test_no_valid_blocks(self):
        payload = analyze_intensity_patterns([_block((80, 5, 15), 1.0, valid=False)])
        self.assertEqual(payload["valid_block_count"], 0)
        self.assertEqual(payload["status"], "INSUFFICIENT_DATA")
        self.assertIsNone(payload["primary_comparison"]["median_difference_percentage_points"])
        self.assertTrue(all(group["block_count"] == 0 for group in payload["groups"]))


class IntensityPatternIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = threshold_time_tests.ThresholdTimeResponseIntegrationTests(
            methodName="test_api_is_read_only_and_ignores_classification_flags"
        )
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_existing_correlations_and_fit_batches_are_unchanged(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        _blocks, load_ids = self.fixture.seed_load_blocks(changes)
        for index, (activity_id, day) in enumerate(load_ids):
            self.fixture.store_series(activity_id, 160 if index % 2 == 0 else 140, day=day)
        map_calls = []
        original = self.fixture.storage.get_activity_details_map

        def _map(activity_ids):
            map_calls.append(list(activity_ids))
            return original(activity_ids)

        self.fixture.storage.get_activity_details_map = _map
        try:
            payload = threshold_time_response(self.fixture.db, self.fixture.storage, threshold_time_tests.AS_OF, 24, 150.0)
        finally:
            self.fixture.storage.get_activity_details_map = original
        self.assertEqual(len(map_calls), 1)
        self.assertEqual(payload["fit_batch_reads"], 1)
        self.assertIn("correlation", payload)
        self.assertIn("intensity_distribution_response", payload)
        self.assertIn("intensity_pattern_response", payload)
        valid = [block for block in payload["blocks"] if block["intensity_distribution"]["valid"]]
        patterns = [block["intensity_distribution"]["intensity_pattern"] for block in valid]
        self.assertTrue(all(pattern != PATTERN_INSUFFICIENT for pattern in patterns))
        self.assertEqual(len(patterns), payload["intensity_pattern_response"]["valid_block_count"])
        self.assertEqual(
            payload["intensity_distribution_response"]["correlation"]["status"],
            "INSUFFICIENT_DATA",
        )


if __name__ == "__main__":
    unittest.main()
