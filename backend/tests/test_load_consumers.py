"""Cross-surface checks with synthetic, deliberately conflicting load sources."""

import unittest
from datetime import date, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database.models import Base, Activity, ActivityType
from app.database.models.activity import GarminPerformanceMetric
from app.services.activity_coverage import record_coverage
from app.services.coaching_analysis_service import CoachingAnalysisService
from app.services.load_variability_service import LoadVariabilityService
from app.services.mcp_derived_metrics_service import McpDerivedMetricsService
from app.services.perceived_load_service import PerceivedLoadService
from app.services.ppap_metrics_service import PpapMetricsService
from app.services.training_readiness_service import TrainingReadinessService
from app.services.training_stress_service import TrainingStressService


class LoadConsumerTests(unittest.TestCase):
    day = date(2026, 6, 1)

    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.activity = Activity(
            activity_id="101", start_time=datetime(2026, 5, 31, 23, 30),
            local_start_date=self.day, activity_name="Indoor run",
            activity_type=ActivityType(type_key="treadmill_running", type_name="Indoor"),
            duration=3600, intensity_factor=0.8, epoc=450, training_stress_score=600,
            garmin_training_load=380,
        )
        self.db.add(self.activity)
        self.db.commit()

    def test_single_session_is_identical_across_clients(self):
        graph = TrainingStressService(self.db).daily_load(self.day, self.day)[0]
        self.assertEqual(graph["tss"], 64.0)
        self.assertEqual(PpapMetricsService(self.db).get_load_metrics(self.day), graph)
        coaching = CoachingAnalysisService(self.db).build_coaching_analysis(days=1, end_date=self.day)
        point = coaching["banister"]["daily"][0]
        self.assertEqual(point["load"], 64.0)
        for key, field in (("fitness", "ctl"), ("fatigue", "atl"), ("performance", "tsb")):
            self.assertEqual(point[key], graph[field])
        readiness = TrainingReadinessService(self.db).calculate_training_readiness(self.day)
        self.assertEqual(readiness["details"]["form_value"], graph["tsb"])
        self.assertEqual(readiness["details"]["activity_data"][0]["training_stress_score"], 64)
        self.assertTrue(readiness["has_trained_on_date"])
        self.assertEqual(PerceivedLoadService(self.db).analyze(self.activity)["tss"], 64)
        self.assertEqual(self.activity.training_stress_score, 600)
        self.assertFalse(self.db.dirty)

    def test_incomplete_is_not_rest_or_a_garmin_fallback(self):
        self.activity.intensity_factor = None
        self.db.add(GarminPerformanceMetric(date=self.day, acwr_percent=175))
        record_coverage(self.db, self.day - timedelta(days=27), self.day)
        self.db.commit()
        ppap = PpapMetricsService(self.db)
        self.assertIsNone(ppap.get_ctl(self.day))
        self.assertIsNone(ppap.get_readiness_component(self.day, "readiness.total_score"))
        self.assertIsNone(McpDerivedMetricsService(self.db)._load_acwr(self.day))
        self.assertIsNone(LoadVariabilityService(self.db).analyze(self.day)["training_strain"])
        self.assertIsNone(PerceivedLoadService(self.db).analyze(self.activity)["tss"])
        self.assertEqual(ppap.get_load_metrics(self.day - timedelta(days=1))["tss"], 0)

    def test_local_acwr_and_foster_require_complete_comparable_windows(self):
        self.db.add(Activity(
            activity_id="102", start_time=datetime(2026, 5, 18, 8), original_tss=192,
        ))
        self.db.add(GarminPerformanceMetric(date=self.day, acwr_percent=175))
        self.db.commit()
        self.assertIsNone(PpapMetricsService(self.db).get_acwr(self.day))
        record_coverage(self.db, self.day - timedelta(days=27), self.day)
        self.db.commit()
        metrics = McpDerivedMetricsService(self.db)
        self.assertEqual(metrics._load_acwr(self.day), 1.0)
        summary = CoachingAnalysisService(self.db).build_coaching_analysis(days=2, end_date=self.day)
        self.assertEqual(summary["banister"]["summary"]["load_ratio_7d_to_28d_week"], 1.0)
        variability = LoadVariabilityService(self.db).analyze(self.day)
        self.assertEqual(metrics._load_monotony_strain(self.day), (0.41, 26.1))
        self.assertEqual(variability["training_monotony"], 0.41)
        self.assertEqual(variability["training_strain"], 26.1)
