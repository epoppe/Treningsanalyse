"""Syntetiske regresjonstester for stabile løpssegmenter."""

from __future__ import annotations

import time
import unittest
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from app.services.steady_running_segment_service import identify_steady_running_segments


START = datetime(2026, 6, 1, 8, 0, 0)


def series(
    duration_s: int,
    *,
    dt: float = 1.0,
    speed=3.0,
    heart_rate=145.0,
    altitude=40.0,
    cadence=82.0,
    temperature=10.0,
    start: datetime = START,
) -> pd.DataFrame:
    count = int(duration_s / dt) + 1
    rows = []
    distance = 0.0
    for index in range(count):
        elapsed = index * dt
        current_speed = speed(elapsed) if callable(speed) else speed
        current_hr = heart_rate(elapsed) if callable(heart_rate) else heart_rate
        current_alt = altitude(elapsed) if callable(altitude) else altitude
        rows.append(
            {
                "timestamp": start + timedelta(seconds=elapsed),
                "speed": current_speed,
                "heart_rate": current_hr,
                "distance": distance,
                "altitude": current_alt,
                "cadence": cadence,
                "temperature": temperature,
            }
        )
        if current_speed is not None and np.isfinite(current_speed):
            distance += float(current_speed) * dt
    return pd.DataFrame(rows)


def identify(frame: pd.DataFrame, activity_id: str = "run-1"):
    return identify_steady_running_segments(activity_id, frame, activity_type_key="running")


def assert_non_overlapping(test: unittest.TestCase, segments) -> None:
    ordered = sorted(segments, key=lambda row: row["start_offset_seconds"])
    for previous, current in zip(ordered, ordered[1:]):
        test.assertLessEqual(previous["end_offset_seconds"], current["start_offset_seconds"] + 1e-6)


class SteadyRunningSegmentTests(unittest.TestCase):
    def test_forty_minutes_flat_steady_running(self):
        result = identify(series(40 * 60))
        self.assertGreaterEqual(len(result["segments"]), 3)
        self.assertTrue(all(segment["start_offset_seconds"] >= 600 for segment in result["segments"]))
        self.assertTrue(all(180 <= segment["duration_seconds"] <= 600 for segment in result["segments"]))
        assert_non_overlapping(self, result["segments"])
        self.assertEqual(result["diagnostics"]["approved_segments"], len(result["segments"]))

    def test_rising_and_falling_heart_rate_do_not_change_selection(self):
        rising = identify(series(40 * 60, heart_rate=lambda elapsed: 140 + elapsed / 120.0))
        falling = identify(series(40 * 60, heart_rate=lambda elapsed: 165 - elapsed / 120.0))
        baseline = identify(series(40 * 60, heart_rate=150))
        keys = lambda result: [
            (row["start_offset_seconds"], row["end_offset_seconds"]) for row in result["segments"]
        ]
        self.assertEqual(keys(rising), keys(baseline))
        self.assertEqual(keys(falling), keys(baseline))
        self.assertGreater(rising["segments"][0]["heart_rate_drift_bpm"], 0)
        self.assertLess(falling["segments"][0]["heart_rate_drift_bpm"], 0)

    def test_warmup_then_steady_running(self):
        def speed(elapsed):
            return 2.4 if elapsed < 600 else 3.1

        result = identify(series(30 * 60, speed=speed))
        self.assertTrue(result["segments"])
        self.assertTrue(all(segment["start_offset_seconds"] >= 600 for segment in result["segments"]))

    def test_interval_session_is_rejected_as_unstable(self):
        def speed(elapsed):
            return 4.2 if int(elapsed // 60) % 2 == 0 else 2.4

        result = identify(series(30 * 60, speed=speed))
        self.assertEqual(result["segments"], [])
        self.assertGreater(result["diagnostics"]["rejections"]["SPEED_UNSTABLE"], 0)

    def test_uphill_then_downhill_is_not_flat(self):
        def altitude(elapsed):
            if elapsed < 1200:
                return 40.0
            if elapsed < 1500:
                return 40.0 + (elapsed - 1200) * 0.12
            if elapsed < 1800:
                return 76.0 - (elapsed - 1500) * 0.12
            return 40.0

        result = identify(series(40 * 60, altitude=altitude, speed=3.0))
        crossing = [
            segment
            for segment in result["segments"]
            if segment["start_offset_seconds"] < 1500 < segment["end_offset_seconds"]
            or segment["start_offset_seconds"] < 1800 and segment["end_offset_seconds"] > 1500
        ]
        self.assertEqual(crossing, [])
        reasons = result["diagnostics"]["rejections"]
        self.assertGreater(reasons["VARIABLE_TERRAIN"] + reasons["EXCESSIVE_GRADE"], 0)

    def test_long_steady_uphill_is_rejected(self):
        result = identify(series(30 * 60, altitude=lambda elapsed: 40.0 + elapsed * 0.08, speed=3.0))
        self.assertEqual(result["segments"], [])
        self.assertGreater(result["diagnostics"]["rejections"]["EXCESSIVE_GRADE"], 0)

    def test_short_traffic_stop_splits_segments(self):
        def speed(elapsed):
            return 0.2 if 1200 <= elapsed < 1212 else 3.0

        result = identify(series(40 * 60, speed=speed))
        for segment in result["segments"]:
            self.assertFalse(segment["start_offset_seconds"] < 1200 < segment["end_offset_seconds"])
        self.assertGreater(result["diagnostics"]["rejections"]["STOP_DETECTED"], 0)

    def test_long_pause_is_not_crossed(self):
        frame = series(40 * 60)
        pause = (frame["timestamp"] >= START + timedelta(seconds=1300)) & (
            frame["timestamp"] < START + timedelta(seconds=1400)
        )
        frame = frame.loc[~pause].reset_index(drop=True)
        result = identify(frame)
        for segment in result["segments"]:
            self.assertFalse(segment["start_offset_seconds"] < 1300 < segment["end_offset_seconds"])

    def test_gps_spike_does_not_destroy_steady_run(self):
        frame = series(40 * 60)
        frame.loc[900, "speed"] = 12.0
        result = identify(frame)
        self.assertTrue(result["segments"])
        self.assertTrue(all(segment["mean_speed_mps"] < 4.0 for segment in result["segments"]))

    def test_altitude_noise_still_allows_flat_segments(self):
        rng = np.random.default_rng(3)
        frame = series(30 * 60)
        frame["altitude"] = 40.0 + rng.normal(0.0, 0.4, size=len(frame))
        result = identify(frame)
        self.assertTrue(result["segments"])

    def test_missing_altitude_returns_grade_unknown(self):
        frame = series(30 * 60)
        frame["altitude"] = np.nan
        result = identify(frame)
        self.assertEqual(result["segments"], [])
        self.assertTrue(result["grade_unknown_segments"])
        self.assertIn("grade_unknown", result["grade_unknown_segments"][0]["quality_flags"])
        self.assertIsNone(result["grade_unknown_segments"][0]["mean_grade_pct"])

    def test_missing_heart_rate_rejects_segments(self):
        frame = series(30 * 60)
        frame["heart_rate"] = np.nan
        result = identify(frame)
        self.assertEqual(result["segments"], [])
        self.assertGreater(result["diagnostics"]["rejections"]["MISSING_HEART_RATE"], 0)

    def test_irregular_sampling_matches_one_second_selection(self):
        regular = identify(series(30 * 60, dt=1.0))
        irregular = identify(series(30 * 60, dt=1.7))
        self.assertTrue(regular["segments"])
        self.assertTrue(irregular["segments"])
        self.assertAlmostEqual(
            regular["segments"][0]["mean_speed_mps"],
            irregular["segments"][0]["mean_speed_mps"],
            places=2,
        )
        self.assertGreaterEqual(len(irregular["segments"]), 1)

    def test_duplicate_and_unsorted_records_are_deterministic(self):
        frame = series(30 * 60)
        messy = pd.concat([frame.iloc[::-1], frame.iloc[[10, 10]]], ignore_index=True)
        first = identify(messy)
        second = identify(messy)
        self.assertEqual(first["segments"], second["segments"])
        self.assertTrue(first["segments"])

    def test_short_and_empty_series(self):
        short = identify(series(120))
        empty = identify(pd.DataFrame(columns=["timestamp", "speed", "heart_rate"]))
        self.assertEqual(short["segments"], [])
        self.assertEqual(empty["segments"], [])
        self.assertGreaterEqual(short["diagnostics"]["rejections"]["TOO_SHORT"], 1)

    def test_repeated_runs_are_identical(self):
        frame = series(25 * 60)
        self.assertEqual(identify(frame), identify(frame))

    def test_runtime_scales_for_large_series(self):
        timings = {}
        for size in (5000, 20000, 50000):
            frame = series(size - 1, dt=1.0)
            started = time.perf_counter()
            result = identify(frame)
            timings[size] = time.perf_counter() - started
            self.assertGreaterEqual(result["diagnostics"]["candidates_evaluated"], 0)
        print(f"steady-segment runtime seconds: {timings}")
        self.assertLess(timings[50000], 20.0)
        self.assertLess(timings[50000] / max(timings[5000], 1e-6), 20.0)
