"""Syntetiske FIT-tidsserier for intervallstruktur."""

from __future__ import annotations

import math
import unittest
from datetime import datetime, timedelta, timezone

from app.services.fit_interval_structure_service import analyze_fit_interval_structure
from app.services.interval_intensity import assess_interval_intensity


START = datetime(2026, 6, 1, 8, 0, tzinfo=timezone.utc)


def series(phases, *, step=1.0, noise=0.0, hr_lag=25.0, with_hr=True, altitude=None):
    rows = []
    elapsed = 0.0
    hr = 120.0
    distance = 0.0
    clock = 0.0
    for duration, speed, target_hr in phases:
        end = elapsed + duration
        while clock < end - 1e-9:
            wobble = noise * math.sin(clock / 3.0)
            sample_speed = max(0.0, speed + wobble)
            if with_hr:
                hr += (target_hr - hr) * min(1.0, step / hr_lag)
            rows.append(
                {
                    "timestamp": START + timedelta(seconds=clock),
                    "speed": sample_speed,
                    "heart_rate": hr if with_hr else None,
                    "distance": distance,
                    "altitude": None if altitude is None else altitude(clock),
                    "cadence": 170 if sample_speed > 1 else 0,
                }
            )
            distance += sample_speed * step
            clock += step
        elapsed = end
    return rows


def intervals(repeats, work_s, recovery_s, work_speed, recovery_speed, work_hr, recovery_hr, warmup=0, cooldown=0):
    phases = []
    if warmup:
        phases.append((warmup, 2.7, 130))
    for index in range(repeats):
        phases.append((work_s, work_speed, work_hr))
        if index < repeats - 1:
            phases.append((recovery_s, recovery_speed, recovery_hr))
    if cooldown:
        phases.append((cooldown, 2.6, 128))
    return phases


class FitIntervalStructureTests(unittest.TestCase):
    def assert_clear(self, result, work_count, recovery_count):
        self.assertEqual(result["work_repeats"], work_count)
        self.assertEqual(result["recovery_segments"], recovery_count)
        self.assertIn(result["interval_structure_quality"], {"STRONG", "MODERATE"})
        self.assertEqual(result["interval_structure_source"], "FIT_TIMESERIES")

    def test_four_by_four_with_jog_recovery(self):
        result = analyze_fit_interval_structure(series(intervals(4, 240, 180, 4.2, 2.6, 176, 140)))
        self.assert_clear(result, 4, 3)
        self.assertAlmostEqual(result["work_bouts"][0]["duration_seconds"], 240, delta=10)

    def test_five_by_thousand_with_recovery(self):
        result = analyze_fit_interval_structure(series(intervals(5, 250, 120, 4.0, 2.5, 175, 138)))
        self.assert_clear(result, 5, 4)

    def test_three_by_ten_threshold(self):
        result = analyze_fit_interval_structure(series(intervals(3, 600, 120, 3.7, 2.6, 164, 136)))
        self.assert_clear(result, 3, 2)

    def test_standing_recovery(self):
        result = analyze_fit_interval_structure(series(intervals(6, 180, 60, 3.9, 0.0, 174, 145)))
        self.assert_clear(result, 6, 5)

    def test_gradually_faster_work_bouts(self):
        phases = []
        for index in range(8):
            phases.append((120, 3.8 + index * 0.05, 170 + index))
            if index < 7:
                phases.append((60, 2.5, 140))
        result = analyze_fit_interval_structure(series(phases))
        self.assert_clear(result, 8, 7)

    def test_intervals_without_heart_rate(self):
        result = analyze_fit_interval_structure(series(intervals(4, 240, 120, 4.1, 2.5, 176, 140), with_hr=False))
        self.assertEqual(result["work_repeats"], 4)
        self.assertIn(result["interval_structure_quality"], {"STRONG", "MODERATE"})
        self.assertIn("INSUFFICIENT_HR_DATA", result["interval_structure_flags"])
        self.assertIsNone(result["work_bouts"][0]["average_hr_bpm"])

    def test_irregular_sampling(self):
        rows = series(intervals(4, 240, 120, 4.1, 2.5, 176, 140), step=1.0)
        irregular = rows[::2] + rows[1::3]
        result = analyze_fit_interval_structure(irregular)
        self.assertEqual(result["work_repeats"], 4)

    def test_small_gps_noise(self):
        result = analyze_fit_interval_structure(series(intervals(4, 240, 120, 4.1, 2.5, 176, 140), noise=0.08))
        self.assert_clear(result, 4, 3)

    def test_warmup_and_cooldown_are_excluded(self):
        result = analyze_fit_interval_structure(
            series(intervals(4, 240, 120, 4.2, 2.6, 176, 140, warmup=480, cooldown=360))
        )
        self.assert_clear(result, 4, 3)
        first = datetime.fromisoformat(result["work_bouts"][0]["start_timestamp"])
        self.assertGreaterEqual((first - START).total_seconds(), 470)

    def test_continuous_easy_run_is_not_intervals(self):
        result = analyze_fit_interval_structure(series([(3600, 3.1, 135)], noise=0.05))
        self.assertNotIn(result["interval_structure_quality"], {"STRONG", "MODERATE"})

    def test_continuous_threshold_is_not_intervals(self):
        result = analyze_fit_interval_structure(series([(1800, 3.7, 162)], noise=0.04))
        self.assertNotIn(result["interval_structure_quality"], {"STRONG", "MODERATE"})

    def test_progressive_run_is_not_intervals(self):
        phases = [(300, 3.0 + index * 0.08, 140 + index) for index in range(10)]
        result = analyze_fit_interval_structure(series(phases))
        self.assertNotIn(result["interval_structure_quality"], {"STRONG", "MODERATE"})

    def test_single_traffic_stop_is_not_intervals(self):
        phases = [(900, 3.3, 145), (25, 0.0, 140), (900, 3.3, 146)]
        result = analyze_fit_interval_structure(series(phases))
        self.assertNotIn(result["interval_structure_quality"], {"STRONG", "MODERATE"})

    def test_random_stops_are_not_clear_intervals(self):
        phases = [
            (400, 3.2, 142),
            (22, 0.0, 138),
            (180, 3.2, 143),
            (35, 0.0, 136),
            (700, 3.2, 144),
            (28, 0.0, 137),
            (260, 3.2, 143),
        ]
        result = analyze_fit_interval_structure(series(phases))
        self.assertNotEqual(result["interval_structure_quality"], "STRONG")

    def test_gps_spikes_during_continuous_running(self):
        rows = series([(1800, 3.3, 140)])
        for index in range(20, len(rows), 80):
            rows[index]["speed"] = 7.5
        result = analyze_fit_interval_structure(rows)
        self.assertNotIn(result["interval_structure_quality"], {"STRONG", "MODERATE"})

    def test_hilly_run_is_not_clear_intervals(self):
        def altitude(clock):
            # Motbakke når farten faller, nedoverbakke når farten øker.
            phase = int(clock // 90) % 2
            return 40 + (clock % 90) * (0.18 if phase else -0.05)

        phases = []
        for index in range(12):
            speed = 2.7 if index % 2 else 3.6
            phases.append((90, speed, 150))
        result = analyze_fit_interval_structure(series(phases, altitude=altitude))
        self.assertNotEqual(result["interval_structure_quality"], "STRONG")

    def test_data_gap_is_not_recovery(self):
        rows = series([(600, 4.0, 170)])
        later = series([(600, 4.0, 170)])
        for row in later:
            row["timestamp"] = row["timestamp"] + timedelta(seconds=900)
        result = analyze_fit_interval_structure(rows + later)
        self.assertIn("SIGNIFICANT_DATA_GAPS", result["interval_structure_flags"])
        self.assertNotIn(result["interval_structure_quality"], {"STRONG", "MODERATE"})

    def test_missing_speed_is_unknown(self):
        rows = series(intervals(4, 240, 120, 4.1, 2.5, 176, 140))
        for row in rows:
            row["speed"] = None
        result = analyze_fit_interval_structure(rows)
        self.assertEqual(result["interval_structure_quality"], "UNKNOWN")
        self.assertIn("INSUFFICIENT_SPEED_DATA", result["interval_structure_flags"])

    def test_invalid_values_duplicates_and_order(self):
        rows = series(intervals(3, 180, 90, 4.0, 2.5, 174, 138))
        rows[5]["speed"] = math.nan
        rows[6]["speed"] = math.inf
        rows[7]["speed"] = -1
        rows[8]["speed"] = 0
        duplicate = dict(rows[10])
        shuffled = list(reversed(rows)) + [duplicate]
        result = analyze_fit_interval_structure(shuffled)
        again = analyze_fit_interval_structure(shuffled)
        self.assertEqual(result, again)
        self.assertIn("UNORDERED_TIMESERIES", result["interval_structure_flags"])
        self.assertIn("DUPLICATE_TIMESTAMPS", result["interval_structure_flags"])

    def test_minimum_work_and_recovery_durations_include_last_sample(self):
        short_work = analyze_fit_interval_structure(series(intervals(4, 60, 60, 4.2, 2.6, 176, 140)))
        self.assertEqual(short_work["work_repeats"], 4)
        self.assertEqual(short_work["recovery_segments"], 3)
        self.assertAlmostEqual(short_work["work_bouts"][0]["duration_seconds"], 60, delta=1)
        short_recovery = analyze_fit_interval_structure(series(intervals(4, 180, 20, 4.2, 2.6, 176, 140)))
        self.assertEqual(short_recovery["work_repeats"], 4)
        self.assertEqual(short_recovery["recovery_segments"], 3)
        self.assertAlmostEqual(short_recovery["recovery_periods"][0]["duration_seconds"], 20, delta=1)

    def test_result_can_feed_interval_intensity(self):
        result = analyze_fit_interval_structure(series(intervals(4, 240, 180, 4.2, 2.6, 176, 140)))
        self.assertTrue(result["work_bouts"])
        self.assertIn("duration_seconds", result["work_bouts"][0])
        self.assertIn("average_hr_bpm", result["work_bouts"][0])
        self.assertIn("hr_data_coverage_pct", result["work_bouts"][0])
        intensity = assess_interval_intensity(result, 144.0, 170.0)
        self.assertIn(intensity["interval_intensity_class"], {"HIGH_INTENSITY", "AMBIGUOUS", "THRESHOLD_LIKE", "UNKNOWN"})
        self.assertIsNotNone(intensity["median_work_hr_bpm"])


if __name__ == "__main__":
    unittest.main()
