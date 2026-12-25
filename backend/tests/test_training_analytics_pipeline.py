"""Integrasjonsløp for import, rekorder, rekalkulering og ekskludering."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Activity, ActivityType, Base
from app.database.models.records import RecordCandidate, RecordHistory
from app.services.records.record_index_service import apply_override, process_activity
from app.services.records.record_math import series_from_constant_speed
from app.services.records.record_query_service import ranking
from app.storage import DataStorage


class TrainingAnalyticsPipelineTests(unittest.TestCase):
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

    def _frame(self, activity_id, series, start, hr=None):
        rows = []
        for index in range(series.sample_count):
            rows.append({
                "activity_id": activity_id,
                "timestamp": start + pd.to_timedelta(float(series.t[index]), unit="s"),
                "distance": float(series.dist[index]),
                "speed": float(series.speed[index]),
                "heart_rate": float(series.hr[index] if hr is None else hr),
                "altitude": 12,
                "latitude": 59.91,
                "longitude": 10.75,
            })
        return rows

    def add(self, activity_id, day, seconds, hr=145):
        start = datetime(2026, 7, day, 7, 0, tzinfo=timezone.utc)
        series = series_from_constant_speed(5000, 5000 / seconds, hr=hr)
        self.db.add(Activity(
            activity_id=str(activity_id),
            start_time=start,
            local_start_date=start.date(),
            distance=5000,
            duration=seconds,
            elapsed_duration=seconds,
            activity_type_id=self.running_id,
        ))
        self.db.commit()
        self.storage.save_activity_details(self._frame(activity_id, series, start, hr))
        return start, series

    def test_import_resync_hr_correction_and_exclusion(self):
        self.add(1, 1, 1500, hr=150)
        first = process_activity(self.db, self.storage, "1", historical=False)
        self.assertEqual(first["status"], "COMPLETE")
        self.assertGreater(self.db.query(RecordCandidate).filter(RecordCandidate.activity_id == "1").count(), 0)
        history = self.db.query(RecordHistory).filter(RecordHistory.record_definition_id == "dist_5000").count()
        self.assertEqual(history, 1)

        again = process_activity(self.db, self.storage, "1", historical=False)
        self.assertTrue(again.get("idempotent"))
        self.assertEqual(
            self.db.query(RecordCandidate).filter(
                RecordCandidate.activity_id == "1",
                RecordCandidate.record_definition_id == "dist_5000",
            ).count(),
            1,
        )

        start = datetime(2026, 7, 1, 7, 0, tzinfo=timezone.utc)
        series = series_from_constant_speed(5000, 5000 / 1500, hr=150)
        rows = self._frame(1, series, start, 150)
        rows[len(rows) // 2]["heart_rate"] = 170
        self.storage.save_activity_details(rows, replace_activity_ids=[1])
        changed = process_activity(self.db, self.storage, "1", historical=False)
        self.assertFalse(changed.get("idempotent"))
        time_candidate = self.db.query(RecordCandidate).filter(
            RecordCandidate.activity_id == "1",
            RecordCandidate.record_definition_id == "dist_5000",
        ).one()
        self.assertAlmostEqual(time_candidate.elapsed_seconds, 1500, delta=2)

        self.add(2, 2, 1560, hr=148)
        process_activity(self.db, self.storage, "2", historical=False)
        apply_override(self.db, time_candidate.candidate_id, "exclude", "test")
        ranked = ranking(self.db, "dist_5000", limit=5)
        self.assertEqual(ranked["rows"][0]["activity_id"], "2")

    def test_missing_series_and_missing_hr_are_handled(self):
        start = datetime(2026, 7, 3, 7, 0, tzinfo=timezone.utc)
        self.db.add(Activity(
            activity_id="3",
            start_time=start,
            local_start_date=start.date(),
            distance=5000,
            duration=1500,
            activity_type_id=self.running_id,
        ))
        self.db.commit()
        missing = process_activity(self.db, self.storage, "3", historical=True)
        self.assertEqual(missing["status"], "INCOMPLETE")

        self.add(4, 4, 1500, hr=150)
        start4 = datetime(2026, 7, 4, 7, 0, tzinfo=timezone.utc)
        series = series_from_constant_speed(5000, 5000 / 1500, hr=150)
        rows = self._frame(4, series, start4, 150)
        for row in rows:
            row["heart_rate"] = None
        self.storage.save_activity_details(rows, replace_activity_ids=[4])
        result = process_activity(self.db, self.storage, "4", historical=True, force=True)
        self.assertEqual(result["status"], "COMPLETE")
        hr_caps = self.db.query(RecordCandidate).filter(
            RecordCandidate.activity_id == "4",
            RecordCandidate.record_definition_id.like("hrcap_%"),
        ).count()
        self.assertEqual(hr_caps, 0)
