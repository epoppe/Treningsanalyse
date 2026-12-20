"""Sammenheng mellom klassifiserte VO2-intervalløkter og fart ved samme puls."""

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
from app.services.vo2_speed_response_service import vo2_speed_response
from app.storage import DataStorage
from tests.sqlite_test_utils import make_memory_engine


AS_OF = date(2026, 12, 20)
LT2 = 170.0


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class Vo2SpeedResponseTests(unittest.TestCase):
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
        self.next_id = 30000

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
            self.add_run(f"load-{index}", block["load_start"], tss=load_tss, hr=130.0)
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

    def add_vo2_session(self, day, *, tss=0.0):
        activity_id = str(self.next_id)
        self.next_id += 1
        self.add_run(activity_id, day, tss=tss, hr=150.0, duration=1200, te=3.2)
        laps = [(1, 176, 180), (2, 125, 120), (3, 177, 180), (4, 124, 120), (5, 178, 180), (6, 123, 120)]
        for lap_number, lap_hr, lap_duration in laps:
            self.db.add(
                ActivityLap(
                    activity_id=activity_id,
                    lap_number=lap_number,
                    duration=lap_duration,
                    average_heart_rate=lap_hr,
                )
            )
        samples = []
        for second in range(0, 1201, 10):
            phase = (second // 180) % 2
            samples.append((second, 178 if phase == 0 and second < 1080 else 125))
        self._save_details(activity_id, day, samples)
        return activity_id

    def add_vo2_sessions(self, block, count, *, tss=0.0):
        for offset in range(count):
            self.add_vo2_session(block["load_start"] + timedelta(days=1 + offset), tss=tss)

    def payload(self):
        return vo2_speed_response(self.db, AS_OF, 24, 150, self.storage)

    def matched(self, payload, block):
        return next(item for item in payload["blocks"] if item["load_start"] == block["load_start"].isoformat())

    def test_classified_vo2_session_is_counted_once(self):
        chosen = self.seed_blocks([1.0])
        activity_id = self.add_vo2_session(chosen[0]["load_start"] + timedelta(days=2))
        self.db.commit()
        classified = SessionClassifierService(self.db, self.storage).classify_activity(
            self.db.query(Activity).filter(Activity.activity_id == activity_id).one(),
            end_date=chosen[0]["load_start"] + timedelta(days=2),
            lt1_hr=144.0,
            lt2_hr=170.0,
        )
        self.assertEqual(classified["session_type"], "vo2_intervals")
        block = self.matched(self.payload(), chosen[0])
        self.assertEqual(block["vo2_session_count"], 1)
        diagnostic = next(row for row in block["classification_diagnostics"] if row["activity_id"] == activity_id)
        self.assertEqual(diagnostic["session_type"], "vo2_intervals")
        self.assertIsNotNone(diagnostic["classification_confidence"])
        self.assertTrue(diagnostic["classification_evidence"])
        self.assertGreaterEqual(diagnostic["detected_work_repeats"], 3)
        self.assertGreaterEqual(diagnostic["candidate_work_laps"], 3)
        self.assertGreaterEqual(diagnostic["detected_recovery_segments"], 2)
        self.assertIn(diagnostic["interval_structure_quality"], {"STRONG", "MODERATE"})
        self.assertEqual(diagnostic["interval_intensity_class"], "HIGH_INTENSITY")
        self.assertTrue(diagnostic["interval_structure_flags"])
        self.assertTrue(diagnostic["lap_data_available"])
        self.assertTrue(diagnostic["historical_thresholds_available"])

    def test_multiple_work_repeats_count_as_one_session(self):
        chosen = self.seed_blocks([1.0])
        self.add_vo2_session(chosen[0]["load_start"] + timedelta(days=2))
        self.db.commit()
        block = self.matched(self.payload(), chosen[0])
        self.assertEqual(block["vo2_session_count"], 1)

    def test_threshold_session_is_not_counted_as_vo2(self):
        chosen = self.seed_blocks([1.0])
        self.add_run("load-threshold", chosen[0]["load_start"] + timedelta(days=2), tss=0.0, hr=160.0)
        self.db.commit()
        block = self.matched(self.payload(), chosen[0])
        self.assertEqual(block["threshold_session_count"], 1)
        self.assertEqual(block["vo2_session_count"], 0)

    def test_tempo_session_is_not_counted_as_vo2(self):
        chosen = self.seed_blocks([1.0])
        day = chosen[0]["load_start"] + timedelta(days=2)
        self.add_run("9101", day, tss=0.0, hr=136.0, duration=1000)
        self._save_details("9101", day, [(second, 130 if second < 720 else 160) for second in range(0, 1001, 10)])
        self.db.commit()
        classified = SessionClassifierService(self.db, self.storage).classify_activity(
            self.db.query(Activity).filter(Activity.activity_id == "9101").one(),
            end_date=day,
            lt1_hr=144.0,
            lt2_hr=170.0,
        )
        self.assertEqual(classified["session_type"], "tempo")
        self.assertEqual(self.matched(self.payload(), chosen[0])["vo2_session_count"], 0)

    def test_missing_lap_data_is_not_counted_as_vo2(self):
        chosen = self.seed_blocks([1.0])
        self.db.commit()
        block = self.matched(self.payload(), chosen[0])
        diagnostic = block["classification_diagnostics"][0]
        self.assertFalse(diagnostic["lap_data_available"])
        self.assertEqual(diagnostic["detected_work_repeats"], 0)
        self.assertEqual(block["vo2_session_count"], 0)

    def test_missing_historical_thresholds(self):
        self.seed_blocks([1.0] * 8)
        self.db.query(LactateThresholdHistory).delete()
        self.db.commit()
        payload = self.payload()
        self.assertEqual(payload["valid_block_count"], 0)
        self.assertGreaterEqual(payload["exclusion_counts"].get("MISSING_HISTORICAL_THRESHOLDS", 0), 8)
        diagnostic = next(block for block in payload["blocks"] if block["running_activity_count"])["classification_diagnostics"][0]
        self.assertFalse(diagnostic["historical_thresholds_available"])
        self.assertIsNone(diagnostic["classification_confidence"])
        self.assertIsNone(diagnostic["detected_work_repeats"])

    def test_no_vo2_sessions_is_not_missing_classification(self):
        self.seed_blocks([0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0])
        payload = self.payload()
        valid = [block for block in payload["blocks"] if block["vo2_valid"]]
        self.assertEqual(len(valid), 8)
        self.assertTrue(all(block["vo2_session_count"] == 0 for block in valid))
        self.assertNotIn("MISSING_CLASSIFICATION", payload["exclusion_counts"])
        self.assertEqual(payload["status"], "INSUFFICIENT_DATA")

    def test_constant_vo2_count(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.seed_blocks(changes)
        for block in chosen:
            self.add_vo2_sessions(block, 1)
        self.db.commit()
        payload = self.payload()
        self.assertEqual(payload["valid_block_count"], 8)
        self.assertEqual(payload["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_VO2_LEVELS", payload["correlation"]["quality_reasons"])

    def test_insufficient_speed_variation(self):
        chosen = self.seed_blocks([1.5] * 8)
        for index, block in enumerate(chosen):
            self.add_vo2_sessions(block, index)
        self.db.commit()
        payload = self.payload()
        self.assertEqual(payload["status"], "INSUFFICIENT_DATA")
        self.assertIn("NO_SPEED_CHANGE_VARIATION", payload["correlation"]["quality_reasons"])

    def test_positive_association(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.add_vo2_sessions(block, index)
        self.db.commit()
        payload = self.payload()
        self.assertEqual(payload["correlation"]["status"], "VALID")
        self.assertGreater(payload["correlation"]["spearman_rho"], 0.99)
        self.assertTrue(payload["correlation"]["direction_stable"])

    def test_negative_association(self):
        changes = [4.0, 3.5, 3.0, 2.5, 2.0, 1.5, 1.0, 0.5]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.add_vo2_sessions(block, index)
        self.db.commit()
        self.assertLess(self.payload()["correlation"]["spearman_rho"], -0.99)

    def test_strong_tss_confounding(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.blocks()[-8:]
        for index, (block, change) in enumerate(zip(chosen, changes)):
            for offset in range(3):
                self.add_segment_activity(f"ref-{index}-{offset}", block["reference_start"] + timedelta(days=offset), speed=12.0)
            self.add_run(f"load-{index}", block["load_start"], tss=40.0, hr=130.0)
            self.add_vo2_sessions(block, index, tss=40.0)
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

    def test_strong_threshold_confounding(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.add_vo2_sessions(block, index)
            for offset in range(index):
                self.add_run(
                    f"thr-{index}-{offset}",
                    block["load_start"] + timedelta(days=10 + offset),
                    tss=0.0,
                    hr=160.0,
                )
        self.db.commit()
        payload = self.payload()
        self.assertGreaterEqual(abs(payload["threshold_confounding"]["spearman_rho"]), 0.7)
        self.assertIn("HIGH_THRESHOLD_CONFOUNDING_RISK", payload["quality_reasons"])

    def test_constant_threshold_count_is_not_zero_correlation(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.add_vo2_sessions(block, index)
            self.add_run(f"thr-{index}", block["load_start"] + timedelta(days=12), tss=0.0, hr=160.0)
        self.db.commit()
        payload = self.payload()
        self.assertIsNone(payload["threshold_confounding"]["spearman_rho"])
        self.assertEqual(payload["threshold_confounding"]["status"], "INSUFFICIENT_DATA")
        self.assertIn("NO_OUTCOME_VARIATION", payload["threshold_confounding"]["quality_reasons"])
        self.assertNotIn("HIGH_THRESHOLD_CONFOUNDING_RISK", payload["quality_reasons"])

    def test_unstable_leave_one_out(self):
        changes = [0, 1, 4, 7, 6, 5, 3, 2]
        chosen = self.seed_blocks(changes)
        for index, block in enumerate(chosen):
            self.add_vo2_sessions(block, index)
        self.db.commit()
        payload = self.payload()
        self.assertEqual(payload["correlation"]["status"], "VALID")
        self.assertFalse(payload["correlation"]["direction_stable"])

    def _add_low_hr_interval_laps(self, activity_id, day):
        self.add_run(activity_id, day, tss=0.0, hr=128.0, duration=1800, te=3.2)
        laps = [(1, 156, 180), (2, 128, 120), (3, 157, 180), (4, 127, 120), (5, 158, 180), (6, 126, 120)]
        for lap_number, lap_hr, lap_duration in laps:
            self.db.add(
                ActivityLap(
                    activity_id=str(activity_id),
                    lap_number=lap_number,
                    duration=lap_duration,
                    average_heart_rate=lap_hr,
                )
            )
        samples = []
        for second in range(0, 1801, 10):
            samples.append((second, 157 if (second // 180) % 2 == 0 and second < 1080 else 120))
        self._save_details(activity_id, day, samples)

    def test_future_threshold_after_local_midnight_is_ignored(self):
        chosen = self.seed_blocks([1.0])
        day = chosen[0]["load_start"] + timedelta(days=2)
        self._add_low_hr_interval_laps("9201", day)
        self.db.add(
            LactateThresholdHistory(
                observed_at=datetime(day.year, day.month, day.day, 23, 30, tzinfo=timezone.utc),
                source="garmin",
                lactate_threshold_heart_rate=150.0,
            )
        )
        self.db.commit()
        under_old = SessionClassifierService(self.db, self.storage).classify_activity(
            self.db.query(Activity).filter(Activity.activity_id == "9201").one(),
            end_date=day,
            lt1_hr=144.0,
            lt2_hr=170.0,
        )
        under_future = SessionClassifierService(self.db, self.storage).classify_activity(
            self.db.query(Activity).filter(Activity.activity_id == "9201").one(),
            end_date=day,
            lt1_hr=128.0,
            lt2_hr=150.0,
        )
        self.assertNotEqual(under_old["session_type"], "vo2_intervals")
        self.assertEqual(under_future["session_type"], "vo2_intervals")
        block = self.matched(self.payload(), chosen[0])
        diagnostic = next(row for row in block["classification_diagnostics"] if row["activity_id"] == "9201")
        self.assertGreaterEqual(diagnostic["detected_work_repeats"], 3)
        self.assertNotEqual(diagnostic["session_type"], "vo2_intervals")
        self.assertNotEqual(diagnostic["interval_intensity_class"], "HIGH_INTENSITY")
        self.assertEqual(block["vo2_session_count"], 0)

    def test_threshold_observed_after_local_midnight_is_missing_the_same_day(self):
        chosen = self.seed_blocks([1.0])
        self.db.query(LactateThresholdHistory).delete()
        day = chosen[0]["load_start"]
        self.add_vo2_session(day)
        self.db.add(
            LactateThresholdHistory(
                observed_at=datetime(day.year, day.month, day.day, 23, 30, tzinfo=timezone.utc),
                source="garmin",
                lactate_threshold_heart_rate=170.0,
            )
        )
        self.db.commit()
        payload = self.payload()
        block = self.matched(payload, chosen[0])
        self.assertEqual(block["vo2_session_count"], 0)
        self.assertIn("MISSING_HISTORICAL_THRESHOLDS", block["vo2_exclusion_reasons"])
        diagnostic = next(row for row in block["classification_diagnostics"] if row["activity_id"] == "30000")
        self.assertFalse(diagnostic["historical_thresholds_available"])
        self.assertIsNone(diagnostic["classification_confidence"])
        self.assertIsNone(diagnostic["detected_work_repeats"])

    def test_blocks_and_speed_change_match_threshold_analysis(self):
        chosen = self.seed_blocks([0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0])
        for index, block in enumerate(chosen):
            self.add_vo2_sessions(block, index % 3)
        self.db.commit()
        threshold = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage)
        payload = self.payload()
        self.assertEqual(len(payload["blocks"]), len(threshold["blocks"]))
        for left, right in zip(payload["blocks"], threshold["blocks"]):
            for key in (
                "load_start",
                "load_end",
                "speed_change_pct",
                "speed_before_kmh",
                "speed_after_kmh",
                "average_weekly_tss",
                "running_activity_count",
                "classification_coverage_pct",
                "threshold_session_count",
            ):
                self.assertEqual(left[key], right[key])

    def test_existing_threshold_and_tss_results_are_unchanged(self):
        chosen = self.seed_blocks([0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0])
        for index, block in enumerate(chosen):
            self.add_run(f"thr-{index}", block["load_start"] + timedelta(days=2), tss=0.0, hr=160.0)
        self.db.commit()
        threshold_before = threshold_speed_response(self.db, AS_OF, 24, 150, self.storage)
        load_before = load_speed_response(self.db, AS_OF, 24, 150)
        self.payload()
        self.assertEqual(threshold_before, threshold_speed_response(self.db, AS_OF, 24, 150, self.storage))
        self.assertEqual(load_before["correlation"], load_speed_response(self.db, AS_OF, 24, 150)["correlation"])

    def test_no_n_plus_one_lap_queries(self):
        chosen = self.seed_blocks([0.5, 1.0, 1.5, 2.0])
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        self.payload()
        short = sum(1 for statement in statements if "activity_laps" in statement.lower())
        statements.clear()
        for index, block in enumerate(chosen):
            for offset in range(4):
                self.add_run(f"extra-{index}-{offset}", block["load_start"] + timedelta(days=3 + offset), tss=0.0, hr=130.0)
        self.db.commit()
        statements.clear()
        before_changes = self.db.connection().connection.total_changes
        self.payload()
        long = sum(1 for statement in statements if "activity_laps" in statement.lower())
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(self.db.connection().connection.total_changes, before_changes)
        self.assertLessEqual(short, 2)
        self.assertEqual(short, long)

    def _classify_fixture(self, activity_id, day):
        activity = self.db.query(Activity).filter(Activity.activity_id == str(activity_id)).one()
        service = SessionClassifierService(self.db, self.storage)
        result = service.classify_activity(activity, end_date=day, lt1_hr=144.0, lt2_hr=170.0)
        structure = service._interval_structure(activity, 144.0, 170.0)
        return result, structure

    def test_automatic_kilometre_laps_at_easy_heart_rate_are_not_work_repeats(self):
        day = date(2026, 6, 1)
        self.add_run("4101", day, hr=135.0, duration=3000, te=2.5)
        for lap_number in range(1, 11):
            self.db.add(
                ActivityLap(
                    activity_id="4101",
                    lap_number=lap_number,
                    duration=300,
                    distance=1000,
                    average_heart_rate=135,
                )
            )
        self._save_details("4101", day, [(second, 135) for second in range(0, 3001, 10)])
        self.db.commit()
        result, structure = self._classify_fixture("4101", day)
        self.assertEqual(structure["work_repeats"], 0)
        self.assertNotEqual(result["session_type"], "vo2_intervals")

    def test_automatic_kilometre_laps_at_threshold_heart_rate_trigger_work_repeats(self):
        day = date(2026, 6, 1)
        self.add_run("4102", day, hr=160.0, duration=3000, te=3.5)
        for lap_number in range(1, 11):
            self.db.add(
                ActivityLap(
                    activity_id="4102",
                    lap_number=lap_number,
                    duration=300,
                    distance=1000,
                    average_heart_rate=160,
                )
            )
        self._save_details("4102", day, [(second, 160) for second in range(0, 3001, 10)])
        self.db.commit()
        result, structure = self._classify_fixture("4102", day)
        self.assertGreaterEqual(structure["candidate_work_laps"], 3)
        self.assertEqual(structure["work_repeats"], 1)
        self.assertEqual(structure["interval_structure_quality"], "WEAK")
        self.assertIn("NO_RECOVERY_PATTERN", structure["interval_structure_flags"])
        self.assertNotEqual(result["session_type"], "vo2_intervals")

    def test_threshold_intervals_are_not_classified_as_vo2(self):
        day = date(2026, 6, 1)
        self.add_run("4103", day, hr=148.0, duration=1800, te=3.4)
        laps = [(1, 160, 180), (2, 130, 120), (3, 161, 180), (4, 128, 120), (5, 162, 180), (6, 129, 120)]
        for lap_number, lap_hr, lap_duration in laps:
            self.db.add(
                ActivityLap(
                    activity_id="4103",
                    lap_number=lap_number,
                    duration=lap_duration,
                    average_heart_rate=lap_hr,
                )
            )
        samples = []
        for second in range(0, 1801, 10):
            samples.append((second, 161 if (second // 180) % 2 == 0 and second < 1080 else 128))
        self._save_details("4103", day, samples)
        self.db.commit()
        result, structure = self._classify_fixture("4103", day)
        self.assertEqual(structure["work_repeats"], 3)
        self.assertEqual(structure["recovery_segments"], 2)
        self.assertEqual(structure["interval_intensity"]["interval_intensity_class"], "THRESHOLD_LIKE")
        self.assertEqual(result["session_type"], "threshold")
        self.assertNotEqual(result["session_type"], "vo2_intervals")

    def test_matching_race_name_is_not_classified_as_vo2(self):
        day = date(2026, 6, 1)
        self.add_run("4104", day, hr=170.0, duration=1800, name="10k race", te=4.5)
        laps = [(1, 176, 180), (2, 125, 120), (3, 177, 180), (4, 124, 120), (5, 178, 180), (6, 123, 120)]
        for lap_number, lap_hr, lap_duration in laps:
            self.db.add(
                ActivityLap(
                    activity_id="4104",
                    lap_number=lap_number,
                    duration=lap_duration,
                    average_heart_rate=lap_hr,
                )
            )
        samples = []
        for second in range(0, 1801, 10):
            samples.append((second, 178 if (second // 180) % 2 == 0 and second < 1080 else 125))
        self._save_details("4104", day, samples)
        self.db.commit()
        result, structure = self._classify_fixture("4104", day)
        self.assertEqual(structure["work_repeats"], 3)
        self.assertEqual(result["session_type"], "race")

    def test_norwegian_marathon_name_with_interval_laps_is_not_vo2(self):
        day = date(2026, 6, 1)
        self.add_run("4105", day, hr=170.0, duration=1800, name="Oslo Maraton", te=4.5)
        laps = [(1, 176, 180), (2, 125, 120), (3, 177, 180), (4, 124, 120), (5, 178, 180), (6, 123, 120)]
        for lap_number, lap_hr, lap_duration in laps:
            self.db.add(
                ActivityLap(
                    activity_id="4105",
                    lap_number=lap_number,
                    duration=lap_duration,
                    average_heart_rate=lap_hr,
                )
            )
        samples = []
        for second in range(0, 1801, 10):
            samples.append((second, 178 if (second // 180) % 2 == 0 and second < 1080 else 125))
        self._save_details("4105", day, samples)
        self.db.commit()
        result, structure = self._classify_fixture("4105", day)
        self.assertEqual(structure["work_repeats"], 3)
        self.assertEqual(result["session_type"], "mixed")

    def test_progressive_kilometre_laps_are_not_classified_as_vo2(self):
        day = date(2026, 6, 1)
        self.add_run("4106", day, hr=150.0, duration=3000, te=3.4)
        heart_rates = [140, 145, 150, 155, 160, 165, 168, 170, 172, 174]
        for lap_number, lap_hr in enumerate(heart_rates, start=1):
            self.db.add(
                ActivityLap(
                    activity_id="4106",
                    lap_number=lap_number,
                    duration=300,
                    distance=1000,
                    average_heart_rate=lap_hr,
                )
            )
        samples = []
        for second in range(0, 3001, 10):
            samples.append((second, heart_rates[min(9, second // 300)]))
        self._save_details("4106", day, samples)
        self.db.commit()
        result, structure = self._classify_fixture("4106", day)
        self.assertGreaterEqual(structure["candidate_work_laps"], 3)
        self.assertEqual(structure["work_repeats"], 1)
        self.assertNotEqual(result["session_type"], "vo2_intervals")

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
            "/api/analysis/personal/vo2-speed-response",
            params={"as_of_date": AS_OF.isoformat(), "months": 24},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["target_hr_bpm"], 150.0)
        threshold = client.get(
            "/api/analysis/personal/threshold-speed-response",
            params={"as_of_date": AS_OF.isoformat(), "months": 24},
        )
        self.assertEqual(threshold.status_code, 200)
        self.assertIn("threshold_session_count", threshold.json())


if __name__ == "__main__":
    unittest.main()
