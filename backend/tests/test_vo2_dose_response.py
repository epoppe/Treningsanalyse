"""Dose-respons for antall VO2-intervalløkter og fart ved samme puls."""

from __future__ import annotations

import math
import unittest
from copy import deepcopy
from datetime import date, timedelta

from sqlalchemy import event

from app.services.load_speed_response_service import load_speed_response, spearman_rho
from app.services.threshold_dose_response_service import analyze_threshold_dose_response
from app.services.threshold_speed_response_service import threshold_speed_response
from app.services.vo2_dose_response_service import (
    FIVE_OR_MORE_MIN_SESSIONS,
    GROUP_IDS,
    ONE_TO_TWO_MAX_SESSIONS,
    ONE_TO_TWO_MIN_SESSIONS,
    THREE_TO_FOUR_MAX_SESSIONS,
    THREE_TO_FOUR_MIN_SESSIONS,
    VO2_LOAD_WEEKS,
    VO2_MINIMUM_BLOCKS,
    VO2_MINIMUM_COMPARISON_GROUP_SIZE,
    ZERO_MAX_SESSIONS,
    ZERO_MIN_SESSIONS,
    analyze_vo2_dose_response,
    vo2_frequency_group,
)
from app.services.vo2_speed_response_service import vo2_speed_response
from tests.test_vo2_speed_response import AS_OF, Vo2SpeedResponseTests


def _block(
    index: int,
    count,
    change,
    tss=200.0,
    *,
    threshold=2,
    unknown=0,
    coverage=100.0,
    valid=True,
    start=None,
):
    day = date(2026, 1, 1) + timedelta(days=index * 70)
    return {
        "start_date": start or day.isoformat(),
        "end_date": (day + timedelta(days=69)).isoformat(),
        "load_start": (day + timedelta(days=21)).isoformat(),
        "load_end": (day + timedelta(days=48)).isoformat(),
        "vo2_valid": valid,
        "vo2_session_count": count,
        "threshold_session_count": threshold,
        "speed_change_pct": change,
        "average_weekly_tss": tss,
        "classification_coverage_pct": coverage,
        "unknown_running_activity_count": unknown,
        "running_activity_count": 5,
        "classified_running_activity_count": 5 - unknown,
    }


def _group(result, group_id):
    return next(group for group in result["groups"] if group["group_id"] == group_id)


def _valid_blocks(payload):
    return [block for block in payload["blocks"] if block["vo2_valid"]]


class Vo2DoseResponseTests(unittest.TestCase):
    def test_named_group_bounds_are_fixed(self):
        self.assertEqual((ZERO_MIN_SESSIONS, ZERO_MAX_SESSIONS), (0, 0))
        self.assertEqual((ONE_TO_TWO_MIN_SESSIONS, ONE_TO_TWO_MAX_SESSIONS), (1, 2))
        self.assertEqual((THREE_TO_FOUR_MIN_SESSIONS, THREE_TO_FOUR_MAX_SESSIONS), (3, 4))
        self.assertEqual(FIVE_OR_MORE_MIN_SESSIONS, 5)
        self.assertEqual(VO2_LOAD_WEEKS, 4)
        self.assertEqual(VO2_MINIMUM_BLOCKS, 3)
        self.assertEqual(VO2_MINIMUM_COMPARISON_GROUP_SIZE, 3)
        self.assertEqual(vo2_frequency_group(0), "ZERO")
        self.assertEqual(vo2_frequency_group(1), "ONE_TO_TWO")
        self.assertEqual(vo2_frequency_group(2), "ONE_TO_TWO")
        self.assertEqual(vo2_frequency_group(3), "THREE_TO_FOUR")
        self.assertEqual(vo2_frequency_group(4), "THREE_TO_FOUR")
        self.assertEqual(vo2_frequency_group(5), "FIVE_OR_MORE")
        self.assertEqual(vo2_frequency_group(9), "FIVE_OR_MORE")

    def test_each_frequency_group_and_empty_groups(self):
        blocks = [
            _block(0, 0, 0.2),
            _block(1, 1, 0.4),
            _block(2, 2, 0.6),
            _block(3, 3, 1.0),
            _block(4, 4, 1.2),
            _block(5, 5, 1.4),
            _block(6, 8, 0.8),
        ]
        result = analyze_vo2_dose_response(blocks)
        self.assertEqual([group["group_id"] for group in result["groups"]], list(GROUP_IDS))
        self.assertEqual(_group(result, "ZERO")["block_count"], 1)
        self.assertEqual(_group(result, "ONE_TO_TWO")["block_count"], 2)
        self.assertEqual(_group(result, "THREE_TO_FOUR")["block_count"], 2)
        self.assertEqual(_group(result, "FIVE_OR_MORE")["block_count"], 2)
        self.assertEqual(_group(result, "FIVE_OR_MORE")["median_vo2_session_count"], 6.5)
        empty = analyze_vo2_dose_response([_block(0, 0, 1.0), _block(1, 0, 0.5), _block(2, 0, -0.2)])
        missing = _group(empty, "ONE_TO_TWO")
        self.assertEqual(missing["block_count"], 0)
        self.assertIsNone(missing["median_speed_change_pct"])
        self.assertIsNone(missing["improvement_rate_pct"])
        self.assertIsNone(missing["median_weekly_tss"])
        self.assertIsNone(missing["median_threshold_session_count"])
        self.assertEqual(missing["data_quality"], "NO_DATA")

    def test_one_two_and_three_observations(self):
        one = analyze_vo2_dose_response([_block(0, 3, 1.4)])
        group = _group(one, "THREE_TO_FOUR")
        self.assertEqual(one["status"], "INSUFFICIENT_DATA")
        self.assertEqual(group["data_quality"], "SINGLE_OBSERVATION")
        self.assertEqual(group["median_speed_change_pct"], 1.4)
        self.assertIsNone(group["q1_speed_change_pct"])
        self.assertIsNone(group["min_speed_change_pct"])
        self.assertIsNone(group["leave_one_out_median_min_pct"])
        self.assertIsNone(group["median_direction_stable"])

        two = analyze_vo2_dose_response([_block(0, 3, 1.0), _block(1, 4, 2.0)])
        group = _group(two, "THREE_TO_FOUR")
        self.assertEqual(two["status"], "INSUFFICIENT_DATA")
        self.assertEqual(group["data_quality"], "VERY_LIMITED")
        self.assertEqual(group["block_count"], 2)
        self.assertEqual(group["median_speed_change_pct"], 1.5)
        self.assertIsNone(group["leave_one_out_median_min_pct"])

        three = analyze_vo2_dose_response([_block(0, 3, 0.4), _block(1, 3, 1.0), _block(2, 4, 1.6)])
        group = _group(three, "THREE_TO_FOUR")
        self.assertEqual(three["status"], "DESCRIPTIVE_ONLY")
        self.assertEqual(group["data_quality"], "LIMITED")
        self.assertEqual(group["median_speed_change_pct"], 1.0)
        self.assertIsNotNone(group["leave_one_out_median_min_pct"])
        self.assertTrue(group["median_direction_stable"])

    def test_adjacent_comparable_groups_and_empty_gap(self):
        blocks = [
            _block(0, 0, 0.2, 180, threshold=1),
            _block(1, 0, 0.4, 190, threshold=1),
            _block(2, 0, 0.3, 200, threshold=2),
            _block(3, 1, 1.0, 220, threshold=3),
            _block(4, 2, 1.2, 230, threshold=3),
            _block(5, 1, 1.4, 240, threshold=4),
            _block(6, 5, 2.0, 300, threshold=2),
            _block(7, 6, 2.2, 310, threshold=2),
            _block(8, 5, 1.8, 320, threshold=1),
        ]
        result = analyze_vo2_dose_response(blocks)
        self.assertEqual(result["status"], "COMPARABLE_GROUPS")
        self.assertEqual(len(result["comparisons"]), 1)
        comparison = result["comparisons"][0]
        self.assertEqual(comparison["from_group"], "ZERO")
        self.assertEqual(comparison["to_group"], "ONE_TO_TWO")
        self.assertAlmostEqual(comparison["median_speed_change_difference_pp"], 1.2 - 0.3)
        self.assertAlmostEqual(comparison["median_weekly_tss_difference"], 230 - 190)
        self.assertAlmostEqual(comparison["median_vo2_session_count_difference"], 1 - 0)
        self.assertAlmostEqual(comparison["median_threshold_session_count_difference"], 3 - 1)
        self.assertTrue(comparison["comparison_available"])
        pairs = {(item["from_group"], item["to_group"]) for item in result["comparisons"]}
        self.assertNotIn(("ONE_TO_TWO", "FIVE_OR_MORE"), pairs)
        self.assertNotIn(("ZERO", "FIVE_OR_MORE"), pairs)
        self.assertEqual(_group(result, "THREE_TO_FOUR")["block_count"], 0)

    def test_median_quartiles_weekly_frequency_tss_and_threshold_count(self):
        blocks = [
            _block(0, 3, -1.0, 210, threshold=1),
            _block(1, 4, 0.0, 250, threshold=3),
            _block(2, 3, 2.0, 230, threshold=2),
            _block(3, 4, 4.0, 270, threshold=4),
        ]
        group = _group(analyze_vo2_dose_response(blocks), "THREE_TO_FOUR")
        self.assertEqual(group["median_vo2_session_count"], 3.5)
        self.assertEqual(group["median_vo2_sessions_per_week"], 3.5 / 4)
        self.assertEqual(group["median_threshold_session_count"], 2.5)
        self.assertEqual(group["median_weekly_tss"], 240.0)
        self.assertEqual(group["median_speed_change_pct"], 1.0)
        self.assertEqual(group["mean_speed_change_pct"], 1.25)
        self.assertAlmostEqual(group["q1_speed_change_pct"], -0.25)
        self.assertAlmostEqual(group["q3_speed_change_pct"], 2.5)
        self.assertEqual(group["min_speed_change_pct"], -1.0)
        self.assertEqual(group["max_speed_change_pct"], 4.0)
        self.assertEqual(group["improved_block_count"], 2)
        self.assertEqual(group["unchanged_block_count"], 1)
        self.assertEqual(group["declined_block_count"], 1)
        self.assertEqual(group["improvement_rate_pct"], 50.0)
        self.assertEqual(group["data_quality"], "LIMITED")

    def test_zero_change_and_negative_change(self):
        blocks = [
            _block(0, 5, -2.0),
            _block(1, 6, -1.0),
            _block(2, 5, 0.0),
        ]
        group = _group(analyze_vo2_dose_response(blocks), "FIVE_OR_MORE")
        self.assertEqual(group["median_speed_change_pct"], -1.0)
        self.assertEqual(group["declined_block_count"], 2)
        self.assertEqual(group["unchanged_block_count"], 1)
        self.assertEqual(group["improved_block_count"], 0)
        self.assertEqual(group["improvement_rate_pct"], 0.0)

    def test_partial_classification_and_zero_with_unknown_activities(self):
        blocks = [
            _block(0, 0, 0.4, unknown=1, coverage=80.0),
            _block(1, 0, 0.2, unknown=0, coverage=100.0),
            _block(2, 0, 0.1, unknown=2, coverage=80.0),
            _block(3, 2, 1.0, unknown=1, coverage=90.0),
        ]
        result = analyze_vo2_dose_response(blocks)
        zero = _group(result, "ZERO")
        self.assertEqual(zero["fully_classified_block_count"], 1)
        self.assertEqual(zero["partially_classified_block_count"], 2)
        self.assertEqual(zero["unknown_running_activity_count"], 3)
        self.assertEqual(zero["median_classification_coverage_pct"], 80.0)
        self.assertIn("ZERO_VO2_WITH_UNKNOWN_ACTIVITIES", zero["quality_flags"])
        self.assertIn("ZERO_VO2_WITH_UNKNOWN_ACTIVITIES", result["quality_flags"])
        partial = _group(result, "ONE_TO_TWO")
        self.assertEqual(partial["partially_classified_block_count"], 1)
        self.assertNotIn("ZERO_VO2_WITH_UNKNOWN_ACTIVITIES", partial["quality_flags"])

    def test_unstable_group_median(self):
        blocks = [_block(0, 5, 1.0), _block(1, 5, 1.0), _block(2, 6, -1.0)]
        group = _group(analyze_vo2_dose_response(blocks), "FIVE_OR_MORE")
        self.assertEqual(group["median_speed_change_pct"], 1.0)
        self.assertFalse(group["median_direction_stable"])
        self.assertIn("UNSTABLE_GROUP_MEDIAN", group["quality_flags"])
        self.assertEqual(group["leave_one_out_median_min_pct"], 0.0)
        self.assertEqual(group["leave_one_out_median_max_pct"], 1.0)

    def test_invalid_missing_and_duplicate_blocks_are_ignored(self):
        valid = _block(0, 2, 1.0)
        blocks = [
            valid,
            deepcopy(valid),
            _block(1, None, 1.0),
            _block(2, math.nan, 1.0),
            _block(3, math.inf, 1.0),
            _block(4, -1, 1.0),
            _block(5, 1.5, 1.0),
            _block(6, 2, None),
            _block(7, 2, math.nan),
            _block(8, 2, 1.0, tss=None),
            _block(9, 2, 1.0, tss=math.inf),
            _block(10, 2, 1.0, valid=False),
            _block(11, True, 1.0),
            _block(12, 2, 1.0, threshold=None),
            _block(13, 2, 1.0, threshold=math.nan),
        ]
        result = analyze_vo2_dose_response(blocks)
        self.assertEqual(result["valid_block_count"], 1)
        self.assertEqual(_group(result, "ONE_TO_TWO")["block_count"], 1)
        self.assertEqual(result["status"], "INSUFFICIENT_DATA")

    def test_group_bounds_do_not_follow_performance(self):
        blocks = [_block(index, 1, 5.0) for index in range(3)] + [_block(index + 3, 6, -4.0) for index in range(3)]
        forward = analyze_vo2_dose_response(blocks)
        reversed_change = deepcopy(blocks)
        for block in reversed_change:
            block["speed_change_pct"] = -block["speed_change_pct"]
        backward = analyze_vo2_dose_response(reversed_change)
        self.assertEqual(
            [group["block_ids"] for group in forward["groups"]],
            [group["block_ids"] for group in backward["groups"]],
        )
        self.assertEqual(_group(forward, "ONE_TO_TWO")["min_session_count"], 1)
        self.assertEqual(_group(forward, "FIVE_OR_MORE")["min_session_count"], 5)

    def test_manual_counts_use_the_value_already_on_the_block(self):
        automatic = [_block(0, 0, 0.5), _block(1, 0, 0.4), _block(2, 1, 0.6)]
        corrected = deepcopy(automatic)
        corrected[0]["vo2_session_count"] = 3
        before = analyze_vo2_dose_response(automatic)
        after = analyze_vo2_dose_response(corrected)
        self.assertEqual(_group(before, "ZERO")["block_count"], 2)
        self.assertEqual(_group(after, "ZERO")["block_count"], 1)
        self.assertEqual(_group(after, "THREE_TO_FOUR")["block_count"], 1)

    def test_threshold_dose_response_stays_identical_after_shared_helpers(self):
        blocks = [
            {
                "start_date": "2026-01-01",
                "end_date": "2026-03-11",
                "load_start": "2026-01-22",
                "load_end": "2026-02-18",
                "threshold_valid": True,
                "threshold_session_count": 0,
                "speed_change_pct": 0.3,
                "average_weekly_tss": 210.0,
                "classification_coverage_pct": 100.0,
                "unknown_running_activity_count": 0,
            },
            {
                "start_date": "2026-03-12",
                "end_date": "2026-05-20",
                "load_start": "2026-04-02",
                "load_end": "2026-04-29",
                "threshold_valid": True,
                "threshold_session_count": 2,
                "speed_change_pct": 0.8,
                "average_weekly_tss": 230.0,
                "classification_coverage_pct": 90.0,
                "unknown_running_activity_count": 1,
            },
            {
                "start_date": "2026-05-21",
                "end_date": "2026-07-29",
                "load_start": "2026-06-11",
                "load_end": "2026-07-08",
                "threshold_valid": True,
                "threshold_session_count": 5,
                "speed_change_pct": 1.6,
                "average_weekly_tss": 280.0,
                "classification_coverage_pct": 100.0,
                "unknown_running_activity_count": 0,
            },
        ]
        result = analyze_threshold_dose_response(blocks)
        self.assertEqual(result["exposure_unit"], "threshold_sessions_per_28_days")
        self.assertEqual(result["valid_block_count"], 3)
        self.assertEqual([group["group_id"] for group in result["groups"]], [
            "ZERO",
            "ONE_TO_TWO",
            "THREE_TO_FOUR",
            "FIVE_TO_SIX",
            "SEVEN_TO_EIGHT",
            "NINE_OR_MORE",
        ])
        zero = _group(result, "ZERO")
        self.assertEqual(zero["median_threshold_session_count"], 0.0)
        self.assertEqual(zero["median_speed_change_pct"], 0.3)
        self.assertNotIn("median_vo2_session_count", zero)
        comparison_keys = set(result["comparisons"][0]) if result["comparisons"] else set()
        self.assertNotIn("median_vo2_session_count_difference", comparison_keys)


class Vo2DoseResponseIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = Vo2SpeedResponseTests("test_positive_association")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_dose_response_follows_existing_vo2_blocks(self):
        changes = [0.4, 0.8, 1.2, 1.6, 2.0, 2.4, 2.8, 3.2]
        chosen = self.fixture.seed_blocks(changes, months=36)
        for index, block in enumerate(chosen):
            self.fixture.add_vo2_sessions(block, index % 4)
        self.fixture.db.commit()
        payload = vo2_speed_response(self.fixture.db, AS_OF, 36, 150, self.fixture.storage)
        valid = _valid_blocks(payload)
        dose = payload["dose_response"]
        self.assertEqual(dose["valid_block_count"], len(valid))
        self.assertEqual(sum(group["block_count"] for group in dose["groups"]), len(valid))
        expected = spearman_rho(
            [block["vo2_session_count"] for block in valid],
            [block["speed_change_pct"] for block in valid],
        )
        if expected is None:
            self.assertIsNone(payload["correlation"]["spearman_rho"])
        else:
            self.assertAlmostEqual(payload["correlation"]["spearman_rho"], expected)
        self.assertNotIn("optimal_vo2_frequency", dose)
        self.assertNotIn("recommended_session_count", payload)
        load = load_speed_response(self.fixture.db, AS_OF, 36, 150)
        self.assertIn("dose_response", load)
        self.assertEqual(load["dose_response"]["minimum_block_count"], 9)

    def test_spearman_status_does_not_hide_descriptive_groups(self):
        self.fixture.seed_blocks([0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0])
        payload = self.fixture.payload()
        self.assertEqual(payload["correlation"]["status"], "INSUFFICIENT_DATA")
        dose = payload["dose_response"]
        self.assertEqual(dose["valid_block_count"], 8)
        self.assertEqual(_group(dose, "ZERO")["block_count"], 8)
        self.assertEqual(dose["status"], "DESCRIPTIVE_ONLY")
        self.assertEqual(_group(dose, "ZERO")["unknown_running_activity_count"], 0)
        self.assertNotIn("ZERO_VO2_WITH_UNKNOWN_ACTIVITIES", dose["quality_flags"])

    def test_zero_vo2_with_partial_classification_is_flagged(self):
        chosen = self.fixture.seed_blocks([0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0])
        for index, block in enumerate(chosen):
            for offset in range(3):
                self.fixture.add_run(
                    f"easy-{index}-{offset}",
                    block["load_start"] + timedelta(days=2 + offset),
                    tss=0.0,
                    hr=130.0,
                )
            self.fixture.add_run(f"unk-{index}", block["load_start"] + timedelta(days=6), tss=0.0, hr=None)
        self.fixture.db.commit()
        payload = self.fixture.payload()
        zero = _group(payload["dose_response"], "ZERO")
        self.assertEqual(zero["block_count"], 8)
        self.assertEqual(zero["partially_classified_block_count"], 8)
        self.assertGreater(zero["unknown_running_activity_count"], 0)
        self.assertIn("ZERO_VO2_WITH_UNKNOWN_ACTIVITIES", payload["dose_response"]["quality_flags"])

    def test_positive_and_negative_threshold_confounding_are_flagged(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.fixture.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.fixture.add_vo2_sessions(block, index)
            for offset in range(index):
                self.fixture.add_run(
                    f"thr-pos-{index}-{offset}",
                    block["load_start"] + timedelta(days=10 + offset),
                    tss=0.0,
                    hr=160.0,
                )
        self.fixture.db.commit()
        positive = self.fixture.payload()
        self.assertGreaterEqual(positive["threshold_confounding"]["spearman_rho"], 0.7)
        self.assertIn("HIGH_THRESHOLD_CONFOUNDING_RISK", positive["dose_response"]["quality_flags"])

        negative_fixture = Vo2SpeedResponseTests("test_positive_association")
        negative_fixture.setUp()
        self.addCleanup(negative_fixture.doCleanups)
        chosen = negative_fixture.seed_blocks(changes)
        for index, block in enumerate(chosen):
            negative_fixture.add_vo2_sessions(block, index)
            for offset in range(7 - index):
                negative_fixture.add_run(
                    f"thr-neg-{index}-{offset}",
                    block["load_start"] + timedelta(days=10 + offset),
                    tss=0.0,
                    hr=160.0,
                )
        negative_fixture.db.commit()
        negative = negative_fixture.payload()
        self.assertLessEqual(negative["threshold_confounding"]["spearman_rho"], -0.7)
        self.assertIn("HIGH_THRESHOLD_CONFOUNDING_RISK", negative["dose_response"]["quality_flags"])

    def test_manual_reviews_and_fit_fallback_use_existing_counts(self):
        chosen = self.fixture.seed_blocks([0.5, 1.0, 1.5, 2.0])
        for block in chosen:
            self.fixture.add_vo2_sessions(block, 2)
        self.fixture.db.commit()
        for fit, reviews in ((False, False), (True, False), (False, True), (True, True)):
            payload = vo2_speed_response(
                self.fixture.db, AS_OF, 24, 150, self.fixture.storage, fit, reviews
            )
            valid = _valid_blocks(payload)
            dose = payload["dose_response"]
            self.assertEqual(dose["valid_block_count"], len(valid))
            counted = sum(group["block_count"] for group in dose["groups"])
            self.assertEqual(counted, len(valid))
            for block in valid:
                group_id = vo2_frequency_group(block["vo2_session_count"])
                self.assertIn(
                    "|".join([block["start_date"], block["end_date"], block["load_start"], block["load_end"]]),
                    _group(dose, group_id)["block_ids"],
                )

    def test_threshold_results_are_unchanged_by_vo2_dose_response(self):
        chosen = self.fixture.seed_blocks([0.5, 1.0, 1.5, 2.0])
        for index, block in enumerate(chosen):
            self.fixture.add_vo2_sessions(block, 1)
            self.fixture.add_run(f"thr-{index}", block["load_start"] + timedelta(days=2), tss=0.0, hr=160.0)
        self.fixture.db.commit()
        before = threshold_speed_response(self.fixture.db, AS_OF, 24, 150, self.fixture.storage)
        self.fixture.payload()
        after = threshold_speed_response(self.fixture.db, AS_OF, 24, 150, self.fixture.storage)
        self.assertEqual(before["correlation"], after["correlation"])
        self.assertEqual(before["dose_response"], after["dose_response"])
        self.assertEqual(before["valid_block_count"], after["valid_block_count"])

    def test_dose_response_adds_no_database_queries(self):
        self.fixture.seed_blocks([1.0, 1.2, 1.4])
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.fixture.engine, "before_cursor_execute", capture)
        payload = self.fixture.payload()
        event.remove(self.fixture.engine, "before_cursor_execute", capture)
        self.assertGreater(len(statements), 0)
        statements.clear()
        event.listen(self.fixture.engine, "before_cursor_execute", capture)
        analyze_vo2_dose_response(_valid_blocks(payload))
        event.remove(self.fixture.engine, "before_cursor_execute", capture)
        self.assertEqual(statements, [])


if __name__ == "__main__":
    unittest.main()
