"""Fremgang ved fast puls med segmentjustert glidende snitt."""

from __future__ import annotations

import unittest
from datetime import date

from app.services.progress_at_hr_service import (
    build_progress,
    collapse_flat_points,
    collapse_segment_points,
    history_start,
    month_sample_dates,
    same_segment_rolling,
)


def effort(
    activity_id: str,
    day: str,
    segment_id: str,
    speed: float,
    hr: float = 140,
    *,
    before: float = 900,
    name: str | None = None,
) -> dict:
    return {
        "kind": "segment_effort",
        "activityId": activity_id,
        "activityDate": day,
        "segmentId": segment_id,
        "segmentName": name or segment_id,
        "segmentDistanceM": 400,
        "speedKmh": speed,
        "speedMps": speed / 3.6,
        "averageHr": hr,
        "heartRateCoverage": 0.98,
        "gpsCoverage": 0.99,
        "durationBeforeS": before,
        "elapsedSeconds": 960,
        "pausedSeconds": 0,
        "approved": True,
        "quality": "HIGH",
    }


def steady(activity_id: str, day: str, speed: float, hr: float = 141) -> dict:
    return {
        "kind": "steady_window",
        "activityId": activity_id,
        "activityDate": day,
        "speedKmh": speed,
        "speedMps": speed / 3.6,
        "averageHr": hr,
        "heartRateCoverage": 0.97,
        "durationBeforeS": 800,
        "elapsedSeconds": 240,
        "pausedSeconds": 0,
        "approved": True,
        "quality": "MEDIUM",
    }


class ProgressAtHrTests(unittest.TestCase):
    def test_history_window_covers_ten_years(self):
        self.assertEqual(history_start(date(2027, 1, 2)), date(2017, 1, 3))

    def test_month_samples_include_as_of(self):
        samples = month_sample_dates(date(2026, 11, 10), date(2027, 1, 2))
        self.assertEqual(samples[0], date(2026, 11, 30))
        self.assertEqual(samples[-1], date(2027, 1, 2))

    def test_warmup_and_heart_rate_filter(self):
        rows = [
            effort("a1", "2026-06-01", "hill", 8.0),
            effort("a2", "2026-06-02", "hill", 9.0, before=120),
            effort("a3", "2026-06-03", "hill", 8.5, hr=150),
        ]
        payload = build_progress(rows, [], as_of=date(2026, 6, 30), target_hr=140, years=1)
        self.assertEqual(payload["observationCount"], 1)
        self.assertTrue(all(point["rollingMeanKmh"] is None for point in payload["sameSegment"]["points"]))

    def test_segments_shorter_than_ten_minutes_are_excluded(self):
        short = effort("a1", "2026-06-01", "hill", 8.0)
        short["elapsedSeconds"] = 9 * 60
        exact = effort("a2", "2026-06-02", "hill", 8.2)
        exact["elapsedSeconds"] = 10 * 60
        payload = build_progress([short, exact], [], as_of=date(2026, 6, 30), target_hr=140, years=1)
        self.assertEqual(payload["observationCount"], 1)
        self.assertEqual(payload["minSegmentSeconds"], 600)

    def test_same_segment_rolling_ignores_terrain_mix(self):
        points = collapse_segment_points([
            effort("a1", "2026-01-10", "slow-hill", 6.0),
            effort("a2", "2026-02-10", "slow-hill", 6.0),
            effort("a3", "2026-04-10", "fast-flat", 10.0),
            effort("a4", "2026-05-10", "fast-flat", 10.0),
            effort("a5", "2026-06-10", "slow-hill", 6.6),
            effort("a6", "2026-06-20", "slow-hill", 6.6),
        ])
        series = same_segment_rolling(points, [date(2026, 2, 28), date(2026, 6, 30)])
        february = series["points"][0]["rollingMeanKmh"]
        june = series["points"][1]["rollingMeanKmh"]
        self.assertIsNotNone(february)
        self.assertIsNotNone(june)
        self.assertGreater(june, february)
        self.assertEqual(series["points"][1]["segments"], 2)

    def test_comparable_segments_and_flat_rolling_mean(self):
        geographic = [
            effort("r1", "2025-03-01", "hill-a", 8.0, name="Motbakke A"),
            effort("r2", "2025-04-01", "hill-a", 8.0, name="Motbakke A"),
            effort("c1", "2026-03-01", "hill-a", 8.4, name="Motbakke A"),
            effort("c2", "2026-04-01", "hill-a", 8.4, name="Motbakke A"),
            effort("other", "2026-04-02", "hill-b", 7.5, name="Motbakke B"),
        ]
        flat = [
            steady("f1", "2026-05-01", 9.0),
            steady("f2", "2026-06-01", 9.4),
            steady("f3", "2026-06-15", 11.0, hr=160),
        ]
        payload = build_progress(geographic, flat, as_of=date(2026, 6, 30), target_hr=140, years=2)
        comparable = payload["comparableSegments"]
        self.assertEqual(comparable["sharedCount"], 1)
        self.assertAlmostEqual(comparable["segments"][0]["changePct"], 5.0)
        june = next(point for point in payload["flatSpeed"]["points"] if point["date"] == "2026-06-30")
        self.assertAlmostEqual(june["rollingMeanKmh"], 9.2)
        self.assertEqual(june["activities"], 2)
        self.assertEqual(len(collapse_flat_points(flat[:2])), 2)
        self.assertIn("glidende snitt", payload["summary"])


if __name__ == "__main__":
    unittest.main()
