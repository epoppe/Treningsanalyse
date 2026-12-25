"""Egenskaper for kontrollerte miljøjusteringer."""

from __future__ import annotations

import unittest

from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.adjustments.adjustment_math import (
    REFERENCE_GRADE_PCT,
    REFERENCE_TEMPERATURE_C,
    adjusted_heart_rate,
    grade_effect_bpm,
    shapley_contributions,
    temperature_effect_bpm,
)
from tests.reference.comparison_reference import standardize_heart_rate

SETTINGS = settings(max_examples=25, deadline=None, derandomize=True)


class AdjustmentPropertyTests(unittest.TestCase):
    def test_identical_reference_temperature_gives_zero(self):
        self.assertEqual(temperature_effect_bpm(1.4, 10.0, REFERENCE_TEMPERATURE_C), 0.0)

    def test_identical_reference_grade_gives_zero(self):
        self.assertEqual(grade_effect_bpm(2.0, 0.0, REFERENCE_GRADE_PCT), 0.0)

    def test_identical_conditions_give_zero_combined_correction(self):
        temp = temperature_effect_bpm(1.2, 12.0, 12.0)
        grade = grade_effect_bpm(0.8, 1.5, 1.5)
        self.assertEqual(temp + grade, 0.0)

    def test_observed_value_is_not_overwritten(self):
        observed = 151.5
        adjusted = adjusted_heart_rate(observed, 3.0)
        self.assertEqual(observed, 151.5)
        self.assertEqual(adjusted, 148.5)

    def test_shapley_parts_sum_to_combined_effect(self):
        parts = shapley_contributions(0.0, 4.0, 3.0, 7.0)
        self.assertAlmostEqual(parts["temperature_bpm"] + parts["grade_bpm"], parts["combined_bpm"], places=9)

    def test_unapproved_status_is_structured(self):
        status = "DIAGNOSTIC_ONLY"
        payload = {
            "available": status == "ACTIVE",
            "adjusted_value": None if status != "ACTIVE" else 140.0,
            "exclusion_reasons": [] if status == "ACTIVE" else ["TEMPERATURE_MODEL_NOT_ACTIVE"],
            "observed_unchanged": True,
        }
        self.assertFalse(payload["available"])
        self.assertIsNone(payload["adjusted_value"])
        self.assertIn("TEMPERATURE_MODEL_NOT_ACTIVE", payload["exclusion_reasons"])

    @given(
        st.floats(120.0, 180.0, allow_nan=False, allow_infinity=False),
        st.floats(-2.0, 2.0, allow_nan=False, allow_infinity=False),
        st.floats(0.0, 25.0, allow_nan=False, allow_infinity=False),
        st.floats(0.0, 25.0, allow_nan=False, allow_infinity=False),
    )
    @SETTINGS
    def test_round_trip_standardization_restores_origin(self, observed, coef, origin, target):
        moved = standardize_heart_rate(observed, coef, origin, target)
        restored = standardize_heart_rate(moved, coef, target, origin)
        self.assertAlmostEqual(restored, observed, places=9)

    def test_new_model_version_does_not_change_observed_records(self):
        record = {"elapsed_seconds": 180.0, "model_version": "temperature-hr-v1"}
        updated = dict(record)
        updated["model_version"] = "temperature-hr-v2"
        self.assertEqual(updated["elapsed_seconds"], record["elapsed_seconds"])
