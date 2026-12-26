"""Snapshot-nøkkel skal ikke være bare dagens dato."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.database.models.dashboard_snapshot import DashboardSnapshot
from app.services.dashboard_snapshot_service import DashboardSnapshotService


class DashboardSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.service = DashboardSnapshotService(self.db, None)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_matching_requires_data_version(self):
        self.db.add(
            DashboardSnapshot(
                snapshot_id="s1",
                profile_id="local",
                as_of_date=date.today(),
                calculated_at=datetime.now(timezone.utc),
                data_version="old",
                calculation_mode="preview",
                payload={"as_of": date.today().isoformat()},
                status="READY",
                generation=1,
            )
        )
        self.db.commit()
        self.assertIsNone(self.service.matching(date.today(), "preview", "new"))
        self.assertIsNotNone(self.service.matching(date.today(), "preview", "old"))

    def test_persist_snapshot_can_satisfy_preview_read(self):
        self.db.add(
            DashboardSnapshot(
                snapshot_id="s2",
                profile_id="local",
                as_of_date=date.today(),
                calculated_at=datetime.now(timezone.utc),
                data_version="v9",
                calculation_mode="persist",
                payload={"as_of": date.today().isoformat(), "persisted": True},
                status="READY",
                generation=1,
            )
        )
        self.db.commit()
        row = self.service.matching_any_mode(date.today(), "v9")
        self.assertEqual(row.calculation_mode, "persist")
