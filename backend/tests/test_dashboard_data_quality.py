import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database.models import Activity, Base, HRV, RestingHeartRate, Sleep, SyncJob
from app.dependencies import get_db
from app.routers import dashboard
from app.services.dashboard_data_quality import dashboard_data_quality
from app.services.sync_modules.metric_isolation import update_derived_metrics_state


class DashboardDataQualityTests(unittest.TestCase):
    day = date(2026, 8, 28)

    def setUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)

    def test_empty_database_has_no_confirmed_rest_or_sync(self):
        app = FastAPI()
        app.include_router(dashboard.router)
        app.dependency_overrides[get_db] = lambda: self.db
        response = TestClient(app).get("/api/dashboard/data-quality?target_date=2026-08-28")
        self.assertEqual(response.status_code, 200)
        overview = response.json()
        self.assertIsNone(overview["latest_sync"])
        self.assertEqual(len(overview["activity"]["unverified_dates"]), 28)
        self.assertEqual(overview["activity"]["confirmed_empty_days"], 0)
        self.assertTrue(all(row["latest"] is None for row in overview["health"]))

    def test_window_counts_valid_distinct_days_and_sessions_separately(self):
        self.db.add_all([
            Activity(activity_id="a", start_time=datetime(2026, 8, 1), epoc=0),
            Activity(activity_id="b", start_time=datetime(2026, 8, 1, 12), has_detailed_data=True),
            Activity(activity_id="c", start_time=datetime(2026, 8, 28, 23, 59), average_heart_rate=120),
            Activity(activity_id="future", start_time=datetime(2026, 8, 29)),
            Activity(activity_id="old", start_time=datetime(2026, 7, 31)),
            HRV(measurement_date=self.day, rmssd=30),
            HRV(measurement_date=self.day, rmssd=32),
            HRV(measurement_date=self.day - timedelta(days=1)),
            Sleep(sleep_date=self.day + timedelta(days=1), total_sleep_time=25200),
            RestingHeartRate(measurement_date=date(2026, 8, 1), resting_heart_rate=52),
        ])
        self.db.commit()
        with patch("app.services.dashboard_data_quality.covered_dates", return_value={
            date(2026, 8, 1), date(2026, 8, 2),
        }) as coverage:
            overview = dashboard_data_quality(self.db, self.day)
        coverage.assert_called_once_with(self.db, date(2026, 8, 1), self.day)
        activity = overview["activity"]
        self.assertEqual(activity["count"], 3)
        self.assertEqual(activity["latest"], "2026-08-28")
        self.assertEqual(activity["active_days"], 2)
        self.assertEqual(activity["confirmed_empty_days"], 1)
        self.assertEqual(activity["unverified_dates"][0], "2026-08-03")
        self.assertEqual(len(activity["unverified_dates"]), 25)
        for key in ("with_hr", "with_load", "with_details"):
            self.assertEqual(activity[key], 1)
        self.assertEqual({row["key"]: row["days"] for row in overview["health"]},
                         {"hrv": 1, "sleep": 0, "rhr": 1})

    def test_failed_partial_import_visible_without_new_activity(self):
        self.db.add_all([
            SyncJob(job_id="1", job_type="activities_sync", status="completed", created_at=datetime(2026, 8, 25)),
            SyncJob(job_id="2", job_type="new_activities_sync", status="failed",
                    created_at=datetime(2026, 8, 26), end_time=datetime(2026, 8, 26, 14),
                    error="privat feil", result={"sync_status": "PARTIAL_SUCCESS",
                    "error_category": "network", "message": "Ufullstendig import."}),
            SyncJob(job_id="3", job_type="health_sync", status="completed", created_at=datetime(2026, 8, 27)),
        ])
        self.db.commit()
        overview = dashboard_data_quality(self.db, self.day)
        self.assertEqual(overview["activity"]["count"], 0)
        self.assertEqual(overview["latest_sync"], {
            "job_type": "new_activities_sync", "status": "failed", "at": "2026-08-26T14:00:00+00:00",
            "sync_status": "PARTIAL_SUCCESS", "error_category": "network", "message": "Ufullstendig import.",
        })

    def test_derived_failure_does_not_make_base_import_fail(self):
        self.db.add(SyncJob(job_id="1", job_type="full_sync", status="completed",
                            result={"sync_status": "PARTIAL_SUCCESS"}))
        update_derived_metrics_state(self.db, timed_out=["1"], skipped=["2"], snapshot_timed_out=True)
        overview = dashboard_data_quality(self.db, self.day)
        self.assertEqual(overview["latest_sync"]["status"], "completed")
        self.assertEqual(overview["derived"], {
            "status": "incomplete", "skipped_count": 2, "timed_out_count": 1, "snapshot_incomplete": True,
        })
