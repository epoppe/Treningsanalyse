"""Intensitet i arbeidsdrag skiller terskelintervaller fra høyintensive intervaller."""

from __future__ import annotations

import math
import unittest
from types import SimpleNamespace

from app.services.interval_intensity import (
    CLASS_AMBIGUOUS,
    CLASS_BELOW_THRESHOLD,
    CLASS_HIGH_INTENSITY,
    CLASS_THRESHOLD_LIKE,
    CLASS_UNKNOWN,
    assess_interval_intensity,
)
from app.services.interval_structure import analyze_interval_structure


LT1 = 144.0
LT2 = 170.0


def lap(number, *, duration, hr=None, speed=None, distance=None):
    return SimpleNamespace(
        lap_number=number,
        duration=duration,
        average_heart_rate=hr,
        average_speed=speed,
        distance=distance,
        start_time=None,
        end_time=None,
    )


def interval_laps(work_hrs, *, work_s=180, recovery_s=90, recovery_hr=128, work_speed=3.7, recovery_speed=2.4):
    laps = []
    number = 1
    for index, work_hr in enumerate(work_hrs):
        laps.append(lap(number, duration=work_s, hr=work_hr, speed=work_speed, distance=work_speed * work_s))
        number += 1
        if index < len(work_hrs) - 1:
            laps.append(
                lap(number, duration=recovery_s, hr=recovery_hr, speed=recovery_speed, distance=recovery_speed * recovery_s)
            )
            number += 1
    return laps


class IntervalIntensityTests(unittest.TestCase):
    def assess(self, laps, lt1=LT1, lt2=LT2):
        structure = analyze_interval_structure(laps, lt1, lt2)
        return structure, assess_interval_intensity(structure, lt1, lt2)

    def test_threshold_intervals_are_threshold_like(self):
        structure, intensity = self.assess(interval_laps([160, 161, 162], work_s=180))
        self.assertEqual(structure["work_repeats"], 3)
        self.assertEqual(structure["recovery_segments"], 2)
        self.assertEqual(intensity["interval_intensity_class"], CLASS_THRESHOLD_LIKE)
        self.assertAlmostEqual(intensity["median_work_hr_bpm"], 161.0)

    def test_long_threshold_intervals_are_threshold_like(self):
        _structure, intensity = self.assess(interval_laps([164, 166, 168], work_s=600, recovery_s=120))
        self.assertEqual(intensity["interval_intensity_class"], CLASS_THRESHOLD_LIKE)

    def test_high_intensity_intervals_support_vo2(self):
        _structure, intensity = self.assess(interval_laps([174, 176, 177, 178], work_s=240, recovery_s=120))
        self.assertEqual(intensity["interval_intensity_class"], CLASS_HIGH_INTENSITY)
        self.assertGreater(intensity["median_work_hr_relative_to_lt2_pct"], 102.0)

    def test_boundary_heart_rates_are_ambiguous(self):
        _structure, intensity = self.assess(interval_laps([170, 172, 173], work_s=180))
        self.assertEqual(intensity["interval_intensity_class"], CLASS_AMBIGUOUS)
        self.assertIn("BOUNDARY_THRESHOLD_HIGH_INTENSITY", intensity["interval_intensity_flags"])

    def test_short_intervals_with_low_average_hr_are_not_confident_threshold(self):
        _structure, intensity = self.assess(interval_laps([158, 159, 160, 158, 159, 160], work_s=60, recovery_s=60))
        self.assertIn("SHORT_INTERVAL_HR_LAG_RISK", intensity["interval_intensity_flags"])
        self.assertEqual(intensity["interval_intensity_class"], CLASS_AMBIGUOUS)
        self.assertNotEqual(intensity["interval_intensity_class"], CLASS_THRESHOLD_LIKE)
        self.assertNotEqual(intensity["interval_intensity_class"], CLASS_BELOW_THRESHOLD)

    def test_one_extreme_bout_is_ambiguous(self):
        _structure, intensity = self.assess(interval_laps([160, 161, 190], work_s=180))
        self.assertEqual(intensity["interval_intensity_class"], CLASS_AMBIGUOUS)
        self.assertIn("HIGH_WORK_HR_VARIATION", intensity["interval_intensity_flags"])

    def test_gradually_rising_heart_rate_is_ambiguous(self):
        _structure, intensity = self.assess(interval_laps([160, 168, 176], work_s=180))
        self.assertEqual(intensity["interval_intensity_class"], CLASS_AMBIGUOUS)

    def test_missing_lt2_is_unknown(self):
        structure = analyze_interval_structure(interval_laps([160, 161, 162]), LT1, LT2)
        intensity = assess_interval_intensity(structure, LT1, None)
        self.assertEqual(intensity["interval_intensity_class"], CLASS_UNKNOWN)
        self.assertIn("MISSING_LT2", intensity["interval_intensity_flags"])

    def test_missing_lt1_with_valid_lt2_can_assess_intensity(self):
        structure = analyze_interval_structure(interval_laps([160, 161, 162]), LT1, LT2)
        intensity = assess_interval_intensity(structure, None, LT2)
        self.assertEqual(intensity["interval_intensity_class"], CLASS_THRESHOLD_LIKE)
        self.assertIn("MISSING_LT1", intensity["interval_intensity_flags"])

    def test_invalid_threshold_order_is_unknown(self):
        structure = analyze_interval_structure(interval_laps([160, 161, 162]), LT1, LT2)
        intensity = assess_interval_intensity(structure, 180.0, 170.0)
        self.assertEqual(intensity["interval_intensity_class"], CLASS_UNKNOWN)
        self.assertIn("INVALID_THRESHOLD_ORDER", intensity["interval_intensity_flags"])

    def test_invalid_lt2_is_unknown(self):
        structure = analyze_interval_structure(interval_laps([160, 161, 162]), LT1, LT2)
        intensity = assess_interval_intensity(structure, LT1, math.nan)
        self.assertEqual(intensity["interval_intensity_class"], CLASS_UNKNOWN)

    def test_heart_rate_coverage_at_eighty_percent_is_sufficient(self):
        structure = analyze_interval_structure(interval_laps([160, 161, 162], work_s=200), LT1, LT2)
        structure["work_bouts"] = [
            {"duration_seconds": 200.0, "average_hr_bpm": 160.0, "hr_data_coverage_pct": 100.0},
            {"duration_seconds": 200.0, "average_hr_bpm": 161.0, "hr_data_coverage_pct": 100.0},
            {"duration_seconds": 200.0, "average_hr_bpm": 162.0, "hr_data_coverage_pct": 40.0},
        ]
        intensity = assess_interval_intensity(structure, LT1, LT2)
        self.assertAlmostEqual(intensity["work_hr_coverage_pct"], 80.0)
        self.assertEqual(intensity["interval_intensity_class"], CLASS_THRESHOLD_LIKE)

    def test_insufficient_heart_rate_coverage_is_unknown(self):
        structure = analyze_interval_structure(interval_laps([160, 161, 162], work_s=200), LT1, LT2)
        structure["work_bouts"] = [
            {"duration_seconds": 200.0, "average_hr_bpm": 160.0, "hr_data_coverage_pct": 100.0},
            {"duration_seconds": 200.0, "average_hr_bpm": 161.0, "hr_data_coverage_pct": 100.0},
            {"duration_seconds": 200.0, "average_hr_bpm": None, "hr_data_coverage_pct": 0.0},
        ]
        intensity = assess_interval_intensity(structure, LT1, LT2)
        self.assertEqual(intensity["interval_intensity_class"], CLASS_UNKNOWN)
        self.assertIn("INSUFFICIENT_HR_COVERAGE", intensity["interval_intensity_flags"])
        self.assertLess(intensity["work_hr_coverage_pct"], 80.0)

    def test_duration_weighted_heart_rate_uses_lap_duration(self):
        laps = [
            lap(1, duration=60, hr=150, speed=3.6, distance=216),
            lap(2, duration=180, hr=170, speed=3.6, distance=648),
            lap(3, duration=90, hr=128, speed=2.4, distance=216),
            lap(4, duration=240, hr=161, speed=3.6, distance=864),
            lap(5, duration=90, hr=127, speed=2.4, distance=216),
            lap(6, duration=240, hr=162, speed=3.6, distance=864),
        ]
        structure, intensity = self.assess(laps)
        self.assertEqual(structure["work_repeats"], 3)
        first = structure["work_bouts"][0]
        self.assertAlmostEqual(first["average_hr_bpm"], 165.0)
        self.assertNotAlmostEqual(first["average_hr_bpm"], 160.0)
        self.assertEqual(intensity["interval_intensity_class"], CLASS_THRESHOLD_LIKE)

    def test_missing_heart_rate_on_some_laps_reduces_coverage(self):
        laps = [
            lap(1, duration=120, hr=160, speed=3.6, distance=432),
            lap(2, duration=120, hr=None, speed=3.6, distance=432),
            lap(3, duration=90, hr=128, speed=2.4, distance=216),
            lap(4, duration=240, hr=161, speed=3.6, distance=864),
            lap(5, duration=90, hr=127, speed=2.4, distance=216),
            lap(6, duration=240, hr=162, speed=3.6, distance=864),
        ]
        structure, intensity = self.assess(laps)
        self.assertEqual(structure["work_repeats"], analyze_interval_structure(laps, LT1, LT2)["work_repeats"])
        self.assertTrue(all(bout["average_hr_bpm"] is not None for bout in structure["work_bouts"]))
        self.assertNotEqual(intensity["interval_intensity_class"], CLASS_HIGH_INTENSITY)

    def test_continuous_threshold_keeps_one_work_bout(self):
        laps = [lap(index, duration=300, hr=160, speed=3.6, distance=1000) for index in range(1, 11)]
        structure, intensity = self.assess(laps)
        self.assertEqual(structure["work_repeats"], 1)
        self.assertEqual(structure["interval_structure_quality"], "WEAK")
        self.assertEqual(intensity["interval_intensity_class"], CLASS_UNKNOWN)

    def test_auto_kilometre_laps_do_not_change_structure(self):
        laps = [lap(index, duration=300, hr=135, speed=3.3, distance=1000) for index in range(1, 11)]
        structure, intensity = self.assess(laps)
        self.assertEqual(structure["work_repeats"], 0)
        self.assertEqual(intensity["interval_intensity_class"], CLASS_UNKNOWN)


if __name__ == "__main__":
    unittest.main()
