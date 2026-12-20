"""Inkrementell segmentberegning under ordinær synkronisering."""

from __future__ import annotations

import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pandas as pd
from sqlalchemy.orm import sessionmaker

from app.database.migrations import run_migrations
from app.database.models import (
    Activity,
    ActivityType,
    SteadyRunningSegmentRecord,
    SteadyRunningSegmentState,
)
from app.services.sync_modules.metric_isolation import confidence_payload
from app.services.sync_modules.steady_segment_sync import (
    STATE_KEY,
    run_steady_segment_batch,
    select_segment_activity_ids,
)
from app.services.sync_service import SyncService
from app.storage import DataStorage
from scripts.rebuild_steady_running_segments import run_rebuild
from tests.sqlite_test_utils import dispose_engine, file_sqlite_url, make_file_engine


START = datetime(2026, 6, 1, 8, 0, 0)
DAY = datetime(2026, 6, 1, tzinfo=timezone.utc)


def _series(activity_id: str, *, heart_rate: float = 145.0, speed=3.0, duration_s: int = 20 * 60) -> pd.DataFrame:
    rows = []
    distance = 0.0
    for index in range(duration_s + 1):
        current_speed = speed(index) if callable(speed) else speed
        rows.append(
            {
                "activity_id": int(activity_id),
                "timestamp": START + timedelta(seconds=index),
                "speed": current_speed,
                "heart_rate": heart_rate,
                "distance": distance,
                "altitude": 40.0,
                "cadence": 82.0,
                "temperature": 10.0,
            }
        )
        distance += float(current_speed)
    return pd.DataFrame(rows)


def _hang(task, conn):
    time.sleep(30)
    conn.send({"activity_id": task["activity_id"], "outcome": "CALCULATED"})
    conn.close()


def _fail(task, conn):
    conn.send(
        {
            "activity_id": task["activity_id"],
            "outcome": "FAILED",
            "timed_out": False,
            "error": "beregning feilet",
            "error_category": "calculation_error",
            "approved_segments": 0,
            "grade_unknown_segments": 0,
            "approved_duration_seconds": 0.0,
            "approved_distance_m": 0.0,
        }
    )
    conn.close()


class SyncSteadyRunningSegmentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "sync-segments.db"
        self.data_dir = self.root / "data"
        self.data_dir.mkdir()
        self.url = file_sqlite_url(self.db_path)
        self.engine = make_file_engine(self.url)
        run_migrations(self.engine, self.url, backup_before=False)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.storage = DataStorage(str(self.data_dir))
        self.types = {}
        for key in ("running", "treadmill_running", "cycling", "lap_swimming", "strength_training"):
            row = ActivityType(type_key=key, type_name=key)
            self.db.add(row)
            self.db.flush()
            self.types[key] = row.id
        self.db.commit()

    def tearDown(self):
        self.db.close()
        dispose_engine(self.engine)
        self.tmp.cleanup()

    def add_activity(self, activity_id: str, type_key: str = "running"):
        self.db.add(
            Activity(
                activity_id=activity_id,
                activity_name=f"Økt {activity_id}",
                start_time=START,
                local_start_date=START.date(),
                activity_type_id=self.types[type_key],
                average_heart_rate=145,
                max_heart_rate=170,
            )
        )
        self.db.commit()

    def write_series(self, frames):
        pd.concat(frames, ignore_index=True).to_parquet(self.data_dir / "activity_details.parquet", index=False)

    def snapshot(self, activity_id: str | None = None):
        query = self.db.query(SteadyRunningSegmentRecord).order_by(
            SteadyRunningSegmentRecord.activity_id,
            SteadyRunningSegmentRecord.segment_index,
        )
        if activity_id is not None:
            query = query.filter_by(activity_id=activity_id)
        return [
            (
                row.activity_id,
                row.segment_index,
                row.start_offset_seconds,
                row.end_offset_seconds,
                row.mean_speed_mps,
                row.mean_heart_rate,
            )
            for row in query.all()
        ]

    async def batch(self, ids, **kwargs):
        return await run_steady_segment_batch(self.db, self.storage, ids, **kwargs)

    async def test_new_outdoor_run_with_fit_is_calculated(self):
        self.add_activity("101")
        self.write_series([_series("101")])
        summary = await self.batch(["101"])
        self.assertEqual(summary["calculated"], 1)
        self.assertGreater(summary["approved_segments"], 0)
        self.assertEqual(self.db.get(SteadyRunningSegmentState, "101").status, "CALCULATED")

    async def test_new_run_without_fit_waits_without_retry(self):
        self.add_activity("102")
        summary = await self.batch(["102"])
        self.assertEqual(summary["missing_fit_data"], 1)
        self.assertEqual(summary["failed"], 0)
        self.assertEqual(summary["pending_retry"], 0)
        self.assertEqual(self.db.get(SteadyRunningSegmentState, "102").status, "MISSING_FIT_DATA")

    async def test_later_fit_download_calculates_same_activity(self):
        self.add_activity("103")
        await self.batch(["103"])
        self.write_series([_series("103")])
        summary = await self.batch(["103"])
        self.assertEqual(summary["calculated"], 1)
        self.assertGreater(len(self.snapshot("103")), 0)

    async def test_unchanged_activity_reuses_segments(self):
        self.add_activity("104")
        self.write_series([_series("104")])
        await self.batch(["104"])
        before = self.snapshot("104")
        summary = await self.batch(["104"])
        self.assertEqual(summary["cache_hits"], 1)
        self.assertEqual(summary["calculated"], 0)
        self.assertEqual(self.snapshot("104"), before)

    async def test_changed_heart_rate_recalculates(self):
        self.add_activity("105")
        self.write_series([_series("105")])
        await self.batch(["105"])
        self.write_series([_series("105", heart_rate=155.0)])
        summary = await self.batch(["105"])
        self.assertEqual(summary["recalculated"], 1)

    async def test_changed_speed_recalculates(self):
        self.add_activity("106")
        self.write_series([_series("106")])
        await self.batch(["106"])
        self.write_series([_series("106", speed=3.2)])
        summary = await self.batch(["106"])
        self.assertEqual(summary["recalculated"], 1)

    async def test_valid_run_without_stable_segments(self):
        self.add_activity("107")
        self.write_series([_series("107", speed=lambda index: 4.2 if (index // 60) % 2 == 0 else 2.4, duration_s=30 * 60)])
        summary = await self.batch(["107"])
        self.assertEqual(summary["no_valid_segments"], 1)
        self.assertEqual(summary["pending_retry"], 0)
        self.assertEqual(summary["failed"], 0)

    async def test_treadmill_and_other_types_are_excluded(self):
        for activity_id, type_key in (
            ("201", "treadmill_running"),
            ("202", "cycling"),
            ("203", "lap_swimming"),
            ("204", "strength_training"),
        ):
            self.add_activity(activity_id, type_key)
        self.write_series([_series("201"), _series("202")])
        summary = await self.batch(["201", "202", "203", "204"])
        self.assertEqual(summary["activities_checked"], 0)
        self.assertEqual(self.db.query(SteadyRunningSegmentState).count(), 0)

    async def test_several_activities_in_one_sync(self):
        self.add_activity("111")
        self.add_activity("112")
        self.write_series([_series("111"), _series("112")])
        summary = await self.batch(["111", "112"])
        self.assertEqual(summary["calculated"], 2)
        self.assertEqual(summary["activities_checked"], 2)

    async def test_same_activity_in_several_phases_is_counted_once(self):
        self.add_activity("113")
        self.write_series([_series("113")])
        summary = await self.batch(["113", "113"])
        self.assertEqual(summary["activities_checked"], 1)
        self.assertEqual(summary["calculated"], 1)

    async def test_calculation_error_isolated_and_previous_segments_survive(self):
        self.add_activity("114")
        self.write_series([_series("114")])
        await self.batch(["114"])
        before = self.snapshot("114")
        activity = self.db.get(Activity, "114")
        activity.average_heart_rate = 150
        self.db.commit()
        summary = await self.batch(["114"], activity_target=_fail)
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(self.snapshot("114"), before)
        self.assertEqual(self.db.get(Activity, "114").average_heart_rate, 150)
        self.assertEqual(summary["pending_retry"], 1)

    async def test_hanging_segment_calculation_times_out(self):
        self.add_activity("115")
        self.write_series([_series("115")])
        started = time.monotonic()
        summary = await self.batch(["115"], timeout_seconds=1, activity_target=_hang)
        self.assertEqual(summary["timed_out"], 1)
        self.assertEqual(summary["failed"], 1)
        self.assertLess(time.monotonic() - started, 8)
        self.assertEqual(self.snapshot("115"), [])

    async def test_retry_succeeds_on_next_sync(self):
        self.add_activity("116")
        self.write_series([_series("116")])
        failed = await self.batch(["116"], activity_target=_fail)
        self.assertEqual(failed["pending_retry"], 1)
        retried = await self.batch([])
        self.assertEqual(retried["calculated"], 1)
        self.assertEqual(retried["pending_retry"], 0)
        self.assertGreater(len(self.snapshot("116")), 0)

    async def test_retry_without_new_garmin_activities(self):
        self.add_activity("117")
        self.write_series([_series("117")])
        await self.batch(["117"], activity_target=_fail)
        selected = select_segment_activity_ids(self.db, [])
        self.assertEqual(selected, ["117"])
        summary = await self.batch([])
        self.assertEqual(summary["calculated"], 1)

    async def test_ordinary_metrics_survive_segment_failure(self):
        self.add_activity("118")
        self.write_series([_series("118")])
        activity = self.db.get(Activity, "118")
        activity.training_stress_score = 42.0
        self.db.commit()
        before = confidence_payload(self.db)
        summary = await self.batch(["118"], activity_target=_fail)
        self.db.expire_all()
        self.assertEqual(self.db.get(Activity, "118").training_stress_score, 42.0)
        self.assertTrue(summary["segment_analysis_incomplete"])
        self.assertEqual(confidence_payload(self.db)["confidence_factor"], before["confidence_factor"])
        self.assertEqual(confidence_payload(self.db)["metrics_confidence"], "normal")

    async def test_repeated_sync_does_not_duplicate_segments(self):
        self.add_activity("119")
        self.write_series([_series("119")])
        await self.batch(["119"])
        first = self.snapshot("119")
        await self.batch(["119"])
        self.assertEqual(self.snapshot("119"), first)
        self.assertEqual(len(first), len({(row[0], row[1]) for row in first}))

    async def test_sync_result_and_no_extra_garmin_calls(self):
        self.add_activity("120")
        client = Mock()
        client.initialize = AsyncMock(return_value=True)
        client.initialize_or_raise = AsyncMock(return_value=True)
        client.get_activities = AsyncMock(return_value=[])
        client.get_activity_details = AsyncMock(return_value=None)
        client.get_lactate_threshold_info = AsyncMock(return_value=None)
        self.write_series([_series("120")])
        sync = SyncService(client, self.storage, self.db)
        with patch(
            "app.services.sync_modules.activity_sync_service.run_metric_batch_async",
            AsyncMock(return_value={"summary": {"metrics_confidence": "normal", "confidence_factor": 1.0}}),
        ):
            result = await sync.sync_activities(DAY, DAY, ignore_sync_state=True)
        self.assertIn("steady_running_segments", result)
        self.assertEqual(result["steady_running_segments"]["calculated"], 0)
        client.get_activity_details.assert_not_awaited()
        # Ventende aktivitet utenfor fersk liste behandles ikke som historisk massejobb.
        summary = await self.batch(["120"])
        self.assertEqual(summary["calculated"], 1)
        client.get_activity_details.assert_not_awaited()

    async def test_fit_download_path_calculates_after_metrics(self):
        self.add_activity("121")
        client = Mock()
        client.initialize = AsyncMock(return_value=True)
        client.get_activity_details = AsyncMock(return_value=b"fit")
        sync = SyncService(client, self.storage, self.db)
        frame = _series("121")
        parquet_records = frame.to_dict("records")
        json_records = []
        for record in parquet_records:
            item = dict(record)
            item["timestamp"] = item["timestamp"].isoformat()
            json_records.append(item)
        sync.fit_sync.parse_fit_data = Mock(return_value={"records": json_records})
        sync.fit_sync._to_parquet_records = Mock(return_value=parquet_records)
        with patch(
            "app.services.sync_modules.metric_isolation.IsolatedMetricCalculator.calculate_async",
            AsyncMock(return_value={"activity_id": "121", "negative_split_calculated": False, "decoupling_calculated": False}),
        ), patch(
            "app.services.sync_modules.metric_isolation.IsolatedMetricCalculator.recalculate_snapshots_async",
            AsyncMock(return_value={"ok": True}),
        ), patch(
            "app.services.route_analysis_service.RouteAnalysisService.analyze_activity",
            Mock(return_value={}),
        ), patch.object(
            sync,
            "sync_activity_weather_for_activity",
            AsyncMock(return_value=False),
        ):
            ok, metrics = await sync.fit_sync.download_and_store_fit_file(121)
        self.assertTrue(ok)
        self.assertEqual(client.get_activity_details.await_count, 1)
        self.assertEqual(metrics["steady_running_segments"]["calculated"], 1)
        self.assertGreater(len(self.snapshot("121")), 0)

    async def test_segments_match_historical_rebuild(self):
        self.add_activity("122")
        self.write_series([_series("122")])
        await self.batch(["122"])
        synced = self.snapshot("122")
        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.commit()
        rebuilt = run_rebuild(
            database_path=self.db_path,
            data_dir=self.data_dir,
            start=START.date(),
            end=START.date(),
            apply=True,
            activity_id="122",
        )
        self.assertEqual(rebuilt["job_status"], "COMPLETE")
        self.db.expire_all()
        self.assertEqual(self.snapshot("122"), synced)

    async def test_retry_limit_keeps_older_failures_bounded(self):
        from app.database.models import SyncState

        retries = {}
        for index in range(6):
            activity_id = str(300 + index)
            self.add_activity(activity_id)
            retries[activity_id] = {
                "attempts": 1,
                "status": "pending",
                "quarantined": False,
                "next_retry_at": "2026-01-01T00:00:00+00:00",
            }
        self.db.add(SyncState(key=STATE_KEY, meta={"retry_by_activity_id": retries}))
        self.db.commit()
        selected = select_segment_activity_ids(self.db, [], retry_limit=5)
        self.assertEqual(len(selected), 5)
        self.assertEqual(len(retries), 6)
