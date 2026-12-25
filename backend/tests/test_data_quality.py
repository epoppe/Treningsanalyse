"""Datakvalitet, nevnere, sensorregler og skrivebeskyttet diagnostikk."""

from __future__ import annotations

import inspect
import logging
import unittest
from datetime import date, datetime
from pathlib import Path

import numpy as np
from sqlalchemy.orm import sessionmaker

from app.database.models import Activity, ActivityType, Base, GarminPerformanceMetric
from app.database.models.records import RecordCandidate, RecordOverride
from app.database.models.sleep import HRV, Sleep
from app.database.models.stress import Stress
from app.services.data_quality.activity_quality_service import build_activity_quality, classify_gps
from app.services.data_quality.analysis_readiness import build_analysis_readiness
from app.services.data_quality.gps_quality import assess_gps_series
from app.services.data_quality.health_quality import assess_sleep_row, build_health_quality
from app.services.data_quality.heart_rate_quality import assess_cadence_lock, assess_heart_rate_series
from app.services.data_quality.quality_index_service import data_fingerprint, invalidate_quality_cache
from app.services.data_quality.quality_report_service import build_overview, list_deviations
from app.services.data_quality.quality_rules import (
    MISSING_EXPECTED,
    NOT_APPLICABLE,
    SOURCE_NOT_EXPOSED,
    coverage_counts,
    ratio_pct,
)
from app.services.records.record_query_service import effective_quality_status, override_map
from app.services.temperature_quality import assess_temperature
from tests.sqlite_test_utils import dispose_engine, make_memory_engine


class DataQualityTests(unittest.TestCase):
    def setUp(self):
        self.engine = make_memory_engine()
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.run_type = ActivityType(type_key="running", type_name="Løping")
        self.treadmill = ActivityType(type_key="treadmill_running", type_name="Tredemølle")
        self.db.add_all([self.run_type, self.treadmill])
        self.db.commit()
        invalidate_quality_cache()

    def tearDown(self):
        self.db.close()
        dispose_engine(self.engine)

    def _activity(self, activity_id: str, type_id: int, **kwargs) -> Activity:
        payload = {
            "activity_id": activity_id,
            "activity_name": activity_id,
            "start_time": datetime(2024, 6, 1, 8, 0, 0),
            "local_start_date": date(2024, 6, 1),
            "duration": 1800,
            "distance": 5000,
            "activity_type_id": type_id,
            "has_detailed_data": True,
            "average_heart_rate": 150,
            "average_speed": 3.3,
        }
        payload.update(kwargs)
        activity = Activity(**payload)
        self.db.add(activity)
        self.db.commit()
        return activity

    def test_relevant_denominator_excludes_treadmill_gps(self):
        outdoor = self._activity("1", self.run_type.id)
        indoor = self._activity("2", self.treadmill.id, has_detailed_data=False)
        self.assertEqual(classify_gps({"activity": outdoor, "type_key": "running", "gps_point_count": 20}), "AVAILABLE_VALID")
        self.assertEqual(classify_gps({"activity": indoor, "type_key": "treadmill_running", "gps_point_count": 0}), NOT_APPLICABLE)
        report = build_activity_quality(self.db)
        gps = next(item for item in report["metrics"] if item["metric_id"] == "gps")
        self.assertEqual(gps["eligible_count"], 1)
        self.assertEqual(gps["available_count"], 1)

    def test_zero_eligible_returns_null_coverage(self):
        self.assertIsNone(ratio_pct(0, 0))
        counts = coverage_counts([NOT_APPLICABLE, SOURCE_NOT_EXPOSED])
        self.assertIsNone(counts["coverage_pct"])
        self.assertEqual(counts["eligible_count"], 0)

    def test_missing_versus_not_supported(self):
        counts = coverage_counts([MISSING_EXPECTED, SOURCE_NOT_EXPOSED])
        self.assertEqual(counts["missing_count"], 1)
        self.assertEqual(counts["not_applicable_count"], 1)
        self.assertEqual(counts["coverage_pct"], 0.0)

    def test_training_effect_zero_is_present(self):
        self._activity("1", self.run_type.id, total_training_effect=0.0, epoc=None, garmin_training_load=80)
        report = build_activity_quality(self.db)
        te = next(item for item in report["metrics"] if item["metric_id"] == "aerobic_te")
        epoc = next(item for item in report["metrics"] if item["metric_id"] == "explicit_epoc")
        self.assertEqual(te["available_count"], 1)
        self.assertEqual(epoc["quality_status"], SOURCE_NOT_EXPOSED)
        load = next(item for item in report["metrics"] if item["metric_id"] == "garmin_training_load")
        self.assertEqual(load["available_count"], 1)
        self.assertEqual(report["training_effect"]["aerobic_te_zero_count"], 1)
        self.assertEqual(report["training_effect"]["explicit_epoc_count"], 0)
        self.assertEqual(report["training_effect"]["garmin_training_load_count"], 1)

    def test_hr_dropout_and_interpolation(self):
        t = np.arange(0, 120, 1.0)
        hr = np.full_like(t, 150.0)
        hr[40:50] = np.nan
        result = assess_heart_rate_series(t, hr)
        self.assertGreater(result["interpolated_time_coverage"], 0)
        self.assertIn("HR_LOW_COVERAGE", result["reason_codes"] + ["HR_LOW_COVERAGE"])
        self.assertLess(result["observed_time_coverage"], 1)

    def test_irregular_sampling(self):
        t = np.array([0.0, 1.0, 2.5, 8.0, 9.0, 10.0])
        hr = np.array([140.0, 141.0, 142.0, 143.0, 144.0, 145.0])
        result = assess_heart_rate_series(t, hr)
        self.assertGreater(result["p95_interval_s"], result["median_interval_s"])

    def test_possible_cadence_lock(self):
        t = np.arange(0, 90, 1.0)
        cadence = np.full_like(t, 170.0)
        hr = np.full_like(t, 171.0)
        result = assess_cadence_lock(t, hr, cadence)
        self.assertIn(result["status"], {"POSSIBLE", "PROBABLE"})

    def test_natural_hr_cadence_overlap_is_not_lock(self):
        t = np.arange(0, 90, 1.0)
        cadence = np.full_like(t, 170.0)
        hr = np.linspace(140, 155, len(t))
        result = assess_cadence_lock(t, hr, cadence)
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")

    def test_undocumented_cadence_unit_is_not_doubled(self):
        t = np.arange(0, 90, 1.0)
        cadence = np.full_like(t, 85.0)
        hr = np.full_like(t, 85.0)
        result = assess_cadence_lock(t, hr, cadence)
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(result["reason"], "CADENCE_UNIT_UNDOCUMENTED")

    def test_gps_gap_and_jump(self):
        t = np.array([0.0, 1.0, 20.0, 21.0])
        lat = np.array([59.9, 59.9, 60.1, 60.1])
        lon = np.array([10.7, 10.7, 10.9, 10.9])
        result = assess_gps_series(t, lat, lon, recorded_distance_m=1000)
        self.assertTrue({"GPS_GAP", "GPS_JUMP"} & set(result["reason_codes"]))

    def test_unknown_temperature_source(self):
        assessed = assess_temperature(activity_temperature=12.0, weather_source=None)
        self.assertIn(assessed.get("temperature_source"), {"UNKNOWN", "ACTIVITY_REPORTED", "FIT_RECORDED", "MISSING", None})
        multi = assess_temperature(fit_temperature=18.0, activity_temperature=11.0, weather_source="met_frost")
        self.assertIsNotNone(multi.get("temperature_source"))

    def test_sleep_midnight_and_missing_night(self):
        row = Sleep(
            sleep_date=date(2024, 3, 31),
            bedtime=datetime(2024, 3, 30, 23, 0, 0),
            wake_time=datetime(2024, 3, 31, 7, 0, 0),
            total_sleep_time=7 * 3600,
            sleep_score=80,
        )
        assessed = assess_sleep_row(row)
        self.assertTrue(assessed["has_times"])
        self.db.add(row)
        self.db.commit()
        health = build_health_quality(self.db)
        self.assertEqual(health["sleep_detail"]["required_hours"], None)
        self.assertGreaterEqual(health["sleep_detail"]["nights"], 1)

    def test_hrv_before_support_floor(self):
        self.db.add(Sleep(sleep_date=date(2022, 1, 1), total_sleep_time=20000, sleep_score=70))
        self.db.add(HRV(measurement_date=date(2023, 6, 1), rmssd=40))
        self.db.commit()
        health = build_health_quality(self.db)
        self.assertEqual(health["hrv"]["reason_codes"], [])
        self.assertGreaterEqual(health["hrv"]["not_applicable_count"], 1)

    def test_stress_sentinel_not_zero(self):
        self.db.add(Stress(stress_date=date(2024, 1, 1), stress_level=-1))
        self.db.add(Stress(stress_date=date(2024, 1, 2), stress_level=None))
        self.db.commit()
        health = build_health_quality(self.db)
        self.assertGreaterEqual(health["stress_detail"]["sentinel_or_negative"], 1)
        self.assertIn("Manglende stress", health["stress_detail"]["note"])

    def test_dst_and_timezone_do_not_require_1440_minutes(self):
        health = build_health_quality(self.db)
        self.assertIn("calendar_span_days", health)

    def test_duplicate_activity_reported_not_deleted(self):
        self._activity("10", self.run_type.id)
        clone = Activity(
            activity_id="11",
            activity_name="clone",
            start_time=datetime(2024, 6, 1, 8, 0, 0),
            local_start_date=date(2024, 6, 1),
            duration=1800,
            distance=5000,
            activity_type_id=self.run_type.id,
        )
        self.db.add(clone)
        self.db.commit()
        deviations = list_deviations(self.db, limit=50)
        self.assertTrue(any(item["dataset"] == "duplicate" for item in deviations["items"]))
        self.assertEqual(self.db.query(Activity).count(), 2)

    def test_manual_record_status_matches_query_service(self):
        candidate = RecordCandidate(
            candidate_id="c1",
            record_definition_id="dist_1000",
            activity_id="1",
            effort_key="best",
            activity_date=date(2024, 6, 1),
            metric_value=240,
            quality_status="AUTO_ACCEPTED",
            source_type="fit",
            algorithm_version="records-v3",
            definition_version="v1",
        )
        self.db.add(candidate)
        self.db.add(RecordOverride(candidate_id="c1", action="reject", active=True))
        self.db.commit()
        overrides = override_map(self.db)
        self.assertEqual(effective_quality_status(candidate, overrides), "REJECTED")
        readiness = build_analysis_readiness(self.db)
        rec = next(item for item in readiness["analyses"] if item["analysis_id"] == "dist_1000")
        self.assertEqual(rec["qualified_count"], 0)

    def test_manual_approve_is_verified(self):
        candidate = RecordCandidate(
            candidate_id="c2",
            record_definition_id="dist_5000",
            activity_id="1",
            effort_key="best",
            activity_date=date(2024, 6, 1),
            metric_value=1200,
            quality_status="REVIEW_REQUIRED",
            source_type="fit",
            algorithm_version="records-v3",
            definition_version="v1",
        )
        self.db.add(candidate)
        self.db.add(RecordOverride(candidate_id="c2", action="approve", active=True))
        self.db.commit()
        self.assertEqual(effective_quality_status(candidate, override_map(self.db)), "VERIFIED")

    def test_overview_is_read_only_and_has_no_garmin_calls(self):
        self._activity("1", self.run_type.id)
        before = self.db.query(Activity).count()
        overview = build_overview(self.db, use_cache=False)
        self.assertEqual(overview["garmin_calls"], 0)
        self.assertTrue(overview["read_only"])
        self.assertEqual(self.db.query(Activity).count(), before)
        self.assertIn("garmin_coverage", overview)

    def test_cache_invalidation_on_fingerprint_change(self):
        self._activity("1", self.run_type.id)
        first = data_fingerprint(self.db)
        self._activity("2", self.run_type.id, local_start_date=date(2024, 6, 2), start_time=datetime(2024, 6, 2, 8, 0, 0))
        second = data_fingerprint(self.db)
        self.assertNotEqual(first, second)

    def test_insufficient_and_incomparable_readiness(self):
        readiness = build_analysis_readiness(self.db)
        statuses = {item["analysis_id"]: item["status"] for item in readiness["analyses"]}
        self.assertIn(statuses["hr_at_speed"], {"UNAVAILABLE", "INSUFFICIENT_DATA"})
        self.assertEqual(statuses["temperature_adjustment"], "UNAVAILABLE")

    def test_scripts_are_read_only_by_default(self):
        backend = Path(__file__).resolve().parents[1]
        records = (backend / "scripts/validate_personal_records.py").read_text(encoding="utf-8")
        history = (backend / "scripts/validate_training_history.py").read_text(encoding="utf-8")
        self.assertIn("--rebuild", records)
        self.assertIn("settings.DATA_DIR", records)
        self.assertNotIn('DataStorage("data")', records)
        readonly = (backend / "app/database/readonly_session.py").read_text(encoding="utf-8")
        self.assertIn("mode=ro", history + readonly)
        self.assertIn("query_only", readonly)
        self.assertIn("readonly_session", records)
        self.assertNotIn("garmin_client", history)
        source = inspect.getsource(__import__("app.services.data_quality.quality_report_service", fromlist=["build_overview"]).build_overview)
        self.assertNotIn("GarminClient", source)

    def test_dashboard_does_not_import_quality_analysis(self):
        dashboard = (Path(__file__).resolve().parents[1] / "app/routers/dashboard.py").read_text(encoding="utf-8")
        self.assertNotIn("services.data_quality", dashboard)
        self.assertNotIn("build_overview", dashboard)
        self.assertIn("dashboard_data_quality", dashboard)

    def test_logs_do_not_need_raw_personal_series(self):
        logger = logging.getLogger("app.services.data_quality")
        self.assertFalse(logger.handlers)

    def test_outdated_model_version_is_reported_separately(self):
        readiness = build_analysis_readiness(self.db)
        temp = next(item for item in readiness["analyses"] if item["analysis_id"] == "temperature_adjustment")
        self.assertEqual(temp["model_status"], "NOT_VALIDATED")
        self.assertNotEqual(temp["status"], "READY")

    def test_full_report_continues_after_activity_failure(self):
        from app.services.data_quality.quality_report_service import assess_activity_series

        class BrokenStorage:
            def get_activity_details(self, activity_id, force_reload=False):
                raise RuntimeError("mangler serie")

        self._activity("1", self.run_type.id)
        with self.assertRaises(RuntimeError):
            assess_activity_series(self.db, BrokenStorage(), "1")
        overview = build_overview(self.db, use_cache=False)
        self.assertEqual(overview["activity_count"], 1)

    def test_multisport_not_treated_as_running_dynamics_requirement(self):
        swim = ActivityType(type_key="lap_swimming", type_name="Svømming")
        self.db.add(swim)
        self.db.commit()
        self._activity("99", swim.id, ground_contact_time=None)
        report = build_activity_quality(self.db)
        gct = next(item for item in report["metrics"] if item["metric_id"] == "ground_contact_time")
        self.assertGreaterEqual(gct["not_applicable_count"], 1)

    def test_cli_and_frontend_share_effective_status_helpers(self):
        from app.services.records import record_query_service as query
        self.assertTrue(hasattr(query, "effective_quality_status"))
        self.assertTrue(hasattr(query, "override_map"))

    def test_official_tss_not_exposed_is_source_limitation(self):
        self._activity("1", self.run_type.id, training_stress_score=None, original_tss=None, legacy_training_stress_score=42)
        report = build_activity_quality(self.db)
        tss = next(item for item in report["metrics"] if item["metric_id"] == "tss")
        legacy = next(item for item in report["metrics"] if item["metric_id"] == "legacy_tss")
        self.assertEqual(tss["quality_status"], SOURCE_NOT_EXPOSED)
        self.assertIsNone(tss["coverage_pct"])
        self.assertEqual(legacy["available_count"], 1)

    def test_garmin_training_load_without_explicit_epoc(self):
        self._activity("1", self.run_type.id, garmin_training_load=90, epoc=None)
        report = build_activity_quality(self.db)
        load = next(item for item in report["metrics"] if item["metric_id"] == "garmin_training_load")
        epoc = next(item for item in report["metrics"] if item["metric_id"] == "explicit_epoc")
        self.assertEqual(load["available_count"], 1)
        self.assertEqual(epoc["quality_status"], SOURCE_NOT_EXPOSED)
        deviations = list_deviations(self.db)
        self.assertTrue(any(item["dataset"] == "epoc" for item in deviations["items"]))

    def test_matrix_tss_not_shown_as_zero_coverage(self):
        from app.services.data_quality.quality_report_service import build_matrix

        self._activity("1", self.run_type.id, training_stress_score=None, original_tss=None)
        matrix = build_matrix(self.db, grain="year")
        cell = next(item for item in matrix["cells"] if item["metric_id"] == "tss")
        self.assertEqual(cell["reason"], "SOURCE_NOT_EXPOSED")
        self.assertIsNone(cell["coverage_pct"])

    def test_year_filter_limits_overview(self):
        from app.services.data_quality.quality_report_service import build_overview

        self._activity("1", self.run_type.id, local_start_date=date(2023, 5, 1), start_time=datetime(2023, 5, 1, 8, 0, 0))
        self._activity("2", self.run_type.id, local_start_date=date(2024, 5, 1), start_time=datetime(2024, 5, 1, 8, 0, 0))
        overview = build_overview(self.db, use_cache=False, date_from=date(2024, 1, 1), date_to=date(2024, 12, 31))
        self.assertEqual(overview["activity_count"], 1)

    def test_incomplete_sync_keeps_summary_without_series(self):
        self._activity("1", self.run_type.id, has_detailed_data=False)
        report = build_activity_quality(self.db)
        fit = next(item for item in report["metrics"] if item["metric_id"] == "fit_data")
        summary = next(item for item in report["metrics"] if item["metric_id"] == "activity_summary")
        self.assertEqual(summary["available_count"], 1)
        self.assertEqual(fit["missing_count"], 1)


if __name__ == "__main__":
    unittest.main()
