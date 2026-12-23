"""Dashboard-snapshot skal gjenbrukes til aktivitetsgrunnlaget endres."""

import unittest
from datetime import date, datetime

from sqlalchemy.orm import Session

from app.database.models import Base, HRV, RestingHeartRate
from app.database.models.activity import Activity, AnalyticsSnapshot
from app.services.dashboard_snapshot_service import DashboardSnapshotService, plan_snapshot_key
from tests.sqlite_test_utils import make_memory_engine


class DashboardSnapshotTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.db.add(Activity(
            activity_id="1",
            activity_name="Rolig",
            start_time=datetime(2026, 12, 20, 8),
            duration=1800,
        ))
        self.db.commit()
        self.service = DashboardSnapshotService(self.db)

    def test_snapshot_is_reused_until_fingerprint_changes(self):
        key = plan_snapshot_key(date(2026, 12, 22), 5)
        fingerprint = self.service.fingerprint()
        body = {"status": "ok", "as_of": "2026-12-22"}
        self.service.put(key, fingerprint, body)

        self.assertEqual(self.service.get(key, fingerprint), body)
        self.assertEqual(self.db.query(AnalyticsSnapshot).filter_by(metric_key=key).count(), 1)

        self.db.add(Activity(
            activity_id="2",
            activity_name="Ny",
            start_time=datetime(2026, 12, 22, 7),
            duration=2400,
        ))
        self.db.commit()
        self.assertIsNone(self.service.get(key, self.service.fingerprint()))

    def test_hrv_change_invalidates_snapshot(self):
        key = plan_snapshot_key(date(2026, 12, 22), 5)
        fingerprint = self.service.fingerprint()
        self.service.put(key, fingerprint, {"status": "ok"})
        self.db.add(HRV(measurement_date=date(2026, 12, 22), rmssd=40))
        self.db.add(RestingHeartRate(measurement_date=date(2026, 12, 22), resting_heart_rate=48))
        self.db.commit()
        self.assertIsNone(self.service.get(key, self.service.fingerprint()))
