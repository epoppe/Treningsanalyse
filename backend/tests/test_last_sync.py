"""Sist vellykkede synkronisering skal lagres og kunne leses uten Garmin-kall."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import Base, SyncJob, SyncState
from app.dependencies import get_db
from app.routers import sync
from app.services.last_sync_service import (
    LAST_SYNC_KEY,
    last_sync_payload,
    record_successful_sync,
)
from tests.sqlite_test_utils import make_memory_engine


class LastSyncServiceTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)

    def test_empty_database_has_no_sync(self):
        payload = last_sync_payload(self.db)
        self.assertIsNone(payload["last_successful_at"])
        self.assertFalse(payload["has_synced"])
        self.assertEqual(payload["timezone"], "Europe/Oslo")

    def test_records_and_reads_canonical_stamp(self):
        stamp = datetime(2027, 1, 1, 17, 13, tzinfo=timezone.utc)
        record_successful_sync(self.db, when=stamp, job_type="new_activities_sync")
        payload = last_sync_payload(self.db)
        self.assertTrue(payload["has_synced"])
        self.assertTrue(payload["last_successful_at"].startswith("2027-01-01T17:13:00"))
        row = self.db.query(SyncState).filter_by(key=LAST_SYNC_KEY).one()
        self.assertIsNotNone(row.last_synced_at)

    def test_ignores_local_calculation_jobs(self):
        record_successful_sync(
            self.db,
            when=datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc),
            job_type="metrics_retry",
        )
        self.assertIsNone(last_sync_payload(self.db)["last_successful_at"])

    def test_ignores_local_maintenance_stamp_and_future_canonical_stamp(self):
        self.db.add(SyncState(
            key="data_repair_maintenance:nightly_30d",
            last_synced_at=datetime(2099, 1, 1, 18, 19, 27),
        ))
        self.db.add(SyncState(
            key=LAST_SYNC_KEY,
            last_synced_at=datetime(2099, 1, 1, 18, 19, 27),
        ))
        self.db.add(SyncJob(
            job_id="job-ok",
            job_type="new_activities_sync",
            status="completed",
            end_time=datetime(2027, 1, 1, 17, 25, 57),
        ))
        self.db.commit()
        payload = last_sync_payload(self.db)
        self.assertTrue(payload["last_successful_at"].startswith("2027-01-01T17:25:57"))

    def test_later_completed_job_updates_canonical_stamp(self):
        record_successful_sync(
            self.db,
            when=datetime(2027, 1, 1, 17, 0, tzinfo=timezone.utc),
            job_type="health_sync",
        )
        self.db.add(SyncJob(
            job_id="job-later",
            job_type="new_activities_sync",
            status="completed",
            end_time=datetime(2027, 1, 1, 17, 25, 57),
        ))
        self.db.commit()
        payload = last_sync_payload(self.db)
        self.assertTrue(payload["last_successful_at"].startswith("2027-01-01T17:25:57"))

    def test_completed_job_with_auth_failure_does_not_count(self):
        self.db.add(SyncJob(
            job_id="job-ok",
            job_type="new_activities_sync",
            status="completed",
            result={"sync_status": "SUCCESS"},
            end_time=datetime(2027, 1, 1, 17, 0, tzinfo=timezone.utc),
        ))
        self.db.add(SyncJob(
            job_id="job-te-auth",
            job_type="training_effect_sync",
            status="completed",
            result={"status": "Feil", "message": "Kunne ikke autentisere mot Garmin"},
            end_time=datetime(2027, 1, 1, 17, 40, tzinfo=timezone.utc),
        ))
        self.db.commit()
        payload = last_sync_payload(self.db)
        self.assertTrue(payload["last_successful_at"].startswith("2027-01-01T17:00:00"))

    def test_falls_back_to_completed_garmin_job(self):
        self.db.add(SyncJob(
            job_id="job-ok",
            job_type="new_activities_sync",
            status="completed",
            end_time=datetime(2026, 12, 31, 16, 0, tzinfo=timezone.utc),
        ))
        self.db.add(SyncJob(
            job_id="job-fail",
            job_type="new_activities_sync",
            status="failed",
            end_time=datetime(2027, 1, 1, 10, 0, tzinfo=timezone.utc),
        ))
        self.db.commit()
        payload = last_sync_payload(self.db)
        self.assertTrue(payload["last_successful_at"].startswith("2026-12-31T16:00:00"))
        stored = self.db.query(SyncState).filter_by(key=LAST_SYNC_KEY).one()
        self.assertIsNotNone(stored.last_synced_at)


class LastSyncApiTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        app = FastAPI()
        app.include_router(sync.router, prefix="/api/sync")
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def test_get_last_without_sync(self):
        response = self.client.get("/api/sync/last")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIsNone(body["last_successful_at"])
        self.assertFalse(body["has_synced"])

    def test_get_last_after_recorded_sync(self):
        record_successful_sync(
            self.db,
            when=datetime(2027, 1, 1, 17, 13, tzinfo=timezone.utc),
            job_type="health_sync",
        )
        response = self.client.get("/api/sync/last")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["has_synced"])
        self.assertIn("2027-01-01T17:13:00", body["last_successful_at"])
