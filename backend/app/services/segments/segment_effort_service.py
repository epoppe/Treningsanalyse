"""Beregn måltall for én segmentpassering fra tidsserien i intervallet."""

from __future__ import annotations

from typing import Optional

import numpy as np

from .config import DEFAULT_CONFIG, SegmentConfig
from .segment_matching_service import Passage
from .segment_quality_service import quality_level, timing_quality
from .segment_track import SegmentPoint, SegmentTrack


def _window(track: SegmentTrack, passage: Passage) -> list[SegmentPoint]:
    if passage.start_epoch is None or passage.end_epoch is None:
        return []
    return [
        point
        for point in track.points
        if point.epoch is not None and passage.start_epoch <= point.epoch <= passage.end_epoch
    ]


def _time_weighted(points: list[SegmentPoint], getter) -> Optional[float]:
    samples = []
    for left, right in zip(points, points[1:]):
        value_left = getter(left)
        value_right = getter(right)
        if value_left is None or value_right is None or left.epoch is None or right.epoch is None:
            continue
        dt = right.epoch - left.epoch
        if dt <= 0:
            continue
        samples.append(((value_left + value_right) / 2.0, dt))
    if not samples:
        values = [getter(point) for point in points if getter(point) is not None]
        if not values:
            return None
        return float(np.mean(values))
    total_w = sum(weight for _value, weight in samples)
    if total_w <= 0:
        return None
    return sum(value * weight for value, weight in samples) / total_w


def _coverage(points: list[SegmentPoint], getter) -> Optional[float]:
    if not points:
        return None
    present = sum(1 for point in points if getter(point) is not None)
    return present / len(points)


def effort_metrics(
    track: SegmentTrack,
    passage: Passage,
    segment_length_m: float,
    *,
    activity_type: Optional[str] = None,
    activity_distance_m: Optional[float] = None,
    weight_kg: Optional[float] = None,
    config: SegmentConfig = DEFAULT_CONFIG,
) -> dict:
    points = _window(track, passage)
    flags = list(passage.flags)
    hr_values = [point.heart_rate for point in points if point.heart_rate is not None]
    if not hr_values:
        flags.append("MISSING_HEART_RATE")
    hr_coverage = _coverage(points, lambda point: point.heart_rate)
    moving = 0.0
    paused = 0.0
    pause_run = 0.0
    for left, right in zip(points, points[1:]):
        if left.epoch is None or right.epoch is None:
            continue
        dt = right.epoch - left.epoch
        if dt <= 0 or dt > config.max_gap_seconds:
            continue
        speed = left.speed_mps
        if speed is None and left.distance_m is not None and right.distance_m is not None and dt > 0:
            speed = max(0.0, (right.distance_m - left.distance_m) / dt)
        if speed is not None and speed < config.moving_speed_mps:
            paused += dt
            pause_run += dt
        else:
            moving += dt
            pause_run = 0.0
        if pause_run >= config.pause_seconds and "PAUSE_DETECTED" not in flags:
            flags.append("PAUSE_DETECTED")

    altitudes = [point.altitude for point in points if point.altitude is not None]
    gain = loss = net = grade = None
    if len(altitudes) >= 3:
        gain = 0.0
        loss = 0.0
        for left, right in zip(altitudes, altitudes[1:]):
            delta = right - left
            if delta > 0.4:
                gain += delta
            elif delta < -0.4:
                loss += -delta
        net = altitudes[-1] - altitudes[0]
        if passage.actual_distance_m:
            grade = net / passage.actual_distance_m

    elapsed = passage.elapsed_seconds
    pace = None
    speed_kmh = None
    if elapsed and segment_length_m > 0:
        pace = elapsed / (segment_length_m / 1000.0)
        speed_kmh = (segment_length_m / elapsed) * 3.6

    first_epoch = track.points[0].epoch if track.points else None
    time_before = None
    if passage.start_epoch is not None and first_epoch is not None:
        time_before = max(0.0, passage.start_epoch - first_epoch)
    fraction = None
    if passage.start_distance_m is not None and activity_distance_m:
        fraction = passage.start_distance_m / activity_distance_m

    power = _time_weighted(points, lambda point: point.power)
    power_per_kg = None
    if power is not None and weight_kg:
        power_per_kg = power / weight_kg

    temps = [point.temperature for point in points if point.temperature is not None]
    quality = quality_level(passage.approved, flags, passage.coverage, passage.timing_precision_s)
    return {
        "elapsedSeconds": elapsed,
        "movingSeconds": moving if points else None,
        "pausedSeconds": paused if points else None,
        "averagePace": pace,
        "averageSpeedKmh": speed_kmh,
        "averageHr": _time_weighted(points, lambda point: point.heart_rate),
        "medianHr": float(np.median(hr_values)) if hr_values else None,
        "maximumHr": max(hr_values) if hr_values else None,
        "startHr": points[0].heart_rate if points else None,
        "endHr": points[-1].heart_rate if points else None,
        "hrChange": (points[-1].heart_rate - points[0].heart_rate)
        if points and points[0].heart_rate is not None and points[-1].heart_rate is not None
        else None,
        "hrCoverage": hr_coverage,
        "averageCadence": _time_weighted(points, lambda point: point.cadence),
        "averagePower": power,
        "powerPerKg": power_per_kg,
        "temperature": float(np.mean(temps)) if temps else None,
        "elevationGainM": gain,
        "elevationLossM": loss,
        "netElevationM": net,
        "averageGrade": grade,
        "distanceBeforeM": passage.start_distance_m,
        "timeBeforeS": time_before,
        "activityFractionBefore": fraction,
        "activityType": activity_type,
        "gpsCoverage": passage.coverage,
        "quality": quality,
        "timingQuality": timing_quality(passage.timing_precision_s, flags),
        "qualityFlags": sorted(set(flags)),
        "rankable": passage.rankable and quality in {"HIGH", "MEDIUM"},
    }
