"""Regresjon og roundtrip for felles FIT-normalisering før Parquet."""

from __future__ import annotations

import math
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pandas as pd
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.dependencies import get_data_storage, get_garmin_client
from app.routers import activities
from app.layers.raw_access import materialize_fit_series_from_raw
from app.services.fit_record_normalizer import normalize_fit_records, normalize_timestamp
from app.services.sync_modules.fit_sync_service import FitSyncService
from app.storage import DataStorage


ACTIVITY_ID = 4242


def parsed_record(**overrides):
    record = {
        "timestamp": "2026-06-01T08:00:00",
        "position_lat": 59.91,
        "position_long": 10.75,
        "distance": 1250.5,
        "speed": 3.1,
        "enhanced_speed": 3.2,
        "heart_rate": 148,
        "cadence": 82,
        "temperature": 11,
        "altitude": 40,
        "enhanced_altitude": 41,
    }
    record.update(overrides)
    return record


def normalize(records):
    rows, diagnostics = normalize_fit_records(ACTIVITY_ID, {"records": records}, log_diagnostics=False)
    return rows, diagnostics


class FitRecordNormalizerTests(unittest.TestCase):
    def test_enhanced_speed_used_when_speed_missing(self):
        rows, _ = normalize([parsed_record(speed=None, enhanced_speed=3.4)])
        self.assertEqual(rows[0]["speed"], 3.4)

    def test_speed_used_when_enhanced_speed_missing(self):
        rows, _ = normalize([parsed_record(enhanced_speed=None, speed=2.8)])
        self.assertEqual(rows[0]["speed"], 2.8)

    def test_zero_enhanced_speed_is_preserved(self):
        rows, diagnostics = normalize([parsed_record(enhanced_speed=0.0, speed=3.5)])
        self.assertEqual(rows[0]["speed"], 0.0)
        self.assertEqual(diagnostics["enhanced_speed"], 1)

    def test_nan_enhanced_speed_falls_back_to_speed(self):
        rows, _ = normalize([parsed_record(enhanced_speed=math.nan, speed=3.3)])
        self.assertEqual(rows[0]["speed"], 3.3)

    def test_missing_speed_fields_stay_missing(self):
        rows, diagnostics = normalize([parsed_record(enhanced_speed=None, speed=None)])
        self.assertIsNone(rows[0]["speed"])
        self.assertEqual(diagnostics["missing_speed"], 1)

    def test_zero_altitude_is_preserved(self):
        rows, _ = normalize([parsed_record(enhanced_altitude=0.0, altitude=12.0)])
        self.assertEqual(rows[0]["altitude"], 0.0)

    def test_negative_altitude_is_preserved(self):
        rows, _ = normalize([parsed_record(enhanced_altitude=-4.5, altitude=1.0)])
        self.assertEqual(rows[0]["altitude"], -4.5)

    def test_negative_temperature_is_preserved(self):
        rows, _ = normalize([parsed_record(temperature=-7.5)])
        self.assertEqual(rows[0]["temperature"], -7.5)

    def test_missing_heart_rate_stays_missing(self):
        rows, diagnostics = normalize([parsed_record(heart_rate=None)])
        self.assertIsNone(rows[0]["heart_rate"])
        self.assertEqual(diagnostics["missing_heart_rate"], 1)

    def test_numeric_strings_are_parsed(self):
        rows, _ = normalize([
            parsed_record(
                enhanced_speed="3.25",
                distance="1500.0",
                heart_rate="151",
                temperature="-2",
                enhanced_altitude="-1.5",
            )
        ])
        self.assertEqual(rows[0]["speed"], 3.25)
        self.assertEqual(rows[0]["distance"], 1500.0)
        self.assertEqual(rows[0]["heart_rate"], 151.0)
        self.assertEqual(rows[0]["temperature"], -2.0)
        self.assertEqual(rows[0]["altitude"], -1.5)

    def test_invalid_numeric_values_become_missing(self):
        rows, _ = normalize([
            parsed_record(
                enhanced_speed="ikke-tall",
                speed=math.inf,
                distance="-nei",
                heart_rate=float("-inf"),
                cadence="x",
                temperature="varmt",
            )
        ])
        self.assertIsNone(rows[0]["speed"])
        self.assertIsNone(rows[0]["distance"])
        self.assertIsNone(rows[0]["heart_rate"])
        self.assertIsNone(rows[0]["cadence"])
        self.assertIsNone(rows[0]["temperature"])

    def test_invalid_timestamp_is_skipped_without_dropping_activity(self):
        rows, diagnostics = normalize([
            parsed_record(timestamp="ikke-tid"),
            parsed_record(timestamp="2026-06-01T08:00:01", distance=1260.0),
            parsed_record(timestamp=None),
        ])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["distance"], 1260.0)
        self.assertEqual(diagnostics["received"], 3)
        self.assertEqual(diagnostics["valid"], 1)
        self.assertEqual(diagnostics["rejected"], 2)

    def test_timezone_offsets_normalize_to_same_utc_instant(self):
        stamps = [
            "2026-06-01T10:00:00+02:00",
            "2026-06-01T08:00:00Z",
            "2026-06-01T04:00:00-04:00",
            datetime(2026, 6, 1, 8, 0, 0),
            datetime(2026, 6, 1, 10, 0, 0, tzinfo=timezone(timedelta(hours=2))),
        ]
        normalized = [normalize_timestamp(value) for value in stamps]
        expected = datetime(2026, 6, 1, 8, 0, 0, tzinfo=timezone.utc)
        self.assertTrue(all(value == expected for value in normalized))

    def test_already_converted_gps_is_not_converted_again(self):
        rows, _ = normalize([parsed_record(position_lat=59.9139, position_long=10.7522)])
        self.assertAlmostEqual(rows[0]["latitude"], 59.9139)
        self.assertAlmostEqual(rows[0]["longitude"], 10.7522)

    def test_semicircle_gps_is_converted_once(self):
        semicircle_lat = int(59.9139 / (180.0 / 2**31))
        semicircle_lon = int(10.7522 / (180.0 / 2**31))
        rows, _ = normalize([parsed_record(position_lat=semicircle_lat, position_long=semicircle_lon)])
        self.assertAlmostEqual(rows[0]["latitude"], 59.9139, places=4)
        self.assertAlmostEqual(rows[0]["longitude"], 10.7522, places=4)

    def test_distance_is_preserved_in_meters(self):
        rows, diagnostics = normalize([parsed_record(distance=10000.0)])
        self.assertEqual(rows[0]["distance"], 10000.0)
        self.assertEqual(diagnostics["missing_distance"], 0)

    def test_legacy_aliases_are_normalized(self):
        rows, diagnostics = normalize([
            {
                "time": "2026-06-01T08:00:00Z",
                "latitude": 59.91,
                "longitude": 10.75,
                "enhancedSpeed": 3.1,
                "heartrate": 142,
                "enhanced_distance": 115,
                "enhancedAltitude": -3.0,
            },
            {
                "record_timestamp": "2026-06-01T08:00:01Z",
                "enhancedDistance": 130.5,
                "hr": 0.0,
                "speed": 2.9,
                "altitude": 0.0,
            },
        ])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["speed"], 3.1)
        self.assertEqual(rows[0]["heart_rate"], 142.0)
        self.assertEqual(rows[0]["distance"], 115.0)
        self.assertEqual(rows[0]["altitude"], -3.0)
        self.assertEqual(rows[1]["heart_rate"], 0.0)
        self.assertEqual(rows[1]["distance"], 130.5)
        self.assertEqual(rows[1]["altitude"], 0.0)
        self.assertEqual(diagnostics["enhanced_speed"], 1)

    def test_canonical_zero_is_not_replaced_by_alias(self):
        rows, _ = normalize([
            parsed_record(enhanced_speed=0.0, enhancedSpeed=4.2, speed=3.5, heart_rate=0.0, heartrate=150)
        ])
        self.assertEqual(rows[0]["speed"], 0.0)
        self.assertEqual(rows[0]["heart_rate"], 0.0)

    def test_normalization_is_linear_for_twenty_thousand_records(self):
        records = [
            parsed_record(
                timestamp=datetime(2026, 6, 1, 8, 0, 0) + timedelta(seconds=index),
                distance=float(index),
            )
            for index in range(20000)
        ]
        started = time.perf_counter()
        rows, diagnostics = normalize(records)
        elapsed = time.perf_counter() - started
        self.assertEqual(len(rows), 20000)
        self.assertEqual(diagnostics["valid"], 20000)
        self.assertLess(elapsed, 5.0)
        print(f"fit-normalisering 20000 records: {elapsed:.4f}s")


class FitRecordStoragePathTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.storage = DataStorage(self.tmp.name)
        self.details = {
            "records": [
                parsed_record(timestamp="2026-06-01T10:00:00+02:00", enhanced_speed=0.0, speed=3.0, heart_rate=None),
                parsed_record(
                    timestamp="2026-06-01T08:00:01Z",
                    enhanced_speed=None,
                    speed=3.4,
                    distance=1260.25,
                    enhanced_altitude=-2.0,
                    temperature=-3.0,
                    heart_rate=149,
                ),
                parsed_record(timestamp="ugyldig"),
            ]
        }

    def _sync_records(self):
        service = FitSyncService(sync_service=Mock())
        return service._to_parquet_records(ACTIVITY_ID, self.details)

    def test_sync_and_activity_details_store_identical_records(self):
        sync_records = self._sync_records()
        garmin = Mock()
        garmin.get_activity_details = AsyncMock(return_value=b"fit")
        app = FastAPI()
        app.include_router(activities.router, prefix="/api")
        app.dependency_overrides[get_data_storage] = lambda: self.storage
        app.dependency_overrides[get_garmin_client] = lambda: garmin
        client = TestClient(app)

        with patch("app.services.sync_service.SyncService._parse_fit_data", return_value=self.details):
            response = client.get(f"/api/activities/{ACTIVITY_ID}/details")
        self.assertEqual(response.status_code, 200)

        endpoint_storage = DataStorage(str(Path(self.tmp.name) / "endpoint"))
        endpoint_storage.save_activity_details(
            normalize_fit_records(ACTIVITY_ID, self.details, log_diagnostics=False)[0],
            replace_activity_ids=[ACTIVITY_ID],
        )
        sync_storage = DataStorage(str(Path(self.tmp.name) / "sync"))
        sync_storage.save_activity_details(sync_records, replace_activity_ids=[ACTIVITY_ID])

        sync_frame = sync_storage.get_activity_details(ACTIVITY_ID)
        endpoint_frame = self.storage.get_activity_details(ACTIVITY_ID)
        self.assertIsNotNone(sync_frame)
        self.assertIsNotNone(endpoint_frame)
        self._assert_frames_equal(sync_frame, endpoint_frame)
        self.assertEqual(len(sync_records), 2)
        self.assertEqual(sync_records[0]["speed"], 0.0)
        self.assertIsNone(sync_records[0]["heart_rate"])
        self.assertEqual(sync_records[0]["distance"], 1250.5)

    def test_raw_materialization_preserves_legacy_aliases(self):
        saved = {}

        class FakeStorage:
            def get_activity_details(self, activity_id):
                return saved.get("frame")

            def save_activity_details(self, records, replace_activity_ids=None):
                saved["records"] = records
                saved["frame"] = pd.DataFrame(records)

        frame = materialize_fit_series_from_raw(
            ACTIVITY_ID,
            {
                "records": [
                    {
                        "timestamp": "2026-06-01T08:00:00Z",
                        "enhancedSpeed": 3.1,
                        "heartrate": 142,
                        "enhanced_distance": 115,
                    }
                ]
            },
            FakeStorage(),
        )
        self.assertIsNotNone(frame)
        self.assertEqual(saved["records"][0]["speed"], 3.1)
        self.assertEqual(saved["records"][0]["heart_rate"], 142.0)
        self.assertEqual(saved["records"][0]["distance"], 115.0)

    def test_parquet_roundtrip_preserves_values_and_utc(self):
        records, _ = normalize_fit_records(ACTIVITY_ID, self.details, log_diagnostics=False)
        self.storage.save_activity_details(records, replace_activity_ids=[ACTIVITY_ID])
        loaded = self.storage.get_activity_details(ACTIVITY_ID)
        self.assertIsNotNone(loaded)
        self.assertEqual(len(loaded), 2)

        expected_times = [
            datetime(2026, 6, 1, 8, 0, 0),
            datetime(2026, 6, 1, 8, 0, 1),
        ]
        loaded_times = [pd.Timestamp(value).to_pydatetime().replace(tzinfo=None) for value in loaded["timestamp"]]
        self.assertEqual(loaded_times, expected_times)
        self.assertEqual(list(loaded["speed"]), [0.0, 3.4])
        self.assertEqual(list(loaded["distance"]), [1250.5, 1260.25])
        self.assertEqual(list(loaded["altitude"]), [41.0, -2.0])
        self.assertTrue(pd.isna(loaded.iloc[0]["heart_rate"]))
        self.assertEqual(float(loaded.iloc[1]["heart_rate"]), 149.0)
        self.assertEqual(list(loaded["temperature"]), [11.0, -3.0])

    def _assert_frames_equal(self, left: pd.DataFrame, right: pd.DataFrame) -> None:
        columns = [
            "timestamp",
            "latitude",
            "longitude",
            "distance",
            "speed",
            "heart_rate",
            "cadence",
            "temperature",
            "altitude",
        ]
        self.assertEqual(len(left), len(right))
        for column in columns:
            left_values = list(left[column])
            right_values = list(right[column])
            for left_value, right_value in zip(left_values, right_values):
                if pd.isna(left_value) and pd.isna(right_value):
                    continue
                if column == "timestamp":
                    self.assertEqual(
                        pd.Timestamp(left_value).to_pydatetime().replace(tzinfo=None),
                        pd.Timestamp(right_value).to_pydatetime().replace(tzinfo=None),
                    )
                else:
                    self.assertEqual(float(left_value), float(right_value))
