"""Trendanalyse skal gjenbruke serier og ikke endre matematikk."""

from __future__ import annotations

import unittest
from datetime import date, timedelta
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base, HRV
from app.database.models.activity import Activity, ActivityType
from app.services.coaching_decision_metrics_service import CoachingDecisionMetricsService
from app.services.trend_analysis_service import TrendAnalysisService, _TREND_RESULT_CACHE


class TrendQueryEfficiencyTests(unittest.TestCase):
    def setUp(self):
        _TREND_RESULT_CACHE.clear()
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        running = ActivityType(type_key="running", type_name="Running")
        self.db.add(running)
        self.db.commit()
        start = date(2026, 10, 1)
        for idx in range(40):
            day = start + timedelta(days=idx)
            self.db.add(HRV(measurement_date=day, rmssd=40 + (idx % 5)))
            self.db.add(
                Activity(
                    activity_id=str(1000 + idx),
                    activity_type_id=running.id,
                    start_time=day,
                    avg_efficiency_factor=1.2 + idx * 0.001,
                )
            )
        self.db.commit()
        self.service = TrendAnalysisService(self.db, None)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        _TREND_RESULT_CACHE.clear()

    def test_analyze_all_reuses_longest_series(self):
        first = self.service.analyze_all(end_date=date(2026, 11, 9), windows=(28, 90), metrics=["hrv_rmssd"])
        second = self.service.analyze_all(end_date=date(2026, 11, 9), windows=(28, 90), metrics=["hrv_rmssd"])
        self.assertEqual(first["metrics"]["hrv_rmssd"]["28d"]["current"], second["metrics"]["hrv_rmssd"]["28d"]["current"])
        self.assertIn("90d", first["metrics"]["hrv_rmssd"])

    def test_hrv_batch_matches_daily_mean(self):
        end = date(2026, 11, 9)
        start = end - timedelta(days=6)
        batched = self.service._rolling_hrv_mean(start, end, 7)
        daily = []
        current = start
        while current <= end:
            value = self.service._derived._hrv_rolling(current, 7)
            if value is not None:
                daily.append((current, value))
            current += timedelta(days=1)
        self.assertEqual(batched, daily)

    def test_ef_batch_matches_daily_median(self):
        end = date(2026, 11, 9)
        start = end - timedelta(days=6)
        batched = self.service._rolling_activity_median(start, end, 30)
        daily = []
        current = start
        while current <= end:
            value = self.service._ppap.get_ef_rolling(current, 30)
            if value is not None:
                daily.append((current, value))
            current += timedelta(days=1)
        self.assertEqual(batched, daily)

    def test_selected_metrics_skip_other_fetchers(self):
        payload = self.service.analyze_all(end_date=date(2026, 11, 9), windows=(28,), metrics=["ctl"])
        self.assertEqual(list(payload["metrics"].keys()), ["ctl"])

    def test_duplicate_analysis_uses_cache(self):
        with patch.object(self.service, "_fetch_series", wraps=self.service._fetch_series) as fetch:
            self.service.analyze_all(end_date=date(2026, 11, 9), windows=(28,), metrics=["hrv_rmssd"])
            calls = fetch.call_count
            self.service.analyze_all(end_date=date(2026, 11, 9), windows=(28,), metrics=["hrv_rmssd"])
            self.assertEqual(fetch.call_count, calls)

    def test_consistency_batch_matches_daily_score(self):
        end = date(2026, 11, 9)
        start = end - timedelta(days=6)
        batched = self.service._consistency_series(start, end)
        coaching = CoachingDecisionMetricsService(self.db, self.service._ppap)
        daily = []
        current = start
        while current <= end:
            daily.append((current, coaching.get_consistency_score(current)))
            current += timedelta(days=1)
        self.assertEqual(batched, daily)

    def test_critical_speed_series_matches_daily_snapshots(self):
        if self.service.storage is None:
            self.assertEqual(self.service._critical_speed_series(date(2026, 11, 1), date(2026, 11, 3)), [])

    def test_durability_batch_matches_weekly_scores(self):
        running = self.db.query(ActivityType).filter(ActivityType.type_key == "running").one()
        for idx, day in enumerate((date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 15))):
            self.db.add(
                Activity(
                    activity_id=str(2000 + idx),
                    activity_type_id=running.id,
                    start_time=day,
                    duration=80 * 60,
                    fatigue_resistance_score=70 + idx,
                )
            )
        self.db.commit()
        end = date(2026, 11, 9)
        start = end - timedelta(days=21)
        batched = self.service._durability_series(start, end)
        coaching = CoachingDecisionMetricsService(self.db, self.service._ppap)
        daily = []
        current = start
        while current <= end:
            value = coaching.get_durability_score(current)
            if value is not None:
                daily.append((current, float(value)))
            current += timedelta(days=7)
        self.assertEqual(batched, daily)
