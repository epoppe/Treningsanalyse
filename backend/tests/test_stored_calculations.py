"""Lagrede beregninger skal gjenbrukes til fingeravtrykket endres."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from sqlalchemy.orm import Session

from app.database.models import Base
from app.database.models.activity import Activity, ActivityType, AnalyticsSnapshot
from app.routers.analytics import get_critical_speed
from app.services.analysis_service import AnalysisService
from app.services.coaching_process_cache import clear_process_cache
from app.services.performance_metrics_service import PerformanceMetricsService
from app.services.ppap_metrics_service import PpapMetricsService
from app.services.training_response_service import TrainingResponseService
from app.storage import DataStorage
from tests.sqlite_test_utils import make_file_engine


class StoredCalculationTests(unittest.TestCase):
    def setUp(self):
        clear_process_cache()
        self.tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(self.tmpdir.name) / "test.db"
        self.engine = make_file_engine(f"sqlite:///{db_path.as_posix()}")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))
        running_type = ActivityType(type_key="running", type_name="Running")
        self.db.add(running_type)
        self.db.commit()
        self.running_type_id = running_type.id

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.tmpdir.cleanup()
        clear_process_cache()

    def _add_run(self, activity_id: str, start: datetime, speed_mps: float, active_seconds: int, heart_rate: int = 145):
        total_seconds = 600 + active_seconds + 2
        self.db.add(
            Activity(
                activity_id=activity_id,
                activity_name=f"Run {activity_id}",
                start_time=start,
                distance=speed_mps * active_seconds,
                duration=total_seconds,
                average_heart_rate=heart_rate,
                average_speed=speed_mps,
                activity_type_id=self.running_type_id,
            )
        )
        self.db.commit()
        records = []
        for second in range(total_seconds + 1):
            speed = 2.0 if second < 600 else speed_mps
            records.append(
                {
                    "activity_id": int(activity_id),
                    "timestamp": start + timedelta(seconds=second),
                    "distance": speed * second,
                    "speed": speed,
                    "heart_rate": heart_rate,
                    "cadence": 170,
                    "altitude": 100.0,
                }
            )
        self.storage.save_activity_details(records)

    def test_calendar_year_reuses_stored_best_efforts(self):
        start = datetime(2025, 6, 1, 8, 0, tzinfo=timezone.utc)
        self._add_run("1101", start, 3.4, 1200)
        self._add_run("1102", datetime(2026, 6, 1, 8, 0, tzinfo=timezone.utc), 3.6, 1200)
        service = PerformanceMetricsService(self.db, self.storage)
        first = service.collect_best_efforts_for_calendar_year(2026)
        self.assertTrue(first)
        self.assertTrue(all(str(effort.get("activity_id")) == "1102" for effort in first))

        with patch.object(service, "extract_activity_best_efforts", side_effect=AssertionError("skal ikke lese FIT")):
            second = service.collect_best_efforts_for_calendar_year(2026)
        self.assertEqual(
            {(e["activity_id"], e["duration_seconds"], e["metric_type"]) for e in first},
            {(e["activity_id"], e["duration_seconds"], e["metric_type"]) for e in second},
        )

    def test_stale_critical_speed_snapshot_is_recalculated(self):
        start = datetime(2026, 3, 1, 8, 0, tzinfo=timezone.utc)
        for idx, duration_s in enumerate([180, 360, 720], start=1):
            self._add_run(str(3000 + idx), start + timedelta(days=idx), 3.2, duration_s)
        service = PerformanceMetricsService(self.db, self.storage)
        service.recalculate_performance_snapshots()
        fresh = service.get_fresh_snapshot_payload("critical_speed")
        self.assertIsNotNone(fresh)
        self.assertEqual(fresh["fingerprint"], service._effort_fingerprint())

        row = self.db.query(AnalyticsSnapshot).filter_by(metric_key="critical_speed").one()
        payload = dict(row.payload)
        payload["fingerprint"] = "stale"
        row.payload = payload
        self.db.commit()
        self.assertIsNone(service.get_fresh_snapshot_payload("critical_speed"))

        result = get_critical_speed(db=self.db, storage=self.storage, include_treadmill=False, recalculate=False)
        self.assertIsNotNone(result.get("critical_speed_mps"))
        restored = PerformanceMetricsService(self.db, self.storage).get_fresh_snapshot_payload("critical_speed")
        self.assertIsNotNone(restored)

    def test_zone_percentages_are_stored_per_day(self):
        day = date(2026, 5, 20)
        self._add_run("4101", datetime(2026, 5, 10, 8, 0, tzinfo=timezone.utc), 3.0, 1800, heart_rate=140)
        ppap = PpapMetricsService(self.db, self.storage)
        first = ppap.get_coaching_zone_pct(day, "coaching.zone1_pct")
        row = self.db.query(AnalyticsSnapshot).filter_by(
            metric_key=f"coaching_zones:{day.isoformat()}:28:0"
        ).one()
        self.assertIn("body", row.payload)

        clear_process_cache()
        again = PpapMetricsService(self.db, self.storage)
        with patch.object(again, "_coaching_service", create=True):
            with patch(
                "app.services.coaching_analysis_service.CoachingAnalysisService.zone_percentages",
                side_effect=AssertionError("skal bruke lagret soneandel"),
            ):
                second = again.get_coaching_zone_pct(day, "coaching.zone1_pct")
        self.assertEqual(first, second)

    def test_rolling_curve_and_asof_critical_speed_are_stored(self):
        day = date(2026, 5, 20)
        start = datetime(2026, 5, 1, 8, 0, tzinfo=timezone.utc)
        for idx, duration_s in enumerate([180, 360, 720, 1200], start=1):
            self._add_run(str(5100 + idx), start + timedelta(days=idx), 3.1 + idx * 0.05, duration_s)
        ppap = PpapMetricsService(self.db, self.storage)
        speed = ppap.get_rolling_duration_curve_value("running.speed_5m_hist", day)
        cs, _w_prime = ppap.get_critical_speed_snapshot(day)
        self.assertIsNotNone(speed)
        self.assertIsNotNone(cs)
        self.assertIsNotNone(
            self.db.query(AnalyticsSnapshot).filter_by(metric_key=f"dc_roll:{day.isoformat()}:365").first()
        )
        self.assertIsNotNone(
            self.db.query(AnalyticsSnapshot).filter_by(metric_key=f"critical_speed_asof:{day.isoformat()}").first()
        )

        clear_process_cache()
        again = PpapMetricsService(self.db, self.storage)
        with patch.object(
            PerformanceMetricsService,
            "build_duration_curve",
            side_effect=AssertionError("skal bruke lagret rullerende kurve"),
        ):
            stored_speed = again.get_rolling_duration_curve_value("running.speed_5m_hist", day)
        with patch.object(
            PerformanceMetricsService,
            "calculate_critical_speed",
            side_effect=AssertionError("skal bruke lagret critical speed"),
        ):
            stored_cs, _ = again.get_critical_speed_snapshot(day)
        self.assertEqual(stored_speed, speed)
        self.assertEqual(stored_cs, cs)

    def test_training_response_is_reused_until_fingerprint_changes(self):
        self._add_run("6101", datetime(2026, 4, 1, 8, 0, tzinfo=timezone.utc), 3.2, 1800)
        service = TrainingResponseService(self.db, self.storage)
        first = service.analyze_responses(end_date=date(2026, 5, 1), lookback_days=60)
        self.assertIn("relationships", first)

        again = TrainingResponseService(self.db, self.storage)
        with patch.object(
            again,
            "_best_lag_relationship",
            side_effect=AssertionError("skal bruke lagret treningsrespons"),
        ):
            second = again.analyze_responses(end_date=date(2026, 5, 1), lookback_days=60)
        self.assertEqual(second["end_date"], first["end_date"])
        self.assertEqual(second["lookback_days"], 60)

        self._add_run("6102", datetime(2026, 4, 20, 8, 0, tzinfo=timezone.utc), 3.3, 1800)
        changed = TrainingResponseService(self.db, self.storage)
        with patch.object(changed, "_best_lag_relationship", wraps=changed._best_lag_relationship) as mocked:
            changed.analyze_responses(end_date=date(2026, 5, 1), lookback_days=60)
        self.assertTrue(mocked.called)

    def test_efficiency_metrics_return_stored_snapshot(self):
        start = datetime(2026, 6, 1, 8, 0, tzinfo=timezone.utc)
        self._add_run("7101", start, 3.0, 2400, heart_rate=150)
        service = AnalysisService(self.storage)
        first = service.calculate_efficiency_metrics(7101, self.db)
        self.assertEqual(first["calculation_method"], "calculated")
        self.assertIsNotNone(
            self.db.query(AnalyticsSnapshot).filter_by(metric_key="activity_efficiency:7101").first()
        )

        with patch.object(
            service,
            "_get_fit_details_for_activity",
            side_effect=AssertionError("skal bruke lagret efficiency"),
        ):
            second = service.calculate_efficiency_metrics(7101, self.db)
        self.assertEqual(second["calculation_method"], "cached")
        self.assertEqual(second["aerobic_decoupling_percent"], first["aerobic_decoupling_percent"])
        self.assertIn("first_half_heart_rate", second)


if __name__ == "__main__":
    unittest.main()
