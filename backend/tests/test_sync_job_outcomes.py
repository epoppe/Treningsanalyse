from datetime import datetime, timezone
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Activity, Base
from app.routers import sync
from app.services.sync_outcome import activity_outcome
from app.services.sync_run_service import extract_stats_from_result


class SyncJobOutcomeTests(IsolatedAsyncioTestCase):
    def setUp(self):
        from tempfile import TemporaryDirectory
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = sessionmaker(bind=create_engine(f"sqlite:///{tmp.name}/job.db"))
        Base.metadata.create_all(self.db.kw["bind"])
        self.storage = sync.DataStorage(tmp.name)
        self.day = datetime(2026, 6, 1, tzinfo=timezone.utc)
        self.jobs = {"a": {}}
        self.enterContext(patch.object(sync, "SessionLocal", self.db))
        self.enterContext(patch.object(sync, "sync_jobs", self.jobs))
        self.enterContext(patch.object(sync, "_mark_job_processing"))
        self.enterContext(patch.object(sync, "set_job_phase"))
        self.service = self.enterContext(patch.object(sync, "SyncService")).return_value

    async def test_base_error_stops_each_job_before_optional_steps(self):
        for category in ("AUTH_REQUIRED", "RATE_LIMITED", "TIMEOUT", "NETWORK_ERROR",
                         "INVALID_RESPONSE", "PROVIDER_ERROR"):
            base = {"success": False, "sync_status": category, "error_category": category}
            self.service.sync_activities_with_fit_data = AsyncMock(return_value={"sync_result": base})
            self.service.sync_activities = AsyncMock(return_value=base)
            for func in (sync.run_activity_sync, sync.run_activity_sync_with_fit_data,
                         sync.run_full_sync, sync.run_new_activities_sync):
                args = () if func is sync.run_new_activities_sync else (self.day, self.day)
                self.jobs["a"] = {}
                await func("a", None, self.storage, *args)
                job = self.jobs["a"]
                self.assertEqual(job["status"], "failed")
                self.assertEqual(job["result"]["validation"]["sync_status"], category)
                self.assertNotIn("fullført", job["message"])
            self.service.sync_garmin_performance_metrics.assert_not_called()

    async def test_partial_import_validates_saved_rows_without_claiming_success(self):
        with self.db() as db:
            db.add(Activity(activity_id="42", start_time=self.day, duration=123))
            db.commit()
        result = {"activities": {"sync_result": {
            "sync_status": "PARTIAL_SUCCESS", "error_category": "NETWORK_ERROR",
            "updated_activity_ids": ["42"], "updated_count": 1,
        }}}
        await sync._finalize_sync_job("a", result, self.storage, self.day, self.day)
        self.assertEqual(self.jobs["a"]["status"], "failed")
        self.assertEqual(result["validation"]["total_activities"], 1)
        self.assertEqual(extract_stats_from_result(result)["updated"], 1)

    async def test_empty_is_success_but_reduced_metrics_are_visible(self):
        result = {"sync_result": {"success": True, "sync_status": "SUCCESS_EMPTY"}}
        self.assertEqual(activity_outcome(result)["sync_status"], "SUCCESS_EMPTY")
        result["metrics_confidence"] = "reduced"
        await sync._finalize_sync_job("a", result, self.storage, self.day, self.day)
        self.assertEqual(self.jobs["a"]["status"], "completed")
        self.assertEqual(result["sync_status"], "PARTIAL_SUCCESS")
        self.assertTrue(result["base_sync_success"])
        self.assertEqual(result["validation"]["total_activities"], 0)
