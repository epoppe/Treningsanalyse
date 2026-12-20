"""Sammenheng mellom terskeløkter og fart ved samme puls."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.database.models.activity import ActivityLap
from app.database.models.lactate_threshold_history import LactateThresholdHistory
from app.services.activity_coverage import record_coverage
from app.services.load_speed_response_service import analysis_blocks, history_window, load_speed_response
from app.services.session_classifier_service import SessionClassifierService
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from app.services.threshold_speed_response_service import threshold_speed_response
from app.storage import DataStorage
from tests.sqlite_test_utils import make_memory_engine


AS_OF = date(2026, 12, 20)
LT2 = 170.0


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class ThresholdSpeedResponseTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        self.engine = engine
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))
        self.running = ActivityType(type_key="running", type_name="Running")
        self.db.add(self.running)
        self.db.add(
            LactateThresholdHistory(
                observed_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                source="garmin",
                lactate_threshold_heart_rate=LT2,
                lactate_threshold_speed=3.5,
            )
        )
        self.db.commit()
        self.hash = parameter_hash()

    def add_run(self, activity_id, day, *, tss=40.0, hr=130.0, duration=3600):
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=str(activity_id),
                start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_start_date=day,
                activity_type=self.running,
                duration=duration,
                distance=10000,
                average_heart_rate=hr,
                temperature=8.0,
                weather_source="met_frost",
                original_tss=tss,
            )
        )
        self.db.flush()

    def add_segment_activity(self, activity_id, day, *, speed, hr=150.0, segments=1, tss=40.0):
        self.add_run(activity_id, day, tss=tss, hr=hr)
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

    def seed_blocks(self, changes, *, months=24, load_tss=160.0):
        blocks = self.blocks(months)
        chosen = blocks[-len(changes) :]
        for index, (block, change) in enumerate(zip(chosen, changes)):
            for offset in range(3):
                self.add_segment_activity(
                    f"ref-{index}-{offset}",
                    block["reference_start"] + timedelta(days=offset),
                    speed=12.0,
                )
            self.add_run(f"load-{index}", block["load_start"], tss=load_tss, hr=130.0)
            for offset in range(3):
                self.add_segment_activity(
                    f"fol-{index}-{offset}",
                    block["follow_start"] + timedelta(days=offset),
                    speed=12.0 * (1 + change / 100.0),
                )
        self.cover(months)
        return chosen

    def add_threshold_sessions(self, block, count, *, prefix, tss=0.0):
        for offset in range(count):
            self.add_run(
                f"{prefix}-{offset}",
                block["load_start"] + timedelta(days=1 + offset),
                tss=tss,
                hr=160.0,
            )

    def payload(self):
        return threshold_speed_response(self.db, AS_OF, 24, 150, self.storage)

    def valid_blocks(self, payload):
        return [block for block in payload["blocks"] if block["threshold_valid"]]

    def test_positive_association(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.add_threshold_sessions(block, index, prefix=f"thr-{index}")
        self.db.commit()
        payload = self.payload()
        self.assertEqual(payload["valid_block_count"], 8)
        self.assertEqual(payload["correlation"]["status"], "VALID")
        self.assertGreater(payload["correlation"]["spearman_rho"], 0.99)
        self.assertTrue(payload["correlation"]["direction_stable"])

    def test_negative_association(self):
        changes = [4.0, 3.5, 3.0, 2.5, 2.0, 1.5, 1.0, 0.5]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.add_threshold_sessions(block, index, prefix=f"thr-{index}")
        self.db.commit()
        payload = self.payload()
        self.assertLess(payload["correlation"]["spearman_rho"], -0.99)

    def test_constant_threshold_count(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.add_threshold_sessions(block, 1, prefix=f"thr-{index}")
        self.db.commit()
        payload = self.payload()
        self.assertEqual(payload["valid_block_count"], 8)
        self.assertEqual(payload["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_THRESHOLD_LEVELS", payload["correlation"]["quality_reasons"])
        self.assertEqual(len(payload["blocks"]), payload["possible_block_count"])

    def test_no_threshold_sessions_is_not_missing_classification(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        self.seed_blocks(changes)
        payload = self.payload()
        valid = self.valid_blocks(payload)
        self.assertEqual(len(valid), 8)
        self.assertTrue(all(block["threshold_session_count"] == 0 for block in valid))
        self.assertTrue(all(block["classification_coverage_pct"] == 100.0 for block in valid))
        self.assertNotIn("MISSING_CLASSIFICATION", payload["exclusion_counts"])
        self.assertEqual(payload["status"], "INSUFFICIENT_DATA")

    def test_no_running_activities_in_load_period(self):
        chosen = self.seed_blocks([1.0] * 8)
        for index in range(8):
            activity = self.db.query(Activity).filter(Activity.activity_id == f"load-{index}").one()
            self.db.delete(activity)
        self.db.commit()
        payload = self.payload()
        matched = [
            block
            for block in payload["blocks"]
            if block["load_start"] == chosen[0]["load_start"].isoformat()
        ][0]
        self.assertEqual(matched["running_activity_count"], 0)
        self.assertIn("NO_RUNNING_ACTIVITIES", matched["threshold_exclusion_reasons"])
        self.assertNotIn("MISSING_CLASSIFICATION", matched["threshold_exclusion_reasons"])

    def test_missing_classification_is_not_zero_threshold_training(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            activity = self.db.query(Activity).filter(Activity.activity_id == f"load-{index}").one()
            activity.average_heart_rate = None
        self.db.commit()
        payload = self.payload()
        excluded = [block for block in payload["blocks"] if block["load_start"] == chosen[0]["load_start"].isoformat()]
        self.assertEqual(payload["valid_block_count"], 0)
        self.assertIn("MISSING_CLASSIFICATION", excluded[0]["threshold_exclusion_reasons"])
        self.assertEqual(excluded[0]["threshold_session_count"], 0)
        self.assertGreater(excluded[0]["unknown_running_activity_count"], 0)

    def test_classification_coverage_exactly_80_percent(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            for offset in range(3):
                self.add_run(f"easy-{index}-{offset}", block["load_start"] + timedelta(days=2 + offset), tss=0.0, hr=130.0)
            self.add_run(f"unk-{index}", block["load_start"] + timedelta(days=6), tss=0.0, hr=None)
        self.db.commit()
        payload = self.payload()
        valid = self.valid_blocks(payload)
        self.assertEqual(len(valid), 8)
        self.assertTrue(all(block["running_activity_count"] == 5 for block in valid))
        self.assertTrue(all(block["classification_coverage_pct"] == 80.0 for block in valid))

    def test_insufficient_classification_coverage(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.add_run(f"easy-{index}", block["load_start"] + timedelta(days=2), tss=0.0, hr=130.0)
            self.add_run(f"unk-a-{index}", block["load_start"] + timedelta(days=3), tss=0.0, hr=None)
            self.add_run(f"unk-b-{index}", block["load_start"] + timedelta(days=4), tss=0.0, hr=None)
        self.db.commit()
        payload = self.payload()
        self.assertEqual(payload["valid_block_count"], 0)
        self.assertGreaterEqual(payload["exclusion_counts"].get("INSUFFICIENT_CLASSIFICATION_COVERAGE", 0), 8)

    def test_multiple_intervals_count_as_one_threshold_session(self):
        changes = [1.0]
        chosen = self.seed_blocks(changes)
        block = chosen[0]
        self.add_run("9001", block["load_start"] + timedelta(days=2), tss=0.0, hr=160.0)
        for lap_number in range(1, 7):
            self.db.add(
                ActivityLap(
                    activity_id="9001",
                    lap_number=lap_number,
                    duration=40,
                    average_heart_rate=162,
                )
            )
        self.db.commit()
        classified = SessionClassifierService(self.db, self.storage).classify_activity(
            self.db.query(Activity).filter(Activity.activity_id == "9001").one(),
            end_date=block["load_start"] + timedelta(days=2),
        )
        self.assertEqual(classified["session_type"], "threshold")
        payload = self.payload()
        matched = next(item for item in payload["blocks"] if item["load_start"] == block["load_start"].isoformat())
        self.assertEqual(matched["threshold_session_count"], 1)
        self.assertEqual(matched["running_activity_count"], 2)

    def _save_details(self, activity_id, day, samples):
        start = datetime.combine(day, datetime.min.time()).replace(hour=8)
        records = []
        for second, hr in samples:
            records.append(
                {
                    "activity_id": int(activity_id),
                    "timestamp": start + timedelta(seconds=second),
                    "distance": 3.0 * second,
                    "speed": 3.0,
                    "heart_rate": hr,
                    "cadence": 170,
                }
            )
        self.storage.save_activity_details(records)

    def test_tempo_session_is_not_counted_as_threshold(self):
        chosen = self.seed_blocks([1.0])
        block = chosen[0]
        day = block["load_start"] + timedelta(days=2)
        self.add_run("9101", day, tss=0.0, hr=136.0, duration=1000)
        samples = [(second, 130 if second < 720 else 160) for second in range(0, 1001, 10)]
        self._save_details("9101", day, samples)
        self.db.commit()
        classified = SessionClassifierService(self.db, self.storage).classify_activity(
            self.db.query(Activity).filter(Activity.activity_id == "9101").one(),
            end_date=day,
        )
        self.assertEqual(classified["session_type"], "tempo")
        payload = self.payload()
        matched = next(item for item in payload["blocks"] if item["load_start"] == block["load_start"].isoformat())
        self.assertEqual(matched["threshold_session_count"], 0)

    def test_vo2_session_is_not_counted_as_threshold(self):
        chosen = self.seed_blocks([1.0])
        block = chosen[0]
        day = block["load_start"] + timedelta(days=2)
        self.add_run("9102", day, tss=0.0, hr=150.0, duration=1200)
        activity = self.db.query(Activity).filter(Activity.activity_id == "9102").one()
        activity.total_training_effect = 3.2
        laps = [(1, 176, 180), (2, 125, 120), (3, 177, 180), (4, 124, 120), (5, 178, 180), (6, 123, 120)]
        for lap_number, lap_hr, lap_duration in laps:
            self.db.add(
                ActivityLap(
                    activity_id="9102",
                    lap_number=lap_number,
                    duration=lap_duration,
                    average_heart_rate=lap_hr,
                )
            )
        samples = []
        for second in range(0, 1201, 10):
            phase = (second // 180) % 2
            samples.append((second, 178 if phase == 0 and second < 1080 else 125))
        self._save_details("9102", day, samples)
        self.db.commit()
        classified = SessionClassifierService(self.db, self.storage).classify_activity(
            self.db.query(Activity).filter(Activity.activity_id == "9102").one(),
            end_date=day,
        )
        self.assertEqual(classified["session_type"], "vo2_intervals")
        payload = self.payload()
        matched = next(item for item in payload["blocks"] if item["load_start"] == block["load_start"].isoformat())
        self.assertEqual(matched["threshold_session_count"], 0)

    def test_threshold_after_local_midnight_is_not_used_the_previous_day(self):
        chosen = self.seed_blocks([1.0])
        block = chosen[0]
        day = block["load_start"]
        activity = self.db.query(Activity).filter(Activity.activity_id == "load-0").one()
        activity.average_heart_rate = 160.0
        self.db.add(
            LactateThresholdHistory(
                observed_at=datetime(day.year, day.month, day.day, 23, 30, tzinfo=timezone.utc),
                source="garmin",
                lactate_threshold_heart_rate=150.0,
                lactate_threshold_speed=3.8,
            )
        )
        self.db.commit()
        payload = self.payload()
        matched = next(item for item in payload["blocks"] if item["load_start"] == day.isoformat())
        self.assertEqual(matched["threshold_session_count"], 1)
        self.assertTrue(matched["historical_classification_documented"])

    def test_historical_thresholds_ignore_future_values(self):
        chosen = self.seed_blocks([1.0])
        block = chosen[0]
        day = block["load_start"]
        activity = self.db.query(Activity).filter(Activity.activity_id == "load-0").one()
        activity.average_heart_rate = 160.0
        self.db.add(
            LactateThresholdHistory(
                observed_at=datetime.combine(day + timedelta(days=10), datetime.min.time()).replace(tzinfo=timezone.utc),
                source="garmin",
                lactate_threshold_heart_rate=150.0,
                lactate_threshold_speed=3.8,
            )
        )
        self.db.commit()
        service = SessionClassifierService(self.db, self.storage)
        lt1, lt2 = service.resolve_thresholds(day, include_treadmill=False)
        self.assertEqual(lt2, 170.0)
        self.assertEqual(lt1, 144.0)
        payload = self.payload()
        matched = next(item for item in payload["blocks"] if item["load_start"] == block["load_start"].isoformat())
        self.assertEqual(matched["threshold_session_count"], 1)

    def test_strong_tss_confounding(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        blocks = self.blocks()
        chosen = blocks[-8:]
        for index, (block, change) in enumerate(zip(chosen, changes)):
            for offset in range(3):
                self.add_segment_activity(f"ref-{index}-{offset}", block["reference_start"] + timedelta(days=offset), speed=12.0)
            self.add_run(f"load-{index}", block["load_start"], tss=40.0 * (index + 1), hr=130.0)
            self.add_threshold_sessions(block, index, prefix=f"thr-{index}", tss=40.0)
            for offset in range(3):
                self.add_segment_activity(
                    f"fol-{index}-{offset}",
                    block["follow_start"] + timedelta(days=offset),
                    speed=12.0 * (1 + change / 100.0),
                )
        self.cover()
        payload = self.payload()
        self.assertGreaterEqual(abs(payload["load_confounding"]["spearman_rho"]), 0.7)
        self.assertIn("HIGH_LOAD_CONFOUNDING_RISK", payload["quality_reasons"])

    def test_unstable_leave_one_out(self):
        changes = [0, 1, 4, 7, 6, 5, 3, 2]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.add_threshold_sessions(block, index, prefix=f"thr-{index}")
        self.db.commit()
        payload = self.payload()
        self.assertEqual(payload["correlation"]["status"], "VALID")
        self.assertFalse(payload["correlation"]["direction_stable"])

    def test_blocks_and_speed_change_match_load_speed_response(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.add_threshold_sessions(block, index % 3, prefix=f"thr-{index}")
        self.db.commit()
        baseline = load_speed_response(self.db, AS_OF, 24, 150)
        payload = self.payload()
        self.assertEqual(len(payload["blocks"]), len(baseline["blocks"]))
        for left, right in zip(payload["blocks"], baseline["blocks"]):
            for key in (
                "start_date",
                "end_date",
                "reference_start",
                "reference_end",
                "load_start",
                "load_end",
                "follow_start",
                "follow_end",
                "speed_change_pct",
                "speed_before_kmh",
                "speed_after_kmh",
                "average_weekly_tss",
                "valid",
            ):
                self.assertEqual(left[key], right[key])

    def test_existing_tss_results_are_unchanged(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        loads_tss = [20, 30, 40, 50, 60, 70, 80, 90]
        blocks = self.blocks()[-8:]
        for index, (block, change, load) in enumerate(zip(blocks, changes, loads_tss)):
            for offset in range(3):
                self.add_segment_activity(f"ref-{index}-{offset}", block["reference_start"] + timedelta(days=offset), speed=12.0)
            self.add_run(f"load-{index}", block["load_start"], tss=float(load) * 4, hr=130.0)
            for offset in range(3):
                self.add_segment_activity(
                    f"fol-{index}-{offset}",
                    block["follow_start"] + timedelta(days=offset),
                    speed=12.0 * (1 + change / 100.0),
                )
        self.cover()
        before = load_speed_response(self.db, AS_OF, 24, 150)
        self.payload()
        after = load_speed_response(self.db, AS_OF, 24, 150)
        self.assertEqual(before["correlation"], after["correlation"])
        self.assertEqual(before["valid_block_count"], after["valid_block_count"])
        self.assertGreater(before["correlation"]["spearman_rho"], 0.99)

    def test_no_n_plus_one_lap_queries(self):
        changes = [0.5, 1.0, 1.5, 2.0]
        chosen = self.seed_blocks(changes)
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        self.payload()
        short = sum(1 for statement in statements if "activity_laps" in statement.lower())
        statements.clear()
        for index, block in enumerate(chosen):
            for offset in range(6):
                self.add_run(f"extra-{index}-{offset}", block["load_start"] + timedelta(days=2 + offset), tss=0.0, hr=130.0)
        self.db.commit()
        statements.clear()
        before_changes = self.db.connection().connection.total_changes
        self.payload()
        long = sum(1 for statement in statements if "activity_laps" in statement.lower())
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(self.db.connection().connection.total_changes, before_changes)
        self.assertLessEqual(short, 2)
        self.assertEqual(short, long)

    def test_api_defaults(self):
        self.seed_blocks([1.0])
        from app.dependencies import get_data_storage, get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_data_storage] = lambda: self.storage
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)
        response = client.get(
            "/api/analysis/personal/threshold-speed-response",
            params={"as_of_date": AS_OF.isoformat(), "months": 24},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["target_hr_bpm"], 150.0)
        self.assertIn("limitations", body)
        baseline = client.get(
            "/api/analysis/personal/load-speed-response",
            params={"as_of_date": AS_OF.isoformat(), "months": 24},
        )
        self.assertEqual(baseline.status_code, 200)
        self.assertIn("correlation", baseline.json())


if __name__ == "__main__":
    unittest.main()
