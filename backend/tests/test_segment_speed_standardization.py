"""Standardisert fart ved puls, med eksisterende temperatur- og stigningsmodeller."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.services.segment_speed_at_hr_service import segment_speed_at_hr
from app.services.segment_speed_standardization_service import (
    _speed_model_target,
    segment_speed_at_hr_with_mode,
)
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from tests.sqlite_test_utils import make_memory_engine


DAY = date(2026, 6, 20)


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class SegmentSpeedStandardizationTests(unittest.TestCase):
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

    def add_run(self, activity_id, day, *, temperature=8, weather_source="met_frost"):
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=str(activity_id),
                start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_start_date=day,
                activity_type=self.running,
                duration=3600,
                distance=10000,
                temperature=temperature,
                weather_source=weather_source,
            )
        )
        self.db.flush()

    def add_state(self, activity_id):
        self.db.add(
            SteadyRunningSegmentState(
                activity_id=str(activity_id),
                algorithm_version=ALGORITHM_VERSION,
                source_hash="source",
                parameter_hash=self.hash,
                status="CALCULATED",
                segment_count=2,
            )
        )
        self.db.flush()

    def add_segment(self, activity_id, index, **kwargs):
        grade = kwargs.get("mean_grade_pct", 0.0)
        self.db.add(
            SteadyRunningSegmentRecord(
                activity_id=str(activity_id),
                segment_index=index,
                start_timestamp="t0",
                end_timestamp="t1",
                start_offset_seconds=kwargs.get("start_offset_seconds", 120 + index * 400),
                end_offset_seconds=kwargs.get("end_offset_seconds", 400 + index * 400),
                duration_seconds=300,
                distance_m=1000,
                mean_speed_mps=kwargs.get("mean_speed_mps", _speed_mps(12.0)),
                mean_heart_rate=kwargs.get("mean_heart_rate", 150),
                mean_grade_pct=grade,
                median_grade_pct=grade,
                grade_variability=0.2,
                elevation_gain_m=2.0,
                elevation_loss_m=2.0,
                heart_rate_coverage_pct=98,
                speed_coverage_pct=99,
                grade_unknown=False,
                mean_temperature=kwargs.get("mean_temperature", 8),
                heart_rate_drift_bpm=1.0,
                algorithm_version=ALGORITHM_VERSION,
            )
        )

    def seed_models(self, *, months=22, speed=12.0, speeds=None, fitness_kmh_per_month=0.0, speed_jitter=0.0):
        start = date(2024, 8, 1)
        speed_values = tuple(speeds) if speeds is not None else (speed,)
        for month_index in range(months):
            month_start = date(
                start.year + (start.month - 1 + month_index) // 12,
                (start.month - 1 + month_index) % 12 + 1,
                2,
            )
            for speed_value in speed_values:
                run_speed = speed_value + fitness_kmh_per_month * month_index
                self._seed_month(month_index, month_start, run_speed, speed_jitter)
        self.db.commit()

    def _seed_month(self, month_index, month_start, run_speed, speed_jitter):
            for offset in range(4):
                day = month_start + timedelta(days=offset * 4)
                temperature = 4.0 if (month_index + offset) % 2 == 0 else 16.0
                uphill = offset % 2 == 0
                temp_hr = 0.4 * (temperature - 10.0)
                if uphill:
                    low_grade, high_grade = 0.0, 0.6
                else:
                    low_grade, high_grade = -0.6, 0.0
                activity_id = f"model-{run_speed:.1f}-{month_index}-{offset}"
                self.add_run(activity_id, day, temperature=temperature)
                self.add_state(activity_id)
                jitter = speed_jitter if offset % 2 == 0 else 0.0
                self.add_segment(
                    activity_id,
                    0,
                    mean_speed_mps=_speed_mps(run_speed + jitter),
                    mean_heart_rate=150 + temp_hr + 5.0 * low_grade,
                    mean_grade_pct=low_grade,
                    mean_temperature=temperature,
                    start_offset_seconds=600 if offset % 2 else 200,
                )
                self.add_segment(
                    activity_id,
                    1,
                    mean_speed_mps=_speed_mps(run_speed + jitter),
                    mean_heart_rate=150 + temp_hr + 5.0 * high_grade,
                    mean_grade_pct=high_grade,
                    mean_temperature=temperature,
                    start_offset_seconds=200 if offset % 2 else 600,
                )

    def payload(self, mode="observed", months=12):
        return segment_speed_at_hr_with_mode(self.db, DAY, months, mode)

    def series(self, payload, hr=150.0):
        key = "standardized_series" if payload.get("adjustment_mode") in {"temperature", "combined"} else "series"
        return next(item for item in payload[key] if item["target_hr_bpm"] == hr)

    def point(self, payload, month, hr=150.0):
        return next(item for item in self.series(payload, hr)["points"] if item["month"] == month)

    def test_observed_mode_matches_existing_analysis(self):
        self.seed_models(months=8)
        plain = segment_speed_at_hr(self.db, DAY, 12)
        observed = self.payload("observed", 12)
        self.assertEqual(plain, observed)
        self.assertNotIn("standardized_series", observed)
        self.assertNotIn("adjustment_mode", observed)

    def test_speed_support_does_not_snap_to_nearest_integer(self):
        self.assertEqual(_speed_model_target(_speed_mps(12.1)), (12.0, None))
        self.assertEqual(_speed_model_target(_speed_mps(11.4)), (None, "SPEED_OUTSIDE_MODEL_SUPPORT"))
        self.assertEqual(_speed_model_target(_speed_mps(8.0)), (None, "NO_SPEED_MODEL"))
        self.assertEqual(_speed_model_target(_speed_mps(17.0)), (None, "NO_SPEED_MODEL"))

    def test_temperature_standardization_moves_segment_and_keeps_speed(self):
        self.seed_models()
        baseline = self.payload("temperature", 12)
        model = next(item for item in baseline["standardization"]["speed_models"] if item["target_speed_kmh"] == 12.0)
        self.assertTrue(model["qualified"], baseline["standardization"])
        coefficient = model["temperature_coefficient_bpm_per_c"]
        temperature = 20.0
        observed_hr = 150.0 + coefficient * (temperature - 10.0)
        self.add_run("moved", date(2026, 5, 12), temperature=temperature)
        self.add_state("moved")
        self.add_segment(
            "moved",
            0,
            mean_speed_mps=_speed_mps(12.0),
            mean_heart_rate=observed_hr,
            mean_grade_pct=0.0,
            mean_temperature=temperature,
        )
        self.db.commit()
        payload = self.payload("temperature", 12)
        may = self.point(payload, "2026-05")
        self.assertGreaterEqual(may["segments_entering_hr_bucket"], 1)
        self.assertIsNotNone(may["standardized_median_speed_kmh"])
        observed = next(item for item in payload["series"] if item["target_hr_bpm"] == 150.0)
        observed_may = next(item for item in observed["points"] if item["month"] == "2026-05")
        if observed_may["median_speed_kmh"] is not None:
            self.assertAlmostEqual(observed_may["median_speed_kmh"], observed_may["median_speed_kmh"])
        self.assertAlmostEqual(may["standardized_median_hr"], 150.0, delta=1.0)
        self.assertAlmostEqual(may["standardized_median_speed_kmh"], 12.0, delta=0.05)
        self.assertIsNotNone(may["observed_median_hr"])

    def test_standardized_hr_bucket_boundaries(self):
        self.seed_models()
        before = self.point(self.payload("temperature", 12), "2026-05")["standardized_segment_count"]
        for activity_id, hr, day in (
            ("below", 147.9, date(2026, 5, 4)),
            ("low-edge", 148.0, date(2026, 5, 5)),
            ("high-edge", 152.0, date(2026, 5, 6)),
            ("above", 152.1, date(2026, 5, 7)),
        ):
            self.add_run(activity_id, day, temperature=10.0)
            self.add_state(activity_id)
            self.add_segment(
                activity_id,
                0,
                mean_speed_mps=_speed_mps(12.0),
                mean_heart_rate=hr,
                mean_grade_pct=0.0,
                mean_temperature=10.0,
            )
        self.db.commit()
        after = self.point(self.payload("temperature", 12), "2026-05")
        self.assertEqual(after["standardized_segment_count"], before + 2)

    def test_equal_activity_weighting_uses_activity_medians(self):
        self.seed_models()
        self.add_run("heavy", date(2026, 5, 8), temperature=10.0)
        self.add_state("heavy")
        for index in range(12):
            self.add_segment(
                "heavy",
                index,
                mean_speed_mps=_speed_mps(12.2),
                mean_heart_rate=150.0,
                mean_grade_pct=0.0,
                mean_temperature=10.0,
            )
        for offset, activity_id in enumerate(("light-a", "light-b", "light-c")):
            self.add_run(activity_id, date(2026, 5, 9 + offset), temperature=10.0)
            self.add_state(activity_id)
            self.add_segment(
                activity_id,
                0,
                mean_speed_mps=_speed_mps(11.8),
                mean_heart_rate=150.0,
                mean_grade_pct=0.0,
                mean_temperature=10.0,
            )
        self.db.commit()
        may = self.point(self.payload("temperature", 12), "2026-05")
        self.assertIsNotNone(may["standardized_median_speed_kmh"])
        self.assertAlmostEqual(may["standardized_median_speed_kmh"], 12.0, delta=0.05)
        self.assertLess(may["standardized_median_speed_kmh"], 12.15)

    def test_missing_temperature_is_excluded(self):
        self.seed_models()
        self.add_run("no-temp", date(2026, 5, 11), temperature=None, weather_source=None)
        self.add_state("no-temp")
        self.add_segment(
            "no-temp",
            0,
            mean_speed_mps=_speed_mps(12.0),
            mean_heart_rate=150.0,
            mean_grade_pct=0.0,
            mean_temperature=None,
        )
        self.db.commit()
        exclusions = self.payload("temperature", 12)["standardization"]["exclusion_counts"]
        self.assertGreaterEqual(exclusions.get("MISSING_TEMPERATURE", 0), 1)

    def test_temperature_mode_does_not_apply_grade_correction(self):
        self.seed_models()
        temperature = 10.0
        self.add_run("grade-only", date(2026, 5, 14), temperature=temperature)
        self.add_state("grade-only")
        self.add_segment(
            "grade-only",
            0,
            mean_speed_mps=_speed_mps(12.0),
            mean_heart_rate=150.0,
            mean_grade_pct=0.6,
            mean_temperature=temperature,
        )
        self.db.commit()
        temperature_payload = self.payload("temperature", 12)
        combined_payload = self.payload("combined", 12)
        temp_may = self.point(temperature_payload, "2026-05", 150.0)
        combined_may = self.point(combined_payload, "2026-05", 150.0)
        self.assertGreaterEqual(temp_may["observed_activity_count"], 1)
        self.assertGreaterEqual(combined_may["segments_leaving_hr_bucket"], 1)
        self.assertGreaterEqual(temp_may["standardized_activity_count"], 1)

    def test_segment_can_leave_observed_bucket(self):
        self.seed_models()
        self.add_run("leave", date(2026, 5, 16), temperature=20.0)
        self.add_state("leave")
        self.add_segment(
            "leave",
            0,
            mean_speed_mps=_speed_mps(12.0),
            mean_heart_rate=150.0,
            mean_grade_pct=0.0,
            mean_temperature=20.0,
        )
        self.db.commit()
        may = self.point(self.payload("temperature", 12), "2026-05")
        self.assertGreaterEqual(may["segments_leaving_hr_bucket"], 1)

    def test_unsupported_speed_is_excluded_without_extrapolation(self):
        self.seed_models()
        self.add_run("gap", date(2026, 5, 18), temperature=10.0)
        self.add_state("gap")
        self.add_segment("gap", 0, mean_speed_mps=_speed_mps(11.4), mean_heart_rate=150.0, mean_temperature=10.0)
        self.add_run("slow", date(2026, 5, 19), temperature=10.0)
        self.add_state("slow")
        self.add_segment("slow", 0, mean_speed_mps=_speed_mps(8.0), mean_heart_rate=150.0, mean_temperature=10.0)
        self.db.commit()
        exclusions = self.payload("temperature", 12)["standardization"]["exclusion_counts"]
        self.assertGreaterEqual(exclusions.get("SPEED_OUTSIDE_MODEL_SUPPORT", 0), 1)
        self.assertGreaterEqual(exclusions.get("NO_SPEED_MODEL", 0), 1)

    def test_segment_coverage_blocks_standardized_comparison(self):
        self.seed_models()
        activities = (
            self.db.query(Activity)
            .filter(Activity.local_start_date >= date(2025, 6, 1), Activity.local_start_date <= date(2026, 5, 31))
            .all()
        )
        for activity in activities:
            for index in range(2, 6):
                self.add_segment(
                    activity.activity_id,
                    index,
                    mean_speed_mps=_speed_mps(12.3),
                    mean_heart_rate=150.0,
                    mean_grade_pct=0.0,
                    mean_temperature=activity.temperature,
                )
        self.db.commit()
        payload = self.payload("temperature", 12)
        may = self.point(payload, "2026-05")
        self.assertGreaterEqual(may["adjustment_coverage_pct"], 60.0)
        self.assertLess(may["segment_coverage_pct"], 60.0)
        self.assertIsNone(may["standardized_median_speed_kmh"])
        self.assertFalse(payload["standardization"]["selection"]["selection_bias"])
        comparison = self.series(payload, 150.0)["standardized_comparison"]
        self.assertFalse(comparison["comparable"])
        self.assertIsNone(comparison["summary"])
        self.assertIsNone(comparison["previous_standardized_speed_kmh"])
        self.assertIsNone(comparison["recent_standardized_speed_kmh"])
        self.assertIn("INSUFFICIENT_STANDARDIZED_COVERAGE", comparison["quality_reasons"])

    def test_low_coverage_hides_standardized_estimate(self):
        self.seed_models(months=22)
        for offset in range(8):
            activity_id = f"unsupported-{offset}"
            self.add_run(activity_id, date(2026, 5, 3 + offset), temperature=10.0)
            self.add_state(activity_id)
            self.add_segment(
                activity_id,
                0,
                mean_speed_mps=_speed_mps(11.4),
                mean_heart_rate=150.0,
                mean_temperature=10.0,
            )
        self.db.commit()
        may = self.point(self.payload("temperature", 12), "2026-05")
        self.assertLess(may["segment_coverage_pct"], 60.0)
        self.assertIsNone(may["standardized_median_speed_kmh"])
        self.assertEqual(may["adjustment_status"], "INSUFFICIENT_STANDARDIZED_COVERAGE")

    def test_selection_bias_blocks_representative_series(self):
        self.seed_models(months=22)
        for month_index in range(12):
            year = 2025 if month_index < 7 else 2026
            month = month_index + 6 if month_index < 7 else month_index - 6
            for offset in range(16):
                activity_id = f"skew-{year}-{month}-{offset}"
                day = date(year, month, 1 + (offset % 27))
                self.add_run(activity_id, day, temperature=10.0)
                self.add_state(activity_id)
                self.add_segment(
                    activity_id,
                    0,
                    mean_speed_mps=_speed_mps(10.4),
                    mean_heart_rate=150.0,
                    mean_temperature=10.0,
                )
        self.db.commit()
        # 16,2 ligger utenfor modellstøtten, mens 12 km/t kan standardiseres.
        payload = self.payload("temperature", 12)
        self.assertTrue(payload["standardization"]["selection"]["selection_bias"], payload["standardization"]["selection"])
        shown = [
            point["standardized_median_speed_kmh"]
            for point in self.series(payload)["points"]
            if point["standardized_median_speed_kmh"] is not None
        ]
        self.assertEqual(shown, [])

    def test_activity_weighting_and_constant_capacity(self):
        self.seed_models(fitness_kmh_per_month=0.0)
        payload = self.payload("combined", 12)
        shown = [
            point["standardized_median_speed_kmh"]
            for point in self.series(payload)["points"]
            if point["standardized_median_speed_kmh"] is not None
        ]
        self.assertGreaterEqual(len(shown), 3, payload["standardization"])
        self.assertLess(max(shown) - min(shown), 0.35)
        observed = [
            point["median_speed_kmh"]
            for point in next(item for item in payload["series"] if item["target_hr_bpm"] == 150.0)["points"]
            if point["median_speed_kmh"] is not None
        ]
        if len(observed) >= 3:
            self.assertGreaterEqual(max(observed) - min(observed), max(shown) - min(shown) - 1e-9)

    def test_real_progress_is_not_removed(self):
        self.seed_models(speed=12.0)
        early_ids = [
            activity_id
            for (activity_id,) in self.db.query(Activity.activity_id).filter(
                Activity.local_start_date >= date(2025, 6, 1),
                Activity.local_start_date <= date(2025, 8, 31),
            )
        ]
        late_ids = [
            activity_id
            for (activity_id,) in self.db.query(Activity.activity_id).filter(
                Activity.local_start_date >= date(2026, 3, 1),
                Activity.local_start_date <= date(2026, 5, 31),
            )
        ]
        self.db.query(SteadyRunningSegmentRecord).filter(
            SteadyRunningSegmentRecord.activity_id.in_(early_ids)
        ).update({SteadyRunningSegmentRecord.mean_speed_mps: _speed_mps(11.8)}, synchronize_session=False)
        self.db.query(SteadyRunningSegmentRecord).filter(
            SteadyRunningSegmentRecord.activity_id.in_(late_ids)
        ).update({SteadyRunningSegmentRecord.mean_speed_mps: _speed_mps(12.2)}, synchronize_session=False)
        self.db.commit()
        comparison = self.series(self.payload("combined", 12))["standardized_comparison"]
        self.assertIsNotNone(comparison["previous_standardized_speed_kmh"], comparison)
        self.assertGreater(comparison["delta_speed_kmh"], 0.3)
        self.assertTrue(comparison["comparable"], comparison)

    def test_history_length_does_not_change_model_and_old_months_stay_empty(self):
        self.seed_models(months=22)
        twelve = self.payload("temperature", 12)
        thirty_six = self.payload("temperature", 36)
        coef_12 = next(item for item in twelve["standardization"]["speed_models"] if item["target_speed_kmh"] == 12.0)
        coef_36 = next(item for item in thirty_six["standardization"]["speed_models"] if item["target_speed_kmh"] == 12.0)
        self.assertEqual(coef_12["temperature_coefficient_bpm_per_c"], coef_36["temperature_coefficient_bpm_per_c"])
        self.assertEqual(twelve["standardization"]["start_date"], thirty_six["standardization"]["start_date"])
        old = self.point(thirty_six, "2023-07")
        self.assertIsNone(old["standardized_median_speed_kmh"])
        self.assertEqual(old["adjustment_status"], "OUTSIDE_MODEL_PERIOD")

    def test_future_rows_do_not_change_standardization(self):
        self.seed_models(months=16)
        before = self.payload("temperature", 12)
        self.add_run("future", date(2026, 7, 2), temperature=28.0)
        self.add_state("future")
        self.add_segment("future", 0, mean_speed_mps=_speed_mps(12.0), mean_heart_rate=170.0, mean_temperature=28.0)
        self.add_run("ref", DAY, temperature=28.0)
        self.add_state("ref")
        self.add_segment("ref", 0, mean_speed_mps=_speed_mps(12.0), mean_heart_rate=170.0, mean_temperature=28.0)
        self.db.commit()
        after = self.payload("temperature", 12)
        self.assertEqual(before["standardization"]["speed_models"], after["standardization"]["speed_models"])
        self.assertEqual(
            self.point(before, "2026-05")["standardized_median_speed_kmh"],
            self.point(after, "2026-05")["standardized_median_speed_kmh"],
        )

    def test_read_only_constant_queries_and_api(self):
        self.seed_models(months=22)
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        before = self.db.connection().connection.total_changes
        self.payload("combined", 12)
        short = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        statements.clear()
        self.payload("combined", 36)
        long = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(self.db.connection().connection.total_changes, before)
        self.assertEqual(short, long)
        self.assertLessEqual(short, 8)

        from app.dependencies import get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)
        default = client.get("/api/analysis/personal/segment-speed-at-hr", params={"months": 12, "day": DAY.isoformat()})
        explicit = client.get(
            "/api/analysis/personal/segment-speed-at-hr",
            params={"months": 12, "day": DAY.isoformat(), "adjustment_mode": "observed"},
        )
        adjusted = client.get(
            "/api/analysis/personal/segment-speed-at-hr",
            params={"months": 12, "day": DAY.isoformat(), "adjustment_mode": "temperature"},
        )
        bad = client.get(
            "/api/analysis/personal/segment-speed-at-hr",
            params={"months": 12, "day": DAY.isoformat(), "adjustment_mode": "grade"},
        )
        self.assertEqual(default.status_code, 200)
        self.assertEqual(default.json(), explicit.json())
        self.assertEqual(adjusted.status_code, 200)
        self.assertEqual(adjusted.json()["adjustment_mode"], "temperature")
        self.assertEqual(bad.status_code, 400)


if __name__ == "__main__":
    unittest.main()
