"""Lett dashboard, snapshot og feilisolasjon."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.database.models.dashboard_snapshot import DashboardSnapshot
from app.services.coaching_job_runner import CoachingJobRunner
from app.services.dashboard_snapshot_service import DashboardSnapshotService


VERSIONS = {
    "data_version": "v1",
    "activity_version": "a1",
    "health_version": "h1",
    "goal_version": "g1",
    "plan_version": "p1",
    "model_version": "m1",
    "algorithm_version": "alg1",
}


class DashboardFastPathTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.storage = MagicMock()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def _ready_row(self, payload, version="v1", mode="preview"):
        row = DashboardSnapshot(
            snapshot_id=f"{mode}-{version}",
            profile_id="local",
            as_of_date=date.today(),
            calculated_at=datetime.now(timezone.utc),
            data_version=version,
            activity_version="a1",
            health_version="h1",
            goal_version="g1",
            plan_version="p1",
            model_version="m1",
            algorithm_version="alg1",
            calculation_mode=mode,
            quality_status="fresh",
            payload=payload,
            status="READY",
            generation=1,
        )
        self.db.add(row)
        self.db.commit()
        return row

    def test_valid_snapshot_returns_without_coaching(self):
        payload = {"as_of": date.today().isoformat(), "recommendation": {"workout_type": "easy_run"}}
        self._ready_row(payload)
        service = DashboardSnapshotService(self.db, self.storage)
        with patch("app.services.dashboard_snapshot_service.collect_versions", return_value=VERSIONS), \
             patch.object(service, "schedule") as schedule, \
             patch.object(service, "compute_today_payload") as compute:
            result = service.read_or_schedule(date.today())
        self.assertEqual(result["coaching_status"], "READY")
        self.assertEqual(result["cache_status"], "hit")
        schedule.assert_not_called()
        compute.assert_not_called()

    def test_missing_snapshot_returns_pending(self):
        service = DashboardSnapshotService(self.db, self.storage)
        job = MagicMock(job_id="job-1", status="PENDING")
        with patch("app.services.dashboard_snapshot_service.collect_versions", return_value=VERSIONS), \
             patch.object(service, "schedule", return_value=job), \
             patch.object(service, "light_week", return_value={"status": "MISSING", "sessions": []}), \
             patch("app.services.dashboard_snapshot_service.dashboard_data_quality", return_value={"derived": {"status": "fresh"}}):
            result = service.read_or_schedule(date.today())
        self.assertIn(result["coaching_status"], {"REFRESHING", "QUEUED"})
        self.assertEqual(result["job_id"], "job-1")
        self.assertNotIn("recommendation", result)

    def test_stale_snapshot_is_marked(self):
        self._ready_row({"as_of": date.today().isoformat(), "athlete_state": {"readiness_label": "ok"}}, version="old")
        service = DashboardSnapshotService(self.db, self.storage)
        job = MagicMock(job_id="job-2", status="RUNNING")
        with patch("app.services.dashboard_snapshot_service.collect_versions", return_value=VERSIONS), \
             patch.object(service, "schedule", return_value=job), \
             patch.object(service, "light_week", return_value={"status": "READY", "sessions": [{"type": "easy_run"}]}), \
             patch("app.services.dashboard_snapshot_service.dashboard_data_quality", return_value={"derived": {"status": "fresh"}}):
            result = service.read_or_schedule(date.today())
        self.assertEqual(result["coaching_status"], "STALE")
        self.assertEqual(result["cache_status"], "stale")
        self.assertEqual(result["weekly_plan"]["sessions"][0]["type"], "easy_run")

    def test_stale_read_does_not_keep_previous_week_when_plan_is_missing(self):
        self._ready_row({
            "as_of": date.today().isoformat(),
            "weekly_plan": {"sessions": [{"day_offset": 0, "type": "easy_run"}]},
        }, version="old")
        service = DashboardSnapshotService(self.db, self.storage)
        job = MagicMock(job_id="job-week", status="RUNNING")
        with patch("app.services.dashboard_snapshot_service.collect_versions", return_value=VERSIONS), \
             patch.object(service, "schedule", return_value=job), \
             patch.object(service, "light_week", return_value={"status": "MISSING", "sessions": [], "plan_id": None}), \
             patch("app.services.dashboard_snapshot_service.dashboard_data_quality", return_value=None):
            result = service.read_or_schedule(date.today())
        self.assertEqual(result["coaching_status"], "STALE")
        self.assertEqual(result["weekly_plan"]["sessions"], [])

    def test_failed_job_returns_failed_status(self):
        service = DashboardSnapshotService(self.db, self.storage)
        job = MagicMock(job_id="job-3", status="FAILED", error_type="RuntimeError")
        with patch("app.services.dashboard_snapshot_service.collect_versions", return_value=VERSIONS), \
             patch.object(service, "schedule", return_value=job), \
             patch.object(service, "light_week", return_value={"status": "MISSING", "sessions": []}), \
             patch("app.services.dashboard_snapshot_service.dashboard_data_quality", return_value=None):
            result = service.read_or_schedule(date.today())
        self.assertEqual(result["coaching_status"], "FAILED")
        self.assertIn("øvrige treningsdataene er tilgjengelige", result["error"]["message"])

    def test_week_endpoint_uses_store_only(self):
        service = DashboardSnapshotService(self.db, self.storage)
        with patch("app.services.dashboard_snapshot_service.TrainingPlanStore") as store:
            store.return_value.get_plan_for_date.return_value = {
                "plan_id": 1, "version": 2, "week_objective": "Rolig uke", "sessions": [{"type": "easy_run"}],
            }
            week = service.light_week(date.today())
        self.assertEqual(week["status"], "READY")
        self.assertEqual(week["week_objective"], "Rolig uke")

    def test_ordinary_read_does_not_persist(self):
        service = DashboardSnapshotService(self.db, self.storage)
        with patch.object(service, "compute_today_payload", return_value={"status": "ok"}) as compute, \
             patch("app.services.dashboard_snapshot_service.collect_versions", return_value=VERSIONS):
            service.compute_and_store(date.today(), persist=False, versions=VERSIONS)
        compute.assert_called_once()
        self.assertFalse(compute.call_args.kwargs.get("persist"))

    def test_health_version_change_misses_old_snapshot(self):
        self._ready_row({"as_of": date.today().isoformat()}, version="v1")
        service = DashboardSnapshotService(self.db, self.storage)
        job = MagicMock(job_id="job-4", status="PENDING")
        new_versions = dict(VERSIONS, data_version="v2", health_version="h2")
        with patch("app.services.dashboard_snapshot_service.collect_versions", return_value=new_versions), \
             patch.object(service, "schedule", return_value=job), \
             patch.object(service, "light_week", return_value={"status": "MISSING", "sessions": []}), \
             patch("app.services.dashboard_snapshot_service.dashboard_data_quality", return_value=None):
            result = service.read_or_schedule(date.today())
        self.assertIn(result["coaching_status"], {"STALE", "REFRESHING"})

    def test_new_date_uses_separate_snapshot(self):
        self._ready_row({"as_of": date.today().isoformat()})
        service = DashboardSnapshotService(self.db, self.storage)
        other = date(2020, 1, 1)
        self.assertIsNone(service.matching(other, "preview", "v1"))


class DashboardHttpIsolationTests(unittest.TestCase):
    def tearDown(self):
        from app.main import app
        app.dependency_overrides.clear()

    def _override(self, app):
        from app.dependencies import get_db, get_data_storage

        def _db():
            yield MagicMock()

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_data_storage] = lambda: MagicMock()

    def test_today_http_error_is_norwegian(self):
        from app.main import app
        self._override(app)
        with patch("app.routers.dashboard.DashboardSnapshotService") as svc:
            svc.return_value.read_or_schedule.side_effect = RuntimeError("sqlite boom")
            client = TestClient(app)
            res = client.get("/api/dashboard/today")
        self.assertEqual(res.status_code, 500)
        body = res.json()
        self.assertEqual(body["message"], "Kunne ikke hente dagens anbefaling.")
        self.assertNotIn("sqlite", body["message"].lower())
        self.assertIn("request_id", body)

    def test_week_http_does_not_call_full_plan(self):
        from app.main import app
        self._override(app)
        with patch("app.routers.dashboard.DashboardSnapshotService") as svc, \
             patch("app.routers.dashboard.WeeklyPlanService") as weekly:
            svc.return_value.light_week.return_value = {"status": "MISSING", "sessions": []}
            client = TestClient(app)
            res = client.get("/api/dashboard/today/week")
        self.assertEqual(res.status_code, 200)
        weekly.assert_not_called()


class SingleFlightTests(unittest.TestCase):
    def test_five_submits_share_one_job(self):
        runner = CoachingJobRunner()
        started = {"n": 0}

        def worker():
            started["n"] += 1
            import time
            time.sleep(0.05)
            return {"ok": True}

        jobs = [runner.submit("same", worker) for _ in range(5)]
        self.assertEqual(len({job.job_id for job in jobs}), 1)

    def test_repeated_sync_keys_are_idempotent(self):
        runner = CoachingJobRunner()
        first = runner.submit("2026-12-25|persist|v1", lambda: {"ok": True})
        second = runner.submit("2026-12-25|persist|v1", lambda: {"ok": True})
        self.assertEqual(first.job_id, second.job_id)
