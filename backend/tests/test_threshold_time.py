"""Registrert tid nær historisk LT2 for individuelle løpeaktiviteter."""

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
from app.services.interval_intensity import (
    THRESHOLD_LIKE_MAX_LT2_PCT,
    THRESHOLD_LIKE_MIN_LT2_PCT,
    assess_interval_intensity,
)
from app.services.threshold_time_service import (
    HR_COVERAGE_GOOD_PCT,
    HR_COVERAGE_MODERATE_PCT,
    calculate_threshold_time,
    display_hr_bounds,
    near_lt2_bounds,
)
from app.storage import DataStorage


LT2 = 170.0
START = datetime(2026, 5, 20, 8, 0, tzinfo=timezone.utc)


def _series(heart_rates, *, step_seconds=1.0, start=START, timestamps=None):
    rows = []
    for index, heart_rate in enumerate(heart_rates):
        stamp = timestamps[index] if timestamps is not None else start + timedelta(seconds=index * step_seconds)
        rows.append({"timestamp": stamp, "heart_rate": heart_rate})
    return pd.DataFrame(rows)


def _constant(heart_rate, seconds, *, step_seconds=1.0):
    count = int(seconds / step_seconds) + 1
    return _series([heart_rate] * count, step_seconds=step_seconds)


class ThresholdTimeCalculationTests(unittest.TestCase):
    def test_constants_match_interval_intensity(self):
        self.assertEqual(THRESHOLD_LIKE_MIN_LT2_PCT, 92.0)
        self.assertEqual(THRESHOLD_LIKE_MAX_LT2_PCT, 100.0)
        lower, upper = near_lt2_bounds(170.0)
        self.assertAlmostEqual(lower, 156.4)
        self.assertEqual(upper, 170.0)
        self.assertEqual(display_hr_bounds(lower, upper), (157, 170))

    def test_constant_below_near_and_above(self):
        below = calculate_threshold_time(_constant(150, 10), LT2, 10)
        near = calculate_threshold_time(_constant(160, 10), LT2, 10)
        above = calculate_threshold_time(_constant(175, 10), LT2, 10)
        self.assertEqual(below["status"], "OK")
        self.assertAlmostEqual(below["below_near_lt2_seconds"], 10.0)
        self.assertAlmostEqual(below["near_lt2_time_seconds"], 0.0)
        self.assertAlmostEqual(near["near_lt2_time_seconds"], 10.0)
        self.assertAlmostEqual(above["above_lt2_time_seconds"], 10.0)
        self.assertAlmostEqual(above["near_lt2_time_seconds"], 0.0)

    def test_exact_lower_bound_lt2_and_one_beat_above(self):
        lower, _upper = near_lt2_bounds(100.0)
        exact_lower = calculate_threshold_time(_constant(lower, 8), 100.0, 8)
        exact_lt2 = calculate_threshold_time(_constant(100.0, 8), 100.0, 8)
        over = calculate_threshold_time(_constant(101.0, 8), 100.0, 8)
        just_below = calculate_threshold_time(_constant(91.9, 8), 100.0, 8)
        self.assertAlmostEqual(exact_lower["near_lt2_time_seconds"], 8.0)
        self.assertAlmostEqual(exact_lt2["near_lt2_time_seconds"], 8.0)
        self.assertAlmostEqual(over["above_lt2_time_seconds"], 8.0)
        self.assertAlmostEqual(over["near_lt2_time_seconds"], 0.0)
        self.assertAlmostEqual(just_below["below_near_lt2_seconds"], 8.0)

    def test_hand_calculated_mixed_categories(self):
        # 10 intervaller à 1 s. Siste måling gir ingen varighet.
        heart_rates = [150, 150, 156, 157, 160, 170, 170, 171, 180, 150, 190]
        result = calculate_threshold_time(_series(heart_rates), LT2, 10)
        self.assertEqual(result["status"], "OK")
        self.assertAlmostEqual(result["below_near_lt2_seconds"], 4.0)
        self.assertAlmostEqual(result["near_lt2_time_seconds"], 4.0)
        self.assertAlmostEqual(result["above_lt2_time_seconds"], 2.0)
        self.assertAlmostEqual(result["valid_hr_seconds"], 10.0)
        total = (
            result["below_near_lt2_seconds"]
            + result["near_lt2_time_seconds"]
            + result["above_lt2_time_seconds"]
        )
        self.assertAlmostEqual(total, result["valid_hr_seconds"], places=6)
        self.assertAlmostEqual(result["elapsed_time_seconds"], 10.0)

    def test_last_sample_adds_no_duration(self):
        result = calculate_threshold_time(_series([160, 160, 160]), LT2, 2)
        self.assertAlmostEqual(result["near_lt2_time_seconds"], 2.0)
        self.assertAlmostEqual(result["valid_hr_seconds"], 2.0)
        self.assertAlmostEqual(result["elapsed_time_seconds"], 2.0)

    def test_valid_zero_near_lt2_is_not_missing(self):
        result = calculate_threshold_time(_constant(140, 12), LT2, 12)
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["near_lt2_time_seconds"], 0.0)
        self.assertGreater(result["valid_hr_seconds"], 0)

    def test_missing_lt2_and_invalid_lt2(self):
        missing = calculate_threshold_time(_constant(160, 5), None, 5)
        invalid = calculate_threshold_time(_constant(160, 5), 0, 5)
        nan_lt2 = calculate_threshold_time(_constant(160, 5), math.nan, 5)
        for result, flag in (
            (missing, "MISSING_HISTORICAL_LT2"),
            (invalid, "INVALID_LT2"),
            (nan_lt2, "INVALID_LT2"),
        ):
            self.assertEqual(result["status"], "INSUFFICIENT_DATA")
            self.assertIsNone(result["near_lt2_time_seconds"])
            self.assertIn(flag, result["quality_flags"])
            self.assertEqual(result["quality"], "MISSING")

    def test_missing_series_and_missing_hr_column(self):
        missing = calculate_threshold_time(None, LT2, 30)
        empty = calculate_threshold_time(pd.DataFrame(), LT2, 30)
        no_hr = calculate_threshold_time(
            pd.DataFrame({"timestamp": [START, START + timedelta(seconds=1)]}),
            LT2,
            1,
        )
        self.assertIsNone(missing["near_lt2_time_seconds"])
        self.assertIn("MISSING_HR_TIMESERIES", missing["quality_flags"])
        self.assertIsNone(empty["near_lt2_time_seconds"])
        self.assertEqual(no_hr["status"], "INSUFFICIENT_DATA")
        self.assertIsNone(no_hr["near_lt2_time_seconds"])

    def test_average_hr_is_not_a_fallback(self):
        result = calculate_threshold_time(None, LT2, 3600)
        self.assertIsNone(result["near_lt2_time_seconds"])
        self.assertNotEqual(result["near_lt2_time_seconds"], 3600)

    def test_invalid_heart_rate_values_stay_in_timeline(self):
        stamps = [START + timedelta(seconds=index) for index in range(6)]
        series = _series([160, math.nan, math.inf, 0, -5, 160], timestamps=stamps)
        result = calculate_threshold_time(series, LT2, 5)
        self.assertIn("INVALID_HR_VALUES", result["quality_flags"])
        self.assertAlmostEqual(result["near_lt2_time_seconds"], 1.0)
        self.assertAlmostEqual(result["unknown_hr_seconds"], 4.0)
        self.assertAlmostEqual(result["valid_hr_seconds"], 1.0)
        self.assertAlmostEqual(result["data_gap_seconds"], 0.0)

    def test_implausible_heart_rate_is_unknown(self):
        result = calculate_threshold_time(_series([160, 20, 240, 160, 160]), LT2, 4)
        self.assertIn("INVALID_HR_VALUES", result["quality_flags"])
        self.assertAlmostEqual(result["unknown_hr_seconds"], 2.0)
        self.assertAlmostEqual(result["near_lt2_time_seconds"], 2.0)

    def test_irregular_sampling_uses_actual_deltas(self):
        stamps = [
            START,
            START + timedelta(seconds=1),
            START + timedelta(seconds=3),
            START + timedelta(seconds=4),
        ]
        result = calculate_threshold_time(_series([150, 160, 175, 160], timestamps=stamps), LT2, 4)
        self.assertAlmostEqual(result["below_near_lt2_seconds"], 1.0)
        self.assertAlmostEqual(result["near_lt2_time_seconds"], 2.0)
        self.assertAlmostEqual(result["above_lt2_time_seconds"], 1.0)
        self.assertAlmostEqual(result["valid_hr_seconds"], 4.0)

    def test_duplicate_and_unordered_timestamps(self):
        stamps = [
            START + timedelta(seconds=2),
            START,
            START + timedelta(seconds=1),
            START + timedelta(seconds=1),
            START + timedelta(seconds=3),
        ]
        result = calculate_threshold_time(
            _series([175, 150, 160, 160, 160], timestamps=stamps),
            LT2,
            3,
        )
        self.assertIn("DUPLICATE_TIMESTAMPS", result["quality_flags"])
        self.assertIn("UNORDERED_TIMESERIES", result["quality_flags"])
        self.assertAlmostEqual(result["below_near_lt2_seconds"], 1.0)
        self.assertAlmostEqual(result["near_lt2_time_seconds"], 1.0)
        self.assertAlmostEqual(result["above_lt2_time_seconds"], 1.0)
        self.assertAlmostEqual(result["valid_hr_seconds"], 3.0)

    def test_long_gap_is_not_assigned_and_does_not_bridge_missing_hr(self):
        stamps = [
            START,
            START + timedelta(seconds=1),
            START + timedelta(seconds=20),
            START + timedelta(seconds=21),
        ]
        result = calculate_threshold_time(_series([160, None, 160, 160], timestamps=stamps), LT2, 21)
        self.assertAlmostEqual(result["near_lt2_time_seconds"], 2.0)
        self.assertAlmostEqual(result["unknown_hr_seconds"], 0.0)
        self.assertAlmostEqual(result["data_gap_seconds"], 19.0)
        self.assertIn("SIGNIFICANT_DATA_GAPS", result["quality_flags"])
        self.assertLess(result["hr_coverage_pct"], HR_COVERAGE_MODERATE_PCT)

    def test_autopause_like_gap_is_flagged_without_assuming_pause(self):
        stamps = [START + timedelta(seconds=index) for index in range(5)]
        stamps += [START + timedelta(seconds=40 + index) for index in range(5)]
        series = _series([160] * 10, timestamps=stamps)
        result = calculate_threshold_time(series, LT2, 8, elapsed_duration_seconds=44)
        self.assertIn("POSSIBLE_AUTOPAUSE", result["quality_flags"])
        self.assertIn("DURATION_MISMATCH", result["quality_flags"])
        self.assertGreater(result["data_gap_seconds"], 0)
        self.assertEqual(result["quality"], "UNCERTAIN")
        self.assertAlmostEqual(result["near_lt2_time_seconds"], 8.0)

    def test_missing_activity_duration_uses_timeseries_span(self):
        result = calculate_threshold_time(_constant(160, 10), LT2, None)
        self.assertEqual(result["coverage_basis"], "TIMESERIES_SPAN")
        self.assertIn("UNKNOWN_ACTIVE_DURATION", result["quality_flags"])
        self.assertEqual(result["quality"], "UNCERTAIN")
        self.assertAlmostEqual(result["hr_coverage_pct"], 100.0)
        self.assertAlmostEqual(result["near_lt2_time_seconds"], 10.0)

    def test_exact_coverage_boundaries(self):
        # 100 intervaller à 1 s. 95 gyldige gir nøyaktig 95 % når varigheten er 100 s.
        good_hr = [160] * 95 + [None] * 5 + [160]
        good = calculate_threshold_time(_series(good_hr), LT2, 100)
        self.assertAlmostEqual(good["hr_coverage_pct"], HR_COVERAGE_GOOD_PCT)
        self.assertEqual(good["quality"], "GOOD")

        moderate_hr = [160] * 80 + [None] * 20 + [160]
        moderate = calculate_threshold_time(_series(moderate_hr), LT2, 100)
        self.assertAlmostEqual(moderate["hr_coverage_pct"], HR_COVERAGE_MODERATE_PCT)
        self.assertEqual(moderate["quality"], "MODERATE")

        low_hr = [160] * 79 + [None] * 21 + [160]
        low = calculate_threshold_time(_series(low_hr), LT2, 100)
        self.assertLess(low["hr_coverage_pct"], HR_COVERAGE_MODERATE_PCT)
        self.assertEqual(low["quality"], "LOW")
        self.assertIn("INSUFFICIENT_HR_COVERAGE", low["quality_flags"])

    def test_does_not_drop_invalid_rows_before_measuring_gaps(self):
        stamps = [
            START,
            START + timedelta(seconds=1),
            START + timedelta(seconds=2),
            START + timedelta(seconds=3),
        ]
        result = calculate_threshold_time(_series([160, None, 160, 160], timestamps=stamps), LT2, 3)
        self.assertAlmostEqual(result["unknown_hr_seconds"], 1.0)
        self.assertAlmostEqual(result["near_lt2_time_seconds"], 2.0)
        self.assertAlmostEqual(result["data_gap_seconds"], 0.0)


class ThresholdTimeApiTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'threshold-time.db'}")
        Base.metadata.create_all(engine)
        self.engine = engine
        self.db = sessionmaker(bind=engine)()
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))
        running = ActivityType(type_key="running", type_name="Running")
        cycling = ActivityType(type_key="cycling", type_name="Cycling")
        self.db.add_all([running, cycling])
        self.db.flush()
        self.running_id = running.id
        self.cycling_id = cycling.id
        self.db.add(
            LactateThresholdHistory(
                observed_at=datetime(2026, 5, 1, 10, tzinfo=timezone.utc),
                source="garmin",
                lactate_threshold_heart_rate=170,
                lactate_threshold_speed=3.5,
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
        self._add_run("1001", start=datetime(2026, 5, 20, 22, 30, tzinfo=timezone.utc), duration=10)
        self._add_run("1002", start=datetime(2026, 4, 1, 8, tzinfo=timezone.utc), duration=10)
        self.db.add(
            Activity(
                activity_id="2001",
                activity_name="Ride",
                start_time=datetime(2026, 5, 20, 8, tzinfo=timezone.utc),
                local_start_date=date(2026, 5, 20),
                duration=10,
                activity_type_id=self.cycling_id,
            )
        )
        self.db.commit()
        self._store_series(1001, [160] * 11)
        self._store_series(1002, [160] * 11)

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

    def _add_run(self, activity_id, *, start, duration, average_hr=162):
        local_day = start.astimezone(timezone.utc).date()
        if start.hour >= 22:
            local_day = date(2026, 5, 21)
        self.db.add(
            Activity(
                activity_id=activity_id,
                activity_name="Run",
                start_time=start,
                local_start_date=local_day,
                duration=duration,
                average_heart_rate=average_hr,
                activity_type_id=self.running_id,
            )
        )

    def _store_series(self, activity_id, heart_rates):
        rows = []
        for index, heart_rate in enumerate(heart_rates):
            rows.append(
                {
                    "activity_id": activity_id,
                    "timestamp": datetime(2026, 5, 20, 8, tzinfo=timezone.utc) + timedelta(seconds=index),
                    "heart_rate": heart_rate,
                    "speed": 3.0,
                }
            )
        self.storage.save_activity_details(rows, replace_activity_ids=[activity_id])

    def test_uses_historical_lt2_on_local_activity_date_and_ignores_future(self):
        response = self.client.get("/api/activities/1001/threshold-time")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["lt2_hr_bpm"], 170)
        self.assertEqual(payload["lt2_observed_date"], "2026-05-01")
        self.assertEqual(payload["threshold_source"], "garmin")
        self.assertEqual(payload["activity_local_date"], "2026-05-21")
        self.assertEqual(payload["lt2_age_days"], 20)
        self.assertEqual(payload["display_lower_hr_bpm"], 157)
        self.assertEqual(payload["display_upper_hr_bpm"], 170)
        self.assertAlmostEqual(payload["near_lt2_time_seconds"], 10.0)
        self.assertEqual(payload["status"], "OK")

    def test_missing_historical_lt2_does_not_use_later_value(self):
        response = self.client.get("/api/activities/1002/threshold-time")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "INSUFFICIENT_DATA")
        self.assertIsNone(payload["near_lt2_time_seconds"])
        self.assertIsNone(payload["lt2_hr_bpm"])
        self.assertIn("MISSING_HISTORICAL_LT2", payload["quality_flags"])

    def test_missing_timeseries_does_not_use_average_hr(self):
        self._add_run("1003", start=datetime(2026, 5, 20, 8, tzinfo=timezone.utc), duration=3600, average_hr=165)
        self.db.commit()
        response = self.client.get("/api/activities/1003/threshold-time")
        payload = response.json()
        self.assertEqual(payload["status"], "INSUFFICIENT_DATA")
        self.assertIsNone(payload["near_lt2_time_seconds"])
        self.assertIn("MISSING_HR_TIMESERIES", payload["quality_flags"])
        self.assertEqual(payload["lt2_hr_bpm"], 170)

    def test_non_run_and_missing_activity(self):
        self.assertEqual(self.client.get("/api/activities/2001/threshold-time").status_code, 422)
        self.assertEqual(self.client.get("/api/activities/9999/threshold-time").status_code, 404)

    def test_endpoint_does_not_call_garmin_or_scan_history(self):
        with patch("app.services.garmin_client.GarminClient.get_activity_details") as garmin:
            statements = []

            def _count(conn, cursor, statement, parameters, context, executemany):
                statements.append(statement)

            event.listen(self.engine, "before_cursor_execute", _count)
            try:
                response = self.client.get("/api/activities/1001/threshold-time")
            finally:
                event.remove(self.engine, "before_cursor_execute", _count)
        self.assertEqual(response.status_code, 200)
        garmin.assert_not_called()
        activity_selects = [item for item in statements if "FROM activities" in item]
        self.assertLessEqual(len(activity_selects), 2)

    def test_classification_and_coaching_buckets_unchanged(self):
        before = self.client.get("/api/activities/1001/classification")
        self.assertEqual(before.status_code, 200)
        threshold = self.client.get("/api/activities/1001/threshold-time")
        self.assertEqual(threshold.status_code, 200)
        after = self.client.get("/api/activities/1001/classification")
        self.assertEqual(before.json()["automatic_session_type"], after.json()["automatic_session_type"])
        self.assertEqual(before.json()["classifier_version"], after.json()["classifier_version"])

        activity = self.db.query(Activity).filter(Activity.activity_id == "1001").one()
        service = CoachingAnalysisService(self.db, self.storage)
        buckets, method = service.get_activity_intensity_buckets(activity, 144.0, 170.0)
        self.assertEqual(method, "detailed_hr")
        # Eksisterende coaching bruker LT1–LT2 og legger til varighet etter siste måling.
        self.assertGreater(buckets["threshold"], 0)
        self.assertEqual(buckets["high"], 0)

        intensity = assess_interval_intensity(
            {
                "interval_structure_quality": "UNKNOWN",
                "work_bouts": [],
            },
            144.0,
            170.0,
        )
        self.assertEqual(intensity["interval_intensity_class"], "UNKNOWN")
        self.assertEqual(THRESHOLD_LIKE_MIN_LT2_PCT, 92.0)
        self.assertEqual(THRESHOLD_LIKE_MAX_LT2_PCT, 100.0)


if __name__ == "__main__":
    unittest.main()
