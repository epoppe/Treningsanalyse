"""Kombinert temperatur- og stigningsjustering av historisk puls."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.services.combined_hr_adjustment_service import (
    REFERENCE_GRADE_PCT,
    _activity_adjustments,
    _month_combined,
    _validation_pairs,
    combined_adjusted_heart_rate,
    combined_validation_decision,
    grade_effect,
    grade_segment_adjustment,
    qualify_grade_model,
    select_grade_coefficient,
    temperature_effect,
)
from app.services.segment_hr_history_service import resolve_adjustment_mode, segment_hr_history
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from app.services.temperature_hr_adjustment_service import REFERENCE_TEMPERATURE_C
from tests.sqlite_test_utils import make_memory_engine


DAY = date(2026, 6, 20)


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class CombinedHrAdjustmentTests(unittest.TestCase):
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

    def add_run(
        self,
        activity_id,
        day,
        *,
        temperature,
        low_grade,
        high_grade,
        low_hr,
        high_hr,
        high_first=False,
        weather_source="met_frost",
    ):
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
        segments = [
            (low_grade, low_hr, 600 if high_first else 200),
            (high_grade, high_hr, 200 if high_first else 600),
        ]
        for index, (grade, hr, start) in enumerate(segments):
            self.db.add(
                SteadyRunningSegmentRecord(
                    activity_id=str(activity_id),
                    segment_index=index,
                    start_timestamp="t0",
                    end_timestamp="t1",
                    start_offset_seconds=start,
                    end_offset_seconds=start + 300,
                    duration_seconds=300,
                    distance_m=1000,
                    mean_speed_mps=_speed_mps(12.0),
                    mean_heart_rate=hr,
                    mean_grade_pct=grade,
                    median_grade_pct=grade,
                    grade_variability=0.2,
                    elevation_gain_m=2.0,
                    elevation_loss_m=2.0,
                    heart_rate_coverage_pct=98,
                    speed_coverage_pct=99,
                    grade_unknown=False,
                    mean_temperature=temperature,
                    algorithm_version=ALGORITHM_VERSION,
                )
            )

    def seed_combined(
        self,
        *,
        months=18,
        temp_coefficient=0.4,
        uphill_coefficient=5.0,
        downhill_coefficient=5.0,
        fitness_per_day=0.0,
        weather_source="met_frost",
    ):
        start = date(2024, 8, 1)
        for month_index in range(months):
            month_start = date(start.year + (start.month - 1 + month_index) // 12, (start.month - 1 + month_index) % 12 + 1, 2)
            for offset in range(4):
                day = month_start + timedelta(days=offset * 4)
                temperature = 4.0 if (month_index + offset) % 2 == 0 else 16.0
                uphill = offset % 2 == 0
                fitness = fitness_per_day * (day - start).days
                temp_hr = temp_coefficient * (temperature - 10.0)
                if uphill:
                    low_grade, high_grade = 0.0, 0.6
                    low_hr = 150 + temp_hr + uphill_coefficient * low_grade - fitness
                    high_hr = 150 + temp_hr + uphill_coefficient * high_grade - fitness
                else:
                    low_grade, high_grade = -0.6, 0.0
                    low_hr = 150 + temp_hr + downhill_coefficient * low_grade - fitness
                    high_hr = 150 + temp_hr + downhill_coefficient * high_grade - fitness
                self.add_run(
                    f"run-{month_index}-{offset}",
                    day,
                    temperature=temperature,
                    low_grade=low_grade,
                    high_grade=high_grade,
                    low_hr=low_hr,
                    high_hr=high_hr,
                    high_first=offset % 2 == 0,
                    weather_source=weather_source,
                )
        self.db.commit()

    def history(self, mode="none", months=12):
        return segment_hr_history(self.db, DAY, months, adjustment_mode=mode)

    def speed(self, payload, speed=12.0):
        return next(item for item in payload["series"] if item["target_speed_kmh"] == speed)

    def test_formula_reference_and_signs(self):
        self.assertEqual(REFERENCE_TEMPERATURE_C, 10.0)
        self.assertEqual(REFERENCE_GRADE_PCT, 0.0)
        self.assertAlmostEqual(temperature_effect(0.4, 10), 0.0)
        self.assertAlmostEqual(grade_effect(5.0, 0.0), 0.0)
        self.assertAlmostEqual(combined_adjusted_heart_rate(154, 0.4, 20, 5.0, 0.6), 147.0)
        self.assertAlmostEqual(combined_adjusted_heart_rate(147, 0.4, 0, 5.0, -0.6), 154.0)
        self.assertAlmostEqual(combined_adjusted_heart_rate(150, -0.4, 20, -2.0, 1.0), 156.0)
        self.assertAlmostEqual(grade_effect(5.0, 0.6), 3.0)

    def test_parameter_conflicts_and_legacy_flag(self):
        self.assertEqual(resolve_adjustment_mode(None, None), "none")
        self.assertEqual(resolve_adjustment_mode(None, True), "temperature")
        self.assertEqual(resolve_adjustment_mode("combined", None), "combined")
        with self.assertRaises(ValueError):
            resolve_adjustment_mode("combined", True)
        with self.assertRaises(ValueError):
            resolve_adjustment_mode("temperature", False)

    def test_disabled_history_is_unchanged_and_legacy_temperature_still_works(self):
        self.seed_combined(months=16)
        plain = segment_hr_history(self.db, DAY, 12, False)
        explicit = self.history("none")
        self.assertEqual(plain["series"][3]["points"][0]["median_hr"], explicit["series"][3]["points"][0]["median_hr"])
        self.assertNotIn("combined_adjusted_median_hr", plain["series"][3]["points"][0])
        legacy = segment_hr_history(self.db, DAY, 24, True)
        modern = self.history("temperature", 24)
        self.assertEqual(
            self.speed(legacy)["temperature_adjustment"]["status"],
            self.speed(modern)["temperature_adjustment"]["status"],
        )

    def test_combined_adjustment_recovers_known_effects(self):
        self.seed_combined(months=18, fitness_per_day=0.01)
        payload = self.history("combined", 12)
        series = self.speed(payload)
        validation = series["combined_adjustment"]["combined_validation"]
        self.assertEqual(series["combined_adjustment"]["status"], "ADJUSTED", validation)
        shown = [point for point in series["points"] if point.get("combined_adjusted_median_hr") is not None]
        self.assertGreaterEqual(len(shown), 3)
        point = shown[-1]
        self.assertIsNotNone(point["matched_observed_median_hr"])
        self.assertLess(point["combined_adjusted_median_hr"], point["matched_observed_median_hr"] + 8)
        self.assertEqual(validation["validation_status"], "COMBINED_VALIDATION_PASSED")
        self.assertGreaterEqual(validation["validation_pair_count"], 10)
        early = shown[0]["combined_adjusted_median_hr"]
        late = shown[-1]["combined_adjusted_median_hr"]
        self.assertLess(late, early)

    def test_segment_level_grade_adjustment_and_overcorrection(self):
        speed_model = {
            "combined": {
                "coefficient_bpm_per_grade_pct": 5.0,
                "observed_grade_min": -1.0,
                "observed_grade_max": 1.0,
                "max_pair_grade_delta_pct": 1.0,
            },
            "uphill": {"coefficient_bpm_per_grade_pct": None},
            "downhill": {"coefficient_bpm_per_grade_pct": None},
        }
        gates = {
            "combined": {"qualified": True},
            "uphill": {"qualified": False},
            "downhill": {"qualified": False},
        }
        flat = grade_segment_adjustment({"grade_pct": 0.0, "heart_rate": 150}, speed_model, gates)
        steep = grade_segment_adjustment({"grade_pct": 0.8, "heart_rate": 154}, speed_model, gates)
        self.assertAlmostEqual(flat["adjusted_hr"], 150)
        self.assertAlmostEqual(steep["adjusted_hr"], 150)
        too_large = grade_segment_adjustment(
            {"grade_pct": 0.8, "heart_rate": 160},
            {**speed_model, "combined": {**speed_model["combined"], "coefficient_bpm_per_grade_pct": 10.0}},
            gates,
        )
        self.assertEqual(too_large["reason"], "GRADE_CORRECTION_OUT_OF_RANGE")
        outside = grade_segment_adjustment({"grade_pct": 1.4, "heart_rate": 160}, speed_model, gates)
        self.assertEqual(outside["reason"], "GRADE_OUTSIDE_MODEL_RANGE")

    def test_asymmetric_coefficients_and_missing_models(self):
        summary = {
            "matched_pair_count": 12,
            "quality": "MODERATE",
            "bootstrap_lower": 1.0,
            "bootstrap_upper": 8.0,
            "association_status": "POSITIVE_ASSOCIATION",
            "quality_reasons": [],
            "observed_grade_min": -0.6,
            "observed_grade_max": 0.6,
        }
        qualified = qualify_grade_model(summary, {"validation_status": "VALIDATION_PASSED"})
        self.assertTrue(qualified["qualified"])
        weak = qualify_grade_model({**summary, "quality": "LOW"}, {"validation_status": "VALIDATION_PASSED"})
        self.assertFalse(weak["qualified"])

        self.seed_combined(months=4, weather_source=None)
        missing = self.speed(self.history("combined", 12))["combined_adjustment"]
        self.assertFalse(missing["qualified"])
        self.assertIn(missing["status"], {"TEMPERATURE_MODEL_UNAVAILABLE", "GRADE_MODEL_UNAVAILABLE", "COMBINED_VALIDATION_INSUFFICIENT_DATA"})

    def test_no_future_leakage_read_only_and_api(self):
        self.seed_combined(months=16)
        before = self.history("combined", 12)
        self.add_run(
            "future",
            DAY,
            temperature=25,
            low_grade=0.0,
            high_grade=0.6,
            low_hr=180,
            high_hr=190,
        )
        self.db.commit()
        after = self.history("combined", 12)
        self.assertEqual(
            self.speed(before)["points"][-1]["median_hr"],
            self.speed(after)["points"][-1]["median_hr"],
        )

        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        raw = self.db.connection().connection
        changes = raw.total_changes
        self.history("combined", 12)
        self.assertEqual(raw.total_changes, changes)
        writes = [item for item in statements if item.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))]
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(writes, [])

        from app.dependencies import get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)
        ok = client.get("/api/analysis/personal/segment-hr-history", params={"adjustment_mode": "combined", "day": DAY.isoformat()})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["adjustment_mode"], "combined")
        conflict = client.get(
            "/api/analysis/personal/segment-hr-history",
            params={"adjustment_mode": "combined", "temperature_adjustment": "true"},
        )
        self.assertEqual(conflict.status_code, 400)
        legacy = client.get("/api/analysis/personal/segment-hr-history", params={"temperature_adjustment": "true", "day": DAY.isoformat()})
        self.assertEqual(legacy.status_code, 200)
        self.assertTrue(legacy.json()["temperature_adjustment"]["enabled"])

    def test_asymmetric_uphill_and_downhill_coefficients(self):
        speed_model = {
            "combined": {
                "coefficient_bpm_per_grade_pct": 5.0,
                "observed_grade_min": -1.0,
                "observed_grade_max": 1.0,
                "max_pair_grade_delta_pct": 1.0,
            },
            "uphill": {
                "coefficient_bpm_per_grade_pct": 6.0,
                "observed_grade_min": 0.0,
                "observed_grade_max": 1.0,
                "max_pair_grade_delta_pct": 1.0,
            },
            "downhill": {
                "coefficient_bpm_per_grade_pct": 2.0,
                "observed_grade_min": -1.0,
                "observed_grade_max": 0.0,
                "max_pair_grade_delta_pct": 1.0,
            },
        }
        gates = {
            "combined": {"qualified": True},
            "uphill": {"qualified": True},
            "downhill": {"qualified": True},
        }
        uphill = select_grade_coefficient(speed_model, gates, 0.6)
        downhill = select_grade_coefficient(speed_model, gates, -0.6)
        self.assertEqual(uphill["submodel"], "uphill")
        self.assertEqual(downhill["submodel"], "downhill")
        self.assertAlmostEqual(grade_segment_adjustment({"grade_pct": 0.6, "heart_rate": 153.6}, speed_model, gates)["adjusted_hr"], 150.0)
        self.assertAlmostEqual(grade_segment_adjustment({"grade_pct": -0.6, "heart_rate": 148.8}, speed_model, gates)["adjusted_hr"], 150.0)
        unsupported = select_grade_coefficient(
            speed_model,
            {"combined": {"qualified": True}, "uphill": {"qualified": False}, "downhill": {"qualified": False}},
            0.6,
        )
        self.assertEqual(unsupported["reason"], "GRADE_DIRECTION_UNSUPPORTED")

    def test_temperature_outside_range_and_opposite_contributions(self):
        observation = {
            "hr": 154.0,
            "temperature": 30.0,
            "temperature_source": "EXTERNAL_WEATHER",
            "temperature_flags": [],
            "grade": 0.6,
            "segment_rows": [{"grade_pct": 0.6, "heart_rate": 154.0}],
        }
        temp_summary = {
            "coefficient_bpm_per_c": 0.4,
            "temperature_source": "EXTERNAL_WEATHER",
            "observed_temperature_min": 4.0,
            "observed_temperature_max": 18.0,
            "max_pair_temperature_delta": 12.0,
        }
        speed_model = {
            "combined": {
                "coefficient_bpm_per_grade_pct": 5.0,
                "observed_grade_min": -1.0,
                "observed_grade_max": 1.0,
                "max_pair_grade_delta_pct": 1.0,
            },
            "uphill": {"coefficient_bpm_per_grade_pct": None},
            "downhill": {"coefficient_bpm_per_grade_pct": None},
        }
        gates = {"combined": {"qualified": True}, "uphill": {"qualified": False}, "downhill": {"qualified": False}}
        outside = _activity_adjustments(observation, temp_summary, {"qualified": True}, speed_model, gates)
        self.assertEqual(outside["reason"], "TEMPERATURE_OUTSIDE_MODEL_RANGE")

        opposite = _activity_adjustments(
            {
                **observation,
                "temperature": 16.0,
                "hr": 150.0,
                "segment_rows": [
                    {"grade_pct": 0.8, "heart_rate": 158.0},
                    {"grade_pct": -0.8, "heart_rate": 142.0},
                ],
            },
            {**temp_summary, "observed_temperature_min": 4.0, "observed_temperature_max": 20.0},
            {"qualified": True},
            {
                **speed_model,
                "combined": {**speed_model["combined"], "coefficient_bpm_per_grade_pct": 10.0},
            },
            gates,
        )
        self.assertEqual(opposite["reason"], "GRADE_CORRECTION_OUT_OF_RANGE")

        combined_limit = _activity_adjustments(
            {
                **observation,
                "temperature": 20.0,
                "hr": 160.0,
                "segment_rows": [{"grade_pct": 0.8, "heart_rate": 160.0}],
            },
            {
                **temp_summary,
                "coefficient_bpm_per_c": 0.7,
                "observed_temperature_max": 20.0,
                "max_pair_temperature_delta": 12.0,
            },
            {"qualified": True},
            {
                **speed_model,
                "combined": {**speed_model["combined"], "coefficient_bpm_per_grade_pct": 6.0},
            },
            gates,
        )
        self.assertEqual(combined_limit["reason"], "COMBINED_CORRECTION_OUT_OF_RANGE")

    def test_combined_validation_decisions_and_matching_ignores_heart_rate(self):
        self.assertEqual(
            combined_validation_decision(12, 8.0, 5.0, 6.0, 4.0, 10.0, 1.0),
            "COMBINED_VALIDATION_PASSED",
        )
        self.assertEqual(
            combined_validation_decision(12, 8.0, 4.2, 6.0, 4.0, 10.0, 1.0),
            "SINGLE_MODEL_PREFERRED",
        )
        self.assertEqual(
            combined_validation_decision(12, 4.0, 5.0, 6.0, 4.2, 10.0, 1.0),
            "COMBINED_VALIDATION_NO_IMPROVEMENT",
        )
        self.assertEqual(
            combined_validation_decision(6, 8.0, 5.0, 6.0, 3.0, 10.0, 1.0),
            "COMBINED_VALIDATION_INSUFFICIENT_DATA",
        )
        rows = [
            {
                "activity_id": "a",
                "local_day": date(2026, 1, 2),
                "speed_kmh": 12.0,
                "hr": 180.0,
                "temperature": 4.0,
                "grade": -0.4,
            },
            {
                "activity_id": "b",
                "local_day": date(2026, 1, 8),
                "speed_kmh": 12.02,
                "hr": 140.0,
                "temperature": 16.0,
                "grade": 0.5,
            },
        ]
        pairs = _validation_pairs(rows)
        self.assertEqual(len(pairs), 1)
        self.assertEqual({pairs[0][0]["activity_id"], pairs[0][1]["activity_id"]}, {"a", "b"})

    def test_month_coverage_and_identical_segment_basis(self):
        observations = [
            {
                "activity_id": f"run-{index}",
                "target_speed_kmh": 12.0,
                "hr": 150.0 + index,
                "segment_rows": [{}, {}],
            }
            for index in range(4)
        ]
        adjustments = {
            (f"run-{index}", 12.0): {
                "observed_hr": 150.0 + index,
                "temperature_adjusted_hr": 148.0 + index,
                "grade_adjusted_hr": 149.0 + index,
                "combined_adjusted_hr": 147.0 + index,
                "temperature_effect_bpm": 2.0,
                "grade_effect_bpm": 1.0,
                "combined_effect_bpm": 3.0,
                "segment_count": 2,
            }
            for index in range(2)
        }
        month = _month_combined(observations, adjustments, {"qualified": True, "status": "ADJUSTED", "reasons": [], "quality": "MODERATE"})
        self.assertIsNone(month["combined_adjusted_median_hr"])
        self.assertEqual(month["adjustment_status"], "INSUFFICIENT_COMBINED_COVERAGE")
        self.assertEqual(month["adjusted_activity_count"], 2)
        self.assertEqual(month["eligible_segment_count"], 8)
        self.assertEqual(month["adjusted_segment_count"], 4)

        self.seed_combined(months=18)
        series = self.speed(self.history("combined", 12))
        shown = [point for point in series["points"] if point.get("combined_adjusted_median_hr") is not None]
        self.assertGreaterEqual(len(shown), 1)
        for point in shown:
            self.assertIsNotNone(point["matched_observed_median_hr"])
            self.assertGreaterEqual(point["adjusted_activity_count"], 3)
            self.assertGreaterEqual(point["adjustment_coverage_pct"], 60)
            self.assertEqual(point["observed_median_hr"], point["median_hr"])
            self.assertGreaterEqual(point["adjusted_segment_count"], point["adjusted_activity_count"])

    def test_grade_model_window_does_not_follow_history_length(self):
        self.seed_combined(months=18, uphill_coefficient=5.0, downhill_coefficient=5.0)
        start = date(2023, 8, 1)
        for month_index in range(8):
            month_start = date(
                start.year + (start.month - 1 + month_index) // 12,
                (start.month - 1 + month_index) % 12 + 1,
                2,
            )
            for offset in range(4):
                day = month_start + timedelta(days=offset * 4)
                temperature = 4.0 if (month_index + offset) % 2 == 0 else 16.0
                uphill = offset % 2 == 0
                temp_hr = 0.4 * (temperature - 10.0)
                if uphill:
                    low_grade, high_grade = 0.0, 0.6
                    coefficient = 2.0
                else:
                    low_grade, high_grade = -0.6, 0.0
                    coefficient = 2.0
                self.add_run(
                    f"old-{month_index}-{offset}",
                    day,
                    temperature=temperature,
                    low_grade=low_grade,
                    high_grade=high_grade,
                    low_hr=150 + temp_hr + coefficient * low_grade,
                    high_hr=150 + temp_hr + coefficient * high_grade,
                    high_first=offset % 2 == 0,
                )
        self.db.commit()

        twelve = self.speed(self.history("combined", 12))["combined_adjustment"]
        thirty_six = self.speed(self.history("combined", 36))["combined_adjustment"]
        self.assertEqual(twelve["grade_model_pair_count"], thirty_six["grade_model_pair_count"])
        self.assertAlmostEqual(
            twelve["grade_coefficient_bpm_per_grade_pct"],
            thirty_six["grade_coefficient_bpm_per_grade_pct"],
        )
        self.assertAlmostEqual(twelve["grade_coefficient_bpm_per_grade_pct"], 5.0, places=1)
        self.assertEqual(
            self.history("combined", 12)["combined_adjustment"]["start_date"],
            self.history("combined", 36)["combined_adjustment"]["start_date"],
        )

    def test_temperature_grade_correlation_still_uses_same_observations(self):
        self.seed_combined(months=18)
        payload = self.history("combined", 12)
        series = self.speed(payload)
        validation = series["combined_adjustment"]["combined_validation"]
        self.assertGreaterEqual(validation["validation_pair_count"], 0)
        if validation["cutoff_day"]:
            self.assertLess(validation["train_activity_count"] + validation["validation_activity_count"], 18 * 4 + 1)
        plain = self.speed(self.history("none", 12))
        for left, right in zip(series["points"], plain["points"]):
            self.assertEqual(left["median_hr"], right["median_hr"])


if __name__ == "__main__":
    unittest.main()
