"""Tester for personlig rekordarkiv."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Activity, ActivityType, Base
from app.database.models.records import RecordAchievement, RecordCandidate, RecordHistory
from app.services.records.record_engine import extract_activity_candidates
from app.services.records.record_index_service import apply_override, process_activity, rebuild_history
from app.services.records.record_math import (
    best_distance_effort,
    best_duration_effort,
    best_hr_capped_distance,
    closing_effort,
    prepare_series,
    reference_hr_capped_distance,
    series_from_constant_speed,
    series_from_kilometer_times,
)
from app.services.records.record_quality import milestone_reached
from app.services.records.record_query_service import age_on, ranking
from app.storage import DataStorage


def _frame_from_series(series, activity_id: int, start: datetime) -> pd.DataFrame:
    rows = []
    for i in range(series.sample_count):
        rows.append({
            "activity_id": activity_id,
            "timestamp": start + pd.to_timedelta(float(series.t[i]), unit="s"),
            "distance": float(series.dist[i]),
            "speed": float(series.speed[i]),
            "heart_rate": float(series.hr[i]),
            "altitude": float(series.altitude[i]),
            "latitude": float(series.latitude[i]),
            "longitude": float(series.longitude[i]),
        })
    return pd.DataFrame(rows)


class RecordMathTests(unittest.TestCase):
    def test_a_constant_speed(self):
        series = series_from_constant_speed(10000, 12 / 3.6)
        self.assertAlmostEqual(best_distance_effort(series, 600)["elapsed_seconds"], 180, places=3)
        self.assertAlmostEqual(best_distance_effort(series, 1000)["elapsed_seconds"], 300, places=3)
        self.assertAlmostEqual(best_distance_effort(series, 5000)["elapsed_seconds"], 1500, places=3)
        self.assertAlmostEqual(best_distance_effort(series, 10000)["elapsed_seconds"], 3000, places=3)
        self.assertAlmostEqual(best_duration_effort(series, 720)["distance_m"], 2400, places=1)
        self.assertAlmostEqual(best_duration_effort(series, 1800)["distance_m"], 6000, places=1)

    def test_b_negative_split_and_closing(self):
        series = series_from_kilometer_times([330, 320, 310, 300, 290, 280, 270, 260, 250, 240])
        self.assertAlmostEqual(best_distance_effort(series, 1000)["elapsed_seconds"], 240, places=3)
        self.assertAlmostEqual(closing_effort(series, 5000)["elapsed_seconds"], 1300, places=3)

    def test_c_improvement(self):
        previous = 126
        current = 120
        self.assertEqual(previous - current, 6)
        self.assertAlmostEqual(100 * 6 / 126, 4.7619, places=4)

    def test_d_hr_cap_searches_qualified_window(self):
        # 5 km på 24 min med puls 150, deretter 6 km på 30 min med puls 145.
        first = series_from_constant_speed(5000, 5000 / 1440, dt=2.0, hr=150)
        second = series_from_constant_speed(6000, 5000 / 1500, dt=2.0, hr=145)
        t = list(first.t) + [first.t[-1] + value for value in second.t[1:]]
        dist = list(first.dist) + [first.dist[-1] + value for value in second.dist[1:]]
        hr = list(first.hr) + list(second.hr[1:])
        speed = list(first.speed) + list(second.speed[1:])
        frame = pd.DataFrame({
            "timestamp": pd.to_datetime(t, unit="s", utc=True),
            "distance": dist,
            "speed": speed,
            "heart_rate": hr,
            "altitude": [10] * len(t),
            "latitude": [59.9] * len(t),
            "longitude": [10.7] * len(t),
        })
        series = prepare_series(frame)
        unconstrained = best_distance_effort(series, 5000)
        capped = best_hr_capped_distance(series, 5000, 145)
        reference = reference_hr_capped_distance(series, 5000, 145, step_m=1.0)
        self.assertAlmostEqual(unconstrained["elapsed_seconds"], 1440, delta=3)
        self.assertGreater(unconstrained["average_hr"], 145)
        self.assertIsNotNone(capped)
        self.assertLessEqual(capped["average_hr"], 145)
        self.assertAlmostEqual(capped["elapsed_seconds"], reference["elapsed_seconds"], delta=2)
        self.assertGreater(capped["elapsed_seconds"], unconstrained["elapsed_seconds"])

    def test_record_between_samples(self):
        frame = pd.DataFrame({
            "timestamp": pd.to_datetime([0, 30, 50, 80], unit="s", utc=True),
            "distance": [0.0, 60.0, 180.0, 240.0],
            "speed": [2.0, 2.0, 6.0, 2.0],
            "heart_rate": [140, 140, 150, 140],
        })
        series = prepare_series(frame)
        effort = best_distance_effort(series, 100)
        self.assertIsNotNone(effort)
        self.assertAlmostEqual(effort["elapsed_seconds"], 100 / 6, places=3)
        sample_distances = {0.0, 60.0, 180.0, 240.0}
        self.assertTrue(
            effort["start_distance_m"] not in sample_distances or effort["end_distance_m"] not in sample_distances
        )

    def test_e_short_activity_is_not_scaled(self):
        series = series_from_constant_speed(4990, 3.0)
        self.assertIsNone(best_distance_effort(series, 5000))

    def test_f_milestone_equality(self):
        equal = milestone_reached(120, 120, "UNDER_OR_EQUAL", 0.1)
        under = milestone_reached(120, 120, "UNDER", 0.1)
        self.assertTrue(equal["reached"])
        self.assertFalse(under["reached"])

    def test_hr_exactly_on_limit_is_accepted_and_above_is_not(self):
        series = series_from_constant_speed(5000, 3.0, hr=145.0)
        self.assertIsNotNone(best_hr_capped_distance(series, 5000, 145))
        over = series_from_constant_speed(5000, 3.0, hr=145.4)
        self.assertIsNone(best_hr_capped_distance(over, 5000, 145))

    def test_pause_inside_window_counts_elapsed(self):
        series = series_from_constant_speed(1000, 4.0, dt=1.0)
        # Kunstig pause: distanse står stille i 10 sekunder midtveis.
        dist = series.dist.copy()
        t = series.t.copy()
        # rebuild via frame with a stop
        rows_t = []
        rows_d = []
        distance = 0.0
        elapsed = 0.0
        for _ in range(100):
            rows_t.append(elapsed)
            rows_d.append(distance)
            elapsed += 1
            distance += 4
        for _ in range(10):
            rows_t.append(elapsed)
            rows_d.append(distance)
            elapsed += 1
        while distance < 1000:
            rows_t.append(elapsed)
            rows_d.append(distance)
            elapsed += 1
            distance += 4
        if rows_d[-1] < 1000:
            rows_t.append(elapsed)
            rows_d.append(1000.0)
        frame = pd.DataFrame({
            "timestamp": pd.to_datetime(rows_t, unit="s", utc=True),
            "distance": rows_d,
            "speed": [4] * len(rows_t),
            "heart_rate": [140] * len(rows_t),
        })
        paused = prepare_series(frame)
        effort = best_distance_effort(paused, 1000)
        self.assertGreaterEqual(effort["elapsed_seconds"], 250)

    def test_age_on_birthday_and_leap_day(self):
        self.assertEqual(age_on(date(1980, 6, 15), date(2026, 6, 15)), 46)
        self.assertEqual(age_on(date(1980, 6, 15), date(2026, 6, 14)), 45)
        self.assertEqual(age_on(date(1980, 2, 29), date(2025, 2, 28)), 45)
        self.assertEqual(age_on(date(1980, 2, 29), date(2025, 2, 27)), 44)


class RecordArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False)()
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))
        running = ActivityType(type_key="running", type_name="Loping")
        self.db.add(running)
        self.db.commit()
        self.running_id = running.id

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.tmpdir.cleanup()

    def add_activity(self, activity_id: int, series, day: int, distance: float):
        start = datetime(2026, 3, day, 8, 0, tzinfo=timezone.utc)
        self.db.add(Activity(
            activity_id=str(activity_id),
            start_time=start,
            local_start_date=start.date(),
            distance=distance,
            duration=float(series.t[-1]),
            activity_type_id=self.running_id,
        ))
        self.db.commit()
        frame = _frame_from_series(series, activity_id, start)
        self.storage.save_activity_details(frame.to_dict("records"))

    def test_first_result_then_new_record_and_history(self):
        self.add_activity(1, series_from_constant_speed(5000, 5000 / 1500), 1, 5000)
        first = process_activity(self.db, self.storage, "1", historical=True)
        self.assertEqual(first["status"], "COMPLETE")
        history = self.db.query(RecordHistory).filter(RecordHistory.record_definition_id == "dist_5000").all()
        self.assertEqual(history[0].event_type, "FIRST_QUALIFIED_RESULT")
        self.add_activity(2, series_from_constant_speed(5000, 5000 / 1440), 2, 5000)
        process_activity(self.db, self.storage, "2", historical=False)
        history = (
            self.db.query(RecordHistory)
            .filter(RecordHistory.record_definition_id == "dist_5000")
            .order_by(RecordHistory.id.asc())
            .all()
        )
        self.assertEqual(history[-1].event_type, "NEW_ALL_TIME_RECORD")
        self.assertAlmostEqual(history[-1].improvement, 60, delta=2)

    def test_short_activity_creates_no_5k_candidate(self):
        extracted = extract_activity_candidates(
            _frame_from_series(series_from_constant_speed(4990, 3.0), 9, datetime(2026, 1, 1, tzinfo=timezone.utc)),
            activity_type="running",
            activity_distance_m=4990,
        )
        ids = {item["record_definition_id"] for item in extracted["candidates"]}
        self.assertNotIn("dist_5000", ids)

    def test_idempotent_reprocess_and_reject_promotes_next(self):
        self.add_activity(1, series_from_constant_speed(5000, 5000 / 1500), 1, 5000)
        self.add_activity(2, series_from_constant_speed(5000, 5000 / 1440), 2, 5000)
        process_activity(self.db, self.storage, "1", historical=True)
        process_activity(self.db, self.storage, "2", historical=True)
        again = process_activity(self.db, self.storage, "2", historical=True)
        self.assertTrue(again.get("idempotent"))
        count = self.db.query(RecordCandidate).filter(RecordCandidate.activity_id == "2", RecordCandidate.record_definition_id == "dist_5000").count()
        self.assertEqual(count, 1)
        candidate = self.db.query(RecordCandidate).filter(RecordCandidate.activity_id == "2", RecordCandidate.record_definition_id == "dist_5000").one()
        apply_override(self.db, candidate.candidate_id, "reject", "test")
        ranked = ranking(self.db, "dist_5000", limit=5)
        self.assertEqual(ranked["rows"][0]["activity_id"], "1")

    def test_historical_rebuild_does_not_mark_dashboard(self):
        self.add_activity(1, series_from_constant_speed(5000, 5000 / 1500), 1, 5000)
        process_activity(self.db, self.storage, "1", historical=True)
        visible = self.db.query(RecordAchievement).filter(RecordAchievement.dashboard_visible.is_(True)).count()
        self.assertEqual(visible, 0)

    def test_year_change_and_identical_time(self):
        self.add_activity(1, series_from_constant_speed(1000, 1000 / 240), 1, 1000)
        process_activity(self.db, self.storage, "1")
        start = datetime(2027, 1, 2, 8, 0, tzinfo=timezone.utc)
        series = series_from_constant_speed(1000, 1000 / 240)
        self.db.add(Activity(
            activity_id="2",
            start_time=start,
            local_start_date=start.date(),
            distance=1000,
            duration=240,
            activity_type_id=self.running_id,
        ))
        self.db.commit()
        self.storage.save_activity_details(_frame_from_series(series, 2, start).to_dict("records"))
        process_activity(self.db, self.storage, "2")
        ranked = ranking(self.db, "dist_1000", limit=5)
        self.assertEqual(ranked["rows"][0]["rank"], 1)
        self.assertEqual(ranked["rows"][1]["rank"], 1)

    def test_adjusted_category_does_not_create_observed_override(self):
        self.add_activity(1, series_from_constant_speed(5000, 3.2), 1, 5000)
        process_activity(self.db, self.storage, "1")
        adjusted = self.db.query(RecordCandidate).filter(RecordCandidate.record_definition_id == "adjusted_combined_5k").count()
        self.assertEqual(adjusted, 0)
        observed = self.db.query(RecordCandidate).filter(RecordCandidate.record_definition_id == "dist_5000").count()
        self.assertEqual(observed, 1)
