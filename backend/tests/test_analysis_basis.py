"""Lokal analysestatus, dekning og avgrenset reparasjonsforhåndsvisning."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.database.models import Activity, ActivityType, Base
from app.database.models.data_repair import DataRepairAttempt
from app.database.models.garmin_health import GarminHealthTimeseries
from app.database.models.health_data_missing import HealthDataMissing
from app.database.models.sleep import HRV, Sleep
from app.dependencies import get_db
from app.routers import data_quality
from app.services.analysis_basis import build_analysis_basis, map_status
from app.services.data_quality.value_status import local_today
from app.services.data_repair.repair_service import DataRepairService
from tests.sqlite_test_utils import dispose_engine, make_memory_engine


def _series(day: date, metric: str, valid: int, invalid: int = 0, coverage: str = "complete") -> GarminHealthTimeseries:
    return GarminHealthTimeseries(
        calendar_date=day,
        metric_type=metric,
        source="garmin",
        source_endpoint="test",
        sample_count=valid + invalid,
        valid_sample_count=valid,
        invalid_sample_count=invalid,
        coverage_status=coverage,
        samples=[],
    )


class AnalysisBasisTests(unittest.TestCase):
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

    def test_status_mapping_keeps_existing_names(self):
        self.assertEqual(map_status("AVAILABLE"), "available")
        self.assertEqual(map_status("PARTIAL_DATA"), "partial")
        self.assertEqual(map_status("garmin_reported_none"), "reported_empty")
        self.assertEqual(map_status("NOT_VERIFIED"), "unknown")
        self.assertEqual(map_status("not_stored"), "not_supported")
        self.assertEqual(map_status("INSUFFICIENT_DATA"), "insufficient_sample")

    def test_missing_local_sleep_is_not_reported_as_empty_source(self):
        basis = build_analysis_basis(self.db, "sleep", start_date="2026-11-01", end_date="2026-11-03")
        self.assertEqual(basis["source_status"], "not_synced")
        self.assertEqual(basis["garmin_calls"], 0)
        self.assertTrue(basis["read_only"])
        self.assertEqual(basis["action"]["kind"], "fetch")
        self.assertIn("health.sleep", basis["action"]["repair"]["metric_ids"])

    def test_confirmed_empty_hrv_is_not_treated_as_missing_fetch(self):
        day = date(2026, 11, 2)
        self.db.add(HealthDataMissing(data_type="hrv", missing_date=day))
        self.db.commit()
        basis = build_analysis_basis(self.db, "hrv", start_date=day.isoformat(), end_date=day.isoformat())
        self.assertEqual(basis["source_status"], "reported_empty")
        self.assertEqual(basis["action"]["kind"], "explain")
        self.assertIsNone(basis["action"]["repair"])
        self.assertIn("ingen HRV", basis["items"][-1]["detail"])

    def test_rate_limit_is_not_reported_as_empty_source(self):
        self.db.add(DataRepairAttempt(
            metric_id="health.hrv_night",
            target_key="2026-11-02",
            source="garmin",
            last_outcome="RATE_LIMITED",
            reason_code="RATE_LIMITED",
        ))
        self.db.commit()
        basis = build_analysis_basis(self.db, "hrv", start_date="2026-11-01", end_date="2026-11-02")
        self.assertEqual(basis["source_status"], "failed")
        self.assertEqual(basis["action"]["kind"], "retry")
        self.assertNotEqual(basis["source_status"], "reported_empty")

    def test_incomplete_today_is_not_counted_as_missing_night(self):
        today = local_today()
        yesterday = today - timedelta(days=1)
        self.db.add(Sleep(sleep_date=yesterday, total_sleep_time=3600))
        self.db.add(_series(yesterday, "sleep_timeline", 3))
        self.db.commit()
        basis = build_analysis_basis(self.db, "sleep", start_date=yesterday.isoformat(), end_date=today.isoformat())
        aggregate = next(item for item in basis["items"] if item["id"] == "sleep_aggregate")
        self.assertEqual(aggregate["expected"], 1)
        self.assertEqual(aggregate["available"], 1)
        self.assertEqual(basis["source_status"], "available")

    def test_unknown_when_period_has_no_completed_nights(self):
        tomorrow = local_today() + timedelta(days=1)
        basis = build_analysis_basis(self.db, "hrv", start_date=tomorrow.isoformat(), end_date=tomorrow.isoformat())
        self.assertEqual(basis["source_status"], "unknown")

    def test_auth_failure_is_not_no_data_at_garmin(self):
        self.db.add(DataRepairAttempt(
            metric_id="health.hrv_night",
            target_key="2026-11-01:2026-11-02",
            source="garmin",
            last_outcome="AUTH_REQUIRED",
            reason_code="AUTH_REQUIRED",
        ))
        self.db.commit()
        basis = build_analysis_basis(self.db, "hrv", start_date="2026-11-01", end_date="2026-11-02")
        self.assertEqual(basis["source_status"], "failed")
        self.assertEqual(basis["action"]["kind"], "retry")
        self.assertNotEqual(basis["source_status"], "reported_empty")

    def test_aggregate_without_sleep_detail_is_partial_detail(self):
        self.db.add(Sleep(sleep_date=date(2026, 11, 2), total_sleep_time=0))
        self.db.commit()
        basis = build_analysis_basis(self.db, "sleep", start_date="2026-11-02", end_date="2026-11-02")
        aggregate = next(item for item in basis["items"] if item["id"] == "sleep_aggregate")
        detail = next(item for item in basis["items"] if item["id"] == "sleep_detail")
        self.assertEqual(aggregate["available"], 1)
        self.assertEqual(detail["available"], 0)
        self.assertIn("betyr ikke", detail["detail"])

    def test_valid_zero_tss_counts_as_calculated(self):
        self.db.add(Activity(
            activity_id="zero",
            activity_type_id=self.run_type.id,
            start_time=datetime(2026, 11, 2, 8, 0),
            local_start_date=date(2026, 11, 2),
            duration=1800,
            training_stress_score=0,
        ))
        self.db.commit()
        basis = build_analysis_basis(self.db, "load", start_date="2026-11-02", end_date="2026-11-02")
        tss = next(item for item in basis["items"] if item["id"] == "tss")
        self.assertEqual(tss["available"], 1)
        self.assertEqual(tss["status"], "available")

    def test_missing_tss_is_calculation_gap_when_duration_exists(self):
        self.db.add(Activity(
            activity_id="calc",
            activity_type_id=self.run_type.id,
            start_time=datetime(2026, 11, 2, 8, 0),
            local_start_date=date(2026, 11, 2),
            duration=1800,
            training_stress_score=None,
        ))
        self.db.commit()
        basis = build_analysis_basis(self.db, "load", start_date="2026-11-02", end_date="2026-11-02")
        self.assertEqual(basis["calculation_status"], "calculation_missing")
        self.assertEqual(basis["action"]["kind"], "recalculate")
        self.assertTrue(basis["action"]["repair"]["local_only"])

    def test_form_separates_missing_heart_rate_from_comparable_sessions(self):
        self.db.add(Activity(
            activity_id="run-1",
            activity_type_id=self.run_type.id,
            start_time=datetime(2026, 11, 2, 8, 0),
            local_start_date=date(2026, 11, 2),
            duration=1800,
            average_heart_rate=None,
            average_speed=3.2,
            has_detailed_data=False,
        ))
        self.db.commit()
        basis = build_analysis_basis(self.db, "form", start_date="2026-11-02", end_date="2026-11-02")
        heart = next(item for item in basis["items"] if item["id"] == "heart_rate")
        comparable = next(item for item in basis["items"] if item["id"] == "comparable")
        self.assertEqual(heart["available"], 0)
        self.assertEqual(heart["expected"], 1)
        self.assertEqual(comparable["status"], "insufficient_sample")
        self.assertEqual(basis["evidence_status"], "insufficient_sample")
        self.assertEqual(basis["action"]["kind"], "explain")
        self.assertNotEqual((basis["action"] or {}).get("kind"), "fetch")

    def test_optional_night_track_does_not_block_required_tracks(self):
        day = date(2026, 11, 29)
        self.db.add(_series(day, "sleep_timeline", 4))
        self.db.add(_series(day - timedelta(days=1), "heart_rate_day", 8))
        self.db.add(_series(day, "heart_rate_day", 8))
        self.db.add(_series(day, "hrv_night", 3))
        self.db.commit()
        basis = build_analysis_basis(self.db, "night", day=day.isoformat())
        spo2 = next(item for item in basis["items"] if item["id"] == "spo2")
        self.assertTrue(spo2["optional"])
        self.assertEqual(spo2["status"], "not_synced")
        self.assertEqual(basis["source_status"], "available")

    def test_rejected_quality_is_not_missing_fetch(self):
        day = date(2026, 11, 29)
        self.db.add(_series(day, "sleep_timeline", 0, invalid=4, coverage="invalid"))
        self.db.commit()
        basis = build_analysis_basis(self.db, "night", day=day.isoformat())
        sleep = next(item for item in basis["items"] if item["id"] == "sleep_stages")
        self.assertEqual(sleep["status"], "rejected_quality")

    def test_preview_fingerprint_changes_when_basis_changes(self):
        service = DataRepairService(self.db)
        params = {
            "start_date": "2026-11-01",
            "end_date": "2026-11-02",
            "metric_ids": ["health.sleep"],
            "local_only": True,
            "allow_garmin": False,
        }
        first = service.preview(params)
        self.db.add(Sleep(sleep_date=date(2026, 11, 1), total_sleep_time=3600))
        self.db.add(_series(date(2026, 11, 1), "sleep_timeline", 4))
        self.db.commit()
        started = service.start({**params, "preview_fingerprint": first["preview_fingerprint"]})
        self.assertTrue(started.get("basis_changed"))

    def test_duplicate_start_reuses_same_scope(self):
        service = DataRepairService(self.db)
        params = {"start_date": "2026-11-01", "end_date": "2026-11-01", "local_only": True}
        first = service.start(params)
        second = service.start(params)
        self.assertFalse(first["reused"])
        self.assertTrue(second["reused"])
        self.assertEqual(first["job_id"], second["job_id"])

    def test_different_scope_does_not_reuse_running_job(self):
        service = DataRepairService(self.db)
        service.start({"start_date": "2026-11-01", "end_date": "2026-11-01", "local_only": True})
        blocked = service.start({"start_date": "2026-11-02", "end_date": "2026-11-02", "local_only": True})
        self.assertTrue(blocked.get("blocked"))

    def test_night_pulse_is_partial_when_previous_day_is_missing(self):
        day = date(2026, 11, 29)
        self.db.add(_series(day, "sleep_timeline", 4))
        self.db.add(_series(day, "heart_rate_day", 8))
        self.db.add(_series(day, "hrv_night", 3))
        self.db.commit()
        basis = build_analysis_basis(self.db, "night", day=day.isoformat())
        pulse = next(item for item in basis["items"] if item["id"] == "heart_rate")
        self.assertEqual(pulse["status"], "partial")
        self.assertEqual(basis["source_status"], "partial")

    def test_series_without_daily_hrv_is_not_enough_for_the_chart(self):
        day = date(2026, 11, 2)
        self.db.add(_series(day, "hrv_night", 6))
        self.db.commit()
        basis = build_analysis_basis(self.db, "hrv", start_date=day.isoformat(), end_date=day.isoformat())
        aggregate = next(item for item in basis["items"] if item["id"] == "hrv_aggregate")
        self.assertEqual(aggregate["available"], 0)
        self.assertNotEqual(basis["evidence_status"], "available")
        self.assertEqual(basis["action"]["kind"], "fetch")
        self.assertEqual(basis["calculation_status"], "calculation_missing")
        self.assertIn("daglig HRV mangler", basis["meaning"])

    def test_empty_activity_store_is_local_gap_not_unknown_source(self):
        basis = build_analysis_basis(self.db, "load", start_date="2026-11-01", end_date="2026-11-07")
        self.assertEqual(basis["source_status"], "not_synced")
        self.assertIn("Ingen aktiviteter er lagret lokalt", basis["headline"])
        self.assertEqual(basis["action"]["kind"], "explain")
        self.assertIsNone(basis["action"]["repair"])

    def test_form_without_stored_activities_does_not_offer_fetch(self):
        basis = build_analysis_basis(self.db, "form", start_date="2026-08-01", end_date="2026-11-07")
        self.assertEqual(basis["source_status"], "not_synced")
        self.assertEqual(basis["action"]["kind"], "explain")
        self.assertNotEqual(basis["action"]["kind"], "fetch")
        self.assertIn("Ingen aktiviteter er lagret lokalt", basis["headline"])

    def test_night_sample_count_is_not_described_as_time_coverage(self):
        day = date(2026, 11, 29)
        self.db.add(_series(day, "sleep_timeline", 4))
        self.db.commit()
        basis = build_analysis_basis(self.db, "night", day=day.isoformat())
        sleep = next(item for item in basis["items"] if item["id"] == "sleep_stages")
        self.assertIn("Punktantall er ikke tidsdekning", sleep["denominator_rule"])

    def test_get_analysis_basis_does_not_call_garmin_or_write(self):
        app = FastAPI()
        app.include_router(data_quality.router, prefix="/api")

        def override():
            yield self.db

        app.dependency_overrides[get_db] = override
        client = TestClient(app)
        with patch("app.services.garmin_health_sync.GarminHealthSyncService.backfill") as backfill:
            response = client.get("/api/data-quality/analysis-basis", params={"analysis": "sleep", "start_date": "2026-11-01", "end_date": "2026-11-02"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["garmin_calls"], 0)
        backfill.assert_not_called()
        self.assertEqual(self.db.query(Sleep).count(), 0)


class AnalysisRepairChainTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = make_memory_engine()
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        dispose_engine(self.engine)

    async def test_hrv_repair_stores_aggregate_before_analysis_is_current(self):
        day = date(2026, 11, 2)
        self.db.add(_series(day, "hrv_night", 2))
        self.db.commit()
        before = build_analysis_basis(self.db, "hrv", start_date=day.isoformat(), end_date=day.isoformat())
        self.assertEqual(before["calculation_status"], "calculation_missing")
        self.assertEqual(before["action"]["kind"], "fetch")

        garmin = MagicMock()
        garmin.get_hrv_raw = AsyncMock(return_value={
            "hrvSummary": {"lastNightAvg": 42, "weeklyAvg": 40, "status": "BALANCED"},
            "hrvReadings": [
                {"readingTimeGMT": "2026-11-02T01:10:00.0", "hrvValue": 41},
                {"readingTimeGMT": "2026-11-02T01:15:00.0", "hrvValue": 43},
            ],
        })
        service = DataRepairService(self.db, garmin_client=garmin)
        params = {
            "start_date": day.isoformat(),
            "end_date": day.isoformat(),
            "metric_ids": ["health.hrv_night"],
            "missing_only": True,
            "allow_garmin": True,
            "recalculate": True,
            "max_garmin_calls": 5,
        }
        preview = service.preview(params)
        self.assertEqual(preview["garmin_calls"], 0)
        started = service.start({**params, "preview_fingerprint": preview["preview_fingerprint"]})
        result = await service.execute_job(started["job_id"])
        self.db.expire_all()
        stored = self.db.query(HRV).filter(HRV.measurement_date == day).first()
        self.assertIsNotNone(stored)
        self.assertEqual(stored.rmssd, 42)
        after = build_analysis_basis(self.db, "hrv", start_date=day.isoformat(), end_date=day.isoformat())
        aggregate = next(item for item in after["items"] if item["id"] == "hrv_aggregate")
        self.assertEqual(aggregate["available"], 1)
        self.assertEqual(after["calculation_status"], "available")
        self.assertIn("summary", result)
        self.assertGreaterEqual(garmin.get_hrv_raw.await_count, 1)
        status = service.get_status(started["job_id"])
        self.assertIn(status["status"], {"completed", "stopped", "failed"})
        self.assertIsNotNone(status["summary"])


if __name__ == "__main__":
    unittest.main()
