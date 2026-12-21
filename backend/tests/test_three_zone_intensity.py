"""Tredelt intensitetsfordeling fra samme pulstidsserie som terskeltiden."""

from __future__ import annotations

import math
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.database.models.activity import Activity, ActivityType
from app.database.models.lactate_threshold_history import LactateThresholdHistory
from app.services.coaching_analysis_service import CoachingAnalysisService
from app.services.three_zone_intensity_service import (
    PERCENT_TOLERANCE,
    calculate_three_zone_distribution,
)
from app.services.classified_session_basis import threshold_history_rows, thresholds_on_local_day
from app.services.threshold_time_service import calculate_threshold_time
from app.storage import DataStorage


LT2 = 170.0
LT1 = 144.0
START = datetime(2026, 5, 20, 8, 0, tzinfo=timezone.utc)


def _series(heart_rates, *, step_seconds=1.0, timestamps=None):
    rows = []
    for index, heart_rate in enumerate(heart_rates):
        stamp = timestamps[index] if timestamps is not None else START + timedelta(seconds=index * step_seconds)
        rows.append({"timestamp": stamp, "heart_rate": heart_rate})
    return pd.DataFrame(rows)


def _constant(heart_rate, seconds, *, step_seconds=1.0):
    count = int(seconds / step_seconds) + 1
    return _series([heart_rate] * count, step_seconds=step_seconds)


class ThreeZoneCalculationTests(unittest.TestCase):
    def test_one_hundred_percent_each_zone(self):
        low = calculate_three_zone_distribution(_constant(140, 10), LT1, LT2, 10)
        moderate = calculate_three_zone_distribution(_constant(160, 10), LT1, LT2, 10)
        high = calculate_three_zone_distribution(_constant(175, 10), LT1, LT2, 10)
        self.assertAlmostEqual(low["low_intensity_pct"], 100.0)
        self.assertAlmostEqual(low["moderate_intensity_seconds"], 0.0)
        self.assertAlmostEqual(moderate["moderate_intensity_pct"], 100.0)
        self.assertAlmostEqual(high["high_intensity_pct"], 100.0)
        self.assertAlmostEqual(high["low_intensity_seconds"], 0.0)

    def test_boundaries_at_and_above_lt1_and_lt2(self):
        at_lt1 = calculate_three_zone_distribution(_constant(LT1, 8), LT1, LT2, 8)
        over_lt1 = calculate_three_zone_distribution(_constant(LT1 + 1, 8), LT1, LT2, 8)
        at_lt2 = calculate_three_zone_distribution(_constant(LT2, 8), LT1, LT2, 8)
        over_lt2 = calculate_three_zone_distribution(_constant(LT2 + 1, 8), LT1, LT2, 8)
        self.assertAlmostEqual(at_lt1["low_intensity_seconds"], 8.0)
        self.assertAlmostEqual(over_lt1["moderate_intensity_seconds"], 8.0)
        self.assertAlmostEqual(at_lt2["moderate_intensity_seconds"], 8.0)
        self.assertAlmostEqual(over_lt2["high_intensity_seconds"], 8.0)

    def test_hand_calculated_three_zone_dataset(self):
        heart_rates = [140] * 10 + [150] * 15 + [180] * 6
        # 10 s lav, 15 s moderat og 5 s høy. Siste måling gir ingen ekstra varighet.
        series = _series(heart_rates)
        result = calculate_three_zone_distribution(series, LT1, LT2, 30)
        self.assertAlmostEqual(result["low_intensity_seconds"], 10.0)
        self.assertAlmostEqual(result["moderate_intensity_seconds"], 15.0)
        self.assertAlmostEqual(result["high_intensity_seconds"], 5.0)
        self.assertAlmostEqual(result["valid_hr_seconds"], 30.0)
        self.assertAlmostEqual(
            result["low_intensity_seconds"] + result["moderate_intensity_seconds"] + result["high_intensity_seconds"],
            result["valid_hr_seconds"],
        )
        self.assertLessEqual(
            abs(result["low_intensity_pct"] + result["moderate_intensity_pct"] + result["high_intensity_pct"] - 100.0),
            PERCENT_TOLERANCE,
        )

    def test_high_zone_matches_above_lt2_and_near_lt2_is_moderate_subset(self):
        series = _series([140, 150, 160, 175, 175])
        zones = calculate_three_zone_distribution(series, LT1, LT2, 4)
        threshold = calculate_threshold_time(series, LT2, 4)
        self.assertAlmostEqual(zones["high_intensity_seconds"], threshold["above_lt2_time_seconds"])
        self.assertLess(LT1, threshold["near_lt2_lower_hr_bpm"])
        self.assertGreaterEqual(zones["moderate_intensity_seconds"] + 1e-9, threshold["near_lt2_time_seconds"])
        self.assertAlmostEqual(threshold["near_lt2_time_seconds"], 1.0)
        self.assertAlmostEqual(threshold["valid_hr_seconds"], 4.0)

    def test_irregular_sampling_gaps_duplicates_and_invalid_hr(self):
        stamps = [START, START + timedelta(seconds=2), START + timedelta(seconds=9), START + timedelta(seconds=10)]
        irregular = calculate_three_zone_distribution(_series([140, 160, 160, 180], timestamps=stamps), LT1, LT2, 10)
        self.assertAlmostEqual(irregular["low_intensity_seconds"], 2.0)
        self.assertAlmostEqual(irregular["data_gap_seconds"], 7.0)
        duplicate = calculate_three_zone_distribution(
            _series([140, 180, 160], timestamps=[START, START, START + timedelta(seconds=4)]),
            LT1,
            LT2,
            4,
        )
        self.assertIn("DUPLICATE_TIMESTAMPS", duplicate["quality_flags"])
        self.assertAlmostEqual(duplicate["high_intensity_seconds"], 4.0)
        missing = calculate_three_zone_distribution(_series([140, None, math.nan, math.inf, 140, 140]), LT1, LT2, 5)
        self.assertGreater(missing["unknown_hr_seconds"], 0.0)
        self.assertAlmostEqual(missing["low_intensity_seconds"], 2.0)

    def test_missing_thresholds_and_invalid_order_and_no_average_fallback(self):
        missing = calculate_three_zone_distribution(_constant(150, 10), None, None, 10)
        self.assertIsNone(missing["low_intensity_seconds"])
        self.assertIn("MISSING_LT2", missing["quality_flags"])
        invalid = calculate_three_zone_distribution(_constant(150, 10), 170, 170, 10)
        self.assertIn("INVALID_THRESHOLD_ORDER", invalid["quality_flags"])
        self.assertIsNone(invalid["valid_hr_seconds"])
        no_series = calculate_three_zone_distribution(None, LT1, LT2, 10)
        self.assertIsNone(no_series["low_intensity_seconds"])
        self.assertNotEqual(no_series["low_intensity_seconds"], 0)

    def test_estimated_lt1_does_not_invalidate_valid_hr(self):
        result = calculate_three_zone_distribution(_constant(150, 20), LT1, LT2, 20)
        self.assertEqual(result["status"], "OK")
        self.assertIn("ESTIMATED_LT1", result["quality_flags"])
        self.assertEqual(result["quality"], "GOOD")
        self.assertTrue(result["threshold_information"]["lt1_is_estimated"])
        self.assertEqual(result["threshold_information"]["lt1_source"], "ESTIMATED_FROM_LT2")


class ThreeZoneApiTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'three-zone.db'}")
        Base.metadata.create_all(engine)
        self.engine = engine
        self.db = sessionmaker(bind=engine)()
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))
        running = ActivityType(type_key="running", type_name="Running")
        self.db.add(running)
        self.db.flush()
        self.running_id = running.id
        self.db.add(
            LactateThresholdHistory(
                observed_at=datetime(2026, 5, 1, 10, tzinfo=timezone.utc),
                source="garmin",
                lactate_threshold_heart_rate=170.4,
                lactate_threshold_speed=3.5,
                is_fallback=False,
            )
        )
        self.db.add(
            LactateThresholdHistory(
                observed_at=datetime(2026, 6, 1, 10, tzinfo=timezone.utc),
                source="garmin",
                lactate_threshold_heart_rate=180,
                lactate_threshold_speed=3.6,
            )
        )
        self._add_run("1001", date(2026, 5, 20))
        self._add_run("1002", date(2026, 4, 1))
        self.db.commit()
        self._store(1001, [140] * 6 + [160] * 5)
        self._store(1002, [150] * 11)
        from app.dependencies import get_data_storage, get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_data_storage] = lambda: self.storage
        self.client = TestClient(app)

    def tearDown(self):
        from app.main import app

        app.dependency_overrides.clear()
        self.db.close()
        self.engine.dispose()
        self.tmpdir.cleanup()

    def _add_run(self, activity_id, day):
        self.db.add(
            Activity(
                activity_id=activity_id,
                activity_name="Run",
                start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_start_date=day,
                duration=10,
                average_heart_rate=150,
                activity_type_id=self.running_id,
            )
        )

    def _store(self, activity_id, heart_rates):
        start = datetime(2026, 5, 20, 8, tzinfo=timezone.utc)
        rows = []
        for index, heart_rate in enumerate(heart_rates):
            rows.append(
                {
                    "activity_id": activity_id,
                    "timestamp": start + timedelta(seconds=index),
                    "heart_rate": heart_rate,
                    "speed": 3.0,
                    "distance": 3.0 * index,
                }
            )
        self.storage.save_activity_details(rows)

    def test_historical_lookup_rounding_future_lt2_and_single_detail_read(self):
        lt1, lt2 = thresholds_on_local_day(threshold_history_rows(self.db), date(2026, 5, 20))
        self.assertEqual(lt2, 170.0)
        self.assertEqual(lt1, round(170.4 * 0.85, 0))
        with patch.object(self.storage, "get_activity_details", wraps=self.storage.get_activity_details) as details:
            response = self.client.get("/api/activities/1001/threshold-time")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(details.call_count, 1)
        payload = response.json()
        self.assertIn("near_lt2_time_seconds", payload)
        zones = payload["intensity_distribution"]
        self.assertEqual(zones["threshold_information"]["lt2_hr_bpm"], 170.0)
        self.assertEqual(zones["threshold_information"]["lt1_hr_bpm"], lt1)
        self.assertEqual(zones["threshold_information"]["lt2_source"], "garmin")
        self.assertTrue(zones["threshold_information"]["lt1_is_estimated"])
        self.assertAlmostEqual(zones["high_intensity_seconds"], payload["above_lt2_time_seconds"])
        missing = self.client.get("/api/activities/1002/threshold-time").json()
        self.assertIsNone(missing["intensity_distribution"]["low_intensity_seconds"])
        self.assertIn("MISSING_LT2", missing["intensity_distribution"]["quality_flags"])

    def test_no_extra_threshold_query_and_coaching_unchanged(self):
        statements = []

        def _count(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", _count)
        self.client.get("/api/activities/1001/threshold-time")
        event.remove(self.engine, "before_cursor_execute", _count)
        history_queries = [item for item in statements if "lactate_threshold_history" in item.lower()]
        self.assertEqual(len(history_queries), 1)
        before = CoachingAnalysisService._intensity_bucket(CoachingAnalysisService.__new__(CoachingAnalysisService), 150, 144, 170)
        self.assertEqual(before, "threshold")
        after = CoachingAnalysisService._intensity_bucket(CoachingAnalysisService.__new__(CoachingAnalysisService), 144, 144, 170)
        self.assertEqual(after, "low")
