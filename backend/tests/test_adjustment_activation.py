"""Operativ miljøjustering når modeller er aktive, og null når de ikke er det."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Activity, ActivityType, Base
from app.services.adjustments.adjustment_service import _activation_status, activity_adjustment


def _snapshot(**overrides):
    snapshot = {
        "model_version": "test-temp+test-grade",
        "temperature_status": "ACTIVE",
        "grade_status": "ACTIVE",
        "combined_status": "ACTIVE",
        "temperature_model": {
            "best_speed": {
                "coefficient_bpm_per_c": 1.0,
                "observed_temperature_min": 0.0,
                "observed_temperature_max": 25.0,
            }
        },
        "grade_model": {
            "best_speed": {
                "coefficient_bpm_per_grade_pct": 2.0,
                "observed_grade_min": -2.0,
                "observed_grade_max": 8.0,
            }
        },
        "coverage": {"activity_days": 80, "steady_segments": 10, "with_documented_weather_source": 10},
        "combined_status": "ACTIVE",
    }
    snapshot.update(overrides)
    return snapshot


class AdjustmentActivationTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'test.db'}")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False)()
        running = ActivityType(type_key="running", type_name="Loping")
        self.db.add(running)
        self.db.commit()
        start = datetime(2026, 6, 1, 8, 0, tzinfo=timezone.utc)
        self.db.add(Activity(
            activity_id="11",
            start_time=start,
            local_start_date=start.date(),
            distance=10000,
            duration=3000,
            average_heart_rate=150,
            average_pace=300,
            temperature=15,
            weather_source="met_frost",
            total_ascent=50,
            activity_type_id=running.id,
        ))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.tmpdir.cleanup()

    def test_active_temperature_model_returns_number(self):
        result = activity_adjustment(self.db, "11", 10, adjustment_type="temperature", snapshot=_snapshot())
        self.assertAlmostEqual(result["adjusted_value"], 145.0)
        self.assertEqual(result["adjustment_type"], "temperature")
        self.assertIsNone(result["adjusted_pace_s_per_km"])
        self.assertTrue(result["personal_records_unchanged"])

    def test_active_grade_model_returns_number_without_temperature(self):
        activity = self.db.query(Activity).filter(Activity.activity_id == "11").one()
        activity.temperature = None
        activity.weather_source = None
        self.db.commit()
        result = activity_adjustment(self.db, "11", 10, adjustment_type="grade", snapshot=_snapshot())
        # 50 m / 10 km = 0.5 %, effekt 1.0 bpm
        self.assertAlmostEqual(result["adjusted_value"], 149.0)
        self.assertEqual(result["adjustment_type"], "grade")

    def test_combined_model_returns_number(self):
        result = activity_adjustment(self.db, "11", 10, adjustment_type="combined", snapshot=_snapshot())
        self.assertAlmostEqual(result["adjusted_value"], 144.0)

    def test_same_reference_conditions_give_zero_correction(self):
        activity = self.db.query(Activity).filter(Activity.activity_id == "11").one()
        activity.temperature = 10
        activity.total_ascent = 0
        self.db.commit()
        result = activity_adjustment(self.db, "11", 10, adjustment_type="combined", snapshot=_snapshot())
        self.assertAlmostEqual(result["adjustment_amount"], 0.0)
        self.assertAlmostEqual(result["adjusted_value"], 150.0)

    def test_inactive_model_returns_null_and_reason(self):
        snapshot = _snapshot(temperature_status="DIAGNOSTIC_ONLY", combined_status="DIAGNOSTIC_ONLY")
        result = activity_adjustment(self.db, "11", 10, adjustment_type="temperature", snapshot=snapshot)
        self.assertIsNone(result["adjusted_value"])
        self.assertIn("TEMPERATURE_MODEL_NOT_ACTIVE", result["exclusion_reasons"])

    def test_missing_temperature_blocks_temperature_not_grade(self):
        activity = self.db.query(Activity).filter(Activity.activity_id == "11").one()
        activity.temperature = None
        activity.weather_source = None
        self.db.commit()
        temp = activity_adjustment(self.db, "11", 10, adjustment_type="temperature", snapshot=_snapshot())
        grade = activity_adjustment(self.db, "11", 10, adjustment_type="grade", snapshot=_snapshot())
        self.assertIsNone(temp["adjusted_value"])
        self.assertIn("MISSING_TEMPERATURE", temp["exclusion_reasons"])
        self.assertIsNotNone(grade["adjusted_value"])

    def test_reference_outside_domain_is_rejected(self):
        result = activity_adjustment(self.db, "11", 40, adjustment_type="temperature", snapshot=_snapshot())
        self.assertIsNone(result["adjusted_value"])
        self.assertIn("REFERENCE_OUTSIDE_VALID_DOMAIN", result["exclusion_reasons"])

    def test_validated_model_is_not_active_without_domain(self):
        self.assertEqual(_activation_status("VALIDATED", 1.0, None, 20.0), "VALIDATED")
        self.assertEqual(_activation_status("VALIDATED", 1.0, 0.0, 20.0), "ACTIVE")
        self.assertEqual(_activation_status("DIAGNOSTIC_ONLY", 1.0, 0.0, 20.0), "DIAGNOSTIC_ONLY")

    def test_validated_but_inactive_model_returns_null(self):
        snapshot = _snapshot(temperature_status="VALIDATED", combined_status="VALIDATED")
        result = activity_adjustment(self.db, "11", 10, adjustment_type="temperature", snapshot=snapshot)
        self.assertIsNone(result["adjusted_value"])
        self.assertIn("TEMPERATURE_MODEL_NOT_ACTIVE", result["exclusion_reasons"])
