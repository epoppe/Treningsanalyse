"""Integrasjonstester for historisk oppbygging av stabile løpssegmenter."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from sqlalchemy.orm import sessionmaker

from app.database.migrations import run_migrations
from app.database.models import (
    Activity,
    ActivityType,
    SteadyRunningSegmentRecord,
    SteadyRunningSegmentState,
    SyncState,
)
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from app.services.sync_lock_service import release_lock, try_acquire_lock
from scripts.rebuild_steady_running_segments import (
    LEGACY_CHECKPOINT_KEY,
    LOCK_NAME,
    RebuildError,
    checkpoint_key,
    load_checkpoint,
    main,
    run_rebuild,
)
from tests.sqlite_test_utils import dispose_engine, file_sqlite_url, make_file_engine


START = datetime(2026, 6, 1, 8, 0, 0)


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _series(activity_id: str, start: datetime, *, heart_rate: float = 145.0) -> pd.DataFrame:
    rows = []
    distance = 0.0
    for index in range(20 * 60 + 1):
        rows.append(
            {
                "activity_id": int(activity_id),
                "timestamp": start + timedelta(seconds=index),
                "speed": 3.0,
                "heart_rate": heart_rate,
                "distance": distance,
                "altitude": 40.0,
                "cadence": 82.0,
                "temperature": 10.0,
            }
        )
        distance += 3.0
    return pd.DataFrame(rows)


class RebuildSteadyRunningSegmentsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "rebuild.db"
        self.data_dir = self.root / "data"
        self.data_dir.mkdir()
        self.url = file_sqlite_url(self.db_path)
        self.engine = make_file_engine(self.url)
        run_migrations(self.engine, self.url, backup_before=False)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.run_type = ActivityType(type_key="running", type_name="Løping")
        self.db.add(self.run_type)
        self.db.commit()
        self.frames = []
        for index in range(6):
            activity_id = str(100 + index)
            start = START + timedelta(hours=index)
            self.db.add(
                Activity(
                    activity_id=activity_id,
                    activity_name=f"Økt {activity_id}",
                    start_time=start,
                    local_start_date=start.date(),
                    activity_type_id=self.run_type.id,
                )
            )
            self.frames.append(_series(activity_id, start))
        self.db.commit()
        self._write_parquet(self.frames)

    def tearDown(self):
        self.db.close()
        dispose_engine(self.engine)
        self.tmp.cleanup()

    def _write_parquet(self, frames):
        pd.concat(frames, ignore_index=True).to_parquet(self.data_dir / "activity_details.parquet", index=False)

    def rebuild(self, **kwargs):
        params = {
            "database_path": self.db_path,
            "data_dir": self.data_dir,
            "start": START.date(),
            "end": START.date(),
            "apply": True,
            "batch_size": 2,
        }
        params.update(kwargs)
        return run_rebuild(**params)

    def checkpoint(self, activity_id=None, start=None, end=None):
        self.db.expire_all()
        return load_checkpoint(
            self.db,
            checkpoint_key(start or START.date(), end or START.date(), activity_id),
        )

    def cli(self, *args):
        return main(
            [
                "--database",
                str(self.db_path),
                "--data-dir",
                str(self.data_dir),
                *args,
            ]
        )

    def segment_snapshot(self):
        rows = (
            self.db.query(SteadyRunningSegmentRecord)
            .order_by(SteadyRunningSegmentRecord.activity_id, SteadyRunningSegmentRecord.segment_index)
            .all()
        )
        return [
            (
                row.activity_id,
                row.segment_index,
                row.start_offset_seconds,
                row.end_offset_seconds,
                row.mean_speed_mps,
                row.mean_heart_rate,
            )
            for row in rows
        ]

    def test_first_build_and_identical_rerun_uses_cache(self):
        first = self.rebuild()
        self.assertEqual(first["job_status"], "COMPLETE")
        self.assertEqual(first["examined_activities"], 6)
        self.assertEqual(first["calculated"] + first["no_valid_segment_activities"], 6)
        self.assertGreater(first["approved_segments"], 0)
        second = self.rebuild()
        self.assertEqual(second["cache_hits"], 6)
        self.assertEqual(second["calculated"], 0)
        self.assertEqual(self.db.query(SteadyRunningSegmentRecord).count(), first["approved_segments"])

    def test_interrupt_after_two_batches_and_resume_matches_uninterrupted_run(self):
        uninterrupted = self.rebuild()
        expected = self.segment_snapshot()
        self.assertEqual(uninterrupted["job_status"], "COMPLETE")
        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SyncState).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.commit()

        interrupted = self.rebuild(max_batches=2)
        self.assertEqual(interrupted["job_status"], "PAUSED")
        self.assertEqual(interrupted["examined_activities"], 4)
        resumed = self.rebuild(resume=True)
        self.assertEqual(resumed["job_status"], "COMPLETE")
        self.assertEqual(self.segment_snapshot(), expected)

    def test_crash_after_store_before_checkpoint_is_safe(self):
        calls = {"count": 0}
        original = __import__("scripts.rebuild_steady_running_segments", fromlist=["save_checkpoint"]).save_checkpoint

        def flaky(db, key, meta):
            calls["count"] += 1
            if calls["count"] == 1:
                raise RuntimeError("sjekkpunkt feilet")
            return original(db, key, meta)

        with patch("scripts.rebuild_steady_running_segments.save_checkpoint", side_effect=flaky):
            with self.assertRaises(RuntimeError):
                self.rebuild()
        self.assertGreater(self.db.query(SteadyRunningSegmentRecord).count(), 0)
        self.assertIsNone(self.checkpoint())
        finished = self.rebuild()
        self.assertEqual(finished["job_status"], "COMPLETE")
        self.assertEqual(finished["examined_activities"], 6)
        ids = [row.activity_id for row in self.db.query(SteadyRunningSegmentRecord).all()]
        self.assertEqual(len(ids), len(set(zip(
            [row.activity_id for row in self.db.query(SteadyRunningSegmentRecord).all()],
            [row.segment_index for row in self.db.query(SteadyRunningSegmentRecord).all()],
        ))))

    def test_changed_fit_series_recalculates_one_activity(self):
        self.rebuild()
        changed = list(self.frames)
        changed[1] = _series("101", START + timedelta(hours=1), heart_rate=150.0)
        self._write_parquet(changed)
        result = self.rebuild()
        self.assertEqual(result["recalculated"], 1)
        self.assertEqual(result["cache_hits"], 5)

    def test_changed_algorithm_version_and_parameter_hash_rebuild(self):
        self.rebuild()
        with patch("app.services.steady_running_segment_service.ALGORITHM_VERSION", "steady-run-test"), patch(
            "app.services.steady_running_segment_store.ALGORITHM_VERSION", "steady-run-test"
        ), patch("scripts.rebuild_steady_running_segments.segment_service.ALGORITHM_VERSION", "steady-run-test"):
            versioned = self.rebuild()
        self.assertEqual(versioned["recalculated"] + versioned["no_valid_segment_activities"], 6)
        with patch("app.services.steady_running_segment_service.MIN_SEGMENT_SECONDS", 240.0):
            params = self.rebuild()
        self.assertEqual(params["recalculated"] + params["no_valid_segment_activities"], 6)

    def test_missing_fit_is_not_a_technical_failure(self):
        self.frames = [frame for frame in self.frames if int(frame["activity_id"].iloc[0]) != 105]
        self._write_parquet(self.frames)
        result = self.rebuild()
        self.assertEqual(result["missing_fit_activities"], 1)
        self.assertEqual(result["errors_by_category"], {})
        self.assertEqual(result["job_status"], "COMPLETE")

    def test_corrupt_parquet_stops_without_treating_it_as_missing_fit(self):
        (self.data_dir / "activity_details.parquet").write_bytes(b"ikke parquet")
        with self.assertRaises(RebuildError):
            self.rebuild()
        self.assertEqual(self.db.query(SteadyRunningSegmentRecord).count(), 0)

    def test_calculation_error_is_retried_on_resume(self):
        def selective(db, activity_id, fit_series, activity_type_key="running", **kwargs):
            if str(activity_id) == "102":
                return {"outcome": "FAILED", "state": {"status": "FAILED"}, "segments": [], "grade_unknown_segments": []}
            from app.services.steady_running_segment_store import calculate_and_store_segments

            return calculate_and_store_segments(db, activity_id, fit_series, activity_type_key, **kwargs)

        with patch("scripts.rebuild_steady_running_segments.calculate_and_store_segments", side_effect=selective):
            failed = self.rebuild()
        self.assertEqual(failed["errors_by_category"].get("CALCULATION_ERROR"), 1)
        checkpoint = self.checkpoint()
        self.assertEqual(checkpoint["outstanding"][0]["activity_id"], "102")
        resumed = self.rebuild(resume=True)
        self.assertEqual(resumed["errors_by_category"].get("CALCULATION_ERROR", 0), 0)
        self.assertEqual(self.checkpoint()["outstanding"], [])
        self.assertTrue(
            self.db.query(SteadyRunningSegmentRecord).filter_by(activity_id="102").count() > 0
        )

    def test_reset_checkpoint_keeps_segments(self):
        self.rebuild()
        before = self.segment_snapshot()
        code = self.cli(
            "--start",
            START.date().isoformat(),
            "--end",
            START.date().isoformat(),
            "--reset-checkpoint",
        )
        self.assertEqual(code, 0)
        self.assertIsNone(self.checkpoint())
        self.assertEqual(self.segment_snapshot(), before)

    def test_concurrent_rebuild_is_rejected(self):
        self.assertTrue(try_acquire_lock(self.db, LOCK_NAME, "other-owner"))
        try:
            with self.assertRaises(RebuildError):
                self.rebuild()
        finally:
            release_lock(self.db, LOCK_NAME, "other-owner")

    def test_empty_interval_and_shared_start_time(self):
        empty = self.rebuild(start=START.date() - timedelta(days=3), end=START.date() - timedelta(days=2))
        self.assertEqual(empty["examined_activities"], 0)
        shared = START + timedelta(days=1)
        self.db.add(
            Activity(
                activity_id="201",
                start_time=shared,
                local_start_date=shared.date(),
                activity_type_id=self.run_type.id,
            )
        )
        self.db.add(
            Activity(
                activity_id="202",
                start_time=shared,
                local_start_date=shared.date(),
                activity_type_id=self.run_type.id,
            )
        )
        self.db.commit()
        self._write_parquet(self.frames + [_series("201", shared), _series("202", shared)])
        result = self.rebuild(start=shared.date(), end=shared.date(), batch_size=1)
        self.assertEqual(result["examined_activities"], 2)
        self.assertEqual(result["job_status"], "COMPLETE")

    def test_dry_run_does_not_change_sources_or_database(self):
        self.rebuild()
        db_hash = _hash(self.db_path)
        parquet_hash = _hash(self.data_dir / "activity_details.parquet")
        checkpoint = self.checkpoint()
        with patch(
            "scripts.rebuild_steady_running_segments.calculate_and_store_segments",
            side_effect=AssertionError("dry-run skal ikke lagre"),
        ), patch(
            "app.services.steady_running_segment_service.identify_steady_running_segments",
            side_effect=AssertionError("dry-run skal ikke beregne segmenter"),
        ):
            report = self.rebuild(apply=False)
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["dry_run_counts"]["current"], 6)
        self.assertEqual(_hash(self.db_path), db_hash)
        self.assertEqual(_hash(self.data_dir / "activity_details.parquet"), parquet_hash)
        self.assertEqual(self.checkpoint(), checkpoint)

    def test_at_most_one_parquet_read_per_activity(self):
        report = self.rebuild()
        self.assertEqual(report["parquet_read_count"], 6)
        again = self.rebuild()
        self.assertEqual(again["parquet_read_count"], 6)

    def test_single_activity_does_not_overwrite_full_job_checkpoint(self):
        paused = self.rebuild(max_batches=1)
        self.assertEqual(paused["job_status"], "PAUSED")
        full_before = self.checkpoint()
        self.rebuild(activity_id="105")
        full_after = self.checkpoint()
        self.assertEqual(full_after["last_activity_id"], full_before["last_activity_id"])
        self.assertEqual(full_after["processed"], full_before["processed"])
        self.assertEqual(full_after["scope"], "FULL_RANGE")
        single = self.checkpoint(activity_id="105")
        self.assertEqual(single["scope"], "SINGLE_ACTIVITY")
        self.assertEqual(single["activity_id"], "105")
        resumed = self.rebuild(resume=True)
        self.assertEqual(resumed["job_status"], "COMPLETE")
        self.assertEqual(resumed["examined_activities"], 6)
        self.assertEqual(self.checkpoint(activity_id="105")["processed"], single["processed"])

    def test_different_date_ranges_keep_independent_progress(self):
        later = START + timedelta(days=1)
        self.db.add(
            Activity(
                activity_id="301",
                start_time=later,
                local_start_date=later.date(),
                activity_type_id=self.run_type.id,
            )
        )
        self.db.commit()
        self._write_parquet(self.frames + [_series("301", later)])
        first = self.rebuild(max_batches=1)
        self.assertEqual(first["job_status"], "PAUSED")
        first_checkpoint = self.checkpoint()
        second = self.rebuild(start=later.date(), end=later.date())
        self.assertEqual(second["job_status"], "COMPLETE")
        self.assertEqual(self.checkpoint()["processed"], first_checkpoint["processed"])
        other = self.checkpoint(start=later.date(), end=later.date())
        self.assertEqual(other["processed"], 1)
        self.assertNotEqual(
            checkpoint_key(START.date(), START.date(), None),
            checkpoint_key(later.date(), later.date(), None),
        )

    def test_two_single_activities_have_separate_checkpoints(self):
        self.rebuild(activity_id="100", max_batches=1)
        self.rebuild(activity_id="101", max_batches=1)
        first = self.checkpoint(activity_id="100")
        second = self.checkpoint(activity_id="101")
        self.assertEqual(first["activity_id"], "100")
        self.assertEqual(second["activity_id"], "101")
        self.assertNotEqual(
            checkpoint_key(START.date(), START.date(), "100"),
            checkpoint_key(START.date(), START.date(), "101"),
        )

    def test_resume_allows_changed_batch_size(self):
        self.rebuild(max_batches=1, batch_size=2)
        before = self.checkpoint()
        resumed = self.rebuild(resume=True, batch_size=3)
        self.assertEqual(resumed["job_status"], "COMPLETE")
        self.assertTrue(resumed["resumed"])
        self.assertEqual(self.checkpoint()["processed"], 6)
        self.assertEqual(before["scope"], "FULL_RANGE")

    def test_resume_rejects_changed_algorithm_version(self):
        self.rebuild(max_batches=1)
        before = self.checkpoint()
        segments = self.segment_snapshot()
        with patch(
            "scripts.rebuild_steady_running_segments.segment_service.ALGORITHM_VERSION",
            "steady-run-test",
        ):
            with self.assertRaises(RebuildError) as raised:
                self.rebuild(resume=True)
        message = str(raised.exception)
        self.assertIn("algoritmeversjon", message)
        self.assertIn("ny kjøring", message.lower())
        self.assertEqual(self.checkpoint()["algorithm_version"], before["algorithm_version"])
        self.assertEqual(self.segment_snapshot(), segments)

    def test_resume_rejects_changed_parameter_hash(self):
        self.rebuild(max_batches=1)
        before = self.checkpoint()
        segments = self.segment_snapshot()
        with patch("app.services.steady_running_segment_service.MIN_SEGMENT_SECONDS", 240.0):
            with self.assertRaises(RebuildError) as raised:
                self.rebuild(resume=True)
        message = str(raised.exception)
        self.assertIn("parameterhash", message)
        self.assertIn("ny kjøring", message.lower())
        self.assertEqual(self.checkpoint()["parameter_hash"], before["parameter_hash"])
        self.assertEqual(self.segment_snapshot(), segments)

    def test_legacy_checkpoint_is_not_deleted_on_resume(self):
        self.db.add(
            SyncState(
                key=LEGACY_CHECKPOINT_KEY,
                meta={
                    "job_type": "steady_segment_rebuild",
                    "start": START.date().isoformat(),
                    "end": START.date().isoformat(),
                    "algorithm_version": ALGORITHM_VERSION,
                    "parameter_hash": parameter_hash(),
                    "status": "PAUSED",
                    "processed": 2,
                },
            )
        )
        self.db.commit()
        with self.assertRaises(RebuildError) as raised:
            self.rebuild(resume=True)
        self.assertIn("eldre sjekkpunkt", str(raised.exception))
        legacy = self.db.query(SyncState).filter_by(key=LEGACY_CHECKPOINT_KEY).one()
        self.assertEqual(legacy.meta["processed"], 2)
        self.assertIsNone(self.checkpoint())

    def test_dry_run_combined_with_reset_is_rejected(self):
        self.rebuild()
        before = _hash(self.db_path)
        checkpoint = self.checkpoint()
        code = self.cli(
            "--start",
            START.date().isoformat(),
            "--end",
            START.date().isoformat(),
            "--dry-run",
            "--reset-checkpoint",
        )
        self.assertEqual(code, 2)
        self.assertEqual(_hash(self.db_path), before)
        self.assertEqual(self.checkpoint(), checkpoint)

    def test_dry_run_cli_changes_no_database_values(self):
        self.rebuild()
        before = _hash(self.db_path)
        states = {
            row.key: dict(row.meta or {})
            for row in self.db.query(SyncState).all()
        }
        code = self.cli(
            "--start",
            START.date().isoformat(),
            "--end",
            START.date().isoformat(),
            "--dry-run",
        )
        self.assertEqual(code, 0)
        self.db.expire_all()
        after = {
            row.key: dict(row.meta or {})
            for row in self.db.query(SyncState).all()
        }
        self.assertEqual(after, states)
        self.assertEqual(_hash(self.db_path), before)

    def test_reset_during_active_job_is_rejected(self):
        self.rebuild(max_batches=1)
        checkpoint = self.checkpoint()
        self.assertTrue(try_acquire_lock(self.db, LOCK_NAME, "active-owner"))
        try:
            code = self.cli(
                "--start",
                START.date().isoformat(),
                "--end",
                START.date().isoformat(),
                "--reset-checkpoint",
            )
        finally:
            release_lock(self.db, LOCK_NAME, "active-owner")
        self.assertEqual(code, 1)
        self.assertEqual(self.checkpoint(), checkpoint)

    def test_reset_only_affects_selected_job(self):
        later = START + timedelta(days=1)
        self.db.add(
            Activity(
                activity_id="301",
                start_time=later,
                local_start_date=later.date(),
                activity_type_id=self.run_type.id,
            )
        )
        self.db.add(SyncState(key="garmin_sync", meta={"keep": True}))
        self.db.commit()
        self._write_parquet(self.frames + [_series("301", later)])
        self.rebuild(max_batches=1)
        self.rebuild(start=later.date(), end=later.date())
        segments = self.segment_snapshot()
        other = self.checkpoint(start=later.date(), end=later.date())
        code = self.cli(
            "--start",
            START.date().isoformat(),
            "--end",
            START.date().isoformat(),
            "--reset-checkpoint",
        )
        self.assertEqual(code, 0)
        self.assertIsNone(self.checkpoint())
        self.assertEqual(self.checkpoint(start=later.date(), end=later.date()), other)
        self.assertEqual(self.db.query(SyncState).filter_by(key="garmin_sync").one().meta, {"keep": True})
        self.assertEqual(self.segment_snapshot(), segments)

    def test_lost_lock_stops_further_processing(self):
        calls = {"count": 0}
        original = __import__(
            "scripts.rebuild_steady_running_segments", fromlist=["heartbeat_lock"]
        ).heartbeat_lock

        def flaky(db, lock_name, owner, ttl_seconds=3600):
            calls["count"] += 1
            if calls["count"] > 2:
                return False
            return original(db, lock_name, owner, ttl_seconds=ttl_seconds)

        with patch("scripts.rebuild_steady_running_segments.heartbeat_lock", side_effect=flaky):
            with self.assertRaises(RebuildError) as raised:
                self.rebuild()
        self.assertIn("Mistet låsen", str(raised.exception))
        self.db.expire_all()
        processed_ids = {
            row.activity_id for row in self.db.query(SteadyRunningSegmentRecord).all()
        }
        self.assertTrue(processed_ids)
        self.assertLess(len(processed_ids), 6)
        self.assertNotIn("105", processed_ids)

    def test_list_checkpoints_is_read_only_and_filtered(self):
        self.rebuild(max_batches=1)
        self.db.add(SyncState(key="garmin_last_sync", meta={"cursor": "x"}))
        self.db.commit()
        before = _hash(self.db_path)
        from io import StringIO
        from contextlib import redirect_stdout

        buffer = StringIO()
        with redirect_stdout(buffer):
            code = self.cli("--list-checkpoints")
        self.assertEqual(code, 0)
        self.assertEqual(_hash(self.db_path), before)
        listed = __import__("json").loads(buffer.getvalue())
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["scope"], "FULL_RANGE")
        self.assertEqual(listed[0]["start"], START.date().isoformat())
        self.assertEqual(listed[0]["algorithm_version"], ALGORITHM_VERSION)
        self.assertGreaterEqual(listed[0]["processed"], 1)
        self.assertTrue(listed[0]["can_resume"])
        self.assertNotIn("garmin_last_sync", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
