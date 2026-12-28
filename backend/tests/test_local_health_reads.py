"""Vanlige helselesinger skal være lokale og ikke starte Garmin-kall."""

from __future__ import annotations

import unittest
from datetime import date
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.models import Base, BodyBattery, RestingHeartRate, Sleep, Stress
from app.dependencies import get_db, get_garmin_client
from app.main import app
from app.services.today_payload import compose_today_payload


class LocalHealthReadTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.garmin = MagicMock()

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_garmin_client] = lambda: self.garmin
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.db.close()

    def test_body_battery_range_reads_local_zero_and_skips_garmin(self):
        self.db.add(BodyBattery(date=date(2026, 12, 20), max_body_battery=0, min_body_battery=0))
        self.db.commit()
        res = self.client.get(
            "/api/health/body-battery/range",
            params={"start_date": "2026-12-20", "end_date": "2026-12-21"},
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(len(body), 1)
        self.assertEqual(body[0]["max_body_battery"], 0)
        self.garmin.get_body_battery_range.assert_not_called()
        self.garmin.get_body_battery_data.assert_not_called()

    def test_stress_range_keeps_valid_zero_minutes(self):
        self.db.add(Stress(stress_date=date(2026, 12, 20), stress_level=0, total_time=0, stress_time=0, rest_time=120))
        self.db.commit()
        res = self.client.get(
            "/api/health/stress/range",
            params={"start_date": "2026-12-20", "end_date": "2026-12-20"},
        )
        self.assertEqual(res.status_code, 200)
        row = res.json()[0]
        self.assertEqual(row["stress_level"], 0)
        self.assertEqual(row["total_time"], 0)
        self.assertEqual(row["stress_time"], 0)
        self.assertEqual(row["rest_time"], 2)
        self.garmin.get_stress_data.assert_not_called()

    def test_single_day_sleep_is_local_and_missing_is_404(self):
        self.db.add(Sleep(sleep_date=date(2026, 12, 20), total_sleep_time=0, overall_score=None))
        self.db.commit()
        found = self.client.get("/api/health/sleep/2026-12-20")
        missing = self.client.get("/api/health/sleep/2026-12-21")
        self.assertEqual(found.status_code, 200)
        self.assertEqual(found.json()["total_sleep"], 0)
        self.assertIsNone(found.json()["overall_score"])
        self.assertEqual(missing.status_code, 404)
        self.garmin.get_sleep_data.assert_not_called()

    def test_legacy_garmin_reads_use_local_store(self):
        self.db.add(RestingHeartRate(measurement_date=date(2026, 12, 20), resting_heart_rate=48))
        self.db.commit()
        heart = self.client.get("/api/heart-rate", params={"date": "2026-12-20"})
        resting = self.client.get("/api/resting-heart-rate/2026-12-20")
        status = self.client.get("/api/training-status", params={"days": 7})
        overview = self.client.get("/api/all", params={"days": 7})
        self.assertEqual(heart.status_code, 200)
        self.assertEqual(heart.json()["source"], "local")
        self.assertEqual(heart.json()["heart_rate"]["resting_heart_rate"], 48)
        self.assertEqual(resting.status_code, 200)
        self.assertEqual(resting.json()["resting_heart_rate"], 48)
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["source"], "local")
        self.assertEqual(overview.status_code, 200)
        self.assertEqual(overview.json()["source"], "local")
        self.garmin.get_training_status.assert_not_called()
        self.garmin.get_resting_heart_rate_data.assert_not_called()

    def test_analysis_body_battery_does_not_construct_live_client(self):
        self.db.add(BodyBattery(date=date(2026, 12, 20), max_body_battery=71))
        self.db.commit()
        res = self.client.get(
            "/api/analysis/body-battery",
            params={"start_date": "2026-12-20", "end_date": "2026-12-20"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["total_records"], 1)
        self.assertEqual(res.json()["body_battery_data"][0]["max_body_battery"], 71)


class ModuleBoundaryTests(unittest.TestCase):
    def test_services_do_not_import_http_routers(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[1] / "app" / "services"
        offenders = []
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if "routers" in text and ("from ..routers" in text or "from app.routers" in text or "import routers" in text):
                offenders.append(str(path.relative_to(root)))
        self.assertEqual(offenders, [])

    def test_today_payload_keeps_non_ok_brief(self):
        brief = {"status": "pending", "date": "2026-12-20"}
        self.assertEqual(compose_today_payload(brief), brief)
