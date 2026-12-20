"""Integrasjonstester for lagring av stabile løpssegmenter."""

from __future__ import annotations

import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
from alembic import command
from sqlalchemy import event, inspect, text
from sqlalchemy.orm import sessionmaker

from app.database.migrations import get_alembic_config, run_migrations
from app.database.models import Activity, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.services.steady_running_segment_service import identify_steady_running_segments
from app.services.steady_running_segment_store import (
    OUTCOME_CACHE_HIT,
    OUTCOME_CALCULATED,
    OUTCOME_FAILED,
    OUTCOME_MISSING_FIT_DATA,
    OUTCOME_NO_VALID_SEGMENTS,
    OUTCOME_RECALCULATED,
    STATUS_NO_VALID_SEGMENTS,
    STATUS_STALE,
    calculate_and_store_segments,
    compute_steady_running_source_hash,
    get_segment_state,
    get_segments,
    needs_recalculation,
)
from tests.sqlite_test_utils import dispose_engine, file_sqlite_url, make_file_engine


START = datetime(2026, 6, 1, 8, 0, 0)
STORE_FIELDS = (
    "segment_index",
    "start_timestamp",
    "end_timestamp",
    "start_offset_seconds",
    "end_offset_seconds",
    "duration_seconds",
    "distance_m",
    "mean_speed_mps",
    "speed_cv_pct",
    "mean_heart_rate",
    "median_heart_rate",
    "heart_rate_mad",
    "heart_rate_drift_bpm",
    "mean_grade_pct",
    "median_grade_pct",
    "grade_variability",
    "elevation_gain_m",
    "elevation_loss_m",
    "mean_cadence",
    "mean_temperature",
    "heart_rate_coverage_pct",
    "speed_coverage_pct",
    "algorithm_version",
)


def series(
    duration_s: int,
    *,
    dt: float = 1.0,
    speed=3.0,
    heart_rate=145.0,
    altitude=40.0,
    cadence=82.0,
    temperature=10.0,
    start: datetime = START,
) -> pd.DataFrame:
    count = int(duration_s / dt) + 1
    rows = []
    distance = 0.0
    for index in range(count):
        elapsed = index * dt
        current_speed = speed(elapsed) if callable(speed) else speed
        current_hr = heart_rate(elapsed) if callable(heart_rate) else heart_rate
        current_alt = altitude(elapsed) if callable(altitude) else altitude
        rows.append(
            {
                "timestamp": start + timedelta(seconds=elapsed),
                "speed": current_speed,
                "heart_rate": current_hr,
                "distance": distance,
                "altitude": current_alt,
                "cadence": cadence,
                "temperature": temperature,
                "latitude": 59.9,
                "longitude": 10.7,
            }
        )
        if current_speed is not None and np.isfinite(current_speed):
            distance += float(current_speed) * dt
    return pd.DataFrame(rows)


class SteadyRunningSegmentStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "segments.db"
        self.url = file_sqlite_url(self.db_path)
        self.engine = make_file_engine(self.url)

        @event.listens_for(self.engine, "connect")
        def _enable_foreign_keys(dbapi_conn, _connection_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.close()

        run_migrations(self.engine, self.url, backup_before=False)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)
        self.db = self.Session()
        self.db.add(Activity(activity_id="run-1", activity_name="Morgenløp", start_time=START))
        self.db.commit()
        self.frame = series(40 * 60)

    def tearDown(self):
        self.db.close()
        dispose_engine(self.engine)
        self.tmp.cleanup()

    def store(self, frame=None, **kwargs):
        return calculate_and_store_segments(
            self.db,
            "run-1",
            self.frame if frame is None else frame,
            kwargs.pop("activity_type_key", "running"),
            **kwargs,
        )

    def test_first_calculation_stores_segments_matching_algorithm(self):
        direct = identify_steady_running_segments("run-1", self.frame, activity_type_key="running")
        result = self.store()
        self.assertEqual(result["outcome"], OUTCOME_CALCULATED)
        self.assertTrue(result["current"])
        self.assertEqual(len(result["segments"]), len(direct["segments"]))
        self.assertGreater(len(result["segments"]), 0)
        for stored, expected in zip(result["segments"], direct["segments"]):
            for field in STORE_FIELDS:
                self.assertEqual(stored[field], expected[field], field)
            self.assertEqual(stored["quality_flags"], expected["quality_flags"])
            self.assertFalse(stored["grade_unknown"])
            self.assertAlmostEqual(stored["mean_speed_kmh"], expected["mean_speed_kmh"])
            self.assertAlmostEqual(stored["pace_seconds_per_km"], expected["pace_seconds_per_km"])
        state = get_segment_state(self.db, "run-1")
        self.assertEqual(state["status"], "CALCULATED")
        self.assertEqual(state["segment_count"], len(direct["segments"]))
        self.assertEqual(state["algorithm_version"], direct["diagnostics"]["algorithm_version"])

    def test_identical_input_is_cache_hit_without_recalculation_or_writes(self):
        self.store()
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        try:
            with patch(
                "app.services.steady_running_segment_store.identify_steady_running_segments",
                side_effect=AssertionError("algoritmen skal ikke kalles ved cache hit"),
            ):
                result = self.store()
        finally:
            event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(result["outcome"], OUTCOME_CACHE_HIT)
        writes = [
            sql
            for sql in statements
            if sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
        ]
        self.assertEqual(writes, [])

    def test_changed_heart_rate_speed_or_altitude_changes_source_hash(self):
        baseline = compute_steady_running_source_hash(self.frame, "running")
        heart = self.frame.copy()
        heart.loc[heart.index[700], "heart_rate"] = 160.0
        speed = self.frame.copy()
        speed.loc[speed.index[700], "speed"] = 3.4
        altitude = self.frame.copy()
        altitude.loc[altitude.index[700], "altitude"] = 48.0
        self.assertNotEqual(baseline, compute_steady_running_source_hash(heart, "running"))
        self.assertNotEqual(baseline, compute_steady_running_source_hash(speed, "running"))
        self.assertNotEqual(baseline, compute_steady_running_source_hash(altitude, "running"))
        self.store()
        self.assertTrue(needs_recalculation(self.db, "run-1", heart, activity_type_key="running"))
        changed = self.store(heart)
        self.assertEqual(changed["outcome"], OUTCOME_RECALCULATED)

    def test_changed_algorithm_version_recalculates(self):
        self.store()
        with patch("app.services.steady_running_segment_store.ALGORITHM_VERSION", "steady-run-test"):
            self.assertTrue(needs_recalculation(self.db, "run-1", self.frame, activity_type_key="running"))
            result = self.store()
        self.assertEqual(result["outcome"], OUTCOME_RECALCULATED)
        self.assertEqual(get_segment_state(self.db, "run-1")["algorithm_version"], "steady-run-test")

    def test_changed_threshold_recalculates(self):
        self.store()
        with patch("app.services.steady_running_segment_service.MIN_SEGMENT_SECONDS", 240.0):
            self.assertTrue(needs_recalculation(self.db, "run-1", self.frame, activity_type_key="running"))
            result = self.store()
        self.assertEqual(result["outcome"], OUTCOME_RECALCULATED)

    def test_activity_name_change_does_not_invalidate(self):
        first = compute_steady_running_source_hash(self.frame, "running")
        self.store()
        activity = self.db.get(Activity, "run-1")
        activity.activity_name = "Nytt navn"
        self.db.commit()
        renamed = self.frame.copy()
        self.assertEqual(first, compute_steady_running_source_hash(renamed, "running"))
        self.assertFalse(needs_recalculation(self.db, "run-1", self.frame, activity_type_key="running"))
        self.assertEqual(self.store()["outcome"], OUTCOME_CACHE_HIT)

    def test_column_order_does_not_change_source_hash(self):
        reordered = self.frame.loc[:, list(reversed(self.frame.columns))]
        self.assertEqual(
            compute_steady_running_source_hash(self.frame, "running"),
            compute_steady_running_source_hash(reordered, "running"),
        )

    def test_gps_and_timezone_normalization(self):
        aware = self.frame.copy()
        aware["timestamp"] = pd.to_datetime(aware["timestamp"], utc=True)
        moved_gps = aware.copy()
        moved_gps["latitude"] = 60.1
        self.assertEqual(
            compute_steady_running_source_hash(self.frame, "running"),
            compute_steady_running_source_hash(aware, "running"),
        )
        self.assertEqual(
            compute_steady_running_source_hash(aware, "running"),
            compute_steady_running_source_hash(moved_gps, "running"),
        )

    def test_empty_valid_result_is_reused(self):
        def speed(elapsed):
            return 4.2 if int(elapsed // 60) % 2 == 0 else 2.4

        frame = series(30 * 60, speed=speed)
        first = self.store(frame)
        self.assertEqual(first["outcome"], OUTCOME_NO_VALID_SEGMENTS)
        self.assertEqual(first["segments"], [])
        self.assertEqual(get_segment_state(self.db, "run-1")["status"], STATUS_NO_VALID_SEGMENTS)
        second = self.store(frame)
        self.assertEqual(second["outcome"], OUTCOME_CACHE_HIT)
        self.assertEqual(second["state"]["status"], STATUS_NO_VALID_SEGMENTS)

    def test_missing_fit_is_not_zero_segments(self):
        missing = calculate_and_store_segments(self.db, "run-1", None, "running")
        self.assertEqual(missing["outcome"], OUTCOME_MISSING_FIT_DATA)
        self.assertEqual(missing["state"]["status"], "MISSING_FIT_DATA")
        self.assertNotEqual(missing["state"]["status"], STATUS_NO_VALID_SEGMENTS)
        empty = self.store(series(30 * 60, speed=lambda elapsed: 4.2 if int(elapsed // 60) % 2 == 0 else 2.4))
        self.assertEqual(empty["outcome"], OUTCOME_NO_VALID_SEGMENTS)

    def test_unknown_grade_segments_are_stored_separately(self):
        frame = series(40 * 60, altitude=np.nan)
        direct = identify_steady_running_segments("run-1", frame, activity_type_key="running")
        result = self.store(frame)
        self.assertEqual(result["segments"], [])
        self.assertEqual(len(result["grade_unknown_segments"]), len(direct["grade_unknown_segments"]))
        self.assertGreater(len(result["grade_unknown_segments"]), 0)
        self.assertTrue(all(row["grade_unknown"] for row in result["grade_unknown_segments"]))
        self.assertEqual(
            get_segment_state(self.db, "run-1")["grade_unknown_count"],
            len(direct["grade_unknown_segments"]),
        )

    def test_force_recalculates(self):
        self.store()
        calls = {"count": 0}
        original = identify_steady_running_segments

        def counted(*args, **kwargs):
            calls["count"] += 1
            return original(*args, **kwargs)

        with patch(
            "app.services.steady_running_segment_store.identify_steady_running_segments",
            side_effect=counted,
        ):
            result = self.store(force=True)
        self.assertEqual(calls["count"], 1)
        self.assertEqual(result["outcome"], OUTCOME_RECALCULATED)
        self.assertEqual(
            self.db.query(SteadyRunningSegmentRecord).filter_by(activity_id="run-1").count(),
            len(result["segments"]) + len(result["grade_unknown_segments"]),
        )

    def test_repeated_calculation_does_not_duplicate_segments(self):
        first = self.store()
        self.store(force=True)
        count = self.db.query(SteadyRunningSegmentRecord).filter_by(activity_id="run-1").count()
        self.assertEqual(count, len(first["segments"]) + len(first["grade_unknown_segments"]))

    def test_deleting_activity_removes_segments(self):
        self.store()
        activity = self.db.get(Activity, "run-1")
        self.db.delete(activity)
        self.db.commit()
        self.assertEqual(self.db.query(SteadyRunningSegmentRecord).count(), 0)
        self.assertEqual(self.db.query(SteadyRunningSegmentState).count(), 0)

    def test_failed_store_rolls_back_and_keeps_previous_result(self):
        first = self.store()

        def fail_segment_insert(_conn, _cursor, statement, _parameters, _context, _executemany):
            if statement.lstrip().upper().startswith("INSERT") and "steady_running_segments" in statement:
                raise RuntimeError("simulert lagringsfeil")

        event.listen(self.engine, "before_cursor_execute", fail_segment_insert)
        try:
            failed = self.store(force=True)
        finally:
            event.remove(self.engine, "before_cursor_execute", fail_segment_insert)
        self.assertEqual(failed["outcome"], OUTCOME_FAILED)
        restored = get_segments(self.db, "run-1")
        self.assertTrue(restored["current"])
        self.assertEqual(len(restored["segments"]), len(first["segments"]))
        self.assertEqual(restored["segments"][0]["start_offset_seconds"], first["segments"][0]["start_offset_seconds"])
        state = get_segment_state(self.db, "run-1")
        self.assertEqual(state["last_attempt_status"], OUTCOME_FAILED)
        self.assertEqual(state["status"], "CALCULATED")

    def test_changed_source_and_failed_recalculation_marks_stale(self):
        self.store()
        changed = self.frame.copy()
        changed.loc[changed.index[800], "speed"] = 3.5

        def broken(*_args, **_kwargs):
            raise RuntimeError("beregning feilet")

        with patch(
            "app.services.steady_running_segment_store.identify_steady_running_segments",
            side_effect=broken,
        ):
            failed = self.store(changed)
        self.assertEqual(failed["outcome"], OUTCOME_FAILED)
        state = get_segment_state(self.db, "run-1")
        self.assertEqual(state["status"], STATUS_STALE)
        self.assertFalse(get_segments(self.db, "run-1")["current"])
        self.assertEqual(get_segments(self.db, "run-1")["segments"], [])
        self.assertGreater(self.db.query(SteadyRunningSegmentRecord).count(), 0)

    def test_parallel_calls_leave_one_consistent_result(self):
        barrier = threading.Barrier(2)

        def worker():
            session = self.Session()
            try:
                barrier.wait(timeout=10)
                return calculate_and_store_segments(session, "run-1", self.frame, "running")
            finally:
                session.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _index: worker(), range(2)))
        outcomes = sorted(item["outcome"] for item in results)
        self.assertEqual(outcomes, [OUTCOME_CACHE_HIT, OUTCOME_CALCULATED])
        stored = get_segments(self.db, "run-1")
        direct = identify_steady_running_segments("run-1", self.frame, activity_type_key="running")
        self.assertEqual(len(stored["segments"]), len(direct["segments"]))
        self.assertEqual(
            self.db.query(SteadyRunningSegmentRecord).filter_by(activity_id="run-1").count(),
            len(direct["segments"]) + len(direct["grade_unknown_segments"]),
        )

    def test_validation_script_stays_read_only(self):
        script = Path(__file__).resolve().parents[1] / "scripts" / "validate_steady_running_segments.py"
        source = script.read_text(encoding="utf-8")
        self.assertNotIn("steady_running_segment_store", source)
        self.assertNotIn("calculate_and_store_segments", source)


class SteadyRunningSegmentMigrationTests(unittest.TestCase):
    def test_upgrade_from_previous_schema_and_downgrade(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "migrate.db"
            url = file_sqlite_url(db_path)
            engine = make_file_engine(url)
            try:
                cfg = get_alembic_config(url)
                with engine.connect() as conn:
                    cfg.attributes["connection"] = conn
                    command.upgrade(cfg, "c13644d93e71")
                    conn.commit()
                    tables = set(inspect(conn).get_table_names())
                    self.assertNotIn("steady_running_segments", tables)
                    command.upgrade(cfg, "head")
                    conn.commit()
                    tables = set(inspect(conn).get_table_names())
                    self.assertIn("steady_running_segment_state", tables)
                    self.assertIn("steady_running_segments", tables)
                    indexes = {idx["name"] for idx in inspect(conn).get_indexes("steady_running_segments")}
                    self.assertIn("ix_steady_running_segments_mean_speed_mps", indexes)
                    command.downgrade(cfg, "c13644d93e71")
                    conn.commit()
                    tables = set(inspect(conn).get_table_names())
                    self.assertNotIn("steady_running_segments", tables)
                    self.assertNotIn("steady_running_segment_state", tables)
                    version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
                    self.assertEqual(version, "c13644d93e71")
            finally:
                dispose_engine(engine)


if __name__ == "__main__":
    unittest.main()
