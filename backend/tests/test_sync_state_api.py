"""Admin-synkstatus skal ikke lekke per-aktivitet kildehash."""

import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import Base, SyncState
from app.dependencies import get_db
from app.routers import analysis
from tests.sqlite_test_utils import make_memory_engine


class SyncStateApiTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        app = FastAPI()
        app.include_router(analysis.router, prefix="/api/analysis")
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def test_sync_state_hides_activity_source_rows(self):
        self.db.add_all([
            SyncState(key="activities", meta={"overlap_days": 2}),
            SyncState(key="activity_source:42", meta={"source_hash": "abc", "timezone": "Europe/Oslo"}),
        ])
        self.db.commit()
        response = self.client.get("/api/analysis/sync-state")
        self.assertEqual(response.status_code, 200)
        keys = [row["key"] for row in response.json()]
        self.assertEqual(keys, ["activities"])
        self.assertNotIn("abc", response.text)
