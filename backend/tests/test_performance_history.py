"""Syntetiske fasiter for historisk formutvikling."""

from __future__ import annotations

import unittest
from datetime import date, timedelta

from app.services.performance_history.analysis import (
    distances,
    durability,
    fixed_metric,
    historical_peaks,
    intensity_profile,
)
from app.services.performance_history.stats import classify_change, period_bounds, rolling_median, speed_kmh_from_pace


PERIODS = {
    "preset": "custom",
    "currentFrom": date(2026, 4, 1),
    "currentTo": date(2026, 6, 29),
    "referenceFrom": date(2026, 1, 1),
    "referenceTo": date(2026, 3, 31),
}


def effort(
    activity_id: str,
    day: str,
    segment_id: str,
    speed: float,
    hr: float,
    *,
    direction: str = "FORWARD",
    temperature: float = 8.0,
    distance_before: float = 4000,
    duration_before: float = 1200,
    distance_m: float = 1000,
    elapsed: float | None = None,
    gain: float = 2,
    grade: float = 0.0,
    topography: str = "FLAT",
    passage: int = 1,
) -> dict:
    seconds = elapsed if elapsed is not None else (distance_m / (speed / 3.6))
    return {
        "observationId": f"{activity_id}-{segment_id}-{passage}",
        "kind": "segment_effort",
        "activityId": activity_id,
        "activityDate": day,
        "routeId": "route-1",
        "segmentId": segment_id,
        "segmentName": segment_id,
        "direction": direction,
        "topography": topography,
        "distanceM": distance_m,
        "segmentDistanceM": distance_m,
        "elapsedSeconds": seconds,
        "pausedSeconds": 0,
        "speedKmh": speed,
        "speedMps": speed / 3.6,
        "averageHr": hr,
        "heartRateCoverage": 0.98,
        "gpsCoverage": 0.99,
        "temperature": temperature,
        "distanceBeforeM": distance_before,
        "durationBeforeS": duration_before,
        "activityType": "running",
        "quality": "HIGH",
        "approved": True,
        "elevationGainM": gain,
        "averageGrade": grade,
        "valueKind": "observed",
        "passageNumber": passage,
    }


def spread(start: date, count: int, builder) -> list[dict]:
    rows = []
    for index in range(count):
        day = (start + timedelta(days=index * 3)).isoformat()
        rows.append(builder(index, day))
    return rows


class PerformanceHistoryTests(unittest.TestCase):
    def test_identical_periods_are_stable(self):
        rows = []
        rows += spread(date(2026, 1, 2), 10, lambda i, day: effort(f"r{i}", day, "flat", 12.0, 145))
        rows += spread(date(2026, 4, 2), 10, lambda i, day: effort(f"c{i}", day, "flat", 12.0, 145))
        result = fixed_metric(rows, [], PERIODS, mode="hr", target=145, method="direct", filters={})
        self.assertAlmostEqual(result["result"]["changePct"], 0.0, places=6)
        self.assertIn(result["result"]["classification"], {"STABLE", "UNCERTAIN"})

    def test_higher_speed_at_same_hr(self):
        rows = []
        rows += spread(date(2026, 1, 2), 10, lambda i, day: effort(f"r{i}", day, "flat", 12.0, 145))
        rows += spread(date(2026, 4, 2), 10, lambda i, day: effort(f"c{i}", day, "flat", 12.6, 145))
        result = fixed_metric(rows, [], PERIODS, mode="hr", target=145, method="direct", filters={})
        self.assertAlmostEqual(result["result"]["changePct"], 5.0, places=5)
        self.assertLess(result["paceChangeSecondsPerKm"], 0)

    def test_lower_hr_at_same_speed(self):
        rows = []
        rows += spread(date(2026, 1, 2), 10, lambda i, day: effort(f"r{i}", day, "flat", 12.0, 150))
        rows += spread(date(2026, 4, 2), 10, lambda i, day: effort(f"c{i}", day, "flat", 12.0, 144))
        result = fixed_metric(rows, [], PERIODS, mode="speed", target=12.0, method="direct", filters={})
        self.assertAlmostEqual(result["result"]["change"], -6.0, places=5)

    def test_higher_speed_with_higher_hr_is_not_fixed_hr_gain(self):
        rows = []
        rows += spread(date(2026, 1, 2), 10, lambda i, day: effort(f"r{i}", day, "flat", 12.0, 145))
        rows += spread(date(2026, 4, 2), 10, lambda i, day: effort(f"c{i}", day, "flat", 13.2, 160))
        result = fixed_metric(rows, [], PERIODS, mode="hr", target=145, method="direct", filters={})
        self.assertIsNone(result["result"]["current"])
        self.assertEqual(result["result"]["classification"], "INSUFFICIENT_DATA")

    def test_too_few_observations(self):
        rows = [
            effort("a", "2026-01-10", "flat", 12.0, 145),
            effort("b", "2026-04-10", "flat", 12.4, 145),
        ]
        result = fixed_metric(rows, [], PERIODS, mode="hr", target=145, method="direct", filters={})
        self.assertEqual(result["result"]["confidence"], "INSUFFICIENT")
        self.assertIn("For få sammenlignbare aktiviteter", result["result"]["insufficientText"])

    def test_missing_gps_and_hr_are_excluded(self):
        missing_gps = effort("a", "2026-04-10", "flat", 12.0, 145)
        missing_gps["gpsCoverage"] = 0.2
        missing_hr = effort("b", "2026-04-11", "flat", 12.0, 145)
        missing_hr["averageHr"] = None
        missing_hr["heartRateCoverage"] = 0.1
        result = fixed_metric([missing_gps, missing_hr], [], PERIODS, mode="hr", target=145, method="direct", filters={})
        self.assertGreaterEqual(result["exclusionCounts"].get("LOW_GPS_COVERAGE", 0), 1)
        self.assertGreaterEqual(result["exclusionCounts"].get("MISSING_HEART_RATE", 0), 1)

    def test_opposite_direction_is_excluded(self):
        rows = spread(date(2026, 4, 2), 6, lambda i, day: effort(f"c{i}", day, "flat", 12.0, 145, direction="REVERSE"))
        result = fixed_metric(rows, [], PERIODS, mode="hr", target=145, method="direct", filters={"direction": "FORWARD"})
        self.assertEqual(result["included"], 0)
        self.assertGreaterEqual(result["exclusionCounts"].get("DIRECTION", 0), 1)

    def test_dataset_a_intensity_shift_is_not_sure_improvement(self):
        rows = []
        rows += spread(date(2026, 1, 2), 10, lambda i, day: effort(f"r{i}", day, "flat", 11.0, 140))
        rows += spread(date(2026, 4, 2), 10, lambda i, day: effort(f"c{i}", day, "flat", 12.5, 158))
        result = fixed_metric(rows, [], PERIODS, mode="hr", target=145, method="direct", filters={})
        self.assertNotEqual(result["result"]["classification"], "CLEAR_IMPROVEMENT")

    def test_dataset_b_finds_five_percent(self):
        rows = []
        rows += spread(date(2026, 1, 2), 12, lambda i, day: effort(f"r{i}", day, "flat", 12.0, 145))
        rows += spread(date(2026, 4, 2), 12, lambda i, day: effort(f"c{i}", day, "flat", 12.6, 145))
        result = fixed_metric(rows, [], PERIODS, mode="hr", target=145, method="direct", filters={})
        self.assertAlmostEqual(result["result"]["changePct"], 5.0, delta=0.2)

    def test_dataset_c_segment_mix_does_not_create_gain(self):
        rows = []
        for index in range(10):
            day = (date(2026, 1, 2) + timedelta(days=index * 3)).isoformat()
            rows.append(effort(f"r{index}", day, "fast", 13.0, 145))
            rows.append(effort(f"r{index}", day, "slow", 11.0, 145, passage=2))
        for index in range(10):
            day = (date(2026, 4, 2) + timedelta(days=index * 3)).isoformat()
            rows.append(effort(f"c{index}", day, "fast", 13.0, 145))
            for passage in range(2, 8):
                rows.append(effort(f"c{index}", day, "slow", 11.0, 145, passage=passage))
        result = fixed_metric(rows, [], PERIODS, mode="hr", target=145, method="direct", filters={})
        self.assertAlmostEqual(result["result"]["change"] or 0.0, 0.0, places=5)
        self.assertNotEqual(result["result"]["classification"], "CLEAR_IMPROVEMENT")

    def test_dataset_d_repeated_activity_does_not_raise_confidence(self):
        rows = []
        for passage in range(1, 30):
            rows.append(effort("same-ref", "2026-02-01", "flat", 12.0, 145, passage=passage))
            rows.append(effort("same-cur", "2026-05-01", "flat", 12.6, 145, passage=passage))
        result = fixed_metric(rows, [], PERIODS, mode="hr", target=145, method="direct", filters={})
        self.assertEqual(result["result"]["currentBasis"]["activityDays"], 1)
        self.assertEqual(result["result"]["confidence"], "INSUFFICIENT")

    def test_no_extrapolation_outside_observed_hr(self):
        steady = []
        for index in range(8):
            day = (date(2026, 4, 2) + timedelta(days=index * 3)).isoformat()
            for hr, speed in ((130, 10.0), (140, 11.0), (150, 12.0)):
                row = effort(f"c{index}", day, "flat", speed, hr)
                row["kind"] = "steady_window"
                row["observationId"] = f"s-{index}-{hr}"
                steady.append(row)
        result = fixed_metric([], steady, PERIODS, mode="hr", target=175, method="modeled", filters={})
        self.assertIsNone(result["modeled"]["current"])

    def test_no_extrapolation_outside_observed_speed(self):
        steady = []
        for index in range(8):
            day = (date(2026, 4, 2) + timedelta(days=index * 3)).isoformat()
            for speed, hr in ((10.0, 140), (11.0, 148), (12.0, 155)):
                row = effort(f"c{index}", day, "flat", speed, hr)
                row["kind"] = "steady_window"
                row["observationId"] = f"s-{index}-{speed}"
                steady.append(row)
        result = fixed_metric([], steady, PERIODS, mode="speed", target=16.0, method="modeled", filters={})
        self.assertIsNone(result["modeled"]["current"])

    def test_temperature_gap_is_warned(self):
        rows = []
        rows += spread(date(2026, 1, 2), 10, lambda i, day: effort(f"r{i}", day, "flat", 12.0, 145, temperature=-2))
        rows += spread(date(2026, 4, 2), 10, lambda i, day: effort(f"c{i}", day, "flat", 12.4, 145, temperature=18))
        result = fixed_metric(rows, [], PERIODS, mode="hr", target=145, method="direct", filters={})
        self.assertIn("TEMPERATURE_GAP", result["result"]["context"]["warnings"])

    def test_future_observations_are_not_used_in_causal_trend(self):
        points = [
            (date(2026, 1, 1), 12.0),
            (date(2026, 1, 10), 12.2),
            (date(2026, 3, 1), 20.0),
        ]
        series = rolling_median(points, 90, 45)
        self.assertAlmostEqual(series[0]["value"], 12.0)
        self.assertAlmostEqual(series[1]["value"], 12.1)
        self.assertTrue(series[2]["breakBefore"])

    def test_pace_format_input(self):
        self.assertAlmostEqual(speed_kmh_from_pace("4:58"), 3600 / 298, places=5)
        self.assertIsNone(speed_kmh_from_pace("ugyldig"))

    def test_wide_interval_around_zero_is_uncertain(self):
        label = classify_change(0.2, (-4.0, 4.0), practical=1.5, confidence="MODERATE", higher_is_better=True)
        self.assertEqual(label, "UNCERTAIN")

    def test_durability_lower_prior_intensity_is_flagged(self):
        rows = []
        for index in range(8):
            ref_day = (date(2026, 1, 2) + timedelta(days=index * 3)).isoformat()
            cur_day = (date(2026, 4, 2) + timedelta(days=index * 3)).isoformat()
            rows.append(effort(f"r{index}", ref_day, "flat", 12.0, 150, distance_before=4000, duration_before=1200))
            rows.append(effort(f"r{index}b", ref_day, "flat", 12.0, 158, distance_before=16000, duration_before=4800, passage=2))
            rows.append(effort(f"c{index}", cur_day, "flat", 12.0, 140, distance_before=4000, duration_before=1200))
            rows.append(effort(f"c{index}b", cur_day, "flat", 12.0, 142, distance_before=16000, duration_before=4800, passage=2))
        result = durability(rows, PERIODS, target_hr=145, target_speed=12.0, grouping="distance", filters={})
        self.assertIsNotNone(result["historical"])
        self.assertTrue(result["historical"]["explainedByLowerPriorIntensity"])

    def test_same_segment_early_and_late_passage(self):
        rows = []
        for index in range(6):
            day = (date(2026, 4, 2) + timedelta(days=index * 3)).isoformat()
            rows.append(effort(f"c{index}", day, "flat", 12.0, 145, duration_before=900, passage=1))
            rows.append(effort(f"c{index}", day, "flat", 12.0, 155, duration_before=3600, passage=2))
        result = durability(rows, PERIODS, target_hr=145, target_speed=12.0, grouping="time", filters={})
        self.assertEqual(result["withinActivity"]["pairs"], 6)
        self.assertAlmostEqual(result["withinActivity"]["medianHrChangeBpm"], 10.0)

    def test_600m_uses_geographic_segment_not_duration(self):
        rows = spread(date(2026, 4, 2), 6, lambda i, day: effort(f"c{i}", day, "m600", 14.0, 160, distance_m=600, elapsed=150))
        rows.append(effort("long", "2026-04-20", "tenk", 12.0, 145, distance_m=10000, elapsed=600))
        result = distances(rows, PERIODS, 600, {})
        self.assertEqual(result["source"], "geographic_segment")
        self.assertTrue(result["notDurationCurve"])
        self.assertEqual(result["startType"], "UNKNOWN")
        self.assertAlmostEqual(result["bestCurrentSeconds"], 150.0, delta=1.0)

    def test_peak_ignores_single_extreme(self):
        points = []
        for index in range(8):
            day = (date(2026, 1, 2) + timedelta(days=index * 4)).isoformat()
            points.append({"activityDate": day, "activityId": f"a{index}", "value": 12.0})
        points.append({"activityDate": "2026-02-20", "activityId": "spike", "value": 18.0})
        peak = historical_peaks(points, window_days=90, higher_is_better=True, as_of=date(2026, 6, 1))
        self.assertIsNotNone(peak["peak"])
        self.assertLess(peak["peak"]["value"], 13.0)

    def test_period_default_is_90_days(self):
        bounds = period_bounds("90", date(2026, 6, 30), None, None, None, None)
        self.assertEqual((bounds["currentTo"] - bounds["currentFrom"]).days, 89)
        self.assertEqual(bounds["referenceTo"], date(2026, 4, 1))

    def test_intensity_profile_marks_missing_overlap(self):
        steady = []
        for index in range(6):
            ref = effort(f"r{index}", (date(2026, 1, 2) + timedelta(days=index * 3)).isoformat(), "flat", 9.0, 130)
            cur = effort(f"c{index}", (date(2026, 4, 2) + timedelta(days=index * 3)).isoformat(), "flat", 14.0, 160)
            ref["kind"] = "steady_window"
            cur["kind"] = "steady_window"
            steady.extend([ref, cur])
        profile = intensity_profile(steady, PERIODS)
        self.assertTrue(profile["overlap"]["missing"])

    def test_missing_geographic_overlap(self):
        rows = []
        rows += spread(date(2026, 1, 2), 8, lambda i, day: effort(f"r{i}", day, "north", 12.0, 145))
        rows += spread(date(2026, 4, 2), 8, lambda i, day: effort(f"c{i}", day, "south", 12.5, 145))
        result = fixed_metric(rows, [], PERIODS, mode="hr", target=145, method="direct", filters={})
        self.assertIn("LOW_GEOGRAPHIC_OVERLAP", result["result"]["context"]["warnings"])
        self.assertEqual(result["result"]["segmentBalance"]["sharedSegments"], 0)


if __name__ == "__main__":
    unittest.main()
