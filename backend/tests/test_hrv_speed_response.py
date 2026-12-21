"""Sammenheng mellom nattlig HRV-avvik og observert løpsfart ved samme puls."""

from __future__ import annotations

import math
import unittest
from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, HRV, Sleep, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.services.hrv_speed_response_service import (
    baseline_for_night,
    hrv_group,
    hrv_speed_response,
    hrv_value,
    nightly_hrv_by_date,
)
from app.services.segment_speed_at_hr_service import load_speed_observations, segment_speed_at_hr
from app.services.sleep_speed_response_service import sleep_speed_response
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from tests.sqlite_test_utils import make_memory_engine


AS_OF = date(2026, 12, 20)


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class HrvSpeedResponseTests(unittest.TestCase):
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
        day = local_day or start.date()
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

    def add_sleep(self, sleep_date, *, wake, hours=7.0):
        self.db.add(
            Sleep(
                sleep_date=sleep_date,
                bedtime=wake - timedelta(hours=8),
                wake_time=wake,
                total_sleep_time=hours * 3600.0,
            )
        )

    def add_hrv(self, day, rmssd, *, measurement_type="during_sleep", quality=None, measurement_time=None):
        self.db.add(
            HRV(
                measurement_date=day,
                measurement_time=measurement_time or datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc),
                rmssd=rmssd,
                measurement_type=measurement_type,
                measurement_quality=quality,
            )
        )

    def add_night(self, day, *, rmssd=50.0, speed=12.0, prefix="run"):
        wake = datetime.combine(day, datetime.min.time()).replace(hour=6)
        self.add_sleep(day, wake=wake)
        self.add_hrv(day, rmssd)
        self.add_run(f"{prefix}-{day.isoformat()}", datetime.combine(day, datetime.min.time()).replace(hour=8), local_day=day, speed=speed)

    def seed_history(self, start, end, rmssd=50.0):
        day = start
        while day <= end:
            self.add_hrv(day, rmssd)
            day += timedelta(days=1)

    def payload(self):
        return hrv_speed_response(self.db, AS_OF, 12, 150)

    def test_nightly_source_and_synthetic_midnight(self):
        day = date(2026, 6, 10)
        self.seed_history(day - timedelta(days=28), day - timedelta(days=1), 50)
        self.add_night(day, rmssd=55, speed=12.0)
        self.add_hrv(day, 80, measurement_type="activity")
        self.add_hrv(day, 90, measurement_type="morning")
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 1)
        self.assertAlmostEqual(result["hrv_groups"][1]["activity_count"], 1)
        rows = self.db.query(HRV).filter(HRV.measurement_date == day, HRV.measurement_type == "during_sleep").all()
        resolved = nightly_hrv_by_date(rows)
        self.assertTrue(resolved[day]["synthetic_midnight"])
        self.assertEqual(resolved[day]["value"], 55)

    def test_uncertain_date_without_wake_is_excluded(self):
        day = date(2026, 6, 11)
        self.seed_history(day - timedelta(days=28), day, 50)
        self.db.add(Sleep(sleep_date=day, total_sleep_time=7 * 3600))
        self.add_run("date-only", datetime(2026, 6, 11, 8, 0), local_day=day)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 0)
        self.assertEqual(result["coverage"]["exclusion_counts"]["UNCERTAIN_DATE_MATCH"], 1)

    def test_conflicting_and_invalid_hrv(self):
        day = date(2026, 7, 1)
        self.add_sleep(day, wake=datetime(2026, 7, 1, 6, 0))
        self.add_hrv(day, 50)
        self.add_hrv(day, 70)
        self.add_run("conflict", datetime(2026, 7, 1, 8, 0), local_day=day)
        bad = date(2026, 7, 2)
        self.add_sleep(bad, wake=datetime(2026, 7, 2, 6, 0))
        self.add_hrv(bad, -4)
        self.add_run("invalid", datetime(2026, 7, 2, 8, 0), local_day=bad)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["exclusion_counts"]["CONFLICTING_HRV_MEASUREMENTS"], 1)
        self.assertEqual(result["coverage"]["exclusion_counts"]["INVALID_HRV"], 1)
        self.assertEqual(hrv_value(math.nan), (None, "INVALID_HRV"))
        self.assertEqual(hrv_value(math.inf), (None, "INVALID_HRV"))
        self.assertEqual(hrv_value(None), (None, "MISSING_HRV"))
        self.assertEqual(hrv_value(0), (None, "INVALID_HRV"))
        poor = date(2026, 7, 3)
        self.add_sleep(poor, wake=datetime(2026, 7, 3, 6, 0))
        self.add_hrv(poor, 48, quality="poor")
        self.add_run("poor", datetime(2026, 7, 3, 8, 0), local_day=poor)
        unknown = date(2026, 7, 4)
        self.add_sleep(unknown, wake=datetime(2026, 7, 4, 6, 0))
        self.add_hrv(unknown, 48, measurement_type=None)
        self.add_run("unknown", datetime(2026, 7, 4, 8, 0), local_day=unknown)
        self.db.commit()
        extra = self.payload()
        self.assertEqual(extra["coverage"]["exclusion_counts"]["POOR_HRV_QUALITY"], 1)
        self.assertEqual(extra["coverage"]["exclusion_counts"]["UNKNOWN_HRV_SOURCE"], 1)

    def test_baseline_requires_21_nights_and_exact_28_day_window(self):
        night = date(2026, 12, 29)
        nightly = {}
        for offset in range(1, 21):
            day = night - timedelta(days=offset)
            nightly[day] = {"value": 50.0, "reason": None}
        short = baseline_for_night(night, nightly)
        self.assertEqual(short["baseline_valid_nights"], 20)
        self.assertFalse(short["sufficient"])
        nightly[night - timedelta(days=21)] = {"value": 50.0, "reason": None}
        ready = baseline_for_night(night, nightly)
        self.assertEqual(ready["baseline_valid_nights"], 21)
        self.assertTrue(ready["sufficient"])
        self.assertEqual(ready["baseline_start"], "2026-12-01")
        self.assertEqual(ready["baseline_end"], "2026-12-28")
        nightly[night] = {"value": 80.0, "reason": None}
        nightly[night - timedelta(days=29)] = {"value": 10.0, "reason": None}
        nightly[night + timedelta(days=1)] = {"value": 200.0, "reason": None}
        again = baseline_for_night(night, nightly)
        self.assertAlmostEqual(again["baseline_median_ms"], 50.0)
        self.assertEqual(again["baseline_valid_nights"], 21)

    def test_rest_days_enter_baseline_and_current_night_does_not(self):
        night = date(2026, 8, 29)
        nightly = {night - timedelta(days=offset): {"value": 40.0, "reason": None} for offset in range(1, 29)}
        nightly[night] = {"value": 55.0, "reason": None}
        baseline = baseline_for_night(night, nightly)
        self.assertEqual(baseline["baseline_valid_nights"], 28)
        self.assertAlmostEqual(baseline["baseline_median_ms"], 40.0)
        deviation = 100.0 * (55.0 - 50.0) / 50.0
        self.assertAlmostEqual(deviation, 10.0)

    def test_example_deviation_and_group_bounds(self):
        self.assertEqual(hrv_group(-10.01), "BELOW_BASELINE")
        self.assertEqual(hrv_group(-10.0), "NEAR_BASELINE")
        self.assertEqual(hrv_group(10.0), "NEAR_BASELINE")
        self.assertEqual(hrv_group(10.01), "ABOVE_BASELINE")
        day = date(2026, 6, 15)
        nightly = {
            day - timedelta(days=offset): {"value": 50.0, "reason": None}
            for offset in range(1, 29)
        }
        baseline = baseline_for_night(day, nightly)
        deviation = 100.0 * (55.0 - float(baseline["baseline_median_ms"])) / float(baseline["baseline_median_ms"])
        self.assertAlmostEqual(baseline["baseline_median_ms"], 50.0)
        self.assertAlmostEqual(deviation, 10.0)
        self.seed_history(day - timedelta(days=28), day - timedelta(days=1), 50)
        self.add_night(day, rmssd=55, speed=12.0)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 1)
        near = next(item for item in result["hrv_groups"] if item["group"] == "NEAR_BASELINE")
        self.assertEqual(near["activity_count"], 1)

    def test_first_run_after_same_night(self):
        day = date(2026, 6, 16)
        self.seed_history(day - timedelta(days=28), day - timedelta(days=1), 50)
        self.add_sleep(day, wake=datetime(2026, 6, 16, 6, 0))
        self.add_hrv(day, 52)
        self.add_run("morning", datetime(2026, 6, 16, 7, 30), local_day=day, speed=11.5)
        self.add_run("afternoon", datetime(2026, 6, 16, 16, 0), local_day=day, speed=12.5)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["matched_hrv_count"], 2)
        self.assertEqual(result["coverage"]["valid_observation_count"], 1)
        self.assertEqual(result["coverage"]["exclusion_counts"]["MULTIPLE_ACTIVITIES_AFTER_SAME_NIGHT"], 1)

    def seed_series(self, count, *, rmssd_for, speed_for, start=date(2026, 6, 1), step=3):
        first = start - timedelta(days=28)
        last = start + timedelta(days=(count - 1) * step)
        self.seed_history(first, last, 50)
        for index in range(count):
            day = start + timedelta(days=index * step)
            self.db.query(HRV).filter(HRV.measurement_date == day, HRV.measurement_type == "during_sleep").delete()
            self.add_night(day, rmssd=rmssd_for(index), speed=speed_for(index), prefix=f"s{index}")
        self.db.commit()

    def test_twenty_nine_and_thirty_observations(self):
        self.seed_series(29, rmssd_for=lambda index: 40 + (index % 8) * 2, speed_for=lambda index: 11.0 + index * 0.04)
        short = self.payload()
        self.assertEqual(short["coverage"]["valid_observation_count"], 29)
        self.assertIsNone(short["correlation"]["spearman_rho"])
        self.assertIn("INSUFFICIENT_OBSERVATIONS", short["correlation"]["quality_reasons"])
        day = date(2026, 6, 1) + timedelta(days=29 * 3)
        self.seed_history(day - timedelta(days=2), day - timedelta(days=1), 50)
        self.add_night(day, rmssd=40 + (29 % 8) * 2, speed=11.0 + 29 * 0.04, prefix="last")
        self.db.commit()
        full = self.payload()
        self.assertEqual(full["coverage"]["valid_observation_count"], 30)
        self.assertIsNotNone(full["correlation"]["spearman_rho"])

    def test_insufficient_hrv_variation(self):
        self.seed_series(30, rmssd_for=lambda _index: 50, speed_for=lambda index: 11.0 + index * 0.03)
        result = self.payload()
        self.assertIsNone(result["correlation"]["spearman_rho"])
        self.assertIn("INSUFFICIENT_HRV_VARIATION", result["correlation"]["quality_reasons"])

    def test_positive_and_negative_correlation(self):
        self.seed_series(30, rmssd_for=lambda index: 38 + index * 0.8, speed_for=lambda index: 10.5 + index * 0.05)
        positive = self.payload()
        self.assertGreater(positive["correlation"]["spearman_rho"], 0.9)
        self.db.query(HRV).delete()
        self.db.query(Sleep).delete()
        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_series(30, rmssd_for=lambda index: 38 + index * 0.8, speed_for=lambda index: 13.5 - index * 0.05)
        negative = self.payload()
        self.assertLess(negative["correlation"]["spearman_rho"], -0.9)

    def test_existing_sleep_and_speed_results_are_unchanged(self):
        day = date(2026, 6, 18)
        self.seed_history(day - timedelta(days=28), day, 50)
        self.add_night(day, rmssd=50, speed=12.0)
        self.db.commit()
        sleep_before = sleep_speed_response(self.db, AS_OF, 12, 150)
        speed_before = segment_speed_at_hr(self.db, AS_OF, 12)
        observations = load_speed_observations(self.db, AS_OF, date(2025, 12, 20), date(2026, 12, 19))
        hrv_speed_response(self.db, AS_OF, 12, 150)
        sleep_after = sleep_speed_response(self.db, AS_OF, 12, 150)
        speed_after = segment_speed_at_hr(self.db, AS_OF, 12)
        sleep_before.pop("calculation_seconds", None)
        sleep_after.pop("calculation_seconds", None)
        speed_before.pop("calculation_seconds", None)
        speed_after.pop("calculation_seconds", None)
        self.assertEqual(sleep_before, sleep_after)
        self.assertEqual(speed_before, speed_after)
        speeds = [row["speed_kmh"] for row in observations["observations"] if row["target_hr_bpm"] == 150.0]
        self.assertTrue(all(abs(speed - 12.0) < 1e-9 for speed in speeds))

    def test_query_count_does_not_grow(self):
        self.seed_series(6, rmssd_for=lambda index: 48 + index, speed_for=lambda index: 11.5 + index * 0.1)
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        hrv_speed_response(self.db, AS_OF, 12, 150)
        short = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        statements.clear()
        self.seed_series(6, rmssd_for=lambda index: 50 + index, speed_for=lambda index: 12.0, start=date(2026, 8, 1))
        statements.clear()
        before_changes = self.db.connection().connection.total_changes
        hrv_speed_response(self.db, AS_OF, 12, 150)
        long = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(self.db.connection().connection.total_changes, before_changes)
        self.assertEqual(short, long)

    def test_api_defaults(self):
        from app.dependencies import get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)
        response = client.get("/api/analysis/personal/hrv-speed-response", params={"as_of_date": AS_OF.isoformat()})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["analysis_period"]["months"], 12)
        self.assertEqual(body["target_hr_bpm"], 150.0)
        self.assertIn("baseline_method", body)
        self.assertNotIn("hrv_series", body)
        bad = client.get("/api/analysis/personal/hrv-speed-response", params={"months": 9})
        self.assertEqual(bad.status_code, 400)


if __name__ == "__main__":
    unittest.main()
