import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database.models import (
    Activity, ActivityType, AnalyticsSnapshot, Base, BodyBattery, HRV, MetricProvenance,
    RestingHeartRate, Sleep, SyncJob, SyncState,
)
from app.dependencies import get_db
from app.routers import dashboard
from app.services.activity_coverage import record_coverage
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
        self.assertTrue(all(row["age_days"] is None for row in overview["sources"]))
        self.assertEqual(overview["sources"][0]["coverage"]["90"]["expected"], 90)

    def test_window_counts_valid_distinct_days_and_sessions_separately(self):
        self.db.add_all([
            Activity(activity_id="a", start_time=datetime(2026, 8, 1, 10), epoc=0),
            Activity(activity_id="b", start_time=datetime(2026, 8, 1, 12), has_detailed_data=True, original_tss=55),
            Activity(activity_id="c", start_time=datetime(2026, 8, 28, 12), average_heart_rate=120),
            Activity(activity_id="future", start_time=datetime(2026, 8, 29)),
            Activity(activity_id="old", start_time=datetime(2026, 7, 31)),
            HRV(measurement_date=self.day, rmssd=30),
            HRV(measurement_date=self.day, rmssd=32),
            HRV(measurement_date=self.day - timedelta(days=1)),
            Sleep(sleep_date=self.day + timedelta(days=1), total_sleep_time=25200),
            RestingHeartRate(measurement_date=date(2026, 8, 1), resting_heart_rate=52),
        ])
        record_coverage(self.db, date(2026, 8, 1), date(2026, 8, 2))
        self.db.commit()
        overview = dashboard_data_quality(self.db, self.day)
        activity = overview["activity"]
        self.assertEqual(activity["count"], 3)
        self.assertEqual(activity["latest"], "2026-08-28")
        self.assertEqual(activity["active_days"], 2)
        self.assertEqual(activity["confirmed_empty_days"], 1)
        self.assertEqual(activity["unverified_dates"][0], "2026-08-03")
        self.assertEqual(len(activity["unverified_dates"]), 25)
        for key in ("with_hr", "with_load"):
            self.assertEqual(activity[key], 1)
        coverage = {row["key"]: row["coverage"] for row in overview["sources"]}
        self.assertEqual([coverage["activities"][n]["present"] for n in (7, 28, 90)], [1, 3, 4])
        self.assertEqual(coverage["resting_heart_rate"][7]["present"], 0)
        self.assertEqual(coverage["resting_heart_rate"][28]["present"], 1)
        self.assertEqual(coverage["sleep"][90]["present"], 0)
        self.assertEqual(coverage["hrv"][7]["present"], 1)

    def test_fit_counts_real_details_only_for_eligible_sessions(self):
        self.db.add_all([
            Activity(activity_id="1", start_time=datetime(2026, 8, 28), total_training_effect=2.5,
                     total_anaerobic_training_effect=1),
            Activity(activity_id="2", start_time=datetime(2026, 8, 28), total_training_effect=0,
                     has_detailed_data=True),
            Activity(activity_id="3", start_time=datetime(2026, 8, 27),
                     activity_type=ActivityType(type_key="indoor_running")),
            BodyBattery(date=self.day, body_battery_charged=0),
            SyncState(key="body_battery", last_synced_at=datetime(2026, 8, 27, 10)),
            SyncJob(job_id="fit", job_type="full_sync", status="completed", end_time=datetime(2026, 8, 28),
                    result={"activities": {"fit_data_result": {"total_count": 1, "success_count": 1}}}),
        ])
        self.db.commit()
        with TemporaryDirectory() as folder, patch("app.services.dashboard_data_quality.data_path") as path:
            path.return_value = Path(folder) / "activity_details.parquet"
            pq.write_table(pa.table({"activity_id": [1, 1, 3]}), path.return_value)
            rows = {row["key"]: row for row in dashboard_data_quality(self.db, self.day)["sources"]}
            self.assertEqual(rows["fit"]["coverage"][7], {"present": 1, "expected": 2})
            self.assertEqual(rows["fit"]["last_success_at"], "2026-08-28T00:00:00+00:00")
            self.assertEqual(rows["training_effect"]["coverage"][7], {"present": 1, "expected": 3})
            self.assertEqual(rows["body_battery"]["age_days"], 0)
            self.assertEqual(rows["body_battery"]["last_success_at"], "2026-08-27T10:00:00+00:00")
            path.return_value.write_bytes(b"not parquet")
            fit = next(r for r in dashboard_data_quality(self.db, self.day)["sources"] if r["key"] == "fit")
            self.assertEqual(fit["status"], "failed")
            self.assertIsNone(fit["coverage"][7]["present"])

    def test_snapshot_age_and_last_successful_calculation(self):
        self.db.add_all([
            AnalyticsSnapshot(metric_key="critical_speed", payload={"outdoor": {"critical_speed_mps": 3}},
                              calculated_at=datetime.now() - timedelta(days=65)),
            AnalyticsSnapshot(metric_key="duration_curve", payload={"all_time": {}}, data_quality_score=0,
                              calculated_at=datetime.now()),
            MetricProvenance(entity_id="1", metric_key="derived_metrics", algorithm_version="test",
                             quality_status="ok", calculated_at=datetime(2026, 8, 25)),
            MetricProvenance(entity_id="2", metric_key="derived_metrics", algorithm_version="test",
                             quality_status="timeout", calculated_at=datetime(2026, 8, 26)),
        ])
        self.db.commit()
        rows = {row["key"]: row for row in dashboard_data_quality(self.db, self.day)["calculations"]}
        self.assertEqual(rows["critical_speed"]["status"], "stale")
        self.assertEqual(rows["duration_curve"]["status"], "missing")
        self.assertEqual(rows["derived_metrics"]["status"], "incomplete")
        self.assertEqual(rows["derived_metrics"]["last_success_at"], "2026-08-25T00:00:00+00:00")

    def test_failed_partial_import_visible_without_new_activity(self):
        self.db.add_all([
            SyncJob(job_id="1", job_type="activities_sync", status="completed", created_at=datetime(2026, 8, 25),
                    end_time=datetime(2026, 8, 25, 10), result={"sync_status": "SUCCESS_EMPTY"}),
            SyncState(key="activities", last_synced_at=datetime(2026, 8, 26)),
            SyncJob(job_id="2", job_type="new_activities_sync", status="failed",
                    created_at=datetime(2026, 8, 26), end_time=datetime(2026, 8, 26, 14),
                    error="privat feil", result={"sync_status": "PARTIAL_SUCCESS",
                    "error_category": "network", "message": "Ufullstendig import."}),
            SyncJob(job_id="3", job_type="health_sync", status="completed", created_at=datetime(2026, 8, 27)),
        ])
        self.db.commit()
        overview = dashboard_data_quality(self.db, self.day)
        self.assertEqual(overview["activity"]["count"], 0)
        self.assertEqual(overview["sources"][0]["last_success_at"], "2026-08-25T10:00:00+00:00")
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
        self.assertEqual(overview["retry"]["pending"], 2)

    def test_retry_queue_hides_raw_errors_and_separates_manual_retry(self):
        self.db.add(SyncState(key="activity_derived_metrics", meta={"retry_by_activity_id": {
            "1": {"next_retry_at": "2026-08-28T18:15:00+00:00", "last_error": "privat"},
            "2": {"quarantined": True, "last_error": "privat"},
            "3": {"status": "missing_data"},
        }, "snapshot_retry": {"status": "failed", "last_error": "privat"}}))
        self.db.commit()
        result = dashboard_data_quality(self.db, self.day)
        self.assertEqual(result["retry"], {
            "pending": 1, "quarantined": 1, "next_retry_at": "2026-08-28T18:15:00+00:00",
            "missing_data": 1, "snapshot_status": "failed", "snapshot_next_retry_at": None,
        })
        self.assertNotIn("privat", str(result))

    def test_watch_local_midnight_and_tss_are_not_utc_or_epoc(self):
        self.db.add_all([
            Activity(
                activity_id="midnight",
                start_time=datetime(2026, 8, 27, 22, 30),
                local_start_date=date(2026, 8, 28),
                original_tss=40,
                epoc=90,
            ),
            Activity(
                activity_id="next-local-day",
                start_time=datetime(2026, 8, 28, 22, 30),
                local_start_date=date(2026, 8, 29),
                original_tss=70,
            ),
            Activity(activity_id="epoc-only", start_time=datetime(2026, 8, 28, 10), epoc=120),
        ])
        self.db.commit()
        activity = dashboard_data_quality(self.db, self.day)["activity"]
        self.assertEqual(activity["count"], 2)
        self.assertEqual(activity["latest"], "2026-08-28")
        self.assertEqual(activity["active_days"], 1)
        self.assertEqual(activity["with_load"], 1)

    def test_estimated_tss_provenance_counts_as_success(self):
        self.db.add(MetricProvenance(
            entity_id="1", metric_key="training_stress_score", algorithm_version="tss",
            quality_status="estimated", calculated_at=datetime(2026, 8, 28, 8),
        ))
        self.db.commit()
        row = next(
            item for item in dashboard_data_quality(self.db, self.day)["calculations"]
            if item["key"] == "training_stress_score"
        )
        self.assertEqual(row["status"], "ok")
        self.assertEqual(row["last_success_at"], "2026-08-28T08:00:00+00:00")
