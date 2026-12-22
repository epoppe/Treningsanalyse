"""Historisk underbygde individuelle belastningsområder for ukentlig TSS."""

from __future__ import annotations

import unittest
from copy import deepcopy
from datetime import date, timedelta
from unittest.mock import patch

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Base
from app.services.individual_load_range_service import (
    RANGE_MINIMUM_GROUP_BLOCKS,
    RANGE_MINIMUM_HALF_BLOCKS,
    analyze_individual_load_ranges,
    split_date_for,
)
from app.services.load_dose_response_service import analyze_load_dose_response, block_identity
from app.services.load_speed_response_service import load_speed_response
from app.services.training_response_service import TrainingResponseService
from tests.sqlite_test_utils import make_memory_engine
from tests.test_load_speed_response import AS_OF

PERIOD = {"start": "2024-01-01", "end": "2025-12-31"}
SPLIT = split_date_for(date(2024, 1, 1), date(2025, 12, 31))


def _block(index: int, tss, change, load_end: str, **extra):
    start = date(2023, 1, 1) + timedelta(days=index * 70)
    end = start + timedelta(days=69)
    load_end_day = date.fromisoformat(load_end)
    payload = {
        "block_index": index,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "load_start": (load_end_day - timedelta(days=27)).isoformat(),
        "load_end": load_end,
        "average_weekly_tss": tss,
        "speed_change_pct": change,
    }
    payload.update(extra)
    return payload


def _evaluate(blocks):
    dose = analyze_load_dose_response(blocks)
    return dose, analyze_individual_load_ranges(blocks, dose, PERIOD)


def _group(result, group_id):
    return next(group for group in result["groups"] if group["group_id"] == group_id)


def _qualifying_blocks():
    """Tolv blokker: lavere gruppe har fire konsistent positive perioder, 2 + 2."""
    return [
        _block(0, 100, 1.0, "2024-03-01"),
        _block(1, 110, 1.2, "2024-06-01"),
        _block(2, 120, 1.1, "2025-03-01"),
        _block(3, 130, 1.4, "2025-06-01"),
        _block(4, 250, 0.2, "2024-04-01"),
        _block(5, 260, -0.4, "2024-08-01"),
        _block(6, 270, 0.1, "2025-04-01"),
        _block(7, 280, -0.2, "2025-08-01"),
        _block(8, 400, -1.0, "2024-05-01"),
        _block(9, 410, -0.5, "2024-09-01"),
        _block(10, 420, 0.3, "2025-05-01"),
        _block(11, 430, -0.1, "2025-09-01"),
    ]


class IndividualLoadRangeTests(unittest.TestCase):
    def test_named_criteria(self):
        self.assertEqual(RANGE_MINIMUM_GROUP_BLOCKS, 4)
        self.assertEqual(RANGE_MINIMUM_HALF_BLOCKS, 2)
        self.assertEqual(SPLIT.isoformat(), "2024-12-31")

    def test_zero_valid_blocks_qualify_none(self):
        dose, result = _evaluate([])
        self.assertEqual(dose["status"], "INSUFFICIENT_DATA")
        self.assertEqual(result["status"], "INSUFFICIENT_DATA")
        self.assertEqual(result["qualified_range_ids"], [])
        self.assertEqual(result["qualified_range_count"], 0)
        self.assertEqual(result["groups"], [])

    def test_three_blocks_in_a_group_do_not_qualify(self):
        blocks = [
            _block(0, 100, 1.0, "2024-03-01"),
            _block(1, 110, 1.2, "2024-06-01"),
            _block(2, 120, 1.1, "2025-03-01"),
            _block(3, 200, 0.4, "2024-04-01"),
            _block(4, 210, 0.5, "2024-08-01"),
            _block(5, 220, 0.6, "2025-04-01"),
            _block(6, 300, 0.2, "2024-05-01"),
            _block(7, 310, 0.3, "2024-09-01"),
            _block(8, 320, 0.1, "2025-05-01"),
        ]
        dose, result = _evaluate(blocks)
        self.assertEqual(dose["status"], "VALID")
        self.assertTrue(all(group["block_count"] == 3 for group in dose["groups"]))
        self.assertEqual(result["qualified_range_ids"], [])
        for group in result["groups"]:
            self.assertEqual(group["status"], "INSUFFICIENT_DATA")
            self.assertIn("INSUFFICIENT_GROUP_BLOCKS", group["quality_reasons"])

    def test_four_blocks_split_two_and_two_can_qualify(self):
        dose, result = _evaluate(_qualifying_blocks())
        self.assertEqual(dose["status"], "VALID")
        lower = _group(result, "LOWER_LOAD")
        self.assertEqual(lower["block_count"], 4)
        self.assertEqual(lower["early_period_summary"]["block_count"], 2)
        self.assertEqual(lower["late_period_summary"]["block_count"], 2)
        self.assertEqual(lower["status"], "REPEATED_POSITIVE_HISTORY")
        self.assertEqual(result["qualified_range_ids"], ["LOWER_LOAD"])
        self.assertGreater(lower["leave_one_out_median_min_pct"], 0)
        dose_lower = next(group for group in dose["groups"] if group["group_id"] == "LOWER_LOAD")
        self.assertEqual(lower["leave_one_out_median_min_pct"], dose_lower["leave_one_out_median_min_pct"])
        self.assertEqual(lower["min_weekly_tss"], dose_lower["min_weekly_tss"])
        self.assertEqual(lower["max_weekly_tss"], dose_lower["max_weekly_tss"])

    def test_four_blocks_in_one_half_are_insufficient(self):
        blocks = _qualifying_blocks()
        for block in blocks[:4]:
            block["load_end"] = "2025-06-01"
            block["load_start"] = "2025-05-05"
        dose, result = _evaluate(blocks)
        self.assertEqual(dose["status"], "VALID")
        lower = _group(result, "LOWER_LOAD")
        self.assertEqual(lower["block_count"], 4)
        self.assertEqual(lower["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_TEMPORAL_COVERAGE", lower["quality_reasons"])
        self.assertEqual(result["qualified_range_ids"], [])

    def test_positive_overall_median_with_negative_half_does_not_qualify(self):
        blocks = _qualifying_blocks()
        blocks[0]["speed_change_pct"] = -1.0
        blocks[1]["speed_change_pct"] = -0.4
        blocks[2]["speed_change_pct"] = 2.0
        blocks[3]["speed_change_pct"] = 3.0
        _dose, result = _evaluate(blocks)
        lower = _group(result, "LOWER_LOAD")
        self.assertGreater(lower["median_speed_change_pct"], 0)
        self.assertLess(lower["early_period_summary"]["median_speed_change_pct"], 0)
        self.assertEqual(lower["status"], "NO_CLEAR_REPEATED_POSITIVE_HISTORY")
        self.assertIn("NONPOSITIVE_EARLY_MEDIAN", lower["quality_reasons"])
        self.assertNotIn("LOWER_LOAD", result["qualified_range_ids"])

        blocks = _qualifying_blocks()
        blocks[0]["speed_change_pct"] = 2.0
        blocks[1]["speed_change_pct"] = 3.0
        blocks[2]["speed_change_pct"] = -1.0
        blocks[3]["speed_change_pct"] = -0.4
        _dose, late = _evaluate(blocks)
        lower = _group(late, "LOWER_LOAD")
        self.assertGreater(lower["median_speed_change_pct"], 0)
        self.assertLess(lower["late_period_summary"]["median_speed_change_pct"], 0)
        self.assertEqual(lower["status"], "NO_CLEAR_REPEATED_POSITIVE_HISTORY")
        self.assertIn("NONPOSITIVE_LATE_MEDIAN", lower["quality_reasons"])

    def test_one_extreme_positive_block_does_not_qualify(self):
        blocks = _qualifying_blocks()
        blocks[0]["speed_change_pct"] = -1.0
        blocks[1]["speed_change_pct"] = -0.5
        blocks[2]["speed_change_pct"] = 0.0
        blocks[3]["speed_change_pct"] = 20.0
        _dose, result = _evaluate(blocks)
        lower = _group(result, "LOWER_LOAD")
        self.assertNotEqual(lower["status"], "REPEATED_POSITIVE_HISTORY")
        self.assertEqual(result["qualified_range_ids"], [])

    def test_leave_one_out_median_zero_or_negative_does_not_qualify(self):
        blocks = _qualifying_blocks()
        dose = analyze_load_dose_response(blocks)
        lower = next(group for group in dose["groups"] if group["group_id"] == "LOWER_LOAD")
        lower["leave_one_out_median_min_pct"] = 0.0
        zero = analyze_individual_load_ranges(blocks, dose, PERIOD)
        self.assertEqual(_group(zero, "LOWER_LOAD")["status"], "NO_CLEAR_REPEATED_POSITIVE_HISTORY")
        self.assertIn("NONPOSITIVE_LEAVE_ONE_OUT", _group(zero, "LOWER_LOAD")["quality_reasons"])

        dose = analyze_load_dose_response(blocks)
        lower = next(group for group in dose["groups"] if group["group_id"] == "LOWER_LOAD")
        lower["leave_one_out_median_min_pct"] = -0.2
        negative = analyze_individual_load_ranges(blocks, dose, PERIOD)
        self.assertNotEqual(_group(negative, "LOWER_LOAD")["status"], "REPEATED_POSITIVE_HISTORY")
        self.assertEqual(negative["qualified_range_ids"], [])

    def test_two_qualified_groups_stay_separate(self):
        blocks = [
            _block(0, 100, 1.0, "2024-03-01"),
            _block(1, 110, 1.2, "2024-06-01"),
            _block(2, 120, 1.1, "2025-03-01"),
            _block(3, 130, 1.4, "2025-06-01"),
            _block(4, 220, 0.8, "2024-04-01"),
            _block(5, 230, 0.9, "2024-08-01"),
            _block(6, 240, 1.0, "2025-04-01"),
            _block(7, 250, 1.1, "2025-08-01"),
            _block(8, 400, -1.0, "2024-05-01"),
            _block(9, 410, -0.2, "2025-05-01"),
            _block(10, 420, 0.1, "2024-09-01"),
            _block(11, 430, -0.4, "2025-09-01"),
        ]
        dose, result = _evaluate(blocks)
        self.assertEqual(dose["status"], "VALID")
        self.assertEqual(result["qualified_range_ids"], ["LOWER_LOAD", "MIDDLE_LOAD"])
        self.assertEqual(result["qualified_range_count"], 2)
        lower = _group(result, "LOWER_LOAD")
        middle = _group(result, "MIDDLE_LOAD")
        self.assertLess(lower["max_weekly_tss"], middle["min_weekly_tss"])
        self.assertNotEqual(
            (lower["min_weekly_tss"], lower["max_weekly_tss"]),
            (middle["min_weekly_tss"], middle["max_weekly_tss"]),
        )

    def test_no_qualified_group_returns_no_candidate(self):
        blocks = _qualifying_blocks()
        for block in blocks:
            block["speed_change_pct"] = -abs(float(block["speed_change_pct"])) - 0.1
        _dose, result = _evaluate(blocks)
        self.assertEqual(result["qualified_range_ids"], [])
        self.assertEqual(result["qualified_range_count"], 0)
        self.assertIn("NO_QUALIFIED_RANGE", result["quality_reasons"])
        self.assertTrue(all(group["status"] != "REPEATED_POSITIVE_HISTORY" for group in result["groups"]))

    def test_zero_tss_in_valid_block_is_kept(self):
        blocks = _qualifying_blocks()
        blocks[0]["average_weekly_tss"] = 0
        dose, result = _evaluate(blocks)
        self.assertEqual(dose["status"], "VALID")
        lower = _group(result, "LOWER_LOAD")
        self.assertEqual(lower["min_weekly_tss"], 0)
        self.assertEqual(lower["status"], "REPEATED_POSITIVE_HISTORY")

    def test_equal_tss_values_are_not_split(self):
        blocks = _qualifying_blocks()
        blocks[1]["average_weekly_tss"] = 100
        dose, result = _evaluate(blocks)
        identities = {block_identity(blocks[0]), block_identity(blocks[1])}
        owners = [
            group["group_id"]
            for group in dose["groups"]
            if identities.intersection(group["block_ids"])
        ]
        self.assertEqual(len(set(owners)), 1)
        lower = _group(result, "LOWER_LOAD")
        dose_lower = next(group for group in dose["groups"] if group["group_id"] == "LOWER_LOAD")
        self.assertEqual(lower["min_weekly_tss"], dose_lower["min_weekly_tss"])
        self.assertEqual(lower["max_weekly_tss"], dose_lower["max_weekly_tss"])

    def test_group_boundaries_are_unchanged(self):
        blocks = _qualifying_blocks()
        dose, result = _evaluate(blocks)
        for dose_group, range_group in zip(dose["groups"], result["groups"]):
            self.assertEqual(range_group["group_id"], dose_group["group_id"])
            self.assertEqual(range_group["min_weekly_tss"], dose_group["min_weekly_tss"])
            self.assertEqual(range_group["max_weekly_tss"], dose_group["max_weekly_tss"])
            self.assertEqual(range_group["block_count"], dose_group["block_count"])

    def test_duplicate_or_unknown_identities_are_not_extra_evidence(self):
        blocks = _qualifying_blocks()
        dose = analyze_load_dose_response(blocks)
        lower = next(group for group in dose["groups"] if group["group_id"] == "LOWER_LOAD")
        lower["block_ids"] = list(lower["block_ids"]) + [lower["block_ids"][0], "unknown|block|id|x"]
        result = analyze_individual_load_ranges(blocks + [deepcopy(blocks[0])], dose, PERIOD)
        self.assertEqual(_group(result, "LOWER_LOAD")["block_count"], 4)
        self.assertEqual(result["valid_block_count"], 12)

    def test_same_input_is_deterministic(self):
        blocks = _qualifying_blocks()
        first = _evaluate(blocks)[1]
        second = _evaluate(deepcopy(blocks))[1]
        self.assertEqual(first, second)

    def test_missing_recovery_data_is_not_a_negative_effect(self):
        blocks = _qualifying_blocks()
        for block in blocks:
            block["hrv"] = None
            block["sleep_hours"] = None
        _dose, result = _evaluate(blocks)
        self.assertEqual(_group(result, "LOWER_LOAD")["status"], "REPEATED_POSITIVE_HISTORY")
        self.assertNotIn("NEGATIVE", result["status"])
        empty = analyze_individual_load_ranges([], {"status": "INSUFFICIENT_DATA", "quality_reasons": ["INSUFFICIENT_BLOCKS"]}, PERIOD)
        self.assertEqual(empty["status"], "INSUFFICIENT_DATA")
        self.assertEqual(empty["qualified_range_ids"], [])

    def test_limited_variation_blocks_qualification(self):
        blocks = [
            _block(index, 100 + index, 1.0, "2024-03-01" if index < 5 else "2025-04-01")
            for index in range(9)
        ]
        dose, result = _evaluate(blocks)
        self.assertIn("LIMITED_LOAD_VARIATION", dose["quality_flags"])
        self.assertEqual(result["status"], "INSUFFICIENT_DATA")
        self.assertEqual(result["qualified_range_ids"], [])

    def test_split_uses_load_end_and_ignores_outcome_order(self):
        self.assertEqual(split_date_for(date(2024, 1, 1), date(2024, 1, 11)), date(2024, 1, 6))
        blocks = _qualifying_blocks()
        blocks[0]["load_end"] = SPLIT.isoformat()
        _dose, result = _evaluate(blocks)
        self.assertEqual(_group(result, "LOWER_LOAD")["early_period_summary"]["block_count"], 2)


class IndividualLoadRangeIntegrationTests(unittest.TestCase):
    def setUp(self):
        from tests.test_load_speed_response import LoadSpeedResponseTests

        self.helper = LoadSpeedResponseTests(methodName="test_positive_association")
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)

    def test_load_speed_response_adds_ranges_without_changing_dose(self):
        self.helper.seed_blocks([20, 30, 40, 50, 60, 70, 80, 90], [1, 2, 3, 4, 5, 6, 7, 8])
        payload = self.helper.payload()
        valid = self.helper.valid_blocks(payload)
        expected = analyze_load_dose_response(valid)
        self.assertEqual(payload["dose_response"], expected)
        self.assertEqual(
            payload["dose_response"]["marginal_response"],
            expected["marginal_response"],
        )
        ranges = payload["individual_load_ranges"]
        self.assertIn(ranges["status"], {"VALID", "INSUFFICIENT_DATA"})
        self.assertEqual(ranges["analysis_period"]["start"], payload["start_date"])
        self.assertEqual(ranges["analysis_period"]["end"], payload["end_date"])
        again = load_speed_response(self.helper.db, AS_OF, 24, 150)
        self.assertEqual(again["dose_response"], payload["dose_response"])
        self.assertEqual(again["individual_load_ranges"], ranges)

    def test_older_training_response_range_is_unchanged(self):
        from pathlib import Path

        source = Path(TrainingResponseService.analyze_dose_response.__code__.co_filename).read_text()
        self.assertIn("best_supported_historical_range", source)
        self.assertNotIn("individual_load_range", source)

    def test_range_analysis_does_not_add_queries(self):
        self.helper.seed_blocks([20, 30, 40, 50], [1, 2, 3, 4])
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.helper.engine, "before_cursor_execute", capture)
        with patch(
            "app.services.load_speed_response_service.analyze_individual_load_ranges",
            wraps=analyze_individual_load_ranges,
        ) as ranges:
            load_speed_response(self.helper.db, AS_OF, 24, 150)
            self.assertEqual(ranges.call_count, 1)
        event.remove(self.helper.engine, "before_cursor_execute", capture)
        selects = [statement for statement in statements if statement.lstrip().upper().startswith("SELECT")]
        self.assertGreater(len(selects), 0)
        self.assertFalse(any("individual_load" in statement.lower() for statement in statements))
        before = len(selects)
        statements.clear()
        event.listen(self.helper.engine, "before_cursor_execute", capture)
        load_speed_response(self.helper.db, AS_OF, 24, 150)
        event.remove(self.helper.engine, "before_cursor_execute", capture)
        after = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        self.assertEqual(before, after)

    def test_empty_database_response_stays_readable(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        db = Session(engine)
        self.addCleanup(db.close)
        payload = load_speed_response(db, date(2026, 12, 22), 36, 150)
        self.assertEqual(payload["valid_block_count"], 0)
        self.assertEqual(payload["individual_load_ranges"]["qualified_range_ids"], [])
        self.assertEqual(payload["individual_load_ranges"]["status"], "INSUFFICIENT_DATA")
        self.assertIn("dose_response", payload)
