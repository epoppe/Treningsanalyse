"""Tid mellom kvalitetsøkter og observert løpsfart ved samme puls."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.database.models.activity import ActivityLap
from app.database.models.lactate_threshold_history import LactateThresholdHistory
from app.database.models.session_type_review import SessionTypeReview
from app.services.classified_session_basis import classify_running_activities, load_running_activities
from app.services.hrv_speed_response_service import hrv_speed_response
from app.services.load_speed_response_service import history_window
from app.services.quality_session_spacing_response_service import (
    interval_group,
    quality_session_spacing_response,
    resolve_end_time,
)
from app.services.segment_speed_at_hr_service import segment_speed_at_hr
from app.services.sleep_speed_response_service import sleep_speed_response
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from app.services.threshold_speed_response_service import threshold_speed_response
from app.storage import DataStorage
from tests.sqlite_test_utils import make_memory_engine
import tempfile
from pathlib import Path


AS_OF = date(2026, 12, 20)
LT2 = 170.0


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class QualitySessionSpacingTests(unittest.TestCase):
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

    def add_activity(
        self,
        activity_id,
        start,
        *,
        hr=160.0,
        duration=3600,
        name=None,
        end=True,
        elapsed=None,
        moving=None,
        speed=None,
        local_day=None,
    ):
        stored_start = start.replace(tzinfo=None) if getattr(start, "tzinfo", None) else start
        end_time = stored_start + timedelta(seconds=duration) if end is True and duration else end
        if isinstance(end_time, datetime) and end_time.tzinfo is not None:
            end_time = end_time.replace(tzinfo=None)
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=name or str(activity_id),
                start_time=stored_start,
                end_time=end_time,
                local_start_date=local_day or stored_start.date(),
                activity_type=self.running,
                duration=duration,
                elapsed_duration=(duration if duration else None) if elapsed is None else elapsed,
                moving_duration=moving,
                distance=10000,
                average_heart_rate=hr,
                temperature=8.0,
                weather_source="met_frost",
                total_training_effect=3.2 if str(activity_id).isdigit() else None,
            )
        )
        self.db.flush()
        if speed is not None:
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
            self.db.add(
                SteadyRunningSegmentRecord(
                    activity_id=str(activity_id),
                    segment_index=0,
                    start_timestamp="t0",
                    end_timestamp="t1",
                    start_offset_seconds=120,
                    end_offset_seconds=420,
                    duration_seconds=300,
                    mean_speed_mps=_speed_mps(speed),
                    mean_heart_rate=150.0,
                    mean_grade_pct=0.0,
                    heart_rate_coverage_pct=98,
                    speed_coverage_pct=99,
                    grade_unknown=False,
                    mean_temperature=8.0,
                    heart_rate_drift_bpm=1.0,
                    algorithm_version=ALGORITHM_VERSION,
                )
            )

    def add_vo2(self, activity_id, start, *, speed=12.0):
        self.add_activity(activity_id, start, hr=150.0, duration=1200, speed=speed)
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
        records = []
        stored_start = start.replace(tzinfo=None) if getattr(start, "tzinfo", None) else start
        for second in range(0, 1201, 10):
            phase = (second // 180) % 2
            records.append(
                {
                    "activity_id": int(activity_id),
                    "timestamp": stored_start + timedelta(seconds=second),
                    "distance": 3.0 * second,
                    "speed": 3.0,
                    "heart_rate": 178 if phase == 0 and second < 1080 else 125,
                    "cadence": 170,
                }
            )
        self.storage.save_activity_details(records)

    def payload(self, **kwargs):
        return quality_session_spacing_response(self.db, AS_OF, 36, 150, self.storage, **kwargs)

    def session_type(self, activity_id):
        activities = load_running_activities(self.db, date(2015, 1, 1), AS_OF)
        classified = classify_running_activities(self.db, self.storage, activities, as_of_date=AS_OF)
        return classified[str(activity_id)]["session_type"]

    def pair_at(self, previous_start, current_start, *, previous_hr=160.0, current_hr=160.0, speed=12.0, previous_speed=None):
        self.add_activity("prev", previous_start, hr=previous_hr, speed=previous_speed)
        self.add_activity("curr", current_start, hr=current_hr, speed=speed)
        self.db.commit()

    def test_threshold_after_threshold(self):
        self.pair_at(datetime(2026, 6, 1, 8), datetime(2026, 6, 3, 8), speed=12.4)
        self.assertEqual(self.session_type("prev"), "threshold")
        self.assertEqual(self.session_type("curr"), "threshold")
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_pair_count"], 1)
        self.assertEqual(result["coverage"]["current_session_type_counts"]["threshold"], 1)
        self.assertEqual(result["coverage"]["previous_session_type_counts"]["threshold"], 1)
        self.assertEqual(result["interval_groups"][1]["session_pair_count"], 1)

    def test_vo2_after_threshold_and_threshold_after_vo2(self):
        self.add_activity("thr", datetime(2026, 6, 1, 8), hr=160.0)
        self.add_vo2("9201", datetime(2026, 6, 3, 8), speed=12.2)
        self.add_activity("thr2", datetime(2026, 6, 5, 8), hr=160.0, speed=12.5)
        self.db.commit()
        self.assertEqual(self.session_type("9201"), "vo2_intervals")
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_pair_count"], 2)
        self.assertEqual(result["coverage"]["previous_session_type_counts"]["threshold"], 1)
        self.assertEqual(result["coverage"]["previous_session_type_counts"]["vo2_intervals"], 1)
        self.assertEqual(result["coverage"]["current_session_type_counts"]["vo2_intervals"], 1)
        self.assertEqual(result["coverage"]["current_session_type_counts"]["threshold"], 1)

    def test_vo2_after_vo2(self):
        self.add_vo2("9202", datetime(2026, 6, 1, 8), speed=12.0)
        self.add_vo2("9203", datetime(2026, 6, 3, 8), speed=12.3)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_pair_count"], 1)
        self.assertEqual(result["coverage"]["previous_session_type_counts"], {"vo2_intervals": 1})
        self.assertEqual(result["coverage"]["current_session_type_counts"], {"vo2_intervals": 1})

    def test_manual_correction_makes_quality_session(self):
        self.add_activity("easy-prev", datetime(2026, 6, 1, 8), hr=130.0)
        self.add_activity("easy-curr", datetime(2026, 6, 3, 8), hr=130.0, speed=12.1)
        self.db.add(
            SessionTypeReview(
                activity_id="easy-prev",
                manual_session_type="threshold",
                review_status="CORRECTED",
                reviewed_at=datetime(2026, 6, 2, tzinfo=timezone.utc),
            )
        )
        self.db.add(
            SessionTypeReview(
                activity_id="easy-curr",
                manual_session_type="vo2_intervals",
                review_status="CORRECTED",
                reviewed_at=datetime(2026, 6, 4, tzinfo=timezone.utc),
            )
        )
        self.db.commit()
        automatic = self.payload()
        self.assertEqual(automatic["coverage"]["valid_pair_count"], 0)
        reviewed = self.payload(use_manual_session_reviews=True)
        self.assertEqual(reviewed["coverage"]["valid_pair_count"], 1)
        self.assertEqual(reviewed["coverage"]["previous_session_type_counts"], {"threshold": 1})
        self.assertEqual(reviewed["coverage"]["current_session_type_counts"], {"vo2_intervals": 1})

    def test_easy_run_between_quality_sessions(self):
        self.add_activity("prev", datetime(2026, 6, 1, 8), hr=160.0)
        self.add_activity("easy", datetime(2026, 6, 2, 8), hr=130.0, duration=2400)
        self.add_activity("curr", datetime(2026, 6, 3, 8), hr=160.0, speed=12.2)
        self.db.commit()
        self.assertIn(self.session_type("easy"), {"easy_aerobic", "recovery_run"})
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_pair_count"], 1)
        group = next(item for item in result["interval_groups"] if item["session_pair_count"] == 1)
        self.assertIsNone(group["median_intervening_running_minutes"])

    def mark_easy(self, activity_id, reviewed_at):
        self.db.add(
            SessionTypeReview(
                activity_id=str(activity_id),
                manual_session_type="easy_aerobic",
                review_status="CORRECTED",
                reviewed_at=reviewed_at,
            )
        )

    def seed_group(self, prefix, first_day, gap_days, count, *, intervening_minutes, missing_duration=False):
        day = datetime.combine(first_day, datetime.min.time()).replace(hour=8)
        self.add_activity(f"{prefix}-0", day, hr=160.0, speed=11.0)
        for index in range(count):
            if intervening_minutes is not None or missing_duration:
                easy_start = day + timedelta(hours=20)
                easy_id = f"{prefix}-easy-{index}"
                if missing_duration and index == count - 1:
                    self.add_activity(easy_id, easy_start, hr=130.0, duration=None, end=easy_start + timedelta(minutes=40))
                    self.mark_easy(easy_id, easy_start + timedelta(hours=1))
                else:
                    self.add_activity(easy_id, easy_start, hr=130.0, duration=int(intervening_minutes * 60))
            day = day + timedelta(days=gap_days)
            self.add_activity(f"{prefix}-{index + 1}", day, hr=160.0, speed=12.0 + index * 0.01)
        self.db.commit()

    def test_missing_intervening_duration_is_unknown(self):
        self.seed_group("known", date(2026, 2, 2), 2, 5, intervening_minutes=40)
        known = self.payload()
        known_group = next(item for item in known["interval_groups"] if item["group"] == "AROUND_48H")
        self.assertEqual(known["coverage"]["valid_pair_count"], 5)
        self.assertEqual(known_group["median_intervening_running_minutes"], 40)
        self.assertNotIn("MISSING_INTERVENING_DURATION", known["quality_reasons"])
        self.db.query(SessionTypeReview).delete()
        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()

        self.seed_group("short", date(2026, 1, 5), 1, 5, intervening_minutes=40)
        self.seed_group("long", date(2026, 6, 1), 5, 5, intervening_minutes=40, missing_duration=True)
        missing_activity = self.db.get(Activity, "long-easy-4")
        self.assertIsNone(missing_activity.duration)
        self.assertIsNone(missing_activity.elapsed_duration)
        result = self.payload(use_manual_session_reviews=True)
        self.assertEqual(result["coverage"]["valid_pair_count"], 10)
        short_group = next(item for item in result["interval_groups"] if item["group"] == "SHORT")
        long_group = next(item for item in result["interval_groups"] if item["group"] == "LONG")
        self.assertEqual(short_group["session_pair_count"], 5)
        self.assertEqual(long_group["session_pair_count"], 5)
        self.assertEqual(short_group["median_intervening_running_minutes"], 40)
        self.assertIsNone(long_group["median_intervening_running_minutes"])
        self.assertIn("MISSING_INTERVENING_DURATION", result["quality_reasons"])
        self.assertNotIn("INTERVENING_LOAD_DIFFERENCE", result["quality_reasons"])

    def test_elapsed_duration_counts_when_duration_is_missing(self):
        self.seed_group("elapsed", date(2026, 3, 2), 2, 5, intervening_minutes=40)
        for index in range(5):
            easy = self.db.get(Activity, f"elapsed-easy-{index}")
            easy.duration = None
            easy.elapsed_duration = 2400
            self.mark_easy(easy.activity_id, datetime(2026, 3, 3, 8, tzinfo=timezone.utc) + timedelta(days=index * 2))
        self.db.commit()
        self.assertEqual(self.session_type("elapsed-easy-0"), "unknown")
        result = self.payload(use_manual_session_reviews=True)
        group = next(item for item in result["interval_groups"] if item["group"] == "AROUND_48H")
        self.assertEqual(result["coverage"]["valid_pair_count"], 5)
        self.assertEqual(group["median_intervening_running_minutes"], 40)
        self.assertNotIn("MISSING_INTERVENING_DURATION", result["quality_reasons"])

    def test_unknown_intervening_session_is_excluded(self):
        self.add_activity("prev", datetime(2026, 6, 1, 8), hr=160.0)
        self.add_activity("unknown", datetime(2026, 6, 2, 8), hr=None, duration=2400)
        self.add_activity("curr", datetime(2026, 6, 3, 8), hr=160.0, speed=12.2)
        self.db.commit()
        self.assertEqual(self.session_type("unknown"), "unknown")
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_pair_count"], 0)
        self.assertEqual(result["coverage"]["exclusion_counts"]["UNCERTAIN_CLASSIFICATION"], 1)

    def test_intervening_race_is_excluded(self):
        self.add_activity("prev", datetime(2026, 6, 1, 8), hr=160.0)
        self.add_activity("race", datetime(2026, 6, 2, 8), hr=165.0, duration=2400, name="Oslo Marathon race")
        self.add_activity("curr", datetime(2026, 6, 3, 8), hr=160.0, speed=12.2)
        self.db.commit()
        self.assertEqual(self.session_type("race"), "race")
        result = self.payload()
        self.assertEqual(result["coverage"]["exclusion_counts"]["INTERVENING_HARD_SESSION"], 1)

    def test_previous_session_without_speed_still_pairs(self):
        self.add_activity("prev", datetime(2026, 6, 1, 8), hr=160.0, speed=None)
        self.add_activity("curr", datetime(2026, 6, 3, 8), hr=160.0, speed=12.2)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_pair_count"], 1)

    def test_following_session_without_speed_is_excluded(self):
        self.add_activity("prev", datetime(2026, 6, 1, 8), hr=160.0, speed=12.0)
        self.add_activity("curr", datetime(2026, 6, 3, 8), hr=160.0, speed=None)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["exclusion_counts"]["MISSING_SPEED_OBSERVATION"], 1)

    def test_interval_uses_end_to_start(self):
        previous_start = datetime(2026, 6, 1, 8)
        self.add_activity("prev", previous_start, hr=160.0, duration=3600)
        self.add_activity("curr", datetime(2026, 6, 3, 9), hr=160.0, speed=12.0)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_pair_count"], 1)
        hours = (datetime(2026, 6, 3, 9) - datetime(2026, 6, 1, 9)).total_seconds() / 3600
        self.assertEqual(hours, 48)
        self.assertEqual(interval_group(hours), "AROUND_48H")
        self.assertEqual(result["interval_groups"][1]["session_pair_count"], 1)

    def test_missing_end_time_uses_elapsed_fallback(self):
        start = datetime(2026, 6, 1, 8)
        self.add_activity("prev", start, hr=160.0, duration=3600, end=None, elapsed=3600, moving=1200)
        self.add_activity("curr", datetime(2026, 6, 3, 9), hr=160.0, speed=12.0)
        self.db.commit()
        activity = self.db.get(Activity, "prev")
        end, source = resolve_end_time(activity)
        self.assertEqual(source, "START_PLUS_ELAPSED_DURATION")
        self.assertEqual(end, datetime(2026, 6, 1, 9, tzinfo=timezone.utc))
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_pair_count"], 1)
        self.assertTrue(result["parameters"]["moving_duration_used_as_end"] is False)

    def test_overlapping_activities_are_excluded(self):
        self.add_activity("prev", datetime(2026, 6, 1, 8), hr=160.0, duration=6 * 3600)
        self.add_activity("curr", datetime(2026, 6, 1, 12), hr=160.0, speed=12.0)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["exclusion_counts"]["OVERLAPPING_ACTIVITIES"], 1)

    def test_two_quality_sessions_same_day(self):
        self.add_activity("prev", datetime(2026, 6, 1, 7), hr=160.0, duration=3600)
        self.add_activity("curr", datetime(2026, 6, 1, 16), hr=160.0, speed=12.0)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["exclusion_counts"]["INTERVAL_OUTSIDE_BOUNDS"], 1)

    def test_dst_transition_uses_utc_hours(self):
        previous_end = datetime(2026, 3, 28, 22, tzinfo=timezone.utc)
        current_start = datetime(2026, 3, 30, 22, tzinfo=timezone.utc)
        self.add_activity("prev", previous_end - timedelta(hours=1), hr=160.0, duration=3600, local_day=date(2026, 3, 28))
        self.add_activity("curr", current_start, hr=160.0, speed=12.0, local_day=date(2026, 3, 30))
        self.db.commit()
        hours = (current_start - previous_end).total_seconds() / 3600
        self.assertEqual(hours, 48)
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_pair_count"], 1)
        self.assertEqual(result["interval_groups"][1]["session_pair_count"], 1)

    def test_group_boundaries(self):
        self.assertIsNone(interval_group(11.999))
        self.assertEqual(interval_group(12), "SHORT")
        self.assertEqual(interval_group(35.999), "SHORT")
        self.assertEqual(interval_group(36), "AROUND_48H")
        self.assertEqual(interval_group(59.999), "AROUND_48H")
        self.assertEqual(interval_group(60), "AROUND_72H")
        self.assertEqual(interval_group(83.999), "AROUND_72H")
        self.assertEqual(interval_group(84), "AROUND_96H")
        self.assertEqual(interval_group(107.999), "AROUND_96H")
        self.assertEqual(interval_group(108), "LONG")
        self.assertEqual(interval_group(168), "LONG")
        self.assertIsNone(interval_group(168.001))

    def test_pair_can_cross_period_start(self):
        window = history_window(AS_OF, 3)
        previous = datetime.combine(window["start"] - timedelta(days=2), datetime.min.time()).replace(hour=8)
        current = datetime.combine(window["start"], datetime.min.time()).replace(hour=8)
        self.add_activity("prev", previous, hr=160.0)
        self.add_activity("curr", current, hr=160.0, speed=12.0)
        self.db.commit()
        result = quality_session_spacing_response(self.db, AS_OF, 3, 150, self.storage)
        self.assertEqual(result["coverage"]["candidate_pair_count"], 1)
        self.assertEqual(result["coverage"]["valid_pair_count"], 1)

    def seed_pairs(self, count, *, gap_for, speed_for, start=date(2026, 1, 5), prefix="seed"):
        day = datetime.combine(start, datetime.min.time()).replace(hour=8)
        self.add_activity(f"{prefix}-0", day, hr=160.0, speed=11.0)
        for index in range(count):
            day = day + timedelta(days=gap_for(index))
            self.add_activity(f"{prefix}-{index + 1}", day, hr=160.0, speed=speed_for(index))
        self.db.commit()

    def test_twenty_nine_and_thirty_pairs(self):
        self.seed_pairs(29, gap_for=lambda index: 2 if index % 2 == 0 else 5, speed_for=lambda index: 11.0 + index * 0.04)
        short = self.payload()
        self.assertEqual(short["coverage"]["valid_pair_count"], 29)
        self.assertIsNone(short["correlation"]["spearman_rho"])
        self.assertIn("INSUFFICIENT_PAIRS", short["correlation"]["quality_reasons"])
        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_pairs(30, gap_for=lambda index: 2 if index % 2 == 0 else 5, speed_for=lambda index: 11.0 + index * 0.04)
        full = self.payload()
        self.assertEqual(full["coverage"]["valid_pair_count"], 30)
        self.assertIsNotNone(full["correlation"]["spearman_rho"])

    def test_insufficient_interval_variation(self):
        self.seed_pairs(30, gap_for=lambda _index: 2, speed_for=lambda index: 11.0 + index * 0.04)
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_pair_count"], 30)
        self.assertIsNone(result["correlation"]["spearman_rho"])
        self.assertIn("INSUFFICIENT_INTERVAL_VARIATION", result["correlation"]["quality_reasons"])
        self.assertGreaterEqual(sum(group["session_pair_count"] for group in result["interval_groups"]), 30)

    def test_positive_and_negative_correlation(self):
        self.seed_pairs(
            30,
            gap_for=lambda index: 2 + (index % 5),
            speed_for=lambda index: 11.0 + (2 + (index % 5)) * 0.2,
        )
        positive = self.payload()
        self.assertGreater(positive["correlation"]["spearman_rho"], 0.9)
        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_pairs(
            30,
            gap_for=lambda index: 2 + (index % 5),
            speed_for=lambda index: 13.5 - (2 + (index % 5)) * 0.2,
        )
        negative = self.payload()
        self.assertLess(negative["correlation"]["spearman_rho"], -0.9)

    def test_existing_analyses_are_unchanged(self):
        self.pair_at(datetime(2026, 6, 1, 8), datetime(2026, 6, 3, 8), speed=12.0, previous_speed=12.0)
        sleep_before = sleep_speed_response(self.db, AS_OF, 12, 150)
        hrv_before = hrv_speed_response(self.db, AS_OF, 12, 150)
        speed_before = segment_speed_at_hr(self.db, AS_OF, 12)
        threshold_before = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage)
        self.payload()
        sleep_after = sleep_speed_response(self.db, AS_OF, 12, 150)
        hrv_after = hrv_speed_response(self.db, AS_OF, 12, 150)
        speed_after = segment_speed_at_hr(self.db, AS_OF, 12)
        threshold_after = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage)
        for before, after in (
            (sleep_before, sleep_after),
            (hrv_before, hrv_after),
            (speed_before, speed_after),
            (threshold_before, threshold_after),
        ):
            before.pop("calculation_seconds", None)
            after.pop("calculation_seconds", None)
            self.assertEqual(before, after)

    def test_query_count_does_not_grow(self):
        self.seed_pairs(6, gap_for=lambda _index: 2, speed_for=lambda index: 12.0 + index * 0.01)
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        self.payload()
        short = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        statements.clear()
        self.seed_pairs(6, gap_for=lambda _index: 2, speed_for=lambda index: 12.2, start=date(2026, 8, 1), prefix="more")
        statements.clear()
        before_changes = self.db.connection().connection.total_changes
        self.payload()
        long = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(self.db.connection().connection.total_changes, before_changes)
        self.assertEqual(short, long)
        self.assertLess(short, 20)

    def test_api_defaults(self):
        from app.dependencies import get_data_storage, get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_data_storage] = lambda: self.storage
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)
        response = client.get("/api/analysis/personal/quality-session-spacing", params={"as_of_date": AS_OF.isoformat()})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["analysis_period"]["months"], 36)
        self.assertEqual(body["target_hr_bpm"], 150.0)
        self.assertIn("interval_groups", body)
        self.assertIn("coverage", body)
        bad = client.get("/api/analysis/personal/quality-session-spacing", params={"months": 9})
        self.assertEqual(bad.status_code, 400)


if __name__ == "__main__":
    unittest.main()
