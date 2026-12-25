"""Transaksjonssikker rekordoppdatering."""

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
from app.database.models.records import RecordAchievement, RecordCandidate, RecordHistory, RecordOverride
from app.services.records.record_index_service import apply_override, process_activity
from app.services.records.record_math import series_from_constant_speed
from app.services.records.record_query_service import _RESPONSE_CACHE, overview
from app.storage import DataStorage


def _store(storage, activity_id, series, start):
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
    storage.save_activity_details(rows)


class RecordTransactionTests(unittest.TestCase):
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
        start = datetime(2026, 4, day, 8, 0, tzinfo=timezone.utc)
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
        _store(self.storage, activity_id, series, start)

    def test_failure_before_history_rolls_back_candidates(self):
        self.add(1, 1, 250)
        process_activity(self.db, self.storage, "1", historical=True)
        before = self.db.query(RecordCandidate).count()
        history_before = self.db.query(RecordHistory).count()
        self.add(2, 2, 240)
        with patch("app.services.records.record_index_service.rebuild_history", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                process_activity(self.db, self.storage, "2", historical=False)
        self.db.expire_all()
        self.assertEqual(self.db.query(RecordCandidate).filter(RecordCandidate.activity_id == "2").count(), 0)
        self.assertEqual(self.db.query(RecordCandidate).count(), before)
        self.assertEqual(self.db.query(RecordHistory).count(), history_before)

    def test_manual_override_survives_recalculation(self):
        self.add(1, 1, 250)
        process_activity(self.db, self.storage, "1", historical=True)
        candidate = self.db.query(RecordCandidate).filter(RecordCandidate.record_definition_id == "dist_1000").one()
        candidate_id = candidate.candidate_id
        apply_override(self.db, candidate_id, "reject", "behold")
        process_activity(self.db, self.storage, "1", historical=True, force=True)
        override = self.db.query(RecordOverride).filter(RecordOverride.candidate_id == candidate_id, RecordOverride.active.is_(True)).one()
        self.assertEqual(override.action, "reject")
        self.assertEqual(override.comment, "behold")

    def test_failure_during_achievement_rolls_back(self):
        self.add(1, 1, 250)
        process_activity(self.db, self.storage, "1", historical=True)
        before_candidates = self.db.query(RecordCandidate).count()
        before_history = self.db.query(RecordHistory).count()
        before_events = self.db.query(RecordAchievement).count()
        self.add(2, 2, 240)
        with patch("app.services.records.record_index_service._add_achievement", side_effect=RuntimeError("event-boom")):
            with self.assertRaises(RuntimeError):
                process_activity(self.db, self.storage, "2", historical=False)
        self.db.expire_all()
        self.assertEqual(self.db.query(RecordCandidate).filter(RecordCandidate.activity_id == "2").count(), 0)
        self.assertEqual(self.db.query(RecordCandidate).count(), before_candidates)
        self.assertEqual(self.db.query(RecordHistory).count(), before_history)
        self.assertEqual(self.db.query(RecordAchievement).count(), before_events)

    def test_cache_invalidated_only_after_successful_commit(self):
        self.add(1, 1, 250)
        process_activity(self.db, self.storage, "1", historical=True)
        overview(self.db)
        self.assertTrue(_RESPONSE_CACHE)
        cached_keys = set(_RESPONSE_CACHE)
        self.add(2, 2, 240)
        with patch("app.services.records.record_index_service.rebuild_history", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                process_activity(self.db, self.storage, "2", historical=False)
        self.assertEqual(set(_RESPONSE_CACHE), cached_keys)
        process_activity(self.db, self.storage, "2", historical=False)
        self.assertFalse(_RESPONSE_CACHE)
