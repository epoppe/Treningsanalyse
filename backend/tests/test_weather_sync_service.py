"""Tester for WeatherSyncService (ekstrahert fra SyncService)."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base
from app.database.models.sync_state import SyncState
from app.services.sync_modules.weather_sync_service import WeatherSyncService
from tests.sqlite_test_utils import make_memory_engine


class AggregateWeatherSnapshotsTests(unittest.TestCase):
    def test_empty(self):
        self.assertIsNone(WeatherSyncService.aggregate_weather_snapshots([]))

    def test_averages_numeric_fields(self):
        result = WeatherSyncService.aggregate_weather_snapshots(
            [
                {
                    "temperature": 10.0,
                    "wind_speed": 2.0,
                    "humidity": 40.0,
                    "wind_direction": 0.0,
                    "weather_condition": "clear",
                },
                {
                    "temperature": 20.0,
                    "wind_speed": 4.0,
                    "humidity": 60.0,
                    "wind_direction": 90.0,
                    "weather_condition": "clear",
                },
            ]
        )
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result["temperature"], 15.0)
        self.assertAlmostEqual(result["wind_speed"], 3.0)
        self.assertAlmostEqual(result["humidity"], 50.0)
        self.assertEqual(result["weather_condition"], "clear")
        # Vindretning 0° og 90° → ~45°
        self.assertAlmostEqual(result["wind_direction"], 45.0, places=1)

    def test_keeps_verified_weather_source(self):
        result = WeatherSyncService.aggregate_weather_snapshots(
            [
                {"temperature": 3.0, "weather_source": "met_frost"},
                {"temperature": 5.0, "weather_source": "met_frost"},
            ]
        )
        self.assertEqual(result["weather_source"], "met_frost")
        self.assertAlmostEqual(result["temperature"], 4.0)

    def test_wind_only_snapshot_does_not_mark_temperature_source(self):
        result = WeatherSyncService.aggregate_weather_snapshots(
            [{"wind_speed": 3.0, "weather_source": "met_frost", "temperature": None}]
        )
        self.assertEqual(result["wind_speed"], 3.0)
        self.assertNotIn("temperature", result)
        self.assertNotIn("weather_source", result)


class WeatherAltitudeTests(unittest.TestCase):
    def test_average_elevation(self):
        sync = MagicMock()
        service = WeatherSyncService(sync)
        activity = SimpleNamespace(min_elevation=100.0, max_elevation=200.0)
        self.assertEqual(service.activity_weather_altitude(activity), 150.0)

    def test_missing_elevation(self):
        sync = MagicMock()
        service = WeatherSyncService(sync)
        activity = SimpleNamespace(min_elevation=None, max_elevation=None)
        self.assertIsNone(service.activity_weather_altitude(activity))


class BuildSamplePointsFallbackTests(unittest.TestCase):
    def test_route_fingerprint_fallback(self):
        sync = MagicMock()
        sync.storage.get_activity_details.return_value = None
        service = WeatherSyncService(sync)
        route = SimpleNamespace(
            start_latitude=59.9,
            start_longitude=10.7,
            centroid_latitude=None,
            centroid_longitude=None,
        )
        service.activity_route_fingerprint = MagicMock(return_value=route)
        activity = SimpleNamespace(
            activity_id="1",
            start_time=datetime(2024, 6, 1, 12, 0, tzinfo=timezone.utc),
        )
        points = service.build_weather_sample_points(activity)
        self.assertEqual(len(points), 1)
        self.assertEqual(points[0]["latitude"], 59.9)
        self.assertEqual(points[0]["longitude"], 10.7)


class WeatherSyncSourceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        running = ActivityType(type_key="running", type_name="Running")
        self.db.add(running)
        self.db.commit()
        self.activity = Activity(
            activity_id="wx-1",
            activity_name="wx-1",
            start_time=datetime(2026, 5, 1, 8, 0),
            local_start_date=date(2026, 5, 1),
            activity_type=running,
            duration=3000,
            distance=10000,
            temperature=18.0,
            weather_condition="garmin_list",
        )
        self.db.add(self.activity)
        self.db.add(SyncState(key="activity_weather", last_synced_date=date(2026, 6, 1)))
        self.db.commit()
        sync = MagicMock()
        sync.db = self.db
        self.service = WeatherSyncService(sync)
        self.service.build_weather_sample_points = MagicMock(
            return_value=[{"target_time": self.activity.start_time, "latitude": 59.9, "longitude": 10.7}]
        )
        self.service.get_weather_for_sample_point = AsyncMock(
            return_value={"temperature": 4.0, "weather_source": "met_frost", "weather_condition": "clear"}
        )

    async def test_garmin_temperature_is_replaced_by_frost(self):
        changed = await self.service.sync_activity_weather_for_activity("wx-1")
        self.db.refresh(self.activity)
        self.assertTrue(changed)
        self.assertEqual(self.activity.temperature, 4.0)
        self.assertEqual(self.activity.weather_source, "met_frost")
        self.service.get_weather_for_sample_point.assert_awaited()

    async def test_verified_weather_source_skips_refetch(self):
        self.activity.weather_source = "met_frost"
        self.activity.temperature = 4.0
        self.db.commit()
        changed = await self.service.sync_activity_weather_for_activity("wx-1")
        self.assertFalse(changed)
        self.service.get_weather_for_sample_point.assert_not_awaited()

    async def test_wind_without_air_temperature_keeps_garmin_value_unverified(self):
        self.service.get_weather_for_sample_point = AsyncMock(
            return_value={"temperature": None, "wind_speed": 3.5, "weather_source": "met_frost"}
        )
        changed = await self.service.sync_activity_weather_for_activity("wx-1")
        self.db.refresh(self.activity)
        self.assertTrue(changed)
        self.assertEqual(self.activity.temperature, 18.0)
        self.assertIsNone(self.activity.weather_source)
        self.assertEqual(self.activity.wind_speed, 3.5)

        self.service.get_weather_for_sample_point.reset_mock()
        await self.service.sync_activity_weather_for_activity("wx-1")
        self.service.get_weather_for_sample_point.assert_awaited()

    async def test_period_sync_fetches_missing_source_after_previous_sync(self):
        result = await self.service.sync_activity_weather(
            datetime(2026, 5, 1, tzinfo=timezone.utc),
            datetime(2026, 5, 2, tzinfo=timezone.utc),
        )
        self.db.refresh(self.activity)
        self.assertEqual(result["updated_count"], 1)
        self.assertEqual(self.activity.temperature, 4.0)
        self.assertEqual(self.activity.weather_source, "met_frost")


if __name__ == "__main__":
    unittest.main()
