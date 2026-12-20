"""Sammenheng mellom rolig løpsvolum og fart ved samme puls."""

from __future__ import annotations

import math
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.database.models.lactate_threshold_history import LactateThresholdHistory
from app.services.activity_coverage import record_coverage
from app.services.classified_session_basis import validated_duration_minutes
from app.services.easy_volume_speed_response_service import easy_volume_speed_response
from app.services.load_speed_response_service import analysis_blocks, history_window, load_speed_response
from app.services.session_classifier_service import SessionClassifierService
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from app.services.threshold_speed_response_service import threshold_speed_response
from app.services.vo2_speed_response_service import vo2_speed_response
from app.storage import DataStorage
from tests.sqlite_test_utils import make_memory_engine


AS_OF = date(2026, 12, 20)
LT2 = 170.0


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class EasyVolumeSpeedResponseTests(unittest.TestCase):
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
        self.next_id = 40000

    def add_run(self, activity_id, day, *, tss=40.0, hr=130.0, duration=3600, name=None, te=None):
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=name or str(activity_id),
                start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_start_date=day,
                activity_type=self.running,
                duration=duration,
                distance=10000,
                average_heart_rate=hr,
                total_training_effect=te,
                temperature=8.0,
                weather_source="met_frost",
                original_tss=tss,
            )
        )
        self.db.flush()

    def add_segment_activity(self, activity_id, day, *, speed, hr=150.0):
        self.add_run(activity_id, day, hr=hr)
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
        self.db.flush()
        self.db.add(
            SteadyRunningSegmentRecord(
                activity_id=str(activity_id),
                segment_index=0,
                start_timestamp="t0",
                end_timestamp="t1",
                start_offset_seconds=120,
                end_offset_seconds=420,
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
        chosen = self.blocks(months)[-len(changes) :]
        for index, (block, change) in enumerate(zip(chosen, changes)):
            for offset in range(3):
                self.add_segment_activity(
                    f"ref-{index}-{offset}",
                    block["reference_start"] + timedelta(days=offset),
                    speed=12.0,
                )
            self.add_run(f"load-{index}", block["load_start"], tss=load_tss, hr=160.0)
            for offset in range(3):
                self.add_segment_activity(
                    f"fol-{index}-{offset}",
                    block["follow_start"] + timedelta(days=offset),
                    speed=12.0 * (1 + change / 100.0),
                )
        self.cover(months)
        return chosen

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

    def _next(self):
        activity_id = str(self.next_id)
        self.next_id += 1
        return activity_id

    def add_constant_hr_run(self, day, *, hr, duration, te, tss=0.0):
        activity_id = self._next()
        self.add_run(activity_id, day, tss=tss, hr=hr, duration=duration, te=te)
        self._save_details(activity_id, day, [(second, hr) for second in range(0, duration + 1, 30)])
        return activity_id

    def add_easy(self, day, *, minutes=60, tss=0.0):
        return self.add_constant_hr_run(day, hr=130.0, duration=int(minutes * 60), te=2.8, tss=tss)

    def add_recovery(self, day, *, minutes=40, tss=0.0):
        return self.add_constant_hr_run(day, hr=118.0, duration=int(minutes * 60), te=1.8, tss=tss)

    def add_long(self, day, *, minutes=90, tss=0.0):
        return self.add_constant_hr_run(day, hr=130.0, duration=int(minutes * 60), te=3.0, tss=tss)

    def classify(self, activity_id, day):
        activity = self.db.query(Activity).filter(Activity.activity_id == str(activity_id)).one()
        return SessionClassifierService(self.db, self.storage).classify_activity(
            activity,
            end_date=day,
            lt1_hr=144.0,
            lt2_hr=170.0,
        )

    def payload(self):
        return easy_volume_speed_response(self.db, AS_OF, 24, 150, self.storage)

    def matched(self, payload, block):
        return next(item for item in payload["blocks"] if item["load_start"] == block["load_start"].isoformat())

    def test_duration_validator_rejects_invalid_values(self):
        self.assertIsNone(validated_duration_minutes(None))
        self.assertIsNone(validated_duration_minutes(float("nan")))
        self.assertIsNone(validated_duration_minutes(float("inf")))
        self.assertIsNone(validated_duration_minutes(float("-inf")))
        self.assertIsNone(validated_duration_minutes(-30))
        self.assertIsNone(validated_duration_minutes(0))
        self.assertIsNone(validated_duration_minutes("ukjent"))
        self.assertEqual(validated_duration_minutes(3600), 60.0)

    def test_easy_recovery_and_long_minutes_are_summed_once(self):
        chosen = self.seed_blocks([1.0])
        day = chosen[0]["load_start"] + timedelta(days=2)
        recovery_id = self.add_recovery(day, minutes=40)
        easy_id = self.add_easy(day + timedelta(days=1), minutes=50)
        long_id = self.add_long(day + timedelta(days=2), minutes=90)
        self.db.commit()
        self.assertEqual(self.classify(recovery_id, day)["session_type"], "recovery_run")
        self.assertEqual(self.classify(easy_id, day + timedelta(days=1))["session_type"], "easy_aerobic")
        self.assertEqual(self.classify(long_id, day + timedelta(days=2))["session_type"], "long_aerobic")
        block = self.matched(self.payload(), chosen[0])
        self.assertEqual(block["recovery_run_minutes"], 40.0)
        self.assertEqual(block["easy_aerobic_minutes"], 50.0)
        self.assertEqual(block["long_aerobic_minutes"], 90.0)
        self.assertEqual(block["easy_session_minutes"], 180.0)
        self.assertEqual(block["long_aerobic_session_count"], 1)
        self.assertEqual(block["longest_aerobic_run_minutes"], 90.0)
        self.assertEqual(block["easy_session_minutes_per_week"], 45.0)
        self.assertAlmostEqual(block["easy_session_share_pct"], 100.0 * 180.0 / block["total_running_minutes"])

    def test_steady_and_tempo_are_excluded_from_easy_volume(self):
        chosen = self.seed_blocks([1.0])
        day = chosen[0]["load_start"] + timedelta(days=2)
        tempo_id = self._next()
        self.add_run(tempo_id, day, tss=0.0, hr=136.0, duration=1000)
        self._save_details(tempo_id, day, [(second, 130 if second < 720 else 160) for second in range(0, 1001, 10)])
        self.db.commit()
        self.assertEqual(self.classify(tempo_id, day)["session_type"], "tempo")
        block = self.matched(self.payload(), chosen[0])
        self.assertEqual(block["easy_session_minutes"], 0.0)
        self.assertEqual(block["threshold_session_count"], 1)

    def test_steady_classification_is_not_counted_as_easy(self):
        from app.services.easy_volume_speed_response_service import EASY_SESSION_TYPES, _minutes

        rows = [
            {
                "classified": True,
                "session_type": "steady",
                "duration_valid": True,
                "validated_duration_minutes": 55.0,
            },
            {
                "classified": True,
                "session_type": "easy_aerobic",
                "duration_valid": True,
                "validated_duration_minutes": 40.0,
            },
        ]
        self.assertNotIn("steady", EASY_SESSION_TYPES)
        self.assertEqual(_minutes(rows, "steady"), 55.0)
        self.assertEqual(sum(_minutes(rows, session_type) for session_type in EASY_SESSION_TYPES), 40.0)

    def test_missing_zero_negative_and_infinite_duration_are_not_zero(self):
        chosen = self.seed_blocks([1.0])
        block = chosen[0]
        day = block["load_start"] + timedelta(days=2)
        missing_id = self.add_easy(day, minutes=30)
        zero_id = self.add_easy(day + timedelta(days=1), minutes=30)
        negative_id = self.add_easy(day + timedelta(days=2), minutes=30)
        infinite_id = self.add_easy(day + timedelta(days=3), minutes=30)
        self.db.query(Activity).filter(Activity.activity_id == missing_id).one().duration = None
        self.db.query(Activity).filter(Activity.activity_id == zero_id).one().duration = 0
        self.db.query(Activity).filter(Activity.activity_id == negative_id).one().duration = -120
        self.db.query(Activity).filter(Activity.activity_id == infinite_id).one().duration = math.inf
        self.db.commit()
        payload = self.payload()
        matched = self.matched(payload, block)
        self.assertGreaterEqual(matched["missing_duration_activity_count"], 4)
        self.assertIsNone(matched["total_running_minutes"])
        self.assertIsNone(matched["easy_session_minutes_per_week"])
        self.assertIn("INVALID_OR_MISSING_DURATION", matched["easy_volume_exclusion_reasons"])
        self.assertFalse(matched["easy_volume_valid"])
        self.assertEqual(matched["easy_session_minutes"], 0.0)
        self.assertIsNone(matched["easy_session_share_pct"])

    def test_no_easy_sessions_is_not_missing_classification(self):
        self.seed_blocks([0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0])
        payload = self.payload()
        valid = [block for block in payload["blocks"] if block["easy_volume_valid"]]
        self.assertEqual(len(valid), 8)
        self.assertTrue(all(block["easy_session_minutes"] == 0.0 for block in valid))
        self.assertNotIn("MISSING_CLASSIFICATION", payload["exclusion_counts"])
        self.assertEqual(payload["status"], "INSUFFICIENT_DATA")

    def test_no_long_runs_does_not_invalidate_primary_analysis(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.add_easy(block["load_start"] + timedelta(days=2), minutes=20 + index * 5)
        self.db.commit()
        payload = self.payload()
        self.assertEqual(payload["correlation"]["status"], "VALID")
        self.assertTrue(
            all(block["long_aerobic_minutes"] == 0.0 for block in payload["blocks"] if block["easy_volume_valid"])
        )
        self.assertEqual(payload["long_aerobic_correlation"]["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_LONG_AEROBIC_LEVELS", payload["long_aerobic_correlation"]["quality_reasons"])
        self.assertTrue(all(block["long_aerobic_session_count"] == 0 for block in payload["blocks"] if block["easy_volume_valid"]))

    def test_unclassified_long_run_affects_duration_coverage_more_than_activity_coverage(self):
        chosen = self.seed_blocks([1.0])
        day = chosen[0]["load_start"] + timedelta(days=1)
        for offset in range(8):
            self.add_easy(day + timedelta(days=offset), minutes=10)
        unknown_id = self._next()
        self.add_run(unknown_id, day + timedelta(days=9), tss=0.0, hr=None, duration=7200)
        self.db.commit()
        block = self.matched(self.payload(), chosen[0])
        self.assertGreaterEqual(block["classification_coverage_pct"], 80.0)
        self.assertLess(block["classified_duration_coverage_pct"], 80.0)
        self.assertIn("INSUFFICIENT_CLASSIFIED_DURATION_COVERAGE", block["easy_volume_exclusion_reasons"])
        self.assertFalse(block["easy_volume_valid"])
        self.assertTrue(block["possible_easy_volume_underestimate"])

    def test_constant_easy_volume(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.seed_blocks(changes)
        for block in chosen:
            self.add_easy(block["load_start"] + timedelta(days=2), minutes=40)
        self.db.commit()
        payload = self.payload()
        self.assertEqual(payload["valid_block_count"], 8)
        self.assertEqual(payload["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_EASY_VOLUME_LEVELS", payload["correlation"]["quality_reasons"])

    def test_positive_and_negative_association(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.add_easy(block["load_start"] + timedelta(days=2), minutes=30 + index * 10)
        self.db.commit()
        positive = self.payload()
        self.assertEqual(positive["correlation"]["status"], "VALID")
        self.assertGreater(positive["correlation"]["spearman_rho"], 0.99)
        self.assertTrue(positive["correlation"]["direction_stable"])

    def test_negative_association(self):
        changes = [4.0, 3.5, 3.0, 2.5, 2.0, 1.5, 1.0, 0.5]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.add_easy(block["load_start"] + timedelta(days=2), minutes=30 + index * 10)
        self.db.commit()
        self.assertLess(self.payload()["correlation"]["spearman_rho"], -0.99)

    def test_strong_tss_confounding(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.blocks()[-8:]
        for index, (block, change) in enumerate(zip(chosen, changes)):
            for offset in range(3):
                self.add_segment_activity(f"ref-{index}-{offset}", block["reference_start"] + timedelta(days=offset), speed=12.0)
            self.add_run(f"load-{index}", block["load_start"], tss=20.0, hr=160.0)
            self.add_easy(block["load_start"] + timedelta(days=2), minutes=30 + index * 15, tss=20.0 + index * 20.0)
            for offset in range(3):
                self.add_segment_activity(
                    f"fol-{index}-{offset}",
                    block["follow_start"] + timedelta(days=offset),
                    speed=12.0 * (1 + change / 100.0),
                )
        self.cover()
        payload = self.payload()
        self.assertGreaterEqual(abs(payload["associations"]["average_weekly_tss"]["spearman_rho"]), 0.7)
        self.assertIn("HIGH_LOAD_CONFOUNDING_RISK", payload["quality_reasons"])

    def test_unstable_leave_one_out(self):
        changes = [0, 1, 4, 7, 6, 5, 3, 2]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.add_easy(block["load_start"] + timedelta(days=2), minutes=30 + index * 10)
        self.db.commit()
        payload = self.payload()
        self.assertEqual(payload["correlation"]["status"], "VALID")
        self.assertFalse(payload["correlation"]["direction_stable"])

    def test_future_threshold_after_local_midnight_is_ignored(self):
        chosen = self.seed_blocks([1.0])
        day = chosen[0]["load_start"] + timedelta(days=2)
        activity_id = self.add_constant_hr_run(day, hr=132.0, duration=3600, te=2.8)
        self.db.add(
            LactateThresholdHistory(
                observed_at=datetime(day.year, day.month, day.day, 23, 30, tzinfo=timezone.utc),
                source="garmin",
                lactate_threshold_heart_rate=150.0,
            )
        )
        self.db.commit()
        under_old = self.classify(activity_id, day)
        under_future = SessionClassifierService(self.db, self.storage).classify_activity(
            self.db.query(Activity).filter(Activity.activity_id == activity_id).one(),
            end_date=day,
            lt1_hr=128.0,
            lt2_hr=150.0,
        )
        self.assertEqual(under_old["session_type"], "easy_aerobic")
        self.assertNotEqual(under_future["session_type"], "easy_aerobic")
        block = self.matched(self.payload(), chosen[0])
        self.assertEqual(block["easy_aerobic_minutes"], 60.0)

    def test_blocks_and_speed_change_match_existing_analyses(self):
        chosen = self.seed_blocks([0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0])
        for index, block in enumerate(chosen):
            self.add_easy(block["load_start"] + timedelta(days=2), minutes=30 + index * 5)
        self.db.commit()
        threshold = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage)
        vo2 = vo2_speed_response(self.db, AS_OF, 24, 150, self.storage)
        load = load_speed_response(self.db, AS_OF, 24, 150)
        payload = self.payload()
        self.assertEqual(len(payload["blocks"]), len(threshold["blocks"]))
        for easy, threshold_block, vo2_block, load_block in zip(
            payload["blocks"], threshold["blocks"], vo2["blocks"], load["blocks"]
        ):
            for key in ("load_start", "load_end", "speed_change_pct", "average_weekly_tss"):
                self.assertEqual(easy[key], threshold_block[key])
                self.assertEqual(easy[key], vo2_block[key])
                self.assertEqual(easy[key], load_block[key])

    def test_existing_response_analyses_are_unchanged(self):
        self.seed_blocks([0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0])
        threshold_before = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage)
        vo2_before = vo2_speed_response(self.db, AS_OF, 24, 150, self.storage)
        load_before = load_speed_response(self.db, AS_OF, 24, 150)
        self.payload()
        self.assertEqual(threshold_before, threshold_speed_response(self.db, AS_OF, 24, 150, self.storage))
        self.assertEqual(vo2_before, vo2_speed_response(self.db, AS_OF, 24, 150, self.storage))
        self.assertEqual(load_before["correlation"], load_speed_response(self.db, AS_OF, 24, 150)["correlation"])

    def test_no_n_plus_one_lap_queries(self):
        chosen = self.seed_blocks([0.5, 1.0, 1.5, 2.0])
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        self.payload()
        short = sum(1 for statement in statements if "activity_laps" in statement.lower())
        event.remove(self.engine, "before_cursor_execute", capture)
        for index, block in enumerate(chosen):
            for offset in range(4):
                self.add_run(f"extra-{index}-{offset}", block["load_start"] + timedelta(days=3 + offset), tss=0.0, hr=160.0)
        self.db.commit()
        statements.clear()
        event.listen(self.engine, "before_cursor_execute", capture)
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
            "/api/analysis/personal/easy-volume-speed-response",
            params={"as_of_date": AS_OF.isoformat(), "months": 24},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["target_hr_bpm"], 150.0)
        vo2 = client.get(
            "/api/analysis/personal/vo2-speed-response",
            params={"as_of_date": AS_OF.isoformat(), "months": 24},
        )
        self.assertEqual(vo2.status_code, 200)
        self.assertIn("vo2_session_count", vo2.json())


if __name__ == "__main__":
    unittest.main()
