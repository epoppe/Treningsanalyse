import unittest
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, AthleteFeedback, Base, DailyCheck, Sleep
from app.services.coaching_clock import assessment_time
from app.services.musculoskeletal_readiness_service import MusculoskeletalReadinessService
from app.services.next_best_workout_service import NextBestWorkoutService
from app.services.training_readiness_service import TrainingReadinessService
from app.services.workout_candidate_ranker import WorkoutCandidateRanker

OSLO = ZoneInfo("Europe/Oslo")


class SleepScoreBasisTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.service = TrainingReadinessService(self.db)
        self.day = date(2026, 6, 15)

    def _baseline(self, score):
        for offset in range(10, 20):
            self.db.add(Sleep(sleep_date=self.day - timedelta(days=offset), overall_score=score, sleep_score=score))
        self.db.commit()

    def test_score_80_is_not_zero_without_personal_reference(self):
        score, details = self.service._calculate_sleep_score(
            [{"date": self.day.isoformat(), "overall_score": 80}],
            self.day,
        )
        self.assertEqual(details["method"], "fallback_fixed_range")
        self.assertAlmostEqual(score, 42.9, places=1)
        self.assertGreater(score, 0)

    def test_personal_reference_uses_raw_garmin_scale(self):
        for offset, score_value in enumerate(range(70, 80), start=10):
            self.db.add(Sleep(
                sleep_date=self.day - timedelta(days=offset),
                overall_score=score_value,
                sleep_score=score_value,
            ))
        self.db.commit()
        score, details = self.service._calculate_sleep_score(
            [{"date": self.day.isoformat(), "overall_score": 80}],
            self.day,
        )
        self.assertEqual(details["method"], "personal_sleep_percentiles")
        self.assertEqual(details["scale"], "garmin_raw")
        self.assertAlmostEqual(details["raw_avg"], 80.0)
        self.assertGreater(score, 0)

    def test_constant_reference_falls_back_once(self):
        self._baseline(80)
        score, details = self.service._calculate_sleep_score(
            [{"date": self.day.isoformat(), "overall_score": 80}],
            self.day,
        )
        self.assertEqual(details["method"], "fallback_fixed_range")
        self.assertAlmostEqual(score, 42.9, places=1)

    def test_zero_is_a_score_and_missing_nights_are_skipped(self):
        score, details = self.service._calculate_sleep_score(
            [
                {"date": self.day.isoformat(), "overall_score": 0},
                {"date": (self.day - timedelta(days=1)).isoformat(), "overall_score": None, "sleep_score": None},
            ],
            self.day,
        )
        self.assertEqual(details["nights"], 1)
        self.assertEqual(score, 0.0)

    def test_missing_scores_do_not_become_zero(self):
        score, details = self.service._calculate_sleep_score(
            [{"date": self.day.isoformat(), "overall_score": None}],
            self.day,
        )
        self.assertEqual(details["method"], "fallback_no_scores")
        self.assertEqual(score, 50.0)


class AdviceClockAndLoadTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.running = ActivityType(type_key="running", type_name="Run")
        self.treadmill = ActivityType(type_key="treadmill_running", type_name="Treadmill")
        self.db.add_all([self.running, self.treadmill])
        self.db.commit()
        self.service = NextBestWorkoutService(self.db)
        self.service._classifier.classify_activity = lambda activity, end_date=None, include_treadmill=False: {
            "session_type": "threshold" if (activity.total_training_effect or 0) >= 3.5 else "easy_aerobic"
        }

    def test_morning_and_afternoon_use_activity_end(self):
        end_local = datetime(2026, 6, 14, 19, 0, tzinfo=OSLO)
        start_utc = (end_local - timedelta(hours=1)).astimezone(timezone.utc).replace(tzinfo=None)
        self.db.add(Activity(
            activity_id="hard-1",
            activity_type=self.running,
            start_time=start_utc,
            end_time=end_local.astimezone(timezone.utc).replace(tzinfo=None),
            local_start_date=date(2026, 6, 14),
            duration=3600,
            total_training_effect=4.0,
        ))
        self.db.commit()
        day = date(2026, 6, 15)
        morning = self.service._last_hard_session(
            day,
            assessed_at=datetime(2026, 6, 15, 8, 0, tzinfo=OSLO),
        )
        afternoon = self.service._last_hard_session(
            day,
            assessed_at=datetime(2026, 6, 15, 16, 0, tzinfo=OSLO),
        )
        self.assertAlmostEqual(morning["hours_since"], 13.0, places=1)
        self.assertAlmostEqual(afternoon["hours_since"], 21.0, places=1)

    def test_dst_spring_keeps_local_elapsed_hours(self):
        # 2026-03-29 Europe/Oslo går fra 02:00 til 03:00.
        end_local = datetime(2026, 3, 28, 19, 0, tzinfo=OSLO)
        self.db.add(Activity(
            activity_id="dst-1",
            activity_type=self.running,
            start_time=end_local.astimezone(timezone.utc).replace(tzinfo=None) - timedelta(hours=1),
            end_time=end_local.astimezone(timezone.utc).replace(tzinfo=None),
            local_start_date=date(2026, 3, 28),
            duration=3600,
            total_training_effect=4.2,
        ))
        self.db.commit()
        assessed = datetime(2026, 3, 29, 8, 0, tzinfo=OSLO)
        found = self.service._last_hard_session(date(2026, 3, 29), assessed_at=assessed)
        # Sommertid gjør at klokken hopper, men restitusjon måles i forløpt tid.
        self.assertAlmostEqual(found["hours_since"], 12.0, places=1)

    def test_treadmill_counts_when_pace_excludes_it(self):
        self.db.add(Activity(
            activity_id="mill-1",
            activity_type=self.treadmill,
            start_time=datetime(2026, 6, 14, 16, 0),
            end_time=datetime(2026, 6, 14, 17, 0),
            local_start_date=date(2026, 6, 14),
            duration=3600,
            total_training_effect=4.0,
        ))
        self.db.commit()
        found = self.service._last_hard_session(
            date(2026, 6, 15),
            include_treadmill=False,
            assessed_at=datetime(2026, 6, 15, 8, 0, tzinfo=OSLO),
        )
        self.assertEqual(found["activity_id"], "mill-1")
        hard_7, _hard_14 = self.service._hard_day_counts(date(2026, 6, 15), include_treadmill=False)
        self.assertEqual(hard_7, 1)

    def test_future_activity_is_ignored(self):
        self.db.add(Activity(
            activity_id="later",
            activity_type=self.running,
            start_time=datetime(2026, 6, 15, 18, 0),
            end_time=datetime(2026, 6, 15, 19, 0),
            local_start_date=date(2026, 6, 15),
            duration=3600,
            total_training_effect=4.0,
        ))
        self.db.commit()
        found = self.service._last_hard_session(
            date(2026, 6, 15),
            assessed_at=datetime(2026, 6, 15, 8, 0, tzinfo=OSLO),
        )
        self.assertIsNone(found)

    def test_historical_assessment_ends_local_day(self):
        stamp = assessment_time(date(2026, 6, 14), now=datetime(2026, 6, 15, 8, 0, tzinfo=OSLO))
        self.assertEqual(stamp.hour, 23)
        self.assertEqual(stamp.tzinfo, OSLO)


class FeedbackAndDecisionTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        running = ActivityType(type_key="running", type_name="Run")
        self.db.add(running)
        self.db.add(Activity(
            activity_id="run-1",
            activity_type=running,
            start_time=datetime(2026, 6, 10, 8, 0),
            local_start_date=date(2026, 6, 10),
            duration=3600,
        ))
        self.db.commit()

    def test_old_pain_is_not_todays_symptom(self):
        self.db.add(AthleteFeedback(
            activity_id="run-1",
            pain=8,
            legs="heavy",
            recorded_at=datetime(2026, 6, 12, 18, 0, tzinfo=timezone.utc),
        ))
        self.db.commit()
        assessed = MusculoskeletalReadinessService(self.db).assess(date(2026, 6, 15))
        self.assertNotIn("pain_above_conservative_threshold", assessed["evidence"])
        self.assertEqual(assessed["feedback_status"], "stale_needs_reassessment")
        self.assertNotEqual(assessed["musculoskeletal_readiness"], "low")

    def test_recovery_rationale_does_not_format_missing_tsb(self):
        service = NextBestWorkoutService(self.db)
        workout, rationale, _contra, trace = service._decide({
            "day": date(2026, 6, 15),
            "readiness": 60,
            "tsb": None,
            "training_block": "base",
            "training_phase": {"phase": "base"},
            "load_variability": {"flags": []},
            "params": {},
            "hard_days_7d": 0,
            "rest_required": False,
            "recovery_required": True,
            "musculoskeletal": {"musculoskeletal_readiness": "low", "evidence": ["pain_caution"]},
            "trained_today": {"any": False, "hard": False},
        })
        self.assertIn(workout, {"recovery_run", "rest"})
        self.assertTrue(any("musculoskeletal" in item for item in rationale))
        self.assertFalse(any("TSB=" in item for item in rationale))
        self.assertTrue(any(item.get("factor") == "musculoskeletal" for item in trace))

    def test_missing_hrv_does_not_abstain_or_force_rest(self):
        status, alternatives, workout, confidence = NextBestWorkoutService._decision_status(
            {"hrv_delta_pct": None, "readiness": 72, "musculoskeletal": {}, "rest_required": False},
            {"close_race": False, "ranked_eligible": ["easy_run", "recovery_run"]},
            "easy_run",
            0.6,
            0.6,
            "ok",
        )
        self.assertNotEqual(status, "abstain")
        self.assertEqual(workout, "easy_run")
        self.assertLessEqual(confidence, 0.6)
        self.assertLessEqual(len(alternatives), 1)

    def test_overlapping_signals_do_not_create_high_evidence(self):
        service = NextBestWorkoutService(self.db)
        strength = service._evidence_strength(
            {"readiness": 70, "tsb": 2, "hrv_delta_pct": -2, "lt1_confidence": 0.8},
            [],
        )
        self.assertLessEqual(strength, 0.7)

    def test_rest_alternatives_follow_the_same_limits(self):
        context = {
            "rest_required": True,
            "readiness": 20,
            "tsb": -5,
            "hard_blocked": True,
            "recovery_required": False,
            "load_variability": {"flags": []},
        }
        self.assertFalse(WorkoutCandidateRanker._eligible("easy_run", context)[0])
        status, alternatives, workout, _conf = NextBestWorkoutService._decision_status(
            {**context, "hrv_delta_pct": -20, "musculoskeletal": {"musculoskeletal_readiness": "low"}},
            {"close_race": False, "ranked_eligible": ["easy_run", "recovery_run", "rest"]},
            "rest",
            0.4,
            0.4,
            "ok",
        )
        self.assertEqual(workout, "rest")
        self.assertTrue(all(item["workout_type"] == "rest" for item in alternatives))

    def test_day_check_is_stored_with_timestamp(self):
        from app.services.daily_check_service import DailyCheckService

        row = DailyCheckService(self.db).save(date(2026, 6, 15), {"surplus": 2, "legs": "heavy", "pain": 1})
        self.assertIsNotNone(row.recorded_at)
        self.assertIsNone(row.illness)
        loaded = DailyCheckService(self.db).for_day(date(2026, 6, 15), assessed_at=datetime.now(timezone.utc) + timedelta(minutes=1))
        self.assertEqual(loaded.surplus, 2)
