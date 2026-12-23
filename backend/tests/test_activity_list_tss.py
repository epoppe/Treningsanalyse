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

    def test_list_limit_above_1000_still_honors_limit_and_omits_details(self):
        self.db.add_all([
            Activity(
                activity_id=str(index),
                activity_name=f"Økt {index}",
                start_time=datetime(2026, 6, index, 8),
                detailed_metrics={"records": [{"heart_rate": 140}] * 20},
            )
            for index in range(1, 4)
        ])
        self.db.commit()
        response = self.client.get("/api/activities?limit=5000&offset=1")
        self.assertEqual(response.status_code, 200)
        rows = response.json()
        self.assertEqual([row["activityId"] for row in rows], ["2", "1"])
        self.assertTrue(all(row.get("details") is None for row in rows))

    def test_force_refresh_keeps_list_when_power_calculation_panics(self):
        from app.database.models import ActivityType

        activity_type = ActivityType(id=1, type_key="running")
        self.db.add(activity_type)
        self.db.add(Activity(
            activity_id="1001",
            activity_name="Rolig tur",
            start_time=datetime(2026, 6, 1, 8),
            activity_type_id=1,
            average_power=None,
        ))
        self.db.commit()

        class Panic(BaseException):
            pass

        def boom(*_args, **_kwargs):
            raise Panic("numpy capsule missing")

        from unittest.mock import patch
        with patch("app.routers.activities.PowerService.calculate_activity_power", side_effect=boom):
            response = self.client.get("/api/activities?force_refresh=true&limit=50")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["activityId"], "1001")
        self.assertIsNone(response.json()[0]["averagePowerWatts"])
