"""Valgfri temperaturjustering av månedlig puls historikk."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.services.segment_hr_history_service import segment_hr_history
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from app.services.temperature_hr_adjustment_service import (
    REFERENCE_TEMPERATURE_C,
    adjusted_heart_rate,
    observation_adjustment,
    qualify_model,
    validate_temperature_model,
)
from tests.sqlite_test_utils import make_memory_engine


DAY = date(2026, 6, 20)


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class TemperatureAdjustedHistoryTests(unittest.TestCase):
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

    def add_activity(self, activity_id, day, *, hr, temperature, weather_source="met_frost", speed=12.0):
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=str(activity_id),
                start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_start_date=day,
                activity_type=self.running,
                duration=3000,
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
                algorithm_version=ALGORITHM_VERSION,
            )
        )

    def seed_temperature_effect(self, *, coefficient=0.5, months=16, base_hr=150.0, fitness_per_day=0.0, weather_source="met_frost"):
        start = date(2024, 8, 1)
        temps = (4.0, 16.0, 6.0, 18.0)
        for month_index in range(months):
            month_start = date(start.year + (start.month - 1 + month_index) // 12, (start.month - 1 + month_index) % 12 + 1, 2)
            for offset, temperature in enumerate(temps):
                day = month_start + timedelta(days=offset * 4)
                hr = base_hr + coefficient * (temperature - 4.0) - fitness_per_day * (day - start).days
                self.add_activity(f"run-{month_index}-{offset}", day, hr=hr, temperature=temperature, weather_source=weather_source)
        self.db.commit()

    def history(self, adjusted=True, months=24):
        return segment_hr_history(self.db, DAY, months, temperature_adjustment=adjusted)

    def speed(self, payload, speed=12.0):
        return next(item for item in payload["series"] if item["target_speed_kmh"] == speed)

    def point(self, payload, month, speed=12.0):
        return next(item for item in self.speed(payload, speed)["points"] if item["month"] == month)

    def test_formula_keeps_sign_and_reference(self):
        self.assertAlmostEqual(adjusted_heart_rate(150, 0.4, 20), 146)
        self.assertAlmostEqual(adjusted_heart_rate(150, 0.4, 0), 154)
        self.assertAlmostEqual(adjusted_heart_rate(150, 0.4, 10), 150)
        self.assertAlmostEqual(adjusted_heart_rate(150, -0.4, 20), 154)
        self.assertAlmostEqual(adjusted_heart_rate(150, 0.4, -5), 156)
        self.assertEqual(REFERENCE_TEMPERATURE_C, 10.0)

    def test_positive_and_negative_coefficients_adjust_activity_medians(self):
        self.seed_temperature_effect(coefficient=0.5)
        payload = self.history()
        series = self.speed(payload)
        self.assertTrue(series["temperature_adjustment"]["qualified"], series["temperature_adjustment"])
        self.assertAlmostEqual(series["temperature_adjustment"]["coefficient_bpm_per_c"], 0.5, places=6)
        point = self.point(payload, "2025-01")
        self.assertEqual(point["adjustment_status"], "ADJUSTED")
        self.assertIsNotNone(point["adjusted_median_hr"])
        self.assertAlmostEqual(point["matched_observed_median_hr"], point["observed_median_hr"])
        self.assertLess(point["adjusted_median_hr"], point["matched_observed_median_hr"])
        plain = self.history(adjusted=False)
        self.assertNotIn("temperature_adjustment", plain)
        self.assertEqual(self.point(plain, "2025-01")["median_hr"], point["median_hr"])

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_temperature_effect(coefficient=-0.4)
        negative = self.speed(self.history())
        self.assertTrue(negative["temperature_adjustment"]["qualified"], negative["temperature_adjustment"])
        self.assertLess(negative["temperature_adjustment"]["coefficient_bpm_per_c"], 0)
        adjusted = self.point(self.history(), "2025-01")
        self.assertGreater(adjusted["adjusted_median_hr"], adjusted["matched_observed_median_hr"])

    def test_reference_zero_and_below_freezing_are_adjusted(self):
        self.seed_temperature_effect(coefficient=0.5)
        self.add_activity("ref", date(2025, 2, 3), hr=150, temperature=10)
        self.add_activity("zero", date(2025, 2, 7), hr=150, temperature=0)
        self.add_activity("frost", date(2025, 2, 11), hr=150, temperature=-4)
        self.db.commit()
        payload = self.history()
        point = self.point(payload, "2025-02")
        self.assertEqual(point["adjustment_status"], "ADJUSTED")
        self.assertGreaterEqual(point["adjustment_applied_activity_count"], 3)

    def test_qualification_rejects_unstable_interval_and_source_mismatch(self):
        base = {
            "temperature_source": "EXTERNAL_WEATHER",
            "matched_pair_count": 12,
            "quality": "MODERATE",
            "bootstrap_lower": 0.2,
            "bootstrap_upper": 0.8,
            "association_status": "POSITIVE_ASSOCIATION",
            "quality_reasons": [],
            "observed_temperature_min": 4.0,
            "observed_temperature_max": 18.0,
            "max_pair_temperature_delta": 14.0,
            "coefficient_bpm_per_c": 0.5,
        }
        self.assertTrue(qualify_model(base)["qualified"])
        unstable = qualify_model({**base, "quality_reasons": ["SENSITIVITY_UNSTABLE"]})
        self.assertFalse(unstable["qualified"])
        self.assertIn("SENSITIVITY_UNSTABLE", unstable["reasons"])
        zero = qualify_model({**base, "bootstrap_lower": -0.1, "bootstrap_upper": 0.4, "association_status": "UNCERTAIN_RELATIONSHIP"})
        self.assertIn("BOOTSTRAP_INCLUDES_ZERO", zero["reasons"])
        mismatch = observation_adjustment(
            {"temperature": 16.0, "temperature_source": "FIT_RECORDED", "temperature_flags": [], "hr": 156},
            base,
        )
        self.assertEqual(mismatch["reason"], "SOURCE_NOT_EXTERNAL_WEATHER")
        source_mismatch = observation_adjustment(
            {"temperature": 16.0, "temperature_source": "EXTERNAL_WEATHER", "temperature_flags": [], "hr": 156},
            {**base, "temperature_source": "FIT_RECORDED"},
        )
        self.assertEqual(source_mismatch["reason"], "SOURCE_MISMATCH")
        outside = observation_adjustment(
            {"temperature": 22.0, "temperature_source": "EXTERNAL_WEATHER", "temperature_flags": [], "hr": 156},
            base,
        )
        self.assertEqual(outside["reason"], "TEMPERATURE_OUTSIDE_MODEL_RANGE")
        unsupported = observation_adjustment(
            {"temperature": 18.0, "temperature_source": "EXTERNAL_WEATHER", "temperature_flags": [], "hr": 156},
            {**base, "max_pair_temperature_delta": 5.0},
        )
        self.assertEqual(unsupported["reason"], "TEMPERATURE_DELTA_UNSUPPORTED")
        reference = qualify_model({**base, "observed_temperature_min": 12.0, "observed_temperature_max": 22.0})
        self.assertEqual(reference["status"], "REFERENCE_OUTSIDE_MODEL_RANGE")
        empty = qualify_model({**base, "temperature_source": None, "matched_pair_count": 0, "quality": "INSUFFICIENT_DATA"})
        self.assertEqual(empty["status"], "INSUFFICIENT_PAIRS")
        large = observation_adjustment(
            {"temperature": 16.0, "temperature_source": "EXTERNAL_WEATHER", "temperature_flags": ["LARGE_SOURCE_DIFFERENCE"], "hr": 156},
            base,
        )
        self.assertEqual(large["reason"], "LARGE_SOURCE_DIFFERENCE")

    def test_uncertain_fit_and_short_models_do_not_adjust(self):
        self.seed_temperature_effect(coefficient=0.0)
        flat = self.speed(self.history())
        self.assertFalse(flat["temperature_adjustment"]["qualified"])
        self.assertIsNone(self.point(self.history(), "2025-01")["adjusted_median_hr"])

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_temperature_effect(coefficient=0.5, months=2)
        few = self.speed(self.history())
        self.assertFalse(few["temperature_adjustment"]["qualified"])
        self.assertIn(few["temperature_adjustment"]["status"], {"INSUFFICIENT_PAIRS", "MODEL_QUALITY", "VALIDATION_INSUFFICIENT_DATA"})

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_temperature_effect(coefficient=0.5, weather_source=None)
        fit = self.speed(self.history())
        self.assertFalse(fit["temperature_adjustment"]["qualified"])
        self.assertEqual(fit["temperature_adjustment"]["status"], "UNDOCUMENTED_TEMPERATURE_SOURCE")
        self.assertIn("dokumentert kilde", fit["temperature_adjustment"]["message"])

    def test_out_of_range_correction_and_month_coverage(self):
        self.seed_temperature_effect(coefficient=1.0)
        self.add_activity("hot", date(2025, 3, 20), hr=170, temperature=30)
        self.db.commit()
        hot_month = self.point(self.history(), "2025-03")
        self.assertGreaterEqual(hot_month["adjustment_exclusion_counts"].get("TEMPERATURE_OUTSIDE_MODEL_RANGE", 0), 1)

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_temperature_effect(coefficient=2.0)
        corrected = self.point(self.history(), "2025-01")
        self.assertGreaterEqual(corrected["adjustment_exclusion_counts"].get("CORRECTION_OUT_OF_RANGE", 0), 1)
        self.assertIsNone(corrected["adjusted_median_hr"])

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_temperature_effect(coefficient=0.5)
        self.add_activity("extra-a", date(2025, 4, 20), hr=150, temperature=None, weather_source=None)
        self.add_activity("extra-b", date(2025, 4, 22), hr=151, temperature=None, weather_source=None)
        self.add_activity("extra-c", date(2025, 4, 24), hr=152, temperature=None, weather_source=None)
        self.db.commit()
        sparse = self.point(self.history(), "2025-04")
        self.assertEqual(sparse["adjustment_status"], "INSUFFICIENT_MONTH_COVERAGE")
        self.assertIsNone(sparse["adjusted_median_hr"])
        self.assertIsNotNone(sparse["median_hr"])

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_temperature_effect(coefficient=0.5)
        self.add_activity("odd", date(2025, 1, 20), hr=180, temperature=None, weather_source=None)
        self.db.commit()
        mixed = self.point(self.history(), "2025-01")
        self.assertEqual(mixed["adjustment_status"], "ADJUSTED")
        self.assertEqual(mixed["adjustment_applied_activity_count"], 4)
        self.assertNotEqual(mixed["matched_observed_median_hr"], mixed["observed_median_hr"])
        self.assertEqual(mixed["observed_median_hr"], mixed["median_hr"])

    def test_validation_is_chronological_and_fitness_trend_remains(self):
        rows = []
        start = date(2024, 8, 2)
        for index in range(40):
            day = start + timedelta(days=index * 10)
            temperature = 4.0 if index % 2 == 0 else 16.0
            rows.append(
                {
                    "activity_id": f"v{index}",
                    "local_day": day,
                    "temperature": temperature,
                    "hr": 150 + 0.5 * (temperature - 4),
                    "speed_kmh": 12.0,
                    "grade": 0.2,
                    "duration": 300,
                }
            )
        validation = validate_temperature_model(rows)
        self.assertEqual(validation["status"], "VALIDATION_PASSED")
        self.assertLess(validation["median_abs_hr_delta_after"], validation["median_abs_hr_delta_before"])
        cutoff = date.fromisoformat(validation["cutoff_day"])
        train_ids = {row["activity_id"] for row in rows if row["local_day"] < cutoff}
        test_ids = {row["activity_id"] for row in rows if row["local_day"] >= cutoff}
        self.assertEqual(validation["train_activity_count"], len(train_ids))
        self.assertEqual(validation["test_activity_count"], len(test_ids))
        self.assertFalse(train_ids & test_ids)
        self.assertTrue(all(row["local_day"] < cutoff for row in rows if row["activity_id"] in train_ids))

        same_day = []
        start_same = date(2024, 8, 2)
        for index in range(40):
            day = start_same + timedelta(days=index * 10)
            same_day.append(
                {
                    "activity_id": f"same-{index}",
                    "local_day": day,
                    "temperature": 4.0 if index % 2 == 0 else 16.0,
                    "hr": 150 + 0.5 * ((4.0 if index % 2 == 0 else 16.0) - 4),
                    "speed_kmh": 12.0,
                    "grade": 0.2,
                    "duration": 300,
                }
            )
        split_day = same_day[28]["local_day"]
        same_day.append(
            {
                "activity_id": "same-extra",
                "local_day": split_day,
                "temperature": 5.0,
                "hr": 150.5,
                "speed_kmh": 12.0,
                "grade": 0.2,
                "duration": 300,
            }
        )
        split_validation = validate_temperature_model(same_day)
        self.assertEqual(split_validation["cutoff_day"], split_day.isoformat())
        self.assertTrue(all(row["local_day"] < split_day for row in same_day if row["local_day"] < date.fromisoformat(split_validation["cutoff_day"])))
        self.assertEqual(
            split_validation["train_activity_count"],
            sum(1 for row in same_day if row["local_day"] < split_day),
        )

        flat_rows = []
        for index in range(40):
            day = start + timedelta(days=index * 10)
            temperature = 4.0 if index % 2 == 0 else 16.0
            flat_rows.append(
                {
                    "activity_id": f"flat-{index}",
                    "local_day": day,
                    "temperature": temperature,
                    "hr": 150.0,
                    "speed_kmh": 12.0,
                    "grade": 0.2,
                    "duration": 300,
                }
            )
        flat_validation = validate_temperature_model(flat_rows)
        self.assertEqual(flat_validation["status"], "VALIDATION_NO_IMPROVEMENT")

        self.seed_temperature_effect(coefficient=0.5, fitness_per_day=0.02)
        payload = self.history()
        early = self.point(payload, "2024-09")
        late = self.point(payload, "2025-10")
        self.assertEqual(early["adjustment_status"], "ADJUSTED")
        self.assertEqual(late["adjustment_status"], "ADJUSTED")
        self.assertLess(late["adjusted_median_hr"], early["adjusted_median_hr"])
        self.assertLess(late["median_hr"], early["median_hr"])

    def test_season_without_temperature_effect_is_not_adjusted(self):
        start = date(2024, 8, 1)
        for index in range(16):
            month_start = date(start.year + (start.month - 1 + index) // 12, (start.month - 1 + index) % 12 + 1, 2)
            warm = 4.0 + index
            for offset in range(4):
                day = month_start + timedelta(days=offset * 4)
                self.add_activity(f"season-{index}-{offset}", day, hr=150 - 0.03 * (day - start).days, temperature=warm)
        self.db.commit()
        series = self.speed(self.history())
        self.assertFalse(series["temperature_adjustment"]["qualified"])
        self.assertIsNone(self.point(self.history(), "2025-01")["adjusted_median_hr"])

    def test_api_default_readonly_and_constant_queries(self):
        self.seed_temperature_effect(coefficient=0.5, months=4)
        plain = segment_hr_history(self.db, DAY, 24, temperature_adjustment=False)
        self.assertNotIn("adjusted_median_hr", self.point(plain, "2024-09"))

        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        before = self.db.query(Activity).count()
        statements.clear()
        segment_hr_history(self.db, DAY, 24, temperature_adjustment=True)
        first = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        statements.clear()
        segment_hr_history(self.db, DAY, 36, temperature_adjustment=True)
        second = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        writes = [statement for statement in statements if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))]
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(self.db.query(Activity).count(), before)
        self.assertEqual(writes, [])
        self.assertEqual(first, second)
        self.assertLessEqual(first, 8)

        from app.dependencies import get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)
        default = client.get("/api/analysis/personal/segment-hr-history", params={"day": DAY.isoformat(), "months": 12})
        self.assertEqual(default.status_code, 200)
        self.assertNotIn("temperature_adjustment", default.json())
        enabled = client.get(
            "/api/analysis/personal/segment-hr-history",
            params={"day": DAY.isoformat(), "months": 12, "temperature_adjustment": True},
        )
        self.assertEqual(enabled.status_code, 200)
        self.assertTrue(enabled.json()["temperature_adjustment"]["enabled"])
        self.assertTrue(enabled.json()["temperature_adjustment"]["retrospective"])

    def test_service_does_not_read_fit_or_garmin(self):
        import app.services.temperature_hr_adjustment_service as service

        source = open(service.__file__, encoding="utf-8").read()
        imports = [line for line in source.splitlines() if line.startswith("import ") or line.startswith("from ")]
        joined = "\n".join(imports).lower()
        self.assertNotIn("garmin", joined)
        self.assertNotIn("fitparse", joined)


if __name__ == "__main__":
    unittest.main()
