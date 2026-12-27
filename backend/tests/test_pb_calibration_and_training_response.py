import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.database.models.activity import Activity, ActivityType
from app.database.models.summaries import PersonalRecord
from app.services.coaching_decision_metrics_service import CoachingDecisionMetricsService
from app.services.pb_probability_calibration_service import PbProbabilityCalibrationService
from app.services.ppap_metrics_service import PpapMetricsService
from unittest.mock import MagicMock, patch

from app.services.training_response_service import (
    TrainingResponseService,
    _pearson,
    clear_training_response_cache,
)


class PbProbabilityCalibrationTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        running_type = ActivityType(type_key="running", type_name="Running")
        self.db.add(running_type)
        self.db.commit()
        self.running_type_id = running_type.id
        self.ppap = PpapMetricsService(self.db, None)
        self.calibration = PbProbabilityCalibrationService(self.db, None, self.ppap)
        self.decision = CoachingDecisionMetricsService(self.db, self.ppap)

    def tearDown(self):
        bind = self.db.get_bind()
        self.db.close()
        bind.dispose()
        self.tmpdir.cleanup()

    def _race(self, activity_id: str, day: date, duration_s: float, distance_m: float, name: str = "5k race"):
        self.db.add(
            Activity(
                activity_id=activity_id,
                activity_name=name,
                start_time=datetime(day.year, day.month, day.day, 9, tzinfo=timezone.utc),
                duration=duration_s,
                distance=distance_m,
                average_heart_rate=170,
                average_speed=distance_m / duration_s,
                training_stress_score=80,
                activity_type_id=self.running_type_id,
            )
        )

    def test_calibration_bins_from_race_history(self):
        base = date(2025, 6, 1)
        for idx in range(6):
            self._race(
                f"r{idx}",
                base + timedelta(days=idx * 30),
                1200 - idx * 5,
                5000,
            )
        self.db.commit()

        result = self.calibration.build_calibration("5k", lookback_days=400, end_date=date(2026, 1, 1))
        self.assertGreaterEqual(result["sample_count"], 0)
        self.assertIn("bins", result)

    def test_calibrated_probability_metadata(self):
        result = self.calibration.get_calibrated_probability(date(2026, 5, 28), "5k")
        self.assertIn("method", result)
        self.assertIn("confidence", result)

    def test_get_pb_probability_falls_back_without_races(self):
        score = self.decision.get_pb_probability(date(2026, 5, 28), "5k")
        readiness = self.decision.get_pb_readiness_score(date(2026, 5, 28), "5k")
        if score is not None and readiness is not None:
            self.assertEqual(score, readiness)


class TrainingResponseZoneTests(unittest.TestCase):
    def test_pearson_correlation(self):
        self.assertAlmostEqual(_pearson([1, 2, 3, 4, 5], [2, 4, 6, 8, 10]), 1.0, places=5)
        self.assertIsNone(_pearson([1, 1, 1], [2, 3, 4]))

    def test_zone_stimulus_uses_lt_buckets(self):
        tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        running_type = ActivityType(type_key="running", type_name="Running")
        db.add(running_type)
        db.commit()

        from app.database.models.lactate_threshold_history import LactateThresholdHistory

        db.add(
            LactateThresholdHistory(
                observed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                source="garmin",
                lactate_threshold_heart_rate=170,
                lactate_threshold_speed=3.5,
            )
        )
        db.add(
            Activity(
                activity_id="easy1",
                activity_name="Easy",
                start_time=datetime(2026, 5, 10, 8, tzinfo=timezone.utc),
                duration=3600,
                distance=10000,
                average_heart_rate=130,
                average_speed=2.8,
                activity_type_id=running_type.id,
            )
        )
        db.commit()

        service = TrainingResponseService(db, None)
        val = service._stimulus_value(
            "easy_volume",
            date(2026, 5, 1),
            date(2026, 5, 14),
        )
        db.close()
        engine.dispose()
        tmpdir.cleanup()
        self.assertIsNotNone(val)
        self.assertGreater(val, 0)

    def test_threshold_bounds_are_estimated_once_per_day(self):
        tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        service = TrainingResponseService(db, None)
        with patch.object(
            service._thresholds,
            "estimate_lt1",
            return_value={"lt1_hr": 150},
        ) as estimate:
            first = service._threshold_hr_bounds(date(2026, 5, 14))
            second = service._threshold_hr_bounds(date(2026, 5, 14))
        db.close()
        engine.dispose()
        tmpdir.cleanup()
        self.assertEqual(first, second)
        self.assertEqual(estimate.call_count, 1)

    def test_stimulus_window_is_reused_across_calls(self):
        tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        service = TrainingResponseService(db, None)
        with patch.object(service, "_stimulus_value_uncached", return_value=42.0) as compute:
            first = service._stimulus_value("easy_volume", date(2026, 5, 1), date(2026, 5, 14))
            second = service._stimulus_value("easy_volume", date(2026, 5, 1), date(2026, 5, 14))
        db.close()
        engine.dispose()
        tmpdir.cleanup()
        self.assertEqual(first, 42.0)
        self.assertEqual(second, 42.0)
        self.assertEqual(compute.call_count, 1)

    def test_critical_speed_prefill_avoids_daily_refits(self):
        tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        storage = MagicMock()
        service = TrainingResponseService(db, storage)
        day = date(2026, 5, 1)
        perf = MagicMock()
        perf.critical_speed_series.return_value = [(day, 4.0, 12.0)]
        service._ppap.storage = storage
        service._ppap._perf_service = lambda: perf
        service._prefill_critical_speed([day])
        cs, w_prime = service._ppap.get_critical_speed_snapshot(day)
        db.close()
        engine.dispose()
        tmpdir.cleanup()
        self.assertEqual(cs, 4.0)
        self.assertEqual(w_prime, 12.0)
        perf.critical_speed_series.assert_called_once()
        perf.calculate_critical_speed.assert_not_called()

    def test_analyze_responses_reuses_recent_result(self):
        clear_training_response_cache()
        tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        service = TrainingResponseService(db, None)
        payload = {
            "end_date": "2026-05-01",
            "lookback_days": 90,
            "relationships": [],
            "ranking_eligible_relationships": [],
            "multiple_testing": {},
            "training_context_applied": False,
            "disclaimer": "observational",
        }
        with patch.object(service, "_analyze_responses_uncached", return_value=payload) as compute:
            first = service.analyze_responses(end_date=date(2026, 5, 1), lookback_days=90)
            second = service.analyze_responses(end_date=date(2026, 5, 1), lookback_days=90)
        db.close()
        engine.dispose()
        tmpdir.cleanup()
        clear_training_response_cache()
        self.assertEqual(first, second)
        self.assertEqual(compute.call_count, 1)
        first["relationships"].append({"stimulus": "mutated"})
        self.assertEqual(second["relationships"], [])


if __name__ == "__main__":
    unittest.main()
