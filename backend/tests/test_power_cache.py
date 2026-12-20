"""Regresjonstester for power fra FIT og historiske aktivitetsverdier."""

import unittest
from unittest.mock import Mock, patch

import pandas as pd
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.cache.cache_manager import CacheManager
from app.database.models import Activity, ActivityType, Base
from app.metrics.dependency_graph import METRIC_DEPENDENCIES, invalidate_plan_for_changed_inputs
from app.services.metric_provenance_service import ALGORITHM_VERSIONS
from app.services.power_service import PowerService


class PowerCacheTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.activity = Activity(
            activity_id="23", activity_type=ActivityType(type_key="running"),
            duration=12, distance=36, average_speed=3.0,
        )
        self.db.add(self.activity)
        self.db.commit()
        self.fit = pd.DataFrame({
            "timestamp": pd.date_range("2026-01-01", periods=12, freq="s"),
            "speed": 3.0, "grade": 0.0, "vertical_oscillation": 7.0, "stance_time": 225.0,
        })
        self.storage = Mock()
        self.storage.get_activity_details.return_value = self.fit
        self.service = PowerService(self.storage)
        self.service.cache = CacheManager(use_redis=False)
        self.service.running_power = Mock(wraps=self.service.running_power)

    def calculate(self, **kwargs):
        return self.service.calculate_activity_power(23, self.db, **kwargs)

    def test_same_input_hits_but_algorithm_and_activity_changes_miss(self):
        original = self.calculate()
        self.assertIsNotNone(original)
        self.fit["heart_rate"] = 155
        self.assertEqual(self.calculate(), original)
        self.assertEqual(self.service.running_power.call_count, 12)
        with patch.dict(ALGORITHM_VERSIONS, average_power="different-version"):
            self.calculate()
            self.assertEqual(self.service.running_power.call_count, 24)
            self.activity.duration = 13
            self.calculate()
            self.assertEqual(self.service.running_power.call_count, 36)

    def test_fit_changes_inside_run_miss_without_changing_row_count(self):
        previous = self.calculate()
        for column, value in (("speed", 3.4), ("grade", 0.9),
                              ("vertical_oscillation", 10.0), ("stance_time", 300.0)):
            with self.subTest(column=column):
                self.fit.loc[5, column] = value
                current = self.calculate()
                self.assertNotEqual(previous["average_power_watts"], current["average_power_watts"])
                previous = current

    def test_graph_controls_fingerprint_and_targeted_invalidation(self):
        for name in ("mass_kg", "activity_type_key", "fit_series"):
            plan = invalidate_plan_for_changed_inputs([name])
            self.assertEqual(plan["cache_types_to_invalidate"], ["power"])
            self.assertIn("avg_efficiency_factor", plan["metrics_to_recompute"])
        plan = invalidate_plan_for_changed_inputs(["lactate_threshold_heart_rate"])
        self.assertEqual(plan["cache_types_to_invalidate"], ["tss"])
        self.calculate()
        self.activity.lactate_threshold_heart_rate = 160
        self.calculate()
        self.assertEqual(self.service.running_power.call_count, 12)
        deps = METRIC_DEPENDENCIES["average_power"] | {"lactate_threshold_heart_rate"}
        with patch.dict(METRIC_DEPENDENCIES, average_power=deps):
            self.calculate()
            self.assertEqual(self.service.running_power.call_count, 24)
            self.activity.lactate_threshold_heart_rate = 180
            self.calculate()
            self.assertEqual(self.service.running_power.call_count, 36)

    def test_missing_fit_or_changed_sport_never_returns_previous_result(self):
        self.assertIsNotNone(self.calculate())
        self.storage.get_activity_details.return_value = None
        with self.assertRaises(HTTPException) as exc:
            self.calculate()
        self.assertEqual(exc.exception.status_code, 404)
        self.activity.activity_type.type_key = "cycling"
        self.assertIsNone(self.calculate())

    def test_weight_override_and_profile_changes_do_not_replace_history(self):
        light = self.calculate(mass_kg=55)
        self.assertIsNone(self.activity.average_power)
        normal = self.calculate()
        self.assertLess(light["average_power_watts"], normal["average_power_watts"])
        self.service.MASS = 85
        heavy = self.calculate()
        self.assertGreater(heavy["average_power_watts"], normal["average_power_watts"])
        self.assertEqual(self.activity.average_power, normal["average_power_watts"])
        self.assertEqual(self.activity.max_power, normal["max_power_watts"])
        self.assertEqual(self.activity.normalized_power, normal["average_power_watts"])

    def test_valid_cache_hit_fills_only_missing_fields_and_respects_rollback(self):
        self.activity.max_power = 555
        self.activity.normalized_power = 250
        self.db.commit()
        result = self.calculate(mass_kg=self.service.MASS)
        self.assertEqual(self.calculate(commit=False), result)
        self.assertEqual(self.service.running_power.call_count, 12)
        self.assertEqual(self.activity.average_power, result["average_power_watts"])
        self.assertEqual(self.activity.max_power, 555)
        self.assertEqual(self.activity.normalized_power, 250)
        self.db.rollback()
        self.assertIsNone(self.activity.average_power)

    def test_failed_commit_does_not_publish_or_report_persisted_power(self):
        with patch.object(self.db, "commit", side_effect=RuntimeError("rollback")):
            self.assertIsNone(self.calculate())
        self.assertIsNone(self.activity.average_power)
        self.assertEqual(self.service.cache.get_cache_stats()["memory"]["power_count"], 0)
