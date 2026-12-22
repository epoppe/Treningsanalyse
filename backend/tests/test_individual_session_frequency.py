"""Historisk underbygde individuelle frekvenser for terskel- og VO2-økter."""

from __future__ import annotations

import tempfile
import unittest
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Base
from app.services.individual_load_range_service import analyze_individual_load_ranges, split_date_for
from app.services.individual_session_frequency_service import (
    analyze_threshold_individual_frequencies,
    analyze_vo2_individual_frequencies,
)
from app.services.load_dose_response_service import analyze_load_dose_response, block_identity
from app.services.threshold_dose_response_service import (
    GROUP_BOUNDS as THRESHOLD_GROUP_BOUNDS,
    analyze_threshold_dose_response,
    threshold_frequency_group,
)
from app.services.threshold_speed_response_service import threshold_speed_response
from app.services.vo2_dose_response_service import (
    GROUP_BOUNDS as VO2_GROUP_BOUNDS,
    analyze_vo2_dose_response,
    vo2_frequency_group,
)
from app.services.vo2_speed_response_service import vo2_speed_response
from app.storage import DataStorage
from tests.sqlite_test_utils import make_memory_engine

PERIOD = {"start": "2024-01-01", "end": "2025-12-31"}
SPLIT = split_date_for(date(2024, 1, 1), date(2025, 12, 31))
EARLY = ("2024-03-01", "2024-06-01")
LATE = ("2025-03-01", "2025-06-01")
AS_OF = date(2026, 12, 20)


def _block(
    index: int,
    count,
    change,
    load_end: str,
    *,
    kind: str = "threshold",
    unknown: int | None = 0,
    coverage: float | None = 100.0,
    valid: bool = True,
    tss: float | None = 200.0,
    threshold_count=2,
    running: int = 5,
):
    day = date(2024, 1, 1) + timedelta(days=index * 70)
    load_end_day = date.fromisoformat(load_end)
    classified = None if unknown is None else running - unknown
    payload = {
        "start_date": day.isoformat(),
        "end_date": (day + timedelta(days=69)).isoformat(),
        "load_start": (load_end_day - timedelta(days=27)).isoformat(),
        "load_end": load_end,
        "speed_change_pct": change,
        "average_weekly_tss": tss,
        "classification_coverage_pct": coverage,
        "unknown_running_activity_count": unknown,
        "running_activity_count": running,
        "classified_running_activity_count": classified,
        "threshold_session_count": count if kind == "threshold" else threshold_count,
    }
    if kind == "threshold":
        payload["threshold_valid"] = valid
    else:
        payload["vo2_valid"] = valid
        payload["vo2_session_count"] = count
        payload["threshold_session_count"] = threshold_count
    return payload


def _qualified_group(kind: str, count: int, *, start_index: int = 0, changes=(1.0, 1.2, 0.8, 1.1)):
    ends = EARLY + LATE
    return [
        _block(start_index + offset, count, changes[offset], ends[offset], kind=kind)
        for offset in range(4)
    ]


def _analyze(blocks, kind="threshold", **kwargs):
    if kind == "threshold":
        dose = analyze_threshold_dose_response(blocks)
        return dose, analyze_threshold_individual_frequencies(blocks, dose, PERIOD, **kwargs)
    dose = analyze_vo2_dose_response(blocks)
    return dose, analyze_vo2_individual_frequencies(blocks, dose, PERIOD, **kwargs)


def _group(result, group_id):
    return next(group for group in result["groups"] if group["group_id"] == group_id)


class IndividualSessionFrequencyTests(unittest.TestCase):
    def test_original_threshold_and_vo2_bounds_are_unchanged(self):
        self.assertEqual(
            THRESHOLD_GROUP_BOUNDS,
            (
                ("ZERO", 0, 0),
                ("ONE_TO_TWO", 1, 2),
                ("THREE_TO_FOUR", 3, 4),
                ("FIVE_TO_SIX", 5, 6),
                ("SEVEN_TO_EIGHT", 7, 8),
                ("NINE_OR_MORE", 9, None),
            ),
        )
        self.assertEqual(
            VO2_GROUP_BOUNDS,
            (
                ("ZERO", 0, 0),
                ("ONE_TO_TWO", 1, 2),
                ("THREE_TO_FOUR", 3, 4),
                ("FIVE_OR_MORE", 5, None),
            ),
        )
        for count, group_id in ((0, "ZERO"), (2, "ONE_TO_TWO"), (4, "THREE_TO_FOUR"), (6, "FIVE_TO_SIX"), (8, "SEVEN_TO_EIGHT"), (9, "NINE_OR_MORE")):
            self.assertEqual(threshold_frequency_group(count), group_id)
        for count, group_id in ((0, "ZERO"), (2, "ONE_TO_TWO"), (4, "THREE_TO_FOUR"), (5, "FIVE_OR_MORE")):
            self.assertEqual(vo2_frequency_group(count), group_id)

        threshold_blocks = [
            _block(index, count, 0.4, EARLY[index % 2])
            for index, count in enumerate((0, 1, 3, 5, 7, 9))
        ]
        dose, result = _analyze(threshold_blocks)
        self.assertEqual([group["group_id"] for group in result["groups"]], [item[0] for item in THRESHOLD_GROUP_BOUNDS])
        self.assertEqual(dose["groups"], analyze_threshold_dose_response(threshold_blocks)["groups"])

        vo2_blocks = [
            _block(index, count, 0.4, LATE[index % 2], kind="vo2")
            for index, count in enumerate((0, 1, 3, 6))
        ]
        dose, result = _analyze(vo2_blocks, kind="vo2")
        self.assertEqual([group["group_id"] for group in result["groups"]], [item[0] for item in VO2_GROUP_BOUNDS])
        self.assertEqual(_group(result, "FIVE_OR_MORE")["observed_max_session_count"], 6)

    def test_descriptive_only_can_qualify_one_repeated_group(self):
        blocks = _qualified_group("threshold", 3)
        dose, result = _analyze(blocks)
        self.assertEqual(dose["status"], "DESCRIPTIVE_ONLY")
        group = _group(result, "THREE_TO_FOUR")
        self.assertEqual(group["status"], "REPEATED_POSITIVE_HISTORY")
        self.assertEqual(result["qualified_range_ids"], ["THREE_TO_FOUR"])
        self.assertEqual(group["qualified_input_block_count"], 4)
        self.assertEqual(group["early_period_summary"]["block_count"], 2)
        self.assertEqual(group["late_period_summary"]["block_count"], 2)
        self.assertGreater(group["leave_one_out_median_min_pct"], 0)
        self.assertEqual(result["split_date"], SPLIT.isoformat())

    def test_insufficient_dose_does_not_qualify(self):
        blocks = _qualified_group("vo2", 1)[:2]
        dose, result = _analyze(blocks, kind="vo2")
        self.assertEqual(dose["status"], "INSUFFICIENT_DATA")
        self.assertEqual(result["qualified_range_ids"], [])
        self.assertEqual(result["status"], "INSUFFICIENT_DATA")
        self.assertTrue(all(group["status"] == "INSUFFICIENT_DATA" for group in result["groups"]))

    def test_three_blocks_or_one_half_is_insufficient(self):
        three = _qualified_group("threshold", 2)[:3]
        _dose, result = _analyze(three)
        self.assertEqual(_group(result, "ONE_TO_TWO")["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_GROUP_BLOCKS", _group(result, "ONE_TO_TWO")["quality_reasons"])

        one_half = [
            _block(index, 2, 1.0, EARLY[index % 2])
            for index in range(4)
        ]
        _dose, result = _analyze(one_half)
        group = _group(result, "ONE_TO_TWO")
        self.assertEqual(group["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_TEMPORAL_COVERAGE", group["quality_reasons"])
        self.assertEqual(group["late_period_summary"]["block_count"], 0)

    def test_negative_half_and_nonpositive_leave_one_out(self):
        negative_late = [
            _block(0, 4, 1.0, EARLY[0]),
            _block(1, 4, 1.2, EARLY[1]),
            _block(2, 4, -0.4, LATE[0]),
            _block(3, 4, -0.2, LATE[1]),
        ]
        _dose, result = _analyze(negative_late)
        group = _group(result, "THREE_TO_FOUR")
        self.assertEqual(group["status"], "NO_CLEAR_REPEATED_POSITIVE_HISTORY")
        self.assertIn("NONPOSITIVE_LATE_MEDIAN", group["quality_reasons"])

        fragile = [
            _block(0, 5, 5.0, EARLY[0]),
            _block(1, 5, 4.0, EARLY[1]),
            _block(2, 5, 0.1, LATE[0]),
            _block(3, 5, -1.0, LATE[1]),
            _block(4, 5, -2.0, "2025-08-01"),
        ]
        _dose, result = _analyze(fragile)
        group = _group(result, "FIVE_TO_SIX")
        self.assertGreater(group["median_speed_change_pct"], 0)
        self.assertLessEqual(group["leave_one_out_median_min_pct"], 0)
        self.assertEqual(group["status"], "NO_CLEAR_REPEATED_POSITIVE_HISTORY")
        self.assertIn("NONPOSITIVE_LEAVE_ONE_OUT", group["quality_reasons"])

    def test_zero_requires_complete_classification(self):
        documented = _qualified_group("threshold", 0)
        dose, result = _analyze(documented)
        self.assertEqual(_group(dose, "ZERO")["block_count"], 4)
        self.assertEqual(_group(result, "ZERO")["status"], "REPEATED_POSITIVE_HISTORY")
        self.assertEqual(_group(result, "ZERO")["observed_min_session_count"], 0)
        self.assertEqual(_group(result, "ZERO")["observed_max_session_count"], 0)

        unknown_zero = [
            _block(index, 0, 1.0, (EARLY + LATE)[index], unknown=1, coverage=80.0)
            for index in range(4)
        ]
        dose, result = _analyze(unknown_zero)
        self.assertEqual(dose["status"], "DESCRIPTIVE_ONLY")
        self.assertEqual(_group(dose, "ZERO")["block_count"], 4)
        self.assertIn("ZERO_THRESHOLD_WITH_UNKNOWN_ACTIVITIES", _group(dose, "ZERO")["quality_flags"])
        group = _group(result, "ZERO")
        self.assertEqual(group["qualified_input_block_count"], 0)
        self.assertEqual(group["status"], "INSUFFICIENT_DATA")
        self.assertEqual(result["exclusion_counts"]["INCOMPLETE_CLASSIFICATION"], 4)
        self.assertEqual(result["qualified_range_ids"], [])

    def test_partial_classification_is_excluded_and_recomputes_sensitivity(self):
        blocks = _qualified_group("threshold", 3, changes=(5.0, 4.0, 0.1, 1.1))
        blocks.append(_block(4, 3, -2.0, "2025-08-01", unknown=1, coverage=80.0))
        dose, result = _analyze(blocks)
        original = _group(dose, "THREE_TO_FOUR")
        self.assertEqual(original["block_count"], 5)
        self.assertEqual(original["partially_classified_block_count"], 1)
        group = _group(result, "THREE_TO_FOUR")
        self.assertEqual(group["original_block_count"], 5)
        self.assertEqual(group["qualified_input_block_count"], 4)
        self.assertNotEqual(group["leave_one_out_median_min_pct"], original["leave_one_out_median_min_pct"])
        self.assertEqual(result["exclusion_counts"]["INCOMPLETE_CLASSIFICATION"], 1)
        self.assertEqual(dose["groups"], analyze_threshold_dose_response(blocks)["groups"])

    def test_missing_coverage_conflict_and_identity_errors(self):
        blocks = _qualified_group("vo2", 2)
        blocks[0]["classification_coverage_pct"] = None
        blocks[1]["unknown_running_activity_count"] = 0
        blocks[1]["classification_coverage_pct"] = 80.0
        blocks[1]["classified_running_activity_count"] = 5
        dose = analyze_vo2_dose_response(blocks)
        result = analyze_vo2_individual_frequencies(blocks, dose, PERIOD)
        self.assertEqual(result["exclusion_counts"]["MISSING_CLASSIFICATION_COVERAGE"], 1)
        self.assertEqual(result["exclusion_counts"]["CONFLICTING_CLASSIFICATION_COVERAGE"], 1)

        identified = _qualified_group("threshold", 1)
        dose = analyze_threshold_dose_response(identified)
        broken = deepcopy(dose)
        group = _group(broken, "ONE_TO_TWO")
        group["block_ids"] = group["block_ids"] + [group["block_ids"][0], "missing-id", "index:9"]
        group["block_count"] = len(set(group["block_ids"])) + 1
        result = analyze_threshold_individual_frequencies(identified, broken, PERIOD)
        self.assertEqual(result["exclusion_counts"]["DUPLICATE_BLOCK_IDENTITY"], 1)
        self.assertEqual(result["exclusion_counts"]["UNKNOWN_BLOCK_IDENTITY"], 1)
        self.assertEqual(result["exclusion_counts"]["MISSING_BLOCK_IDENTITY"], 2)
        self.assertEqual(_group(result, "ONE_TO_TWO")["qualified_input_block_count"], 4)

        invalid_count = _qualified_group("threshold", 1)
        dose = analyze_threshold_dose_response(invalid_count)
        invalid_count[0]["threshold_session_count"] = 1.5
        result = analyze_threshold_individual_frequencies(invalid_count, dose, PERIOD)
        self.assertEqual(result["exclusion_counts"]["INVALID_SESSION_COUNT"], 1)
        self.assertEqual(_group(result, "ONE_TO_TWO")["qualified_input_block_count"], 3)
        self.assertEqual(_group(dose, "ONE_TO_TWO")["block_count"], 4)

    def test_open_upper_bound_shows_only_observed_counts(self):
        blocks = [
            _block(0, 5, 1.0, EARLY[0], kind="vo2", threshold_count=2),
            _block(1, 6, 1.1, EARLY[1], kind="vo2", threshold_count=3),
            _block(2, 5, 0.9, LATE[0], kind="vo2", threshold_count=2),
            _block(3, 6, 1.2, LATE[1], kind="vo2", threshold_count=4),
        ]
        _dose, result = _analyze(blocks, kind="vo2")
        group = _group(result, "FIVE_OR_MORE")
        self.assertEqual(group["status"], "REPEATED_POSITIVE_HISTORY")
        self.assertEqual(group["observed_min_session_count"], 5)
        self.assertEqual(group["observed_max_session_count"], 6)
        self.assertEqual(group["median_threshold_session_count"], 2.5)
        self.assertEqual(group["early_period_summary"]["median_threshold_session_count"], 2.5)

    def test_confounding_flags_remain_when_history_is_positive(self):
        blocks = _qualified_group("vo2", 3)
        dose, result = _analyze(
            blocks,
            kind="vo2",
            quality_flags=["HIGH_LOAD_CONFOUNDING_RISK", "HIGH_THRESHOLD_CONFOUNDING_RISK"],
            quality_reasons=["HISTORICAL_CLASSIFICATION_UNCERTAIN"],
        )
        self.assertEqual(_group(result, "THREE_TO_FOUR")["status"], "REPEATED_POSITIVE_HISTORY")
        for flag in (
            "HIGH_LOAD_CONFOUNDING_RISK",
            "HIGH_THRESHOLD_CONFOUNDING_RISK",
            "HISTORICAL_CLASSIFICATION_UNCERTAIN",
        ):
            self.assertIn(flag, result["quality_flags"])
            self.assertIn(flag, _group(result, "THREE_TO_FOUR")["quality_flags"])
        self.assertEqual(dose["groups"], analyze_vo2_dose_response(blocks)["groups"])

    def test_multiple_groups_can_qualify_without_a_winner(self):
        blocks = _qualified_group("threshold", 1, start_index=0) + _qualified_group("threshold", 3, start_index=4)
        _dose, result = _analyze(blocks)
        self.assertEqual(result["qualified_range_ids"], ["ONE_TO_TWO", "THREE_TO_FOUR"])
        self.assertEqual(result["qualified_range_count"], 2)
        self.assertNotIn("best_group", result)
        self.assertNotIn("recommended_session_count", result)

    def test_no_group_qualifies_when_progress_is_absent(self):
        blocks = [
            _block(index, 2, -0.5, (EARLY + LATE)[index])
            for index in range(4)
        ]
        _dose, result = _analyze(blocks)
        self.assertEqual(result["qualified_range_ids"], [])
        self.assertEqual(_group(result, "ONE_TO_TWO")["status"], "NO_CLEAR_REPEATED_POSITIVE_HISTORY")
        self.assertIn("NO_QUALIFIED_FREQUENCY", result["quality_reasons"])

    def test_existing_dose_and_load_range_results_stay_unchanged(self):
        blocks = _qualified_group("threshold", 3)
        before = analyze_threshold_dose_response(blocks)
        analyze_threshold_individual_frequencies(blocks, before, PERIOD)
        self.assertEqual(before, analyze_threshold_dose_response(blocks))

        vo2_blocks = _qualified_group("vo2", 2)
        before_vo2 = analyze_vo2_dose_response(vo2_blocks)
        analyze_vo2_individual_frequencies(vo2_blocks, before_vo2, PERIOD)
        self.assertEqual(before_vo2, analyze_vo2_dose_response(vo2_blocks))

        load_blocks = []
        for index, tss in enumerate((180, 190, 200, 210, 300, 310, 320, 330, 420, 430, 440, 450)):
            day = date(2024, 1, 1) + timedelta(days=index * 70)
            load_end = EARLY[index % 2] if index < 6 else LATE[index % 2]
            load_end_day = date.fromisoformat(load_end)
            load_blocks.append(
                {
                    "start_date": day.isoformat(),
                    "end_date": (day + timedelta(days=69)).isoformat(),
                    "load_start": (load_end_day - timedelta(days=27)).isoformat(),
                    "load_end": load_end,
                    "average_weekly_tss": float(tss),
                    "speed_change_pct": 0.8,
                    "valid": True,
                }
            )
        dose = analyze_load_dose_response(load_blocks)
        ranges = analyze_individual_load_ranges(load_blocks, dose, PERIOD)
        self.assertEqual(ranges, analyze_individual_load_ranges(load_blocks, dose, PERIOD))
        self.assertEqual(dose, analyze_load_dose_response(load_blocks))


class IndividualSessionFrequencyIntegrationTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))

    def test_speed_responses_add_frequency_ranges_without_extra_reads(self):
        statements = []

        def before_cursor(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(self.db.bind, "before_cursor_execute", before_cursor)
        with patch.object(self.storage, "get_activity_details_map", wraps=self.storage.get_activity_details_map) as details:
            threshold = threshold_speed_response(self.db, AS_OF, 36, 150, self.storage)
            vo2 = vo2_speed_response(self.db, AS_OF, 36, 150, self.storage)
        event.remove(self.db.bind, "before_cursor_execute", before_cursor)
        details.assert_not_called()
        self.assertIn("individual_frequency_ranges", threshold)
        self.assertIn("individual_frequency_ranges", vo2)
        self.assertEqual(threshold["dose_response"]["status"], "INSUFFICIENT_DATA")
        self.assertEqual(vo2["dose_response"]["status"], "INSUFFICIENT_DATA")
        self.assertEqual(threshold["individual_frequency_ranges"]["qualified_range_ids"], [])
        self.assertEqual(vo2["individual_frequency_ranges"]["qualified_range_ids"], [])
        self.assertEqual(threshold["valid_block_count"], 0)
        writes = [
            statement
            for statement in statements
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE"))
        ]
        self.assertEqual(writes, [])

        first_count = len(statements)
        again = []

        def count_again(conn, cursor, statement, parameters, context, executemany):
            again.append(statement)

        event.listen(self.db.bind, "before_cursor_execute", count_again)
        threshold_speed_response(self.db, AS_OF, 36, 150, self.storage)
        vo2_speed_response(self.db, AS_OF, 36, 150, self.storage)
        event.remove(self.db.bind, "before_cursor_execute", count_again)
        self.assertEqual(len(again), first_count)
