"""Garmin via ekte klient, falsk transport og egen SQLite-fil per test."""

import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import requests
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database.models import Activity, Base, SyncState
from app.services.activity_coverage import covered_dates
from app.services.garmin_auth import GarminRateLimitError, GarminReauthRequiredError
from app.services.garmin_client import GarminClient
from app.services.sync_modules import activity_sync_service as importer
from app.services.sync_modules.metric_isolation import (
    IsolatedMetricCalculator,
    merge_pending_metric_ids,
    update_derived_metrics_state,
)
from app.services.sync_run_service import create_sync_run
from app.services.sync_service import SyncService


DAY = datetime(2026, 1, 1, tzinfo=timezone.utc)


def row(key=1, day=DAY, **values):
    return {
        "activityId": key,
        "startTimeGMT": day.isoformat(),
        "activityType": {"typeKey": "running"},
        "distance": 5000,
        "duration": 1500,
        **values,
    }


class GarminImportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        engine = create_engine(f"sqlite:///{Path(tmp.name) / 'import.db'}")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.session = sessionmaker(bind=engine, autoflush=False)
        self.db = self.session()
        self.addCleanup(self.db.close)
        self.run = create_sync_run(self.db, job_type="activities_sync")
        self.client = object.__new__(GarminClient)
        self.client.auth = Mock(is_authenticated=True)
        self.client.get_lactate_threshold_info = AsyncMock(return_value=None)
        self.client.get_activity_details = AsyncMock(return_value=None)
        self.storage = Mock()
        self.storage.existing_fit_ids.return_value = set()
        self.sync = SyncService(self.client, self.storage, self.db)
        self.sleep = self.enterContext(patch("app.services.garmin_client.asyncio.sleep"))
        self.enterContext(patch.object(settings, "ACTIVITY_TIMEZONE", "Europe/Oslo"))
        self.enterContext(patch.object(settings, "ACTIVITY_SYNC_OVERLAP_DAYS", 7))

    async def sync_pages(self, *pages, end=DAY, list_only=True, **kwargs):
        self.client.auth.connectapi.side_effect = pages
        return await self.sync.sync_activities(
            DAY, end, sync_run_id=self.run.id, skip_fit_download=list_only, **kwargs,
        )

    def state(self):
        return self.db.query(SyncState).filter_by(key="activities").one_or_none()

    async def test_empty_is_confirmed_and_does_not_need_activity_rows(self):
        result = await self.sync_pages([])
        self.assertEqual(result["sync_status"], "SUCCESS_EMPTY")
        self.assertTrue(result["success"])
        self.assertIsNone(result["error_category"])
        self.assertEqual(self.state().last_synced_date, DAY.date())
        self.assertEqual(covered_dates(self.db, DAY.date(), DAY.date()), {DAY.date()})
        self.assertTrue(self.run.checkpoint["complete"])
        self.assertEqual(self.run.checkpoint["processed"], 0)

    async def test_provider_failures_never_confirm_empty_or_advance_checkpoint(self):
        failure = requests.HTTPError(response=SimpleNamespace(status_code=500, headers={}))
        for error, status, attempts in (
            (GarminRateLimitError("429"), "RATE_LIMITED", 3),
            (failure, "PROVIDER_ERROR", 3),
            (json.JSONDecodeError("bad", "x", 0), "INVALID_RESPONSE", 1),
            ({"unexpected": []}, "INVALID_RESPONSE", 1),
            ([{"activityId": "invalid"}], "INVALID_RESPONSE", 1),
            (GarminReauthRequiredError("401"), "AUTH_REQUIRED", 1),
            (requests.Timeout(), "TIMEOUT", 3),
        ):
            with self.subTest(status=status):
                self.client.auth.connectapi.reset_mock()
                result = await self.sync_pages(*([error] * attempts), [])
                self.assertEqual(result["sync_status"], status)
                self.assertEqual(result["error_category"], status)
                self.assertFalse(result["success"])
                self.assertIsNone(self.run.checkpoint)
                self.assertIsNone(self.state())
                self.assertFalse(covered_dates(self.db, DAY.date(), DAY.date()))
                self.assertEqual(self.client.auth.connectapi.call_count, attempts)

    async def test_invalid_start_time_never_advances_checkpoint(self):
        result = await self.sync_pages([row(), {"activityId": 2}], [])
        self.assertEqual(result["sync_status"], "INVALID_RESPONSE")
        self.assertIsNone(self.run.checkpoint)
        self.assertIsNone(self.state())

    async def test_extended_sync_stops_on_expired_login(self):
        self.client.auth.authenticate.side_effect = GarminReauthRequiredError("401")
        self.sync.sync_health_data = AsyncMock()
        result = await self.sync.sync_activities_with_fit_data(DAY, DAY)
        self.assertEqual(result["sync_status"], "AUTH_REQUIRED")
        self.assertFalse(result["success"])
        self.sync.sync_health_data.assert_not_awaited()
        self.client.auth.connectapi.assert_not_called()

    async def test_network_break_on_second_page_discards_unconfirmed_interval(self):
        result = await self.sync_pages([row()], *[requests.ConnectionError()] * 3)
        self.assertEqual(result["sync_status"], "NETWORK_ERROR")
        self.assertFalse(result["success"])
        self.assertIsNone(self.state())
        self.assertIsNone(self.run.checkpoint)
        self.assertEqual(self.db.query(Activity).count(), 0)

    async def test_multi_page_duplicates_and_repeated_page(self):
        result = await self.sync_pages([row(), row(2)], [row("2"), row(3)], [])
        self.assertEqual(result["inserted"], 3)
        self.assertEqual(self.db.query(Activity).count(), 3)
        prior = self.run.checkpoint
        result = await self.sync_pages([row()], [row()], end=DAY + timedelta(days=1))
        self.assertEqual(result["sync_status"], "INVALID_RESPONSE")
        self.assertEqual(self.run.checkpoint, prior)
        self.assertEqual(self.state().last_synced_date, DAY.date())

    async def test_restart_from_last_confirmed_interval(self):
        end = DAY + timedelta(days=100)
        result = await self.sync_pages([row()], [], [row(2, end)], *[requests.ConnectionError()] * 3, end=end)
        self.assertEqual(result["sync_status"], "PARTIAL_SUCCESS")
        self.assertFalse(result["success"])
        self.assertEqual(result["error_category"], "NETWORK_ERROR")
        self.assertEqual(result["periods_synced"], 1)
        boundary = DAY.date() + timedelta(days=89)
        self.assertEqual(self.state().last_synced_date, boundary)
        self.assertEqual(self.run.checkpoint["last_confirmed_date"], boundary.isoformat())
        self.assertFalse(self.run.checkpoint["complete"])
        self.assertEqual(len(covered_dates(self.db, DAY.date(), end.date())), 90)
        self.assertEqual(self.db.query(Activity).count(), 1)
        self.db.close()
        self.client.auth.connectapi.reset_mock()
        result = await self.sync_pages([row(2, end)], [], end=end)
        first = self.client.auth.connectapi.call_args_list[0].kwargs["params"]
        self.assertEqual(first["startDate"], (boundary + timedelta(days=1)).isoformat())
        self.assertEqual(result["sync_status"], "SUCCESS")
        self.assertEqual(self.db.query(Activity).count(), 2)
        self.assertEqual(self.state().last_synced_date, end.date())

    async def test_db_failure_in_second_batch_never_advances_watermark(self):
        original = self.sync.activity_sync._commit_activity_batch
        with patch.object(importer, "ACTIVITY_SYNC_COMMIT_BATCH_SIZE", 1), \
                patch.object(self.sync.activity_sync, "_commit_activity_batch") as commit:
            def fail_second():
                if commit.call_count == 2:
                    raise RuntimeError("disk")
                original()
            commit.side_effect = fail_second
            result = await self.sync_pages([row(2), row()], [])
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(self.db.query(Activity).one().activity_id, "1")
        self.assertIsNone(self.state())
        self.assertFalse(covered_dates(self.db, DAY.date(), DAY.date()))
        self.assertIsNone(self.run.checkpoint["last_confirmed_date"])
        self.assertFalse(self.run.checkpoint["complete"])

    async def test_overlap_finds_late_upload_and_preserves_richer_values(self):
        end = DAY + timedelta(days=14)
        await self.sync_pages([row(1, end, averageHR=140)], [], end=end)
        self.client.auth.connectapi.reset_mock()
        result = await self.sync_pages([row(1, end), row(2, end - timedelta(days=6))], [], end=end)
        params = self.client.auth.connectapi.call_args_list[0].kwargs["params"]
        self.assertEqual(params["startDate"], "2026-01-08")
        self.assertEqual(result["activity_ids"], ["2"])
        self.assertEqual(result["unchanged_count"], 1)
        self.assertEqual(self.db.get(Activity, "1").average_heart_rate, 140)
        self.assertTrue(self.run.checkpoint["complete"])

    async def test_historical_update_and_identical_reimport_do_not_download_existing_fit(self):
        source = row(activityTrainingLoad=123, epoc=35, trainingStressScore=66)
        await self.sync_pages([source], [])
        activity = self.db.get(Activity, "1")
        self.assertEqual(activity.garmin_training_load, 123)
        self.assertEqual(activity.original_tss, 66)
        self.assertEqual(activity.epoc, 35)
        activity.detailed_metrics = {"records": [{"heart_rate": 123}]}
        self.db.commit()
        self.storage.existing_fit_ids.return_value = {"1"}
        with patch.object(importer, "run_metric_batch_async", return_value={"summary": {}}) as metrics:
            for changes, expected in (({}, 0), ({"epoc": 38}, 1), ({"activityName": "Ny tittel"}, 1)):
                source.update(changes)
                result = await self.sync_pages([source], [], list_only=False, ignore_sync_state=True)
                self.assertEqual(result["updated_count"], expected)
                self.assertEqual(result["unchanged_count"], 1 - expected)
                self.assertEqual(metrics.await_args.args[1], ["1"] if expected else [])
        self.assertEqual(activity.epoc, 38)
        self.assertEqual(activity.activity_name, "Ny tittel")
        self.client.get_activity_details.assert_not_awaited()

    async def test_reused_source_preserves_enrichment_without_current_threshold_leak(self):
        self.client.get_lactate_threshold_info.return_value = {"heart_rate_bpm": 175, "speed_mps": 4}
        with patch.object(importer, "run_metric_batch_async", return_value={"summary": {}}):
            await self.sync_pages([row(averageHR=140)], [], list_only=False)
        activity = self.db.get(Activity, "1")
        self.assertIsNone(activity.lactate_threshold_speed)
        self.assertIsNone(activity.lactate_threshold_heart_rate)
        activity.average_heart_rate = 141
        self.db.commit()
        result = await self.sync_pages([row(averageHR=140)], [])
        self.assertEqual(result["unchanged_count"], 1)
        self.assertEqual(activity.average_heart_rate, 141)
        result = await self.sync_pages([row(averageHR=146, lactateThresholdHeartRate=170)], [])
        self.assertEqual(result["updated_count"], 1)
        self.assertEqual(activity.average_heart_rate, 146)
        self.assertEqual(activity.lactate_threshold_heart_rate, 170)

    async def test_fit_selection_uses_limit_and_one_metric_pass(self):
        self.client.get_activity_details.return_value = b"fit"
        self.sync._parse_fit_data = Mock(return_value={"records": [{"heart_rate": 125}]})
        self.sync.fit_sync._to_parquet_records = Mock(return_value=[{"activity_id": 1}])
        indoor = row(3, activityType={"typeKey": "indoor_running"})
        with patch.object(importer, "run_metric_batch_async", return_value={"summary": {}}) as metrics:
            result = await self.sync_pages([row(), row(2), indoor], [], list_only=False, fit_data_limit=1)
        self.assertEqual(result["fit_data_result"]["success_count"], 1)
        self.client.get_activity_details.assert_awaited_once_with("1")
        metrics.assert_awaited_once_with(self.db, ["1", "2", "3"])
        self.assertEqual(self.db.get(Activity, "1").detailed_metrics["records"][0]["heart_rate"], 125)
        self.assertEqual(result["fit_data_result"]["remaining_count"], 1)
        self.assertEqual(self.state().meta["pending_fit_ids"], ["2"])
        self.db.close()
        self.client.auth.connectapi.side_effect = [[]]
        self.client.get_activity_details.reset_mock()
        later = DAY + timedelta(days=60)
        with patch.object(importer, "run_metric_batch_async", return_value={"summary": {}}) as metrics:
            result = await self.sync.sync_activities(later, later, fit_data_limit=1)
        self.client.get_activity_details.assert_awaited_once_with("2")
        metrics.assert_awaited_once_with(self.db, ["2"])
        self.assertEqual(result["fit_data_result"]["remaining_count"], 0)
        self.assertEqual(self.state().meta["pending_fit_ids"], [])

    async def test_failed_fit_does_not_block_deferred_candidates(self):
        with patch.object(importer, "run_metric_batch_async", return_value={"summary": {}}):
            result = await self.sync_pages([row(), row(2)], [], list_only=False, fit_data_limit=1)
            self.assertEqual(result["fit_data_result"]["failed_count"], 1)
            self.assertEqual(result["fit_data_result"]["deferred_count"], 1)
            self.assertEqual(self.state().meta["pending_fit_ids"], ["2", "1"])
            self.client.get_activity_details.reset_mock()
            await self.sync_pages([row(), row(2)], [], list_only=False, fit_data_limit=1)
            self.client.get_activity_details.assert_awaited_once_with("2")

    async def test_another_fit_import_can_resolve_queued_id(self):
        with patch.object(importer, "run_metric_batch_async", return_value={"summary": {}}):
            await self.sync_pages([row()], [], list_only=False, fit_data_limit=0)
            self.assertEqual(self.state().meta["pending_fit_ids"], ["1"])
            self.db.get(Activity, "1").detailed_metrics = {"records": [{"heart_rate": 140}]}
            self.db.commit()
            self.storage.existing_fit_ids.return_value = {"1"}
            await self.sync_pages([], list_only=False)
        self.client.get_activity_details.assert_not_awaited()
        self.assertEqual(self.state().meta["pending_fit_ids"], [])

    async def test_sync_keeps_base_commit_outside_metric_failure(self):
        visible = []

        async def fail_after_base(db, ids):
            with self.session() as reader:
                visible.append(reader.get(Activity, "1") is not None)
                visible.append(bool(covered_dates(reader, DAY.date(), DAY.date())))
            raise RuntimeError("worker")

        with patch.object(importer, "run_metric_batch_async", side_effect=fail_after_base):
            result = await self.sync_pages([row()], [], list_only=False)
        self.assertEqual(visible, [True, True])
        self.assertTrue(result["success"])
        self.assertEqual(result["metrics_confidence"], "reduced")
        self.assertEqual(merge_pending_metric_ids(self.db, []), ["1"])
        self.assertIsNotNone(self.db.get(Activity, "1"))

    async def test_empty_sync_retries_snapshot_without_activity_ids(self):
        update_derived_metrics_state(self.db, snapshot_timed_out=True)
        with patch.object(IsolatedMetricCalculator, "recalculate_snapshots_async",
                          return_value={"ok": True}) as snapshots:
            result = await self.sync_pages([], list_only=False)
        self.assertEqual(result["sync_status"], "SUCCESS_EMPTY")
        snapshots.assert_awaited_once()

    async def test_garmin_date_at_midnight_dst_and_when_travelling(self):
        sources = [
            row(1, startTimeGMT="2025-12-31T23:30:00Z"),
            row(2, startTimeGMT="2026-01-01T23:00:00Z", startTimeLocal="2026-01-01T18:00:00"),
            row(3, startTimeGMT="2026-01-01T23:00:00Z", timeZone="America/New_York"),
        ]
        await self.sync_pages(sources, [])
        for key in ("1", "2", "3"):
            self.assertEqual(self.db.get(Activity, key).local_start_date, date(2026, 1, 1))
        self.assertEqual(self.db.get(Activity, "1").start_time, datetime(2025, 12, 31, 23, 30))
        fallback, pair, named = (
            self.db.query(SyncState).filter_by(key=f"activity_source:{key}").one().meta
            for key in ("1", "2", "3")
        )
        self.assertTrue(fallback["timezone_uncertain"])
        self.assertEqual(fallback["timezone"], "Europe/Oslo")
        self.assertFalse(pair["timezone_uncertain"])
        self.assertEqual(pair["utc_offset_seconds"], -18000)
        self.assertEqual(named["timezone"], "America/New_York")
        self.assertEqual(named["utc_offset_seconds"], -18000)
        await self.sync_pages([row(2, startTimeGMT="2026-01-01T23:00:00Z")], [])
        self.assertEqual(self.db.get(Activity, "2").local_start_date, date(2026, 1, 1))
