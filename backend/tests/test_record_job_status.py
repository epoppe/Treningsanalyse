"""Bakgrunnsjobb for rekordarkiv skal ikke skjule feil som full suksess."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Activity, ActivityType, Base
from app.database.models.records import RecordIndexJob
from app.services.records.record_index_service import _run_rebuild, mark_interrupted_jobs
from app.services.records.record_math import series_from_constant_speed
from app.storage import DataStorage


class RecordJobStatusTests(unittest.TestCase):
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

    def add(self, activity_id, day, seconds):
        start = datetime(2026, 6, day, 8, 0, tzinfo=timezone.utc)
        series = series_from_constant_speed(1000, 1000 / seconds)
        self.db.add(Activity(
            activity_id=str(activity_id),
            start_time=start,
            local_start_date=start.date(),
            distance=1000,
            duration=seconds,
            activity_type_id=self.running_id,
        ))
        self.db.commit()
        rows = []
        for index in range(series.sample_count):
            rows.append({
                "activity_id": activity_id,
                "timestamp": start + pd.to_timedelta(float(series.t[index]), unit="s"),
                "distance": float(series.dist[index]),
                "speed": float(series.speed[index]),
                "heart_rate": float(series.hr[index]),
                "altitude": 10,
                "latitude": 59.9,
                "longitude": 10.7,
            })
        self.storage.save_activity_details(rows)

    def test_failed_activity_marks_complete_with_errors(self):
        self.add(1, 1, 250)
        self.add(2, 2, 240)
        job = RecordIndexJob(job_id="job-1", status="RUNNING", processed=0, remaining=0, failed=0, started_at=datetime.utcnow())
        self.db.add(job)
        self.db.commit()

        original = __import__("app.services.records.record_index_service", fromlist=["process_activity"]).process_activity

        def flaky(db, storage, activity_id, **kwargs):
            if str(activity_id) == "2":
                raise RuntimeError("simulert feil")
            return original(db, storage, activity_id, **kwargs)

        with patch("app.services.records.record_index_service.process_activity", side_effect=flaky):
            _run_rebuild(self.db, self.storage, "job-1")
        job = self.db.get(RecordIndexJob, "job-1")
        self.assertEqual(job.status, "COMPLETE_WITH_ERRORS")
        self.assertEqual(job.failed, 1)
        self.assertEqual(job.processed, 1)
        self.assertIn("2", job.failed_activity_ids)
        self.assertEqual(job.error_categories.get("RuntimeError"), 1)

    def test_interrupted_job_is_marked(self):
        job = RecordIndexJob(job_id="job-2", status="RUNNING", processed=3, remaining=4, failed=0, started_at=datetime.utcnow())
        self.db.add(job)
        self.db.commit()
        marked = mark_interrupted_jobs(self.db)
        self.assertEqual(marked, 1)
        self.assertEqual(self.db.get(RecordIndexJob, "job-2").status, "INTERRUPTED")
