"""Én dashboardfeil skal ikke skjules som standardanbefaling."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


class DashboardFailureIsolationTests(unittest.TestCase):
    def tearDown(self):
        from app.main import app
        app.dependency_overrides.clear()

    def test_failed_today_does_not_invent_recommendation(self):
        from app.dependencies import get_data_storage, get_db
        from app.main import app

        def _db():
            yield MagicMock()

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_data_storage] = lambda: MagicMock()
        with patch("app.routers.dashboard.DashboardSnapshotService") as svc:
            svc.return_value.read_or_schedule.side_effect = RuntimeError("boom")
            client = TestClient(app)
            res = client.get("/api/dashboard/today")
        body = res.json()
        self.assertEqual(res.status_code, 500)
        self.assertEqual(body["code"], "COACHING_CALCULATION_FAILED")
        self.assertNotIn("workout_type", body)
