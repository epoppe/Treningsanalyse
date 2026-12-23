"""Regresjonstester for detaljerte Garmin-stressmålinger (6A.1)."""

from __future__ import annotations

import math
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.database.models.stress import Stress
from app.database.models.sync_state import SyncState
from app.services.garmin_auth import GarminRateLimitError, GarminReauthRequiredError
from app.services.garmin_client import GarminClient
from app.services.stress_detail_coverage import build_stress_detail_coverage
from app.services.stress_detail_series import (
    build_detailed_stress_payload,
    local_calendar_date_for_timestamp,
    merge_detailed_stress_payloads,
)
from app.services.sync_modules.stress_sync_service import StressSyncService


def _series(day: date, levels, start_ms=None, step_ms=180_000):
    start = start_ms or int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp() * 1000)
    return [[start + i * step_ms, level] for i, level in enumerate(levels)]


class DetailedStressSeriesTests(unittest.TestCase):
    def test_normal_series_is_sorted_and_versioned(self):
        payload = build_detailed_stress_payload("2026-12-20", [[30, 24], [10, 18], [20, 42]])
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["timestamp_unit"], "epoch_ms")
        self.assertEqual(payload["samples"], [[10, 18], [20, 42], [30, 24]])
        self.assertEqual(payload["sample_count"], 3)
        self.assertEqual(payload["valid_sample_count"], 3)

    def test_preserves_zero_and_hundred(self):
        payload = build_detailed_stress_payload("2026-12-20", [[1_000, 0], [2_000, 100]])
        self.assertEqual([sample[1] for sample in payload["samples"]], [0, 100])
        self.assertEqual(payload["valid_sample_count"], 2)

    def test_preserves_negative_status_without_counting_as_valid(self):
        payload = build_detailed_stress_payload("2026-12-20", [[1_000, -1], [2_000, -2], [3_000, 18]])
        self.assertEqual(payload["negative_status_count"], 2)
        self.assertEqual(payload["valid_sample_count"], 1)
        self.assertEqual(payload["samples"][0][1], -1)

    def test_rejects_invalid_values(self):
        payload = build_detailed_stress_payload(
            "2026-12-20",
            [
                [1_000, 101],
                [2_000, math.nan],
                [3_000, math.inf],
                [None, 12],
                [-5, 12],
                [4_000, 33],
            ],
        )
        self.assertEqual(payload["samples"], [[4000, 33]])

    def test_empty_series_returns_none(self):
        self.assertIsNone(build_detailed_stress_payload("2026-12-20", []))
        self.assertIsNone(build_detailed_stress_payload("2026-12-20", None))

    def test_duplicate_timestamps_keep_valid_over_negative(self):
        payload = build_detailed_stress_payload("2026-12-20", [[5_000, -1], [5_000, 44], [5_000, -2]])
        self.assertEqual(payload["samples"], [[5000, 44]])
        self.assertGreaterEqual(payload["duplicate_conflict_count"], 1)

    def test_dst_timestamps_keep_original_epoch_ms(self):
        spring = int(datetime(2026, 3, 29, 1, 30, tzinfo=timezone.utc).timestamp() * 1000)
        autumn = int(datetime(2026, 10, 25, 1, 30, tzinfo=timezone.utc).timestamp() * 1000)
        payload = build_detailed_stress_payload("2026-03-29", [[spring, 22], [autumn, 18]])
        self.assertEqual(payload["samples"][0][0], spring)
        self.assertEqual(local_calendar_date_for_timestamp(spring).isoformat(), "2026-03-29")
        self.assertEqual(local_calendar_date_for_timestamp(autumn).isoformat(), "2026-10-25")

    def test_empty_incoming_does_not_replace_existing(self):
        existing = build_detailed_stress_payload("2026-12-20", [[1_000, 10], [181_000, 12]])
        merged = merge_detailed_stress_payloads(existing, None, "2026-12-20")
        self.assertEqual(merged["samples"], existing["samples"])


class FakeAuth:
    def __init__(self):
        self.is_authenticated = True
        self.connectapi_hook = None
        self.calls = []

    def connectapi(self, path, **kwargs):
        self.calls.append(path)
        return self.connectapi_hook(path, **kwargs)


class DetailedStressClientTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.client = GarminClient("user@example.com", "secret", self._tmp.name)
        self.auth = FakeAuth()
        self.client.auth = self.auth
        values = _series(date(2026, 6, 30), [10] * 10 + [40] * 5 + [60] * 2 + [90] + [-1])
        self.auth.connectapi_hook = lambda path, **kw: {
            "avgStressLevel": 28,
            "maxStressLevel": 90,
            "stressValuesArray": values,
        }

    def tearDown(self):
        self._tmp.cleanup()

    async def test_default_response_keeps_existing_aggregates_without_details(self):
        result = await self.client.get_stress_data(date(2026, 6, 30))
        self.assertEqual(result["stress_level"], 28)
        self.assertEqual(result["rest_time"], 30)
        self.assertEqual(result["low_stress_time"], 15)
        self.assertEqual(result["medium_stress_time"], 6)
        self.assertEqual(result["high_stress_time"], 3)
        self.assertEqual(result["stress_time"], 24)
        self.assertEqual(result["total_time"], 54)
        self.assertNotIn("detailed_stress_data", result)
        self.assertEqual(len(self.auth.calls), 1)

    async def test_include_details_uses_same_garmin_call(self):
        result = await self.client.get_stress_data(date(2026, 6, 30), include_details=True)
        self.assertEqual(result["stress_time"], 24)
        self.assertEqual(result["detailed_stress_data"]["sample_count"], 19)
        self.assertEqual(len(self.auth.calls), 1)

    async def test_compute_buckets_unchanged_for_unsorted_input(self):
        values = [[3_000, 90], [1_000, 10], [2_000, 40]]
        out = GarminClient._compute_stress_buckets("2026-06-30", {"avgStressLevel": 33, "stressValuesArray": values})
        self.assertEqual(
            set(out),
            {
                "date",
                "stress_level",
                "max_stress_level",
                "rest_time",
                "low_stress_time",
                "medium_stress_time",
                "high_stress_time",
                "stress_time",
                "total_time",
            },
        )


class DetailedStressSyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.garmin = MagicMock()
        self.sync = SimpleNamespace(db=self.db, garmin_client=self.garmin)
        self.service = StressSyncService(self.sync)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.tmpdir.cleanup()

    def _payload(self, day: date, levels=None):
        return build_detailed_stress_payload(day.isoformat(), _series(day, levels or [12, 18, 22, 30]))

    async def test_new_day_stores_aggregates_and_details(self):
        day = date(2026, 12, 20)
        details = self._payload(day)
        self.garmin.get_stress_data = AsyncMock(return_value={
            "stress_level": 20,
            "total_time": 12,
            "stress_time": 6,
            "rest_time": 6,
            "low_stress_time": 3,
            "medium_stress_time": 3,
            "high_stress_time": 0,
            "detailed_stress_data": details,
        })
        await self.service.sync_stress_data(
            datetime(2026, 12, 20, tzinfo=timezone.utc),
            datetime(2026, 12, 20, 23, 59, tzinfo=timezone.utc),
            force_refresh_recent=True,
        )
        row = self.db.query(Stress).filter_by(stress_date=day).one()
        self.assertEqual(row.stress_level, 20)
        self.assertEqual(row.detailed_stress_data["sample_count"], 4)
        self.garmin.get_stress_data.assert_awaited()
        self.assertTrue(self.garmin.get_stress_data.await_args.kwargs["include_details"])

    async def test_partial_day_can_be_completed_later(self):
        day = date.today()
        first = build_detailed_stress_payload(day.isoformat(), _series(day, [10, 12]))
        second = build_detailed_stress_payload(day.isoformat(), _series(day, [10, 12, 14, 16]))
        self.db.add(Stress(stress_date=day, stress_level=15, stress_time=60, rest_time=60, detailed_stress_data=first))
        self.db.commit()
        self.garmin.get_stress_data = AsyncMock(return_value={
            "stress_level": 15,
            "total_time": 12,
            "stress_time": 6,
            "rest_time": 6,
            "low_stress_time": 6,
            "medium_stress_time": 0,
            "high_stress_time": 0,
            "detailed_stress_data": second,
        })
        await self.service.sync_stress_data(
            datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc),
            datetime.combine(day, datetime.max.time(), tzinfo=timezone.utc),
            force_refresh_recent=True,
        )
        row = self.db.query(Stress).filter_by(stress_date=day).one()
        self.assertEqual(row.detailed_stress_data["sample_count"], 4)

    async def test_empty_response_does_not_overwrite_valid_details(self):
        day = date(2026, 12, 18)
        existing = build_detailed_stress_payload(day.isoformat(), _series(day, [21]))
        self.db.add(Stress(
            stress_date=day,
            stress_level=21,
            stress_time=120,
            rest_time=60,
            detailed_stress_data=existing,
        ))
        self.db.add(SyncState(key="stress", last_synced_date=date(2026, 12, 17)))
        self.db.commit()
        self.garmin.get_stress_data = AsyncMock(return_value=None)
        result = await self.service.backfill_detailed_stress(day, day)
        row = self.db.query(Stress).filter_by(stress_date=day).one()
        self.assertEqual(row.stress_level, 21)
        self.assertEqual(row.detailed_stress_data["samples"], existing["samples"])
        self.assertEqual(result["unavailable_days"], 1)

    async def test_historical_day_before_last_synced_and_before_2023(self):
        day = date(2021, 7, 8)
        self.db.add(Stress(stress_date=day, stress_level=30, stress_time=100, rest_time=50))
        self.db.add(SyncState(key="stress", last_synced_date=date(2026, 12, 22)))
        self.db.commit()
        details = self._payload(day)
        self.garmin.get_stress_data = AsyncMock(return_value={
            "stress_level": 30,
            "stress_time": 10,
            "rest_time": 5,
            "total_time": 15,
            "low_stress_time": 10,
            "medium_stress_time": 0,
            "high_stress_time": 0,
            "detailed_stress_data": details,
        })
        result = await self.service.backfill_detailed_stress(day, day)
        row = self.db.query(Stress).filter_by(stress_date=day).one()
        state = self.db.query(SyncState).filter_by(key="stress").one()
        self.assertEqual(result["updated_days"], 1)
        self.assertEqual(row.detailed_stress_data["sample_count"], 4)
        self.assertEqual(state.last_synced_date, date(2026, 12, 22))
        self.assertEqual(row.stress_time, 100)

    async def test_repeated_backfill_is_idempotent(self):
        day = date(2022, 5, 1)
        details = self._payload(day)
        self.garmin.get_stress_data = AsyncMock(return_value={"detailed_stress_data": details})
        first = await self.service.backfill_detailed_stress(day, day)
        second = await self.service.backfill_detailed_stress(day, day)
        rows = self.db.query(Stress).filter_by(stress_date=day).all()
        self.assertEqual(len(rows), 1)
        self.assertEqual(first["updated_days"], 1)
        self.assertEqual(second["examined_days"], 0)

    async def test_interrupted_backfill_resumes_remaining_days(self):
        first = date(2022, 5, 1)
        second = date(2022, 5, 2)
        self.garmin.get_stress_data = AsyncMock(side_effect=[
            {"detailed_stress_data": self._payload(first)},
            GarminRateLimitError("429"),
        ])
        interrupted = await self.service.backfill_detailed_stress(first, second)
        self.assertEqual(interrupted["stopped_reason"], "rate_limit")
        self.garmin.get_stress_data = AsyncMock(return_value={"detailed_stress_data": self._payload(second)})
        resumed = await self.service.backfill_detailed_stress(first, second)
        self.assertEqual(resumed["updated_days"], 1)
        self.assertEqual(self.db.query(Stress).count(), 2)

    async def test_auth_error_stops_backfill(self):
        self.garmin.get_stress_data = AsyncMock(side_effect=GarminReauthRequiredError("auth"))
        result = await self.service.backfill_detailed_stress(date(2022, 5, 1), date(2022, 5, 2))
        self.assertEqual(result["stopped_reason"], "auth")
        self.assertEqual(result["examined_days"], 1)

    async def test_rate_limit_does_not_mark_missing(self):
        day = date(2022, 5, 3)
        self.garmin.get_stress_data = AsyncMock(side_effect=GarminRateLimitError("429"))
        await self.service.backfill_detailed_stress(day, day)
        from app.database.models.health_data_missing import HealthDataMissing
        self.assertEqual(self.db.query(HealthDataMissing).count(), 0)

    def test_coverage_counts_missing_details(self):
        day = date(2024, 1, 2)
        self.db.add(Stress(stress_date=day, stress_level=18, stress_time=10, rest_time=10))
        self.db.add(Stress(
            stress_date=day + timedelta(days=1),
            stress_level=20,
            stress_time=10,
            rest_time=10,
            detailed_stress_data=self._payload(day + timedelta(days=1)),
        ))
        self.db.commit()
        coverage = build_stress_detail_coverage(self.db)
        self.assertEqual(coverage["days_with_stress_summary"], 2)
        self.assertEqual(coverage["days_with_detailed_stress"], 1)
        self.assertEqual(coverage["days_missing_detailed_stress"], 1)
        self.assertEqual(coverage["detailed_day_coverage_pct"], 50.0)


if __name__ == "__main__":
    unittest.main()
