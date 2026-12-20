"""Intervallstruktur fra arbeidsdrag og restitusjonsperioder."""

from __future__ import annotations

import math
import unittest
from types import SimpleNamespace

from app.services.interval_structure import (
    QUALITY_MODERATE,
    QUALITY_STRONG,
    QUALITY_UNKNOWN,
    QUALITY_WEAK,
    analyze_interval_structure,
    contributes_interval_candidate,
)


LT1 = 144.0
LT2 = 170.0


def lap(number, *, duration, hr=None, speed=None, distance=None, start=None, end=None):
    return SimpleNamespace(
        lap_number=number,
        duration=duration,
        average_heart_rate=hr,
        average_speed=speed,
        distance=distance,
        start_time=start,
        end_time=end,
    )


def km_laps(count, *, hr, speed=3.3, duration=300):
    return [
        lap(index, duration=duration, hr=hr, speed=speed, distance=1000)
        for index in range(1, count + 1)
    ]


def interval_laps(repeats, *, work_s, recovery_s, work_hr, recovery_hr, work_speed, recovery_speed, work_distance):
    laps = []
    number = 1
    for index in range(repeats):
        laps.append(
            lap(
                number,
                duration=work_s,
                hr=work_hr,
                speed=work_speed,
                distance=work_distance,
            )
        )
        number += 1
        if index < repeats - 1:
            laps.append(
                lap(
                    number,
                    duration=recovery_s,
                    hr=recovery_hr,
                    speed=recovery_speed,
                    distance=None if recovery_speed is None else recovery_speed * recovery_s,
                )
            )
            number += 1
    return laps


class IntervalStructureTests(unittest.TestCase):
    def analyze(self, laps):
        return analyze_interval_structure(laps, LT1, LT2)

    def test_easy_auto_kilometre_laps_are_not_intervals(self):
        result = self.analyze(km_laps(10, hr=135, speed=3.3))
        self.assertEqual(result["candidate_work_laps"], 0)
        self.assertEqual(result["work_repeats"], 0)
        self.assertFalse(contributes_interval_candidate(result))
        self.assertIn("POSSIBLE_AUTO_LAPS", result["interval_structure_flags"])

    def test_continuous_threshold_kilometre_laps_are_one_work_bout(self):
        result = self.analyze(km_laps(10, hr=160, speed=3.6))
        self.assertEqual(result["candidate_work_laps"], 10)
        self.assertEqual(result["work_repeats"], 1)
        self.assertEqual(result["recovery_segments"], 0)
        self.assertEqual(result["interval_structure_quality"], QUALITY_WEAK)
        self.assertIn("CONTINUOUS_HIGH_INTENSITY", result["interval_structure_flags"])
        self.assertIn("NO_RECOVERY_PATTERN", result["interval_structure_flags"])
        self.assertIn("POSSIBLE_AUTO_LAPS", result["interval_structure_flags"])
        self.assertFalse(contributes_interval_candidate(result))

    def test_progressive_kilometre_laps_are_not_intervals(self):
        laps = [
            lap(index, duration=300, hr=hr, speed=3.2 + index * 0.05, distance=1000)
            for index, hr in enumerate([140, 145, 150, 155, 160, 165, 168, 170, 172, 174], start=1)
        ]
        result = self.analyze(laps)
        self.assertGreaterEqual(result["candidate_work_laps"], 3)
        self.assertEqual(result["work_repeats"], 1)
        self.assertEqual(result["interval_structure_quality"], QUALITY_WEAK)
        self.assertFalse(contributes_interval_candidate(result))

    def test_continuous_race_kilometre_laps_are_not_intervals(self):
        result = self.analyze(km_laps(10, hr=175, speed=4.2))
        self.assertEqual(result["work_repeats"], 1)
        self.assertFalse(contributes_interval_candidate(result))

    def test_continuous_tempo_without_recovery_is_not_interval(self):
        result = self.analyze(km_laps(8, hr=150, speed=3.4))
        self.assertEqual(result["work_repeats"], 1)
        self.assertIn("NO_RECOVERY_PATTERN", result["interval_structure_flags"])
        self.assertFalse(contributes_interval_candidate(result))

    def test_four_by_four_with_jog_recovery(self):
        result = self.analyze(
            interval_laps(
                4,
                work_s=240,
                recovery_s=120,
                work_hr=176,
                recovery_hr=130,
                work_speed=4.0,
                recovery_speed=2.6,
                work_distance=960,
            )
        )
        self.assertEqual(result["work_repeats"], 4)
        self.assertEqual(result["recovery_segments"], 3)
        self.assertEqual(result["interval_structure_quality"], QUALITY_STRONG)
        self.assertTrue(contributes_interval_candidate(result))

    def test_five_by_thousand_with_jog_recovery_is_not_rejected_for_equal_distance(self):
        result = self.analyze(
            interval_laps(
                5,
                work_s=240,
                recovery_s=90,
                work_hr=176,
                recovery_hr=128,
                work_speed=1000 / 240,
                recovery_speed=2.2,
                work_distance=1000,
            )
        )
        self.assertEqual(result["work_repeats"], 5)
        self.assertEqual(result["recovery_segments"], 4)
        self.assertTrue(contributes_interval_candidate(result))
        self.assertNotIn("POSSIBLE_AUTO_LAPS", result["interval_structure_flags"])

    def test_standing_recovery_with_zero_speed(self):
        result = self.analyze(
            interval_laps(
                6,
                work_s=180,
                recovery_s=60,
                work_hr=174,
                recovery_hr=140,
                work_speed=3.8,
                recovery_speed=0.0,
                work_distance=680,
            )
        )
        self.assertEqual(result["work_repeats"], 6)
        self.assertEqual(result["recovery_segments"], 5)
        self.assertEqual(result["interval_structure_quality"], QUALITY_STRONG)
        self.assertTrue(contributes_interval_candidate(result))

    def test_threshold_repeats_with_recovery_remain_interval_structure(self):
        result = self.analyze(
            interval_laps(
                3,
                work_s=600,
                recovery_s=120,
                work_hr=160,
                recovery_hr=130,
                work_speed=3.6,
                recovery_speed=2.5,
                work_distance=2160,
            )
        )
        self.assertEqual(result["work_repeats"], 3)
        self.assertEqual(result["recovery_segments"], 2)
        self.assertTrue(contributes_interval_candidate(result))

    def test_multiple_laps_inside_one_work_bout_count_once(self):
        laps = []
        number = 1
        for bout in range(3):
            laps.append(lap(number, duration=120, hr=176, speed=4.0, distance=480))
            number += 1
            laps.append(lap(number, duration=120, hr=177, speed=4.0, distance=480))
            number += 1
            if bout < 2:
                laps.append(lap(number, duration=90, hr=128, speed=2.4, distance=216))
                number += 1
        result = self.analyze(laps)
        self.assertEqual(result["candidate_work_laps"], 6)
        self.assertEqual(result["work_repeats"], 3)
        self.assertEqual(result["recovery_segments"], 2)
        self.assertTrue(contributes_interval_candidate(result))

    def test_multiple_easy_laps_form_one_recovery_period(self):
        laps = []
        number = 1
        for bout in range(3):
            laps.append(lap(number, duration=180, hr=176, speed=4.0, distance=720))
            number += 1
            if bout < 2:
                laps.append(lap(number, duration=40, hr=130, speed=2.3, distance=92))
                number += 1
                laps.append(lap(number, duration=40, hr=126, speed=2.2, distance=88))
                number += 1
        result = self.analyze(laps)
        self.assertEqual(result["work_repeats"], 3)
        self.assertEqual(result["recovery_segments"], 2)
        self.assertTrue(contributes_interval_candidate(result))

    def test_missing_speed_can_use_heart_rate_drop_as_moderate_recovery(self):
        laps = [
            lap(1, duration=180, hr=176),
            lap(2, duration=120, hr=125),
            lap(3, duration=180, hr=177),
            lap(4, duration=120, hr=124),
            lap(5, duration=180, hr=178),
        ]
        result = self.analyze(laps)
        self.assertEqual(result["work_repeats"], 3)
        self.assertEqual(result["recovery_segments"], 2)
        self.assertEqual(result["interval_structure_quality"], QUALITY_MODERATE)
        self.assertTrue(contributes_interval_candidate(result))

    def test_missing_heart_rate_does_not_invent_work_laps(self):
        laps = [
            lap(1, duration=180, speed=4.0, distance=720),
            lap(2, duration=120, speed=2.4, distance=288),
            lap(3, duration=180, speed=4.1, distance=738),
            lap(4, duration=120, speed=2.3, distance=276),
            lap(5, duration=180, speed=4.0, distance=720),
        ]
        result = self.analyze(laps)
        self.assertEqual(result["candidate_work_laps"], 0)
        self.assertFalse(contributes_interval_candidate(result))

    def test_missing_laps_are_unknown(self):
        result = self.analyze([])
        self.assertEqual(result["interval_structure_quality"], QUALITY_UNKNOWN)
        self.assertIn("INSUFFICIENT_LAP_DATA", result["interval_structure_flags"])
        self.assertEqual(result["work_repeats"], 0)

    def test_invalid_numeric_values_are_not_used(self):
        laps = km_laps(6, hr=160)
        laps[0].duration = math.nan
        laps[1].average_heart_rate = math.inf
        laps[2].average_speed = -1
        laps[3].distance = -1000
        result = self.analyze(laps)
        self.assertIn("INVALID_LAP_VALUES", result["interval_structure_flags"])
        self.assertFalse(contributes_interval_candidate(result))

    def test_unordered_laps_are_sorted_before_analysis(self):
        laps = list(
            reversed(
                interval_laps(
                    3,
                    work_s=180,
                    recovery_s=90,
                    work_hr=176,
                    recovery_hr=128,
                    work_speed=4.0,
                    recovery_speed=2.4,
                    work_distance=720,
                )
            )
        )
        result = self.analyze(laps)
        self.assertIn("UNORDERED_LAPS", result["interval_structure_flags"])
        self.assertEqual(result["work_repeats"], 3)
        self.assertTrue(contributes_interval_candidate(result))

    def test_warmup_and_cooldown_are_not_intervening_recoveries(self):
        laps = [lap(1, duration=600, hr=130, speed=2.8, distance=1680)]
        laps.extend(
            interval_laps(
                3,
                work_s=180,
                recovery_s=90,
                work_hr=176,
                recovery_hr=128,
                work_speed=4.0,
                recovery_speed=2.4,
                work_distance=720,
            )
        )
        for index, item in enumerate(laps[1:], start=2):
            item.lap_number = index
        laps.append(lap(len(laps) + 1, duration=480, hr=128, speed=2.7, distance=1296))
        result = self.analyze(laps)
        self.assertEqual(result["work_repeats"], 3)
        self.assertEqual(result["recovery_segments"], 2)
        self.assertTrue(contributes_interval_candidate(result))

    def test_lagged_heart_rate_does_not_hide_speed_recovery(self):
        result = self.analyze(
            interval_laps(
                3,
                work_s=180,
                recovery_s=90,
                work_hr=176,
                recovery_hr=150,
                work_speed=4.0,
                recovery_speed=2.4,
                work_distance=720,
            )
        )
        self.assertEqual(result["work_repeats"], 3)
        self.assertEqual(result["recovery_segments"], 2)
        self.assertEqual(result["interval_structure_quality"], QUALITY_STRONG)
        self.assertTrue(contributes_interval_candidate(result))

    def test_heart_rate_drop_without_speed_drop_is_not_recovery(self):
        laps = [
            lap(1, duration=180, hr=176, speed=4.0, distance=720),
            lap(2, duration=120, hr=125, speed=3.9, distance=468),
            lap(3, duration=180, hr=177, speed=4.0, distance=720),
            lap(4, duration=120, hr=124, speed=3.9, distance=468),
            lap(5, duration=180, hr=178, speed=4.0, distance=720),
        ]
        result = self.analyze(laps)
        self.assertEqual(result["recovery_segments"], 0)
        self.assertEqual(result["work_repeats"], 1)
        self.assertFalse(contributes_interval_candidate(result))

    def test_duplicate_laps_keep_the_first_lap(self):
        laps = interval_laps(
            3,
            work_s=180,
            recovery_s=90,
            work_hr=176,
            recovery_hr=128,
            work_speed=4.0,
            recovery_speed=2.4,
            work_distance=720,
        )
        duplicate = lap(2, duration=90, hr=176, speed=4.0, distance=360)
        result = self.analyze(laps + [duplicate])
        self.assertIn("DUPLICATE_LAPS", result["interval_structure_flags"])
        self.assertEqual(result["work_repeats"], 3)
        self.assertTrue(contributes_interval_candidate(result))

    def test_speed_can_be_derived_from_distance_and_duration(self):
        laps = []
        number = 1
        for bout in range(3):
            laps.append(lap(number, duration=200, hr=176, distance=800))
            number += 1
            if bout < 2:
                laps.append(lap(number, duration=100, hr=150, distance=200))
                number += 1
        result = self.analyze(laps)
        self.assertEqual(result["interval_structure_quality"], QUALITY_STRONG)
        self.assertTrue(contributes_interval_candidate(result))


if __name__ == "__main__":
    unittest.main()
