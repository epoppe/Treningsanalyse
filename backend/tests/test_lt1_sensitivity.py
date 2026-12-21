"""Sensitivitet for estimert LT1 i historisk intensitetsanalyse."""

from __future__ import annotations

import copy
import math
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import tests.test_threshold_time_response as threshold_time_tests
from app.database.models import Activity
from app.services.classified_session_basis import thresholds_on_local_day, threshold_history_rows
from app.services.intensity_pattern_service import (
    PATTERN_LOW,
    PATTERN_MIXED,
    PATTERN_POLARIZED,
    PATTERN_PYRAMIDAL,
)
from app.services.lt1_sensitivity_service import (
    LT1_SHIFT_BPM,
    SCENARIO_BASELINE,
    SCENARIO_HIGHER,
    SCENARIO_LOWER,
    analyze_lt1_sensitivity,
    scenario_zone_measurement,
    shifted_thresholds,
)
from app.services.threshold_time_response_service import (
    THREE_ZONE_OK,
    USABLE_ACTIVITY_QUALITIES,
    measure_activity,
    threshold_time_response,
)
from app.services.three_zone_intensity_service import (
    PERCENT_TOLERANCE,
    calculate_three_zone_distribution,
    prepare_hr_timeline,
)

AS_OF = threshold_time_tests.AS_OF
LT2 = threshold_time_tests.LT2


def _intensity(low, moderate, high, *, valid=True):
    return {
        "valid": valid,
        "low_intensity_pct": low,
        "moderate_intensity_pct": moderate,
        "high_intensity_pct": high,
        "exclusion_reasons": [] if valid else ["SCENARIO_NOT_VALID"],
    }


def _series(heart_rates, seconds=120):
    start = datetime(2026, 6, 1, 8, tzinfo=timezone.utc)
    return [
        {
            "timestamp": start + timedelta(seconds=index),
            "heart_rate": heart_rate,
            "speed": 3.0,
        }
        for index, heart_rate in enumerate(heart_rates if heart_rates else [None] * (seconds + 1))
    ]


class Lt1ShiftTests(unittest.TestCase):
    def test_shift_uses_existing_rounded_lt1(self):
        lower, lt2, lower_reason = shifted_thresholds(144.0, 170.0, -LT1_SHIFT_BPM)
        higher, _lt2, higher_reason = shifted_thresholds(144.0, 170.0, LT1_SHIFT_BPM)
        baseline, _baseline_lt2, baseline_reason = shifted_thresholds(144.0, 170.0, 0.0)
        self.assertIsNone(lower_reason)
        self.assertIsNone(higher_reason)
        self.assertIsNone(baseline_reason)
        self.assertEqual(lower, 141.0)
        self.assertEqual(baseline, 144.0)
        self.assertEqual(higher, 147.0)
        self.assertEqual(lt2, 170.0)

    def test_missing_non_finite_and_invalid_thresholds_are_rejected(self):
        self.assertEqual(shifted_thresholds(None, 170.0, -3)[2], "MISSING_THRESHOLD")
        self.assertEqual(shifted_thresholds(144.0, None, 3)[2], "MISSING_THRESHOLD")
        self.assertEqual(shifted_thresholds(math.nan, 170.0, 3)[2], "MISSING_THRESHOLD")
        self.assertEqual(shifted_thresholds(144.0, math.inf, 3)[2], "MISSING_THRESHOLD")
        self.assertEqual(shifted_thresholds(0.0, 170.0, -3)[2], "INVALID_THRESHOLD_ORDER")
        self.assertEqual(shifted_thresholds(-1.0, 170.0, 3)[2], "INVALID_THRESHOLD_ORDER")
        self.assertEqual(shifted_thresholds(170.0, 170.0, -3)[2], "INVALID_THRESHOLD_ORDER")
        self.assertEqual(shifted_thresholds(171.0, 170.0, 3)[2], "INVALID_THRESHOLD_ORDER")
        self.assertEqual(shifted_thresholds(2.0, 170.0, -3)[2], "INVALID_SHIFTED_LT1")
        self.assertEqual(shifted_thresholds(168.0, 170.0, 3)[2], "INVALID_SHIFTED_LT1")

    def test_boundary_heart_rate_and_unchanged_high_intensity(self):
        lt1, lt2 = 144.0, 170.0
        rates = [144] * 40 + [145] * 40 + [170] * 20 + [171] * 21
        series = _series(rates)
        timeline = prepare_hr_timeline(series)
        baseline = calculate_three_zone_distribution(series, lt1, lt2, 120, timeline=timeline)
        lower = scenario_zone_measurement(
            series,
            lt1,
            lt2,
            120,
            elapsed_duration_seconds=None,
            timeline=timeline,
            delta_bpm=-LT1_SHIFT_BPM,
            duration_seconds=120.0,
            usable_qualities=set(USABLE_ACTIVITY_QUALITIES),
            ok_status=THREE_ZONE_OK,
        )
        higher = scenario_zone_measurement(
            series,
            lt1,
            lt2,
            120,
            elapsed_duration_seconds=None,
            timeline=timeline,
            delta_bpm=LT1_SHIFT_BPM,
            duration_seconds=120.0,
            usable_qualities=set(USABLE_ACTIVITY_QUALITIES),
            ok_status=THREE_ZONE_OK,
        )
        self.assertEqual(lower["lt1_hr_bpm"], 141.0)
        self.assertEqual(higher["lt1_hr_bpm"], 147.0)
        self.assertEqual(lower["lt2_hr_bpm"], lt2)
        self.assertEqual(higher["lt2_hr_bpm"], lt2)
        self.assertAlmostEqual(lower["high_intensity_seconds"], baseline["high_intensity_seconds"])
        self.assertAlmostEqual(higher["high_intensity_seconds"], baseline["high_intensity_seconds"])
        self.assertAlmostEqual(lower["intensity_valid_hr_seconds"], baseline["valid_hr_seconds"])
        self.assertAlmostEqual(higher["intensity_valid_hr_seconds"], baseline["valid_hr_seconds"])
        self.assertGreaterEqual(higher["low_intensity_seconds"] + PERCENT_TOLERANCE, baseline["low_intensity_seconds"])
        self.assertLessEqual(higher["moderate_intensity_seconds"], baseline["moderate_intensity_seconds"] + PERCENT_TOLERANCE)
        self.assertLessEqual(lower["low_intensity_seconds"], baseline["low_intensity_seconds"] + PERCENT_TOLERANCE)
        self.assertGreaterEqual(lower["moderate_intensity_seconds"] + PERCENT_TOLERANCE, baseline["moderate_intensity_seconds"])
        for row in (baseline,):
            total = row["low_intensity_pct"] + row["moderate_intensity_pct"] + row["high_intensity_pct"]
            self.assertAlmostEqual(total, 100.0, places=6)
        for scenario in (lower, higher):
            valid = scenario["intensity_valid_hr_seconds"]
            total = (
                scenario["low_intensity_seconds"]
                + scenario["moderate_intensity_seconds"]
                + scenario["high_intensity_seconds"]
            )
            self.assertAlmostEqual(total, valid)
            self.assertAlmostEqual(100.0 * total / valid, 100.0)


class Lt1SensitivityAggregationTests(unittest.TestCase):
    def _run(self, blocks, measurements):
        def summarize(block, activities, mapped):
            activity_id = block["activity_ids"][0]
            row = mapped[activity_id]
            if not row.get("intensity_usable"):
                return _intensity(None, None, None, valid=False)
            codes = {1: SCENARIO_BASELINE, 2: SCENARIO_LOWER, 3: SCENARIO_HIGHER}
            return copy.deepcopy(block["scenario_intensity"][codes[row["low_intensity_seconds"]]])

        return analyze_lt1_sensitivity(
            blocks,
            [],
            measurements,
            summarize,
            lambda block, _activities: list(block["activity_ids"]),
        )

    def _block(self, index, scenarios, speed, *, usable=None):
        activity_id = f"a{index}"
        usable = usable or {SCENARIO_LOWER: True, SCENARIO_BASELINE: True, SCENARIO_HIGHER: True}
        codes = {SCENARIO_BASELINE: 1, SCENARIO_LOWER: 2, SCENARIO_HIGHER: 3}
        measurement = {
            "intensity_usable": usable[SCENARIO_BASELINE],
            "low_intensity_seconds": codes[SCENARIO_BASELINE],
            "scenario_code": codes[SCENARIO_BASELINE],
            "lt1_scenarios": {
                SCENARIO_LOWER: {
                    "intensity_usable": usable[SCENARIO_LOWER],
                    "low_intensity_seconds": codes[SCENARIO_LOWER],
                    "moderate_intensity_seconds": 1,
                    "high_intensity_seconds": 1,
                    "intensity_valid_hr_seconds": 3,
                    "intensity_quality_flags": [],
                    "scenario_code": codes[SCENARIO_LOWER],
                },
                SCENARIO_HIGHER: {
                    "intensity_usable": usable[SCENARIO_HIGHER],
                    "low_intensity_seconds": codes[SCENARIO_HIGHER],
                    "moderate_intensity_seconds": 1,
                    "high_intensity_seconds": 1,
                    "intensity_valid_hr_seconds": 3,
                    "intensity_quality_flags": [],
                    "scenario_code": codes[SCENARIO_HIGHER],
                },
            },
        }
        return (
            {
                "activity_ids": [activity_id],
                "speed_change_pct": speed,
                "total_running_duration_seconds": 480.0,
                "intensity_distribution": copy.deepcopy(scenarios[SCENARIO_BASELINE]),
                "scenario_intensity": scenarios,
            },
            activity_id,
            measurement,
        )

    def _scenarios(self, lower, baseline, higher):
        return {
            SCENARIO_LOWER: _intensity(*lower),
            SCENARIO_BASELINE: _intensity(*baseline),
            SCENARIO_HIGHER: _intensity(*higher),
        }

    def test_stable_classification_and_unchanged_main_blocks(self):
        blocks = []
        measurements = {}
        pattern = self._scenarios((80, 5, 15), (80, 5, 15), (80, 5, 15))
        for index in range(8):
            block, activity_id, measurement = self._block(index, pattern, float(index))
            blocks.append(block)
            measurements[activity_id] = measurement
        before = copy.deepcopy(blocks)
        payload = self._run(blocks, measurements)
        self.assertEqual(blocks, before)
        self.assertEqual(payload["comparable_block_count"], 8)
        self.assertEqual(payload["pattern_stability"]["unchanged_pattern_count"], 8)
        self.assertEqual(payload["status"], "STABLE")
        self.assertEqual(payload["pattern_stability"]["pattern_stability_pct"], 100.0)

    def test_changed_classification_between_scenarios(self):
        blocks = []
        measurements = {}
        changing = self._scenarios((68, 17, 15), (80, 5, 15), (86, 4, 10))
        stable = self._scenarios((80, 15, 5), (80, 15, 5), (80, 15, 5))
        for index in range(8):
            scenarios = changing if index < 4 else stable
            speed = 2.0 if index < 4 else 1.0
            block, activity_id, measurement = self._block(index, scenarios, speed)
            blocks.append(block)
            measurements[activity_id] = measurement
        payload = self._run(blocks, measurements)
        self.assertEqual(payload["pattern_stability"]["changed_pattern_count"], 4)
        self.assertEqual(payload["status"], "SENSITIVE")
        self.assertGreater(payload["pattern_stability"]["pattern_transition_counts"]["polarized_or_pyramidal_to_mixed"], 0)

    def test_stability_thresholds_at_sixty_and_eighty_percent(self):
        def payload_for(unchanged_count):
            blocks = []
            measurements = {}
            stable = self._scenarios((80, 5, 15), (80, 5, 15), (80, 5, 15))
            changing = self._scenarios((68, 17, 15), (80, 5, 15), (84, 6, 10))
            for index in range(10):
                scenarios = stable if index < unchanged_count else changing
                block, activity_id, measurement = self._block(index, scenarios, 1.0)
                blocks.append(block)
                measurements[activity_id] = measurement
            return self._run(blocks, measurements)

        eighty = payload_for(8)
        sixty = payload_for(6)
        below = payload_for(5)
        self.assertEqual(eighty["pattern_stability"]["pattern_stability_pct"], 80.0)
        self.assertEqual(eighty["status"], "STABLE")
        self.assertEqual(sixty["pattern_stability"]["pattern_stability_pct"], 60.0)
        self.assertEqual(sixty["status"], "MODERATELY_SENSITIVE")
        self.assertEqual(below["status"], "SENSITIVE")

    def test_seven_and_eight_comparable_blocks(self):
        def payload_for(count):
            blocks = []
            measurements = {}
            stable = self._scenarios((80, 15, 5), (80, 15, 5), (80, 15, 5))
            for index in range(count):
                block, activity_id, measurement = self._block(index, stable, 1.0)
                blocks.append(block)
                measurements[activity_id] = measurement
            return self._run(blocks, measurements)

        seven = payload_for(7)
        eight = payload_for(8)
        self.assertEqual(seven["status"], "INSUFFICIENT_DATA")
        self.assertEqual(seven["comparable_block_count"], 7)
        self.assertIn("INSUFFICIENT_COMPARABLE_BLOCKS", seven["quality_reasons"])
        self.assertEqual(eight["status"], "STABLE")
        self.assertEqual(eight["comparable_block_count"], 8)

    def test_activity_basis_mismatch_is_excluded(self):
        blocks = []
        measurements = {}
        stable = self._scenarios((80, 5, 15), (80, 5, 15), (80, 5, 15))
        for index in range(8):
            usable = {SCENARIO_LOWER: True, SCENARIO_BASELINE: True, SCENARIO_HIGHER: index != 0}
            block, activity_id, measurement = self._block(index, stable, 1.0, usable=usable)
            blocks.append(block)
            measurements[activity_id] = measurement
        payload = self._run(blocks, measurements)
        self.assertEqual(payload["comparable_block_count"], 7)
        self.assertEqual(payload["excluded_block_count"], 1)
        self.assertEqual(payload["exclusion_counts"]["ACTIVITY_BASIS_MISMATCH"], 1)
        self.assertEqual(payload["status"], "INSUFFICIENT_DATA")

    def test_direction_reversal_neutral_difference_and_missing_comparison(self):
        def build(rows):
            blocks = []
            measurements = {}
            for index, (scenarios, speed) in enumerate(rows):
                block, activity_id, measurement = self._block(index, scenarios, speed)
                blocks.append(block)
                measurements[activity_id] = measurement
            return self._run(blocks, measurements)

        polarized = (80, 5, 15)
        pyramidal = (80, 15, 5)
        reversal_rows = []
        for index in range(4):
            reversal_rows.append(
                (
                    self._scenarios(polarized, polarized, pyramidal),
                    3.0,
                )
            )
        for index in range(4):
            reversal_rows.append(
                (
                    self._scenarios(pyramidal, pyramidal, polarized),
                    1.0,
                )
            )
        reversal = build(reversal_rows)
        self.assertTrue(reversal["comparison_sensitivity"]["comparison_available_all_scenarios"])
        self.assertGreater(reversal["comparison_sensitivity"]["baseline_difference_pp"], 0)
        self.assertLess(reversal["comparison_sensitivity"]["higher_lt1_difference_pp"], 0)
        self.assertTrue(reversal["comparison_sensitivity"]["direction_reversal"])
        self.assertFalse(reversal["comparison_sensitivity"]["direction_consistent"])

        neutral_rows = []
        for _index in range(4):
            neutral_rows.append((self._scenarios(polarized, polarized, polarized), 1.0))
            neutral_rows.append((self._scenarios(pyramidal, pyramidal, pyramidal), 1.0))
        neutral = build(neutral_rows)
        self.assertEqual(neutral["comparison_sensitivity"]["baseline_difference_pp"], 0.0)
        self.assertFalse(neutral["comparison_sensitivity"]["direction_reversal"])
        self.assertTrue(neutral["comparison_sensitivity"]["direction_consistent"])

        missing_rows = []
        for _index in range(3):
            missing_rows.append((self._scenarios(polarized, polarized, polarized), 2.0))
        for _index in range(5):
            missing_rows.append((self._scenarios(pyramidal, pyramidal, pyramidal), 1.0))
        missing = build(missing_rows)
        self.assertFalse(missing["comparison_sensitivity"]["comparison_available_all_scenarios"])
        self.assertIsNone(missing["comparison_sensitivity"]["direction_consistent"])
        self.assertIsNone(missing["comparison_sensitivity"]["direction_reversal"])
        self.assertIsNone(missing["comparison_sensitivity"]["baseline_difference_pp"])
        self.assertIn("DIRECTION_UNKNOWN", missing["quality_reasons"])

    def test_low_intensity_range_is_median_of_block_ranges(self):
        blocks = []
        measurements = {}
        ranges = [
            self._scenarios((70, 15, 15), (74, 11, 15), (78, 7, 15)),
            self._scenarios((72, 13, 15), (76, 9, 15), (80, 5, 15)),
        ]
        for index in range(8):
            scenarios = ranges[index % 2]
            block, activity_id, measurement = self._block(index, scenarios, 1.0)
            blocks.append(block)
            measurements[activity_id] = measurement
        payload = self._run(blocks, measurements)
        self.assertEqual(payload["intensity_share_sensitivity"]["median_low_intensity_range_pp"], 8.0)
        self.assertEqual(payload["intensity_share_sensitivity"]["maximum_low_intensity_range_pp"], 8.0)
        self.assertEqual(payload["scenarios"][0]["scenario"], SCENARIO_LOWER)
        self.assertEqual(payload["scenarios"][1]["polarized_block_count"], 4)


class Lt1SensitivityIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = threshold_time_tests.ThresholdTimeResponseIntegrationTests(
            methodName="test_api_is_read_only_and_ignores_classification_flags"
        )
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_baseline_matches_existing_measurement_and_historical_thresholds(self):
        _blocks, load_ids = self.fixture.seed_load_blocks([1.0, 2.0])
        first_id, first_day = load_ids[0]
        second_id, second_day = load_ids[1]
        self.fixture.store_series(first_id, 140, day=first_day)
        self.fixture.add_lt2(datetime.combine(second_day, datetime.min.time()).replace(hour=7, tzinfo=timezone.utc), hr=180.0)
        self.fixture.db.commit()
        self.fixture.store_series(second_id, 150, day=second_day)
        history = threshold_history_rows(self.fixture.db)
        first = self.fixture.db.query(Activity).filter_by(activity_id=str(first_id)).one()
        second = self.fixture.db.query(Activity).filter_by(activity_id=str(second_id)).one()
        first_lt1, first_lt2 = thresholds_on_local_day(history, first_day)
        second_lt1, second_lt2 = thresholds_on_local_day(history, second_day)
        self.assertNotEqual(first_lt2, second_lt2)
        self.assertEqual(first_lt1, round(first_lt2 * 0.85, 0))
        self.assertEqual(second_lt1, round(second_lt2 * 0.85, 0))

        prepare_calls = []
        original_prepare = prepare_hr_timeline

        def _prepare(series):
            prepare_calls.append(id(series))
            return original_prepare(series)

        with patch("app.services.threshold_time_response_service.prepare_hr_timeline", side_effect=_prepare):
            measured = measure_activity(first, history, self.fixture.storage.get_activity_details(first_id), "available")
        self.assertEqual(len(prepare_calls), 1)
        series = self.fixture.storage.get_activity_details(first_id)
        expected = calculate_three_zone_distribution(series, first_lt1, first_lt2, first.duration)
        self.assertEqual(measured["lt1_hr_bpm"], first_lt1)
        self.assertAlmostEqual(measured["low_intensity_seconds"], expected["low_intensity_seconds"])
        self.assertAlmostEqual(measured["moderate_intensity_seconds"], expected["moderate_intensity_seconds"])
        self.assertAlmostEqual(measured["high_intensity_seconds"], expected["high_intensity_seconds"])
        self.assertEqual(measured["lt1_scenarios"][SCENARIO_LOWER]["lt1_hr_bpm"], first_lt1 - 3)
        self.assertEqual(measured["lt1_scenarios"][SCENARIO_HIGHER]["lt1_hr_bpm"], first_lt1 + 3)
        self.assertEqual(measured["lt1_scenarios"][SCENARIO_LOWER]["lt2_hr_bpm"], first_lt2)

        later = measure_activity(second, history, self.fixture.storage.get_activity_details(second_id), "available")
        self.assertEqual(later["lt1_hr_bpm"], second_lt1)
        self.assertEqual(later["lt1_scenarios"][SCENARIO_HIGHER]["lt1_hr_bpm"], second_lt1 + 3)
        self.assertEqual(later["lt2_hr_bpm"], second_lt2)

    def test_response_keeps_existing_results_and_one_fit_batch(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        _blocks, load_ids = self.fixture.seed_load_blocks(changes)
        for activity_id, day in load_ids:
            self.fixture.store_series(activity_id, 140, day=day)
        map_calls = []
        original = self.fixture.storage.get_activity_details_map

        def _map(activity_ids):
            map_calls.append(list(activity_ids))
            return original(activity_ids)

        self.fixture.storage.get_activity_details_map = _map
        try:
            payload = threshold_time_response(self.fixture.db, self.fixture.storage, AS_OF, 24, 150.0)
        finally:
            self.fixture.storage.get_activity_details_map = original
        self.assertEqual(len(map_calls), 1)
        self.assertEqual(payload["fit_batch_reads"], 1)
        self.assertIn("intensity_pattern_response", payload)
        self.assertIn("lt1_sensitivity", payload)
        self.assertNotIn("lt1_scenarios", payload)
        valid = [block for block in payload["blocks"] if block["intensity_distribution"]["valid"]]
        self.assertEqual(len(valid), 8)
        self.assertEqual(payload["lt1_sensitivity"]["comparable_block_count"], 8)
        self.assertTrue(all("heart_rate" not in block for block in payload["blocks"]))
        baseline_pattern = payload["intensity_pattern_response"]["primary_comparison"]
        self.assertEqual(
            payload["lt1_sensitivity"]["comparison_sensitivity"]["baseline_difference_pp"],
            baseline_pattern["median_difference_percentage_points"],
        )
        for block in valid:
            intensity = block["intensity_distribution"]
            total = intensity["low_intensity_pct"] + intensity["moderate_intensity_pct"] + intensity["high_intensity_pct"]
            self.assertAlmostEqual(total, 100.0, places=5)
            self.assertIn(intensity["intensity_pattern"], {PATTERN_POLARIZED, PATTERN_PYRAMIDAL, PATTERN_LOW, PATTERN_MIXED})

    def test_missing_thresholds_do_not_shift(self):
        _blocks, load_ids = self.fixture.seed_load_blocks([1.0], lt2=False)
        activity_id, day = load_ids[0]
        self.fixture.store_series(activity_id, 140, day=day)
        activity = self.fixture.db.query(Activity).filter_by(activity_id=str(activity_id)).one()
        measured = measure_activity(activity, [], self.fixture.storage.get_activity_details(activity_id), "available")
        self.assertIsNone(measured["lt1_hr_bpm"])
        self.assertFalse(measured["lt1_scenarios"][SCENARIO_LOWER]["intensity_usable"])
        self.assertEqual(measured["lt1_scenarios"][SCENARIO_LOWER]["invalid_reason"], "MISSING_THRESHOLD")
        payload = threshold_time_response(self.fixture.db, self.fixture.storage, AS_OF, 24, 150.0)
        self.assertEqual(payload["lt1_sensitivity"]["comparable_block_count"], 0)
        self.assertEqual(payload["lt1_sensitivity"]["status"], "INSUFFICIENT_DATA")


if __name__ == "__main__":
    unittest.main()
