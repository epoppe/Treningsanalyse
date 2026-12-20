"""Personlige baselines, distanseestimat og rådhistorikk uten fremtidig lekkasje."""

import unittest
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, HRV
from app.services.comparable_session_service import ComparableSessionService, personal_baselines
from app.services.goal_context_service import performance_history
from app.services.recommendation_outcome_service import advice_history
from app.services.summary_service import SummaryService
from tests.sqlite_test_utils import make_memory_engine


class PersonalAnalysisTests(unittest.TestCase):
    day = date(2026, 6, 20)

    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.running = ActivityType(type_key="running", type_name="Running")
        self.treadmill = ActivityType(type_key="treadmill_running", type_name="Treadmill")
        self.db.add_all([self.running, self.treadmill])
        self.db.commit()

    def add_run(self, key, day, **kwargs):
        row = Activity(
            activity_id=str(key),
            activity_name=f"Run {key}",
            start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
            local_start_date=day,
            activity_type=self.running,
            duration=kwargs.pop("duration", 3000),
            distance=kwargs.pop("distance", 10000),
            average_heart_rate=kwargs.pop("average_heart_rate", 145),
            average_speed=kwargs.pop("average_speed", 3.0),
            **kwargs,
        )
        self.db.add(row)
        self.db.flush()
        return row

    def test_baseline_ignores_as_of_day_and_later_readings(self):
        for offset, value in enumerate((40, 42, 44, 90)):
            self.db.add(HRV(measurement_date=self.day - timedelta(days=3 - offset), rmssd=value))
        self.db.commit()
        payload = personal_baselines(self.db, self.day)
        window = payload["by_window"]["7"]["hrv_rmssd"]
        self.assertEqual(window["n"], 3)
        self.assertEqual(window["median"], 42)
        self.assertEqual(payload["baseline_ends"], "2026-06-19")

    def test_comparable_sessions_separate_treadmill_from_outdoor(self):
        reference = self.add_run("ref", self.day - timedelta(days=1), distance=10000, duration=3000)
        self.add_run("earlier", self.day - timedelta(days=8), distance=10100, duration=3050)
        treadmill = self.add_run("mill", self.day - timedelta(days=4), distance=10000, duration=3000)
        treadmill.activity_type = self.treadmill
        self.db.commit()
        payload = ComparableSessionService(self.db).find_comparable_sessions(reference.activity_id)
        ids = {item["activity_id"] for item in payload["matches"]}
        self.assertIn("earlier", ids)
        self.assertNotIn("mill", ids)
        self.assertEqual(payload["surface"], "outdoor")

    def test_short_distance_does_not_use_endurance_model(self):
        self.add_run(
            "half",
            self.day - timedelta(days=10),
            distance=21097,
            duration=5400,
            average_speed=3.9,
        )
        self.db.commit()
        payload = performance_history(self.db, self.day)
        by_key = {item["distance"]: item for item in payload["distances"]}
        self.assertIsNone(by_key["600m"]["estimate_sec"])
        self.assertEqual(by_key["600m"]["model"], "unavailable")
        self.assertIsNone(by_key["1k"]["estimate_sec"])
        self.assertNotEqual(by_key["half"]["model"], "critical_speed")

    def test_near_distance_effort_sets_estimate_and_ignores_future(self):
        self.add_run("5k-old", self.day - timedelta(days=40), distance=5000, duration=1200)
        self.add_run("5k-future", self.day + timedelta(days=2), distance=5000, duration=1100)
        self.db.commit()
        payload = performance_history(self.db, self.day)
        five = next(item for item in payload["distances"] if item["distance"] == "5k")
        self.assertEqual(five["estimate_sec"], 1200.0)
        self.assertEqual(five["sample_count"], 1)
        self.assertEqual(five["efforts"][0]["activity_id"], "5k-old")

    def test_advice_history_is_observational_and_does_not_train(self):
        payload = advice_history(self.db, self.day)
        self.assertFalse(payload["causal_claim"])
        self.assertFalse(payload["adaptive_model"]["trained"])
        self.assertFalse(payload["adaptive_model"]["activated"])
        self.assertEqual(payload["count"], 0)
        self.assertIn("ikke at rådet forårsaket", payload["note"])

    def test_recovery_baseline_converts_garmin_minutes_to_hours(self):
        self.add_run(
            "hard",
            self.day - timedelta(days=2),
            total_training_effect=4.0,
            recovery_time=1440,
        )
        self.db.commit()
        payload = personal_baselines(self.db, self.day)
        recovery = payload["metrics"]["recovery_after_hard_h"]
        self.assertEqual(recovery["median"], 24)
        match = ComparableSessionService(self.db).find_comparable_sessions("hard")
        self.assertEqual(match["status"], "ok")

    def test_comparable_match_reports_recovery_in_hours(self):
        reference = self.add_run("ref", self.day - timedelta(days=1), distance=10000, duration=3000)
        self.add_run(
            "peer",
            self.day - timedelta(days=6),
            distance=10050,
            duration=3010,
            recovery_time=90,
        )
        self.db.commit()
        payload = ComparableSessionService(self.db).find_comparable_sessions(reference.activity_id)
        peer = next(item for item in payload["matches"] if item["activity_id"] == "peer")
        self.assertEqual(peer["recovery_time_h"], 1.5)

    def test_monthly_summary_does_not_treat_legacy_score_as_tss(self):
        self.add_run(
            "legacy",
            date(2026, 5, 4),
            training_stress_score=180,
            epoc=180,
            duration=3600,
        )
        self.db.commit()
        service = SummaryService.__new__(SummaryService)
        service.db = self.db
        summary = service.calculate_monthly_summary(2026, 5, commit=False)
        self.assertIsNone(summary.total_tss)
