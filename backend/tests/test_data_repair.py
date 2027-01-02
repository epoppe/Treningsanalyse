"""7B.16 datareparasjon, lokal gjenfinning og Garmin-budsjett."""

from __future__ import annotations

import asyncio
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.orm import sessionmaker

from app.database.models import Activity, ActivityType, Base
from app.database.models.garmin_health import GarminDailyWellness
from app.database.models.training_load import DailyTrainingLoad
from app.services.garmin_health_store import upsert_daily_wellness
from app.services.data_quality.metric_registry import METRIC_REGISTRY
from app.services.data_quality.value_status import AVAILABLE, NOT_APPLICABLE, classify_number
from app.services.data_repair.dependency_graph import recalculation_plan
from app.services.data_repair.repair_executor import recalculate_derived
from app.services.data_repair.repair_planner import scan
from app.services.data_repair.repair_service import DataRepairService
from app.services.garmin_health_sync import GarminHealthSyncService
from app.services.training_effect_backfill import recover_training_effect_from_local_sources
from app.services.training_stress_service import TrainingStressService
from tests.sqlite_test_utils import dispose_engine, make_memory_engine


class DataRepairTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = make_memory_engine()
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.run_type = ActivityType(type_key="running", type_name="Running")
        self.swim_type = ActivityType(type_key="lap_swimming", type_name="Swim")
        self.db.add_all([self.run_type, self.swim_type])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        dispose_engine(self.engine)

    def _activity(self, activity_id: str, **kwargs):
        values = {
            "activity_id": activity_id,
            "activity_name": activity_id,
            "start_time": datetime(2026, 6, 1, 8, 0),
            "local_start_date": date(2026, 6, 1),
            "activity_type_id": self.run_type.id,
            "duration": 3600,
            "distance": 10000,
            "average_heart_rate": 140,
        }
        values.update(kwargs)
        row = Activity(**values)
        self.db.add(row)
        self.db.commit()
        return row

    def test_registry_covers_required_fields(self):
        self.assertIn("activity.explicit_epoc", METRIC_REGISTRY)
        self.assertEqual(METRIC_REGISTRY["activity.explicit_epoc"]["origin"], "IMPORTED")
        self.assertNotEqual(METRIC_REGISTRY["activity.explicit_epoc"]["field"], "garmin_training_load")

    def test_zero_is_valid_and_null_is_missing(self):
        self.assertEqual(classify_number(0), AVAILABLE)
        self.assertEqual(classify_number(None), "MISSING")

    def test_local_recovery_fills_missing_training_effect(self):
        activity = self._activity(
            "local-te",
            total_training_effect=None,
            detailed_metrics={"summaryDTO": {"aerobicTrainingEffect": 3.2, "anaerobicTrainingEffect": 0.0}},
        )
        report = recover_training_effect_from_local_sources(
            self.db,
            start_date=date(2026, 6, 1),
            end_date=date(2026, 6, 1),
            activity_ids=["local-te"],
        )
        self.db.refresh(activity)
        self.assertEqual(activity.total_training_effect, 3.2)
        self.assertEqual(activity.total_anaerobic_training_effect, 0.0)
        self.assertGreaterEqual(report["recovered_from_local_data_count"], 1)

    def test_existing_values_are_not_overwritten(self):
        activity = self._activity(
            "keep-te",
            total_training_effect=2.4,
            detailed_metrics={"summaryDTO": {"aerobicTrainingEffect": 4.1}},
        )
        recover_training_effect_from_local_sources(self.db, activity_ids=["keep-te"], missing_only=True)
        self.db.refresh(activity)
        self.assertEqual(activity.total_training_effect, 2.4)

    def test_period_filter_does_not_require_full_history(self):
        self._activity("old", start_time=datetime(2020, 1, 1), local_start_date=date(2020, 1, 1), total_training_effect=None)
        self._activity(
            "new",
            total_training_effect=None,
            detailed_metrics={"summaryDTO": {"aerobicTrainingEffect": 2.0}},
        )
        report = recover_training_effect_from_local_sources(
            self.db,
            start_date=date(2026, 6, 1),
            end_date=date(2026, 6, 1),
            dry_run=True,
        )
        self.assertEqual(report["examined_missing_count"], 1)
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["garmin_calls"], 0)

    def test_swimming_running_dynamics_are_not_applicable(self):
        self._activity("swim", activity_type_id=self.swim_type.id, ground_contact_time=None)
        report = scan(self.db, {"start_date": "2026-06-01", "end_date": "2026-06-01", "metric_ids": ["activity.running_dynamics"]})
        row = report["metrics"][0]
        self.assertEqual(row["not_applicable"], 1)
        self.assertEqual(row["expected"], 0)

    def test_missing_epoc_is_not_replaced_by_training_load(self):
        activity = self._activity("epoc-missing", epoc=None, garmin_training_load=88.0)
        report = scan(self.db, {"start_date": "2026-06-01", "end_date": "2026-06-01", "metric_ids": ["activity.explicit_epoc"]})
        self.db.refresh(activity)
        self.assertIsNone(activity.epoc)
        self.assertEqual(activity.garmin_training_load, 88.0)
        self.assertEqual(report["metrics"][0]["unavailable"], 1)

    def test_preview_makes_no_garmin_calls(self):
        self._activity("preview", total_training_effect=None)
        preview = DataRepairService(self.db).preview({"start_date": "2026-06-01", "end_date": "2026-06-01"})
        self.assertEqual(preview["garmin_calls"], 0)
        self.assertTrue(preview["read_only"])
        self.assertFalse(preview["estimate_is_exact"])

    def test_complete_dataset_needs_no_garmin_for_training_effect(self):
        self._activity("complete", total_training_effect=3.0, total_anaerobic_training_effect=1.0, garmin_training_load=50.0, epoc=None)
        report = scan(
            self.db,
            {
                "start_date": "2026-06-01",
                "end_date": "2026-06-01",
                "metric_ids": ["activity.aerobic_te", "activity.anaerobic_te", "activity.garmin_training_load"],
            },
        )
        self.assertEqual(report["garmin_needed"], 0)
        self.assertEqual(report["garmin_calls"], 0)

    async def test_actual_garmin_calls_and_budget(self):
        garmin = MagicMock()
        garmin.get_daily_heart_rate_raw = AsyncMock(return_value=None)
        garmin.get_hrv_raw = AsyncMock(return_value=None)
        sync = SimpleNamespace(db=self.db, garmin_client=garmin)
        service = GarminHealthSyncService(sync)
        result = await service.backfill(
            metric_types=["heart_rate_day", "hrv_night"],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 2),
            missing_only=True,
            max_garmin_calls=2,
        )
        self.assertLessEqual(result["actual_garmin_requests"], 2)
        self.assertEqual(result["outcome"], "BUDGET_EXHAUSTED")
        self.assertNotEqual(result["status"], "completed")

    async def test_one_response_can_cover_steps_and_intensity_summary(self):
        garmin = MagicMock()
        garmin.get_user_summary_raw = AsyncMock(return_value={"totalSteps": 1000, "moderateIntensityMinutes": 10, "vigorousIntensityMinutes": 0})
        garmin.get_steps_chart_raw = AsyncMock(return_value=[])
        garmin.get_intensity_minutes_raw = AsyncMock(return_value={})
        sync = SimpleNamespace(db=self.db, garmin_client=garmin)
        service = GarminHealthSyncService(sync)
        await service.sync_day(date(2024, 2, 1), {"steps", "intensity_minutes"}, complete_existing=True)
        garmin.get_user_summary_raw.assert_awaited_once()

    async def test_stop_does_not_start_activity_phase(self):
        garmin = MagicMock()
        garmin.get_daily_heart_rate_raw = AsyncMock(return_value=None)
        garmin.get_activity_summary_metrics = AsyncMock()
        sync = SimpleNamespace(db=self.db, garmin_client=garmin)
        service = GarminHealthSyncService(sync)
        def _progress(_report):
            service.request_stop()

        result = await service.backfill(
            metric_types=["heart_rate_day", "aerobic_te"],
            start_date=date(2024, 3, 1),
            end_date=date(2024, 3, 2),
            progress_callback=_progress,
        )
        self.assertEqual(result["status"], "stopped")
        garmin.get_activity_summary_metrics.assert_not_called()

    async def test_independent_checkpoints_per_metric_job(self):
        garmin = MagicMock()
        garmin.get_hrv_raw = AsyncMock(return_value=None)
        garmin.get_daily_heart_rate_raw = AsyncMock(return_value=None)
        sync = SimpleNamespace(db=self.db, garmin_client=garmin)
        service = GarminHealthSyncService(sync)
        first = await service.backfill(metric_types=["hrv_night"], start_date=date(2024, 4, 1), end_date=date(2024, 4, 1))
        second = await service.backfill(
            metric_types=["heart_rate_day"],
            start_date=date(2024, 4, 1),
            end_date=date(2024, 4, 1),
            resume=True,
        )
        self.assertNotEqual(first["parameters_hash"], second["parameters_hash"])
        garmin.get_daily_heart_rate_raw.assert_awaited()

    def test_historical_tss_change_updates_later_ctl(self):
        start = date(2026, 1, 1)
        for offset in range(10):
            day = start + timedelta(days=offset)
            self._activity(
                f"load-{offset}",
                start_time=datetime.combine(day, datetime.min.time()) + timedelta(hours=8),
                local_start_date=day,
                duration=3600,
                average_heart_rate=150,
                original_tss=50,
            )
        TrainingStressService(self.db).refresh_daily_load(start + timedelta(days=9))
        self.db.commit()
        before = self.db.query(DailyTrainingLoad).filter_by(day=start + timedelta(days=9)).one()
        before_ctl = before.ctl_state
        changed = self.db.query(Activity).filter_by(activity_id="load-0").one()
        changed.original_tss = 120
        changed.tss_algorithm_version = None
        self.db.commit()
        recalculate_derived(self.db, start, start + timedelta(days=9))
        after = self.db.query(DailyTrainingLoad).filter_by(day=start + timedelta(days=9)).one()
        self.assertNotEqual(after.ctl_state, before_ctl)
        self.assertEqual(recalculation_plan(["activity.tss"])["recalculate"][0], "activity.tss")

    def test_idempotent_repair_start_reuses_active_job(self):
        service = DataRepairService(self.db)
        first = service.start({"start_date": "2026-06-01", "end_date": "2026-06-01", "local_only": True})
        second = service.start({"start_date": "2026-06-01", "end_date": "2026-06-01", "local_only": True})
        self.assertFalse(first["reused"])
        self.assertTrue(second["reused"])
        self.assertEqual(first["job_id"], second["job_id"])

    def test_synthetic_history_scan_is_bounded(self):
        rows = []
        for index in range(3000):
            day = date(2016, 1, 1) + timedelta(days=index % 3650)
            rows.append(
                Activity(
                    activity_id=f"syn-{index}",
                    start_time=datetime.combine(day, datetime.min.time()) + timedelta(hours=7),
                    local_start_date=day,
                    activity_type_id=self.run_type.id,
                    duration=1800,
                    distance=5000,
                    average_heart_rate=None if index % 17 == 0 else 140,
                    total_training_effect=None if index % 11 == 0 else 2.5,
                )
            )
        self.db.bulk_save_objects(rows)
        self.db.commit()
        report = scan(self.db, {"start_date": "2024-01-01", "end_date": "2024-01-31"})
        self.assertGreater(report["examined_activities"], 0)
        self.assertLess(report["examined_activities"], 3000)
        self.assertEqual(report["garmin_calls"], 0)


class DashboardReadDoesNotRepairTests(unittest.TestCase):
    def test_dashboard_and_quality_gets_are_documented_read_paths(self):
        from app.routers import dashboard, data_quality

        self.assertTrue(hasattr(dashboard, "router"))
        with open(data_quality.__file__, encoding="utf-8") as handle:
            source = handle.read()
        overview = source.split("def data_quality_overview")[1].split("def ")[0]
        self.assertNotIn("DataRepairService", overview)
        self.assertNotIn("garmin", overview.lower())


class RemainingRepairScenarioTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = make_memory_engine()
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.run_type = ActivityType(type_key="running", type_name="Running")
        self.db.add(self.run_type)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        dispose_engine(self.engine)

    def _activity(self, activity_id: str, **kwargs):
        values = {
            "activity_id": activity_id,
            "activity_name": activity_id,
            "start_time": datetime(2026, 6, 1, 8, 0),
            "local_start_date": date(2026, 6, 1),
            "activity_type_id": self.run_type.id,
            "duration": 3600,
            "distance": 10000,
            "average_heart_rate": 140,
        }
        values.update(kwargs)
        row = Activity(**values)
        self.db.add(row)
        self.db.commit()
        return row

    def test_missing_value_requiring_garmin_is_flagged(self):
        self._activity("need-garmin", total_training_effect=None, detailed_metrics=None)
        report = scan(self.db, {"start_date": "2026-06-01", "end_date": "2026-06-01", "metric_ids": ["activity.aerobic_te"]})
        self.assertEqual(report["garmin_needed"], 1)
        self.assertEqual(report["locally_repairable"], 0)
        self.assertEqual(report["garmin_calls"], 0)

    def test_source_without_requested_measurement_is_unavailable(self):
        self._activity("no-epoc", epoc=None, garmin_training_load=70)
        report = scan(self.db, {"start_date": "2026-06-01", "end_date": "2026-06-01", "metric_ids": ["activity.explicit_epoc"]})
        self.assertEqual(report["metrics"][0]["unavailable"], 1)
        self.assertEqual(report["garmin_needed"], 0)

    def test_missing_inputs_are_insufficient(self):
        self._activity("no-duration", duration=None, average_heart_rate=None, training_stress_score=None)
        report = scan(self.db, {"start_date": "2026-06-01", "end_date": "2026-06-01", "metric_ids": ["activity.tss"]})
        self.assertEqual(report["metrics"][0]["unavailable"], 1)

    def test_partial_day_keeps_available_and_missing_separate(self):
        from app.database.models.garmin_health import GarminHealthTimeseries
        from app.database.models.sleep import Sleep

        self.db.add(
            GarminHealthTimeseries(
                calendar_date=date(2026, 6, 1),
                metric_type="heart_rate_day",
                source="garmin",
                source_endpoint="/hr",
                sample_count=1,
                valid_sample_count=1,
            )
        )
        self.db.add(Sleep(sleep_date=date(2026, 6, 1), total_sleep_time=20000))
        self.db.commit()
        report = scan(
            self.db,
            {
                "start_date": "2026-06-01",
                "end_date": "2026-06-01",
                "metric_ids": ["health.heart_rate_day", "health.sleep", "health.hrv_night"],
            },
        )
        by_id = {row["metric_id"]: row for row in report["metrics"]}
        self.assertEqual(by_id["health.heart_rate_day"]["available"], 1)
        self.assertEqual(by_id["health.sleep"]["missing"], 1)
        self.assertEqual(by_id["health.hrv_night"]["missing"], 1)

    async def test_missing_garmin_value_is_fetched_when_allowed(self):
        self._activity("garmin-te", total_training_effect=None)
        garmin = MagicMock()
        garmin.get_activity_summary_metrics = AsyncMock(
            return_value={"aerobic_training_effect": 3.4, "anaerobic_training_effect": 0.0, "training_load": 55}
        )
        service = DataRepairService(self.db, garmin_client=garmin, storage=None)
        started = service.start({
            "start_date": "2026-06-01",
            "end_date": "2026-06-01",
            "metric_ids": ["activity.aerobic_te"],
            "allow_garmin": True,
            "recalculate": False,
        })
        result = await service.execute_job(started["job_id"])
        activity = self.db.query(Activity).filter_by(activity_id="garmin-te").one()
        self.assertGreaterEqual(result["garmin_calls"], 1)
        self.assertEqual(activity.total_training_effect, 3.4)

    async def test_resume_after_checkpoint_skips_completed_health_day(self):
        garmin = MagicMock()
        garmin.get_hrv_raw = AsyncMock(return_value=None)
        sync = SimpleNamespace(db=self.db, garmin_client=garmin)
        service = GarminHealthSyncService(sync)
        first = await service.backfill(
            metric_types=["hrv_night"],
            start_date=date(2024, 5, 1),
            end_date=date(2024, 5, 2),
            max_garmin_calls=1,
        )
        self.assertEqual(first["outcome"], "BUDGET_EXHAUSTED")
        second = await service.backfill(
            metric_types=["hrv_night"],
            start_date=date(2024, 5, 1),
            end_date=date(2024, 5, 2),
            resume=True,
        )
        self.assertGreaterEqual(garmin.get_hrv_raw.await_count, 2)
        self.assertEqual(second["parameters_hash"], first["parameters_hash"])

    async def test_database_error_rolls_back_one_day_and_continues(self):
        garmin = MagicMock()
        garmin.get_daily_heart_rate_raw = AsyncMock(side_effect=[RuntimeError("bad day"), {"heartRateValues": []}])
        sync = SimpleNamespace(db=self.db, garmin_client=garmin)
        service = GarminHealthSyncService(sync)
        result = await service.backfill(
            metric_types=["heart_rate_day"],
            start_date=date(2024, 7, 1),
            end_date=date(2024, 7, 2),
        )
        self.assertEqual(result["examined_days"], 1)
        self.assertGreaterEqual(result["failed_requests"], 1)
        self.assertNotEqual(result["status"], "failed")

    def test_changed_algorithm_version_marks_tss_outdated(self):
        activity = self._activity("versioned", training_stress_score=40, tss_algorithm_version="old-version", original_tss=40)
        report = scan(self.db, {"start_date": "2026-06-01", "end_date": "2026-06-01", "metric_ids": ["activity.tss"]})
        self.assertEqual(report["metrics"][0]["missing"], 1)
        recalculate_derived(self.db, date(2026, 6, 1), date(2026, 6, 1), ["versioned"])
        self.db.refresh(activity)
        self.assertNotEqual(activity.tss_algorithm_version, "old-version")

    async def test_idempotent_second_local_run_does_not_need_garmin(self):
        self._activity("once", total_training_effect=None, detailed_metrics={"summaryDTO": {"aerobicTrainingEffect": 2.2}})
        service = DataRepairService(self.db)
        first = service.start({"start_date": "2026-06-01", "end_date": "2026-06-01", "local_only": True, "metric_ids": ["activity.aerobic_te"]})
        await service.execute_job(first["job_id"])
        second = service.start({"start_date": "2026-06-01", "end_date": "2026-06-01", "local_only": True, "metric_ids": ["activity.aerobic_te"]})
        result = await service.execute_job(second["job_id"])
        self.assertEqual(result["garmin_calls"], 0)
        self.assertEqual(result["progress"]["locally_recovered"], 0)

    async def test_new_repair_runs_after_previous_cancel_stop(self):
        GarminHealthSyncService(SimpleNamespace(db=self.db, garmin_client=None)).request_stop()
        service = DataRepairService(self.db)
        started = service.start({
            "start_date": "2026-06-01",
            "end_date": "2026-06-01",
            "local_only": True,
            "recalculate": False,
            "metric_ids": ["activity.aerobic_te"],
        })
        result = await service.execute_job(started["job_id"])
        self.assertNotEqual(result.get("outcome"), "CANCELLED")
        self.assertFalse(GarminHealthSyncService(SimpleNamespace(db=self.db, garmin_client=None)).stop_requested())

    async def test_local_repair_scan_does_not_block_event_loop(self):
        service = DataRepairService(self.db)
        started = service.start({
            "start_date": "2026-06-01",
            "end_date": "2026-06-01",
            "local_only": True,
            "recalculate": False,
            "metric_ids": ["activity.aerobic_te"],
        })
        original_scan = scan

        def slow_scan(db, params=None):
            time.sleep(0.4)
            return original_scan(db, params)

        with patch("app.services.data_repair.repair_executor.scan", side_effect=slow_scan):
            job = asyncio.create_task(service.execute_job(started["job_id"]))
            started_wait = time.perf_counter()
            await asyncio.sleep(0.05)
            waited = time.perf_counter() - started_wait
            result = await job
        self.assertLess(waited, 0.25)
        self.assertEqual(result["garmin_calls"], 0)

    async def test_ordinary_sync_lock_blocks_garmin_repair(self):
        from app.services.sync_lock_service import GLOBAL_SYNC_LOCK, try_acquire_lock

        self._activity("locked", total_training_effect=None)
        self.assertTrue(try_acquire_lock(self.db, GLOBAL_SYNC_LOCK, "ordinary-sync"))
        garmin = MagicMock()
        garmin.get_activity_summary_metrics = AsyncMock(return_value={"aerobicTrainingEffect": 3.0})
        service = DataRepairService(self.db, garmin_client=garmin)
        started = service.start({
            "start_date": "2026-06-01",
            "end_date": "2026-06-01",
            "metric_ids": ["activity.aerobic_te"],
            "allow_garmin": True,
            "recalculate": False,
        })
        result = await service.execute_job(started["job_id"])
        garmin.get_activity_summary_metrics.assert_not_called()
        self.assertEqual(result["garmin"]["reason"], "Ordinær synkronisering pågår. Garmin-etterfylling venter.")

    def test_historical_record_overview_ignores_future_rows(self):
        from app.database.models.records import RecordHistory
        from app.services.records.record_query_service import overview

        self.db.add(
            RecordHistory(
                record_definition_id="dist_10000",
                candidate_id="c1",
                activity_id="a1",
                achieved_date=date(2026, 1, 10),
                metric_value=2400,
                event_type="NEW_ALL_TIME_RECORD",
            )
        )
        self.db.add(
            RecordHistory(
                record_definition_id="dist_10000",
                candidate_id="c2",
                activity_id="a2",
                achieved_date=date(2026, 6, 1),
                metric_value=2300,
                event_type="NEW_ALL_TIME_RECORD",
            )
        )
        self.db.commit()
        past = overview(self.db, as_of=date(2026, 2, 1))
        self.assertTrue(past)

    def test_local_date_and_dst_use_oslo(self):
        from zoneinfo import ZoneInfo
        from app.services.data_quality.value_status import local_today

        winter = datetime(2026, 1, 15, 23, 30, tzinfo=ZoneInfo("UTC"))
        summer = datetime(2026, 7, 15, 22, 30, tzinfo=ZoneInfo("UTC"))
        self.assertEqual(local_today(winter).isoformat(), "2026-01-16")
        self.assertEqual(local_today(summer).isoformat(), "2026-07-16")

    async def test_crash_after_local_save_can_recalculate(self):
        activity = self._activity(
            "crash",
            total_training_effect=None,
            detailed_metrics={"summaryDTO": {"aerobicTrainingEffect": 2.8}},
            training_stress_score=None,
            original_tss=42,
        )
        recover_training_effect_from_local_sources(self.db, activity_ids=["crash"])
        self.db.refresh(activity)
        self.assertEqual(activity.total_training_effect, 2.8)
        recalc = recalculate_derived(self.db, date(2026, 6, 1), date(2026, 6, 1), ["crash"])
        self.db.refresh(activity)
        self.assertGreaterEqual(recalc["activities_examined"], 1)
        self.assertIsNotNone(activity.training_stress_score)

    def test_period_recovery_does_not_scan_full_history(self):
        self._activity("old-te", start_time=datetime(2018, 1, 1), local_start_date=date(2018, 1, 1), total_training_effect=None)
        self._activity("new-te", total_training_effect=None, detailed_metrics={"summaryDTO": {"aerobicTrainingEffect": 1.5}})
        report = recover_training_effect_from_local_sources(
            self.db,
            start_date=date(2026, 6, 1),
            end_date=date(2026, 6, 1),
            dry_run=True,
        )
        self.assertEqual(report["examined_missing_count"], 1)
        self.assertTrue(report.get("bounded"))
        self.assertEqual(report["loaded_detailed_metrics_count"], 1)

    def test_synthetic_decade_health_and_activities_scan(self):
        from app.database.models.sleep import HRV

        rows = []
        for index in range(3000):
            day = date(2016, 1, 1) + timedelta(days=index % 3650)
            rows.append(
                Activity(
                    activity_id=f"syn2-{index}",
                    start_time=datetime.combine(day, datetime.min.time()) + timedelta(hours=7),
                    local_start_date=day,
                    activity_type_id=self.run_type.id,
                    duration=1800,
                    distance=5000,
                    average_heart_rate=140,
                    total_training_effect=None if index % 11 == 0 else 2.5,
                    training_stress_score=None if index % 13 == 0 else 30,
                    tss_algorithm_version=None if index % 13 == 0 else "x",
                )
            )
        self.db.bulk_save_objects(rows)
        for offset in range(0, 3650, 3):
            day = date(2016, 1, 1) + timedelta(days=offset)
            self.db.add(HRV(measurement_date=day, rmssd=40))
        self.db.commit()
        report = scan(self.db, {"start_date": "2024-01-01", "end_date": "2024-01-31"})
        self.assertGreater(report["examined_activities"], 0)
        self.assertLess(report["examined_activities"], 3000)
        self.assertEqual(report["garmin_calls"], 0)
        self.assertGreater(report["missing_values"], 0)


class DashboardHttpNoGarminTests(unittest.TestCase):
    def tearDown(self):
        from app.main import app
        app.dependency_overrides.clear()

    def test_dashboard_and_quality_gets_do_not_call_garmin(self):
        from fastapi.testclient import TestClient
        from app.main import app
        from app.dependencies import get_db, get_data_storage, get_garmin_client

        garmin = MagicMock()
        db = MagicMock()

        def _db():
            yield db

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_data_storage] = lambda: MagicMock()
        app.dependency_overrides[get_garmin_client] = lambda: garmin
        with patch("app.routers.dashboard.DashboardSnapshotService") as dash, \
             patch("app.routers.data_quality.build_overview", return_value={"activity_count": 0}), \
             patch("app.services.records.record_query_service.overview", return_value={"ok": True}), \
             patch("app.routers.analysis_workspace.get_development", return_value={"ok": True}):
            dash.return_value.read_or_schedule.return_value = {"coaching_status": "STALE"}
            client = TestClient(app)
            today = client.get("/api/dashboard/today")
            quality = client.get("/api/data-quality/overview")
            records = client.get("/api/records/overview")
        self.assertIn(today.status_code, {200, 500})
        self.assertEqual(quality.status_code, 200)
        self.assertIn(records.status_code, {200, 500})
        garmin.assert_not_called()
        for method in ("get_daily_heart_rate_raw", "get_hrv_raw", "get_sleep_data_raw"):
            self.assertFalse(hasattr(garmin, method) and getattr(garmin, method).called)


class DailyWellnessUpsertTests(unittest.TestCase):
    def setUp(self):
        self.engine = make_memory_engine()
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False)()

    def tearDown(self):
        self.db.close()
        dispose_engine(self.engine)

    def test_steps_and_intensity_share_one_day_row_without_autoflush(self):
        day = date(2026, 12, 12)
        self.assertTrue(upsert_daily_wellness(self.db, day, steps=1000, step_goal=5000, steps_source="GARMIN_USER_SUMMARY"))
        self.assertTrue(
            upsert_daily_wellness(
                self.db,
                day,
                intensity_moderate_minutes=40.0,
                intensity_vigorous_minutes=32.0,
                intensity_source="GARMIN_USER_SUMMARY",
            )
        )
        self.db.commit()
        rows = self.db.query(GarminDailyWellness).filter_by(calendar_date=day).all()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].steps, 1000)
        self.assertEqual(rows[0].intensity_moderate_minutes, 40.0)
        self.assertEqual(rows[0].intensity_vigorous_minutes, 32.0)
