"""Manuelle øktvurderinger i historiske treningsresponsanalyser."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.database.models.activity import ActivityLap
from app.database.models.lactate_threshold_history import LactateThresholdHistory
from app.database.models.session_type_review import SessionTypeReview
from app.services.activity_coverage import record_coverage
from app.services.classified_session_basis import (
    classify_running_activities,
    load_running_activities,
    resolve_effective_session_type,
)
from app.services.easy_volume_speed_response_service import easy_volume_speed_response
from app.services.load_speed_response_service import analysis_blocks, history_window
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from app.services.threshold_speed_response_service import threshold_speed_response
from app.services.vo2_speed_response_service import vo2_speed_response
from app.storage import DataStorage
from tests.sqlite_test_utils import make_memory_engine


AS_OF = date(2026, 12, 20)
LT2 = 170.0


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class ManualSessionReviewAnalysisTests(unittest.TestCase):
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
        self.running = ActivityType(type_key="running", type_name="Running")
        self.db.add(self.running)
        self.db.add(
            LactateThresholdHistory(
                observed_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                source="garmin",
                lactate_threshold_heart_rate=LT2,
                lactate_threshold_speed=3.5,
            )
        )
        self.db.commit()
        self.hash = parameter_hash()

    def add_run(self, activity_id, day, *, tss=40.0, hr=130.0, duration=3600, te=None):
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=str(activity_id),
                start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_start_date=day,
                activity_type=self.running,
                duration=duration,
                distance=10000,
                average_heart_rate=hr,
                total_training_effect=te,
                temperature=8.0,
                weather_source="met_frost",
                original_tss=tss,
            )
        )
        self.db.flush()

    def save_constant_hr(self, activity_id, day, *, hr, duration):
        start = datetime.combine(day, datetime.min.time()).replace(hour=8)
        records = []
        for second in range(0, duration + 1, 30):
            records.append(
                {
                    "activity_id": int(activity_id),
                    "timestamp": start + timedelta(seconds=second),
                    "distance": 3.0 * second,
                    "speed": 3.0,
                    "heart_rate": hr,
                    "cadence": 170,
                }
            )
        self.storage.save_activity_details(records)

    def add_easy_aerobic(self, activity_id, day, *, tss=160.0, duration=3600):
        self.add_run(activity_id, day, tss=tss, hr=130.0, duration=duration, te=2.8)
        self.save_constant_hr(activity_id, day, hr=130.0, duration=duration)

    def add_vo2_session(self, activity_id, day, *, tss=80.0):
        self.add_run(activity_id, day, tss=tss, hr=150.0, duration=1200, te=3.2)
        laps = [(1, 176, 180), (2, 125, 120), (3, 177, 180), (4, 124, 120), (5, 178, 180), (6, 123, 120)]
        for lap_number, lap_hr, lap_duration in laps:
            self.db.add(
                ActivityLap(
                    activity_id=str(activity_id),
                    lap_number=lap_number,
                    duration=lap_duration,
                    average_heart_rate=lap_hr,
                )
            )
        start = datetime.combine(day, datetime.min.time()).replace(hour=8)
        records = []
        for second in range(0, 1201, 10):
            phase = (second // 180) % 2
            records.append(
                {
                    "activity_id": int(activity_id),
                    "timestamp": start + timedelta(seconds=second),
                    "distance": 3.0 * second,
                    "speed": 3.0,
                    "heart_rate": 178 if phase == 0 and second < 1080 else 125,
                    "cadence": 170,
                }
            )
        self.storage.save_activity_details(records)

    def add_segment_activity(self, activity_id, day, *, speed, hr=150.0):
        self.add_run(activity_id, day, hr=hr)
        self.db.add(
            SteadyRunningSegmentState(
                activity_id=str(activity_id),
                algorithm_version=ALGORITHM_VERSION,
                source_hash="source",
                parameter_hash=self.hash,
                status="CALCULATED",
                segment_count=1,
            )
        )
        self.db.flush()
        self.db.add(
            SteadyRunningSegmentRecord(
                activity_id=str(activity_id),
                segment_index=0,
                start_timestamp="t0",
                end_timestamp="t1",
                start_offset_seconds=120,
                end_offset_seconds=400,
                duration_seconds=300,
                distance_m=1000,
                mean_speed_mps=_speed_mps(speed),
                mean_heart_rate=hr,
                mean_grade_pct=0.0,
                median_grade_pct=0.0,
                grade_variability=0.2,
                elevation_gain_m=2.0,
                elevation_loss_m=2.0,
                heart_rate_coverage_pct=98,
                speed_coverage_pct=99,
                grade_unknown=False,
                mean_temperature=8.0,
                heart_rate_drift_bpm=1.0,
                algorithm_version=ALGORITHM_VERSION,
            )
        )

    def seed_block(self):
        window = history_window(AS_OF, 24)
        block = analysis_blocks(window["start"], window["end"])[-1]
        for offset in range(3):
            self.add_segment_activity(f"ref-{offset}", block["reference_start"] + timedelta(days=offset), speed=12.0)
            self.add_segment_activity(
                f"fol-{offset}",
                block["follow_start"] + timedelta(days=offset),
                speed=12.2,
            )
        self.add_easy_aerobic("910001", block["load_start"], tss=160.0, duration=3600)
        record_coverage(self.db, window["start"], window["end"])
        self.db.commit()
        return block

    def review(self, activity_id, session_type, status, reviewed_at):
        self.db.add(
            SessionTypeReview(
                activity_id=str(activity_id),
                manual_session_type=session_type,
                review_status=status,
                reviewed_at=reviewed_at,
                predicted_session_type_at_review="easy_aerobic",
            )
        )
        self.db.commit()

    def block_for(self, payload, block):
        return next(item for item in payload["blocks"] if item["load_start"] == block["load_start"].isoformat())

    def analyses(self, *, reviews=False, fit=False):
        threshold = threshold_speed_response(
            self.db, AS_OF, 24, 150, self.storage, fit, reviews
        )
        vo2 = vo2_speed_response(self.db, AS_OF, 24, 150, self.storage, fit, reviews)
        easy = easy_volume_speed_response(self.db, AS_OF, 24, 150, self.storage, fit, reviews)
        return threshold, vo2, easy

    def test_resolver_rules(self):
        reviewed = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
        confirmed = SessionTypeReview(
            activity_id="a",
            manual_session_type="threshold",
            review_status="CONFIRMED",
            reviewed_at=reviewed,
        )
        corrected = SessionTypeReview(
            activity_id="b",
            manual_session_type="threshold",
            review_status="CORRECTED",
            reviewed_at=reviewed,
        )
        invalid = SessionTypeReview(
            activity_id="c",
            manual_session_type="unknown",
            review_status="CORRECTED",
            reviewed_at=reviewed,
        )
        disabled = resolve_effective_session_type(
            "vo2_intervals", corrected, as_of_date=AS_OF, use_manual_session_reviews=False
        )
        self.assertEqual(disabled["effective_session_type"], "vo2_intervals")
        self.assertEqual(disabled["classification_origin"], "AUTOMATIC")
        applied = resolve_effective_session_type(
            "vo2_intervals", corrected, as_of_date=AS_OF, use_manual_session_reviews=True
        )
        self.assertEqual(applied["effective_session_type"], "threshold")
        self.assertEqual(applied["classification_origin"], "USER_CORRECTED")
        self.assertTrue(applied["classification_changed"])
        kept = resolve_effective_session_type(
            "tempo", confirmed, as_of_date=AS_OF, use_manual_session_reviews=True
        )
        self.assertEqual(kept["effective_session_type"], "threshold")
        self.assertEqual(kept["classification_origin"], "USER_CONFIRMED")
        rejected = resolve_effective_session_type(
            "easy_aerobic", invalid, as_of_date=AS_OF, use_manual_session_reviews=True
        )
        self.assertEqual(rejected["effective_session_type"], "easy_aerobic")
        self.assertTrue(rejected["manual_review_invalid"])
        later = resolve_effective_session_type(
            "easy_aerobic",
            corrected,
            as_of_date=date(2026, 12, 19),
            use_manual_session_reviews=True,
        )
        self.assertFalse(later["manual_review_applied"])
        unknown = resolve_effective_session_type(
            "unknown", corrected, as_of_date=AS_OF, use_manual_session_reviews=True
        )
        self.assertEqual(unknown["effective_session_type"], "threshold")
        self.assertEqual(unknown["automatic_session_type"], "unknown")

    def test_disabled_results_match_and_skip_review_queries(self):
        block = self.seed_block()
        self.review("910001", "threshold", "CORRECTED", datetime(2026, 12, 20, 10, tzinfo=timezone.utc))
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        baseline = self.analyses(reviews=False)
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertFalse(any("session_type_reviews" in statement.lower() for statement in statements))
        explicit = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, False)
        self.assertEqual(baseline[0]["blocks"], explicit["blocks"])
        self.assertNotIn("manual_session_review_summary", baseline[0])
        matched = self.block_for(baseline[0], block)
        self.assertEqual(matched["threshold_session_count"], 0)

    def test_correction_moves_counts_and_preserves_performance(self):
        block = self.seed_block()
        before_threshold, before_vo2, before_easy = self.analyses(reviews=False)
        automatic = self.block_for(before_easy, block)
        self.assertGreater(automatic["easy_aerobic_minutes"], 0)
        self.review("910001", "threshold", "CORRECTED", datetime(2026, 5, 1, 8, tzinfo=timezone.utc))
        threshold, vo2, easy = self.analyses(reviews=True)
        matched_threshold = self.block_for(threshold, block)
        matched_vo2 = self.block_for(vo2, block)
        matched_easy = self.block_for(easy, block)
        before = self.block_for(before_threshold, block)
        self.assertEqual(matched_threshold["threshold_session_count"], before["threshold_session_count"] + 1)
        self.assertEqual(matched_easy["easy_aerobic_minutes"], automatic["easy_aerobic_minutes"] - 60.0)
        self.assertEqual(matched_easy["easy_session_minutes"], automatic["easy_session_minutes"] - 60.0)
        self.assertEqual(matched_easy["easy_session_minutes_per_week"], automatic["easy_session_minutes_per_week"] - 15.0)
        self.assertLess(matched_easy["easy_session_share_pct"], automatic["easy_session_share_pct"])
        self.assertEqual(matched_easy["total_running_minutes"], automatic["total_running_minutes"])
        for key in (
            "speed_before_kmh",
            "speed_after_kmh",
            "speed_change_pct",
            "pace_change_seconds_per_km",
            "average_weekly_tss",
            "load_start",
            "load_end",
        ):
            self.assertEqual(matched_threshold[key], before[key])
            self.assertEqual(matched_vo2[key], self.block_for(before_vo2, block)[key])
        summary = threshold["manual_session_review_summary"]
        self.assertEqual(summary["corrected_activity_count"], 1)
        self.assertEqual(summary["classification_changed_count"], 1)
        self.assertEqual(summary["classification_transitions"].get("easy_aerobic -> threshold"), 1)
        self.assertGreaterEqual(
            matched_threshold["effectively_classified_count"],
            matched_threshold["automatically_classified_count"],
        )
        self.assertEqual(
            matched_threshold["effective_classification_coverage_pct"],
            matched_threshold["classification_coverage_pct"],
        )
        self.assertEqual(matched_threshold["running_activity_count"], before["running_activity_count"])
        self.assertIn("ikke et mål på algoritmens treffsikkerhet", summary["transition_note"])

    def test_vo2_threshold_swaps_and_easy_to_long(self):
        block = self.seed_block()
        activities = load_running_activities(self.db, block["load_start"], block["load_end"])
        automatic = classify_running_activities(self.db, self.storage, activities)["910001"]["session_type"]
        self.assertEqual(automatic, "easy_aerobic")
        self.add_vo2_session("910002", block["load_start"] + timedelta(days=1))
        self.db.commit()
        vo2_activities = load_running_activities(self.db, block["load_start"], block["load_end"])
        self.assertEqual(
            classify_running_activities(self.db, self.storage, vo2_activities)["910002"]["session_type"],
            "vo2_intervals",
        )
        before_vo2 = self.block_for(vo2_speed_response(self.db, AS_OF, 24, 150, self.storage), block)
        before_threshold = self.block_for(threshold_speed_response(self.db, AS_OF, 24, 150, self.storage), block)
        self.review("910002", "threshold", "CORRECTED", datetime(2026, 12, 1, tzinfo=timezone.utc))
        after_vo2 = self.block_for(vo2_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True), block)
        after_threshold = self.block_for(
            threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True),
            block,
        )
        self.assertEqual(after_vo2["vo2_session_count"], before_vo2["vo2_session_count"] - 1)
        self.assertEqual(after_threshold["threshold_session_count"], before_threshold["threshold_session_count"] + 1)
        self.db.query(SessionTypeReview).delete()
        self.db.commit()
        self.review("910001", "vo2_intervals", "CORRECTED", datetime(2026, 12, 1, tzinfo=timezone.utc))
        vo2 = vo2_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True)
        self.assertEqual(self.block_for(vo2, block)["vo2_session_count"], before_vo2["vo2_session_count"] + 1)
        self.db.query(SessionTypeReview).delete()
        self.db.commit()
        self.review("910001", "long_aerobic", "CORRECTED", datetime(2026, 12, 1, tzinfo=timezone.utc))
        easy = easy_volume_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True)
        matched = self.block_for(easy, block)
        baseline = self.block_for(easy_volume_speed_response(self.db, AS_OF, 24, 150, self.storage), block)
        self.assertEqual(matched["long_aerobic_minutes"], baseline["long_aerobic_minutes"] + 60.0)
        self.assertEqual(matched["easy_aerobic_minutes"], baseline["easy_aerobic_minutes"] - 60.0)
        self.assertEqual(matched["easy_session_minutes"], baseline["easy_session_minutes"])
        self.assertEqual(matched["easy_session_share_pct"], baseline["easy_session_share_pct"])
        self.assertEqual(matched["long_aerobic_session_count"], baseline["long_aerobic_session_count"] + 1)
        self.assertEqual(matched["longest_aerobic_run_minutes"], 60.0)

    def test_threshold_to_vo2_confirmation_reset_and_later_review(self):
        block = self.seed_block()
        self.add_run("load-threshold", block["load_start"] + timedelta(days=1), hr=160.0, duration=3000)
        self.db.commit()
        baseline = self.block_for(threshold_speed_response(self.db, AS_OF, 24, 150, self.storage), block)
        self.assertGreaterEqual(baseline["threshold_session_count"], 1)
        self.review("load-threshold", "vo2_intervals", "CORRECTED", datetime(2026, 12, 20, 8, tzinfo=timezone.utc))
        changed = self.block_for(
            threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True),
            block,
        )
        self.assertEqual(changed["threshold_session_count"], baseline["threshold_session_count"] - 1)
        vo2 = self.block_for(vo2_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True), block)
        self.assertEqual(vo2["vo2_session_count"], 1)
        self.db.query(SessionTypeReview).delete()
        self.db.commit()
        reset = self.block_for(
            threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True),
            block,
        )
        self.assertEqual(reset["threshold_session_count"], baseline["threshold_session_count"])
        self.review("load-threshold", "threshold", "CONFIRMED", datetime(2026, 12, 21, 8, tzinfo=timezone.utc))
        ignored = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True)
        self.assertEqual(ignored["manual_session_review_summary"]["reviewed_activity_count"], 0)
        self.db.query(SessionTypeReview).delete()
        self.db.commit()
        self.review("load-threshold", "threshold", "CONFIRMED", datetime(2026, 12, 20, 8, tzinfo=timezone.utc))
        confirmed = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True)
        self.assertEqual(confirmed["manual_session_review_summary"]["confirmed_activity_count"], 1)
        self.assertEqual(confirmed["manual_session_review_summary"]["classification_changed_count"], 0)
        self.assertEqual(
            self.block_for(confirmed, block)["threshold_session_count"],
            baseline["threshold_session_count"],
        )
        self.db.query(SessionTypeReview).delete()
        self.db.commit()
        self.review("910001", "threshold", "CONFIRMED", datetime(2026, 12, 1, tzinfo=timezone.utc))
        preserved = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True)
        summary = preserved["manual_session_review_summary"]
        self.assertEqual(summary["confirmed_activity_count"], 1)
        self.assertEqual(summary["corrected_activity_count"], 0)
        self.assertEqual(summary["classification_changed_count"], 1)
        self.assertEqual(summary["classification_transitions"].get("easy_aerobic -> threshold"), 1)
        self.assertEqual(
            self.block_for(preserved, block)["threshold_session_count"],
            baseline["threshold_session_count"] + 1,
        )

    def test_utc_local_date_and_reference_day(self):
        self.seed_block()
        # 23:30 UTC 20. desember er 00:30 lokal tid 21. desember i Europe/Oslo.
        self.review(
            "910001",
            "threshold",
            "CORRECTED",
            datetime(2026, 12, 20, 23, 30, tzinfo=timezone.utc),
        )
        before_local_day = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True)
        self.assertEqual(before_local_day["manual_session_review_summary"]["corrected_activity_count"], 0)
        activities = load_running_activities(self.db, date(2026, 1, 1), AS_OF)
        on_local_day = classify_running_activities(
            self.db,
            self.storage,
            activities,
            use_manual_session_reviews=True,
            as_of_date=date(2026, 12, 21),
        )
        self.assertTrue(on_local_day["910001"]["manual_review_applied"])
        self.assertEqual(on_local_day["910001"]["effective_session_type"], "threshold")
        self.db.query(SessionTypeReview).delete()
        self.review("910001", "threshold", "CORRECTED", datetime(2026, 12, 20, 10, tzinfo=timezone.utc))
        same_day = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True)
        self.assertEqual(same_day["manual_session_review_summary"]["corrected_activity_count"], 1)

    def test_missing_thresholds_stay_undocumented(self):
        block = self.seed_block()
        self.db.query(LactateThresholdHistory).delete()
        self.db.commit()
        self.review("910001", "threshold", "CORRECTED", datetime(2026, 12, 1, tzinfo=timezone.utc))
        payload = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True)
        matched = self.block_for(payload, block)
        self.assertFalse(matched["historical_classification_documented"])
        self.assertIn("HISTORICAL_CLASSIFICATION_UNDOCUMENTED", matched["threshold_exclusion_reasons"])
        self.assertFalse(matched["threshold_valid"])
        self.assertGreaterEqual(matched["manual_classified_without_thresholds_count"], 1)
        self.assertGreaterEqual(matched["effectively_classified_count"], 1)
        self.assertEqual(matched["automatically_classified_count"], 0)
        self.assertEqual(matched["automatic_classification_coverage_pct"], 0.0)
        self.assertGreater(matched["effective_classification_coverage_pct"], 0.0)
        self.assertEqual(matched["manual_classified_without_thresholds_count"], matched["effectively_classified_count"])

    def test_invalid_review_and_no_reviews(self):
        block = self.seed_block()
        empty = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True)
        self.assertEqual(empty["manual_session_review_summary"]["reviewed_activity_count"], 0)
        baseline = self.block_for(threshold_speed_response(self.db, AS_OF, 24, 150, self.storage), block)
        self.review("910001", "sprint", "CORRECTED", datetime(2026, 12, 1, tzinfo=timezone.utc))
        payload = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True)
        matched = self.block_for(payload, block)
        self.assertEqual(matched["threshold_session_count"], baseline["threshold_session_count"])
        activities = load_running_activities(self.db, block["load_start"], block["load_end"])
        classified = classify_running_activities(
            self.db, self.storage, activities, use_manual_session_reviews=True, as_of_date=AS_OF
        )
        self.assertTrue(classified["910001"]["manual_review_invalid"])
        self.assertEqual(classified["910001"]["session_type"], classified["910001"]["automatic_session_type"])

    def test_four_flag_combinations_and_no_double_count(self):
        block = self.seed_block()
        self.review("910001", "threshold", "CORRECTED", datetime(2026, 12, 1, tzinfo=timezone.utc))
        for fit in (False, True):
            for analyze, count_key in (
                (threshold_speed_response, "threshold_session_count"),
                (vo2_speed_response, "vo2_session_count"),
                (easy_volume_speed_response, "easy_session_minutes"),
            ):
                disabled = analyze(self.db, AS_OF, 24, 150, self.storage, fit, False)
                enabled = analyze(self.db, AS_OF, 24, 150, self.storage, fit, True)
                self.assertNotIn("manual_session_review_summary", disabled)
                self.assertEqual(enabled["manual_session_review_summary"]["corrected_activity_count"], 1)
                disabled_block = self.block_for(disabled, block)
                enabled_block = self.block_for(enabled, block)
                if count_key == "easy_session_minutes":
                    self.assertEqual(enabled_block[count_key], disabled_block[count_key] - 60.0)
                elif count_key == "threshold_session_count":
                    self.assertEqual(enabled_block[count_key], disabled_block[count_key] + 1)
                else:
                    self.assertEqual(enabled_block[count_key], disabled_block[count_key])
        summary = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True)[
            "manual_session_review_summary"
        ]
        block_sum = sum(
            item["corrected_activity_count"]
            for item in threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True)["blocks"]
        )
        self.assertEqual(summary["corrected_activity_count"], 1)
        self.assertGreaterEqual(block_sum, 1)

    def test_review_query_is_not_per_activity_and_new_review_is_visible(self):
        block = self.seed_block()
        for offset in range(4):
            self.add_run(f"extra-{offset}", block["load_start"] + timedelta(days=2 + offset), hr=130.0)
        self.db.commit()
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True)
        review_queries = sum(1 for statement in statements if "session_type_reviews" in statement.lower())
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(review_queries, 1)
        before = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True)
        self.review("910001", "threshold", "CORRECTED", datetime(2026, 12, 1, tzinfo=timezone.utc))
        after = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage, False, True)
        self.assertEqual(before["manual_session_review_summary"]["corrected_activity_count"], 0)
        self.assertEqual(after["manual_session_review_summary"]["corrected_activity_count"], 1)
