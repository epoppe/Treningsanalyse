"""Utvidet matematisk validering, nivå B.

Kjør fra backend:
    PYTHONPATH=. python scripts/validate_mathematical_accuracy.py
"""

from __future__ import annotations

import json
import statistics
import time

import numpy as np

from app.services.records.record_math import (
    best_distance_effort,
    best_duration_effort,
    effort_after_distance,
    effort_after_duration,
    time_weighted_hr,
)
from tests.property.series_builders import historical_activity, series_from_arrays
from tests.reference.distance_reference import best_distance_window, reference_best_600
from tests.reference.durability_reference import effort_after_distance as ref_after_distance
from tests.reference.durability_reference import effort_after_duration as ref_after_duration
from tests.reference.duration_reference import best_duration_window
from tests.reference.heart_rate_reference import window_hr

TOLERANCES = {
    "best_distance_effort": 1e-6,
    "best_duration_effort": 1e-6,
    "effort_after_distance": 1e-6,
    "effort_after_duration": 1e-6,
    "time_weighted_hr": 1e-6,
}


def _stats(values: list[float]) -> dict:
    if not values:
        return {"count": 0, "max": None, "median": None, "p95": None, "p99": None}
    ordered = sorted(values)
    def percentile(p: float) -> float:
        index = min(len(ordered) - 1, max(0, int(round((p / 100.0) * (len(ordered) - 1)))))
        return ordered[index]
    return {
        "count": len(ordered),
        "max": ordered[-1],
        "median": statistics.median(ordered),
        "p95": percentile(95),
        "p99": percentile(99),
    }


def _record(bucket: dict, name: str, deviation: float, failed: bool) -> None:
    bucket[name]["deviations"].append(deviation)
    bucket[name]["tests"] += 1
    if failed:
        bucket[name]["failures"] += 1
    else:
        bucket[name]["passed"] += 1


def _series_at_frequency(rng: np.random.Generator, dt: float, duration: float = 2400.0):
    steps = int(duration / dt)
    t = np.arange(0, duration + 1e-9, dt, dtype=float)
    speeds = rng.uniform(2.5, 4.5, steps)
    dist = np.r_[0.0, np.cumsum(dt * speeds)]
    if len(dist) != len(t):
        dist = np.interp(t, np.linspace(0, duration, len(dist)), dist)
    return t, dist


def run() -> dict:
    started = time.perf_counter()
    bucket = {
        name: {"tests": 0, "passed": 0, "failures": 0, "deviations": []}
        for name in TOLERANCES
    }
    rng = np.random.default_rng(7119)
    comparisons = 0
    for _ in range(1000):
        t, dist = historical_activity(rng)
        series = series_from_arrays(t, dist)
        pairs = [
            ("best_distance_effort", best_distance_effort(series, 600), reference_best_600(t, dist, 0.0), "elapsed_seconds", None),
            ("best_duration_effort", best_duration_effort(series, 600), best_duration_window(t, dist, 600), "distance_m", "distance_m"),
            ("effort_after_distance", effort_after_distance(series, 5000, 600), ref_after_distance(t, dist, series.speed, 5000, 600), "elapsed_seconds", "elapsed_seconds"),
            ("effort_after_duration", effort_after_duration(series, 1800, 600), ref_after_duration(t, dist, series.speed, 1800, 600), "elapsed_seconds", "elapsed_seconds"),
        ]
        for name, produced, expected, key, expected_key in pairs:
            comparisons += 1
            if produced is None or expected is None:
                _record(bucket, name, float("inf"), True)
                continue
            expected_value = expected if expected_key is None else expected[expected_key if expected_key != key or not isinstance(expected, dict) else key]
            if name == "best_distance_effort":
                expected_value = expected
            elif name == "best_duration_effort":
                expected_value = expected["distance_m"]
            else:
                expected_value = expected[key]
            deviation = abs(float(produced[key]) - float(expected_value))
            _record(bucket, name, deviation, deviation > TOLERANCES[name])

        hr_avg, _max_hr, _coverage = time_weighted_hr(series, 100.0, 400.0)
        ref_avg, _covered, _integral = window_hr(series.t, series.hr, 100.0, 400.0, series.hr_max_gap_s)
        comparisons += 1
        if hr_avg is None or ref_avg is None:
            _record(bucket, "time_weighted_hr", float("inf"), True)
        else:
            deviation = abs(hr_avg - ref_avg)
            _record(bucket, "time_weighted_hr", deviation, deviation > TOLERANCES["time_weighted_hr"])

    extra_rng = np.random.default_rng(7120)
    for dt in (1.0, 5.0, 10.0):
        for _ in range(40):
            t, dist = _series_at_frequency(extra_rng, dt)
            series = series_from_arrays(t, dist)
            target = 600.0
            produced = best_distance_effort(series, target)
            expected = best_distance_window(t, dist, target)
            comparisons += 1
            if produced is None or expected is None:
                _record(bucket, "best_distance_effort", float("inf"), True)
            else:
                deviation = abs(produced["elapsed_seconds"] - expected["elapsed_seconds"])
                _record(bucket, "best_distance_effort", deviation, deviation > TOLERANCES["best_distance_effort"])

    pause_rng = np.random.default_rng(7121)
    for _ in range(40):
        t = np.arange(0, 901, 5, dtype=float)
        speeds = pause_rng.uniform(2.5, 4.5, len(t) - 1)
        speeds[40:50] = 0.0
        dist = np.r_[0.0, np.cumsum(5 * speeds)]
        series = series_from_arrays(t, dist)
        produced = best_distance_effort(series, 400)
        expected = best_distance_window(t, dist, 400)
        comparisons += 1
        if produced is None or expected is None:
            _record(bucket, "best_distance_effort", float("inf"), True)
        else:
            deviation = abs(produced["elapsed_seconds"] - expected["elapsed_seconds"])
            _record(bucket, "best_distance_effort", deviation, deviation > TOLERANCES["best_distance_effort"])
        duration = best_duration_effort(series, 120)
        expected_duration = best_duration_window(t, dist, 120)
        comparisons += 1
        if duration is None or expected_duration is None:
            _record(bucket, "best_duration_effort", float("inf"), True)
        else:
            deviation = abs(duration["distance_m"] - expected_duration["distance_m"])
            _record(bucket, "best_duration_effort", deviation, deviation > TOLERANCES["best_duration_effort"])

    functions = {}
    for name, item in bucket.items():
        finite = [value for value in item["deviations"] if np.isfinite(value)]
        summary = _stats(finite)
        functions[name] = {
            "tests": item["tests"],
            "passed": item["passed"],
            "failures": item["failures"],
            "max_abs_deviation": summary["max"],
            "median_abs_deviation": summary["median"],
            "p95_abs_deviation": summary["p95"],
            "p99_abs_deviation": summary["p99"],
            "tolerance": TOLERANCES[name],
            "class": "exact_piecewise_linear",
        }
    report = {
        "seed_historical": 7119,
        "comparisons": comparisons,
        "seconds": time.perf_counter() - started,
        "functions": functions,
    }
    return report


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
