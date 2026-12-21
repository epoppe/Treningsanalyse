"""Sammenheng mellom registrert tid nær LT2 og senere fart ved samme puls."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.database.models.lactate_threshold_history import LactateThresholdHistory
from app.services.activity_coverage import record_coverage
from app.services.load_speed_response_service import analysis_blocks, history_window, load_speed_response
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from app.services.threshold_time_response_service import (
    FIT_BATCH_SIZE,
    MIN_ACTIVITY_COVERAGE_PCT,
    MIN_BLOCK_HR_COVERAGE_PCT,
    MIN_DURATION_COVERAGE_PCT,
    analyze_threshold_time_dose_response,
    load_fit_series_map,
    minutes_group,
    summarize_load_period,
    threshold_time_response,
)
from app.services.threshold_time_service import calculate_threshold_time
from app.storage import DataStorage
from tests.sqlite_test_utils import make_memory_engine


AS_OF = date(2026, 12, 20)
LT2 = 170.0


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class ThresholdTimeResponseUnitTests(unittest.TestCase):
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

    def add_activity(self, activity_id, day, duration=120):
        activity = Activity(
            activity_id=str(activity_id),
            activity_name=str(activity_id),
            start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
            local_start_date=day,
            activity_type=self.running,
            duration=duration,
            distance=1000,
        )
        self.db.add(activity)
        self.db.flush()
        return activity

    def block(self):
        return {
            "valid": True,
            "load_start": "2026-06-01",
            "load_end": "2026-06-28",
            "start_date": "2026-05-11",
            "end_date": "2026-07-19",
            "speed_change_pct": 1.5,
            "average_weekly_tss": 40.0,
            "exclusion_reasons": [],
        }

    def measurement(self, activity, **overrides):
        payload = {
            "activity_id": str(activity.activity_id),
            "local_date": activity.local_start_date.isoformat(),
            "duration_seconds": None if activity.duration is None else float(activity.duration),
            "has_fit": True,
            "has_historical_lt2": True,
            "lt2_hr_bpm": LT2,
            "quality": "GOOD",
            "usable": True,
            "near_lt2_time_seconds": 60.0,
            "valid_hr_seconds": float(activity.duration or 0),
            "hr_coverage_pct": 100.0,
            "quality_flags": [],
        }
        payload.update(overrides)
        return payload

    def test_group_boundaries_use_unrounded_minutes(self):
        self.assertEqual(minutes_group(0), "UNDER_15")
        self.assertEqual(minutes_group(14.999), "UNDER_15")
        self.assertEqual(minutes_group(15), "FROM_15_TO_30")
        self.assertEqual(minutes_group(29.999), "FROM_15_TO_30")
        self.assertEqual(minutes_group(30), "FROM_30_TO_45")
        self.assertEqual(minutes_group(44.999), "FROM_30_TO_45")
        self.assertEqual(minutes_group(45), "FROM_45_TO_60")
        self.assertEqual(minutes_group(59.999), "FROM_45_TO_60")
        self.assertEqual(minutes_group(60), "FROM_60")
        self.assertEqual(minutes_group(60.0), "FROM_60")

    def test_seconds_to_minutes_and_weekly_average(self):
        first = self.add_activity("1", date(2026, 6, 2), duration=120)
        second = self.add_activity("2", date(2026, 6, 2), duration=180)
        measurements = {
            "1": self.measurement(first, near_lt2_time_seconds=90.0, valid_hr_seconds=120.0),
            "2": self.measurement(second, near_lt2_time_seconds=30.0, valid_hr_seconds=180.0),
        }
        summary = summarize_load_period(self.block(), [first, second], measurements)
        self.assertAlmostEqual(summary["near_lt2_time_seconds"], 120.0)
        self.assertAlmostEqual(summary["near_lt2_minutes_total"], 2.0)
        self.assertAlmostEqual(summary["near_lt2_minutes_per_week"], 0.5)
        self.assertTrue(summary["threshold_time_valid"])

    def test_valid_zero_is_not_missing(self):
        activity = self.add_activity("3", date(2026, 6, 3))
        measurements = {
            "3": self.measurement(activity, near_lt2_time_seconds=0.0, valid_hr_seconds=120.0),
        }
        summary = summarize_load_period(self.block(), [activity], measurements)
        self.assertEqual(summary["near_lt2_time_seconds"], 0.0)
        self.assertEqual(summary["near_lt2_minutes_per_week"], 0.0)
        self.assertTrue(summary["threshold_time_valid"])
        self.assertNotIn("ZERO_OBSERVED_WITH_INCOMPLETE_COVERAGE", summary["threshold_time_quality_reasons"])

    def test_missing_fit_is_not_zero_minutes(self):
        kept = self.add_activity("4", date(2026, 6, 4), duration=100)
        missing = self.add_activity("5", date(2026, 6, 5), duration=100)
        measurements = {
            "4": self.measurement(kept, near_lt2_time_seconds=0.0, valid_hr_seconds=100.0),
            "5": self.measurement(
                missing,
                has_fit=False,
                quality="MISSING",
                usable=False,
                near_lt2_time_seconds=None,
                valid_hr_seconds=None,
            ),
        }
        summary = summarize_load_period(self.block(), [kept, missing], measurements)
        self.assertEqual(summary["near_lt2_time_seconds"], 0.0)
        self.assertEqual(summary["measurable_activity_count"], 1)
        self.assertFalse(summary["threshold_time_valid"])
        self.assertIn("MISSING_FIT_TIMESERIES", summary["threshold_time_quality_reasons"])
        self.assertIn("ZERO_OBSERVED_WITH_INCOMPLETE_COVERAGE", summary["threshold_time_quality_reasons"])

    def test_missing_duration_is_explicit(self):
        activity = self.add_activity("6", date(2026, 6, 6), duration=None)
        measurements = {
            "6": self.measurement(
                activity,
                duration_seconds=None,
                usable=False,
                near_lt2_time_seconds=None,
                valid_hr_seconds=100.0,
            ),
        }
        summary = summarize_load_period(self.block(), [activity], measurements)
        self.assertIsNone(summary["total_running_duration_seconds"])
        self.assertIsNone(summary["duration_coverage_pct"])
        self.assertFalse(summary["threshold_time_valid"])
        self.assertIn("MISSING_ACTIVITY_DURATION", summary["threshold_time_quality_reasons"])

    def test_hr_coverage_is_time_weighted(self):
        short = self.add_activity("7", date(2026, 6, 7), duration=100)
        long = self.add_activity("8", date(2026, 6, 8), duration=300)
        measurements = {
            "7": self.measurement(short, valid_hr_seconds=100.0, near_lt2_time_seconds=10.0),
            "8": self.measurement(
                long,
                quality="MODERATE",
                valid_hr_seconds=150.0,
                near_lt2_time_seconds=20.0,
                hr_coverage_pct=50.0,
            ),
        }
        summary = summarize_load_period(self.block(), [short, long], measurements)
        self.assertAlmostEqual(summary["hr_coverage_pct"], 62.5)
        unweighted = (100.0 + 50.0) / 2
        self.assertNotAlmostEqual(summary["hr_coverage_pct"], unweighted)

    def test_missing_long_run_drops_duration_coverage(self):
        activities = []
        measurements = {}
        for index in range(9):
            activity = self.add_activity(str(100 + index), date(2026, 6, 2 + index), duration=100)
            activities.append(activity)
            measurements[str(activity.activity_id)] = self.measurement(activity, valid_hr_seconds=100.0)
        long_run = self.add_activity("199", date(2026, 6, 20), duration=2000)
        activities.append(long_run)
        measurements["199"] = self.measurement(
            long_run,
            has_fit=False,
            quality="MISSING",
            usable=False,
            near_lt2_time_seconds=None,
            valid_hr_seconds=None,
        )
        summary = summarize_load_period(self.block(), activities, measurements)
        self.assertAlmostEqual(summary["activity_coverage_pct"], 90.0)
        self.assertLess(summary["duration_coverage_pct"], MIN_DURATION_COVERAGE_PCT)
        self.assertFalse(summary["threshold_time_valid"])

    def test_exact_activity_coverage_boundary(self):
        activities = []
        measurements = {}
        for index in range(9):
            activity = self.add_activity(str(200 + index), date(2026, 6, 2 + index), duration=1000)
            activities.append(activity)
            measurements[str(activity.activity_id)] = self.measurement(activity, valid_hr_seconds=1000.0)
        missing = self.add_activity("299", date(2026, 6, 20), duration=10)
        activities.append(missing)
        measurements["299"] = self.measurement(
            missing,
            has_fit=False,
            quality="MISSING",
            usable=False,
            near_lt2_time_seconds=None,
            valid_hr_seconds=None,
        )
        summary = summarize_load_period(self.block(), activities, measurements)
        self.assertAlmostEqual(summary["activity_coverage_pct"], MIN_ACTIVITY_COVERAGE_PCT)
        self.assertGreaterEqual(summary["duration_coverage_pct"], MIN_DURATION_COVERAGE_PCT)
        self.assertGreaterEqual(summary["hr_coverage_pct"], MIN_BLOCK_HR_COVERAGE_PCT)
        self.assertTrue(summary["threshold_time_valid"])

    def test_exact_duration_coverage_boundary(self):
        activities = []
        measurements = {}
        for index in range(19):
            activity = self.add_activity(str(300 + index), date(2026, 6, 1 + (index % 20)), duration=100)
            activities.append(activity)
            measurements[str(activity.activity_id)] = self.measurement(activity, valid_hr_seconds=100.0)
        missing = self.add_activity("399", date(2026, 6, 25), duration=100)
        activities.append(missing)
        measurements["399"] = self.measurement(
            missing,
            has_fit=False,
            quality="MISSING",
            usable=False,
            near_lt2_time_seconds=None,
            valid_hr_seconds=None,
        )
        summary = summarize_load_period(self.block(), activities, measurements)
        self.assertAlmostEqual(summary["duration_coverage_pct"], MIN_DURATION_COVERAGE_PCT)
        self.assertTrue(summary["threshold_time_valid"])

    def test_insufficient_aggregate_hr_coverage(self):
        activity = self.add_activity("9", date(2026, 6, 9), duration=100)
        measurements = {
            "9": self.measurement(
                activity,
                quality="MODERATE",
                valid_hr_seconds=85.0,
                hr_coverage_pct=85.0,
                near_lt2_time_seconds=40.0,
            ),
        }
        summary = summarize_load_period(self.block(), [activity], measurements)
        self.assertAlmostEqual(summary["activity_coverage_pct"], 100.0)
        self.assertAlmostEqual(summary["duration_coverage_pct"], 100.0)
        self.assertAlmostEqual(summary["hr_coverage_pct"], 85.0)
        self.assertFalse(summary["threshold_time_valid"])
        self.assertIn("INSUFFICIENT_HR_COVERAGE", summary["threshold_time_quality_reasons"])

    def test_dose_groups_keep_small_group_quality(self):
        blocks = [
            {
                "threshold_time_valid": True,
                "start_date": f"2026-0{index}-01",
                "end_date": f"2026-0{index}-28",
                "near_lt2_minutes_per_week": minutes,
                "average_weekly_tss": 40.0 + index,
                "speed_change_pct": 1.0,
                "hr_coverage_pct": 96.0,
            }
            for index, minutes in enumerate((14.2, 15.0, 30.0, 45.0, 60.0), start=1)
        ]
        payload = analyze_threshold_time_dose_response(blocks)
        by_id = {group["group_id"]: group for group in payload["groups"]}
        self.assertEqual(by_id["UNDER_15"]["block_count"], 1)
        self.assertEqual(by_id["FROM_15_TO_30"]["block_count"], 1)
        self.assertEqual(by_id["FROM_30_TO_45"]["block_count"], 1)
        self.assertEqual(by_id["FROM_45_TO_60"]["block_count"], 1)
        self.assertEqual(by_id["FROM_60"]["block_count"], 1)
        self.assertEqual(by_id["UNDER_15"]["data_quality"], "SINGLE_OBSERVATION")
        self.assertEqual(payload["status"], "DESCRIPTIVE_ONLY")

    def test_batch_size_limits_parquet_reads(self):
        calls = []

        class Storage:
            def get_activity_details_map(self, activity_ids):
                calls.append(list(activity_ids))
                return {}, {}

        ids = list(range(FIT_BATCH_SIZE + 1))
        _found, _status, reads = load_fit_series_map(Storage(), ids)
        self.assertEqual(reads, 2)
        self.assertEqual(len(calls[0]), FIT_BATCH_SIZE)
        self.assertEqual(len(calls[1]), 1)


class ThresholdTimeResponseIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        self.engine = engine
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))
        self.running = ActivityType(type_key="running", type_name="Running")
        self.trail = ActivityType(type_key="trail_running", type_name="Trail")
        self.db.add_all([self.running, self.trail])
        self.db.commit()
        self.hash = parameter_hash()
        self.next_id = 700000

    def add_lt2(self, observed, hr=LT2):
        self.db.add(
            LactateThresholdHistory(
                observed_at=observed,
                source="garmin",
                lactate_threshold_heart_rate=hr,
                lactate_threshold_speed=3.5,
            )
        )
        self.db.flush()

    def add_run(self, activity_id, day, *, tss=40.0, duration=120, activity_type=None, name=None):
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=name or str(activity_id),
                start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_start_date=day,
                activity_type=activity_type or self.running,
                duration=duration,
                distance=10000,
                temperature=8.0,
                weather_source="met_frost",
                original_tss=tss,
            )
        )
        self.db.flush()

    def add_segment_activity(self, activity_id, day, *, speed, hr=150.0, tss=40.0):
        self.add_run(activity_id, day, tss=tss)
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
                end_offset_seconds=400,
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

    def store_partial_near(self, activity_id, day, near_seconds, duration=120):
        start = datetime.combine(day, datetime.min.time()).replace(hour=8, tzinfo=timezone.utc)
        rows = []
        for index in range(duration + 1):
            rows.append(
                {
                    "activity_id": int(activity_id),
                    "timestamp": start + timedelta(seconds=index),
                    "heart_rate": 160 if index < near_seconds else 140,
                    "speed": 3.0,
                }
            )
        self.storage.save_activity_details(rows, replace_activity_ids=[int(activity_id)])

    def store_series(self, activity_id, heart_rate, seconds=120, day=date(2026, 6, 1)):
        start = datetime.combine(day, datetime.min.time()).replace(hour=8, tzinfo=timezone.utc)
        rows = []
        for index in range(seconds + 1):
            rows.append(
                {
                    "activity_id": int(activity_id),
                    "timestamp": start + timedelta(seconds=index),
                    "heart_rate": heart_rate,
                    "speed": 3.0,
                }
            )
        self.storage.save_activity_details(rows, replace_activity_ids=[int(activity_id)])

    def blocks(self, months=24):
        window = history_window(AS_OF, months)
        return analysis_blocks(window["start"], window["end"])

    def seed_load_blocks(self, changes, *, months=24, lt2=True):
        chosen = self.blocks(months)[-len(changes) :]
        if lt2:
            self.add_lt2(datetime(2024, 1, 1, 8, tzinfo=timezone.utc))
        load_ids = []
        for index, (block, change) in enumerate(zip(chosen, changes)):
            for offset in range(3):
                self.add_segment_activity(
                    f"ref-{index}-{offset}",
                    block["reference_start"] + timedelta(days=offset),
                    speed=12.0,
                )
            load_id = self.next_id
            self.next_id += 1
            self.add_run(load_id, block["load_start"], tss=float(20 + index * 10) * 4, duration=120)
            load_ids.append((load_id, block["load_start"]))
            for offset in range(3):
                self.add_segment_activity(
                    f"fol-{index}-{offset}",
                    block["follow_start"] + timedelta(days=offset),
                    speed=12.0 * (1 + change / 100.0),
                )
        window = history_window(AS_OF, months)
        record_coverage(self.db, window["start"], window["end"])
        self.db.commit()
        return chosen, load_ids

    def payload(self, months=24):
        return threshold_time_response(self.db, self.storage, AS_OF, months, 150.0)

    def test_sum_conversion_and_identical_speed_and_activity_measurement(self):
        changes = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        _blocks, load_ids = self.seed_load_blocks(changes)
        for index, (activity_id, day) in enumerate(load_ids):
            self.store_series(activity_id, 160 if index % 2 == 0 else 140, day=day)
        payload = self.payload()
        base = load_speed_response(self.db, AS_OF, 24, 150.0)
        self.assertEqual(
            [block["speed_change_pct"] for block in payload["blocks"]],
            [block["speed_change_pct"] for block in base["blocks"]],
        )
        valid = [block for block in payload["blocks"] if block["threshold_time_valid"]]
        self.assertEqual(len(valid), 8)
        near = next(block for block in valid if block["near_lt2_time_seconds"] > 0)
        zero = next(block for block in valid if block["near_lt2_time_seconds"] == 0)
        self.assertAlmostEqual(near["near_lt2_time_seconds"], 120.0)
        self.assertAlmostEqual(near["near_lt2_minutes_total"], 2.0)
        self.assertAlmostEqual(near["near_lt2_minutes_per_week"], 0.5)
        self.assertEqual(zero["near_lt2_minutes_per_week"], 0.0)
        activity_id, day = load_ids[0]
        series = self.storage.get_activity_details(activity_id)
        expected = calculate_threshold_time(series, 170.0, 120)
        self.assertAlmostEqual(near["near_lt2_time_seconds"], expected["near_lt2_time_seconds"])
        self.assertEqual(payload["correlation"]["status"], "INSUFFICIENT_DATA")

    def test_all_running_types_and_same_day_are_included(self):
        _blocks, load_ids = self.seed_load_blocks([1, 2, 3])
        activity_id, day = load_ids[0]
        self.store_series(activity_id, 160, day=day)
        extra_id = self.next_id
        self.next_id += 1
        self.add_run(extra_id, day, duration=120, activity_type=self.trail, name="Konkurranse")
        self.db.commit()
        self.store_series(extra_id, 160, day=day)
        for other_id, other_day in load_ids[1:]:
            self.store_series(other_id, 140, day=other_day)
        payload = self.payload()
        block = next(item for item in payload["blocks"] if item["load_start"] == day.isoformat())
        self.assertEqual(block["running_activity_count"], 2)
        self.assertAlmostEqual(block["near_lt2_time_seconds"], 240.0)
        self.assertTrue(block["threshold_time_valid"])

    def test_classification_and_fit_fallback_do_not_change_minutes(self):
        _blocks, load_ids = self.seed_load_blocks([1.0])
        activity_id, day = load_ids[0]
        activity = self.db.query(Activity).filter(Activity.activity_id == str(activity_id)).one()
        activity.activity_name = "Rolig tur"
        self.db.commit()
        self.store_series(activity_id, 160, day=day)
        with patch("app.services.session_classifier_service.SessionClassifierService.classify_activity") as classify:
            first = self.payload()
            classify.assert_not_called()
        activity.activity_name = "Terskelintervall"
        self.db.commit()
        second = self.payload()
        self.assertEqual(
            [block["near_lt2_minutes_per_week"] for block in first["blocks"]],
            [block["near_lt2_minutes_per_week"] for block in second["blocks"]],
        )

    def test_missing_fit_and_missing_or_future_lt2(self):
        _blocks, load_ids = self.seed_load_blocks([1.0, 2.0], lt2=False)
        self.add_lt2(datetime(2026, 12, 1, 8, tzinfo=timezone.utc), hr=180)
        self.db.commit()
        activity_id, day = load_ids[0]
        self.store_series(activity_id, 160, day=day)
        payload = self.payload()
        measured = [block for block in payload["blocks"] if block["running_activity_count"]]
        self.assertTrue(measured)
        for block in measured:
            self.assertFalse(block["threshold_time_valid"])
            self.assertIn("MISSING_HISTORICAL_LT2", block["threshold_time_quality_reasons"])
            self.assertEqual(block["measurable_activity_count"], 0)
            self.assertEqual(block["near_lt2_time_seconds"], 0.0)
            self.assertIn("ZERO_OBSERVED_WITH_INCOMPLETE_COVERAGE", block["threshold_time_quality_reasons"])
        missing_fit = next(block for block in payload["blocks"] if block["load_start"] == load_ids[1][1].isoformat())
        self.assertIn("MISSING_FIT_TIMESERIES", missing_fit["threshold_time_quality_reasons"])

    def test_changed_historical_lt2_inside_block(self):
        blocks, load_ids = self.seed_load_blocks([1.5], lt2=False)
        block = blocks[0]
        self.add_lt2(datetime(2024, 1, 1, 8, tzinfo=timezone.utc), hr=170)
        later = block["load_start"] + timedelta(days=10)
        self.add_lt2(datetime.combine(later, datetime.min.time()).replace(tzinfo=timezone.utc), hr=190)
        first_id, first_day = load_ids[0]
        second_id = self.next_id
        self.next_id += 1
        self.add_run(second_id, later, duration=120, tss=10)
        self.db.commit()
        self.store_series(first_id, 160, day=first_day)
        self.store_series(second_id, 160, day=later)
        payload = self.payload()
        summary = next(item for item in payload["blocks"] if item["load_start"] == block["load_start"].isoformat())
        first = calculate_threshold_time(self.storage.get_activity_details(first_id), 170.0, 120)
        second = calculate_threshold_time(self.storage.get_activity_details(second_id), 190.0, 120)
        self.assertAlmostEqual(first["near_lt2_time_seconds"], 120.0)
        self.assertAlmostEqual(second["near_lt2_time_seconds"], 0.0)
        self.assertAlmostEqual(
            summary["near_lt2_time_seconds"],
            first["near_lt2_time_seconds"] + second["near_lt2_time_seconds"],
        )

    def test_missing_duration_excludes_block(self):
        _blocks, load_ids = self.seed_load_blocks([1.0])
        activity_id, day = load_ids[0]
        activity = self.db.query(Activity).filter(Activity.activity_id == str(activity_id)).one()
        activity.duration = None
        self.db.commit()
        self.store_series(activity_id, 160, day=day)
        payload = self.payload()
        block = next(item for item in payload["blocks"] if item["running_activity_count"])
        self.assertIn("MISSING_ACTIVITY_DURATION", block["threshold_time_exclusion_reasons"])
        self.assertFalse(block["threshold_time_valid"])

    def test_unstable_correlation_and_high_tss_confounding(self):
        changes = [0.2, 0.5, 0.8, 1.1, -0.4, -0.8, 1.6, -1.2]
        blocks, load_ids = self.seed_load_blocks(changes)
        # Flere sekunder nær LT2 og høyere TSS i samme perioder.
        near_seconds = [10, 20, 30, 40, 50, 60, 70, 80]
        for (activity_id, day), block, seconds in zip(load_ids, blocks, near_seconds):
            activity = self.db.query(Activity).filter(Activity.activity_id == str(activity_id)).one()
            activity.original_tss = float(seconds)
            self.db.flush()
            self.store_partial_near(activity_id, day, seconds)
        self.db.commit()
        payload = self.payload()
        valid = [block for block in payload["blocks"] if block["threshold_time_valid"]]
        self.assertEqual(len(valid), 8)
        self.assertEqual(payload["correlation"]["status"], "VALID")
        self.assertFalse(payload["correlation"]["direction_stable"])
        self.assertEqual(payload["load_confounding"]["status"], "VALID")
        self.assertGreaterEqual(abs(payload["load_confounding"]["spearman_rho"]), 0.7)
        self.assertTrue(payload["load_confounding"]["high_load_confounding_risk"])
        self.assertIn("HIGH_LOAD_CONFOUNDING_RISK", payload["quality_reasons"])

    def test_no_n_plus_one_or_repeated_full_parquet_read(self):
        _blocks, load_ids = self.seed_load_blocks([1.0, 2.0, 3.0])
        for activity_id, day in load_ids:
            self.store_series(activity_id, 160, day=day)
        statements = []

        def _count(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", _count)
        detail_calls = []
        original = self.storage.get_activity_details

        def _details(activity_id, force_reload=False):
            detail_calls.append(activity_id)
            return original(activity_id, force_reload)

        map_calls = []
        original_map = self.storage.get_activity_details_map

        def _map(activity_ids):
            map_calls.append(list(activity_ids))
            return original_map(activity_ids)

        self.storage.get_activity_details = _details
        self.storage.get_activity_details_map = _map
        try:
            with patch("app.services.garmin_client.GarminClient.get_activity_details") as garmin:
                payload = self.payload()
                garmin.assert_not_called()
        finally:
            event.remove(self.engine, "before_cursor_execute", _count)
            self.storage.get_activity_details = original
            self.storage.get_activity_details_map = original_map
        self.assertEqual(detail_calls, [])
        self.assertEqual(len(map_calls), 1)
        self.assertEqual(sorted(map_calls[0]), sorted(activity_id for activity_id, _day in load_ids))
        activity_selects = [item for item in statements if "FROM activities" in item]
        self.assertLessEqual(len(activity_selects), 6)
        history_selects = [item for item in statements if "lactate_threshold_history" in item]
        self.assertEqual(len(history_selects), 1)
        self.assertGreater(payload["running_activity_count"], 0)

    def test_api_is_read_only_and_ignores_classification_flags(self):
        _blocks, load_ids = self.seed_load_blocks([1.0])
        activity_id, day = load_ids[0]
        self.store_series(activity_id, 160, day=day)
        from app.dependencies import get_data_storage, get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_data_storage] = lambda: self.storage
        client = TestClient(app)
        try:
            plain = client.get(
                "/api/analysis/personal/threshold-time-response",
                params={"target_hr_bpm": 150, "months": 24, "as_of_date": AS_OF.isoformat()},
            )
            flagged = client.get(
                "/api/analysis/personal/threshold-time-response",
                params={
                    "target_hr_bpm": 150,
                    "months": 24,
                    "as_of_date": AS_OF.isoformat(),
                    "use_fit_interval_fallback": "true",
                    "use_manual_session_reviews": "true",
                },
            )
        finally:
            app.dependency_overrides.clear()
        self.assertEqual(plain.status_code, 200)
        self.assertEqual(flagged.status_code, 200)
        self.assertEqual(
            plain.json()["blocks"][-1]["near_lt2_minutes_per_week"],
            flagged.json()["blocks"][-1]["near_lt2_minutes_per_week"],
        )
        self.assertNotIn("use_manual_session_reviews", plain.json())


if __name__ == "__main__":
    unittest.main()
