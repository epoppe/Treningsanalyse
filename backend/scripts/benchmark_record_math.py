"""Mål rekordmatematikk på syntetiske serier. Skriver ikke til databasen."""

from __future__ import annotations

import json
import statistics
import time
import tracemalloc

from app.services.records.record_math import (
    best_hr_caps_for_distance,
    reference_hr_capped_distance,
    series_from_constant_speed,
)


def bench(points: int) -> dict:
    series = series_from_constant_speed(3 * (points - 1), 3.0, dt=1.0, hr=140.0)
    caps = list(range(120, 171, 5))
    for _ in range(2):
        best_hr_caps_for_distance(series, 1000, caps)
    times = []
    for _ in range(10):
        started = time.perf_counter()
        best_hr_caps_for_distance(series, 1000, caps)
        times.append(time.perf_counter() - started)
    tracemalloc.start()
    result = best_hr_caps_for_distance(series, 1000, caps)
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    ordered = sorted(times)
    return {
        "points": points,
        "median_s": round(statistics.median(times), 4),
        "p95_s": round(ordered[int(round(0.95 * (len(ordered) - 1)))], 4),
        "peak_kib": round(peak / 1024, 1),
        "caps_found": sum(1 for value in result.values() if value is not None),
    }


def main() -> None:
    rows = [bench(size) for size in (5000, 10000, 20000)]
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
