"""Regression tests for MCP derived metric calculation bugs."""

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.services.mcp_derived_metrics_service import McpDerivedMetricsService


class CardioDriftScoreTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.db = self.Session()
        self.storage = MagicMock()
        self.service = McpDerivedMetricsService(self.db, self.storage)

    def tearDown(self):
        bind = self.db.get_bind()
        self.db.close()
        bind.dispose()
        self.tmpdir.cleanup()

    def test_fallback_drift_does_not_shadow_median_function(self):
        """Tidligere: median=5.0 overskrev statistics.median → TypeError."""
        with patch.object(self.service, "_recent_drift_median", return_value=8.0):
            score = self.service._cardio_drift_score(date(2026, 5, 31))
        self.assertEqual(score, 80.0)  # 100 - 8*2.5


class ActivityDetailRequestCacheTests(unittest.TestCase):
    def test_same_activity_is_read_once_per_request(self):
        from app.services.coaching_request_cache import cached_activity_details, coaching_request_cache

        class _Storage:
            def __init__(self):
                self.calls = 0

            def get_activity_details(self, activity_id):
                self.calls += 1
                return None

        storage = _Storage()
        with coaching_request_cache():
            self.assertIsNone(cached_activity_details(storage, 42))
            self.assertIsNone(cached_activity_details(storage, 42))
            self.assertIsNone(cached_activity_details(storage, 43))
        self.assertEqual(storage.calls, 2)


class PredictedRaceTimeTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.db = self.Session()
        self.storage = MagicMock()
        self.service = McpDerivedMetricsService(self.db, self.storage)

    def tearDown(self):
        bind = self.db.get_bind()
        self.db.close()
        bind.dispose()
        self.tmpdir.cleanup()

    @patch.object(McpDerivedMetricsService, "_critical_speed")
    def test_predicted_5k_uses_critical_speed(self, mock_cs):
        mock_cs.return_value = {"critical_speed_mps": 4.0, "d_prime": 200.0}
        # (5000 - 200) / 4 = 1200 s
        result = self.service._predicted_race_time("predicted_5k_time", date.today())
        self.assertEqual(result, 1200.0)

    def test_running_activities_filter_uses_time_import(self):
        from app.services.performance_metrics_service import PerformanceMetricsService

        svc = PerformanceMetricsService(self.db, self.storage)
        # Skal ikke kaste NameError: name 'time' is not defined
        activities = svc._running_activities(days=30, end_date=date(2026, 5, 31))
        self.assertIsInstance(activities, list)

    def test_build_duration_curve_accepts_end_date(self):
        from app.services.performance_metrics_service import PerformanceMetricsService

        svc = PerformanceMetricsService(self.db, self.storage)
        curve = svc.build_duration_curve(days=90, end_date=date(2026, 5, 31))
        self.assertIn("curves", curve)


class RollingDailySeriesTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.db = self.Session()
        self.service = McpDerivedMetricsService(self.db, MagicMock())
        self.service._ppap = MagicMock()
        self.service._ppap.get_rolling_duration_curve_value.return_value = 4.2

    def tearDown(self):
        bind = self.db.get_bind()
        self.db.close()
        bind.dispose()
        self.tmpdir.cleanup()

    def test_rolling_daily_series_calls_ppap(self):
        points = self.service._rolling_daily_scope_series(
            "running.speed_5m_hist",
            date(2026, 5, 28),
            date(2026, 5, 31),
            4,
        )
        self.assertEqual(len(points), 4)
        self.assertEqual(points[-1]["value"], 15.12)


class RecoveryEfficiencyTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.db = self.Session()
        self.service = McpDerivedMetricsService(self.db, MagicMock())
        self.service._ppap = MagicMock()
        self.service._ppap.get_predicted_recovery_hours.return_value = 36.0

    def tearDown(self):
        bind = self.db.get_bind()
        self.db.close()
        bind.dispose()
        self.tmpdir.cleanup()

    @patch.object(McpDerivedMetricsService, "_recovery_score", return_value=80.0)
    def test_recovery_efficiency_score(self, _mock_recovery):
        score = self.service._recovery_efficiency_score(date(2026, 5, 31))
        self.assertEqual(score, 80.0)


if __name__ == "__main__":
    unittest.main()
