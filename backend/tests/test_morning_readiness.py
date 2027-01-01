import unittest
from datetime import date, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database.models import Base, Activity, ActivityType, BodyBattery, HRV, Sleep
from app.services.activity_coverage import record_coverage
from app.services.dashboard_health_basis import morning_health_basis
from app.services.ppap_metrics_service import PpapMetricsService
from app.services.training_readiness_service import TrainingReadinessService


class MorningReadinessTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.today = date.today()
        self.yesterday = self.today - timedelta(days=1)
        self.db.add(Activity(
            activity_id="201",
            start_time=datetime.combine(self.yesterday, datetime.min.time()).replace(hour=8),
            local_start_date=self.yesterday,
            activity_name="Rolig løp",
            activity_type=ActivityType(type_key="running", type_name="Run"),
            duration=3600,
            intensity_factor=0.7,
            epoc=300,
            training_stress_score=80,
        ))
        record_coverage(self.db, self.yesterday - timedelta(days=20), self.yesterday)
        self.db.add(Sleep(sleep_date=self.today, overall_score=72, sleep_score=72, total_sleep_time=28000))
        self.db.add(HRV(measurement_date=self.today, rmssd=42, measurement_type="during_sleep"))
        self.db.add(BodyBattery(date=self.today, body_battery_charged_start=64, max_body_battery=78))
        self.db.commit()

    def test_open_day_uses_last_confirmed_form(self):
        yesterday = TrainingReadinessService(self.db).calculate_training_readiness(self.yesterday)
        today = TrainingReadinessService(self.db).calculate_training_readiness(self.today)
        self.assertIsNotNone(yesterday["details"].get("form_value"))
        self.assertEqual(today["details"].get("form_value"), yesterday["details"]["form_value"])
        self.assertEqual(today["details"]["form_baseline"].get("carried_from"), self.yesterday.isoformat())
        score = PpapMetricsService(self.db).get_readiness_component(self.today, "readiness.total_score")
        self.assertIsNotNone(score)
        self.assertEqual(
            PpapMetricsService(self.db).get_decision_tsb(self.today),
            PpapMetricsService(self.db).get_tsb(self.yesterday),
        )
        self.assertIsNone(PpapMetricsService(self.db).get_tsb(self.today))

    def test_incomplete_past_day_stays_without_readiness(self):
        past = self.yesterday
        activity = self.db.query(Activity).filter(Activity.activity_id == "201").one()
        activity.intensity_factor = None
        activity.epoc = None
        activity.training_stress_score = None
        self.db.commit()
        self.assertIsNone(PpapMetricsService(self.db).get_readiness_component(past, "readiness.total_score"))

    def test_morning_basis_requires_sleep_score_hrv_and_body_battery(self):
        basis = morning_health_basis(self.db, self.today)
        self.assertTrue(basis["ready"])
        self.assertFalse(basis["needs_sync"])
        sleep = self.db.query(Sleep).filter(Sleep.sleep_date == self.today).one()
        sleep.overall_score = None
        sleep.sleep_score = None
        self.db.commit()
        stale = morning_health_basis(self.db, self.today)
        self.assertFalse(stale["ready"])
        self.assertIn("sleep", stale["missing"])
        self.assertTrue(stale["needs_sync"])
