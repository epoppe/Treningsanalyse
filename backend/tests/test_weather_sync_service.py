"""Tester for WeatherSyncService (ekstrahert fra SyncService)."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pandas as pd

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

    def test_does_not_mix_frost_and_open_meteo_temperatures(self):
        result = WeatherSyncService.aggregate_weather_snapshots(
            [
                {"temperature": 4.0, "weather_source": "met_frost"},
                {"temperature": 12.0, "weather_source": "open_meteo"},
            ]
        )
        self.assertEqual(result["weather_source"], "met_frost")
        self.assertAlmostEqual(result["temperature"], 4.0)

    def test_rejects_sparse_sample_coverage(self):
        result = WeatherSyncService.aggregate_weather_snapshots(
            [{"temperature": 4.0, "weather_source": "met_frost"}],
            attempted_samples=4,
        )
        self.assertIsNone(result)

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

    def test_ignores_gps_outside_activity_window(self):
        start = datetime(2010, 12, 19, 10, 0, tzinfo=timezone.utc)
        frame = pd.DataFrame(
            {
                "timestamp": [
                    start - timedelta(days=400),
                    start + timedelta(minutes=5),
                    start + timedelta(minutes=40),
                    start + timedelta(days=300),
                ],
                "latitude": [10.0, 59.91, 59.92, 20.0],
                "longitude": [10.0, 10.75, 10.76, 20.0],
            }
        )
        sync = MagicMock()
        sync.storage.get_activity_details.return_value = frame
        service = WeatherSyncService(sync)
        activity = SimpleNamespace(
            activity_id="11128054",
            start_time=start,
            duration=3600,
            elapsed_duration=None,
            moving_duration=None,
        )
        points = service.build_weather_sample_points(activity)
        self.assertGreaterEqual(len(points), 2)
        self.assertTrue(all(59.9 <= point["latitude"] <= 60.0 for point in points))
        self.assertEqual(points[0]["target_time"], start)
        self.assertEqual(points[-1]["target_time"], start + timedelta(minutes=45))
        self.assertTrue(all(point["target_time"] <= start + timedelta(hours=1) for point in points))

    def test_skips_sample_when_nearest_gps_is_too_far_in_time(self):
        start = datetime(2024, 6, 1, 10, 0, tzinfo=timezone.utc)
        frame = pd.DataFrame(
            {
                "timestamp": [
                    start,
                    start + timedelta(minutes=50),
                ],
                "latitude": [59.91, 59.95],
                "longitude": [10.75, 10.80],
            }
        )
        sync = MagicMock()
        sync.storage.get_activity_details.return_value = frame
        service = WeatherSyncService(sync)
        service.activity_route_fingerprint = MagicMock(return_value=None)
        activity = SimpleNamespace(
            activity_id="gap-1",
            start_time=start,
            duration=3600,
            elapsed_duration=None,
            moving_duration=None,
        )
        points = service.build_weather_sample_points(activity)
        self.assertTrue(points)
        self.assertTrue(all(point["target_time"] != start + timedelta(minutes=30) for point in points))
        self.assertTrue(all(point["latitude"] in {59.91, 59.95} for point in points))

    def test_fingerprint_prefers_centroid_over_start(self):
        sync = MagicMock()
        sync.storage.get_activity_details.return_value = None
        service = WeatherSyncService(sync)
        route = SimpleNamespace(
            start_latitude=59.9,
            start_longitude=10.7,
            centroid_latitude=60.1,
            centroid_longitude=10.9,
        )
        service.activity_route_fingerprint = MagicMock(return_value=route)
        activity = SimpleNamespace(
            activity_id="fp-1",
            start_time=datetime(2024, 6, 1, 12, 0, tzinfo=timezone.utc),
        )
        points = service.build_weather_sample_points(activity)
        self.assertEqual(points[0]["latitude"], 60.1)
        self.assertEqual(points[0]["longitude"], 10.9)


class WeatherSampleFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_uses_open_meteo_when_frost_and_forecast_miss(self):
        sync = MagicMock()
        sync.frost_weather_service.enabled = True
        sync.frost_weather_service.get_weather_snapshot = AsyncMock(return_value=None)
        sync.weather_service.get_weather_snapshot = AsyncMock(return_value=None)
        sync.open_meteo_weather_service.get_weather_snapshot = AsyncMock(
            return_value={"temperature": 1.5, "weather_source": "open_meteo"}
        )
        service = WeatherSyncService(sync)
        snapshot = await service.get_weather_for_sample_point(
            target_time=datetime(2015, 3, 30, 8, 0, tzinfo=timezone.utc),
            latitude=60.7,
            longitude=8.95,
            altitude=None,
        )
        self.assertEqual(snapshot["weather_source"], "open_meteo")
        sync.open_meteo_weather_service.get_weather_snapshot.assert_awaited()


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

    async def test_open_meteo_source_is_treated_as_verified(self):
        self.service.get_weather_for_sample_point = AsyncMock(
            return_value={"temperature": 6.5, "weather_source": "open_meteo"}
        )
        changed = await self.service.sync_activity_weather_for_activity("wx-1")
        self.db.refresh(self.activity)
        self.assertTrue(changed)
        self.assertEqual(self.activity.temperature, 6.5)
        self.assertEqual(self.activity.weather_source, "open_meteo")

        self.service.get_weather_for_sample_point.reset_mock()
        changed = await self.service.sync_activity_weather_for_activity("wx-1")
        self.assertFalse(changed)
        self.service.get_weather_for_sample_point.assert_not_awaited()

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

    async def test_force_refresh_all_recomputes_verified_weather(self):
        self.activity.weather_source = "met_frost"
        self.activity.temperature = 1.0
        self.db.commit()
        result = await self.service.sync_activity_weather(
            datetime(2026, 5, 1, tzinfo=timezone.utc),
            datetime(2026, 5, 2, tzinfo=timezone.utc),
            force_refresh_all=True,
        )
        self.db.refresh(self.activity)
        self.assertEqual(result["updated_count"], 1)
        self.assertEqual(self.activity.temperature, 4.0)
        self.assertEqual(self.activity.weather_source, "met_frost")

    async def test_failed_force_refresh_clears_stale_verified_weather(self):
        self.activity.weather_source = "open_meteo"
        self.activity.temperature = 9.0
        self.activity.wind_speed = 2.0
        self.db.commit()
        self.service.get_weather_for_sample_point = AsyncMock(return_value=None)
        changed = await self.service.sync_activity_weather_for_activity("wx-1", force_refresh=True)
        self.db.refresh(self.activity)
        self.assertTrue(changed)
        self.assertIsNone(self.activity.weather_source)
        self.assertIsNone(self.activity.temperature)
        self.assertIsNone(self.activity.wind_speed)

    async def test_indoor_activity_does_not_get_outdoor_weather(self):
        indoor = ActivityType(type_key="treadmill_running", type_name="Treadmill")
        self.db.add(indoor)
        self.db.commit()
        self.activity.activity_type = indoor
        self.activity.temperature = None
        self.activity.weather_source = None
        self.db.commit()
        changed = await self.service.sync_activity_weather_for_activity("wx-1")
        self.assertFalse(changed)
        self.service.get_weather_for_sample_point.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
