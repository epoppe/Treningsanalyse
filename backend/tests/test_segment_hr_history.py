"""Månedlig pulshistorikk fra lagrede stabile løpssegmenter."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.services.segment_hr_history_service import history_bounds, segment_hr_history
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from tests.sqlite_test_utils import make_memory_engine


DAY = date(2026, 6, 20)


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class SegmentHrHistoryTests(unittest.TestCase):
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

    def add_run(self, key, day):
        self.db.add(
            Activity(
                activity_id=str(key),
                activity_name=str(key),
                start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_start_date=day,
                activity_type=self.running,
                duration=3000,
                distance=10000,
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
                start_offset_seconds=0,
                end_offset_seconds=300,
                duration_seconds=kwargs.get("duration_seconds", 300),
                mean_speed_mps=kwargs.get("mean_speed_mps", _speed_mps(12.0)),
                mean_heart_rate=kwargs.get("mean_heart_rate", 150),
                mean_grade_pct=kwargs.get("mean_grade_pct", 0.2),
                heart_rate_coverage_pct=98,
                speed_coverage_pct=99,
                grade_unknown=False,
                mean_temperature=kwargs.get("mean_temperature", 8),
                algorithm_version=kwargs.get("algorithm_version", ALGORITHM_VERSION),
            )
        )

    def add_month(self, prefix, year, month, count, hr, *, segments=1, speed=12.0):
        for offset in range(count):
            day = date(year, month, 2 + offset)
            activity_id = f"{prefix}-{offset}"
            self.add_run(activity_id, day)
            self.add_state(activity_id)
            for index in range(segments):
                self.add_segment(activity_id, index, mean_heart_rate=hr, mean_speed_mps=_speed_mps(speed))
        self.db.commit()

    def point(self, payload, month, speed=12.0):
        series = next(item for item in payload["series"] if item["target_speed_kmh"] == speed)
        return next(item for item in series["points"] if item["month"] == month)

    def test_month_grouping_year_boundary_leap_day_and_incomplete_month(self):
        self.add_run("dec", date(2025, 12, 15))
        self.add_state("dec")
        self.add_segment("dec", 0, mean_heart_rate=150)
        self.add_run("jan", date(2026, 1, 15))
        self.add_state("jan")
        self.add_segment("jan", 0, mean_heart_rate=148)
        self.add_run("leap", date(2024, 2, 29))
        self.add_state("leap")
        self.add_segment("leap", 0, mean_heart_rate=151)
        self.add_run("june", date(2026, 6, 2))
        self.add_state("june")
        self.add_segment("june", 0, mean_heart_rate=120)
        self.add_run("ref", DAY)
        self.add_state("ref")
        self.add_segment("ref", 0, mean_heart_rate=110)
        self.add_run("future", date(2026, 7, 1))
        self.add_state("future")
        self.add_segment("future", 0, mean_heart_rate=100)
        self.db.commit()

        payload = segment_hr_history(self.db, DAY, 36)
        self.assertEqual(payload["start_date"], "2023-06-01")
        self.assertEqual(payload["end_date"], "2026-05-31")
        self.assertEqual(self.point(payload, "2025-12")["activity_count"], 1)
        self.assertEqual(self.point(payload, "2026-01")["activity_count"], 1)
        self.assertEqual(self.point(payload, "2024-02")["median_hr"], 151)
        self.assertNotIn("2026-06", [item["month"] for item in payload["series"][0]["points"]])
        self.assertEqual(self.point(payload, "2026-05")["median_hr"], None)

    def test_all_history_lengths_and_bounds(self):
        expected_start = {
            3: "2026-03-01",
            6: "2025-12-01",
            12: "2025-06-01",
            24: "2024-06-01",
            36: "2023-06-01",
        }
        for months, start in expected_start.items():
            bounds = history_bounds(DAY, months)
            self.assertEqual(bounds["start"].isoformat(), start)
            self.assertEqual(bounds["end"].isoformat(), "2026-05-31")
            payload = segment_hr_history(self.db, DAY, months)
            self.assertEqual(payload["months"], months)
            self.assertEqual(len(payload["series"][0]["points"]), months)
            self.assertEqual(payload["series"][3]["pace_min_per_km"], "5:00")
            self.assertEqual(payload["series"][2]["pace_min_per_km"], "5:27")

    def test_activity_weighting_quartiles_gaps_and_insufficient_months(self):
        self.add_month("mar", 2026, 3, 5, 150, segments=1)
        self.add_run("long", date(2026, 3, 20))
        self.add_state("long")
        for index in range(8):
            self.add_segment("long", index, mean_heart_rate=140 if index < 4 else 160)
        self.db.commit()
        march = self.point(segment_hr_history(self.db, DAY, 6), "2026-03")
        self.assertEqual(march["activity_count"], 6)
        self.assertEqual(march["segment_count"], 13)
        self.assertAlmostEqual(march["median_hr"], 150)

        for offset, hr in enumerate((140, 145, 150, 155, 160)):
            activity_id = f"apr-{offset}"
            self.add_run(activity_id, date(2026, 4, 3 + offset))
            self.add_state(activity_id)
            self.add_segment(activity_id, 0, mean_heart_rate=hr)
        self.db.commit()
        april = self.point(segment_hr_history(self.db, DAY, 6), "2026-04")
        self.assertAlmostEqual(april["median_hr"], 150)
        self.assertAlmostEqual(april["hr_p25"], 145)
        self.assertAlmostEqual(april["hr_p75"], 155)
        self.assertEqual(april["quality"], "MODERATE")

        payload = segment_hr_history(self.db, DAY, 6)
        january = self.point(payload, "2026-01")
        self.assertEqual(january["activity_count"], 0)
        self.assertIsNone(january["median_hr"])
        self.assertIn("NO_SEGMENTS_AT_SPEED", january["quality_reasons"])

        self.add_month("may", 2026, 5, 2, 149)
        may = self.point(segment_hr_history(self.db, DAY, 6), "2026-05")
        self.assertEqual(may["quality"], "INSUFFICIENT_DATA")
        self.assertEqual(may["activity_count"], 2)

        for offset, hr in enumerate((140, 146, 152, 158, 164, 170)):
            activity_id = f"spread-{offset}"
            self.add_run(activity_id, date(2026, 2, 3 + offset))
            self.add_state(activity_id)
            self.add_segment(activity_id, 0, mean_heart_rate=hr)
        self.db.commit()
        february = self.point(segment_hr_history(self.db, DAY, 6), "2026-02")
        self.assertEqual(february["activity_count"], 6)
        self.assertGreaterEqual(february["hr_mad"], 6)
        self.assertEqual(february["quality"], "LOW")
        self.assertIn("HIGH_HR_SPREAD", february["quality_reasons"])

    def test_stale_and_wrong_version_are_excluded(self):
        self.add_month("ok", 2026, 4, 5, 150)
        self.add_run("stale", date(2026, 4, 20))
        self.add_state("stale", status="STALE")
        self.add_segment("stale", 0, mean_heart_rate=120)
        self.add_run("version", date(2026, 4, 21))
        self.add_state("version", version="steady-run-v2")
        self.add_segment("version", 0, mean_heart_rate=120, algorithm_version="steady-run-v2")
        self.db.commit()
        payload = segment_hr_history(self.db, DAY, 3)
        april = self.point(payload, "2026-04")
        self.assertEqual(april["activity_count"], 5)
        self.assertAlmostEqual(april["median_hr"], 150)
        self.assertGreaterEqual(payload["activities_with_stale_results"], 2)

    def test_summary_uses_three_month_blocks_and_skips_three_month_view(self):
        for month, hr in ((12, 154), (1, 154), (2, 154), (3, 150), (4, 150), (5, 150)):
            year = 2025 if month == 12 else 2026
            self.add_month(f"m{month}", year, month, 5, hr)
        short = segment_hr_history(self.db, DAY, 3)
        self.assertIsNone(short["series"][3]["summary"])
        long = segment_hr_history(self.db, DAY, 6)
        summary = long["series"][3]["summary"]
        self.assertEqual(summary["early_months"], ["2025-12", "2026-01", "2026-02"])
        self.assertEqual(summary["late_months"], ["2026-03", "2026-04", "2026-05"])
        self.assertAlmostEqual(summary["delta_hr_bpm"], -4)
        self.assertIn("redusert med 4 bpm", summary["summary"])
        self.assertNotIn("VO2max målt", summary["summary"] or "")

    def test_read_only_constant_queries_and_api(self):
        self.add_month("apr", 2026, 4, 5, 150)
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        raw = self.db.connection().connection
        before = raw.total_changes
        segment_hr_history(self.db, DAY, 3)
        short = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        statements.clear()
        segment_hr_history(self.db, DAY, 36)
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
        response = client.get("/api/analysis/personal/segment-hr-history", params={"months": 12, "day": DAY.isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["months"], 12)
        bad = client.get("/api/analysis/personal/segment-hr-history", params={"months": 9})
        self.assertEqual(bad.status_code, 400)
        trend = client.get("/api/analysis/personal/segment-hr-trend", params={"day": DAY.isoformat()})
        self.assertEqual(trend.status_code, 200)


if __name__ == "__main__":
    unittest.main()
