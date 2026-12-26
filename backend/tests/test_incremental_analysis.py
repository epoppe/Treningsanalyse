"""Dataversjon skal endres når relevante kilder endres."""

from __future__ import annotations

import unittest
from datetime import date, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base, HRV, Sleep
from app.database.models.activity import Activity
from app.services.dashboard_data_version import collect_versions


class IncrementalAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_new_activity_changes_activity_version(self):
        before = collect_versions(self.db)
        self.db.add(Activity(activity_id="9", start_time=datetime(2026, 12, 25, 8, 0, 0)))
        self.db.commit()
        after = collect_versions(self.db)
        self.assertNotEqual(before["activity_version"], after["activity_version"])
        self.assertNotEqual(before["data_version"], after["data_version"])

    def test_new_sleep_changes_health_version(self):
        before = collect_versions(self.db)
        self.db.add(Sleep(sleep_date=date(2026, 12, 25), sleep_score=80))
        self.db.commit()
        after = collect_versions(self.db)
        self.assertNotEqual(before["health_version"], after["health_version"])

    def test_new_hrv_changes_health_version(self):
        before = collect_versions(self.db)
        self.db.add(HRV(measurement_date=date(2026, 12, 25), rmssd=45))
        self.db.commit()
        after = collect_versions(self.db)
        self.assertNotEqual(before["health_version"], after["health_version"])

    def test_goal_version_is_not_only_today(self):
        versions = collect_versions(self.db)
        self.assertNotEqual(versions["data_version"], date.today().isoformat())
