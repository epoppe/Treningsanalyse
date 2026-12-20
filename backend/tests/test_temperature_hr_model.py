"""Diagnostisk temperatur-pulsmodell fra lagrede løpssegmenter."""

from __future__ import annotations

import random
import unittest
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from app.services.temperature_hr_model_service import match_activity_pairs, model_bounds, temperature_hr_model
from tests.sqlite_test_utils import make_memory_engine


DAY = date(2026, 6, 20)


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class TemperatureHrModelTests(unittest.TestCase):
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

    def add_activity(
        self,
        activity_id,
        day,
        *,
        hr,
        temperature,
        speed=12.0,
        grade=0.2,
        weather_source="met_frost",
        activity_temperature=None,
        duration=300,
    ):
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=str(activity_id),
                start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_start_date=day,
                activity_type=self.running,
                duration=3000,
                distance=10000,
                temperature=activity_temperature if activity_temperature is not None else temperature,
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
        fit_temperature = temperature if weather_source is None else temperature
        self.db.add(
            SteadyRunningSegmentRecord(
                activity_id=str(activity_id),
                segment_index=0,
                start_timestamp="t0",
                end_timestamp="t1",
                start_offset_seconds=0,
                end_offset_seconds=duration,
                duration_seconds=duration,
                mean_speed_mps=_speed_mps(speed),
                mean_heart_rate=hr,
                mean_grade_pct=grade,
                heart_rate_coverage_pct=98,
                speed_coverage_pct=99,
                grade_unknown=False,
                mean_temperature=fit_temperature,
                algorithm_version=ALGORITHM_VERSION,
            )
        )

    def seed_pairs(self, count, *, coefficient=0.5, hr_fn=None, start=date(2024, 7, 1), warm_later=None, prefix="", **kwargs):
        for index in range(count):
            anchor = start + timedelta(days=index * 50)
            later = index % 2 == 0 if warm_later is None else warm_later
            cold_day = anchor if later else anchor + timedelta(days=7)
            warm_day = anchor + timedelta(days=7) if later else anchor
            cold_temp = 4.0
            warm_temp = 14.0
            cold_hr = 150.0 if hr_fn is None else hr_fn(index, cold_temp, cold_day)
            warm_hr = cold_hr + coefficient * (warm_temp - cold_temp) if hr_fn is None else hr_fn(index, warm_temp, warm_day)
            self.add_activity(f"{prefix}cold-{index}", cold_day, hr=cold_hr, temperature=cold_temp, **kwargs)
            self.add_activity(f"{prefix}warm-{index}", warm_day, hr=warm_hr, temperature=warm_temp, **kwargs)
        self.db.commit()

    def speed_row(self, payload, speed=12.0):
        return next(row for row in payload["speeds"] if row["target_speed_kmh"] == speed)

    def test_recovers_known_positive_coefficient(self):
        self.seed_pairs(12, coefficient=0.5)
        row = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertEqual(row["matched_pair_count"], 12)
        self.assertAlmostEqual(row["coefficient_bpm_per_c"], 0.5, places=9)
        self.assertEqual(row["temperature_source"], "EXTERNAL_WEATHER")
        self.assertEqual(row["association_status"], "POSITIVE_ASSOCIATION")
        self.assertIsNotNone(row["bootstrap_lower"])
        self.assertGreater(row["bootstrap_lower"], 0)
        self.assertAlmostEqual(row["expected_hr_delta_5c"], 2.5, places=9)
        self.assertAlmostEqual(row["expected_hr_delta_10c"], 5.0, places=9)
        self.assertTrue(row["sensitivity_analysis"]["sufficient"])
        self.assertAlmostEqual(row["sensitivity_analysis"]["coefficient_bpm_per_c"], 0.5, places=9)
        self.assertEqual(len(temperature_hr_model(self.db, DAY, 24)["speeds"]), 8)

    def test_no_relationship_and_negative_coefficient(self):
        self.seed_pairs(12, coefficient=0.0)
        flat = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertAlmostEqual(flat["coefficient_bpm_per_c"], 0.0, places=9)
        self.assertEqual(flat["association_status"], "UNCERTAIN_RELATIONSHIP")
        self.assertIsNone(flat["expected_hr_delta_5c"])

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_pairs(12, coefficient=-0.4)
        negative = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertAlmostEqual(negative["coefficient_bpm_per_c"], -0.4, places=9)
        self.assertEqual(negative["association_status"], "NEGATIVE_ASSOCIATION")

    def test_noise_extremes_and_median_resistance(self):
        def noisy(index, temperature, _day):
            swing = 6 if temperature > 10 else -6
            return 150 + 0.5 * (temperature - 4) + swing * (index - 5) / 5

        self.seed_pairs(13, hr_fn=noisy)
        noisy_row = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertGreater(noisy_row["coefficient_mad"], 0.3)
        self.assertIn("HIGH_COEFFICIENT_SPREAD", noisy_row["quality_reasons"])

        segment = self.db.query(SteadyRunningSegmentRecord).filter(SteadyRunningSegmentRecord.activity_id == "warm-0").one()
        segment.mean_heart_rate = 210
        self.db.commit()
        extreme = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertLess(abs(extreme["coefficient_bpm_per_c"] - noisy_row["coefficient_bpm_per_c"]), 0.3)
        self.assertLess(abs(extreme["coefficient_bpm_per_c"] - 0.5), 0.6)

    def test_insufficient_span_pairs_and_missing_temperature(self):
        self.seed_pairs(12, coefficient=0.5)
        for activity in self.db.query(Activity).all():
            activity.temperature = 10.0
        for segment in self.db.query(SteadyRunningSegmentRecord).all():
            segment.mean_temperature = 10.0
        self.db.commit()
        narrow = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertEqual(narrow["matched_pair_count"], 0)
        self.assertEqual(narrow["quality"], "INSUFFICIENT_DATA")

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_pairs(12, coefficient=0.5)
        for activity in self.db.query(Activity).all():
            activity.temperature = 6.0 if activity.activity_id.startswith("cold-") else 12.0
        for segment in self.db.query(SteadyRunningSegmentRecord).all():
            segment.mean_temperature = 6.0 if segment.activity_id.startswith("cold-") else 12.0
        self.db.commit()
        limited = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertEqual(limited["matched_pair_count"], 12)
        self.assertIn("LIMITED_TEMPERATURE_SPAN", limited["quality_reasons"])
        self.assertEqual(limited["quality"], "LOW")
        self.assertEqual(limited["observed_temperature_max"], 12.0)

        self.add_activity("hot-unmatched", date(2026, 5, 1), hr=160, temperature=30)
        self.db.commit()
        isolated = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertEqual(isolated["matched_pair_count"], 12)
        self.assertEqual(isolated["eligible_activity_count"], 25)
        self.assertIn("LIMITED_TEMPERATURE_SPAN", isolated["quality_reasons"])
        self.assertEqual(isolated["quality"], "LOW")
        self.assertEqual(isolated["observed_temperature_max"], 12.0)
        self.assertIsNone(isolated["expected_hr_delta_5c"])
        self.assertAlmostEqual(isolated["coefficient_bpm_per_c"], limited["coefficient_bpm_per_c"], places=9)

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_pairs(3, coefficient=0.5)
        few = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertEqual(few["matched_pair_count"], 3)
        self.assertEqual(few["association_status"], "INSUFFICIENT_DATA")
        self.assertIsNone(few["bootstrap_lower"])

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_pairs(6, coefficient=0.5, weather_source=None)
        for activity in self.db.query(Activity).all():
            activity.temperature = None
            activity.weather_source = None
        for segment in self.db.query(SteadyRunningSegmentRecord).all():
            segment.mean_temperature = None
        self.db.commit()
        missing = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertEqual(missing["matched_pair_count"], 0)
        self.assertIn("INSUFFICIENT_TEMPERATURE_DATA", missing["quality_reasons"])

    def test_sources_are_not_mixed_and_large_difference_is_excluded(self):
        self.seed_pairs(6, coefficient=0.5, weather_source="met_frost")
        self.seed_pairs(6, coefficient=0.5, weather_source=None, start=date(2024, 7, 20), prefix="fit-")
        mixed = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertEqual(mixed["temperature_source"], "EXTERNAL_WEATHER")
        self.assertEqual(mixed["matched_pair_count"], 6)
        self.assertIn("FIT_RECORDED", mixed["source_candidates"])

        for activity in self.db.query(Activity).filter(Activity.weather_source == "met_frost"):
            activity.temperature = 20.0
        self.db.commit()
        excluded = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertEqual(excluded["temperature_source"], "FIT_RECORDED")
        self.assertIn("UNCERTAIN_TEMPERATURE_SOURCE", excluded["quality_reasons"])
        self.assertIn("FIT-temperatur", excluded["interpretation"])

    def test_pair_filters_and_no_reuse(self):
        self.add_activity("a", date(2025, 9, 1), hr=150, temperature=4, speed=12.0)
        self.add_activity("b", date(2025, 9, 8), hr=155, temperature=14, speed=12.16)
        self.add_activity("c", date(2025, 9, 15), hr=155, temperature=14, grade=0.7)
        self.add_activity("d", date(2025, 10, 20), hr=155, temperature=14)
        self.db.commit()
        filtered = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertEqual(filtered["matched_pair_count"], 0)

        rows = [
            {"activity_id": "a", "local_day": date(2025, 9, 1), "speed_kmh": 12.0, "grade": 0.2, "temperature": 4.0, "duration": 300, "hr": 150},
            {"activity_id": "b", "local_day": date(2025, 9, 3), "speed_kmh": 12.0, "grade": 0.2, "temperature": 14.0, "duration": 300, "hr": 155},
            {"activity_id": "c", "local_day": date(2025, 9, 5), "speed_kmh": 12.0, "grade": 0.2, "temperature": 4.0, "duration": 300, "hr": 150},
            {"activity_id": "d", "local_day": date(2025, 9, 7), "speed_kmh": 12.0, "grade": 0.2, "temperature": 14.0, "duration": 300, "hr": 155},
        ]
        matched = match_activity_pairs(rows)
        used = [pair["left"]["activity_id"] for pair in matched] + [pair["right"]["activity_id"] for pair in matched]
        self.assertEqual(len(matched), 2)
        self.assertEqual(len(used), len(set(used)))

        blossom_rows = [
            {"activity_id": "1", "local_day": date(2025, 9, 1), "speed_kmh": 12.10, "grade": 0.2, "temperature": 0.0, "duration": 300, "hr": 150},
            {"activity_id": "2", "local_day": date(2025, 9, 2), "speed_kmh": 12.00, "grade": 0.2, "temperature": 6.0, "duration": 300, "hr": 153},
            {"activity_id": "3", "local_day": date(2025, 9, 3), "speed_kmh": 12.00, "grade": 0.2, "temperature": 12.0, "duration": 300, "hr": 180},
            {"activity_id": "4", "local_day": date(2025, 9, 4), "speed_kmh": 12.16, "grade": 0.2, "temperature": 6.0, "duration": 300, "hr": 153},
        ]
        blossom = match_activity_pairs(blossom_rows)
        blossom_used = [pair["left"]["activity_id"] for pair in blossom] + [pair["right"]["activity_id"] for pair in blossom]
        self.assertEqual(len(blossom), 2)
        self.assertEqual(len(blossom_used), len(set(blossom_used)))

        replacement_rows = [
            {"activity_id": "a", "local_day": date(2025, 9, 1), "speed_kmh": 12.0, "grade": 0.2, "temperature": 4.0, "duration": 300, "hr": 150},
            {"activity_id": "b", "local_day": date(2025, 10, 13), "speed_kmh": 12.15, "grade": 0.2, "temperature": 14.0, "duration": 300, "hr": 155},
            {"activity_id": "c", "local_day": date(2025, 9, 2), "speed_kmh": 12.0, "grade": 0.2, "temperature": 14.0, "duration": 300, "hr": 156},
        ]
        replaced = match_activity_pairs(replacement_rows)
        self.assertEqual(len(replaced), 1)
        replaced_ids = {replaced[0]["left"]["activity_id"], replaced[0]["right"]["activity_id"]}
        self.assertEqual(replaced_ids, {"a", "c"})

    def test_matching_ignores_heart_rate_and_input_order(self):
        rows = [
            {"activity_id": f"n{index}", "local_day": date(2025, 9, 1) + timedelta(days=index), "speed_kmh": 12.0, "grade": 0.2, "temperature": 4.0 if index % 2 == 0 else 14.0, "duration": 300, "hr": 140 + index}
            for index in range(8)
        ]
        first = match_activity_pairs(rows)
        changed = [dict(row, hr=row["hr"] + 25) for row in rows]
        second = match_activity_pairs(changed)
        shuffled = list(rows)
        random.Random(3).shuffle(shuffled)
        third = match_activity_pairs(shuffled)
        def ids(pairs):
            return [(pair["left"]["activity_id"], pair["right"]["activity_id"]) for pair in pairs]
        self.assertEqual(ids(first), ids(second))
        self.assertEqual(ids(first), ids(third))

    def test_bootstrap_is_deterministic_and_reference_day_excludes_future(self):
        self.seed_pairs(12, coefficient=0.5)
        first = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        second = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertEqual(first["bootstrap_lower"], second["bootstrap_lower"])
        self.assertEqual(first["bootstrap_upper"], second["bootstrap_upper"])

        self.add_activity("future", DAY, hr=190, temperature=20)
        self.add_activity("later", DAY + timedelta(days=2), hr=190, temperature=20)
        self.db.commit()
        after = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertEqual(after["coefficient_bpm_per_c"], first["coefficient_bpm_per_c"])
        self.assertEqual(after["matched_pair_count"], first["matched_pair_count"])
        bounds = model_bounds(DAY, 24)
        self.assertEqual(bounds["end"], DAY - timedelta(days=1))

    def test_season_bias_and_fitness_without_temperature_effect(self):
        start = date(2024, 8, 1)
        for index in range(10):
            cold_day = start + timedelta(days=index * 50)
            warm_day = cold_day + timedelta(days=4)
            self.add_activity(f"bias-cold-{index}", cold_day, hr=150, temperature=4)
            self.add_activity(f"bias-warm-{index}", warm_day, hr=155, temperature=14)
        self.db.commit()
        biased = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertIn("SEASONAL_BIAS", biased["quality_reasons"])

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()

        def fitness(_index, temperature, day):
            return 160 - 0.02 * (day - date(2024, 7, 1)).days + 0.0 * temperature

        self.seed_pairs(12, hr_fn=fitness, warm_later=True)
        fit = self.speed_row(temperature_hr_model(self.db, DAY, 24))
        self.assertLess(fit["coefficient_bpm_per_c"], 0)
        self.assertIn("SEASONAL_BIAS", fit["quality_reasons"])
        self.assertNotEqual(fit["association_status"], "POSITIVE_ASSOCIATION")

    def test_read_only_constant_queries_and_api(self):
        self.seed_pairs(8, coefficient=0.5)
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        before_count = self.db.query(Activity).count()
        statements.clear()
        temperature_hr_model(self.db, DAY, 24)
        first = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        self.seed_pairs(2, coefficient=0.5, start=date(2024, 8, 1), prefix="extra-")
        statements.clear()
        temperature_hr_model(self.db, DAY, 12)
        second = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        writes = [statement for statement in statements if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))]
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(self.db.query(Activity).count(), before_count + 4)
        self.assertEqual(writes, [])
        self.assertEqual(first, second)
        self.assertLessEqual(first, 4)

        from app.dependencies import get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)
        response = client.get("/api/analysis/personal/temperature-hr-model", params={"day": DAY.isoformat()})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["months"], 24)
        self.assertEqual(len(body["speeds"]), 8)
        self.assertEqual(body["model_version"], "temperature-hr-v2")
        bad = client.get("/api/analysis/personal/temperature-hr-model", params={"months": 9})
        self.assertEqual(bad.status_code, 400)

    def test_service_does_not_read_fit_or_garmin(self):
        import app.services.temperature_hr_model_service as service

        source = open(service.__file__, encoding="utf-8").read()
        imports = [line for line in source.splitlines() if line.startswith("import ") or line.startswith("from ")]
        joined = "\n".join(imports).lower()
        self.assertNotIn("garmin", joined)
        self.assertNotIn("fit", joined)
        self.assertNotIn("parquet", joined)


if __name__ == "__main__":
    unittest.main()
