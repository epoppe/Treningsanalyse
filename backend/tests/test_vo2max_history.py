"""VO2-grafen skal bruke detaljert VO2 max, også når avrundet verdi mangler."""

import unittest
from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base
from app.dependencies import get_db
from app.routers import analysis
from tests.sqlite_test_utils import make_memory_engine


class Vo2MaxHistoryTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.db.add(ActivityType(id=1, type_key="running", type_name="Løping"))
        self.db.add_all([
            Activity(
                activity_id="precise-only",
                activity_name="Detaljert",
                start_time=datetime(2026, 12, 20, 8),
                activity_type_id=1,
                vo2_max=None,
                vo2_max_precise=46.7,
            ),
            Activity(
                activity_id="both",
                activity_name="Begge",
                start_time=datetime(2026, 11, 18, 8),
                activity_type_id=1,
                vo2_max=45,
                vo2_max_precise=45.4,
            ),
        ])
        self.db.commit()
        app = FastAPI()
        app.include_router(analysis.router, prefix="/api/analysis")
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def test_history_uses_precise_value_and_keeps_precise_only_activities(self):
        response = self.client.get("/api/analysis/vo2max/history")
        self.assertEqual(response.status_code, 200)
        rows = {row["activity_id"]: row["vo2max"] for row in response.json()["vo2max_history"]}
        self.assertEqual(rows["precise-only"], 46.7)
        self.assertEqual(rows["both"], 45.4)
