"""SQLite-kontrakt for retry, proveniens og relevansvindu."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.database.models.activity import Activity
from app.database.models.metric_provenance import MetricProvenance
from app.database.models.sync_state import SyncState
from app.services.sync_modules import metric_isolation as isolation


class MetricRetryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = temp.name
        self.url = f"sqlite:///{Path(temp.name) / 'retry.db'}"
        engine = create_engine(self.url)
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.session = sessionmaker(bind=engine)
        self.db = self.session()
        self.addCleanup(self.db.close)
        self.now = datetime(2026, 12, 20, tzinfo=timezone.utc)
        clock = patch.object(isolation, "_now", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.calc = isolation.IsolatedMetricCalculator(self.db)
        self.addCleanup(self.calc.close)

    def _stored(self):
        with self.session() as db:
            return db.query(SyncState).filter_by(key=isolation.STATE_KEY).one().meta

    def _quality(self):
        with self.session() as db:
            return db.query(MetricProvenance).filter_by(
                metric_key="derived_metrics", entity_id="22",
            ).one().quality_status

    async def test_spawn_reads_committed_base_and_writes_to_separate_session(self):
        self.db.add(Activity(activity_id="22", start_time=self.now, duration=3600, intensity_factor=0.8))
        self.db.commit()
        with patch.dict(os.environ, {
            "DATABASE_URL": self.url,
            "TRAININGSANALYSE_DATA_DIR": self.root,
            "SKIP_GARMIN_INIT": "true",
        }):
            batch = await isolation.run_metric_batch_async(self.db, ["404", "22", "22"])
        self.assertEqual(batch["summary"]["missing_data_activity_ids"], ["404"])
        self.assertEqual(batch["summary"]["skipped_activity_ids"], [])
        self.assertEqual(batch["summary"]["total_activities"], 2)
        self.assertEqual(isolation.merge_pending_metric_ids(self.db, []), [])
        self.assertEqual(isolation.merge_pending_metric_ids(self.db, ["404"]), ["404"])
        self.assertEqual(isolation.confidence_payload(self.db)["metrics_confidence"], "normal")
        self.assertEqual(batch["summary"]["tss"], 1)
        self.assertTrue(batch["snapshot"]["ok"], batch["snapshot"])
        with self.session() as db:
            self.assertGreater(db.get(Activity, "22").training_stress_score, 0)
            self.assertEqual(self._stored()["skipped_activity_ids"], ["404"])

    async def test_timeout_backoff_quarantine_and_targeted_manual_recovery(self):
        isolation.update_derived_metrics_state(self.db, succeeded=["22"])
        success = self.now.isoformat()
        self.now += timedelta(days=1)
        with patch.object(self.calc, "_run", return_value=None):
            await self.calc.calculate_async("22")
        self.assertEqual(self._quality(), "timeout")
        self.assertEqual(self._stored()["retry_by_activity_id"]["22"]["attempts"], 1)
        self.assertEqual(isolation.merge_pending_metric_ids(self.db, ["1", "22", "22"]), ["1", "22"])
        error = {"activity_id": "22", "errors": ["Lagringsfeil: rollback"]}
        with patch.object(self.calc, "_run", return_value=error):
            self.calc.calculate("22")
            self.assertEqual(self._quality(), "calculation_error")
            self.assertEqual(self._stored()["timed_out_activity_ids"], [])
            self.assertEqual(isolation.merge_pending_metric_ids(self.db, ["22", "1"]), ["1"])
            self.now += isolation.METRIC_RETRY_DELAY
            self.assertEqual(isolation.merge_pending_metric_ids(self.db, []), ["22"])
            self.calc.calculate("22")
        record = self._stored()["retry_by_activity_id"]["22"]
        self.assertEqual(record["attempts"], 3)
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["error_category"], "calculation_error")
        self.assertEqual(record["last_success_at"], success)
        self.assertNotEqual(record["first_failed_at"], record["last_failed_at"])
        self.assertEqual(record["algorithm_version"], isolation.ALGORITHM_VERSION)
        self.assertEqual(record["last_error"], error["errors"][0])
        self.assertTrue(record["quarantined"])
        self.assertIsNone(record["next_retry_at"])
        self.now += timedelta(days=90)
        self.assertEqual(isolation.merge_pending_metric_ids(self.db, ["22"]), [])
        isolation.update_derived_metrics_state(self.db, skipped=["other"])
        with patch.object(self.calc, "_run", side_effect=[{"activity_id": "22"}, {"ok": True}]) as worker:
            result = await isolation.retry_pending_metrics(self.db, ["22", "none", "22"], calculator=self.calc)
        self.assertEqual(worker.call_count, 2)
        self.assertEqual(result["summary"]["total_activities"], 1)
        self.assertEqual(self._quality(), "ok")
        self.assertEqual(self._stored()["skipped_activity_ids"], ["other"])
        self.assertNotIn("22", self._stored()["retry_by_activity_id"])

    async def test_snapshot_recovers_on_empty_batch_after_cooldown_and_manual_retry(self):
        with patch.object(self.calc, "_run", return_value={"ok": True}):
            self.calc.recalculate_snapshots()
        success = self.now.isoformat()
        self.now += timedelta(days=1)
        with patch.object(self.calc, "_run", return_value={"ok": False, "error": "snapshot"}):
            self.calc.recalculate_snapshots()
            self.assertTrue(isolation.snapshot_retry_due(self.db))
            batch = await isolation.run_metric_batch_async(self.db, [], calculator=self.calc)
            self.assertTrue(batch["summary"]["snapshot_failed"])
            self.assertFalse(batch["summary"]["snapshot_timed_out"])
            self.assertEqual(batch["summary"]["snapshot_error_category"], "calculation_error")
        self.assertEqual(isolation.confidence_payload(self.db)["metrics_confidence"], "reduced")
        self.assertEqual(isolation.confidence_payload(self.db, activity_id="unrelated")["metrics_confidence"], "normal")
        self.assertFalse(isolation.snapshot_retry_due(self.db))
        self.now += isolation.METRIC_RETRY_DELAY
        with patch.object(self.calc, "_run", return_value=None) as worker:
            isolation.run_metric_batch(self.db, [], calculator=self.calc)
            isolation.run_metric_batch(self.db, [], calculator=self.calc)
            worker.assert_called_once()
        retry = self._stored()["snapshot_retry"]
        self.assertEqual(retry["attempts"], 3)
        self.assertEqual(retry["status"], "failed")
        self.assertEqual(retry["error_category"], "timeout")
        self.assertEqual(retry["last_success_at"], success)
        with patch.object(self.calc, "_run", return_value={"ok": True}):
            await isolation.retry_pending_metrics(self.db, calculator=self.calc)
        self.assertEqual(self._stored()["snapshot_retry"]["status"], "ok")
        self.assertEqual(isolation.confidence_payload(self.db)["metrics_confidence"], "normal")

    async def test_snapshot_only_manual_retry_and_explicit_empty_selection(self):
        isolation.update_derived_metrics_state(self.db, snapshot_timed_out=True)
        with patch.object(self.calc, "_run", return_value={"ok": True}) as worker:
            none = await isolation.retry_pending_metrics(self.db, [], calculator=self.calc)
            self.assertTrue(none["snapshot"]["skipped"])
            worker.assert_not_called()
            await isolation.retry_pending_metrics(self.db, calculator=self.calc)
            worker.assert_called_once()
        self.assertFalse(self._stored()["snapshot_timed_out"])
        self.assertIsNone(self._stored()["snapshot_failed_at"])

    def test_version_change_reopens_both_queues_after_restart(self):
        for _ in range(isolation.MAX_METRIC_ATTEMPTS):
            isolation.update_derived_metrics_state(
                self.db, skipped=["22", "22"], timed_out=["22"], snapshot_failed=True,
            )
        with self.session() as db:
            self.assertFalse(isolation.snapshot_retry_due(db))
            self.assertEqual(isolation.merge_pending_metric_ids(db, []), [])
            with patch.object(isolation, "ALGORITHM_VERSION", "isolated-next"):
                self.assertTrue(isolation.snapshot_retry_due(db))
                self.assertEqual(isolation.merge_pending_metric_ids(db, []), ["22"])
                meta = isolation.update_derived_metrics_state(db, timed_out=["22"], snapshot_failed=True)
        for record in (meta["snapshot_retry"], meta["retry_by_activity_id"]["22"]):
            self.assertEqual(record["status"], "pending")
            self.assertEqual(record["attempts"], 1)
            self.assertEqual(record["algorithm_version"], "isolated-next")

    def test_missing_power_inputs_are_not_retried_on_the_next_sync(self):
        power_error = {
            "activity_id": "22",
            "errors": ["Power feil: 404: Insufficient data points for power calculation"],
        }
        with patch.object(self.calc, "_run", return_value=power_error):
            self.calc.calculate("22")
        record = self._stored()["retry_by_activity_id"]["22"]
        self.assertEqual(record["status"], "missing_data")
        self.assertEqual(record["error_category"], "missing_data")
        self.assertEqual(isolation.merge_pending_metric_ids(self.db, []), [])
        self.assertEqual(isolation.merge_pending_metric_ids(self.db, ["22"]), ["22"])

        with self.session() as db:
            state = db.query(SyncState).filter_by(key=isolation.STATE_KEY).one()
            meta = dict(state.meta)
            retries = dict(meta["retry_by_activity_id"])
            stale = dict(retries["22"])
            stale.update({
                "status": "failed",
                "error_category": "calculation_error",
                "attempts": 3,
                "quarantined": True,
                "last_error": "Power feil: 404: Insufficient data points for power calculation",
            })
            retries["22"] = stale
            meta["retry_by_activity_id"] = retries
            state.meta = meta
            db.commit()
        self.assertEqual(isolation.merge_pending_metric_ids(self.db, []), [])

    def test_missing_inputs_do_not_exhaust_retries_or_hide_real_errors(self):
        with patch.object(self.calc, "_run", return_value={"activity_id": "22", "skip_reasons": ["no_power"]}):
            for _ in range(isolation.MAX_METRIC_ATTEMPTS):
                self.calc.calculate("22")
        self.assertEqual(self._quality(), "missing_data")
        self.assertEqual(isolation.merge_pending_metric_ids(self.db, []), [])
        with patch.object(self.calc, "_run", return_value={
            "activity_id": "22", "skip_reasons": ["no_power"], "errors": ["rollback"],
        }):
            self.calc.calculate("22")
        record = self._stored()["retry_by_activity_id"]["22"]
        self.assertEqual(record["attempts"], 1)
        self.assertEqual(record["error_category"], "calculation_error")
        self.assertEqual(isolation.merge_pending_metric_ids(self.db, []), ["22"])

    def test_historical_activity_does_not_penalize_today_or_lose_warning(self):
        self.db.add_all([
            Activity(activity_id="old", start_time=self.now - timedelta(days=365)),
            Activity(activity_id="today", start_time=self.now),
        ])
        isolation.update_derived_metrics_state(self.db, timed_out=["old", "today"])
        fresh = isolation.derived_metrics_freshness(self.db)
        self.assertEqual(fresh["timed_out_activity_ids"], ["today"])
        isolation.update_derived_metrics_state(self.db, succeeded=["today"])
        self.assertEqual(isolation.confidence_payload(self.db)["metrics_confidence"], "normal")
        detail = isolation.confidence_payload(self.db, activity_id="old")
        self.assertEqual(detail["metrics_confidence"], "reduced")
        self.assertTrue(detail["metrics_note"])
        self.assertEqual(self._stored()["skipped_activity_ids"], ["old"])

    def test_legacy_state_and_snapshot_age_independently_of_other_activity_writes(self):
        self.db.add(SyncState(key=isolation.STATE_KEY, meta={
            "skipped_activity_ids": ["old"],
            "timed_out_activity_ids": ["old"],
            "snapshot_timed_out": True,
            "updated_at": self.now.isoformat(),
            "other": "preserved",
        }))
        self.db.commit()
        self.assertEqual(isolation.merge_pending_metric_ids(self.db, []), ["old"])
        self.assertTrue(isolation.derived_metrics_freshness(self.db)["snapshot_timed_out"])
        self.now += isolation.METRIC_CONFIDENCE_WINDOW + timedelta(seconds=1)
        isolation.update_derived_metrics_state(self.db, succeeded=["new"])
        fresh = isolation.derived_metrics_freshness(self.db)
        self.assertFalse(fresh["snapshot_timed_out"])
        self.assertEqual(fresh["status"], "fresh")
        self.assertEqual(self._stored()["other"], "preserved")
        self.assertEqual(isolation.merge_pending_metric_ids(self.db, []), ["old"])
