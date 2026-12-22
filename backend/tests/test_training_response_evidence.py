"""Samlet historisk evidens fra individuelle TSS-, terskel- og VO2-analyser."""

from __future__ import annotations

import tempfile
import unittest
from copy import deepcopy
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Base
from app.services.load_speed_response_service import load_speed_response
from app.services.threshold_speed_response_service import threshold_speed_response
from app.services.training_response_evidence_service import (
    assemble_training_response_evidence,
    training_response_evidence,
)
from app.services.vo2_speed_response_service import vo2_speed_response
from app.storage import DataStorage
from tests.sqlite_test_utils import make_memory_engine

AS_OF = date(2026, 12, 20)
IDS = [
    "2024-01-01|2024-03-10|2024-01-22|2024-02-18",
    "2024-03-11|2024-05-19|2024-04-01|2024-04-28",
    "2025-01-01|2025-03-10|2025-01-22|2025-02-18",
    "2025-03-11|2025-05-19|2025-04-01|2025-04-28",
]
CONTEXT = {
    "as_of_date": "2026-12-20",
    "target_hr_bpm": 150.0,
    "months": 36,
    "start_date": "2023-12-22",
    "end_date": "2026-12-19",
    "threshold_classification_basis": {
        "use_fit_interval_fallback": False,
        "use_manual_session_reviews": False,
    },
    "vo2_classification_basis": {
        "use_fit_interval_fallback": False,
        "use_manual_session_reviews": False,
    },
}


def _block(identity: str, change: float) -> dict:
    start, end, load_start, load_end = identity.split("|")
    return {
        "start_date": start,
        "end_date": end,
        "load_start": load_start,
        "load_end": load_end,
        "speed_change_pct": change,
    }


def _tss_group(group_id: str, ids: list[str], status: str = "REPEATED_POSITIVE_HISTORY") -> dict:
    return {
        "group_id": group_id,
        "status": status,
        "block_count": len(ids),
        "min_weekly_tss": 180,
        "max_weekly_tss": 220,
        "early_period_summary": {"block_count": 2, "median_speed_change_pct": 1.2},
        "late_period_summary": {"block_count": 2, "median_speed_change_pct": 1.4},
        "quality_reasons": [],
        "block_ids": list(ids),
    }


def _freq_group(group_id: str, ids: list[str], status: str = "REPEATED_POSITIVE_HISTORY") -> dict:
    return {
        "group_id": group_id,
        "status": status,
        "qualified_input_block_count": len(ids),
        "observed_min_session_count": 1,
        "observed_max_session_count": 2,
        "early_period_summary": {"block_count": 2, "median_speed_change_pct": 1.1},
        "late_period_summary": {"block_count": 2, "median_speed_change_pct": 1.3},
        "quality_reasons": [],
        "quality_flags": [],
        "block_ids": list(ids),
    }


def _payload(kind: str, groups: list[dict], ids: list[str], change: float = 1.5) -> dict:
    ranges_key = "individual_load_ranges" if kind == "load" else "individual_frequency_ranges"
    qualified = [group["group_id"] for group in groups if group["status"] == "REPEATED_POSITIVE_HISTORY"]
    return {
        "as_of_date": CONTEXT["as_of_date"],
        "target_hr_bpm": 150.0,
        "months": 36,
        "start_date": CONTEXT["start_date"],
        "end_date": CONTEXT["end_date"],
        "possible_block_count": 15,
        "valid_block_count": len(ids),
        "exclusion_counts": {},
        "blocks": [_block(identity, change) for identity in ids],
        ranges_key: {
            "status": "VALID",
            "analysis_period": {"start": CONTEXT["start_date"], "end": CONTEXT["end_date"]},
            "qualified_range_count": len(qualified),
            "qualified_range_ids": qualified,
            "groups": groups,
            "quality_reasons": [],
            "quality_flags": ["HIGH_LOAD_CONFOUNDING_RISK"] if kind != "load" else [],
            "limitations": "historisk",
        },
    }


class TrainingResponseEvidenceTests(unittest.TestCase):
    def assemble(self, load, threshold, vo2, context=None, errors=None):
        return assemble_training_response_evidence(
            load,
            threshold,
            vo2,
            analysis_context=context or CONTEXT,
            errors=errors,
        )

    def test_identical_four_blocks_are_not_twelve_observations(self):
        load = _payload("load", [_tss_group("MIDDLE_LOAD", IDS)], IDS)
        threshold = _payload("threshold", [_freq_group("ONE_TO_TWO", IDS)], IDS)
        vo2 = _payload("vo2", [_freq_group("ONE_TO_TWO", IDS)], IDS)
        result = self.assemble(load, threshold, vo2)
        overlap = result["evidence_overlap"]
        self.assertTrue(overlap["known"])
        self.assertEqual(overlap["membership_sum"], 12)
        self.assertEqual(overlap["unique_block_count"], 4)
        self.assertEqual(overlap["shared_by_all_three"], 4)
        self.assertEqual(overlap["blocks_in_exactly_three"], 4)
        self.assertEqual(result["observed_co_occurrences"][0]["block_count"], 4)
        self.assertNotIn("evidence_score", result)
        self.assertEqual(result["status"], "COMPLETE")

    def test_partial_and_no_overlap(self):
        shared = IDS[:2]
        load = _payload("load", [_tss_group("LOWER_LOAD", IDS[:3])], IDS[:3])
        threshold = _payload("threshold", [_freq_group("THREE_TO_FOUR", shared + [IDS[3]])], shared + [IDS[3]])
        vo2 = _payload("vo2", [_freq_group("FIVE_OR_MORE", ["2026-01-01|2026-03-11|2026-01-22|2026-02-18"])], ["2026-01-01|2026-03-11|2026-01-22|2026-02-18"])
        result = self.assemble(load, threshold, vo2)
        overlap = result["evidence_overlap"]
        self.assertEqual(overlap["pairwise_shared_counts"]["WEEKLY_TSS__THRESHOLD_FREQUENCY"], 2)
        self.assertEqual(overlap["pairwise_shared_counts"]["WEEKLY_TSS__VO2_FREQUENCY"], 0)
        self.assertEqual(overlap["shared_by_all_three"], 0)
        self.assertEqual(overlap["unique_block_count"], 5)

    def test_one_positive_analysis_and_two_insufficient(self):
        load = _payload("load", [_tss_group("HIGHER_LOAD", IDS)], IDS)
        empty = _freq_group("ZERO", [], "INSUFFICIENT_DATA")
        empty["block_ids"] = []
        threshold = _payload("threshold", [empty], [])
        vo2 = _payload("vo2", [empty], [])
        result = self.assemble(load, threshold, vo2)
        self.assertEqual(result["analyses"][0]["status"], "REPEATED_POSITIVE_HISTORY")
        self.assertEqual(result["analyses"][1]["status"], "INSUFFICIENT_DATA")
        self.assertEqual(result["evidence_overlap"]["unique_block_count"], 4)
        self.assertEqual(result["evidence_overlap"]["membership_sum"], 4)

    def test_several_qualified_groups_in_one_analysis(self):
        load = _payload(
            "load",
            [_tss_group("LOWER_LOAD", IDS[:2]), _tss_group("HIGHER_LOAD", IDS[2:])],
            IDS,
        )
        threshold = _payload("threshold", [_freq_group("ONE_TO_TWO", IDS[:2])], IDS[:2])
        vo2 = _payload("vo2", [_freq_group("ZERO", [], "NO_CLEAR_REPEATED_POSITIVE_HISTORY")], [])
        vo2["individual_frequency_ranges"]["groups"][0]["block_ids"] = []
        result = self.assemble(load, threshold, vo2)
        self.assertEqual(result["analyses"][0]["qualified_group_count"], 2)
        self.assertEqual(result["evidence_overlap"]["unique_counts"]["WEEKLY_TSS"], 4)
        self.assertEqual(result["observed_co_occurrences"][0]["block_count"], 2)

    def test_partially_classified_blocks_are_absent_from_frequency_ids(self):
        load = _payload("load", [_tss_group("MIDDLE_LOAD", IDS)], IDS)
        threshold = _payload("threshold", [_freq_group("ONE_TO_TWO", IDS[:3])], IDS)
        vo2 = _payload("vo2", [_freq_group("ONE_TO_TWO", IDS[:3])], IDS)
        result = self.assemble(load, threshold, vo2)
        self.assertNotIn(IDS[3], result["analyses"][1]["block_ids"])
        self.assertEqual(result["evidence_overlap"]["unique_counts"]["THRESHOLD_FREQUENCY"], 3)

    def test_duplicate_identities_are_not_counted_twice(self):
        group = _tss_group("MIDDLE_LOAD", IDS)
        group["block_ids"] = IDS + [IDS[0]]
        group["block_count"] = 4
        load = _payload("load", [group], IDS)
        threshold = _payload("threshold", [_freq_group("ONE_TO_TWO", IDS)], IDS)
        vo2 = _payload("vo2", [_freq_group("ONE_TO_TWO", IDS)], IDS)
        result = self.assemble(load, threshold, vo2)
        self.assertFalse(result["evidence_overlap"]["known"])
        self.assertIsNone(result["evidence_overlap"]["unique_block_count"])

    def test_conflict_between_two_analyses_is_incompatible(self):
        load = _payload("load", [_tss_group("MIDDLE_LOAD", IDS)], IDS, change=1.5)
        threshold = _payload("threshold", [_freq_group("ONE_TO_TWO", IDS)], IDS, change=2.5)
        vo2 = _payload("vo2", [_freq_group("ONE_TO_TWO", IDS[:3])], IDS[:3], change=1.5)
        result = self.assemble(load, threshold, vo2)
        self.assertEqual(result["status"], "INCOMPATIBLE")
        self.assertIn("CONFLICTING_BLOCK_OUTCOME", result["quality_reasons"])
        self.assertIsNone(result["evidence_overlap"]["unique_block_count"])

    def test_conflicting_outcomes_are_incompatible(self):
        load = _payload("load", [_tss_group("MIDDLE_LOAD", IDS)], IDS, change=1.5)
        threshold = _payload("threshold", [_freq_group("ONE_TO_TWO", IDS)], IDS, change=2.5)
        vo2 = _payload("vo2", [_freq_group("ONE_TO_TWO", IDS)], IDS, change=1.5)
        result = self.assemble(load, threshold, vo2)
        self.assertEqual(result["status"], "INCOMPATIBLE")
        self.assertIn("CONFLICTING_BLOCK_OUTCOME", result["quality_reasons"])
        self.assertIsNone(result["evidence_overlap"]["membership_sum"])

    def test_different_period_heart_rate_or_basis_is_incompatible(self):
        load = _payload("load", [_tss_group("MIDDLE_LOAD", IDS)], IDS)
        threshold = _payload("threshold", [_freq_group("ONE_TO_TWO", IDS)], IDS)
        vo2 = _payload("vo2", [_freq_group("ONE_TO_TWO", IDS)], IDS)
        threshold["target_hr_bpm"] = 140
        result = self.assemble(load, threshold, vo2)
        self.assertEqual(result["status"], "INCOMPATIBLE")
        self.assertIsNone(result["evidence_overlap"]["unique_block_count"])

        threshold["target_hr_bpm"] = 150
        threshold["start_date"] = "2024-01-01"
        result = self.assemble(load, threshold, vo2)
        self.assertEqual(result["status"], "INCOMPATIBLE")

        threshold["start_date"] = CONTEXT["start_date"]
        context = deepcopy(CONTEXT)
        context["vo2_classification_basis"] = {
            "use_fit_interval_fallback": False,
            "use_manual_session_reviews": True,
        }
        result = self.assemble(load, threshold, vo2, context=context)
        self.assertEqual(result["status"], "INCOMPATIBLE")
        self.assertIn("INCOMPATIBLE_CLASSIFICATION_BASIS", result["quality_reasons"])

    def test_missing_provenance_makes_overlap_unknown(self):
        load = _payload("load", [_tss_group("MIDDLE_LOAD", IDS)], IDS)
        threshold = _payload("threshold", [_freq_group("ONE_TO_TWO", IDS)], IDS)
        vo2 = _payload("vo2", [_freq_group("ONE_TO_TWO", IDS)], IDS)
        del threshold["individual_frequency_ranges"]["groups"][0]["block_ids"]
        result = self.assemble(load, threshold, vo2)
        self.assertFalse(result["evidence_overlap"]["known"])
        self.assertEqual(result["evidence_overlap"]["reason"], "MISSING_PROVENANCE")
        self.assertIsNone(result["evidence_overlap"]["unique_block_count"])
        self.assertIsNone(result["observed_co_occurrences"])

    def test_no_qualified_groups_even_with_data(self):
        group = _tss_group("MIDDLE_LOAD", IDS, "NO_CLEAR_REPEATED_POSITIVE_HISTORY")
        load = _payload("load", [group], IDS)
        freq = _freq_group("ONE_TO_TWO", IDS, "NO_CLEAR_REPEATED_POSITIVE_HISTORY")
        threshold = _payload("threshold", [freq], IDS)
        vo2 = _payload("vo2", [deepcopy(freq)], IDS)
        result = self.assemble(load, threshold, vo2)
        self.assertEqual(result["status"], "NO_EVIDENCE")
        self.assertTrue(result["evidence_overlap"]["known"])
        self.assertEqual(result["evidence_overlap"]["unique_block_count"], 0)
        self.assertEqual(result["observed_co_occurrences"], [])

    def test_partial_technical_error_does_not_report_false_zero(self):
        load = _payload("load", [_tss_group("MIDDLE_LOAD", IDS)], IDS)
        vo2 = _payload("vo2", [_freq_group("ONE_TO_TWO", IDS)], IDS)
        result = self.assemble(load, None, vo2, errors={"THRESHOLD_FREQUENCY": "SELECT secret FROM users"})
        self.assertEqual(result["status"], "PARTIAL")
        self.assertEqual(result["analyses"][1]["status"], "ERROR")
        self.assertEqual(result["analyses"][1]["limitations"], "ANALYSIS_ERROR")
        self.assertNotIn("SELECT", str(result))
        self.assertFalse(result["evidence_overlap"]["known"])
        self.assertIsNone(result["evidence_overlap"]["unique_block_count"])

    def test_recovery_is_not_merged_into_block_evidence(self):
        load = _payload("load", [_tss_group("MIDDLE_LOAD", IDS)], IDS)
        threshold = _payload("threshold", [_freq_group("ONE_TO_TWO", IDS)], IDS)
        vo2 = _payload("vo2", [_freq_group("ONE_TO_TWO", IDS)], IDS)
        result = self.assemble(load, threshold, vo2)
        self.assertEqual(result["recovery_context"]["status"], "NOT_CHECKED")
        self.assertEqual(result["evidence_overlap"]["unique_block_count"], 4)
        self.assertNotIn("nights", result["evidence_overlap"])


class TrainingResponseEvidenceIntegrationTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        self.engine = engine
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))

    def test_empty_database_and_shared_loads(self):
        before = self.db.connection().connection.total_changes
        statements: list[str] = []

        def capture(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        with patch("app.services.training_response_evidence_service.load_speed_response", wraps=load_speed_response) as load_mock, patch(
            "app.services.training_response_evidence_service.classify_running_activities",
            wraps=__import__("app.services.classified_session_basis", fromlist=["classify_running_activities"]).classify_running_activities,
        ) as classify_mock, patch(
            "app.services.garmin_client.GarminClient",
        ) as garmin:
            combined = training_response_evidence(self.db, AS_OF, 36, 150, self.storage)
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(load_mock.call_count, 1)
        self.assertEqual(classify_mock.call_count, 1)
        self.assertEqual(combined["load_counts"]["segment_load_count"], 1)
        self.assertEqual(combined["load_counts"]["classification_count"], 1)
        self.assertEqual(combined["load_counts"]["garmin_call_count"], 0)
        garmin.assert_not_called()
        self.assertEqual(combined["status"], "NO_EVIDENCE")
        self.assertTrue(combined["evidence_overlap"]["known"])
        self.assertEqual(combined["evidence_overlap"]["unique_block_count"], 0)
        self.assertEqual(self.db.connection().connection.total_changes, before)
        self.assertFalse(any(statement.strip().upper().startswith(("INSERT", "UPDATE", "DELETE")) for statement in statements))

        individual_load = load_speed_response(self.db, AS_OF, 36, 150)
        individual_threshold = threshold_speed_response(self.db, AS_OF, 36, 150, self.storage)
        individual_vo2 = vo2_speed_response(self.db, AS_OF, 36, 150, self.storage)
        shared = load_speed_response(self.db, AS_OF, 36, 150)
        reused_threshold = threshold_speed_response(
            self.db, AS_OF, 36, 150, self.storage, base=shared
        )
        reused_vo2 = vo2_speed_response(self.db, AS_OF, 36, 150, self.storage, base=shared)
        self.assertEqual(individual_load["individual_load_ranges"], shared["individual_load_ranges"])
        self.assertEqual(individual_threshold["individual_frequency_ranges"], reused_threshold["individual_frequency_ranges"])
        self.assertEqual(individual_vo2["individual_frequency_ranges"], reused_vo2["individual_frequency_ranges"])
        self.assertEqual(individual_threshold["correlation"], reused_threshold["correlation"])
        self.assertEqual(individual_vo2["correlation"], reused_vo2["correlation"])

    def test_classification_failure_keeps_tss_and_hides_raw_error(self):
        with patch(
            "app.services.training_response_evidence_service.classify_running_activities",
            side_effect=RuntimeError("sqlite:///secret/path SELECT * FROM activities"),
        ):
            payload = training_response_evidence(self.db, AS_OF, 36, 150, self.storage)
        self.assertEqual(payload["status"], "PARTIAL")
        self.assertNotEqual(payload["analyses"][0]["status"], "ERROR")
        self.assertEqual(payload["analyses"][1]["status"], "ERROR")
        self.assertEqual(payload["analyses"][2]["status"], "ERROR")
        rendered = str(payload)
        self.assertNotIn("secret/path", rendered)
        self.assertNotIn("SELECT", rendered)
        self.assertNotIn("Traceback", rendered)
        self.db.execute(__import__("sqlalchemy").text("SELECT 1"))

    def test_api_defaults_and_validation(self):
        from app.dependencies import get_data_storage, get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_data_storage] = lambda: self.storage
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)
        response = client.get(
            "/api/analysis/personal/training-response-evidence",
            params={"as_of_date": AS_OF.isoformat(), "months": 36},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["analysis_context"]["target_hr_bpm"], 150.0)
        self.assertEqual([row["analysis_id"] for row in body["analyses"]], ["WEEKLY_TSS", "THRESHOLD_FREQUENCY", "VO2_FREQUENCY"])
        self.assertEqual(body["recovery_context"]["status"], "NOT_CHECKED")
        bad = client.get(
            "/api/analysis/personal/training-response-evidence",
            params={"as_of_date": "2026-12-20", "day": "2026-12-19"},
        )
        self.assertEqual(bad.status_code, 400)
        bad_hr = client.get("/api/analysis/personal/training-response-evidence", params={"target_hr_bpm": 155})
        self.assertEqual(bad_hr.status_code, 400)


if __name__ == "__main__":
    unittest.main()
