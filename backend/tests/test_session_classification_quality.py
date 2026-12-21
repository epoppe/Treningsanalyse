"""Samsvar mellom lagret automatisk økttype og manuell vurdering."""

from __future__ import annotations

import math
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base
from app.database.models.session_type_review import SessionTypeReview
from app.services.load_speed_response_service import history_window
from app.services.session_classification_quality_service import (
    _finite_confidence,
    session_classification_quality,
)
from tests.sqlite_test_utils import make_memory_engine


AS_OF = date(2026, 12, 20)


class SessionClassificationQualityTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        self.engine = engine
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.running = ActivityType(type_key="running", type_name="Running")
        self.db.add(self.running)
        self.db.commit()
        window = history_window(AS_OF, 36)
        self.day = window["end"]

    def add_run(self, activity_id, day=None):
        local_day = day or self.day
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=str(activity_id),
                start_time=datetime.combine(local_day, datetime.min.time()).replace(hour=8),
                local_start_date=local_day,
                activity_type=self.running,
                duration=3600,
                distance=10000,
                average_heart_rate=140,
            )
        )
        self.db.flush()

    def review(
        self,
        activity_id,
        manual,
        predicted,
        *,
        status="CORRECTED",
        confidence=0.8,
        version="v1",
        reviewed_at=None,
    ):
        self.db.add(
            SessionTypeReview(
                activity_id=str(activity_id),
                manual_session_type=manual,
                review_status=status,
                reviewed_at=reviewed_at or datetime(2026, 12, 1, 8, tzinfo=timezone.utc),
                predicted_session_type_at_review=predicted,
                predicted_confidence_at_review=confidence,
                classifier_version_at_review=version,
            )
        )

    def payload(self):
        self.db.commit()
        return session_classification_quality(self.db, AS_OF, 36)

    def test_hand_calculated_metrics(self):
        rows = (
            ("1", "threshold", "threshold", "CONFIRMED", 0.82),
            ("2", "threshold", "vo2_intervals", "CORRECTED", 0.70),
            ("3", "vo2_intervals", "vo2_intervals", "CONFIRMED", 0.91),
            ("4", "long_aerobic", "easy_aerobic", "CORRECTED", 0.65),
            ("5", "long_aerobic", "unknown", "CORRECTED", None),
            ("6", "tempo", None, "CORRECTED", 0.7),
        )
        for activity_id, manual, predicted, status, confidence in rows:
            self.add_run(activity_id)
            self.review(activity_id, manual, predicted, status=status, confidence=confidence)
        self.add_run("7")
        self.review("7", "sprint", "easy_aerobic")
        self.add_run("8")
        self.add_run("9")
        self.review(
            "9",
            "threshold",
            "threshold",
            status="CONFIRMED",
            reviewed_at=datetime(2026, 12, 21, 8, tzinfo=timezone.utc),
        )
        payload = self.payload()
        self.assertEqual(payload["total_running_activity_count"], 9)
        self.assertEqual(payload["reviewed_activity_count"], 6)
        self.assertEqual(payload["unreviewed_activity_count"], 2)
        self.assertEqual(payload["invalid_review_count"], 1)
        self.assertAlmostEqual(payload["review_coverage_pct"], 100.0 * 6 / 9)
        self.assertEqual(payload["confirmed_count"], 2)
        self.assertEqual(payload["corrected_count"], 4)
        self.assertEqual(payload["known_prediction_count"], 4)
        self.assertEqual(payload["unknown_prediction_count"], 1)
        self.assertEqual(payload["missing_prediction_count"], 1)
        self.assertEqual(payload["matched_count"], 2)
        self.assertEqual(payload["mismatched_count"], 3)
        self.assertEqual(payload["agreement_pct"], 50.0)
        self.assertEqual(payload["end_to_end_agreement_pct"], 40.0)
        by_type = {row["session_type"]: row for row in payload["per_session_type"]}
        threshold = by_type["threshold"]
        self.assertEqual(threshold["actual_count"], 2)
        self.assertEqual(threshold["predicted_count"], 1)
        self.assertEqual(threshold["true_positive"], 1)
        self.assertEqual(threshold["false_positive"], 0)
        self.assertEqual(threshold["false_negative"], 1)
        self.assertEqual(threshold["precision"], 1.0)
        self.assertEqual(threshold["recall"], 0.5)
        self.assertAlmostEqual(threshold["f1_score"], 2 / 3)
        vo2 = by_type["vo2_intervals"]
        self.assertEqual(vo2["precision"], 0.5)
        self.assertEqual(vo2["recall"], 1.0)
        self.assertAlmostEqual(vo2["f1_score"], 2 / 3)
        long_run = by_type["long_aerobic"]
        self.assertEqual(long_run["actual_count"], 2)
        self.assertEqual(long_run["recall"], 0.0)
        self.assertIsNone(long_run["precision"])
        self.assertIsNone(long_run["f1_score"])
        easy = by_type["easy_aerobic"]
        self.assertEqual(easy["precision"], 0.0)
        self.assertIsNone(easy["recall"])
        self.assertIsNone(easy["f1_score"])
        matrix = payload["confusion_matrix"]["counts"]
        self.assertEqual(matrix["threshold"]["threshold"], 1)
        self.assertEqual(matrix["threshold"]["vo2_intervals"], 1)
        self.assertEqual(matrix["vo2_intervals"]["vo2_intervals"], 1)
        self.assertEqual(matrix["long_aerobic"]["easy_aerobic"], 1)
        self.assertEqual(matrix["long_aerobic"]["unknown"], 1)
        directions = {
            (item["manual_session_type"], item["predicted_session_type"]): item["count"]
            for item in payload["common_confusions"]
        }
        self.assertEqual(directions[("threshold", "vo2_intervals")], 1)
        self.assertEqual(directions[("long_aerobic", "easy_aerobic")], 1)
        self.assertNotIn(("vo2_intervals", "threshold"), directions)
        self.assertEqual(payload["unknown_predictions"][0]["manual_session_type"], "long_aerobic")
        self.assertEqual(payload["agreement_label"], "Samsvar med manuelt vurderte økter.")

    def test_full_partial_and_no_agreement(self):
        self.add_run("a")
        self.review("a", "threshold", "threshold", status="CONFIRMED")
        self.assertEqual(self.payload()["agreement_pct"], 100.0)
        self.db.query(SessionTypeReview).delete()
        self.review("a", "threshold", "vo2_intervals")
        self.assertEqual(self.payload()["agreement_pct"], 0.0)
        self.add_run("b")
        self.review("b", "easy_aerobic", "easy_aerobic", status="CONFIRMED")
        self.assertEqual(self.payload()["agreement_pct"], 50.0)

    def test_no_reviews_and_single_review(self):
        self.add_run("a")
        empty = self.payload()
        self.assertEqual(empty["reviewed_activity_count"], 0)
        self.assertIsNone(empty["agreement_pct"])
        self.assertIsNone(empty["end_to_end_agreement_pct"])
        self.assertEqual(empty["data_volume"], "NO_DATA")
        self.review("a", "tempo", "tempo", status="CONFIRMED")
        single = self.payload()
        self.assertEqual(single["reviewed_activity_count"], 1)
        self.assertEqual(single["agreement_pct"], 100.0)
        self.assertEqual(single["data_volume"], "VERY_LIMITED")

    def test_confirmed_only_and_corrected_only(self):
        self.add_run("a")
        self.review("a", "steady", "steady", status="CONFIRMED")
        confirmed = self.payload()
        self.assertEqual(confirmed["confirmed_count"], 1)
        self.assertEqual(confirmed["corrected_count"], 0)
        self.db.query(SessionTypeReview).delete()
        self.review("a", "steady", "tempo", status="CORRECTED")
        corrected = self.payload()
        self.assertEqual(corrected["confirmed_count"], 0)
        self.assertEqual(corrected["corrected_count"], 1)
        self.assertIn("MANY_CORRECTIONS_FEW_CONFIRMATIONS", corrected["quality_flags"])

    def test_unknown_missing_and_invalid_types(self):
        self.add_run("unknown")
        self.review("unknown", "threshold", "unknown", confidence=None)
        self.add_run("missing")
        self.review("missing", "threshold", None, confidence=None)
        self.add_run("bad-manual")
        self.review("bad-manual", "unknown", "threshold")
        self.add_run("bad-predicted")
        self.review("bad-predicted", "threshold", "sprint")
        payload = self.payload()
        self.assertEqual(payload["unknown_prediction_count"], 1)
        self.assertEqual(payload["missing_prediction_count"], 2)
        self.assertEqual(payload["invalid_review_count"], 1)
        self.assertIsNone(payload["agreement_pct"])
        self.assertEqual(payload["end_to_end_agreement_pct"], 0.0)
        self.assertIn("MISSING_PREDICTION_SNAPSHOTS", payload["quality_flags"])

    def test_confidence_bounds_missing_nan_and_infinity(self):
        scores = (0.0, 0.499, 0.50, 0.65, 0.80, 0.90, 1.0, None, math.nan, math.inf)
        for index, score in enumerate(scores):
            activity_id = f"score-{index}"
            self.add_run(activity_id)
            self.review(activity_id, "threshold", "threshold", status="CONFIRMED", confidence=score)
        payload = self.payload()
        counts = [item["activity_count"] for item in payload["confidence_bins"]]
        self.assertEqual(counts, [2, 1, 1, 1, 2])
        self.assertEqual(payload["confidence_bins"][1]["lower_bound"], 0.50)
        # SQLite lagrer NaN som NULL, så den raden telles som manglende score.
        self.assertEqual(payload["missing_confidence_count"], 2)
        self.assertEqual(payload["invalid_confidence_count"], 1)
        self.assertIsNone(_finite_confidence(math.nan))
        self.assertIsNone(_finite_confidence(math.inf))
        self.assertEqual(payload["confidence_bins"][0]["observed_agreement_pct"], 100.0)

    def test_versions_changed_algorithm_later_review_and_reset(self):
        self.add_run("a")
        self.review("a", "threshold", "threshold", status="CONFIRMED", version="v1")
        self.add_run("b")
        self.review("b", "threshold", "easy_aerobic", version="v2")
        self.add_run("c")
        self.review("c", "tempo", "tempo", status="CONFIRMED", version=None)
        payload = self.payload()
        versions = {item["classifier_version"]: item for item in payload["classifier_versions"]}
        self.assertEqual(versions["v1"]["agreement_pct"], 100.0)
        self.assertEqual(versions["v2"]["agreement_pct"], 0.0)
        self.assertEqual(payload["missing_classifier_version_count"], 1)
        self.assertIn("MIXED_CLASSIFIER_VERSIONS", payload["quality_flags"])
        self.db.query(SessionTypeReview).filter(SessionTypeReview.activity_id == "a").delete()
        reset = self.payload()
        self.assertEqual(reset["reviewed_activity_count"], 2)
        self.assertEqual(reset["unreviewed_activity_count"], 1)

    def test_activity_counted_once_and_no_per_activity_queries(self):
        for index in range(4):
            self.add_run(f"run-{index}")
            self.review(f"run-{index}", "threshold", "threshold", status="CONFIRMED")
        self.db.commit()
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        with patch(
            "app.services.session_classifier_service.SessionClassifierService.classify_activity",
            side_effect=AssertionError("classification must not run"),
        ):
            payload = session_classification_quality(self.db, AS_OF, 36)
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(payload["reviewed_activity_count"], 4)
        review_queries = [statement for statement in statements if "session_type_reviews" in statement.lower()]
        activity_queries = [statement for statement in statements if "from activities" in statement.lower()]
        lap_queries = [statement for statement in statements if "activity_laps" in statement.lower()]
        self.assertEqual(len(review_queries), 1)
        self.assertEqual(len(activity_queries), 1)
        self.assertEqual(lap_queries, [])
        self.assertFalse(any("fit" in statement.lower() for statement in statements))

    def test_api_and_other_analyses_unchanged(self):
        self.add_run("a")
        self.review("a", "threshold", "threshold", status="CONFIRMED")
        self.db.commit()
        from app.dependencies import get_db
        from app.main import app
        from app.services.threshold_speed_response_service import threshold_speed_response

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)
        response = client.get(
            "/api/analysis/personal/session-classification-quality",
            params={"as_of_date": AS_OF.isoformat(), "months": 36},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["agreement_pct"], 100.0)
        before = threshold_speed_response(self.db, AS_OF, 24, 150, None)
        session_classification_quality(self.db, AS_OF, 36)
        after = threshold_speed_response(self.db, AS_OF, 24, 150, None)
        self.assertEqual(before["threshold_session_count"], after["threshold_session_count"])
        self.assertEqual(before["blocks"], after["blocks"])
        bad = client.get(
            "/api/analysis/personal/session-classification-quality",
            params={"months": 5},
        )
        self.assertEqual(bad.status_code, 400)


if __name__ == "__main__":
    unittest.main()
