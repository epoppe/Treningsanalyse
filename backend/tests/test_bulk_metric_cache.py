"""Bulk skal aldri bruke en ID-basert verdi som kilde for historiske data."""

from datetime import datetime
import unittest
from unittest.mock import Mock, patch

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.cache.cache_manager import CacheManager
from app.database.models import Activity, ActivityLoadEstimate, ActivityType, Base, DailyTrainingLoad
from app.services.bulk_processor import BulkProcessor
from app.services.training_stress_service import TSS_VERSION


class BulkMetricCacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.activity = Activity(
            activity_id="42", activity_type=ActivityType(type_key="running"),
            start_time=datetime(2026, 1, 4, 12), duration=3600,
            average_heart_rate=144, lactate_threshold_heart_rate=180, epoc=190,
        )
        self.db.add(self.activity)
        self.db.commit()
        self.bulk = BulkProcessor(self.db, Mock())
        self.cache = CacheManager(use_redis=False)
        self.bulk.cache = self.bulk.power_service.cache = self.cache
        self.cache.set_power("42", {"average_power_watts": 999})
        self.cache.set_tss("42", 999)
        self.cache.set_tss("43", 111)

    async def test_threshold_and_algorithm_change_refresh_tss_only_once_per_revision(self):
        self.activity.training_stress_score = 190
        self.db.commit()
        self.assertEqual((await self.bulk.bulk_calculate_tss())["total"], 0)
        result = await self.bulk.bulk_calculate_tss(only_missing=False)
        self.assertEqual(result["calculated"], 1)
        self.assertEqual(self.activity.training_stress_score, 64)
        self.assertEqual(self.activity.legacy_training_stress_score, 190)
        self.assertEqual(self.activity.tss_algorithm_version, TSS_VERSION)
        self.assertIsNone(self.cache.get_tss("42"))
        self.assertEqual(self.cache.get_tss("43"), 111)
        self.assertIsNotNone(self.cache.get_power("42"))
        previous_hash = self.activity.tss_source_hash
        unchanged = await self.bulk.bulk_calculate_tss(only_missing=False)
        self.assertEqual(unchanged["cached"], 1)
        self.activity.lactate_threshold_heart_rate = 160
        self.db.commit()
        await self.bulk.bulk_calculate_tss(only_missing=False)
        self.assertNotEqual(self.activity.tss_source_hash, previous_hash)
        self.assertEqual(self.activity.training_stress_score, 81)
        self.assertEqual(self.db.query(DailyTrainingLoad).one().tss, 81)
        self.activity.tss_algorithm_version = "old"
        self.db.commit()
        await self.bulk.bulk_calculate_tss(only_missing=False)
        self.assertEqual(self.activity.tss_algorithm_version, TSS_VERSION)
        self.assertEqual(self.activity.legacy_training_stress_score, 190)
        history = self.db.query(ActivityLoadEstimate).order_by(ActivityLoadEstimate.id)
        self.assertEqual([row.value for row in history], [64, 81, 81])

    async def test_tss_zero_and_unknown_are_distinct(self):
        self.activity.lactate_threshold_heart_rate = None
        self.db.commit()
        result = await self.bulk.bulk_calculate_tss()
        self.assertEqual(result["unavailable"], 1)
        self.assertIsNone(self.activity.training_stress_score)
        self.activity.original_tss = 0
        self.db.commit()
        result = await self.bulk.bulk_calculate_tss()
        self.assertEqual(result["calculated"], 1)
        self.assertEqual(self.activity.training_stress_score, 0)
        self.assertEqual(self.activity.tss_method, "original_tss")

    async def test_rollback_keeps_cache_and_does_not_publish_revision(self):
        with patch.object(self.db, "commit", side_effect=RuntimeError("rollback")):
            with self.assertLogs("app.services.bulk_processor", "ERROR"):
                result = await self.bulk.bulk_calculate_tss()
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["calculated"], 0)
        self.assertIsNone(self.activity.training_stress_score)
        self.assertEqual(self.cache.get_tss("42"), 999)
        self.assertEqual(self.db.query(ActivityLoadEstimate).count(), 0)
        self.assertEqual(self.db.query(DailyTrainingLoad).count(), 0)

    async def test_power_requires_fit_preserves_history_and_invalidates_only_power(self):
        self.bulk.storage.get_activity_details.return_value = pd.DataFrame({
            "timestamp": range(12), "speed": 3.0,
        })
        self.activity.max_power = 600
        self.db.commit()
        with patch.object(self.db, "commit", wraps=self.db.commit) as commit:
            result = await self.bulk.bulk_calculate_power()
            commit.assert_called_once()
        self.assertEqual(result["calculated"], 1)
        self.assertIsNotNone(self.activity.average_power)
        self.assertNotEqual(self.activity.average_power, 999)
        self.assertEqual(self.activity.max_power, 600)
        self.assertIsNone(self.cache.get_power("42"))
        self.assertEqual(self.cache.get_tss("42"), 999)
        self.activity.average_power = 234
        self.db.commit()
        again = await self.bulk.bulk_calculate_power(only_missing=False)
        self.assertEqual(again["preserved"], 1)
        self.assertEqual(self.activity.average_power, 234)
