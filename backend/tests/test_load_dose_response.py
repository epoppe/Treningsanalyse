"""Dose-respons for ukentlig TSS og fart ved samme puls."""

from __future__ import annotations

import math
import unittest
from copy import deepcopy
from datetime import date, timedelta
from statistics import median

from sqlalchemy import event

from app.services.load_dose_response_service import (
    DOSE_LIMITED_RELATIVE_RANGE,
    DOSE_MINIMUM_BLOCKS,
    DOSE_MINIMUM_DISTINCT_LOADS,
    DOSE_MINIMUM_GROUP_SIZE,
    MARGINAL_DIMINISHING_RATIO,
    MARGINAL_MIN_MEDIAN_SEPARATION_FRACTION,
    MARGINAL_NEAR_ZERO_PP_PER_100_TSS,
    analyze_load_dose_response,
    analyze_load_marginal_response,
    classify_marginal_pattern,
)
from app.services.load_speed_response_service import load_speed_response, spearman_rho
from app.services.segment_hr_history_service import _percentile
from tests.test_load_speed_response import AS_OF


def _block(index: int, tss, change, **extra):
    start = date(2024, 1, 1) + timedelta(days=index * 70)
    end = start + timedelta(days=69)
    payload = {
        "block_index": index,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "load_start": (start + timedelta(days=21)).isoformat(),
        "load_end": (start + timedelta(days=48)).isoformat(),
        "average_weekly_tss": tss,
        "speed_change_pct": change,
    }
    payload.update(extra)
    return payload


def _hand_blocks():
    loads = [100, 110, 120, 200, 210, 220, 300, 310, 320]
    changes = [0.5, 0.5, 1.0, 2.0, 2.5, 3.0, 1.0, 1.5, 1.0]
    return [_block(index, tss, change) for index, (tss, change) in enumerate(zip(loads, changes))]


class LoadDoseResponseTests(unittest.TestCase):
    def test_named_minimums(self):
        self.assertEqual(DOSE_MINIMUM_BLOCKS, 9)
        self.assertEqual(DOSE_MINIMUM_GROUP_SIZE, 3)
        self.assertEqual(DOSE_MINIMUM_DISTINCT_LOADS, 3)
        self.assertEqual(DOSE_LIMITED_RELATIVE_RANGE, 0.15)

    def test_hand_calculated_nine_blocks(self):
        result = analyze_load_dose_response(_hand_blocks())
        self.assertEqual(result["status"], "VALID")
        self.assertEqual(result["valid_block_count"], 9)
        groups = {group["group_id"]: group for group in result["groups"]}
        lower = groups["LOWER_LOAD"]
        middle = groups["MIDDLE_LOAD"]
        higher = groups["HIGHER_LOAD"]
        self.assertEqual(lower["block_count"], 3)
        self.assertEqual(middle["block_count"], 3)
        self.assertEqual(higher["block_count"], 3)
        self.assertEqual(lower["min_weekly_tss"], 100)
        self.assertEqual(lower["max_weekly_tss"], 120)
        self.assertEqual(middle["min_weekly_tss"], 200)
        self.assertEqual(middle["max_weekly_tss"], 220)
        self.assertEqual(higher["min_weekly_tss"], 300)
        self.assertEqual(higher["max_weekly_tss"], 320)
        self.assertEqual(lower["median_weekly_tss"], 110)
        self.assertEqual(lower["median_speed_change_pct"], 0.5)
        self.assertEqual(middle["median_speed_change_pct"], 2.5)
        self.assertEqual(higher["median_speed_change_pct"], 1.0)
        self.assertAlmostEqual(lower["mean_speed_change_pct"], (0.5 + 0.5 + 1.0) / 3)
        self.assertAlmostEqual(lower["q1_speed_change_pct"], 0.5)
        self.assertAlmostEqual(lower["q3_speed_change_pct"], 0.75)
        self.assertAlmostEqual(lower["q1_speed_change_pct"], _percentile([0.5, 0.5, 1.0], 0.25))
        self.assertEqual(lower["min_speed_change_pct"], 0.5)
        self.assertEqual(lower["max_speed_change_pct"], 1.0)
        self.assertEqual(lower["improved_block_count"], 3)
        self.assertEqual(lower["unchanged_block_count"], 0)
        self.assertEqual(lower["declined_block_count"], 0)
        self.assertAlmostEqual(lower["improvement_rate_pct"], 100.0)
        self.assertEqual(result["comparisons"]["middle_minus_lower_pp"], 2.0)
        self.assertEqual(result["comparisons"]["higher_minus_middle_pp"], -1.5)
        self.assertEqual(result["comparisons"]["higher_minus_lower_pp"], 0.5)
        self.assertGreater(middle["median_speed_change_pct"], lower["median_speed_change_pct"])
        self.assertGreater(middle["median_speed_change_pct"], higher["median_speed_change_pct"])
        self.assertIn("SMALL_GROUP_SIZE", result["quality_flags"])
        self.assertNotIn("recommended_tss", result)
        self.assertNotIn("optimal_tss", result)
        self.assertEqual(len({block_id for group in result["groups"] for block_id in group["block_ids"]}), 9)

    def test_twelve_and_fifteen_blocks(self):
        twelve = [_block(index, 10 * (index + 1), float(index)) for index in range(12)]
        fifteen = [_block(index, 10 * (index + 1), float(index) - 2) for index in range(15)]
        for blocks, size in ((twelve, 4), (fifteen, 5)):
            result = analyze_load_dose_response(blocks)
            self.assertEqual(result["status"], "VALID")
            self.assertEqual([group["block_count"] for group in result["groups"]], [size, size, size])
            self.assertEqual(result["valid_block_count"], len(blocks))

    def test_eight_blocks_are_insufficient(self):
        blocks = [_block(index, 20 + index * 10, 1.0 + index * 0.1) for index in range(8)]
        result = analyze_load_dose_response(blocks)
        self.assertEqual(result["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_BLOCKS", result["quality_reasons"])
        self.assertEqual(result["groups"], [])
        self.assertEqual(result["valid_block_count"], 8)

    def test_identical_tss_values_stay_together(self):
        loads = [100, 100, 100, 100, 200, 200, 200, 300, 300, 300]
        blocks = [_block(index, tss, 1.0 + index * 0.1) for index, tss in enumerate(loads)]
        result = analyze_load_dose_response(blocks)
        self.assertEqual(result["status"], "VALID")
        groups = {group["group_id"]: group for group in result["groups"]}
        self.assertEqual(groups["LOWER_LOAD"]["block_count"], 4)
        self.assertEqual(groups["MIDDLE_LOAD"]["block_count"], 3)
        self.assertEqual(groups["HIGHER_LOAD"]["block_count"], 3)
        self.assertEqual(groups["LOWER_LOAD"]["min_weekly_tss"], groups["LOWER_LOAD"]["max_weekly_tss"])

    def test_equal_values_at_tertile_boundary_are_not_split(self):
        loads = [10, 20, 30, 40, 40, 40, 50, 60, 70]
        blocks = [_block(index, tss, float(index)) for index, tss in enumerate(loads)]
        result = analyze_load_dose_response(blocks)
        self.assertEqual(result["status"], "VALID")
        membership = {}
        for group in result["groups"]:
            for block_id in group["block_ids"]:
                membership[block_id] = group["group_id"]
        tied = [block for block in blocks if block["average_weekly_tss"] == 40]
        groups = {membership[f"{block['start_date']}|{block['end_date']}|{block['load_start']}|{block['load_end']}"] for block in tied}
        self.assertEqual(len(groups), 1)

    def test_impossible_split_without_breaking_ties(self):
        loads = [100] * 7 + [200, 300]
        blocks = [_block(index, tss, 1.0) for index, tss in enumerate(loads)]
        result = analyze_load_dose_response(blocks)
        self.assertEqual(result["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_BLOCKS_PER_GROUP", result["quality_reasons"])
        self.assertEqual(result["groups"], [])

    def test_constant_training_load(self):
        blocks = [_block(index, 200, float(index)) for index in range(9)]
        result = analyze_load_dose_response(blocks)
        self.assertEqual(result["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_DISTINCT_LOAD_LEVELS", result["quality_reasons"])
        self.assertIn("LIMITED_LOAD_VARIATION", result["quality_flags"])

    def test_constant_performance_change_is_summarized(self):
        blocks = [_block(index, 100 + index * 20, 1.5) for index in range(9)]
        result = analyze_load_dose_response(blocks)
        self.assertEqual(result["status"], "VALID")
        for group in result["groups"]:
            self.assertEqual(group["median_speed_change_pct"], 1.5)
            self.assertEqual(group["improved_block_count"], group["block_count"])
        self.assertEqual(result["comparisons"]["middle_minus_lower_pp"], 0.0)

    def test_limited_load_variation_is_reported(self):
        blocks = [_block(index, 300 + index, 0.2 * index) for index in range(9)]
        result = analyze_load_dose_response(blocks)
        self.assertEqual(result["status"], "VALID")
        self.assertIn("LIMITED_LOAD_VARIATION", result["quality_flags"])

    def test_positive_and_negative_association_do_not_change_bounds(self):
        loads = [100, 110, 120, 200, 210, 220, 300, 310, 320]
        positive = analyze_load_dose_response(
            [_block(index, tss, float(index)) for index, tss in enumerate(loads)]
        )
        negative = analyze_load_dose_response(
            [_block(index, tss, float(8 - index)) for index, tss in enumerate(loads)]
        )
        self.assertEqual(positive["status"], "VALID")
        self.assertEqual(negative["status"], "VALID")
        for left, right in zip(positive["groups"], negative["groups"]):
            self.assertEqual(left["min_weekly_tss"], right["min_weekly_tss"])
            self.assertEqual(left["max_weekly_tss"], right["max_weekly_tss"])
            self.assertEqual(left["block_ids"], right["block_ids"])
        self.assertGreater(positive["groups"][2]["median_speed_change_pct"], positive["groups"][0]["median_speed_change_pct"])
        self.assertLess(negative["groups"][2]["median_speed_change_pct"], negative["groups"][0]["median_speed_change_pct"])

    def test_negative_changes_and_zero_tss(self):
        loads = [0, 0, 0, 40, 50, 60, 80, 90, 100]
        changes = [-2.0, -1.5, -1.0, -0.5, -0.4, -0.2, -3.0, -2.5, -2.2]
        result = analyze_load_dose_response(
            [_block(index, tss, change) for index, (tss, change) in enumerate(zip(loads, changes))]
        )
        self.assertEqual(result["status"], "VALID")
        lower = result["groups"][0]
        self.assertEqual(lower["min_weekly_tss"], 0)
        self.assertEqual(lower["declined_block_count"], 3)
        self.assertEqual(lower["improved_block_count"], 0)
        self.assertLess(lower["median_speed_change_pct"], 0)

    def test_nan_infinity_none_and_negative_tss_are_excluded(self):
        blocks = _hand_blocks()
        blocks.append(_block(20, None, 1.0))
        blocks.append(_block(21, math.nan, 1.0))
        blocks.append(_block(22, math.inf, 1.0))
        blocks.append(_block(23, -4, 1.0))
        blocks.append(_block(24, 150, math.nan))
        blocks.append(_block(25, 160, None))
        result = analyze_load_dose_response(blocks)
        self.assertEqual(result["valid_block_count"], 9)
        self.assertEqual(result["status"], "VALID")
        self.assertEqual(result["groups"][0]["median_speed_change_pct"], 0.5)

    def test_zero_change_is_unchanged(self):
        changes = [0.0, 0.0, 0.0, 1.0, 0.0, -1.0, 0.0, 0.0, 0.0]
        blocks = [_block(index, 100 + index * 15, change) for index, change in enumerate(changes)]
        result = analyze_load_dose_response(blocks)
        lower = result["groups"][0]
        self.assertEqual(lower["unchanged_block_count"], 3)
        self.assertEqual(lower["median_speed_change_pct"], 0.0)
        self.assertTrue(lower["median_direction_stable"])

    def test_unstable_median_when_one_block_is_removed(self):
        loads = [100, 110, 120, 200, 210, 220, 300, 310, 320]
        changes = [2.0, 1.0, -3.0, 0.4, 0.5, 0.6, 1.0, 1.1, 1.2]
        result = analyze_load_dose_response(
            [_block(index, tss, change) for index, (tss, change) in enumerate(zip(loads, changes))]
        )
        lower = result["groups"][0]
        self.assertEqual(lower["median_speed_change_pct"], 1.0)
        self.assertFalse(lower["median_direction_stable"])
        self.assertLess(lower["leave_one_out_median_min_pct"], 0)
        self.assertIn("UNSTABLE_GROUP_MEDIAN", result["quality_flags"])

    def test_order_does_not_change_result(self):
        blocks = _hand_blocks()
        forward = analyze_load_dose_response(blocks)
        backward = analyze_load_dose_response(list(reversed(blocks)))
        self.assertEqual(forward, backward)

    def test_duplicate_blocks_are_not_counted_twice(self):
        blocks = _hand_blocks()
        duplicate = deepcopy(blocks[0])
        result = analyze_load_dose_response(blocks + [duplicate, deepcopy(blocks[4])])
        self.assertEqual(result["valid_block_count"], 9)
        self.assertEqual(sum(group["block_count"] for group in result["groups"]), 9)

    def test_changed_performance_does_not_move_bounds(self):
        original = analyze_load_dose_response(_hand_blocks())
        altered_blocks = _hand_blocks()
        for block in altered_blocks:
            block["speed_change_pct"] = -block["speed_change_pct"]
        altered = analyze_load_dose_response(altered_blocks)
        for left, right in zip(original["groups"], altered["groups"]):
            self.assertEqual(left["min_weekly_tss"], right["min_weekly_tss"])
            self.assertEqual(left["max_weekly_tss"], right["max_weekly_tss"])
            self.assertEqual(left["block_ids"], right["block_ids"])


class LoadDoseResponseIntegrationTests(unittest.TestCase):
    def setUp(self):
        from tests.test_load_speed_response import LoadSpeedResponseTests

        self.fixture = LoadSpeedResponseTests("test_positive_association")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_nine_seeded_blocks_keep_correlation_and_add_dose_response(self):
        loads = [20, 30, 40, 50, 60, 70, 80, 90, 100]
        changes = [0.4, 0.6, 0.8, 1.0, 1.2, 1.4, 1.6, 1.8, 2.0]
        self.fixture.seed_blocks(loads, changes, months=36)
        payload = load_speed_response(self.fixture.db, AS_OF, 36, 150)
        valid = self.fixture.valid_blocks(payload)
        self.assertEqual(payload["valid_block_count"], 9)
        self.assertEqual(payload["correlation"]["status"], "VALID")
        expected = spearman_rho(
            [block["average_weekly_tss"] for block in valid],
            [block["speed_change_pct"] for block in valid],
        )
        self.assertAlmostEqual(payload["correlation"]["spearman_rho"], expected)
        dose = payload["dose_response"]
        self.assertEqual(dose["status"], "VALID")
        self.assertEqual(dose["valid_block_count"], 9)
        self.assertEqual(sum(group["block_count"] for group in dose["groups"]), 9)
        self.assertNotIn("recommended_tss", dose)
        self.assertNotIn("optimal_tss", payload)
        self.assertIn("marginal_response", dose)
        self.assertNotIn("recommended_tss", dose["marginal_response"])

    def test_eight_blocks_keep_existing_correlation_rules(self):
        loads = [20, 30, 40, 50, 60, 70, 80, 90]
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        self.fixture.seed_blocks(loads, changes, months=24)
        payload = load_speed_response(self.fixture.db, AS_OF, 24, 150)
        self.assertEqual(payload["correlation"]["status"], "VALID")
        self.assertEqual(payload["dose_response"]["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_BLOCKS", payload["dose_response"]["quality_reasons"])

    def test_dose_response_adds_no_database_queries(self):
        self.fixture.seed_blocks(
            [20, 30, 40, 50, 60, 70, 80, 90, 100],
            [1, 1, 1, 1, 1, 1, 1, 1, 1],
            months=36,
        )
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.fixture.engine, "before_cursor_execute", capture)
        before_changes = self.fixture.db.connection().connection.total_changes
        load_speed_response(self.fixture.db, AS_OF, 36, 150)
        selects = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        event.remove(self.fixture.engine, "before_cursor_execute", capture)
        self.assertEqual(self.fixture.db.connection().connection.total_changes, before_changes)
        self.assertGreater(selects, 0)
        statements.clear()
        event.listen(self.fixture.engine, "before_cursor_execute", capture)
        analyze_load_dose_response([])
        event.remove(self.fixture.engine, "before_cursor_execute", capture)
        self.assertEqual(statements, [])


def _pattern_blocks(lower_change, middle_change, higher_change, lower_tss=110, middle_tss=210, higher_tss=310):
    loads = [lower_tss - 10, lower_tss, lower_tss + 10, middle_tss - 10, middle_tss, middle_tss + 10, higher_tss - 10, higher_tss, higher_tss + 10]
    changes = [lower_change, lower_change, lower_change, middle_change, middle_change, middle_change, higher_change, higher_change, higher_change]
    return [_block(index, tss, change) for index, (tss, change) in enumerate(zip(loads, changes))]


class LoadMarginalResponseTests(unittest.TestCase):
    def test_named_marginal_thresholds(self):
        self.assertEqual(MARGINAL_MIN_MEDIAN_SEPARATION_FRACTION, 0.05)
        self.assertEqual(MARGINAL_NEAR_ZERO_PP_PER_100_TSS, 0.25)
        self.assertEqual(MARGINAL_DIMINISHING_RATIO, 0.50)

    def test_hand_calculated_unequal_tss_distances(self):
        loads = [100, 110, 120, 200, 220, 240, 400, 450, 500]
        changes = [0.5, 1.0, 1.5, 2.5, 3.0, 3.5, 3.2, 3.4, 3.6]
        result = analyze_load_dose_response(
            [_block(index, tss, change) for index, (tss, change) in enumerate(zip(loads, changes))]
        )
        marginal = result["marginal_response"]
        self.assertEqual(result["groups"][0]["median_weekly_tss"], 110)
        self.assertEqual(result["groups"][1]["median_weekly_tss"], 220)
        self.assertEqual(result["groups"][2]["median_weekly_tss"], 450)
        self.assertEqual(marginal["lower_to_middle_tss_delta"], 110)
        self.assertEqual(marginal["middle_to_higher_tss_delta"], 230)
        self.assertAlmostEqual(marginal["lower_to_middle_pp_per_100_tss"], 2.0 / 110 * 100)
        self.assertAlmostEqual(marginal["middle_to_higher_pp_per_100_tss"], 0.4 / 230 * 100)
        self.assertAlmostEqual(
            marginal["slope_change_pp_per_100_tss"],
            marginal["middle_to_higher_pp_per_100_tss"] - marginal["lower_to_middle_pp_per_100_tss"],
        )
        self.assertEqual(marginal["observed_pattern"], "POSSIBLE_PLATEAU")
        self.assertEqual(result["groups"][0]["block_ids"], result["groups"][0]["block_ids"])

    def test_continued_positive_diminishing_plateau_and_reversal(self):
        continued = analyze_load_dose_response(_pattern_blocks(0.0, 2.0, 4.0))["marginal_response"]
        diminishing = analyze_load_dose_response(_pattern_blocks(0.0, 2.0, 3.0))["marginal_response"]
        plateau = analyze_load_dose_response(_pattern_blocks(0.0, 2.0, 2.2))["marginal_response"]
        reversal = analyze_load_dose_response(_pattern_blocks(0.0, 2.0, 1.0))["marginal_response"]
        self.assertEqual(continued["observed_pattern"], "CONTINUED_POSITIVE_ASSOCIATION")
        self.assertEqual(diminishing["observed_pattern"], "POSSIBLE_DIMINISHING_RETURNS")
        self.assertEqual(plateau["observed_pattern"], "POSSIBLE_PLATEAU")
        self.assertEqual(reversal["observed_pattern"], "POSSIBLE_REVERSAL")
        self.assertAlmostEqual(continued["lower_to_middle_pp_per_100_tss"], 2.0)
        self.assertAlmostEqual(continued["middle_to_higher_pp_per_100_tss"], 2.0)

    def test_negative_association_and_negative_medians_are_not_diminishing(self):
        declining = analyze_load_dose_response(_pattern_blocks(3.0, 2.0, 1.0))["marginal_response"]
        negative = analyze_load_dose_response(_pattern_blocks(-1.0, -2.0, -3.0))["marginal_response"]
        flat = analyze_load_dose_response(_pattern_blocks(1.5, 1.5, 1.5))["marginal_response"]
        self.assertEqual(declining["observed_pattern"], "NO_CLEAR_PATTERN")
        self.assertEqual(negative["observed_pattern"], "NO_CLEAR_PATTERN")
        self.assertEqual(flat["observed_pattern"], "NO_CLEAR_PATTERN")
        self.assertLess(negative["lower_to_middle_pp_per_100_tss"], 0)

    def test_exact_thresholds(self):
        self.assertEqual(classify_marginal_pattern(0.25, 1.0), "NO_CLEAR_PATTERN")
        self.assertEqual(classify_marginal_pattern(0.2500001, 0.25), "POSSIBLE_PLATEAU")
        self.assertEqual(classify_marginal_pattern(2.0, 1.0), "POSSIBLE_DIMINISHING_RETURNS")
        self.assertEqual(classify_marginal_pattern(2.0, 1.0000001), "CONTINUED_POSITIVE_ASSOCIATION")
        self.assertEqual(classify_marginal_pattern(1.0, -0.25), "POSSIBLE_PLATEAU")
        self.assertEqual(classify_marginal_pattern(1.0, -0.2500001), "POSSIBLE_REVERSAL")

    def test_identical_and_small_median_separation(self):
        identical = analyze_load_marginal_response(
            {
                "status": "VALID",
                "quality_flags": [],
                "groups": [
                    {"group_id": "LOWER_LOAD", "median_weekly_tss": 200, "median_speed_change_pct": 1.0},
                    {"group_id": "MIDDLE_LOAD", "median_weekly_tss": 200, "median_speed_change_pct": 2.0},
                    {"group_id": "HIGHER_LOAD", "median_weekly_tss": 300, "median_speed_change_pct": 3.0},
                ],
            }
        )
        small = analyze_load_marginal_response(
            {
                "status": "VALID",
                "quality_flags": [],
                "groups": [
                    {"group_id": "LOWER_LOAD", "median_weekly_tss": 200, "median_speed_change_pct": 1.0},
                    {"group_id": "MIDDLE_LOAD", "median_weekly_tss": 205, "median_speed_change_pct": 2.0},
                    {"group_id": "HIGHER_LOAD", "median_weekly_tss": 210, "median_speed_change_pct": 3.0},
                ],
            }
        )
        self.assertEqual(identical["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_TSS_SEPARATION", identical["quality_reasons"])
        self.assertEqual(small["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_TSS_SEPARATION", small["quality_reasons"])

    def test_missing_nan_and_infinity(self):
        for bad in (None, math.nan, math.inf):
            result = analyze_load_marginal_response(
                {
                    "status": "VALID",
                    "quality_flags": [],
                    "groups": [
                        {"group_id": "LOWER_LOAD", "median_weekly_tss": 100, "median_speed_change_pct": 1.0},
                        {"group_id": "MIDDLE_LOAD", "median_weekly_tss": bad, "median_speed_change_pct": 2.0},
                        {"group_id": "HIGHER_LOAD", "median_weekly_tss": 300, "median_speed_change_pct": 3.0},
                    ],
                }
            )
            self.assertEqual(result["status"], "INSUFFICIENT_DATA")
            self.assertIsNone(result["lower_to_middle_pp_per_100_tss"])

    def test_limited_variation_suppresses_interpretation(self):
        loads = [186, 188, 190, 198, 200, 202, 210, 212, 214]
        result = analyze_load_dose_response(
            [_block(index, tss, float(index)) for index, tss in enumerate(loads)]
        )
        marginal = result["marginal_response"]
        self.assertEqual(result["status"], "VALID")
        self.assertIn("LIMITED_LOAD_VARIATION", result["quality_flags"])
        self.assertEqual(marginal["status"], "VALID")
        self.assertIn("LIMITED_LOAD_VARIATION", marginal["quality_flags"])
        self.assertEqual(marginal["observed_pattern"], "CONTINUED_POSITIVE_ASSOCIATION")
        self.assertFalse(marginal["interpretation_available"])

    def test_grouping_is_unchanged_by_marginal_analysis(self):
        result = analyze_load_dose_response(_hand_blocks())
        before = [(group["group_id"], group["block_ids"], group["median_weekly_tss"]) for group in result["groups"]]
        again = analyze_load_dose_response(_hand_blocks())
        after = [(group["group_id"], group["block_ids"], group["median_weekly_tss"]) for group in again["groups"]]
        self.assertEqual(before, after)
        self.assertEqual(result["comparisons"], again["comparisons"])

    def test_leave_one_out_preserves_original_group_membership(self):
        blocks = _pattern_blocks(0.0, 2.0, 4.0)
        result = analyze_load_dose_response(blocks)
        rows = {
            f"{block['start_date']}|{block['end_date']}|{block['load_start']}|{block['load_end']}": {
                "tss": block["average_weekly_tss"],
                "change": block["speed_change_pct"],
            }
            for block in blocks
        }
        grouped = {
            group["group_id"]: [rows[block_id] for block_id in group["block_ids"]]
            for group in result["groups"]
        }
        original_ids = [tuple(group["block_ids"]) for group in result["groups"]]
        members = [(group_id, row) for group_id in ("LOWER_LOAD", "MIDDLE_LOAD", "HIGHER_LOAD") for row in grouped[group_id]]
        expected_lower = []
        expected_higher = []
        for removed_index in range(len(members)):
            remaining = {"LOWER_LOAD": [], "MIDDLE_LOAD": [], "HIGHER_LOAD": []}
            for index, (group_id, row) in enumerate(members):
                if index != removed_index:
                    remaining[group_id].append(row)
            medians = []
            for group_id in ("LOWER_LOAD", "MIDDLE_LOAD", "HIGHER_LOAD"):
                medians.append((
                    float(median([row["tss"] for row in remaining[group_id]])),
                    float(median([row["change"] for row in remaining[group_id]])),
                ))
            lower_delta = medians[1][0] - medians[0][0]
            higher_delta = medians[2][0] - medians[1][0]
            expected_lower.append((medians[1][1] - medians[0][1]) / lower_delta * 100)
            expected_higher.append((medians[2][1] - medians[1][1]) / higher_delta * 100)
        marginal = analyze_load_marginal_response(
            {
                "status": "VALID",
                "groups": result["groups"],
                "quality_flags": result["quality_flags"],
                "quality_reasons": [],
            },
            grouped,
        )
        self.assertEqual([tuple(group["block_ids"]) for group in result["groups"]], original_ids)
        self.assertEqual(marginal["sensitivity"]["leave_one_out_valid_count"], 9)
        self.assertAlmostEqual(marginal["sensitivity"]["lower_slope_min"], min(expected_lower))
        self.assertAlmostEqual(marginal["sensitivity"]["lower_slope_max"], max(expected_lower))
        self.assertAlmostEqual(marginal["sensitivity"]["higher_slope_min"], min(expected_higher))
        self.assertAlmostEqual(marginal["sensitivity"]["higher_slope_max"], max(expected_higher))

    def test_leave_one_out_keeps_membership_and_can_change_pattern(self):
        blocks = _pattern_blocks(0.0, 2.0, 2.2)
        blocks[-1]["speed_change_pct"] = 8.0
        result = analyze_load_dose_response(blocks)
        marginal = result["marginal_response"]
        sensitivity = marginal["sensitivity"]
        self.assertEqual(sensitivity["leave_one_out_total_count"], 9)
        self.assertGreaterEqual(sensitivity["leave_one_out_valid_count"], 1)
        self.assertEqual(
            sensitivity["leave_one_out_valid_count"] + sensitivity["leave_one_out_invalid_count"],
            sensitivity["leave_one_out_total_count"],
        )
        self.assertIn(marginal["pattern_stability"], {"STABLE", "MODERATE", "UNSTABLE", "INSUFFICIENT_DATA"})
        if sensitivity["leave_one_out_valid_count"]:
            self.assertAlmostEqual(
                sensitivity["same_pattern_pct"],
                100.0 * sensitivity["same_pattern_count"] / sensitivity["leave_one_out_valid_count"],
            )
        stable = analyze_load_dose_response(_pattern_blocks(0.0, 2.0, 4.0))["marginal_response"]
        self.assertEqual(stable["observed_pattern"], "CONTINUED_POSITIVE_ASSOCIATION")
        self.assertEqual(stable["sensitivity"]["leave_one_out_valid_count"], 9)
        self.assertEqual(stable["pattern_stability"], "STABLE")
        self.assertTrue(stable["interpretation_available"])
        unstable_blocks = _pattern_blocks(0.0, 2.0, 3.0)
        unstable_blocks[6]["speed_change_pct"] = 0.0
        unstable_blocks[7]["speed_change_pct"] = 3.0
        unstable_blocks[8]["speed_change_pct"] = 4.0
        unstable = analyze_load_dose_response(unstable_blocks)
        self.assertEqual(unstable["status"], "VALID")
        self.assertEqual(len(unstable["groups"]), 3)
        self.assertEqual(unstable["marginal_response"]["pattern_stability"], "UNSTABLE")
        self.assertLess(
            unstable["marginal_response"]["sensitivity"]["same_pattern_count"],
            unstable["marginal_response"]["sensitivity"]["leave_one_out_valid_count"],
        )
        self.assertFalse(unstable["marginal_response"]["interpretation_available"])
        self.assertIn("UNSTABLE_DOSE_RESPONSE_PATTERN", unstable["marginal_response"]["quality_flags"])

    def test_invalid_sensitivity_iterations_are_counted(self):
        grouped = {
            "LOWER_LOAD": [{"tss": 100, "change": 0.0}, {"tss": 110, "change": 0.0}],
            "MIDDLE_LOAD": [{"tss": 200, "change": 2.0}, {"tss": 210, "change": 2.0}, {"tss": 220, "change": 2.0}],
            "HIGHER_LOAD": [{"tss": 300, "change": 4.0}, {"tss": 310, "change": 4.0}, {"tss": 320, "change": 4.0}],
        }
        result = analyze_load_marginal_response(
            {
                "status": "VALID",
                "quality_flags": [],
                "groups": [
                    {"group_id": "LOWER_LOAD", "median_weekly_tss": 105, "median_speed_change_pct": 0.0},
                    {"group_id": "MIDDLE_LOAD", "median_weekly_tss": 210, "median_speed_change_pct": 2.0},
                    {"group_id": "HIGHER_LOAD", "median_weekly_tss": 310, "median_speed_change_pct": 4.0},
                ],
            },
            grouped,
        )
        sensitivity = result["sensitivity"]
        self.assertGreater(sensitivity["leave_one_out_invalid_count"], 0)
        self.assertEqual(sensitivity["pattern_stability"], "INSUFFICIENT_DATA")
        self.assertIn("INCOMPLETE_SENSITIVITY_ANALYSIS", result["quality_flags"])
        self.assertFalse(result["interpretation_available"])


if __name__ == "__main__":
    unittest.main()
