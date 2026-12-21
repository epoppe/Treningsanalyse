"""Historisk intensitetsfordeling og sammenheng med senere løpsfremgang."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import tests.test_threshold_time_response as threshold_time_tests
from app.database.models import Activity
from app.services.load_speed_response_service import load_speed_response
from app.services.threshold_time_response_service import (
    summarize_intensity_distribution,
    threshold_time_response,
)
from app.services.threshold_time_service import calculate_threshold_time
from app.services.three_zone_intensity_service import calculate_three_zone_distribution

AS_OF = threshold_time_tests.AS_OF
LT2 = threshold_time_tests.LT2


class IntensityDistributionResponseTests(unittest.TestCase):
    def setUp(self):
        self.fixture = threshold_time_tests.ThresholdTimeResponseIntegrationTests(
            methodName="test_api_is_read_only_and_ignores_classification_flags"
        )
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.db = self.fixture.db
        self.storage = self.fixture.storage

    @property
    def next_id(self):
        return self.fixture.next_id

    @next_id.setter
    def next_id(self, value):
        self.fixture.next_id = value

    def seed_load_blocks(self, *args, **kwargs):
        return self.fixture.seed_load_blocks(*args, **kwargs)

    def add_lt2(self, *args, **kwargs):
        return self.fixture.add_lt2(*args, **kwargs)

    def add_run(self, *args, **kwargs):
        return self.fixture.add_run(*args, **kwargs)

    def store_series(self, *args, **kwargs):
        return self.fixture.store_series(*args, **kwargs)

    def payload(self, months=24):
        return self.fixture.payload(months)

    def store_heart_rates(self, activity_id, day, heart_rates):
        start = datetime.combine(day, datetime.min.time()).replace(hour=8, tzinfo=timezone.utc)
        rows = []
        for index, heart_rate in enumerate(heart_rates):
            rows.append(
                {
                    "activity_id": int(activity_id),
                    "timestamp": start + timedelta(seconds=index),
                    "heart_rate": heart_rate,
                    "speed": 3.0,
                }
            )
        self.storage.save_activity_details(rows, replace_activity_ids=[int(activity_id)])

    def intensity_block(self, payload, day):
        block = next(item for item in payload["blocks"] if item["load_start"] == day.isoformat())
        return block, block["intensity_distribution"]

    def test_time_weighted_share_uses_summed_seconds(self):
        blocks, load_ids = self.seed_load_blocks([1.0])
        first_id, day = load_ids[0]
        first = self.db.query(Activity).filter_by(activity_id=str(first_id)).one()
        first.duration = 1200
        second_id = self.next_id
        self.next_id += 1
        self.add_run(second_id, day, duration=4800, tss=10)
        self.db.commit()
        # 20 minutter med 100 % lav intensitet og 80 minutter med 50 % lav intensitet.
        self.store_heart_rates(first_id, day, [140] * 1201)
        mixed = [140] * 2400 + [150] * 2401
        self.store_heart_rates(second_id, day, mixed)
        payload = self.payload()
        _block, intensity = self.intensity_block(payload, day)
        self.assertTrue(intensity["valid"])
        self.assertAlmostEqual(intensity["low_intensity_seconds"], 1200.0 + 2400.0, places=3)
        self.assertAlmostEqual(intensity["valid_hr_seconds"], 6000.0, places=3)
        self.assertAlmostEqual(intensity["low_intensity_pct"], 60.0, places=4)
        self.assertNotAlmostEqual(intensity["low_intensity_pct"], 75.0, places=1)
        shares = intensity["low_intensity_pct"] + intensity["moderate_intensity_pct"] + intensity["high_intensity_pct"]
        self.assertAlmostEqual(shares, 100.0, places=4)

    def test_boundaries_at_lt1_and_lt2(self):
        _blocks, load_ids = self.seed_load_blocks([1.0])
        activity_id, day = load_ids[0]
        self.store_heart_rates(activity_id, day, [144] * 121)
        low_payload = self.payload()
        _block, low = self.intensity_block(low_payload, day)
        self.assertAlmostEqual(low["low_intensity_seconds"], 120.0)
        self.assertAlmostEqual(low["moderate_intensity_seconds"], 0.0)
        self.assertAlmostEqual(low["high_intensity_seconds"], 0.0)

        self.store_heart_rates(activity_id, day, [170] * 121)
        at_lt2 = self.payload()
        _block, moderate = self.intensity_block(at_lt2, day)
        self.assertAlmostEqual(moderate["low_intensity_seconds"], 0.0)
        self.assertAlmostEqual(moderate["moderate_intensity_seconds"], 120.0)
        self.assertAlmostEqual(moderate["high_intensity_seconds"], 0.0)

        self.store_heart_rates(activity_id, day, [171] * 121)
        above = self.payload()
        _block, high = self.intensity_block(above, day)
        self.assertAlmostEqual(high["high_intensity_seconds"], 120.0)
        self.assertAlmostEqual(high["moderate_intensity_seconds"], 0.0)

    def test_historical_threshold_change_uses_activity_date(self):
        blocks, load_ids = self.seed_load_blocks([1.5], lt2=False)
        block = blocks[0]
        self.add_lt2(datetime(2024, 1, 1, 8, tzinfo=timezone.utc), hr=170)
        later = block["load_start"] + timedelta(days=10)
        self.add_lt2(datetime.combine(later, datetime.min.time()).replace(tzinfo=timezone.utc), hr=190)
        first_id, first_day = load_ids[0]
        second_id = self.next_id
        self.next_id += 1
        self.add_run(second_id, later, duration=120, tss=10)
        self.db.commit()
        self.store_heart_rates(first_id, first_day, [160] * 121)
        self.store_heart_rates(second_id, later, [160] * 121)
        payload = self.payload()
        _summary, intensity = self.intensity_block(payload, block["load_start"])
        first = calculate_three_zone_distribution(self.storage.get_activity_details(first_id), 144.0, 170.0, 120)
        second = calculate_three_zone_distribution(self.storage.get_activity_details(second_id), 162.0, 190.0, 120)
        self.assertAlmostEqual(first["moderate_intensity_seconds"], 120.0)
        self.assertAlmostEqual(second["low_intensity_seconds"], 120.0)
        self.assertAlmostEqual(intensity["moderate_intensity_seconds"], 120.0)
        self.assertAlmostEqual(intensity["low_intensity_seconds"], 120.0)

    def test_missing_historical_lt2_and_missing_fit(self):
        _blocks, load_ids = self.seed_load_blocks([1.0, 2.0], lt2=False)
        activity_id, day = load_ids[0]
        self.store_heart_rates(activity_id, day, [140] * 121)
        payload = self.payload()
        measured = [block for block in payload["blocks"] if block["running_activity_count"]]
        self.assertTrue(measured)
        for block in measured:
            intensity = block["intensity_distribution"]
            self.assertFalse(intensity["valid"])
            self.assertIsNone(intensity["low_intensity_seconds"])
            self.assertIn("MISSING_HISTORICAL_LT2", intensity["quality_reasons"])
            self.assertFalse(block["threshold_time_valid"])
        missing_fit = next(block for block in payload["blocks"] if block["load_start"] == load_ids[1][1].isoformat())
        self.assertIn("MISSING_FIT_TIMESERIES", missing_fit["intensity_distribution"]["quality_reasons"])
        self.assertEqual(payload["intensity_distribution_response"]["valid_block_count"], 0)

    def test_missing_intensity_does_not_change_threshold_validity(self):
        _blocks, load_ids = self.seed_load_blocks([1.0])
        activity_id, day = load_ids[0]
        self.store_series(activity_id, 160, day=day)
        with patch(
            "app.services.threshold_time_response_service.calculate_three_zone_distribution",
            side_effect=RuntimeError("intensity failed"),
        ):
            payload = self.payload()
        block = next(item for item in payload["blocks"] if item["load_start"] == day.isoformat())
        self.assertTrue(block["threshold_time_valid"])
        self.assertFalse(block["intensity_distribution"]["valid"])
        self.assertIsNone(block["intensity_distribution"]["low_intensity_pct"])

    def test_insufficient_activity_coverage(self):
        _blocks, load_ids = self.seed_load_blocks([1.0])
        activity_id, day = load_ids[0]
        self.store_series(activity_id, 140, day=day)
        for _index in range(9):
            extra_id = self.next_id
            self.next_id += 1
            self.add_run(extra_id, day, duration=120, tss=5)
        self.db.commit()
        payload = self.payload()
        _block, intensity = self.intensity_block(payload, day)
        self.assertFalse(intensity["valid"])
        self.assertIn("INSUFFICIENT_ACTIVITY_COVERAGE", intensity["exclusion_reasons"])
        self.assertIn("INSUFFICIENT_DURATION_COVERAGE", intensity["exclusion_reasons"])

    def test_insufficient_duration_coverage(self):
        _blocks, load_ids = self.seed_load_blocks([2.0])
        short_id, short_day = load_ids[0]
        self.store_series(short_id, 140, day=short_day)
        missing_id = self.next_id
        self.next_id += 1
        self.add_run(missing_id, short_day, duration=4000, tss=5)
        self.db.commit()
        duration_payload = self.payload()
        _block, duration_intensity = self.intensity_block(duration_payload, short_day)
        self.assertFalse(duration_intensity["valid"])
        self.assertIn("INSUFFICIENT_DURATION_COVERAGE", duration_intensity["exclusion_reasons"])

    def test_insufficient_hr_coverage(self):
        _blocks, hr_ids = self.seed_load_blocks([3.0])
        hr_id, hr_day = hr_ids[0]
        rates = [140] * 80 + [None] * 41
        self.store_heart_rates(hr_id, hr_day, rates)
        hr_payload = self.payload()
        _block, hr_intensity = self.intensity_block(hr_payload, hr_day)
        self.assertFalse(hr_intensity["valid"])
        self.assertIn("INSUFFICIENT_HR_COVERAGE", hr_intensity["exclusion_reasons"])

    def _seed_intensity_blocks(self, changes, low_seconds):
        _blocks, load_ids = self.seed_load_blocks(changes)
        for index, (activity_id, day) in enumerate(load_ids):
            seconds = low_seconds[index]
            self.store_heart_rates(activity_id, day, [140] * seconds + [160] * (121 - seconds))
        return self.payload()

    def test_seven_valid_blocks_are_insufficient(self):
        payload = self._seed_intensity_blocks(
            [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5],
            [20, 30, 40, 50, 60, 70, 80],
        )
        response = payload["intensity_distribution_response"]
        self.assertEqual(response["valid_block_count"], 7)
        self.assertEqual(response["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_BLOCKS", response["quality_reasons"])

    def test_eight_valid_blocks_can_show_positive_association(self):
        payload = self._seed_intensity_blocks(
            [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0],
            [20, 30, 40, 50, 60, 70, 80, 90],
        )
        response = payload["intensity_distribution_response"]
        self.assertEqual(response["valid_block_count"], 8)
        self.assertEqual(response["status"], "VALID")
        self.assertGreater(response["correlation"]["spearman_rho"], 0)

    def test_missing_variation_in_low_intensity_share(self):
        payload = self._seed_intensity_blocks(
            [0.4, 0.8, 1.2, 1.6, 2.0, 2.4, 2.8, 3.2],
            [121, 121, 121, 121, 121, 121, 121, 121],
        )
        response = payload["intensity_distribution_response"]
        self.assertEqual(response["valid_block_count"], 8)
        self.assertEqual(response["status"], "INSUFFICIENT_DATA")
        self.assertIn("INSUFFICIENT_INTENSITY_LEVELS", response["quality_reasons"])

    def test_negative_association_and_unchanged_speed_and_threshold_time(self):
        changes = [4.0, 3.5, 3.0, 2.5, 2.0, 1.5, 1.0, 0.5]
        _blocks, load_ids = self.seed_load_blocks(changes)
        for index, (activity_id, day) in enumerate(load_ids):
            low_seconds = 20 + index * 10
            self.store_heart_rates(activity_id, day, [140] * low_seconds + [160] * (121 - low_seconds))
        payload = self.payload()
        base = load_speed_response(self.db, AS_OF, 24, 150.0)
        self.assertEqual(
            [block["speed_change_pct"] for block in payload["blocks"]],
            [block["speed_change_pct"] for block in base["blocks"]],
        )
        valid = [block for block in payload["blocks"] if block["threshold_time_valid"]]
        self.assertEqual(len(valid), 8)
        activity_id, day = load_ids[0]
        expected = calculate_threshold_time(self.storage.get_activity_details(activity_id), LT2, 120)
        measured = next(block for block in valid if block["load_start"] == day.isoformat())
        self.assertAlmostEqual(measured["near_lt2_time_seconds"], expected["near_lt2_time_seconds"])
        self.assertLess(payload["intensity_distribution_response"]["correlation"]["spearman_rho"], 0)
        self.assertEqual(payload["intensity_distribution_response"]["correlation"]["status"], "VALID")
        medians = payload["intensity_distribution_response"]
        self.assertIsNotNone(medians["median_low_intensity_pct"])
        self.assertIsNotNone(medians["median_moderate_intensity_pct"])
        self.assertIsNotNone(medians["median_high_intensity_pct"])

    def test_no_extra_fit_batch_reads(self):
        _blocks, load_ids = self.seed_load_blocks([1.0, 2.0])
        for activity_id, day in load_ids:
            self.store_series(activity_id, 140, day=day)
        map_calls = []
        original_map = self.storage.get_activity_details_map

        def _map(activity_ids):
            map_calls.append(list(activity_ids))
            return original_map(activity_ids)

        self.storage.get_activity_details_map = _map
        try:
            payload = self.payload()
        finally:
            self.storage.get_activity_details_map = original_map
        self.assertEqual(len(map_calls), 1)
        self.assertEqual(payload["fit_batch_reads"], 1)
        self.assertIn("intensity_distribution_response", payload)

    def test_unit_missing_measurement_is_not_zero(self):
        block = {
            "valid": True,
            "load_start": "2026-06-01",
            "load_end": "2026-06-28",
            "speed_change_pct": 1.5,
            "exclusion_reasons": [],
        }
        from app.database.models import Activity, ActivityType
        from sqlalchemy.orm import Session
        from app.database.models import Base
        from tests.sqlite_test_utils import make_memory_engine

        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        db = Session(engine)
        self.addCleanup(db.close)
        running = ActivityType(type_key="running", type_name="Running")
        db.add(running)
        db.commit()
        activity = Activity(
            activity_id="1",
            activity_name="1",
            start_time=datetime(2026, 6, 2, 8),
            local_start_date=date(2026, 6, 2),
            activity_type=running,
            duration=120,
            distance=1000,
        )
        db.add(activity)
        db.commit()
        measurements = {
            "1": {
                "duration_seconds": 120.0,
                "has_fit": False,
                "has_historical_lt2": True,
                "intensity_usable": False,
                "intensity_valid_hr_seconds": None,
                "low_intensity_seconds": None,
                "moderate_intensity_seconds": None,
                "high_intensity_seconds": None,
                "intensity_quality_flags": [],
            }
        }
        summary = summarize_intensity_distribution(block, [activity], measurements)
        self.assertIsNone(summary["low_intensity_seconds"])
        self.assertIsNone(summary["low_intensity_pct"])
        self.assertFalse(summary["valid"])


if __name__ == "__main__":
    unittest.main()
