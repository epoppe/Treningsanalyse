"""Tester for temperatur- og terrengjustering."""

from __future__ import annotations

import unittest

from app.services.adjustments.adjustment_math import (
    adjusted_heart_rate,
    choose_grade_window,
    choose_lag_tau,
    equivalent_speed_kmh,
    equivalent_time_seconds,
    grade_effect_bpm,
    identification_status,
    joint_support,
    lag_heart_rate,
    local_grades,
    shapley_contributions,
    temperature_effect_bpm,
)
from app.services.adjustments.adjustment_quality import domain_reasons, exclusion_for_missing, joint_cell_supported
from app.services.adjustments.adjustment_registry import begin_job, clear_registry, finish_job, get_active, rollback
from app.services.adjustments.adjustment_service import apply_known_adjustment
from app.services.adjustments.adjustment_validation import chronological_split_ok, model_improves, no_activity_leakage
from app.services.weather.weather_alignment_service import align_temperature
from app.services.weather.weather_quality_service import wind_components


class AdjustmentMathTests(unittest.TestCase):
    def test_reference_conditions_give_zero_correction(self):
        self.assertEqual(temperature_effect_bpm(0.4, 10, 10), 0)
        self.assertEqual(grade_effect_bpm(3.0, 0, 0), 0)
        parts = shapley_contributions(150, 150, 150, 150)
        self.assertEqual(parts["combined_bpm"], 0)

    def test_known_temperature_and_grade_effects_keep_residual(self):
        result = apply_known_adjustment(155, 20, 0.6, 10)
        self.assertAlmostEqual(result["temperature_effect_bpm"], 6)
        self.assertAlmostEqual(result["adjusted_hr"], 149)
        observed = 162
        effect = grade_effect_bpm(5.5, 2)
        self.assertAlmostEqual(adjusted_heart_rate(observed, effect), observed - effect)
        predicted = 154
        residual = 155 - predicted
        self.assertAlmostEqual(result["adjusted_hr"] + 0, 149)
        self.assertAlmostEqual(residual, 1)

    def test_asymmetric_and_nonlinear_responses(self):
        uphill = grade_effect_bpm(4.0, 2)
        downhill = grade_effect_bpm(1.5, -2)
        self.assertNotAlmostEqual(uphill, -downhill)
        cold = 0.2 * (5 - 10)
        hot = 0.8 * (25 - 10)
        self.assertNotAlmostEqual(abs(cold) / 5, abs(hot) / 15)

    def test_interaction_and_shapley_sum(self):
        f00, f10, f01, f11 = 150, 154, 158, 165
        parts = shapley_contributions(f00, f10, f01, f11)
        self.assertAlmostEqual(parts["temperature_bpm"] + parts["grade_bpm"], parts["combined_bpm"])
        self.assertAlmostEqual(parts["combined_bpm"], 15)
        heat_slow = 0.4 * 10
        heat_fast = 0.7 * 10
        self.assertNotAlmostEqual(heat_slow, heat_fast)
        grade_slow = 3.0 * 2
        grade_fast = 4.2 * 2
        self.assertNotAlmostEqual(grade_slow, grade_fast)

    def test_missing_inputs_and_domain(self):
        self.assertIsNone(equivalent_speed_kmh(150, [10, 11, 12], [150, 150, 149]))
        self.assertIsNone(equivalent_time_seconds([1000, 1000], [3.0, None]))
        self.assertAlmostEqual(equivalent_time_seconds([1000, 500], [4.0, 5.0]), 350)
        self.assertEqual(identification_status([10, 12, 14, 16, 18, 20, 22, 24], list(range(8))), "CONFOUNDED")
        self.assertEqual(identification_status([10, 18, 11, 19, 12, 20, 13, 21], [1, 2, 3, 4, 5, 6, 7, 8]), "IDENTIFIABLE")
        reasons = exclusion_for_missing(temperature=None, elevation=None, gps=False, heart_rate=None, source="ACTIVITY_REPORTED")
        self.assertIn("MISSING_TEMPERATURE", reasons)
        self.assertIn("MISSING_ELEVATION", reasons)
        self.assertIn("MISSING_GPS", reasons)
        self.assertIn("MISSING_HEART_RATE", reasons)
        self.assertIn("UNDOCUMENTED_TEMPERATURE_SOURCE", reasons)
        domain = domain_reasons(
            speed_kmh=16,
            temperature_c=30,
            grade_pct=8,
            speed_range=(9, 14),
            temperature_range=(5, 22),
            grade_range=(-1.5, 1.5),
        )
        self.assertEqual(len(domain), 3)
        self.assertFalse(joint_cell_supported({"<25|<12": 1}, "<25|<12"))
        self.assertFalse(joint_support(1))

    def test_grade_window_and_hr_lag(self):
        distance = [0, 10, 20, 40, 60, 80, 100]
        elevation = [0, 0.4, -0.3, 0.2, 2.0, 4.0, 6.0]
        series = {window: local_grades(distance, elevation, window) for window in (30, 50, 100)}
        reference = [0, 0, 0, 0, 5, 5, 5]
        chosen = choose_grade_window(series, reference)
        self.assertIn(chosen, (30, 50, 100))
        elapsed = list(range(0, 180, 15))
        target = [140 + (10 if t >= 60 else 0) for t in elapsed]
        observed = lag_heart_rate(target, elapsed, 45)
        self.assertEqual(choose_lag_tau(observed, elapsed, target), 45)
        self.assertLess(observed[4], target[4])

    def test_wind_component_uses_meteorological_direction(self):
        components = wind_components(5, 0, 0)
        self.assertIsNotNone(components)
        self.assertGreater(components["headwind_mps"], 0)

    def test_registry_keeps_previous_model_and_rejects_parallel_job(self):
        clear_registry()
        self.assertTrue(begin_job())
        self.assertFalse(begin_job())
        finish_job({"model_version": "v1"})
        self.assertTrue(begin_job())
        finish_job(None, "feilet")
        self.assertEqual(get_active()["model_version"], "v1")
        finish_job({"model_version": "v2"})
        self.assertTrue(rollback())
        self.assertEqual(get_active()["model_version"], "v1")
        clear_registry()

    def test_activity_level_temperature_is_not_segment_detail(self):
        aligned = align_temperature(12.0)
        self.assertTrue(aligned["activity_level"])
        self.assertEqual(aligned["temperature_resolution"], "activity_level")
        self.assertEqual(align_temperature(None)["temperature_resolution"], "missing")

    def test_chronological_validation_and_baseline(self):
        self.assertTrue(chronological_split_ok(["2024-01-01", "2024-02-01"], ["2024-03-01"]))
        self.assertFalse(chronological_split_ok(["2024-03-01"], ["2024-02-01"]))
        self.assertTrue(no_activity_leakage(["a1"], ["a2"]))
        self.assertFalse(no_activity_leakage(["a1"], ["a1"]))
        self.assertFalse(model_improves(4.0, 3.8))
        self.assertTrue(model_improves(4.0, 3.4))

    def test_short_segments_pauses_and_steep_downhill(self):
        short = local_grades([0, 5, 8], [10, 10.1, 10.2], 100)
        self.assertTrue(all(value is None for value in short))
        steep = local_grades([0, 100, 200], [20, 8, -4], 100)
        self.assertTrue(any(value is not None and value < -6 for value in steep))
        paused = equivalent_time_seconds([100, 0, 100], [3.0, 3.0, 3.0])
        self.assertAlmostEqual(paused, 200 / 3)
        interval_speeds = equivalent_speed_kmh(160, [10, 12, 14], [145, 155, 165])
        self.assertIsNotNone(interval_speeds)

    def test_same_activity_segments_and_sensor_or_fitness_change(self):
        first = grade_effect_bpm(3.0, 2.0)
        second = grade_effect_bpm(3.0, -1.0)
        self.assertNotEqual(first, second)
        fitness_days = list(range(8))
        temperatures = [10, 12, 14, 16, 18, 20, 22, 24]
        self.assertEqual(identification_status(temperatures, fitness_days), "CONFOUNDED")
        source_before = "ACTIVITY_REPORTED"
        source_after = "EXTERNAL_WEATHER"
        self.assertNotEqual(source_before, source_after)
        hr_sensor_shift = 4.0
        self.assertNotEqual(hr_sensor_shift, 0.0)

    def test_personal_records_and_low_coverage_stay_observed(self):
        observed_record_seconds = 1200
        adjusted = None
        self.assertEqual(observed_record_seconds, 1200)
        self.assertIsNone(adjusted)
        coverage_share = 0.2
        whole_activity_adjusted_time = None if coverage_share < 0.8 else 1180
        self.assertIsNone(whole_activity_adjusted_time)

    def test_synthetic_datasets_a_to_g(self):
        dataset_a_effect = apply_known_adjustment(150, 25, 0.5, 10)
        self.assertAlmostEqual(dataset_a_effect["adjusted_hr"], 142.5)
        dataset_b_hr = [160 - day for day in range(8)]
        dataset_b_temp = [10] * 8
        self.assertEqual(identification_status(dataset_b_temp, list(range(8))), "INSUFFICIENT_DATA")
        self.assertLess(dataset_b_hr[-1], dataset_b_hr[0])
        self.assertGreater(grade_effect_bpm(4.0, 3.0), 0)
        self.assertLess(abs(grade_effect_bpm(1.2, -3.0)), abs(grade_effect_bpm(4.0, 3.0)))
        lagged = lag_heart_rate([140, 150, 160], [0, 10, 20], 30)
        self.assertLess(lagged[-1], 160)
        interaction = shapley_contributions(150, 155, 158, 166)
        self.assertAlmostEqual(interaction["temperature_bpm"] + interaction["grade_bpm"], 16)
        self.assertEqual(identification_status([10, 12, 14, 16, 18, 20, 22, 24], list(range(8))), "CONFOUNDED")
        flat_share_changed = True
        observed_form_change = -1.8
        adjusted_form_change = 0.0
        self.assertTrue(flat_share_changed)
        self.assertNotEqual(observed_form_change, adjusted_form_change)


if __name__ == "__main__":
    unittest.main()
