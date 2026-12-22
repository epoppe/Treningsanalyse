"""Samlet deknings- og kvalitetskontroll for restitusjonsanalyser."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import (
    Activity,
    ActivityType,
    Base,
    Sleep,
    SteadyRunningSegmentRecord,
    SteadyRunningSegmentState,
)
from app.services.hrv_speed_response_service import hrv_speed_response
from app.services.load_speed_response_service import history_window
from app.services.quality_session_spacing_response_service import quality_session_spacing_response
from app.services.recovery_analysis_coverage_service import (
    ANALYSIS_CUMULATIVE,
    ANALYSIS_HRV,
    ANALYSIS_RESTING,
    ANALYSIS_SLEEP,
    ANALYSIS_SPACING,
    recovery_analysis_coverage,
)
from app.services.resting_hr_speed_response_service import resting_hr_speed_response
from app.services.segment_speed_at_hr_service import load_speed_observations
from app.services.sleep_speed_response_service import sleep_speed_response
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from tests.sqlite_test_utils import make_memory_engine


AS_OF = date(2026, 12, 20)


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class RecoveryAnalysisCoverageTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        self.engine = engine
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.running = ActivityType(type_key="running", type_name="Running")
        self.db.add(self.running)
        self.db.commit()
        self.hash = parameter_hash()

    def add_run(self, activity_id, start, *, local_day=None, duration=3000, temperature=8.0, speed=12.0, hr=150.0):
        day = local_day if local_day is not None else start.date()
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=str(activity_id),
                start_time=start,
                local_start_date=day,
                activity_type=self.running,
                duration=duration,
                distance=10000,
                temperature=temperature,
                weather_source="met_frost",
            )
        )
        self.db.flush()
        self.db.add(
            SteadyRunningSegmentState(
                activity_id=str(activity_id),
                algorithm_version=ALGORITHM_VERSION,
                source_hash="source",
                parameter_hash=self.hash,
                status="CALCULATED",
                segment_count=1,
            )
        )
        self.db.add(
            SteadyRunningSegmentRecord(
                activity_id=str(activity_id),
                segment_index=0,
                start_timestamp="t0",
                end_timestamp="t1",
                start_offset_seconds=0,
                end_offset_seconds=300,
                duration_seconds=300,
                mean_speed_mps=_speed_mps(speed),
                mean_heart_rate=hr,
                mean_grade_pct=0.2,
                heart_rate_coverage_pct=98,
                speed_coverage_pct=99,
                grade_unknown=False,
                mean_temperature=temperature,
                heart_rate_drift_bpm=1.0,
                algorithm_version=ALGORITHM_VERSION,
            )
        )

    def add_sleep(self, sleep_date, *, wake, bedtime=None, hours=7.0):
        self.db.add(
            Sleep(
                sleep_date=sleep_date,
                bedtime=bedtime,
                wake_time=wake,
                total_sleep_time=None if hours is None else hours * 3600.0,
            )
        )

    def seed_runs(self, count, *, with_sleep=False, start=date(2026, 6, 1), step=3, prefix="run"):
        for index in range(count):
            day = start + timedelta(days=index * step)
            start_time = datetime.combine(day, datetime.min.time()).replace(hour=8)
            if with_sleep:
                wake = datetime.combine(day, datetime.min.time()).replace(hour=6)
                self.add_sleep(day, wake=wake, bedtime=wake - timedelta(hours=8), hours=6.0 + (index % 5) * 0.4)
            self.add_run(f"{prefix}-{index}", start_time, local_day=day, speed=11.0 + index * 0.03)
        self.db.commit()

    def overview(self, **kwargs):
        return recovery_analysis_coverage(self.db, AS_OF, 150, **kwargs)

    def row(self, payload, analysis_id):
        return next(item for item in payload["analyses"] if item["analysis_id"] == analysis_id)

    def test_empty_database_has_five_rows_and_null_percentages(self):
        payload = self.overview()
        self.assertEqual(payload["analysis_count"], 5)
        self.assertEqual([row["analysis_id"] for row in payload["analyses"]], [
            ANALYSIS_SLEEP,
            ANALYSIS_CUMULATIVE,
            ANALYSIS_HRV,
            ANALYSIS_RESTING,
            ANALYSIS_SPACING,
        ])
        sleep = self.row(payload, ANALYSIS_SLEEP)
        resting = self.row(payload, ANALYSIS_RESTING)
        spacing = self.row(payload, ANALYSIS_SPACING)
        self.assertEqual(sleep["coverage"]["eligible_activity_count"], 0)
        self.assertIsNone(sleep["coverage_metrics"][0]["percentage"])
        self.assertIsNone(resting["coverage_metrics"][1]["percentage"])
        self.assertEqual(resting["coverage_metrics"][1]["denominator_unit"], "eligible_run_days")
        self.assertIsNone(spacing["source_coverage"]["percentage"])
        self.assertEqual(spacing["source_coverage"]["denominator_unit"], "candidate_pairs")
        self.assertEqual(sleep["analysis_period"]["months"], 12)
        self.assertEqual(spacing["analysis_period"]["months"], 36)
        self.assertNotEqual(sleep["analysis_period"]["start"], spacing["analysis_period"]["start"])
        self.assertEqual(payload["segment_load_count"], 2)
        self.assertEqual(payload["sleep_calculation_count"], 1)
        self.assertNotIn("activity_id", str(payload))

    def test_zero_of_twenty_is_zero_percent(self):
        self.seed_runs(20)
        payload = self.overview()
        sleep = self.row(payload, ANALYSIS_SLEEP)
        metric = next(item for item in sleep["coverage_metrics"] if item["name"] == "sleep_coverage_pct")
        self.assertEqual(metric["numerator"], 0)
        self.assertEqual(metric["denominator"], 20)
        self.assertEqual(metric["percentage"], 0.0)
        self.assertEqual(sleep["valid_observation_count"], 0)
        self.assertEqual(sleep["status"], "INSUFFICIENT_DATA")

    def test_twenty_nine_and_thirty_sleep_observations(self):
        self.seed_runs(29, with_sleep=True)
        short = self.row(self.overview(), ANALYSIS_SLEEP)
        self.assertEqual(short["valid_observation_count"], 29)
        self.assertIn("INSUFFICIENT_OBSERVATIONS", short["correlation_quality_reasons"])
        self.assertEqual(short["minimum_requirements"]["minimum_observations"], 30)
        self.assertEqual(short["minimum_requirements"]["minimum_span_days"], 60)
        self.db.query(Sleep).delete()
        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_runs(30, with_sleep=True)
        full = self.row(self.overview(), ANALYSIS_SLEEP)
        direct = sleep_speed_response(self.db, AS_OF, 12, 150)
        self.assertEqual(full["valid_observation_count"], 30)
        self.assertEqual(full["spearman_rho"], direct["correlation"]["spearman_rho"])
        self.assertEqual(full["status"], direct["status"])
        self.assertNotIn("INSUFFICIENT_OBSERVATIONS", full["correlation_quality_reasons"])

    def test_missing_source_time_link_and_baseline_are_separate(self):
        day = date(2026, 6, 18)
        self.add_run("missing", datetime.combine(day, datetime.min.time()).replace(hour=8), local_day=day)
        self.db.commit()
        missing = self.row(self.overview(), ANALYSIS_SLEEP)
        self.assertEqual(missing["exclusion_counts"].get("MISSING_SLEEP_DATA"), 1)
        self.assertEqual(missing["bottlenecks"][0]["stage"], "SOURCE")

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        date_only_day = date(2026, 6, 21)
        self.add_run("date-only", datetime.combine(date_only_day, datetime.min.time()).replace(hour=8), local_day=date_only_day)
        self.add_sleep(date_only_day, wake=None, hours=7.0)
        self.db.commit()
        timed = self.row(self.overview(), ANALYSIS_SLEEP)
        self.assertEqual(timed["exclusion_counts"].get("DATE_ONLY_SLEEP_MATCH"), 1)
        self.assertEqual(timed["exclusion_counts"].get("UNCERTAIN_TIME_MATCH"), 1)
        stages = {item["reason"]: item["stage"] for item in timed["bottlenecks"]}
        self.assertEqual(stages["DATE_ONLY_SLEEP_MATCH"], "TIME_LINK")
        self.assertGreater(sum(timed["exclusion_counts"].values()), timed["coverage"]["excluded_activity_count"])

        self.db.query(Sleep).delete()
        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        run_day = date(2026, 6, 24)
        for offset in range(3):
            night = run_day - timedelta(days=offset)
            wake = datetime.combine(night, datetime.min.time()).replace(hour=6)
            self.add_sleep(night, wake=wake, bedtime=wake - timedelta(hours=7), hours=7.0)
        self.add_run("baseline", datetime.combine(run_day, datetime.min.time()).replace(hour=8), local_day=run_day)
        self.db.commit()
        cumulative = self.row(self.overview(), ANALYSIS_CUMULATIVE)
        self.assertEqual(cumulative["coverage"]["complete_three_night_count"], 1)
        self.assertEqual(cumulative["exclusion_counts"].get("INSUFFICIENT_BASELINE_HISTORY"), 1)
        self.assertEqual(
            {item["stage"] for item in cumulative["bottlenecks"] if item["reason"] == "INSUFFICIENT_BASELINE_HISTORY"},
            {"BASELINE"},
        )
        resting = self.row(self.overview(), ANALYSIS_RESTING)
        self.assertEqual(resting["exclusion_counts"].get("MISSING_RESTING_HR"), 1)
        self.assertEqual(
            {item["stage"] for item in resting["bottlenecks"] if item["reason"] == "MISSING_RESTING_HR"},
            {"SOURCE"},
        )

    def test_zero_correlation_and_quality_warnings_stay_valid(self):
        from app.services.recovery_analysis_coverage_service import _sleep_row

        row = _sleep_row(
            {
                "status": "VALID",
                "analysis_period": {
                    "as_of_date": AS_OF.isoformat(),
                    "months": 12,
                    "start": "2025-12-20",
                    "end": "2026-12-19",
                },
                "coverage": {
                    "eligible_activity_count": 30,
                    "matched_sleep_count": 30,
                    "valid_observation_count": 30,
                    "sleep_coverage_pct": 100.0,
                    "excluded_activity_count": 0,
                    "exclusion_counts": {},
                    "first_observation_date": "2026-01-01",
                    "last_observation_date": "2026-06-01",
                },
                "correlation": {
                    "status": "VALID",
                    "spearman_rho": 0.0,
                    "quality_reasons": [],
                    "minimum_observations": 30,
                    "minimum_span_days": 60,
                    "minimum_sleep_iqr_hours": 0.5,
                },
                "quality_reasons": ["MISSING_TEMPERATURE"],
                "limitations": "Korrelasjon er ikke årsakseffekt.",
                "sleep_groups": [{"group": "SHORT", "activity_count": 10}],
            }
        )
        self.assertEqual(row["status"], "VALID")
        self.assertEqual(row["spearman_rho"], 0.0)
        self.assertIsNone(row["primary_reason"])
        self.assertIn("MISSING_TEMPERATURE", row["quality_reasons"])

    def test_technical_error_is_not_missing_data(self):
        self.seed_runs(2, with_sleep=True)
        with patch(
            "app.services.recovery_analysis_coverage_service.hrv_speed_response",
            side_effect=RuntimeError("secret stack"),
        ):
            payload = self.overview()
        hrv = self.row(payload, ANALYSIS_HRV)
        sleep = self.row(payload, ANALYSIS_SLEEP)
        self.assertEqual(hrv["status"], "ERROR")
        self.assertEqual(hrv["primary_reason"], "CALCULATION_ERROR")
        self.assertEqual(hrv["error_message"], "Analysen kunne ikke beregnes.")
        self.assertNotIn("secret stack", str(payload))
        self.assertNotEqual(sleep["status"], "ERROR")
        self.assertEqual(payload["status"], "PARTIAL")
        self.assertEqual(payload["status_counts"]["ERROR"], 1)

    def test_future_records_are_excluded(self):
        self.seed_runs(1, with_sleep=True, start=date(2026, 12, 10))
        future = AS_OF
        wake = datetime.combine(future, datetime.min.time()).replace(hour=6)
        self.add_sleep(future, wake=wake, bedtime=wake - timedelta(hours=7), hours=7.5)
        self.add_run("future", datetime.combine(future, datetime.min.time()).replace(hour=8), local_day=future, speed=13.0)
        self.db.commit()
        sleep = self.row(self.overview(), ANALYSIS_SLEEP)
        direct = sleep_speed_response(self.db, AS_OF, 12, 150)
        self.assertEqual(sleep["coverage"]["eligible_activity_count"], direct["coverage"]["eligible_activity_count"])
        self.assertEqual(sleep["coverage"]["eligible_activity_count"], 1)
        self.assertEqual(sleep["last_observation_date"], "2026-12-10")

    def test_existing_results_match_overview_and_sleep_runs_once(self):
        self.seed_runs(4, with_sleep=True)
        sleep = sleep_speed_response(self.db, AS_OF, 12, 150)
        hrv = hrv_speed_response(self.db, AS_OF, 12, 150)
        resting = resting_hr_speed_response(self.db, AS_OF, 12, 150)
        spacing = quality_session_spacing_response(self.db, AS_OF, 36, 150)
        with patch(
            "app.services.recovery_analysis_coverage_service.sleep_speed_response",
            wraps=sleep_speed_response,
        ) as sleep_call:
            payload = self.overview()
        self.assertEqual(sleep_call.call_count, 1)
        self.assertEqual(
            self.row(payload, ANALYSIS_SLEEP)["coverage"]["valid_observation_count"],
            sleep["coverage"]["valid_observation_count"],
        )
        self.assertEqual(
            self.row(payload, ANALYSIS_CUMULATIVE)["spearman_rho"],
            sleep["cumulative_sleep_response"]["correlation"]["spearman_rho"],
        )
        self.assertEqual(
            self.row(payload, ANALYSIS_HRV)["coverage"]["matched_hrv_count"],
            hrv["coverage"]["matched_hrv_count"],
        )
        self.assertEqual(self.row(payload, ANALYSIS_HRV)["coverage"]["selected_night_count"], hrv["coverage"]["selected_night_count"])
        self.assertEqual(
            self.row(payload, ANALYSIS_RESTING)["coverage"]["eligible_day_count"],
            resting["coverage"]["eligible_day_count"],
        )
        self.assertEqual(
            self.row(payload, ANALYSIS_SPACING)["coverage"]["candidate_pair_count"],
            spacing["coverage"]["candidate_pair_count"],
        )
        self.assertEqual(
            self.row(payload, ANALYSIS_SPACING)["coverage"]["pair_coverage_pct"],
            spacing["coverage"]["pair_coverage_pct"],
        )

    def test_shared_segment_load_matches_independent_window(self):
        self.seed_runs(3, with_sleep=True)
        window = history_window(AS_OF, 12)
        loaded = load_speed_observations(self.db, AS_OF, window["start"], window["end"])
        shared = sleep_speed_response(self.db, AS_OF, 12, 150, loaded=loaded)
        independent = sleep_speed_response(self.db, AS_OF, 12, 150)
        shared.pop("calculation_seconds")
        independent.pop("calculation_seconds")
        self.assertEqual(shared, independent)

    def test_query_and_segment_load_limits(self):
        self.seed_runs(6, with_sleep=True)
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        with patch(
            "app.services.recovery_analysis_coverage_service.load_speed_observations",
            wraps=load_speed_observations,
        ) as loader:
            recovery_analysis_coverage(self.db, AS_OF, 150)
            short_loads = loader.call_count
        short = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        statements.clear()
        self.seed_runs(6, with_sleep=True, start=date(2026, 8, 1), prefix="more")
        statements.clear()
        before_changes = self.db.connection().connection.total_changes
        with patch(
            "app.services.recovery_analysis_coverage_service.load_speed_observations",
            wraps=load_speed_observations,
        ) as loader:
            recovery_analysis_coverage(self.db, AS_OF, 150)
            long_loads = loader.call_count
        long = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(self.db.connection().connection.total_changes, before_changes)
        self.assertEqual(short_loads, 2)
        self.assertEqual(long_loads, 2)
        self.assertEqual(short, long)
        self.assertLessEqual(short, 40)

    def test_api_defaults_and_classification_flags(self):
        import tempfile
        from pathlib import Path

        from app.dependencies import get_data_storage, get_db
        from app.main import app
        from app.storage import DataStorage

        def _db():
            yield self.db

        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        storage = DataStorage(str(Path(tmpdir.name) / "data"))
        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_data_storage] = lambda: storage
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)
        response = client.get("/api/analysis/personal/recovery-analysis-coverage", params={"as_of_date": AS_OF.isoformat()})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["target_hr_bpm"], 150.0)
        self.assertEqual(body["analysis_count"], 5)
        self.assertFalse(body["classification_basis"]["use_fit_interval_fallback"])
        self.assertFalse(body["classification_basis"]["use_manual_session_reviews"])
        flagged = client.get(
            "/api/analysis/personal/recovery-analysis-coverage",
            params={
                "as_of_date": AS_OF.isoformat(),
                "target_hr_bpm": 140,
                "use_manual_session_reviews": True,
            },
        )
        self.assertEqual(flagged.status_code, 200)
        self.assertEqual(flagged.json()["target_hr_bpm"], 140.0)
        self.assertTrue(flagged.json()["classification_basis"]["use_manual_session_reviews"])
        mismatch = client.get(
            "/api/analysis/personal/recovery-analysis-coverage",
            params={"as_of_date": AS_OF.isoformat(), "day": "2026-12-19"},
        )
        self.assertEqual(mismatch.status_code, 400)
        bad = client.get("/api/analysis/personal/recovery-analysis-coverage", params={"target_hr_bpm": 155})
        self.assertEqual(bad.status_code, 400)


if __name__ == "__main__":
    unittest.main()
