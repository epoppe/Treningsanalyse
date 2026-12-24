"""Klassifiser segmentlengde, topografi, geometri og navn."""

from __future__ import annotations

from typing import Optional

import numpy as np

from ..routes.geo import haversine_m, path_length_m
from .config import DEFAULT_CONFIG, SegmentConfig


def length_class(distance_m: float) -> str:
    if distance_m < 200:
        return "SHORT_SPRINT"
    if distance_m < 400:
        return "SPRINT"
    if distance_m < 800:
        return "MIDDLE_DISTANCE"
    if distance_m < 1500:
        return "SHORT_DISTANCE"
    if distance_m < 3000:
        return "MEDIUM_DISTANCE"
    if distance_m < 5000:
        return "LONG_DISTANCE"
    return "EXTENDED_DISTANCE"


def _smooth(values: list[float], window: int) -> list[float]:
    if not values:
        return []
    radius = max(1, window // 2)
    smoothed = []
    for index in range(len(values)):
        chunk = values[max(0, index - radius) : index + radius + 1]
        smoothed.append(float(np.median(chunk)))
    return smoothed


def elevation_stats(points: list[list[float]], altitudes: list[Optional[float]]) -> dict:
    pairs = [(point, alt) for point, alt in zip(points, altitudes) if alt is not None]
    if len(pairs) < 4:
        return {
            "topography": "UNKNOWN",
            "gradeClass": None,
            "elevationGainM": None,
            "elevationLossM": None,
            "averageGrade": None,
            "netElevationM": None,
        }
    coords = [item[0] for item in pairs]
    raw = [float(item[1]) for item in pairs]
    step = 10.0
    window = max(3, int(DEFAULT_CONFIG.elevation_smooth_m / step))
    smooth = _smooth(raw, window)
    gain = 0.0
    loss = 0.0
    local_grades = []
    distance = 0.0
    for index in range(1, len(coords)):
        span = haversine_m(coords[index - 1][0], coords[index - 1][1], coords[index][0], coords[index][1])
        delta = smooth[index] - smooth[index - 1]
        distance += span
        if delta > 0.4:
            gain += delta
        elif delta < -0.4:
            loss += -delta
        if span >= 5:
            local_grades.append(delta / span)
    net = smooth[-1] - smooth[0]
    average = (net / distance) if distance > 0 else None
    variation = gain + loss
    abs_grades = [abs(grade) for grade in local_grades]
    median_abs = float(np.median(abs_grades)) if abs_grades else 0.0
    if average is None:
        topography = "UNKNOWN"
    elif abs(average) < 0.01 and variation < max(12.0, distance * 0.015) and median_abs < 0.02:
        topography = "FLAT"
    elif average >= 0.01 and loss < gain * 0.45:
        topography = "UPHILL"
    elif average <= -0.01 and gain < loss * 0.45:
        topography = "DOWNHILL"
    elif variation >= max(20.0, distance * 0.03):
        topography = "ROLLING"
    else:
        topography = "MIXED"
    grade_class = None
    if average is not None and topography in {"UPHILL", "DOWNHILL"}:
        magnitude = abs(average) * 100
        prefix = "UP" if average > 0 else "DOWN"
        if magnitude < 1:
            grade_class = "FLAT"
        elif magnitude < 3:
            grade_class = f"{prefix}_GENTLE"
        elif magnitude < 5:
            grade_class = f"{prefix}_MODERATE"
        elif magnitude < 8:
            grade_class = f"{prefix}_STEEP"
        else:
            grade_class = f"{prefix}_VERY_STEEP"
    return {
        "topography": topography,
        "gradeClass": grade_class,
        "elevationGainM": round(gain, 1),
        "elevationLossM": round(loss, 1),
        "averageGrade": None if average is None else round(average, 4),
        "netElevationM": round(net, 1),
    }


def geometry_type(points: list[list[float]]) -> str:
    if len(points) < 3:
        return "OTHER"
    array = np.asarray(points, dtype=float)
    length = path_length_m(array)
    if length <= 0:
        return "OTHER"
    direct = haversine_m(points[0][0], points[0][1], points[-1][0], points[-1][1])
    if direct <= 40 and length >= 200:
        return "LOOP"
    if direct / length >= 0.92:
        return "STRAIGHT"
    # Frem og tilbake: midtpunktet er langt fra start, og slutten er nær start — håndteres som LOOP når endene møtes.
    mid = points[len(points) // 2]
    if haversine_m(points[0][0], points[0][1], points[-1][0], points[-1][1]) < 60 and haversine_m(
        points[0][0], points[0][1], mid[0], mid[1]
    ) > length * 0.3:
        return "OUT_AND_BACK"
    return "CURVED"


def auto_name(topography: str, distance_m: float, average_grade: Optional[float]) -> str:
    if distance_m >= 1000:
        length = f"{distance_m / 1000:.2f} km".replace(".", ",")
    else:
        length = f"{int(round(distance_m))} m"
    if topography == "UPHILL":
        grade = "" if average_grade is None else f" – {abs(average_grade) * 100:.1f} %".replace(".", ",")
        return f"Motbakke – {length}{grade}"
    if topography == "DOWNHILL":
        grade = "" if average_grade is None else f" – {abs(average_grade) * 100:.1f} %".replace(".", ",")
        return f"Nedoverbakke – {length}{grade}"
    if topography == "FLAT":
        return f"Flat strekning – {length}"
    if topography == "ROLLING":
        return f"Kupert strekning – {length}"
    return f"Strekning – {length}"


def classify_segment(points: list[list[float]], altitudes: list[Optional[float]], distance_m: float) -> dict:
    elevation = elevation_stats(points, altitudes)
    return {
        "lengthClass": length_class(distance_m),
        "geometryType": geometry_type(points),
        **elevation,
        "name": auto_name(elevation["topography"], distance_m, elevation["averageGrade"]),
    }


def steepest_window(points: list[list[float]], altitudes: list[Optional[float]], window_m: float) -> Optional[float]:
    pairs = [(point, alt) for point, alt in zip(points, altitudes) if alt is not None]
    if len(pairs) < 3:
        return None
    best = None
    start = 0
    traveled = 0.0
    gain_start_alt = float(pairs[0][1])
    for index in range(1, len(pairs)):
        traveled += haversine_m(pairs[index - 1][0][0], pairs[index - 1][0][1], pairs[index][0][0], pairs[index][0][1])
        while start < index and traveled > window_m:
            traveled -= haversine_m(pairs[start][0][0], pairs[start][0][1], pairs[start + 1][0][0], pairs[start + 1][0][1])
            start += 1
            gain_start_alt = float(pairs[start][1])
        if traveled >= window_m * 0.9:
            grade = (float(pairs[index][1]) - gain_start_alt) / max(traveled, 1.0)
            if best is None or grade > best:
                best = grade
    return None if best is None else round(best, 4)
