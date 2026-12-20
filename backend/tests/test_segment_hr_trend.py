"""Skrivebeskyttet pulssammenligning fra lagrede stabile løpssegmenter."""

from __future__ import annotations

import inspect
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.services.segment_hr_trend_service import (
    SPEED_TOLERANCE_KMH,
    segment_hr_trend,
)
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from tests.sqlite_test_utils import make_memory_engine


DAY = date(2026, 6, 20)


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class SegmentHrTrendTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        self.engine = engine
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.running = ActivityType(type_key="running", type_name="Running")
        self.treadmill = ActivityType(type_key="treadmill_running", type_name="Treadmill")
        self.db.add_all([self.running, self.treadmill])
        self.db.commit()
        self.hash = parameter_hash()

    def add_run(self, key, day, *, activity_type=None, local=True):
        row = Activity(
            activity_id=str(key),
            activity_name=f"Run {key}",
            start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
            local_start_date=day if local else None,
            activity_type=activity_type or self.running,
            duration=3000,
            distance=10000,
        )
        self.db.add(row)
        self.db.flush()
        return row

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

    def add_segment(self, activity_id, index, **kwargs):
        self.db.add(
            SteadyRunningSegmentRecord(
                activity_id=str(activity_id),
                segment_index=index,
                start_timestamp="2026-01-01T08:00:00",
                end_timestamp="2026-01-01T08:05:00",
                start_offset_seconds=0,
                end_offset_seconds=300,
                duration_seconds=kwargs.get("duration_seconds", 300),
                mean_speed_mps=kwargs.get("mean_speed_mps", _speed_mps(12.0)),
                mean_heart_rate=kwargs.get("mean_heart_rate", 150),
                mean_grade_pct=kwargs.get("mean_grade_pct", 0.2),
                heart_rate_coverage_pct=kwargs.get("heart_rate_coverage_pct", 98),
                speed_coverage_pct=kwargs.get("speed_coverage_pct", 99),
                grade_unknown=kwargs.get("grade_unknown", False),
                mean_temperature=kwargs.get("mean_temperature", 10),
                algorithm_version=kwargs.get("algorithm_version", ALGORITHM_VERSION),
            )
        )

    def seed_period(self, prefix, start, count, *, hr, speed=12.0, segments=1, **segment_kwargs):
        for offset in range(count):
            day = start + timedelta(days=offset)
            activity_id = f"{prefix}-{offset}"
            self.add_run(activity_id, day)
            self.add_state(activity_id)
            for index in range(segments):
                self.add_segment(
                    activity_id,
                    index,
                    mean_heart_rate=hr,
                    mean_speed_mps=_speed_mps(speed),
                    **segment_kwargs,
                )
        self.db.commit()

    def speed_row(self, payload, kmh=12.0):
        return next(row for row in payload["speeds"] if row["target_speed_kmh"] == kmh)

    def seed_comparable(self, previous_hr, recent_hr, count=8):
        self.seed_period("prev", date(2026, 4, 1), count, hr=previous_hr)
        self.seed_period("recent", date(2026, 5, 20), count, hr=recent_hr)

    def test_same_speed_lower_unchanged_and_higher_hr(self):
        self.seed_comparable(152, 147)
        lower = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertAlmostEqual(lower["delta_hr_bpm"], -5)
        self.assertEqual(lower["pace_min_per_km"], "5:00")
        self.assertEqual(lower["quality"], "GOOD")

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_comparable(150, 150)
        same = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertAlmostEqual(same["delta_hr_bpm"], 0)

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_comparable(148, 153)
        higher = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertAlmostEqual(higher["delta_hr_bpm"], 5)

    def test_long_run_does_not_dominate_and_activity_is_one_observation(self):
        self.seed_period("prev", date(2026, 4, 1), 5, hr=150)
        for offset in range(4):
            activity_id = f"short-{offset}"
            self.add_run(activity_id, date(2026, 5, 20) + timedelta(days=offset))
            self.add_state(activity_id)
            self.add_segment(activity_id, 0, mean_heart_rate=150)
        self.add_run("long", date(2026, 5, 28))
        self.add_state("long")
        for index in range(10):
            self.add_segment("long", index, mean_heart_rate=140 if index < 5 else 160)
        self.db.commit()
        row = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertEqual(row["recent_activity_count"], 5)
        self.assertEqual(row["recent_segment_count"], 14)
        self.assertAlmostEqual(row["recent_median_hr"], 150)
        self.assertAlmostEqual(row["delta_hr_bpm"], 0)

    def test_quality_filters_exclude_unknown_grade_steep_stale_and_mismatch(self):
        self.seed_comparable(150, 145, count=5)
        self.add_run("unknown", date(2026, 5, 26))
        self.add_state("unknown")
        self.add_segment("unknown", 0, grade_unknown=True, mean_heart_rate=120)
        self.add_run("steep", date(2026, 5, 27))
        self.add_state("steep")
        self.add_segment("steep", 0, mean_grade_pct=2.5, mean_heart_rate=120)
        self.add_run("stale", date(2026, 5, 28))
        self.add_state("stale", status="STALE")
        self.add_segment("stale", 0, mean_heart_rate=120)
        self.add_run("version", date(2026, 5, 29))
        self.add_state("version", version="steady-run-v2")
        self.add_segment("version", 0, mean_heart_rate=120, algorithm_version="steady-run-v2")
        self.add_run("hash", date(2026, 5, 30))
        self.add_state("hash", digest="deadbeef")
        self.add_segment("hash", 0, mean_heart_rate=120)
        self.db.commit()
        payload = segment_hr_trend(self.db, DAY, 42)
        row = self.speed_row(payload)
        self.assertEqual(row["recent_activity_count"], 5)
        self.assertAlmostEqual(row["recent_median_hr"], 145)
        self.assertGreaterEqual(payload["activities_with_stale_results"], 3)

    def test_speed_difference_unequal_counts_and_too_few(self):
        self.seed_period("prev", date(2026, 4, 1), 8, hr=150, speed=11.8)
        self.seed_period("recent", date(2026, 5, 20), 8, hr=140, speed=12.2)
        mismatch = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertIsNone(mismatch["delta_hr_bpm"])
        self.assertIn("SYSTEMATIC_SPEED_DIFFERENCE", mismatch["quality_reasons"])
        self.assertFalse(mismatch["comparable"])

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_period("prev", date(2026, 4, 1), 8, hr=150)
        self.seed_period("recent", date(2026, 5, 20), 5, hr=146)
        unequal = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertEqual(unequal["quality"], "MODERATE")
        self.assertAlmostEqual(unequal["delta_hr_bpm"], -4)

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_comparable(150, 140, count=2)
        few = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertEqual(few["quality"], "INSUFFICIENT_DATA")
        self.assertIsNone(few["delta_hr_bpm"])

    def test_missing_history_future_leak_bounds_and_windows(self):
        empty = segment_hr_trend(self.db, DAY, 42)
        self.assertEqual(empty["status"], "NO_HISTORICAL_SEGMENTS")

        self.seed_comparable(150, 146, count=5)
        self.add_run("today", DAY)
        self.add_state("today")
        self.add_segment("today", 0, mean_heart_rate=90)
        self.add_run("future", DAY + timedelta(days=2))
        self.add_state("future")
        self.add_segment("future", 0, mean_heart_rate=90)
        self.db.commit()
        payload = segment_hr_trend(self.db, DAY, 42)
        row = self.speed_row(payload)
        self.assertAlmostEqual(row["recent_median_hr"], 146)
        self.assertEqual(payload["recent_period"], {"start": "2026-05-09", "end": "2026-06-19"})
        self.assertEqual(payload["previous_period"], {"start": "2026-03-28", "end": "2026-05-08"})

        expected = {
            28: ("2026-04-25", "2026-05-22", "2026-05-23", "2026-06-19"),
            42: ("2026-03-28", "2026-05-08", "2026-05-09", "2026-06-19"),
            90: ("2025-12-22", "2026-03-21", "2026-03-22", "2026-06-19"),
            180: ("2025-06-25", "2025-12-21", "2025-12-22", "2026-06-19"),
        }
        for window, bounds in expected.items():
            result = segment_hr_trend(self.db, DAY, window)
            self.assertEqual(result["window_days"], window)
            self.assertEqual(
                (
                    result["previous_period"]["start"],
                    result["previous_period"]["end"],
                    result["recent_period"]["start"],
                    result["recent_period"]["end"],
                ),
                bounds,
            )

    def test_treadmill_and_local_date_fallback(self):
        self.seed_comparable(150, 145, count=5)
        self.add_run("mill", date(2026, 5, 26), activity_type=self.treadmill)
        self.add_state("mill")
        self.add_segment("mill", 0, mean_heart_rate=100)
        self.add_run("nolocal", date(2026, 5, 27), local=False)
        self.add_state("nolocal")
        self.add_segment("nolocal", 0, mean_heart_rate=145)
        self.db.commit()
        row = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertEqual(row["recent_activity_count"], 6)

    def test_read_only_no_fit_or_garmin_and_constant_queries(self):
        self.seed_comparable(150, 145, count=5)
        source = inspect.getsource(segment_hr_trend)
        self.assertNotIn("fit", source.lower())
        self.assertNotIn("garmin", source.lower())
        self.assertEqual(SPEED_TOLERANCE_KMH, 0.2)

        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        raw = self.db.connection().connection
        before = raw.total_changes
        with patch("app.services.steady_running_segment_store.identify_steady_running_segments") as identify:
            segment_hr_trend(self.db, DAY, 42)
            identify.assert_not_called()
        self.assertEqual(raw.total_changes, before)
        select_count = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        event.remove(self.engine, "before_cursor_execute", capture)

        self.seed_period("extra", date(2026, 4, 10), 12, hr=149)
        statements.clear()
        event.listen(self.engine, "before_cursor_execute", capture)
        segment_hr_trend(self.db, DAY, 42)
        later = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(select_count, later)
        self.assertLessEqual(select_count, 4)

    def test_api_endpoint_is_read_only(self):
        self.seed_comparable(152, 147, count=8)
        from app.dependencies import get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)
        response = client.get("/api/analysis/personal/segment-hr-trend", params={"window_days": 42, "day": DAY.isoformat()})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "VALID")
        self.assertAlmostEqual(self.speed_row(body)["delta_hr_bpm"], -5)
        bad = client.get("/api/analysis/personal/segment-hr-trend", params={"window_days": 30})
        self.assertEqual(bad.status_code, 400)
        baselines = client.get("/api/analysis/personal/baselines", params={"day": DAY.isoformat()})
        self.assertEqual(baselines.status_code, 200)
        self.assertIn("comparable_hr_at_speed", baselines.json())


if __name__ == "__main__":
    unittest.main()
