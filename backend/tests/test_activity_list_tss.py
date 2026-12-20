"""Aktivitetslisten skal returnere sammenlignbar TSS, ikke EPOC."""

import unittest
from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import Activity, Base
from app.dependencies import get_db
from app.routers import activities
from tests.sqlite_test_utils import make_memory_engine


class ActivityListTssTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        app = FastAPI()
        app.include_router(activities.router, prefix="/api")
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def test_list_returns_comparable_tss_and_keeps_epoc_separate(self):
        self.db.add_all([
            Activity(
                activity_id="with-tss",
                activity_name="Tempo",
                start_time=datetime(2026, 6, 1, 8),
                duration=3600,
                intensity_factor=0.8,
                epoc=450,
                training_stress_score=600,
            ),
            Activity(
                activity_id="epoc-only",
                activity_name="Uten TSS",
                start_time=datetime(2026, 6, 2, 8),
                epoc=180,
                training_stress_score=180,
            ),
        ])
        self.db.commit()
        rows = {row["activityId"]: row for row in self.client.get("/api/activities").json()}
        self.assertEqual(rows["with-tss"]["trainingStressScore"], 64.0)
        self.assertEqual(rows["with-tss"]["epoc"], 450)
        self.assertIsNone(rows["epoc-only"]["trainingStressScore"])
        self.assertEqual(rows["epoc-only"]["epoc"], 180)
        fresh = {row["activityId"]: row for row in self.client.get("/api/activities/new?since=2026-06-01").json()}
        self.assertEqual(fresh["with-tss"]["trainingStressScore"], 64.0)
        self.assertIsNone(fresh["epoc-only"]["trainingStressScore"])
