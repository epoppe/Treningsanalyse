"""Valgfrie filtre på aktivitetslisten skal virke før paginering."""

import unittest
from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base
from app.dependencies import get_db
from app.routers import activities
from tests.sqlite_test_utils import make_memory_engine


class ActivityListFilterTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        running = ActivityType(id=1, type_key="running", type_name="Løping")
        cycling = ActivityType(id=2, type_key="cycling", type_name="Sykling")
        self.db.add_all([running, cycling])
        self.db.add_all([
            Activity(
                activity_id="run-new",
                activity_name="Morgenløp",
                start_time=datetime(2026, 6, 3, 8),
                distance=10000,
                duration=3000,
                activity_type_id=1,
            ),
            Activity(
                activity_id="run-old",
                activity_name="Kveldsløp",
                start_time=datetime(2026, 5, 1, 18),
                distance=12000,
                duration=3600,
                activity_type_id=1,
            ),
            Activity(
                activity_id="ride",
                activity_name="Sykkeløkt",
                start_time=datetime(2026, 6, 2, 9),
                distance=30000,
                duration=4000,
                activity_type_id=2,
            ),
        ])
        self.db.commit()
        app = FastAPI()
        app.include_router(activities.router, prefix="/api")
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def ids(self, query: str):
        response = self.client.get(f"/api/activities?{query}")
        self.assertEqual(response.status_code, 200)
        return [row["activityId"] for row in response.json()]

    def test_default_list_keeps_existing_order_and_pagination(self):
        self.assertEqual(self.ids("limit=2&offset=0"), ["run-new", "ride"])
        self.assertEqual(self.ids("limit=2&offset=2"), ["run-old"])

    def test_filters_apply_before_pagination(self):
        self.assertEqual(
            self.ids("running=true&q=løp&since=2026-05-01&until=2026-06-03&min_distance=9000&max_distance=11000&limit=1"),
            ["run-new"],
        )
        self.assertEqual(self.ids("running=true&exclude_activity_id=run-new&limit=25"), ["run-old"])

    def test_activity_ids_ignore_new_filters(self):
        self.assertEqual(self.ids("activity_ids=ride,run-old&running=true"), ["ride", "run-old"])
