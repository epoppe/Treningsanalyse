"""Aktivitetslisten skal bruke lagrede sammendrag uten tunge detaljfelt."""

import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base
from app.dependencies import get_db
from app.routers import activities
from tests.sqlite_test_utils import make_memory_engine


class ActivityListPayloadTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        running = ActivityType(id=1, type_key="running", type_name="Løping")
        self.db.add(running)
        self.db.add(
            Activity(
                activity_id="with-details",
                activity_name="Morgenløp",
                start_time=datetime(2026, 6, 1, 8),
                duration=1800,
                distance=5000,
                average_power=240,
                avg_grade_adjusted_speed=3.1,
                total_ascent=42,
                temperature=11,
                activity_type_id=1,
                detailed_metrics={"samples": [{"t": 1}]},
                description="Skal ikke lastes i listen",
            )
        )
        self.db.commit()
        app = FastAPI()
        app.include_router(activities.router, prefix="/api")
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def test_list_and_new_omit_detailed_metrics(self):
        listed = self.client.get("/api/activities?limit=10").json()
        self.assertEqual(len(listed), 1)
        self.assertIsNone(listed[0].get("details"))
        self.assertEqual(listed[0]["averagePowerWatts"], 240)

        fresh = self.client.get("/api/activities/new?since=2026-06-01").json()
        self.assertEqual(len(fresh), 1)
        self.assertIsNone(fresh[0].get("details"))

    def test_bulk_force_refresh_does_not_read_fit_for_missing_power(self):
        start = datetime(2026, 1, 1, 8)
        self.db.add_all([
            Activity(
                activity_id=f"run-{index}",
                activity_name="Løp",
                start_time=start + timedelta(days=index),
                duration=1800,
                activity_type_id=1,
            )
            for index in range(101)
        ])
        self.db.commit()

        with patch.object(activities, "PowerService") as power_cls:
            response = self.client.get("/api/activities?force_refresh=true&limit=5000")

        self.assertEqual(response.status_code, 200)
        power_cls.assert_not_called()
        missing = [row for row in response.json() if row["activityId"] == "run-0"]
        self.assertEqual(len(missing), 1)
        self.assertIsNone(missing[0]["averagePowerWatts"])

    def test_date_range_includes_grade_adjusted_speed(self):
        rows = self.client.get(
            "/api/activities/date-range?start_date=2026-06-01&end_date=2026-06-01"
        ).json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["avgGradeAdjustedSpeed"], 3.1)
        self.assertEqual(rows[0]["totalAscent"], 42)
        self.assertEqual(rows[0]["temperature"], 11)
