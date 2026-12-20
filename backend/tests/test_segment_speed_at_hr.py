"""Historisk fart ved standardiserte pulsnivåer fra lagrede stabile løpssegmenter."""

from __future__ import annotations

import unittest
from datetime import date, datetime

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.services.comparable_session_service import format_pace_min_per_km, pace_seconds_per_km
from app.services.segment_speed_at_hr_service import (
    HR_TOLERANCE_BPM,
    pace_seconds_from_kmh,
    segment_speed_at_hr,
)
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from tests.sqlite_test_utils import make_memory_engine


DAY = date(2026, 6, 20)


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class SegmentSpeedAtHrTests(unittest.TestCase):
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

    def add_run(self, key, day, *, temperature=8):
        self.db.add(
            Activity(
                activity_id=str(key),
                activity_name=str(key),
                start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_start_date=day,
                activity_type=self.running,
                duration=3000,
                distance=10000,
                temperature=temperature,
                weather_source="met_frost",
            )
        )
        self.db.flush()

    def add_state(self, activity_id, *, status="CALCULATED", version=ALGORITHM_VERSION, digest=None):
        self.db.add(
            SteadyRunningSegmentState(
                activity_id=str(activity_id),
                algorithm_version=version,
                source_hash="source",
                parameter_hash=self.hash if digest is None else digest,
                status=status,
                segment_count=1,
            )
        )
        self.db.flush()

    def add_segment(self, activity_id, index, **kwargs):
        self.db.add(
            SteadyRunningSegmentRecord(
                activity_id=str(activity_id),
                segment_index=index,
                start_timestamp="t0",
                end_timestamp="t1",
                start_offset_seconds=kwargs.get("start_offset_seconds", 0),
                end_offset_seconds=kwargs.get("end_offset_seconds", 300),
                duration_seconds=kwargs.get("duration_seconds", 300),
                mean_speed_mps=kwargs.get("mean_speed_mps", _speed_mps(12.0)),
                mean_heart_rate=kwargs.get("mean_heart_rate", 150),
                mean_grade_pct=kwargs.get("mean_grade_pct", 0.2),
                heart_rate_coverage_pct=kwargs.get("heart_rate_coverage_pct", 98),
                speed_coverage_pct=kwargs.get("speed_coverage_pct", 99),
                grade_unknown=kwargs.get("grade_unknown", False),
                mean_temperature=kwargs.get("mean_temperature", 8),
                heart_rate_drift_bpm=kwargs.get("heart_rate_drift_bpm", 1.0),
                algorithm_version=kwargs.get("algorithm_version", ALGORITHM_VERSION),
            )
        )

    def add_month(self, prefix, year, month, count, *, hr=150, speed=12.0, temperature=8, start_offset=0, drift=1.0):
        for offset in range(count):
            day = date(year, month, 2 + offset)
            activity_id = f"{prefix}-{offset}"
            self.add_run(activity_id, day, temperature=temperature)
            self.add_state(activity_id)
            self.add_segment(
                activity_id,
                0,
                mean_heart_rate=hr,
                mean_speed_mps=_speed_mps(speed),
                mean_temperature=temperature,
                start_offset_seconds=start_offset,
                end_offset_seconds=start_offset + 300,
                heart_rate_drift_bpm=drift,
            )
        self.db.commit()

    def series(self, payload, hr=150.0):
        return next(item for item in payload["series"] if item["target_hr_bpm"] == hr)

    def point(self, payload, month, hr=150.0):
        return next(item for item in self.series(payload, hr)["points"] if item["month"] == month)

    def test_speed_increase_same_heart_rate(self):
        for month, speed in ((12, 11.0), (1, 11.0), (2, 11.0), (3, 11.6), (4, 11.6), (5, 11.6)):
            year = 2025 if month == 12 else 2026
            self.add_month(f"up-{month}", year, month, 5, speed=speed)
        comparison = self.series(segment_speed_at_hr(self.db, DAY, 6))["comparison"]
        self.assertAlmostEqual(comparison["previous_speed_kmh"], 11.0)
        self.assertAlmostEqual(comparison["recent_speed_kmh"], 11.6)
        self.assertGreater(comparison["delta_speed_kmh"], 0)
        self.assertGreater(comparison["pace_improvement_seconds_per_km"], 0)
        self.assertTrue(comparison["comparable"])
        self.assertIn("raskere", comparison["summary"])
        self.assertNotIn("VO2max målt", comparison["summary"])

    def test_unchanged_and_reduced_speed(self):
        for month in (12, 1, 2, 3, 4, 5):
            year = 2025 if month == 12 else 2026
            self.add_month(f"same-{month}", year, month, 5, speed=12.0)
        same = self.series(segment_speed_at_hr(self.db, DAY, 6))["comparison"]
        self.assertAlmostEqual(same["delta_speed_kmh"], 0.0)
        self.assertAlmostEqual(same["delta_speed_pct"], 0.0)
        self.assertAlmostEqual(same["pace_improvement_seconds_per_km"], 0.0)
        self.assertIn("uendret", same["summary"])

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        for month, speed in ((12, 12.0), (1, 12.0), (2, 12.0), (3, 11.4), (4, 11.4), (5, 11.4)):
            year = 2025 if month == 12 else 2026
            self.add_month(f"down-{month}", year, month, 5, speed=speed)
        slower = self.series(segment_speed_at_hr(self.db, DAY, 6))["comparison"]
        self.assertLess(slower["delta_speed_kmh"], 0)
        self.assertLess(slower["pace_improvement_seconds_per_km"], 0)
        self.assertAlmostEqual(slower["delta_speed_pct"], 100.0 * (11.4 - 12.0) / 12.0)
        self.assertIn("saktere", slower["summary"])

    def test_heart_rate_boundaries_are_inclusive_without_rounding(self):
        self.assertEqual(HR_TOLERANCE_BPM, 2.0)
        cases = {
            "low": 148.0,
            "high": 152.0,
            "below": 147.9,
            "above": 152.1,
        }
        for index, (name, hr) in enumerate(cases.items()):
            activity_id = f"edge-{name}"
            self.add_run(activity_id, date(2026, 4, 2 + index))
            self.add_state(activity_id)
            self.add_segment(activity_id, 0, mean_heart_rate=hr, mean_speed_mps=_speed_mps(11.4))
        self.db.commit()
        april = self.point(segment_speed_at_hr(self.db, DAY, 3), "2026-04")
        self.assertEqual(april["activity_count"], 2)
        self.assertAlmostEqual(april["median_speed_kmh"], 11.4)

    def test_speed_outside_old_buckets_and_between_categories(self):
        speeds = (8.2, 11.4, 17.5)
        for index, speed in enumerate(speeds):
            activity_id = f"speed-{index}"
            self.add_run(activity_id, date(2026, 5, 3 + index))
            self.add_state(activity_id)
            self.add_segment(activity_id, 0, mean_heart_rate=150.0, mean_speed_mps=_speed_mps(speed))
        self.db.commit()
        may = self.point(segment_speed_at_hr(self.db, DAY, 3), "2026-05")
        self.assertEqual(may["activity_count"], 3)
        self.assertAlmostEqual(may["median_speed_kmh"], 11.4)
        self.assertEqual(may["pace_min_per_km"], format_pace_min_per_km(_speed_mps(11.4)))

    def test_long_run_does_not_outweigh_other_activities(self):
        self.add_month("may", 2026, 5, 5, speed=12.0)
        self.add_run("long", date(2026, 5, 20))
        self.add_state("long")
        for index in range(10):
            self.add_segment("long", index, mean_heart_rate=150, mean_speed_mps=_speed_mps(10.0))
        self.db.commit()
        may = self.point(segment_speed_at_hr(self.db, DAY, 3), "2026-05")
        self.assertEqual(may["activity_count"], 6)
        self.assertEqual(may["segment_count"], 15)
        self.assertAlmostEqual(may["median_speed_kmh"], 12.0)

    def test_period_heart_rate_gap_blocks_clear_conclusion(self):
        for month, hr in ((12, 149.0), (1, 149.0), (2, 149.0), (3, 151.6), (4, 151.6), (5, 151.6)):
            year = 2025 if month == 12 else 2026
            self.add_month(f"hr-{month}", year, month, 5, hr=hr, speed=12.4 if month >= 3 else 11.6)
        comparison = self.series(segment_speed_at_hr(self.db, DAY, 6))["comparison"]
        self.assertGreater(abs(comparison["recent_actual_hr"] - comparison["previous_actual_hr"]), 1.5)
        self.assertFalse(comparison["comparable"])
        self.assertIn("SYSTEMATIC_HR_DIFFERENCE", comparison["quality_reasons"])
        self.assertIsNone(comparison["summary"])

    def test_missing_temperature_unknown_grade_and_stale_results(self):
        self.add_month("apr", 2026, 4, 5, speed=12.0, temperature=None)
        self.add_run("grade", date(2026, 4, 20))
        self.add_state("grade")
        self.add_segment("grade", 0, grade_unknown=True, mean_heart_rate=150)
        self.add_run("stale", date(2026, 4, 21))
        self.add_state("stale", status="STALE")
        self.add_segment("stale", 0, mean_heart_rate=150, mean_speed_mps=_speed_mps(16.0))
        self.db.commit()
        payload = segment_speed_at_hr(self.db, DAY, 3)
        april = self.point(payload, "2026-04")
        self.assertEqual(april["activity_count"], 5)
        self.assertIsNone(april["median_temperature"])
        self.assertEqual(april["temperature_quality"], "MISSING")
        self.assertGreaterEqual(payload["activities_with_stale_results"], 1)
        self.assertAlmostEqual(april["median_speed_kmh"], 12.0)

    def test_session_position_is_flagged_without_excluding_segments(self):
        for month in (12, 1, 2):
            year = 2025 if month == 12 else 2026
            self.add_month(f"early-{month}", year, month, 5, speed=12.0, start_offset=60, drift=1.0)
        for month in (3, 4, 5):
            self.add_month(f"late-{month}", 2026, month, 5, speed=11.5, start_offset=1800, drift=6.0)
        comparison = self.series(segment_speed_at_hr(self.db, DAY, 6))["comparison"]
        self.assertEqual(comparison["previous_activity_count"], 15)
        self.assertEqual(comparison["recent_activity_count"], 15)
        self.assertIn("SESSION_POSITION_DIFFERENCE", comparison["quality_reasons"])
        self.assertIn("HEART_RATE_DRIFT_DIFFERENCE", comparison["quality_reasons"])
        self.assertTrue(any("plassering" in item or "Pulsdriften" in item for item in comparison["caveats"]))

    def test_empty_month_few_activities_and_no_future_leakage(self):
        self.add_month("may", 2026, 5, 2, speed=12.0)
        self.add_run("ref", DAY)
        self.add_state("ref")
        self.add_segment("ref", 0, mean_heart_rate=150, mean_speed_mps=_speed_mps(18.0))
        self.add_run("future", date(2026, 7, 1))
        self.add_state("future")
        self.add_segment("future", 0, mean_heart_rate=150, mean_speed_mps=_speed_mps(18.0))
        self.db.commit()
        payload = segment_speed_at_hr(self.db, DAY, 3)
        april = self.point(payload, "2026-04")
        self.assertEqual(april["activity_count"], 0)
        self.assertIsNone(april["median_speed_kmh"])
        self.assertNotEqual(april["median_speed_kmh"], 0)
        may = self.point(payload, "2026-05")
        self.assertEqual(may["quality"], "INSUFFICIENT_DATA")
        self.assertEqual(may["activity_count"], 2)
        self.assertNotIn("2026-06", [item["month"] for item in self.series(payload)["points"]])
        self.assertIsNone(self.series(segment_speed_at_hr(self.db, DAY, 3))["comparison"])

    def test_pace_conversion_and_read_only_queries(self):
        self.assertAlmostEqual(pace_seconds_from_kmh(12.0), 300.0)
        self.assertEqual(format_pace_min_per_km(12.0 / 3.6), "5:00")
        self.assertAlmostEqual(pace_seconds_per_km(12.0 / 3.6), 300.0)
        self.add_month("apr", 2026, 4, 5, speed=12.0)
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        raw = self.db.connection().connection
        before = raw.total_changes
        segment_speed_at_hr(self.db, DAY, 3)
        short = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        statements.clear()
        segment_speed_at_hr(self.db, DAY, 36)
        long = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(raw.total_changes, before)
        self.assertEqual(short, long)
        self.assertLessEqual(short, 4)

        from app.dependencies import get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)
        response = client.get("/api/analysis/personal/segment-speed-at-hr", params={"months": 12, "day": DAY.isoformat()})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["months"], 12)
        self.assertEqual(body["available_heart_rates"], [120.0, 130.0, 140.0, 150.0, 160.0, 170.0])
        self.assertEqual(len(body["series"]), 6)
        bad = client.get("/api/analysis/personal/segment-speed-at-hr", params={"months": 9})
        self.assertEqual(bad.status_code, 400)


if __name__ == "__main__":
    unittest.main()
