"""Historisk sammenheng mellom høyintensiv arbeidstid og fart ved samme puls."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.database.models.activity import ActivityLap
from app.database.models.lactate_threshold_history import LactateThresholdHistory
from app.database.models.session_type_review import SessionTypeReview
from app.services.activity_coverage import record_coverage
from app.services.load_speed_response_service import analysis_blocks, history_window
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from app.services.vo2_speed_response_service import vo2_speed_response
from app.services.vo2_work_duration_response_service import (
    analyze_work_duration_response,
    block_work_duration,
    minutes_group,
)
from app.storage import DataStorage
from tests.sqlite_test_utils import make_memory_engine

AS_OF = date(2026, 12, 20)
LT2 = 170.0


def _block(**overrides):
    block = {
        "start_date": "2026-01-01",
        "end_date": "2026-03-11",
        "vo2_valid": True,
        "unknown_running_activity_count": 0,
        "vo2_session_count": 1,
        "threshold_session_count": 1,
        "average_weekly_tss": 200.0,
        "speed_change_pct": 1.0,
        "high_intensity_work_valid": True,
        "high_intensity_work_minutes_per_week": 8.0,
        "high_intensity_work_quality_reasons": [],
    }
    block.update(overrides)
    return block


def _vo2_row(**overrides):
    row = {
        "classified": True,
        "session_type": "vo2_intervals",
        "work_duration_quality": "COMPLETE",
        "work_duration_complete": True,
        "high_intensity_work_duration_seconds": 960.0,
        "partial_work_duration_seconds": None,
        "work_duration_flags": [],
        "interval_intensity_class": "HIGH_INTENSITY",
        "interval_intensity_quality": "STRONG",
        "interval_structure_quality": "STRONG",
    }
    row.update(overrides)
    return row


class WorkDurationUnitTests(unittest.TestCase):
    def test_group_boundaries_use_unrounded_minutes(self):
        self.assertEqual(minutes_group(0), "ZERO")
        self.assertEqual(minutes_group(0.01), "OVER_0_TO_UNDER_10")
        self.assertEqual(minutes_group(9.999), "OVER_0_TO_UNDER_10")
        self.assertEqual(minutes_group(10), "FROM_10_TO_UNDER_20")
        self.assertEqual(minutes_group(19.9), "FROM_10_TO_UNDER_20")
        self.assertEqual(minutes_group(20), "FROM_20_TO_UNDER_30")
        self.assertEqual(minutes_group(29.999), "FROM_20_TO_UNDER_30")
        self.assertEqual(minutes_group(30), "FROM_30")

    def test_missing_session_excludes_block_without_zero_minutes(self):
        block = _block(vo2_session_count=2)
        result = block_work_duration(
            block,
            [
                _vo2_row(),
                _vo2_row(work_duration_complete=False, work_duration_quality="UNAVAILABLE", high_intensity_work_duration_seconds=None),
            ],
        )
        self.assertFalse(result["high_intensity_work_valid"])
        self.assertIsNone(result["high_intensity_work_minutes_per_week"])
        self.assertEqual(result["vo2_sessions_with_complete_work_duration"], 1)
        self.assertEqual(result["vo2_sessions_without_work_duration"], 1)
        self.assertIn("MISSING_WORK_DURATION", result["high_intensity_work_quality_reasons"])

    def test_partial_duration_is_diagnostic_and_excluded(self):
        result = block_work_duration(
            _block(),
            [_vo2_row(work_duration_quality="PARTIAL", work_duration_complete=False, high_intensity_work_duration_seconds=None, partial_work_duration_seconds=480.0)],
        )
        self.assertEqual(result["vo2_sessions_with_partial_work_duration"], 1)
        self.assertEqual(result["partial_work_duration_seconds"], 480.0)
        self.assertFalse(result["high_intensity_work_valid"])
        self.assertIsNone(result["high_intensity_work_seconds"])

    def test_missing_intensity_is_separate_from_missing_duration(self):
        result = block_work_duration(
            _block(),
            [_vo2_row(high_intensity_work_duration_seconds=None, interval_intensity_class="UNKNOWN", interval_intensity_quality="INSUFFICIENT")],
        )
        self.assertEqual(result["vo2_sessions_without_intensity_evidence"], 1)
        self.assertEqual(result["vo2_sessions_without_work_duration"], 0)
        self.assertIn("MISSING_INTENSITY_EVIDENCE", result["high_intensity_work_quality_reasons"])

    def test_zero_sessions_can_be_a_valid_zero(self):
        result = block_work_duration(_block(vo2_session_count=0), [])
        self.assertTrue(result["high_intensity_work_valid"])
        self.assertEqual(result["high_intensity_work_minutes_per_week"], 0.0)
        self.assertIn("Ingen identifiserte VO2-økter i perioden.", result["high_intensity_work_quality_reasons"])

    def test_zero_sessions_with_unknown_activities_are_uncertain(self):
        result = block_work_duration(_block(vo2_session_count=0, unknown_running_activity_count=1), [])
        self.assertFalse(result["high_intensity_work_valid"])
        self.assertIsNone(result["high_intensity_work_minutes_per_week"])
        self.assertEqual(result["high_intensity_work_quality"], "UNCERTAIN")

    def test_manual_vo2_without_bouts_is_missing_measurement(self):
        result = block_work_duration(
            _block(),
            [_vo2_row(work_duration_complete=False, work_duration_quality="UNAVAILABLE", high_intensity_work_duration_seconds=None)],
        )
        self.assertIsNone(result["high_intensity_work_minutes_per_week"])
        self.assertFalse(result["high_intensity_work_valid"])

    def test_coverage_categories_are_mutually_exclusive(self):
        rows = [
            _vo2_row(),
            _vo2_row(work_duration_quality="PARTIAL", work_duration_complete=False, high_intensity_work_duration_seconds=None, partial_work_duration_seconds=100.0),
            _vo2_row(work_duration_complete=False, work_duration_quality="UNAVAILABLE", high_intensity_work_duration_seconds=None),
            _vo2_row(high_intensity_work_duration_seconds=None),
        ]
        result = block_work_duration(_block(vo2_session_count=4), rows)
        total = (
            result["vo2_sessions_with_complete_work_duration"]
            + result["vo2_sessions_with_partial_work_duration"]
            + result["vo2_sessions_without_work_duration"]
            + result["vo2_sessions_without_intensity_evidence"]
        )
        self.assertEqual(total, 4)

    def test_insufficient_blocks_and_constant_work_time(self):
        blocks = [
            _block(start_date=f"2026-01-{index:02d}", high_intensity_work_minutes_per_week=8.0, speed_change_pct=float(index))
            for index in range(1, 9)
        ]
        payload = analyze_work_duration_response(blocks)
        self.assertEqual(payload["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_EXPOSURE_LEVELS", payload["correlation"]["quality_reasons"])

        few = analyze_work_duration_response(blocks[:3])
        self.assertIn("INSUFFICIENT_BLOCKS", few["correlation"]["quality_reasons"])

    def test_constant_frequency_with_variable_work_time(self):
        blocks = []
        for index in range(8):
            blocks.append(
                _block(
                    start_date=f"2026-02-{index + 1:02d}",
                    vo2_session_count=2,
                    high_intensity_work_minutes_per_week=4.0 + index,
                    speed_change_pct=float(index) - 2,
                )
            )
        payload = analyze_work_duration_response(blocks)
        self.assertEqual(payload["status"], "VALID")
        self.assertEqual(payload["matched_block_comparison"]["common_block_count"], 8)
        self.assertEqual(
            payload["matched_block_comparison"]["common_block_ids"],
            [f"{block['start_date']}|{block['end_date']}" for block in blocks],
        )
        self.assertEqual(payload["matched_block_comparison"]["frequency_speed_correlation"]["status"], "INSUFFICIENT_DATA")

    def test_frequency_analysis_keeps_a_different_block_set(self):
        work_blocks = [
            _block(
                start_date=f"2026-03-{index + 1:02d}",
                vo2_session_count=index % 3,
                high_intensity_work_minutes_per_week=float(index),
                speed_change_pct=float(index) - 1,
            )
            for index in range(8)
        ]
        excluded = _block(
            start_date="2026-04-01",
            vo2_valid=True,
            high_intensity_work_valid=False,
            high_intensity_work_minutes_per_week=None,
            vo2_session_count=4,
            high_intensity_work_quality_reasons=["MISSING_WORK_DURATION"],
        )
        payload = analyze_work_duration_response(work_blocks + [excluded])
        self.assertEqual(payload["valid_block_count"], 8)
        self.assertNotIn("2026-04-01|2026-03-11", payload["matched_block_comparison"]["common_block_ids"])
        self.assertEqual(payload["work_duration_coverage"]["blocks_excluded_for_missing_work_duration"], 1)

    def test_strong_frequency_work_time_association(self):
        blocks = [
            _block(
                start_date=f"2026-05-{index + 1:02d}",
                vo2_session_count=index + 1,
                high_intensity_work_minutes_per_week=float((index + 1) * 4),
                speed_change_pct=float(index) - 3,
                average_weekly_tss=100.0 + index,
                threshold_session_count=index % 3,
            )
            for index in range(8)
        ]
        payload = analyze_work_duration_response(blocks)
        self.assertIn("HIGH_FREQUENCY_WORK_TIME_ASSOCIATION", payload["quality_flags"])
        rho = payload["matched_block_comparison"]["frequency_work_time_correlation"]["spearman_rho"]
        self.assertIsNotNone(rho)
        self.assertGreaterEqual(abs(rho), 0.7)


class Vo2WorkDurationIntegrationTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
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
        self.next_id = 41000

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
                mean_speed_mps=speed / 3.6,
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

    def seed_block(self):
        window = history_window(AS_OF, 24)
        block = analysis_blocks(window["start"], window["end"])[-1]
        for offset in range(3):
            self.add_segment_activity(f"ref-{offset}", block["reference_start"] + timedelta(days=offset), speed=12.0)
        self.add_run("load-easy", block["load_start"], tss=160.0)
        for offset in range(3):
            self.add_segment_activity(f"fol-{offset}", block["follow_start"] + timedelta(days=offset), speed=12.2)
        record_coverage(self.db, window["start"], window["end"])
        self.db.commit()
        return block

    def add_laps(self, activity_id, laps):
        for lap_number, lap_hr, lap_duration in laps:
            self.db.add(
                ActivityLap(
                    activity_id=str(activity_id),
                    lap_number=lap_number,
                    duration=lap_duration,
                    average_heart_rate=lap_hr,
                )
            )

    def add_four_by_four(self, day, *, work_seconds=240):
        activity_id = str(self.next_id)
        self.next_id += 1
        duration = 4 * work_seconds + 3 * 120
        self.add_run(activity_id, day, tss=0.0, hr=150.0, duration=duration)
        activity = self.db.query(Activity).filter(Activity.activity_id == activity_id).one()
        activity.total_training_effect = 3.2
        laps = []
        for index in range(4):
            laps.append((len(laps) + 1, 176, work_seconds))
            if index < 3:
                laps.append((len(laps) + 1, 124, 120))
        self.add_laps(activity_id, laps)
        samples = []
        second = 0
        for index in range(4):
            for _ in range(0, work_seconds, 10):
                samples.append((second, 178))
                second += 10
            if index < 3:
                for _ in range(0, 120, 10):
                    samples.append((second, 124))
                    second += 10
        start = datetime.combine(day, datetime.min.time()).replace(hour=8)
        self.storage.save_activity_details([
            {
                "activity_id": int(activity_id),
                "timestamp": start + timedelta(seconds=sample_second),
                "distance": 3.0 * sample_second,
                "speed": 3.0,
                "heart_rate": hr,
                "cadence": 170,
            }
            for sample_second, hr in samples
        ])
        self.db.commit()
        return activity_id

    def payload(self, **kwargs):
        return vo2_speed_response(self.db, AS_OF, 24, 150, self.storage, **kwargs)

    def matched(self, payload, block):
        return next(item for item in payload["blocks"] if item["load_start"] == block["load_start"].isoformat())

    def test_four_by_four_is_sixteen_minutes_and_two_sessions_are_eight_per_week(self):
        block = self.seed_block()
        self.add_four_by_four(block["load_start"] + timedelta(days=2))
        payload = self.payload()
        chosen = self.matched(payload, block)
        self.assertEqual(chosen["vo2_session_count"], 1)
        self.assertAlmostEqual(chosen["high_intensity_work_seconds"], 960.0)
        self.assertAlmostEqual(chosen["high_intensity_work_minutes_total"], 16.0)
        self.assertTrue(chosen["vo2_valid"])
        self.assertTrue(chosen["high_intensity_work_valid"])

        self.add_four_by_four(block["load_start"] + timedelta(days=4))
        chosen = self.matched(self.payload(), block)
        self.assertEqual(chosen["vo2_session_count"], 2)
        self.assertAlmostEqual(chosen["high_intensity_work_minutes_per_week"], 8.0)

    def test_sessions_with_different_durations_are_summed(self):
        block = self.seed_block()
        self.add_four_by_four(block["load_start"] + timedelta(days=2), work_seconds=240)
        self.add_four_by_four(block["load_start"] + timedelta(days=5), work_seconds=180)
        chosen = self.matched(self.payload(), block)
        self.assertAlmostEqual(chosen["high_intensity_work_minutes_total"], 28.0)
        self.assertAlmostEqual(chosen["median_work_minutes_per_vo2_session"], 14.0)

    def test_threshold_intervals_are_excluded(self):
        block = self.seed_block()
        activity_id = str(self.next_id)
        self.next_id += 1
        day = block["load_start"] + timedelta(days=2)
        self.add_run(activity_id, day, tss=0.0, hr=158.0, duration=1320)
        laps = []
        for index in range(4):
            laps.append((len(laps) + 1, 160, 240))
            if index < 3:
                laps.append((len(laps) + 1, 130, 120))
        self.add_laps(activity_id, laps)
        self.db.commit()
        chosen = self.matched(self.payload(), block)
        self.assertEqual(chosen["vo2_session_count"], 0)
        self.assertEqual(chosen["threshold_session_count"], 1)
        if chosen["high_intensity_work_valid"]:
            self.assertEqual(chosen["high_intensity_work_minutes_per_week"], 0.0)

    def test_manual_vo2_without_work_bouts_is_missing(self):
        block = self.seed_block()
        day = block["load_start"] + timedelta(days=2)
        self.add_run("manual-vo2", day, tss=0.0, hr=150.0, duration=2400)
        self.db.add(
            SessionTypeReview(
                activity_id="manual-vo2",
                manual_session_type="vo2_intervals",
                review_status="CORRECTED",
                reviewed_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
            )
        )
        self.db.commit()
        without_review = self.matched(self.payload(), block)
        self.assertEqual(without_review["vo2_session_count"], 0)
        chosen = self.matched(self.payload(use_manual_session_reviews=True), block)
        self.assertEqual(chosen["vo2_session_count"], 1)
        self.assertFalse(chosen["high_intensity_work_valid"])
        self.assertIsNone(chosen["high_intensity_work_minutes_per_week"])

    def test_lap_structure_does_not_double_count_fit(self):
        block = self.seed_block()
        activity_id = self.add_four_by_four(block["load_start"] + timedelta(days=2))
        day = block["load_start"] + timedelta(days=2)
        start = datetime.combine(day, datetime.min.time()).replace(hour=8)
        records = []
        second = 0
        for index in range(4):
            for _ in range(240):
                records.append({"activity_id": int(activity_id), "timestamp": start + timedelta(seconds=second), "speed": 4.2, "heart_rate": 178, "distance": 4.2 * second, "cadence": 180})
                second += 1
            if index < 3:
                for _ in range(120):
                    records.append({"activity_id": int(activity_id), "timestamp": start + timedelta(seconds=second), "speed": 2.2, "heart_rate": 124, "distance": 4.2 * second, "cadence": 160})
                    second += 1
        self.storage.save_activity_details(records)
        plain = self.matched(self.payload(), block)
        fallback = self.matched(self.payload(use_fit_interval_fallback=True), block)
        self.assertAlmostEqual(plain["high_intensity_work_seconds"], 960.0)
        self.assertAlmostEqual(fallback["high_intensity_work_seconds"], plain["high_intensity_work_seconds"])

    def test_fit_structure_is_used_when_laps_are_missing(self):
        block = self.seed_block()
        activity_id = str(self.next_id)
        self.next_id += 1
        day = block["load_start"] + timedelta(days=2)
        self.add_run(activity_id, day, tss=0.0, hr=150.0, duration=1320)
        activity = self.db.query(Activity).filter(Activity.activity_id == activity_id).one()
        activity.total_training_effect = 3.2
        start = datetime.combine(day, datetime.min.time()).replace(hour=8)
        records = []
        second = 0
        for index in range(4):
            for _ in range(240):
                records.append({"activity_id": int(activity_id), "timestamp": start + timedelta(seconds=second), "speed": 4.2, "heart_rate": 178, "distance": 4.2 * second, "cadence": 180})
                second += 1
            if index < 3:
                for _ in range(120):
                    records.append({"activity_id": int(activity_id), "timestamp": start + timedelta(seconds=second), "speed": 2.2, "heart_rate": 124, "distance": 4.2 * second, "cadence": 160})
                    second += 1
        self.storage.save_activity_details(records)
        self.db.commit()
        without = self.matched(self.payload(), block)
        self.assertEqual(without["vo2_session_count"], 0)
        chosen = self.matched(self.payload(use_fit_interval_fallback=True), block)
        self.assertEqual(chosen["vo2_session_count"], 1)
        self.assertTrue(chosen["high_intensity_work_valid"])
        self.assertGreater(chosen["high_intensity_work_seconds"], 800)

    def test_existing_frequency_fields_stay_available(self):
        block = self.seed_block()
        self.add_four_by_four(block["load_start"] + timedelta(days=2))
        payload = self.payload()
        self.assertIn("correlation", payload)
        self.assertIn("dose_response", payload)
        self.assertIn("work_duration_response", payload)
        chosen = self.matched(payload, block)
        self.assertIn("vo2_valid", chosen)
        self.assertIn("average_weekly_tss", chosen)
        self.assertIn("threshold_session_count", chosen)
        self.assertNotIn("work_bouts", chosen)

    def test_no_extra_fit_reads_when_fallback_is_off(self):
        block = self.seed_block()
        self.add_four_by_four(block["load_start"] + timedelta(days=2))
        with patch.object(self.storage, "get_activity_details_map", wraps=self.storage.get_activity_details_map) as details:
            self.payload()
            self.assertEqual(details.call_count, 0)
