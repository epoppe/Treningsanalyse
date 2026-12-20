"""Sammenheng mellom treningsbelastning og fart ved samme puls."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.services.activity_coverage import record_coverage
from app.services.load_speed_response_service import (
    analysis_blocks,
    history_window,
    load_speed_response,
    spearman_rho,
)
from app.services.segment_speed_at_hr_service import pace_seconds_from_kmh, segment_speed_at_hr
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from tests.sqlite_test_utils import make_memory_engine


AS_OF = date(2026, 12, 20)


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class LoadSpeedResponseTests(unittest.TestCase):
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

    def add_run(self, activity_id, day, *, tss=40.0, temperature=8.0):
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=str(activity_id),
                start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_start_date=day,
                activity_type=self.running,
                duration=3600,
                distance=10000,
                temperature=temperature,
                weather_source="met_frost",
                original_tss=tss,
            )
        )
        self.db.flush()

    def add_segment_activity(self, activity_id, day, *, speed, hr=150.0, segments=1, tss=40.0):
        self.add_run(activity_id, day, tss=tss)
        self.db.add(
            SteadyRunningSegmentState(
                activity_id=str(activity_id),
                algorithm_version=ALGORITHM_VERSION,
                source_hash="source",
                parameter_hash=self.hash,
                status="CALCULATED",
                segment_count=segments,
            )
        )
        self.db.flush()
        for index in range(segments):
            self.db.add(
                SteadyRunningSegmentRecord(
                    activity_id=str(activity_id),
                    segment_index=index,
                    start_timestamp="t0",
                    end_timestamp="t1",
                    start_offset_seconds=120 + index * 400,
                    end_offset_seconds=400 + index * 400,
                    duration_seconds=300,
                    distance_m=1000,
                    mean_speed_mps=_speed_mps(speed),
                    mean_heart_rate=hr,
                    mean_grade_pct=0.0,
                    median_grade_pct=0.0,
                    grade_variability=0.2,
                    elevation_gain_m=2.0,
                    elevation_loss_m=2.0,
                    heart_rate_coverage_pct=98,
                    speed_coverage_pct=99,
                    grade_unknown=False,
                    mean_temperature=8.0,
                    heart_rate_drift_bpm=1.0,
                    algorithm_version=ALGORITHM_VERSION,
                )
            )

    def cover(self, months=24):
        window = history_window(AS_OF, months)
        record_coverage(self.db, window["start"], window["end"])
        self.db.commit()

    def blocks(self, months=24):
        window = history_window(AS_OF, months)
        return analysis_blocks(window["start"], window["end"])

    def seed_blocks(
        self,
        loads,
        changes,
        *,
        months=24,
        hr_after=150.0,
        follow_count=3,
        reference_segments=1,
        missing_tss_block=None,
        cover=True,
    ):
        blocks = self.blocks(months)
        self.assertGreaterEqual(len(blocks), len(loads))
        chosen = blocks[-len(loads) :]
        for index, (block, load, change) in enumerate(zip(chosen, loads, changes)):
            for offset in range(3):
                self.add_segment_activity(
                    f"ref-{index}-{offset}",
                    block["reference_start"] + timedelta(days=offset),
                    speed=12.0,
                    segments=reference_segments if offset == 0 else 1,
                )
            load_tss = None if missing_tss_block == index else float(load) * 4
            self.add_run(f"load-{index}", block["load_start"], tss=load_tss)
            for offset in range(follow_count):
                self.add_segment_activity(
                    f"fol-{index}-{offset}",
                    block["follow_start"] + timedelta(days=offset),
                    speed=12.0 * (1 + change / 100.0),
                    hr=hr_after,
                )
        if cover:
            self.cover(months)
        else:
            self.db.commit()
        return chosen

    def payload(self, months=24, target=150.0):
        return load_speed_response(self.db, AS_OF, months, target)

    def valid_blocks(self, payload):
        return [block for block in payload["blocks"] if block["valid"]]

    def test_positive_association(self):
        loads = [20, 30, 40, 50, 60, 70, 80, 90]
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        self.seed_blocks(loads, changes)
        payload = self.payload()
        self.assertEqual(payload["valid_block_count"], 8)
        self.assertEqual(payload["correlation"]["status"], "VALID")
        self.assertGreater(payload["correlation"]["spearman_rho"], 0.99)
        self.assertTrue(payload["correlation"]["direction_stable"])

    def test_negative_association(self):
        loads = [20, 30, 40, 50, 60, 70, 80, 90]
        changes = [4.0, 3.5, 3.0, 2.5, 2.0, 1.5, 1.0, 0.5]
        self.seed_blocks(loads, changes)
        payload = self.payload()
        self.assertLess(payload["correlation"]["spearman_rho"], -0.99)

    def test_no_clear_association(self):
        loads = [20, 30, 40, 50, 60, 70, 80, 90]
        changes = [1.0, -1.0, 1.2, -0.8, 0.9, -1.1, 1.1, -0.9]
        self.seed_blocks(loads, changes)
        rho = self.payload()["correlation"]["spearman_rho"]
        self.assertIsNotNone(rho)
        self.assertLess(abs(rho), 0.3)

    def test_constant_training_load(self):
        self.seed_blocks([40] * 8, [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0])
        payload = self.payload()
        self.assertEqual(payload["valid_block_count"], 8)
        self.assertEqual(payload["correlation"]["status"], "INSUFFICIENT_DATA")
        self.assertIsNone(payload["correlation"]["spearman_rho"])
        self.assertIn("INSUFFICIENT_LOAD_LEVELS", payload["correlation"]["quality_reasons"])
        self.assertEqual(len(payload["blocks"]), payload["possible_block_count"])

    def test_constant_performance_change(self):
        self.seed_blocks([20, 30, 40, 50, 60, 70, 80, 90], [1.5] * 8)
        payload = self.payload()
        self.assertEqual(payload["correlation"]["status"], "INSUFFICIENT_DATA")
        self.assertIn("NO_SPEED_CHANGE_VARIATION", payload["correlation"]["quality_reasons"])

    def test_tied_ranks_use_average_rank(self):
        rho = spearman_rho([1, 1, 2, 2, 3, 3], [1, 1, 2, 2, 3, 3])
        self.assertAlmostEqual(rho, 1.0)
        tied = spearman_rho([1, 1, 2, 3], [1, 2, 2, 3])
        self.assertIsNotNone(tied)
        self.assertGreater(tied, 0.7)
        self.assertLess(tied, 1.0)

    def test_insufficient_block_count(self):
        self.seed_blocks([20, 30, 40, 50, 60, 70, 80], [1, 2, 3, 4, 5, 6, 7])
        payload = self.payload()
        self.assertEqual(payload["valid_block_count"], 7)
        self.assertEqual(payload["correlation"]["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_BLOCKS", payload["correlation"]["quality_reasons"])
        self.assertEqual(len(self.valid_blocks(payload)), 7)

    def test_missing_tss_excludes_block(self):
        self.seed_blocks(
            [20, 30, 40, 50, 60, 70, 80, 90],
            [1, 2, 3, 4, 5, 6, 7, 8],
            missing_tss_block=0,
        )
        payload = self.payload()
        excluded = [block for block in payload["blocks"] if "INCOMPLETE_LOAD" in block["exclusion_reasons"]]
        self.assertEqual(len(excluded), 1)
        self.assertIsNone(excluded[0]["total_tss"])
        self.assertGreater(excluded[0]["incomplete_days"], 0)
        self.assertEqual(payload["valid_block_count"], 7)

    def test_confirmed_rest_days_are_zero_not_missing(self):
        self.seed_blocks([20, 30, 40, 50, 60, 70, 80, 90], [1, 2, 3, 4, 5, 6, 7, 8])
        block = self.valid_blocks(self.payload())[0]
        self.assertGreater(block["rest_days"], 0)
        self.assertEqual(block["unknown_days"], 0)
        self.assertAlmostEqual(block["load_coverage_pct"], 100.0)
        self.assertIsNotNone(block["total_tss"])

    def test_missing_heart_rate_observations(self):
        self.seed_blocks(
            [20, 30, 40, 50, 60, 70, 80, 90],
            [1, 2, 3, 4, 5, 6, 7, 8],
            follow_count=2,
        )
        payload = self.payload()
        self.assertEqual(payload["valid_block_count"], 0)
        self.assertGreaterEqual(payload["exclusion_counts"].get("INSUFFICIENT_FOLLOW_UP_ACTIVITIES", 0), 8)

    def test_large_heart_rate_difference_is_excluded(self):
        self.seed_blocks(
            [20, 30, 40, 50, 60, 70, 80, 90],
            [1, 2, 3, 4, 5, 6, 7, 8],
            hr_after=152.0,
        )
        payload = self.payload()
        self.assertEqual(payload["valid_block_count"], 0)
        self.assertGreaterEqual(payload["exclusion_counts"].get("SYSTEMATIC_HR_DIFFERENCE", 0), 8)

    def test_multiple_segments_count_once(self):
        self.seed_blocks(
            [20, 30, 40, 50, 60, 70, 80, 90],
            [1, 2, 3, 4, 5, 6, 7, 8],
            reference_segments=4,
        )
        block = self.valid_blocks(self.payload())[0]
        self.assertEqual(block["reference_activity_count"], 3)
        self.assertAlmostEqual(block["speed_before_kmh"], 12.0)

    def test_blocks_do_not_overlap_and_ignore_future_days(self):
        loads = [20, 30, 40, 50, 60, 70, 80, 90]
        changes = [1, 2, 3, 4, 5, 6, 7, 8]
        self.seed_blocks(loads, changes)
        before = self.payload()
        self.add_segment_activity("future", AS_OF, speed=16.0, hr=150.0)
        self.db.commit()
        after = self.payload()
        self.assertEqual(before["correlation"]["spearman_rho"], after["correlation"]["spearman_rho"])
        windows = self.blocks()
        for left, right in zip(windows, windows[1:]):
            self.assertLess(left["end"], right["start"])
            self.assertEqual((left["end"] - left["start"]).days + 1, 70)
        self.assertEqual(windows[-1]["end"], AS_OF - timedelta(days=1))
        self.assertTrue(all(block["follow_end"] <= (AS_OF - timedelta(days=1)).isoformat() for block in after["blocks"]))

    def test_extreme_observation_can_change_direction(self):
        loads = [10, 20, 30, 40, 50, 60, 70, 80]
        changes = [0.0, 1.0, 4.0, 7.0, 6.0, 5.0, 3.0, 2.0]
        self.seed_blocks(loads, changes)
        correlation = self.payload()["correlation"]
        self.assertEqual(correlation["status"], "VALID")
        self.assertGreater(correlation["spearman_rho"], 0)
        self.assertFalse(correlation["direction_stable"])
        self.assertLess(correlation["leave_one_out_min_rho"], 0)
        self.assertGreater(correlation["leave_one_out_max_rho"], 0)

    def test_speed_change_percent_and_pace_sign(self):
        self.seed_blocks([40] * 8, [10.0] * 8)
        block = self.valid_blocks(self.payload())[0]
        self.assertAlmostEqual(block["speed_before_kmh"], 12.0)
        self.assertAlmostEqual(block["speed_after_kmh"], 13.2)
        self.assertAlmostEqual(block["speed_change_kmh"], 1.2)
        self.assertAlmostEqual(block["speed_change_pct"], 10.0)
        self.assertAlmostEqual(block["pace_before_seconds_per_km"], pace_seconds_from_kmh(12.0))
        self.assertAlmostEqual(block["pace_after_seconds_per_km"], pace_seconds_from_kmh(13.2))
        self.assertLess(block["pace_change_seconds_per_km"], 0)
        self.assertAlmostEqual(
            block["pace_change_seconds_per_km"],
            pace_seconds_from_kmh(13.2) - pace_seconds_from_kmh(12.0),
        )

    def test_query_count_does_not_grow_with_blocks(self):
        self.seed_blocks([20, 30, 40, 50], [1, 2, 3, 4])
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        before_changes = self.db.connection().connection.total_changes
        load_speed_response(self.db, AS_OF, 24, 150)
        short = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        statements.clear()
        extra = self.blocks()[-8:-4]
        for index, block in enumerate(extra):
            for offset in range(3):
                self.add_segment_activity(
                    f"extra-ref-{index}-{offset}",
                    block["reference_start"] + timedelta(days=offset),
                    speed=12.0,
                )
            self.add_run(f"extra-load-{index}", block["load_start"], tss=100.0)
            for offset in range(3):
                self.add_segment_activity(
                    f"extra-fol-{index}-{offset}",
                    block["follow_start"] + timedelta(days=offset),
                    speed=12.4,
                )
        self.db.commit()
        statements.clear()
        before_changes = self.db.connection().connection.total_changes
        load_speed_response(self.db, AS_OF, 24, 150)
        long = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(self.db.connection().connection.total_changes, before_changes)
        self.assertEqual(short, long)

    def test_existing_speed_analysis_is_unchanged(self):
        self.seed_blocks([40] * 8, [0.0] * 8)
        before = segment_speed_at_hr(self.db, AS_OF, 12)
        load_speed_response(self.db, AS_OF, 24, 150)
        after = segment_speed_at_hr(self.db, AS_OF, 12)
        self.assertEqual(before, after)

    def test_api_defaults_and_validation(self):
        self.seed_blocks([20, 30, 40, 50, 60, 70, 80, 90], [1, 2, 3, 4, 5, 6, 7, 8])
        from app.dependencies import get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)
        response = client.get(
            "/api/analysis/personal/load-speed-response",
            params={"as_of_date": AS_OF.isoformat(), "months": 24},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["target_hr_bpm"], 150.0)
        self.assertEqual(body["months"], 24)
        self.assertIn("limitations", body)
        bad_hr = client.get(
            "/api/analysis/personal/load-speed-response",
            params={"target_hr_bpm": 155, "as_of_date": AS_OF.isoformat()},
        )
        bad_months = client.get("/api/analysis/personal/load-speed-response", params={"months": 9})
        self.assertEqual(bad_hr.status_code, 400)
        self.assertEqual(bad_months.status_code, 400)


if __name__ == "__main__":
    unittest.main()
