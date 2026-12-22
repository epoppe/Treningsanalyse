"""Sammenheng mellom hvilepulsavvik foregående dag og løpsfart ved samme puls."""

from __future__ import annotations

import math
import unittest
from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import (
    Activity,
    ActivityType,
    Base,
    RestingHeartRate,
    SteadyRunningSegmentRecord,
    SteadyRunningSegmentState,
)
from app.services.activity_time import local_date_from_utc
from app.services.hrv_speed_response_service import hrv_speed_response
from app.services.resting_hr_speed_response_service import (
    baseline_for_exposure,
    resting_hr_by_date,
    resting_hr_group,
    resting_hr_speed_response,
    resting_hr_value,
)
from app.services.segment_speed_at_hr_service import load_speed_observations
from app.services.sleep_speed_response_service import sleep_speed_response
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from tests.sqlite_test_utils import make_memory_engine


AS_OF = date(2026, 12, 20)


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class RestingHrSpeedResponseTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        self.engine = engine
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.running = ActivityType(type_key="running", type_name="Running")
        self.db.add(self.running)
        self.db.commit()
        self.hash = parameter_hash()

    def add_run(self, activity_id, start, *, local_day=None, duration=3000, temperature=8.0, speed=12.0, hr=150.0):
        day = local_day if local_day is not None else start.date()
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=str(activity_id),
                start_time=start,
                local_start_date=day,
                activity_type=self.running,
                duration=duration,
                distance=10000,
                temperature=temperature,
                weather_source="met_frost",
            )
        )
        self.db.flush()
        self.db.add(
            SteadyRunningSegmentState(
                activity_id=str(activity_id),
                algorithm_version=ALGORITHM_VERSION,
                source_hash="source",
                parameter_hash=self.hash,
                status="CALCULATED",
                segment_count=1,
            )
        )
        self.db.add(
            SteadyRunningSegmentRecord(
                activity_id=str(activity_id),
                segment_index=0,
                start_timestamp="t0",
                end_timestamp="t1",
                start_offset_seconds=0,
                end_offset_seconds=300,
                duration_seconds=300,
                mean_speed_mps=_speed_mps(speed),
                mean_heart_rate=hr,
                mean_grade_pct=0.2,
                heart_rate_coverage_pct=98,
                speed_coverage_pct=99,
                grade_unknown=False,
                mean_temperature=temperature,
                heart_rate_drift_bpm=1.0,
                algorithm_version=ALGORITHM_VERSION,
            )
        )

    def add_rhr(self, day, bpm, *, method="automatic", quality=None):
        self.db.add(
            RestingHeartRate(
                measurement_date=day,
                resting_heart_rate=bpm,
                measurement_method=method,
                measurement_quality=quality,
            )
        )

    def seed_history(self, start, end, bpm=48.0):
        day = start
        while day <= end:
            self.add_rhr(day, bpm)
            day += timedelta(days=1)

    def payload(self):
        return resting_hr_speed_response(self.db, AS_OF, 12, 150)

    def seed_ready_run(self, day, *, bpm=53.0, speed=12.0, prefix="run"):
        self.seed_history(day - timedelta(days=29), day - timedelta(days=2), 48)
        self.add_rhr(day - timedelta(days=1), bpm)
        self.add_run(
            f"{prefix}-{day.isoformat()}",
            datetime.combine(day, datetime.min.time()).replace(hour=8),
            local_day=day,
            speed=speed,
        )

    def test_uses_previous_calendar_day_and_excludes_same_day(self):
        day = date(2026, 6, 10)
        self.seed_ready_run(day, bpm=53.0)
        self.add_rhr(day, 70.0)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 1)
        near = next(item for item in result["resting_hr_groups"] if item["group"] == "ABOVE_BASELINE")
        self.assertEqual(near["activity_count"], 1)

    def test_missing_previous_day_is_not_replaced(self):
        day = date(2026, 6, 11)
        self.seed_history(day - timedelta(days=29), day - timedelta(days=3), 48)
        self.add_rhr(day - timedelta(days=2), 48.0)
        self.add_rhr(day, 60.0)
        self.add_run("missing-prev", datetime(2026, 6, 11, 8, 0), local_day=day)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 0)
        self.assertEqual(result["coverage"]["exclusion_counts"]["MISSING_RESTING_HR"], 1)

    def test_local_date_and_timezone(self):
        start = datetime(2026, 6, 10, 22, 30)
        self.assertEqual(local_date_from_utc(start), date(2026, 6, 11))
        day = date(2026, 6, 11)
        self.seed_history(day - timedelta(days=29), day - timedelta(days=2), 48)
        self.add_rhr(date(2026, 6, 10), 53.0)
        self.add_run("late", start, local_day=None, speed=12.0)
        self.db.commit()
        # local_start_date None: load uses local date from UTC start.
        activity = self.db.query(Activity).filter(Activity.activity_id == "late").one()
        activity.local_start_date = None
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 1)
        self.assertEqual(result["coverage"]["first_observation_date"], "2026-06-11")

        self.db.query(RestingHeartRate).delete()
        self.seed_history(day - timedelta(days=30), day - timedelta(days=3), 48)
        self.add_rhr(date(2026, 6, 9), 53.0)
        self.db.commit()
        wrong = self.payload()
        self.assertEqual(wrong["coverage"]["valid_observation_count"], 0)
        self.assertEqual(wrong["coverage"]["exclusion_counts"]["MISSING_RESTING_HR"], 1)

    def test_invalid_manual_unknown_and_conflicting_values(self):
        self.assertEqual(resting_hr_value(None), (None, "MISSING_RESTING_HR"))
        self.assertEqual(resting_hr_value(math.nan), (None, "INVALID_RESTING_HR"))
        self.assertEqual(resting_hr_value(math.inf), (None, "INVALID_RESTING_HR"))
        self.assertEqual(resting_hr_value(0), (None, "INVALID_RESTING_HR"))
        self.assertEqual(resting_hr_value(-4), (None, "INVALID_RESTING_HR"))
        self.assertEqual(resting_hr_value(20), (None, "INVALID_RESTING_HR"))
        self.assertEqual(resting_hr_value("x"), (None, "INVALID_RESTING_HR"))

        day = date(2026, 7, 2)
        self.add_rhr(day - timedelta(days=1), -4)
        self.add_run("invalid", datetime(2026, 7, 2, 8, 0), local_day=day)
        manual_day = date(2026, 7, 3)
        self.add_rhr(manual_day - timedelta(days=1), 50, method="manual")
        self.add_run("manual", datetime(2026, 7, 3, 8, 0), local_day=manual_day)
        unknown_day = date(2026, 7, 4)
        self.add_rhr(unknown_day - timedelta(days=1), 50, method=None)
        self.add_run("unknown", datetime(2026, 7, 4, 8, 0), local_day=unknown_day)
        poor_day = date(2026, 7, 5)
        self.add_rhr(poor_day - timedelta(days=1), 50, quality="poor")
        self.add_run("poor", datetime(2026, 7, 5, 8, 0), local_day=poor_day)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["exclusion_counts"]["INVALID_RESTING_HR"], 1)
        self.assertEqual(result["coverage"]["exclusion_counts"]["MANUAL_RESTING_HR"], 1)
        self.assertEqual(result["coverage"]["exclusion_counts"]["UNKNOWN_MEASUREMENT_METHOD"], 1)
        self.assertEqual(result["coverage"]["exclusion_counts"]["POOR_RESTING_HR_QUALITY"], 1)
        stored = self.db.query(RestingHeartRate).filter(RestingHeartRate.measurement_date == date(2026, 7, 1)).one()
        self.assertEqual(stored.resting_heart_rate, -4)

        conflict_day = date(2026, 7, 6)
        resolved = resting_hr_by_date(
            [
                {"measurement_date": conflict_day, "resting_heart_rate": 48, "measurement_method": "automatic"},
                {"measurement_date": conflict_day, "resting_heart_rate": 62, "measurement_method": "automatic"},
            ]
        )
        self.assertEqual(resolved[conflict_day]["reason"], "CONFLICTING_RESTING_HR")

    def test_baseline_requires_21_days_and_exact_28_day_window(self):
        exposure = date(2026, 12, 28)
        daily = {}
        for offset in range(1, 21):
            daily[exposure - timedelta(days=offset)] = {"value": 48.0, "reason": None}
        short = baseline_for_exposure(exposure, daily)
        self.assertEqual(short["baseline_valid_days"], 20)
        self.assertFalse(short["sufficient"])
        daily[exposure - timedelta(days=21)] = {"value": 48.0, "reason": None}
        ready = baseline_for_exposure(exposure, daily)
        self.assertEqual(ready["baseline_valid_days"], 21)
        self.assertTrue(ready["sufficient"])
        self.assertEqual(ready["baseline_start"], "2026-11-30")
        self.assertEqual(ready["baseline_end"], "2026-12-27")
        daily[exposure] = {"value": 80.0, "reason": None}
        daily[exposure - timedelta(days=29)] = {"value": 10.0, "reason": None}
        daily[exposure + timedelta(days=1)] = {"value": 90.0, "reason": None}
        again = baseline_for_exposure(exposure, daily)
        self.assertAlmostEqual(again["baseline_median_bpm"], 48.0)
        self.assertEqual(again["baseline_valid_days"], 21)

    def test_rest_days_enter_baseline_and_exposure_day_does_not(self):
        exposure = date(2026, 8, 28)
        daily = {exposure - timedelta(days=offset): {"value": 48.0, "reason": None} for offset in range(1, 29)}
        daily[exposure] = {"value": 53.0, "reason": None}
        baseline = baseline_for_exposure(exposure, daily)
        self.assertEqual(baseline["baseline_valid_days"], 28)
        self.assertAlmostEqual(baseline["baseline_median_bpm"], 48.0)
        self.assertAlmostEqual(53.0 - float(baseline["baseline_median_bpm"]), 5.0)

    def test_example_deviation_and_group_bounds(self):
        self.assertEqual(resting_hr_group(-2.01), "BELOW_BASELINE")
        self.assertEqual(resting_hr_group(-2.0), "NEAR_BASELINE")
        self.assertEqual(resting_hr_group(2.0), "NEAR_BASELINE")
        self.assertEqual(resting_hr_group(2.01), "ABOVE_BASELINE")
        day = date(2026, 6, 15)
        self.seed_ready_run(day, bpm=53.0)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 1)
        above = next(item for item in result["resting_hr_groups"] if item["group"] == "ABOVE_BASELINE")
        self.assertEqual(above["activity_count"], 1)

    def test_first_run_same_local_day(self):
        day = date(2026, 6, 16)
        self.seed_history(day - timedelta(days=29), day - timedelta(days=2), 48)
        self.add_rhr(day - timedelta(days=1), 49.0)
        self.add_run("morning", datetime(2026, 6, 16, 7, 30), local_day=day, speed=11.5)
        self.add_run("afternoon", datetime(2026, 6, 16, 16, 0), local_day=day, speed=12.5)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["matched_resting_hr_count"], 2)
        self.assertEqual(result["coverage"]["valid_observation_count"], 1)
        self.assertEqual(result["coverage"]["eligible_day_count"], 1)
        self.assertEqual(result["coverage"]["exclusion_counts"]["MULTIPLE_ACTIVITIES_SAME_DAY"], 1)

    def seed_series(self, count, *, bpm_for, speed_for, start=date(2026, 6, 1), step=3):
        first = start - timedelta(days=29)
        last = start + timedelta(days=(count - 1) * step)
        self.seed_history(first, last, 48)
        for index in range(count):
            day = start + timedelta(days=index * step)
            exposure = day - timedelta(days=1)
            self.db.query(RestingHeartRate).filter(RestingHeartRate.measurement_date == exposure).delete()
            self.add_rhr(exposure, bpm_for(index))
            self.add_run(
                f"s{index}-{day.isoformat()}",
                datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_day=day,
                speed=speed_for(index),
            )
        self.db.commit()

    def test_twenty_nine_and_thirty_observations(self):
        self.seed_series(29, bpm_for=lambda index: 44 + (index % 6), speed_for=lambda index: 11.0 + index * 0.04)
        short = self.payload()
        self.assertEqual(short["coverage"]["valid_observation_count"], 29)
        self.assertIsNone(short["correlation"]["spearman_rho"])
        self.assertIn("INSUFFICIENT_OBSERVATIONS", short["correlation"]["quality_reasons"])
        day = date(2026, 6, 1) + timedelta(days=29 * 3)
        existing = {
            row.measurement_date
            for row in self.db.query(RestingHeartRate.measurement_date).all()
        }
        cursor = day - timedelta(days=29)
        while cursor <= day - timedelta(days=2):
            if cursor not in existing:
                self.add_rhr(cursor, 48.0)
            cursor += timedelta(days=1)
        exposure = day - timedelta(days=1)
        row = self.db.query(RestingHeartRate).filter(RestingHeartRate.measurement_date == exposure).one_or_none()
        if row is None:
            self.add_rhr(exposure, 44 + (29 % 6))
        else:
            row.resting_heart_rate = 44 + (29 % 6)
        self.add_run("last", datetime.combine(day, datetime.min.time()).replace(hour=8), local_day=day, speed=11.0 + 29 * 0.04)
        self.db.commit()
        full = self.payload()
        self.assertEqual(full["coverage"]["valid_observation_count"], 30)
        self.assertIsNotNone(full["correlation"]["spearman_rho"])

    def test_insufficient_resting_hr_variation(self):
        self.seed_series(30, bpm_for=lambda _index: 48, speed_for=lambda index: 11.0 + index * 0.03)
        result = self.payload()
        self.assertIsNone(result["correlation"]["spearman_rho"])
        self.assertIn("INSUFFICIENT_RESTING_HR_VARIATION", result["correlation"]["quality_reasons"])

    def test_positive_and_negative_correlation(self):
        self.seed_series(30, bpm_for=lambda index: 44 + index * 0.3, speed_for=lambda index: 10.5 + index * 0.05)
        positive = self.payload()
        self.assertGreater(positive["correlation"]["spearman_rho"], 0.9)
        self.db.query(RestingHeartRate).delete()
        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_series(30, bpm_for=lambda index: 44 + index * 0.3, speed_for=lambda index: 13.5 - index * 0.05)
        negative = self.payload()
        self.assertLess(negative["correlation"]["spearman_rho"], -0.9)

    def test_existing_sleep_and_hrv_results_are_unchanged(self):
        day = date(2026, 6, 18)
        self.seed_ready_run(day, bpm=48.0)
        self.db.commit()
        sleep_before = sleep_speed_response(self.db, AS_OF, 12, 150)
        hrv_before = hrv_speed_response(self.db, AS_OF, 12, 150)
        observations = load_speed_observations(self.db, AS_OF, date(2025, 12, 20), date(2026, 12, 19))
        resting_hr_speed_response(self.db, AS_OF, 12, 150)
        sleep_after = sleep_speed_response(self.db, AS_OF, 12, 150)
        hrv_after = hrv_speed_response(self.db, AS_OF, 12, 150)
        for payload in (sleep_before, sleep_after, hrv_before, hrv_after):
            payload.pop("calculation_seconds", None)
            if isinstance(payload.get("cumulative_sleep_response"), dict):
                payload["cumulative_sleep_response"].pop("calculation_seconds", None)
        self.assertEqual(sleep_before, sleep_after)
        self.assertEqual(hrv_before, hrv_after)
        speeds = [row["speed_kmh"] for row in observations["observations"] if row["target_hr_bpm"] == 150.0]
        self.assertTrue(all(abs(speed - 12.0) < 1e-9 for speed in speeds))

    def test_query_count_does_not_grow(self):
        self.seed_series(6, bpm_for=lambda index: 46 + index, speed_for=lambda index: 11.5 + index * 0.1)
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        resting_hr_speed_response(self.db, AS_OF, 12, 150)
        short = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        statements.clear()
        self.seed_series(6, bpm_for=lambda index: 47 + index, speed_for=lambda index: 12.0, start=date(2026, 8, 1))
        statements.clear()
        before_changes = self.db.connection().connection.total_changes
        resting_hr_speed_response(self.db, AS_OF, 12, 150)
        long = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(self.db.connection().connection.total_changes, before_changes)
        self.assertEqual(short, long)
        self.assertLessEqual(short, 8)

    def test_api_defaults(self):
        from app.dependencies import get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)
        response = client.get("/api/analysis/personal/resting-hr-speed-response", params={"as_of_date": AS_OF.isoformat()})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["analysis_period"]["months"], 12)
        self.assertEqual(body["target_hr_bpm"], 150.0)
        self.assertIn("baseline_method", body)
        self.assertIn("resting_hr_groups", body)
        self.assertNotIn("resting_hr_series", body)
        bad = client.get("/api/analysis/personal/resting-hr-speed-response", params={"months": 9})
        self.assertEqual(bad.status_code, 400)


if __name__ == "__main__":
    unittest.main()
