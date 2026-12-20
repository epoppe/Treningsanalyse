"""Diagnostisk stigning-pulsmodell fra lagrede stabile løpssegmenter."""

from __future__ import annotations

import inspect
import random
import unittest
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.services.grade_hr_model_service import (
    grade_hr_model,
    match_speed_pairs,
    select_activity_pair,
)
from app.services.segment_hr_trend_service import load_segment_observations, load_stored_segment_rows
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from app.services.temperature_hr_model_service import model_bounds
from tests.sqlite_test_utils import make_memory_engine


DAY = date(2026, 6, 20)


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class GradeHrModelTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        self.engine = engine
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.running = ActivityType(type_key="running", type_name="Running")
        self.treadmill = ActivityType(type_key="treadmill_running", type_name="Treadmill")
        self.db.add_all([self.running, self.treadmill])
        self.db.commit()
        self.hash = parameter_hash()

    def add_activity(self, activity_id, day, *, activity_type=None):
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=str(activity_id),
                start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_start_date=day,
                activity_type=activity_type or self.running,
                duration=3600,
                distance=10000,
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

    def add_segment(self, activity_id, index, **kwargs):
        start = kwargs.get("start_offset_seconds", index * 400)
        duration = kwargs.get("duration_seconds", 300)
        self.db.add(
            SteadyRunningSegmentRecord(
                activity_id=str(activity_id),
                segment_index=index,
                start_timestamp="t0",
                end_timestamp="t1",
                start_offset_seconds=start,
                end_offset_seconds=start + duration,
                duration_seconds=duration,
                distance_m=kwargs.get("distance_m", 1000),
                mean_speed_mps=_speed_mps(kwargs.get("speed", 12.0)),
                mean_heart_rate=kwargs.get("hr", 150),
                mean_grade_pct=kwargs.get("grade", 0.0),
                median_grade_pct=kwargs.get("median_grade", kwargs.get("grade", 0.0)),
                grade_variability=kwargs.get("grade_variability", 0.2),
                elevation_gain_m=kwargs.get("elevation_gain_m", 2.0),
                elevation_loss_m=kwargs.get("elevation_loss_m", 2.0),
                heart_rate_coverage_pct=kwargs.get("heart_rate_coverage_pct", 98),
                speed_coverage_pct=kwargs.get("speed_coverage_pct", 99),
                grade_unknown=kwargs.get("grade_unknown", False),
                algorithm_version=ALGORITHM_VERSION,
            )
        )

    def seed_grade_runs(
        self,
        count,
        *,
        coefficient=5.0,
        grade_low=0.0,
        grade_high=1.0,
        speed_low=12.0,
        speed_high=12.0,
        start=date(2024, 8, 1),
        step_days=40,
        high_first=None,
        gap_seconds=400,
        prefix="",
        hr_low=148.0,
        extra_segments=None,
        day_fn=None,
    ):
        for index in range(count):
            day = day_fn(index) if day_fn else start + timedelta(days=index * step_days)
            activity_id = f"{prefix}run-{index}"
            self.add_activity(activity_id, day)
            first_high = index % 2 == 0 if high_first is None else high_first
            low = {
                "grade": grade_low,
                "hr": hr_low,
                "speed": speed_low,
                "start_offset_seconds": 200 + gap_seconds if first_high else 200,
            }
            high = {
                "grade": grade_high,
                "hr": hr_low + coefficient * (grade_high - grade_low),
                "speed": speed_high,
                "start_offset_seconds": 200 if first_high else 200 + gap_seconds,
            }
            ordered = [high, low] if first_high else [low, high]
            for segment_index, segment in enumerate(ordered):
                self.add_segment(activity_id, segment_index, **segment)
            if extra_segments:
                for extra_index, extra in enumerate(extra_segments, start=2):
                    self.add_segment(activity_id, extra_index, **extra)
        self.db.commit()

    def speed_row(self, payload, speed=12.0):
        return next(row for row in payload["speeds"] if row["target_speed_kmh"] == speed)

    def test_recovers_known_five_bpm_per_percent(self):
        self.seed_grade_runs(12, coefficient=5.0)
        payload = grade_hr_model(self.db, DAY, 24)
        row = self.speed_row(payload)
        self.assertEqual(row["combined"]["matched_pair_count"], 12)
        self.assertAlmostEqual(row["combined"]["coefficient_bpm_per_grade_pct"], 5.0, places=9)
        self.assertEqual(row["combined"]["association_status"], "POSITIVE_ASSOCIATION")
        self.assertGreater(row["combined"]["bootstrap_lower"], 0)
        self.assertAlmostEqual(row["combined"]["expected_hr_delta_0_5"], 2.5, places=9)
        self.assertAlmostEqual(row["combined"]["expected_hr_delta_1_0"], 5.0, places=9)
        self.assertEqual(len(payload["speeds"]), 8)
        self.assertEqual(payload["model_version"], "grade-hr-v1")

    def test_unused_segment_does_not_widen_observed_grade_span(self):
        self.seed_grade_runs(12, coefficient=5.0, grade_low=0.0, grade_high=0.5)
        before = self.speed_row(grade_hr_model(self.db, DAY, 24))["combined"]
        self.assertAlmostEqual(before["observed_grade_max"], 0.5, places=9)
        activity = self.db.query(Activity).filter(Activity.activity_id == "run-0").one()
        self.add_segment(activity.activity_id, 2, grade=1.5, hr=160, speed=12.18, start_offset_seconds=1400)
        self.db.commit()
        after = self.speed_row(grade_hr_model(self.db, DAY, 24))["combined"]
        self.assertEqual(after["matched_pair_count"], before["matched_pair_count"])
        self.assertAlmostEqual(after["observed_grade_max"], 0.5, places=9)
        self.assertAlmostEqual(after["coefficient_bpm_per_grade_pct"], before["coefficient_bpm_per_grade_pct"], places=9)

    def test_no_relationship_and_negative_relationship(self):
        self.seed_grade_runs(12, coefficient=0.0)
        flat = self.speed_row(grade_hr_model(self.db, DAY, 24))
        self.assertAlmostEqual(flat["combined"]["coefficient_bpm_per_grade_pct"], 0.0, places=9)
        self.assertEqual(flat["combined"]["association_status"], "UNCERTAIN_RELATIONSHIP")
        self.assertIsNone(flat["combined"]["expected_hr_delta_1_0"])

        self._clear()
        self.seed_grade_runs(12, coefficient=-3.0)
        negative = self.speed_row(grade_hr_model(self.db, DAY, 24))
        self.assertAlmostEqual(negative["combined"]["coefficient_bpm_per_grade_pct"], -3.0, places=9)
        self.assertEqual(negative["combined"]["association_status"], "NEGATIVE_ASSOCIATION")

    def test_uphill_and_downhill_are_estimated_separately(self):
        start = date(2024, 8, 1)
        for index in range(12):
            day = start + timedelta(days=index * 40)
            activity_id = f"asym-{index}"
            self.add_activity(activity_id, day)
            self.add_segment(activity_id, 0, grade=0.0, hr=150, start_offset_seconds=200)
            self.add_segment(activity_id, 1, grade=1.0, hr=156, start_offset_seconds=600)
            self.add_segment(activity_id, 2, grade=-1.0, hr=148, start_offset_seconds=1000)
        self.db.commit()
        row = self.speed_row(grade_hr_model(self.db, DAY, 24))
        self.assertAlmostEqual(row["uphill"]["coefficient_bpm_per_grade_pct"], 6.0, places=9)
        self.assertAlmostEqual(row["downhill"]["coefficient_bpm_per_grade_pct"], 2.0, places=9)
        self.assertNotEqual(
            row["uphill"]["coefficient_bpm_per_grade_pct"],
            row["downhill"]["coefficient_bpm_per_grade_pct"],
        )

    def test_hr_drift_without_grade_effect_does_not_create_pairs(self):
        start = date(2024, 8, 1)
        for index in range(12):
            activity_id = f"drift-{index}"
            self.add_activity(activity_id, start + timedelta(days=index * 40))
            self.add_segment(activity_id, 0, grade=0.1, hr=148, start_offset_seconds=200)
            self.add_segment(activity_id, 1, grade=0.1, hr=156, start_offset_seconds=700)
        self.db.commit()
        row = self.speed_row(grade_hr_model(self.db, DAY, 24))
        self.assertEqual(row["combined"]["matched_pair_count"], 0)
        self.assertEqual(row["combined"]["quality"], "INSUFFICIENT_DATA")
        self.assertIsNone(row["combined"]["coefficient_bpm_per_grade_pct"])

    def test_systematic_late_uphill_is_reported(self):
        self.seed_grade_runs(12, coefficient=5.0, high_first=False)
        row = self.speed_row(grade_hr_model(self.db, DAY, 24))
        self.assertEqual(row["combined"]["higher_grade_last_share"], 1.0)
        self.assertIn("SYSTEMATIC_SEGMENT_ORDER", row["combined"]["quality_reasons"])
        self.assertIsNotNone(row["combined"]["order_split"]["higher_grade_last_coefficient"])

    def test_pair_filters_and_missing_elevation(self):
        self.seed_grade_runs(6, coefficient=5.0, grade_high=0.3, prefix="small-")
        self.assertEqual(self.speed_row(grade_hr_model(self.db, DAY, 24))["combined"]["matched_pair_count"], 0)

        self._clear()
        self.seed_grade_runs(6, coefficient=5.0, speed_high=12.2, prefix="speed-")
        self.assertEqual(self.speed_row(grade_hr_model(self.db, DAY, 24))["combined"]["matched_pair_count"], 0)

        self._clear()
        self.seed_grade_runs(6, coefficient=5.0, gap_seconds=26 * 60, prefix="time-")
        self.assertEqual(self.speed_row(grade_hr_model(self.db, DAY, 24))["combined"]["matched_pair_count"], 0)

        self._clear()
        self.add_activity("missing", date(2025, 1, 1))
        self.add_segment("missing", 0, grade=0.0, hr=148, grade_unknown=True)
        self.add_segment("missing", 1, grade=1.0, hr=153, grade_unknown=True)
        self.db.commit()
        payload = grade_hr_model(self.db, DAY, 24)
        self.assertGreaterEqual(payload["rejections_by_reason"].get("GRADE_UNKNOWN", 0), 2)
        self.assertEqual(self.speed_row(payload)["combined"]["matched_pair_count"], 0)

    def test_variable_terrain_with_flat_net_grade_is_rejected(self):
        self.add_activity("roll", date(2025, 2, 1))
        self.add_segment(
            "roll",
            0,
            grade=0.0,
            median_grade=0.0,
            hr=148,
            elevation_gain_m=40,
            elevation_loss_m=40,
            distance_m=1000,
        )
        self.add_segment("roll", 1, grade=1.0, hr=153, start_offset_seconds=600)
        self.db.commit()
        payload = grade_hr_model(self.db, DAY, 24)
        self.assertEqual(payload["rejections_by_reason"].get("VARIABLE_TERRAIN"), 1)
        self.assertEqual(self.speed_row(payload)["combined"]["matched_pair_count"], 0)

    def test_one_pair_per_activity_and_no_cross_activity_matching(self):
        extras = [
            {"grade": 0.0, "hr": 148, "start_offset_seconds": 1000},
            {"grade": 1.2, "hr": 154, "start_offset_seconds": 1400},
            {"grade": -0.8, "hr": 146, "start_offset_seconds": 1800},
        ]
        self.seed_grade_runs(8, coefficient=5.0, extra_segments=extras)
        row = self.speed_row(grade_hr_model(self.db, DAY, 24))
        self.assertEqual(row["combined"]["matched_pair_count"], 8)

        self._clear()
        self.add_activity("a", date(2025, 3, 1))
        self.add_segment("a", 0, grade=0.0, hr=148)
        self.add_activity("b", date(2025, 3, 2))
        self.add_segment("b", 0, grade=1.0, hr=153)
        self.db.commit()
        self.assertEqual(self.speed_row(grade_hr_model(self.db, DAY, 24))["combined"]["matched_pair_count"], 0)

    def test_matching_ignores_heart_rate_and_input_order(self):
        segments = [
            {
                "activity_id": "one",
                "local_day": date(2025, 4, 1),
                "segment_index": index,
                "start_offset_seconds": 200 + index * 400,
                "end_offset_seconds": 500 + index * 400,
                "duration_seconds": 300,
                "speed_kmh": 12.0,
                "heart_rate": 140 + index,
                "grade_pct": 0.0 if index % 2 == 0 else 1.0,
                "grade_variability": 0.2,
                "elevation_gain_m": 2.0,
                "elevation_loss_m": 2.0,
                "distance_m": 1000.0,
            }
            for index in range(4)
        ]
        first = select_activity_pair(segments)
        changed = [dict(row, heart_rate=row["heart_rate"] + 30) for row in segments]
        second = select_activity_pair(changed)
        shuffled = list(segments)
        random.Random(4).shuffle(shuffled)
        third = select_activity_pair(shuffled)
        self.assertEqual(first["higher_segment_index"], second["higher_segment_index"])
        self.assertEqual(first["lower_segment_index"], second["lower_segment_index"])
        self.assertEqual(first["higher_segment_index"], third["higher_segment_index"])
        self.assertEqual(first["lower_segment_index"], third["lower_segment_index"])
        self.assertEqual(len(match_speed_pairs(segments + [dict(row, activity_id="two") for row in shuffled])), 2)

    def test_bootstrap_future_leakage_and_insufficient_data(self):
        self.seed_grade_runs(12, coefficient=5.0)
        first = self.speed_row(grade_hr_model(self.db, DAY, 24))["combined"]
        second = self.speed_row(grade_hr_model(self.db, DAY, 24))["combined"]
        self.assertEqual(first["bootstrap_lower"], second["bootstrap_lower"])
        self.assertEqual(first["bootstrap_upper"], second["bootstrap_upper"])

        self.add_activity("future", DAY)
        self.add_segment("future", 0, grade=0.0, hr=180)
        self.add_segment("future", 1, grade=1.0, hr=200)
        self.db.commit()
        after = self.speed_row(grade_hr_model(self.db, DAY, 24))["combined"]
        self.assertEqual(after["matched_pair_count"], first["matched_pair_count"])
        self.assertEqual(after["coefficient_bpm_per_grade_pct"], first["coefficient_bpm_per_grade_pct"])
        self.assertEqual(model_bounds(DAY, 24)["end"], DAY - timedelta(days=1))

        self._clear()
        self.seed_grade_runs(3, coefficient=5.0)
        small = self.speed_row(grade_hr_model(self.db, DAY, 24))["combined"]
        self.assertEqual(small["quality"], "INSUFFICIENT_DATA")
        self.assertEqual(small["association_status"], "INSUFFICIENT_DATA")

    def test_chronological_validation_improves_on_holdout(self):
        self.seed_grade_runs(20, coefficient=5.0, step_days=20)
        row = self.speed_row(grade_hr_model(self.db, DAY, 24))
        validation = row["validation"]
        self.assertGreaterEqual(validation["training_activity_count"], 5)
        self.assertGreaterEqual(validation["validation_activity_count"], 5)
        self.assertEqual(validation["validation_status"], "VALIDATION_PASSED")
        self.assertLess(validation["median_absolute_error_after"], validation["median_absolute_error_before"])
        self.assertGreater(validation["improvement_pct"], 0)
        cutoff = date.fromisoformat(validation["cutoff_day"])
        self.assertLess(cutoff, DAY)

    def test_existing_hr_analysis_keeps_one_percent_grade_limit(self):
        self.add_activity("steep", date(2025, 5, 1))
        self.add_segment("steep", 0, grade=1.2, hr=150)
        self.db.commit()
        observations = load_segment_observations(self.db, DAY, date(2024, 6, 20), DAY - timedelta(days=1))
        self.assertEqual(observations["observations"], [])
        loaded = load_stored_segment_rows(self.db, DAY, date(2024, 6, 20), DAY - timedelta(days=1))
        self.assertEqual(len(loaded["segments"]), 1)
        payload = grade_hr_model(self.db, DAY, 24)
        self.assertEqual(payload["qualified_segment_count"], 1)

    def test_read_only_constant_queries_and_api(self):
        self.seed_grade_runs(8, coefficient=5.0, start=date(2025, 8, 1), step_days=20)
        import app.services.grade_hr_model_service as service

        with open(service.__file__, encoding="utf-8") as handle:
            imports = [
                line
                for line in handle.read().splitlines()
                if line.startswith("import ") or line.startswith("from ")
            ]
        joined = "\n".join(imports).lower()
        self.assertNotIn("garmin", joined)
        self.assertNotIn("fit", joined)
        self.assertNotIn("parquet", joined)
        source = inspect.getsource(grade_hr_model)
        self.assertNotIn("identify_steady", source)

        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        raw = self.db.connection().connection
        before = raw.total_changes
        grade_hr_model(self.db, DAY, 24)
        self.assertEqual(raw.total_changes, before)
        first = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        statements.clear()
        grade_hr_model(self.db, DAY, 12)
        second = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        writes = [statement for statement in statements if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))]
        event.remove(self.engine, "before_cursor_execute", capture)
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
        response = client.get("/api/analysis/personal/grade-hr-model", params={"day": DAY.isoformat()})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["months"], 24)
        self.assertEqual(len(body["speeds"]), 8)
        bad = client.get("/api/analysis/personal/grade-hr-model", params={"months": 9})
        self.assertEqual(bad.status_code, 400)

    def _clear(self):
        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()


if __name__ == "__main__":
    unittest.main()
