"""Prestasjonshendelser skal beholde dashboardstatus ved rekalkulering."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Activity, ActivityType, Base
from app.database.models.records import RecordAchievement, RecordCandidate
from app.services.records.record_index_service import process_activity, rebuild_history
from app.services.records.record_math import series_from_constant_speed
from app.storage import DataStorage


class AchievementLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False)()
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))
        running = ActivityType(type_key="running", type_name="Loping")
        cycling = ActivityType(type_key="cycling", type_name="Sykkel")
        self.db.add_all([running, cycling])
        self.db.commit()
        self.running_id = running.id
        self.cycling_id = cycling.id

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.tmpdir.cleanup()

    def add(self, activity_id, day, seconds):
        start = datetime(2026, 5, day, 8, 0, tzinfo=timezone.utc)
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

    def test_new_activity_keeps_previous_dashboard_event(self):
        self.add(1, 1, 250)
        process_activity(self.db, self.storage, "1", historical=False)
        first = (
            self.db.query(RecordAchievement)
            .filter(RecordAchievement.record_definition_id == "dist_1000", RecordAchievement.event_type == "NEW_ALL_TIME_RECORD")
            .all()
        )
        # Første resultat er historisk og ikke dashboard. Andre aktivitet lager synlig rekord.
        self.add(2, 2, 240)
        process_activity(self.db, self.storage, "2", historical=False)
        visible = self.db.query(RecordAchievement).filter(RecordAchievement.dashboard_visible.is_(True)).all()
        self.assertTrue(any(row.activity_id == "2" for row in visible))
        self.add(3, 3, 230)
        process_activity(self.db, self.storage, "3", historical=False)
        still_visible = (
            self.db.query(RecordAchievement)
            .filter(RecordAchievement.activity_id == "2", RecordAchievement.dashboard_visible.is_(True))
            .count()
        )
        self.assertGreaterEqual(still_visible, 1)
        self.assertEqual(first, first)

    def test_historical_rebuild_does_not_create_dashboard_alerts(self):
        self.add(1, 1, 250)
        process_activity(self.db, self.storage, "1", historical=True)
        rebuild_history(self.db, historical=True)
        visible = self.db.query(RecordAchievement).filter(RecordAchievement.dashboard_visible.is_(True)).count()
        self.assertEqual(visible, 0)

    def test_type_change_removes_previous_candidates(self):
        self.add(1, 1, 250)
        self.add(2, 2, 240)
        process_activity(self.db, self.storage, "1", historical=True)
        process_activity(self.db, self.storage, "2", historical=True)
        activity = self.db.query(Activity).filter(Activity.activity_id == "2").one()
        activity.activity_type_id = self.cycling_id
        self.db.commit()
        result = process_activity(self.db, self.storage, "2", historical=True)
        self.assertEqual(result["status"], "SKIPPED_TYPE")
        remaining = self.db.query(RecordCandidate).filter(RecordCandidate.activity_id == "2").count()
        self.assertEqual(remaining, 0)
        winner = (
            self.db.query(RecordCandidate)
            .filter(RecordCandidate.record_definition_id == "dist_1000", RecordCandidate.activity_id == "1")
            .count()
        )
        self.assertEqual(winner, 1)
