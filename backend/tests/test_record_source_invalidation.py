"""Tester for innholdsbasert kildehash og idempotent rekordbehandling."""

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
from app.services.records.record_engine import source_hash
from app.services.records.record_index_service import process_activity
from app.services.records.record_math import series_from_constant_speed
from app.storage import DataStorage


def _frame(hr_mid=140.0, altitude_mid=10.0):
    series = series_from_constant_speed(1000, 4.0, dt=1.0, hr=140.0)
    rows = []
    start = datetime(2026, 3, 1, 8, 0, tzinfo=timezone.utc)
    for index in range(series.sample_count):
        rows.append({
            "activity_id": 1,
            "timestamp": start + pd.to_timedelta(float(series.t[index]), unit="s"),
            "distance": float(series.dist[index]),
            "speed": float(series.speed[index]),
            "heart_rate": hr_mid if index == series.sample_count // 2 else 140.0,
            "altitude": altitude_mid if index == series.sample_count // 2 else 10.0,
            "latitude": 59.9,
            "longitude": 10.7,
        })
    return pd.DataFrame(rows)


class SourceHashTests(unittest.TestCase):
    def test_mid_hr_change_changes_hash(self):
        first = source_hash(_frame(), 1000, activity_type="running")
        second = source_hash(_frame(hr_mid=155), 1000, activity_type="running")
        self.assertNotEqual(first, second)

    def test_altitude_change_changes_hash(self):
        first = source_hash(_frame(), 1000, activity_type="running")
        second = source_hash(_frame(altitude_mid=40), 1000, activity_type="running")
        self.assertNotEqual(first, second)

    def test_temperature_and_type_change_hash(self):
        frame = _frame()
        base = source_hash(frame, 1000, activity_type="running", temperature=8)
        self.assertNotEqual(base, source_hash(frame, 1000, activity_type="running", temperature=18))
        self.assertNotEqual(base, source_hash(frame, 1000, activity_type="trail_running", temperature=8))

    def test_column_order_and_nulls_are_stable(self):
        frame = _frame()
        shuffled = frame.loc[:, list(reversed(frame.columns))]
        self.assertEqual(
            source_hash(frame, 1000, activity_type="running"),
            source_hash(shuffled, 1000, activity_type="running"),
        )
        with_null = frame.copy()
        with_null.loc[0, "heart_rate"] = None
        again = with_null.copy()
        again.loc[0, "heart_rate"] = float("nan")
        self.assertEqual(
            source_hash(with_null, 1000, activity_type="running"),
            source_hash(again, 1000, activity_type="running"),
        )


class SourceInvalidationArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False)()
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))
        running = ActivityType(type_key="running", type_name="Loping")
        self.db.add(running)
        self.db.commit()
        start = datetime(2026, 3, 1, 8, 0, tzinfo=timezone.utc)
        self.db.add(Activity(
            activity_id="1",
            start_time=start,
            local_start_date=start.date(),
            distance=1000,
            duration=250,
            activity_type_id=running.id,
            temperature=8,
        ))
        self.db.commit()
        self.storage.save_activity_details(_frame().to_dict("records"))

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.tmpdir.cleanup()

    def test_identical_import_skips_full_recalculation(self):
        process_activity(self.db, self.storage, "1", historical=True)
        with patch("app.services.records.record_index_service.extract_activity_candidates") as mocked:
            again = process_activity(self.db, self.storage, "1", historical=True)
        self.assertTrue(again.get("idempotent"))
        mocked.assert_not_called()

    def test_algorithm_version_change_forces_processing(self):
        process_activity(self.db, self.storage, "1", historical=True)
        from app.database.models.records import RecordProcessingState
        state = self.db.get(RecordProcessingState, "1")
        state.algorithm_version = "records-v0"
        self.db.commit()
        again = process_activity(self.db, self.storage, "1", historical=True)
        self.assertFalse(again.get("idempotent"))

    def test_segment_approval_change_updates_record_status(self):
        from app.database.models.records import RecordCandidate
        from app.database.models.segment import Segment, SegmentEffort

        process_activity(self.db, self.storage, "1", historical=True)
        self.db.add(Segment(
            segment_id="seg-1",
            family_id="fam-1",
            name="Test",
            direction="FORWARD",
            distance_m=600,
            start_lat=59.9,
            start_lon=10.7,
            end_lat=59.91,
            end_lon=10.71,
            geometry_version=1,
        ))
        self.db.add(SegmentEffort(
            effort_id="eff-1",
            segment_id="seg-1",
            geometry_version=1,
            activity_id="1",
            passage_number=1,
            elapsed_seconds=180,
            actual_distance_m=600,
            approved=True,
            rankable=False,
            rejected=False,
        ))
        self.db.commit()
        changed = process_activity(self.db, self.storage, "1", historical=True)
        self.assertFalse(changed.get("idempotent"))
        candidate = self.db.query(RecordCandidate).filter(RecordCandidate.record_definition_id == "seg_seg-1_v1").one()
        self.assertEqual(candidate.quality_status, "REVIEW_REQUIRED")
        effort = self.db.get(SegmentEffort, "eff-1")
        effort.rankable = True
        self.db.commit()
        process_activity(self.db, self.storage, "1", historical=True)
        candidate = self.db.query(RecordCandidate).filter(RecordCandidate.record_definition_id == "seg_seg-1_v1").one()
        self.assertEqual(candidate.quality_status, "AUTO_ACCEPTED")
