"""Dekningsdiagnostikk for historisk tid nær terskelpuls."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.database.models.lactate_threshold_history import LactateThresholdHistory
from app.services.activity_coverage import record_coverage
from app.services.load_speed_response_service import analysis_blocks, history_window
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from app.services.threshold_time_coverage import matrix_category
from app.services.threshold_time_response_service import (
    FIT_BATCH_SIZE,
    load_fit_series_map,
    measure_activity,
    threshold_time_response,
)
from app.storage import DataStorage
from tests.sqlite_test_utils import make_memory_engine


AS_OF = date(2026, 12, 20)
LT2 = 170.0


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class ThresholdTimeCoverageTests(unittest.TestCase):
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
        self.db.add(self.running)
        self.db.commit()
        self.hash = parameter_hash()
        self.next_id = 800000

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

    def add_run(self, activity_id, day, *, duration=120, tss=40.0):
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=str(activity_id),
                start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_start_date=day,
                activity_type=self.running,
                duration=duration,
                distance=10000,
                original_tss=tss,
            )
        )
        self.db.flush()

    def add_segment_activity(self, activity_id, day, *, speed):
        self.add_run(activity_id, day)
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
                mean_heart_rate=150.0,
                mean_grade_pct=0.0,
                median_grade_pct=0.0,
                grade_variability=0.2,
                elevation_gain_m=2.0,
                elevation_loss_m=0.0,
                heart_rate_coverage_pct=98,
                speed_coverage_pct=99,
                grade_unknown=False,
                mean_temperature=8.0,
                heart_rate_drift_bpm=1.0,
                algorithm_version=ALGORITHM_VERSION,
            )
        )

    def store_series(self, activity_id, heart_rate=160, seconds=120, day=date(2026, 6, 1), columns=None):
        start = datetime.combine(day, datetime.min.time()).replace(hour=8, tzinfo=timezone.utc)
        rows = []
        for index in range(seconds + 1):
            row = {
                "activity_id": int(activity_id),
                "timestamp": start + timedelta(seconds=index),
                "speed": 3.0,
            }
            if columns is None or "heart_rate" in columns:
                row["heart_rate"] = heart_rate
            rows.append(row)
        self.storage.save_activity_details(rows, replace_activity_ids=[int(activity_id)])

    def blocks(self, months=24):
        window = history_window(AS_OF, months)
        return analysis_blocks(window["start"], window["end"])

    def seed_load_blocks(self, changes, *, lt2=True, lt2_hr=LT2):
        chosen = self.blocks()[-len(changes) :]
        if lt2:
            self.add_lt2(datetime(2024, 1, 1, 8, tzinfo=timezone.utc), hr=lt2_hr)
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
            self.add_run(load_id, block["load_start"], tss=float(20 + index * 10) * 4)
            load_ids.append((load_id, block["load_start"]))
            for offset in range(3):
                self.add_segment_activity(
                    f"fol-{index}-{offset}",
                    block["follow_start"] + timedelta(days=offset),
                    speed=12.0 * (1 + change / 100.0),
                )
        window = history_window(AS_OF, 24)
        record_coverage(self.db, window["start"], window["end"])
        self.db.commit()
        return chosen, load_ids

    def payload(self):
        return threshold_time_response(self.db, self.storage, AS_OF, 24, 150.0)

    def diagnostics(self):
        return self.payload()["coverage_diagnostics"]

    def test_full_fit_and_lt2_coverage(self):
        _blocks, load_ids = self.seed_load_blocks([1.0, 2.0])
        for activity_id, day in load_ids:
            self.store_series(activity_id, day=day)
        payload = self.payload()
        diag = payload["coverage_diagnostics"]
        self.assertEqual(diag["total_running_activity_count"], payload["running_activity_count"])
        self.assertEqual(diag["fit_available_count"], diag["total_running_activity_count"])
        self.assertEqual(diag["valid_historical_lt2_count"], diag["total_running_activity_count"])
        self.assertEqual(diag["fit_coverage_pct"], 100.0)
        self.assertEqual(diag["historical_lt2_coverage_pct"], 100.0)
        self.assertEqual(diag["usable_measurement_count"], diag["total_running_activity_count"])
        self.assertEqual(diag["coverage_matrix"]["fit_and_valid_lt2"], diag["total_running_activity_count"])
        self.assertEqual(diag["coverage_matrix_total"], diag["total_running_activity_count"])
        self.assertEqual(diag["technical_error_count"], 0)

    def test_missing_fit_file(self):
        _blocks, load_ids = self.seed_load_blocks([1.0])
        diag = self.diagnostics()
        self.assertEqual(diag["fit_available_count"], 0)
        self.assertEqual(diag["fit_coverage_pct"], 0.0)
        self.assertGreater(diag["exclusion_reason_counts"].get("FIT_FILE_MISSING", 0), 0)
        self.assertEqual(diag["technical_error_count"], 0)
        self.assertEqual(load_ids[0][0] > 0, True)

    def test_activity_missing_from_parquet(self):
        _blocks, load_ids = self.seed_load_blocks([1.0, 2.0])
        self.store_series(load_ids[0][0], day=load_ids[0][1])
        diag = self.diagnostics()
        self.assertEqual(diag["fit_available_count"], 1)
        self.assertGreater(diag["exclusion_reason_counts"].get("FIT_ACTIVITY_NOT_FOUND", 0), 0)
        self.assertEqual(diag["technical_error_count"], 0)

    def test_parquet_read_error_is_technical(self):
        _blocks, load_ids = self.seed_load_blocks([1.0])
        self.store_series(load_ids[0][0], day=load_ids[0][1])
        with patch("pyarrow.parquet.read_table", side_effect=OSError("uleselig")):
            diag = self.diagnostics()
        self.assertEqual(diag["fit_available_count"], 0)
        self.assertGreater(diag["technical_error_count"], 0)
        self.assertGreater(diag["exclusion_reason_counts"].get("FIT_PROCESSING_ERROR", 0), 0)
        self.assertEqual(diag["exclusion_reason_counts"].get("FIT_FILE_MISSING", 0), 0)
        self.assertEqual(diag["coverage_matrix"]["unresolved_fit_status"], diag["total_running_activity_count"])
        self.assertTrue(any("tekniske feil" in text for text in diag["limitations"]))
        self.assertFalse(any("Garmin" in text for text in diag["limitations"]))

    def test_invalid_activity_id(self):
        blocks, _load_ids = self.seed_load_blocks([1.0])
        self.add_run("not-a-number", blocks[0]["load_start"])
        self.db.commit()
        payload = self.payload()
        diag = payload["coverage_diagnostics"]
        self.assertGreater(diag["exclusion_reason_counts"].get("INVALID_ACTIVITY_ID", 0), 0)
        self.assertTrue(any("ugyldig aktivitets-ID" in text for text in diag["limitations"]))
        self.assertEqual(diag["technical_error_count"], 0)
        found, status = self.storage.get_activity_details_map(["not-a-number", "800000"])
        self.assertEqual(status["not-a-number"], "invalid_activity_id")
        self.assertNotIn("not-a-number", found)

    def test_missing_hr_column(self):
        _blocks, load_ids = self.seed_load_blocks([1.0])
        activity_id, day = load_ids[0]
        start = datetime.combine(day, datetime.min.time()).replace(hour=8, tzinfo=timezone.utc)
        frame = {
            "activity_id": [int(activity_id)] * 121,
            "timestamp": [start + timedelta(seconds=index) for index in range(121)],
            "speed": [3.0] * 121,
        }
        import pandas as pd

        Path(self.storage.activity_details_file).parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(frame).to_parquet(self.storage.activity_details_file, index=False)
        found, status = self.storage.get_activity_details_map([activity_id])
        self.assertEqual(status[str(activity_id)], "available")
        self.assertNotIn("heart_rate", found[str(activity_id)].columns)
        diag = self.diagnostics()
        self.assertEqual(diag["fit_available_count"], 1)
        self.assertGreater(diag["exclusion_reason_counts"].get("MISSING_HR_TIMESERIES", 0), 0)
        self.assertEqual(diag["usable_measurement_count"], 0)

    def test_empty_timeseries_status(self):
        activity = Activity(
            activity_id="800001",
            activity_name="tom",
            start_time=datetime(2026, 6, 2, 8),
            local_start_date=date(2026, 6, 2),
            duration=120,
        )
        measured = measure_activity(activity, [], None, "empty_timeseries")
        self.assertFalse(measured["fit_available"])
        self.assertIn("EMPTY_FIT_TIMESERIES", measured["exclusion_reasons"])
        self.assertFalse(measured["fit_technical_error"])

    def test_missing_historical_lt2(self):
        _blocks, load_ids = self.seed_load_blocks([1.0], lt2=False)
        self.store_series(load_ids[0][0], day=load_ids[0][1])
        diag = self.diagnostics()
        self.assertEqual(diag["valid_historical_lt2_count"], 0)
        self.assertEqual(diag["missing_historical_lt2_count"], diag["total_running_activity_count"])
        self.assertEqual(diag["historical_lt2_coverage_pct"], 0.0)
        self.assertGreater(diag["exclusion_reason_counts"].get("MISSING_HISTORICAL_LT2", 0), 0)

    def test_invalid_historical_lt2(self):
        _blocks, load_ids = self.seed_load_blocks([1.0], lt2_hr=0.0)
        self.store_series(load_ids[0][0], day=load_ids[0][1])
        payload = self.payload()
        diag = payload["coverage_diagnostics"]
        self.assertEqual(diag["missing_historical_lt2_count"], 0)
        self.assertEqual(diag["valid_historical_lt2_count"], 0)
        self.assertGreater(diag["exclusion_reason_counts"].get("INVALID_LT2", 0), 0)
        self.assertEqual(payload["activities_with_historical_lt2_count"], payload["running_activity_count"])

    def test_future_lt2_observation_is_excluded_from_dates(self):
        _blocks, load_ids = self.seed_load_blocks([1.0])
        self.add_lt2(datetime(2026, 12, 25, 8, tzinfo=timezone.utc), hr=175.0)
        self.db.commit()
        self.store_series(load_ids[0][0], day=load_ids[0][1])
        diag = self.diagnostics()
        self.assertEqual(diag["first_historical_lt2_date"], "2024-01-01")
        self.assertEqual(diag["last_historical_lt2_date"], "2024-01-01")
        self.assertNotEqual(diag["last_historical_lt2_date"], "2026-12-25")

    def test_missing_activity_duration(self):
        _blocks, load_ids = self.seed_load_blocks([1.0])
        activity_id, day = load_ids[0]
        activity = self.db.query(Activity).filter(Activity.activity_id == str(activity_id)).one()
        activity.duration = None
        self.db.commit()
        self.store_series(activity_id, day=day)
        diag = self.diagnostics()
        self.assertEqual(diag["valid_duration_count"], diag["total_running_activity_count"] - 1)
        self.assertGreater(diag["exclusion_reason_counts"].get("MISSING_ACTIVITY_DURATION", 0), 0)
        self.assertGreater(
            diag["block_diagnostics"]["block_exclusion_reason_counts"].get("MISSING_ACTIVITY_DURATION", 0),
            0,
        )

    def test_low_hr_coverage(self):
        _blocks, load_ids = self.seed_load_blocks([1.0])
        activity_id, day = load_ids[0]
        start = datetime.combine(day, datetime.min.time()).replace(hour=8, tzinfo=timezone.utc)
        rows = []
        for index in range(121):
            rows.append(
                {
                    "activity_id": int(activity_id),
                    "timestamp": start + timedelta(seconds=index),
                    "heart_rate": 160 if index < 20 else None,
                    "speed": 3.0,
                }
            )
        self.storage.save_activity_details(rows, replace_activity_ids=[int(activity_id)])
        diag = self.diagnostics()
        self.assertEqual(diag["fit_available_count"], 1)
        self.assertGreater(diag["exclusion_reason_counts"].get("LOW_HR_COVERAGE", 0), 0)
        self.assertEqual(diag["usable_measurement_count"], 0)

    def test_missing_fit_and_lt2_together(self):
        self.seed_load_blocks([1.0], lt2=False)
        diag = self.diagnostics()
        self.assertEqual(diag["fit_available_count"], 0)
        self.assertEqual(diag["missing_historical_lt2_count"], diag["total_running_activity_count"])
        reasons = diag["exclusion_reason_counts"]
        self.assertGreater(reasons.get("FIT_FILE_MISSING", 0), 0)
        self.assertGreater(reasons.get("MISSING_HISTORICAL_LT2", 0), 0)
        self.assertEqual(diag["coverage_matrix"]["no_fit_without_valid_lt2"], diag["total_running_activity_count"])
        self.assertEqual(sum(diag["coverage_matrix"].values()), diag["total_running_activity_count"])

    def test_coverage_matrix_is_exclusive_and_complete(self):
        _blocks, load_ids = self.seed_load_blocks([1.0, 2.0, 3.0, 4.0])
        self.store_series(load_ids[0][0], day=load_ids[0][1])
        diag = self.diagnostics()
        matrix = diag["coverage_matrix"]
        self.assertEqual(sum(matrix.values()), diag["total_running_activity_count"])
        self.assertEqual(diag["coverage_matrix_total"], diag["total_running_activity_count"])
        self.assertEqual(
            matrix["fit_and_valid_lt2"]
            + matrix["fit_without_valid_lt2"]
            + matrix["no_fit_with_valid_lt2"]
            + matrix["no_fit_without_valid_lt2"]
            + matrix["unresolved_fit_status"],
            diag["total_running_activity_count"],
        )
        sample = {
            "fit_available": True,
            "historical_lt2_valid": False,
            "fit_technical_error": False,
        }
        self.assertEqual(matrix_category(sample), "fit_without_valid_lt2")

    def test_reason_counts_are_per_activity_not_summed_as_activities(self):
        self.seed_load_blocks([1.0], lt2=False)
        diag = self.diagnostics()
        overlap = (
            diag["exclusion_reason_counts"].get("FIT_FILE_MISSING", 0)
            + diag["exclusion_reason_counts"].get("MISSING_HISTORICAL_LT2", 0)
        )
        self.assertGreater(overlap, diag["total_running_activity_count"])
        self.assertEqual(diag["excluded_measurement_count"], diag["total_running_activity_count"])

    def test_monthly_coverage_uses_local_dates_and_marks_partial_months(self):
        _blocks, load_ids = self.seed_load_blocks([1.0])
        self.store_series(load_ids[0][0], day=load_ids[0][1])
        diag = self.diagnostics()
        months = diag["monthly_coverage"]
        self.assertTrue(months)
        self.assertEqual(months, sorted(months, key=lambda row: row["month"]))
        self.assertTrue(all(row["running_activity_count"] > 0 for row in months))
        self.assertTrue(all(row["partial_month"] for row in months))
        self.assertEqual(sum(row["running_activity_count"] for row in months), diag["total_running_activity_count"])
        local_month = load_ids[0][1].isoformat()[:7]
        self.assertIn(local_month, {row["month"] for row in months})
        self.assertIn("belastningsperiodene", diag["monthly_coverage_scope"])

    def test_months_without_activities_are_omitted(self):
        self.seed_load_blocks([1.0])
        diag = self.diagnostics()
        self.assertTrue(all(row["fit_coverage_pct"] is not None for row in diag["monthly_coverage"]))
        self.assertNotIn("2020-01", {row["month"] for row in diag["monthly_coverage"]})

    def test_diagnostics_omit_lt2_dates_when_period_has_no_runs(self):
        self.add_lt2(datetime(2024, 1, 1, 8, tzinfo=timezone.utc))
        self.db.commit()
        diag = self.diagnostics()
        self.assertEqual(diag["total_running_activity_count"], 0)
        self.assertIsNone(diag["first_historical_lt2_date"])
        self.assertIsNone(diag["last_historical_lt2_date"])

    def test_no_valid_blocks_still_returns_diagnostics(self):
        self.seed_load_blocks([1.0], lt2=False)
        payload = self.payload()
        self.assertEqual(payload["valid_block_count"], 0)
        self.assertIn("coverage_diagnostics", payload)
        self.assertEqual(payload["status"], "INSUFFICIENT_DATA")
        self.assertEqual(payload["coverage_diagnostics"]["block_diagnostics"]["threshold_time_valid_block_count"], 0)
        self.assertIsNone(payload["correlation"]["spearman_rho"])

    def test_base_and_threshold_exclusions_are_separated(self):
        changes = [1.0]
        blocks, load_ids = self.seed_load_blocks(changes)
        self.store_series(load_ids[0][0], day=load_ids[0][1])
        payload = self.payload()
        diag = payload["coverage_diagnostics"]["block_diagnostics"]
        self.assertEqual(
            diag["possible_block_count"],
            diag["excluded_by_base_quality_count"] + diag["base_valid_block_count"],
        )
        self.assertEqual(
            diag["base_valid_block_count"],
            diag["excluded_by_threshold_time_quality_count"] + diag["threshold_time_valid_block_count"],
        )
        self.assertEqual(diag["threshold_time_valid_block_count"], payload["valid_block_count"])
        self.assertGreaterEqual(diag["excluded_by_base_quality_count"], 0)
        self.assertTrue(blocks)

    def test_one_failed_batch_does_not_mark_other_batches_as_missing_history(self):
        _blocks, load_ids = self.seed_load_blocks([1.0])
        day = load_ids[0][1]
        ids = [load_ids[0][0]]
        for _index in range(FIT_BATCH_SIZE):
            activity_id = self.next_id
            self.next_id += 1
            self.add_run(activity_id, day)
            ids.append(activity_id)
        self.db.commit()
        for activity_id in ids:
            self.store_series(activity_id, day=day)

        original = self.storage.get_activity_details_map
        calls = {"count": 0}

        def _map(activity_ids):
            calls["count"] += 1
            if calls["count"] == 1:
                raise OSError("batchfeil")
            return original(activity_ids)

        self.storage.get_activity_details_map = _map
        try:
            diag = self.diagnostics()
        finally:
            self.storage.get_activity_details_map = original

        self.assertGreaterEqual(calls["count"], 2)
        self.assertGreater(diag["technical_error_count"], 0)
        self.assertLess(diag["technical_error_count"], diag["total_running_activity_count"])
        self.assertGreater(diag["fit_available_count"], 0)
        self.assertEqual(diag["missing_historical_lt2_count"], 0)
        self.assertEqual(diag["exclusion_reason_counts"].get("FIT_FILE_MISSING", 0), 0)
        self.assertEqual(diag["exclusion_reason_counts"].get("MISSING_HISTORICAL_LT2", 0), 0)

    def test_diagnostics_do_not_add_database_or_fit_reads(self):
        _blocks, load_ids = self.seed_load_blocks([1.0, 2.0])
        for activity_id, day in load_ids:
            self.store_series(activity_id, day=day)
        statements = []

        def _count(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", _count)
        map_calls = []
        original_map = self.storage.get_activity_details_map
        original_details = self.storage.get_activity_details

        def _map(activity_ids):
            map_calls.append(list(activity_ids))
            return original_map(activity_ids)

        detail_calls = []

        def _details(activity_id, force_reload=False):
            detail_calls.append(activity_id)
            return original_details(activity_id, force_reload)

        self.storage.get_activity_details_map = _map
        self.storage.get_activity_details = _details
        try:
            payload = self.payload()
        finally:
            event.remove(self.engine, "before_cursor_execute", _count)
            self.storage.get_activity_details_map = original_map
            self.storage.get_activity_details = original_details

        self.assertEqual(detail_calls, [])
        self.assertEqual(len(map_calls), 1)
        history_selects = [item for item in statements if "lactate_threshold_history" in item]
        self.assertEqual(len(history_selects), 1)
        self.assertIn("coverage_diagnostics", payload)

    def test_existing_correlation_and_dose_response_are_unchanged_by_diagnostics(self):
        changes = [0.2, 0.5, 0.8, 1.1, -0.4, -0.8, 1.6, -1.2]
        _blocks, load_ids = self.seed_load_blocks(changes)
        near_seconds = [10, 20, 30, 40, 50, 60, 70, 80]
        for (activity_id, day), seconds in zip(load_ids, near_seconds):
            start = datetime.combine(day, datetime.min.time()).replace(hour=8, tzinfo=timezone.utc)
            rows = []
            for index in range(121):
                rows.append(
                    {
                        "activity_id": int(activity_id),
                        "timestamp": start + timedelta(seconds=index),
                        "heart_rate": 160 if index < seconds else 140,
                        "speed": 3.0,
                    }
                )
            self.storage.save_activity_details(rows, replace_activity_ids=[int(activity_id)])
        payload = self.payload()
        self.assertEqual(payload["correlation"]["status"], "VALID")
        self.assertEqual(payload["valid_block_count"], 8)
        self.assertEqual(payload["dose_response"]["status"], "DESCRIPTIVE_ONLY")
        self.assertGreater(payload["dose_response"]["group_count_with_data"], 0)
        self.assertEqual(
            payload["coverage_diagnostics"]["usable_measurement_count"],
            payload["measurable_activity_count"],
        )
        self.assertEqual(payload["fit_coverage_pct"], 100.0)

    def test_storage_statuses_stay_compatible_for_existing_consumers(self):
        missing_found, missing_status = self.storage.get_activity_details_map([1])
        self.assertEqual(missing_found, {})
        self.assertEqual(missing_status["1"], "file_missing")
        self.store_series(800010, day=date(2026, 6, 1))
        found, status = self.storage.get_activity_details_map([800010, 800011, "bad-id"])
        self.assertIn("800010", found)
        self.assertEqual(status["800010"], "available")
        self.assertEqual(status["800011"], "activity_not_found")
        self.assertEqual(status["bad-id"], "invalid_activity_id")
        self.assertNotEqual(status["800011"], "processing_error")

    def test_loader_preserves_status_without_extra_reads_for_invalid_ids(self):
        calls = []

        class Storage:
            def get_activity_details_map(self, activity_ids):
                calls.append(list(activity_ids))
                return {}, {str(activity_id): "activity_not_found" for activity_id in activity_ids}

        found, status, reads = load_fit_series_map(Storage(), ["12", "bad", "13"])
        self.assertEqual(found, {})
        self.assertEqual(reads, 1)
        self.assertEqual(calls, [[12, 13]])
        self.assertEqual(status["bad"], "invalid_activity_id")
        self.assertEqual(status["12"], "activity_not_found")


if __name__ == "__main__":
    unittest.main()
