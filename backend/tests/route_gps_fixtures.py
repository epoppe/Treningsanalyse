"""Syntetiske GPS-spor for rutetester."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

import pandas as pd

from app.services.routes.geo import haversine_m


START = datetime(2026, 5, 1, 8, 0, tzinfo=timezone.utc)


def northbound(distance_m: float = 5000, points: int = 120, noise_m: float = 0.0, seed: int = 1, lat0: float = 59.91, lon0: float = 10.75):
    import random

    rng = random.Random(seed)
    rows = []
    step = distance_m / max(points - 1, 1)
    for index in range(points):
        lat = lat0 + (index * step) / 111_320
        lon = lon0
        if noise_m:
            lat += rng.uniform(-noise_m, noise_m) / 111_320
            lon += rng.uniform(-noise_m, noise_m) / (111_320 * math.cos(math.radians(lat0)))
        rows.append((lat, lon))
    return rows


def frame(points, start=START, step_s: int | None = None, altitude: float | None = 40.0):
    rows = []
    distance = 0.0
    previous = None
    elapsed = 0.0
    for index, (lat, lon) in enumerate(points):
        if previous is not None:
            delta = haversine_m(previous[0], previous[1], lat, lon)
            distance += delta
            elapsed += step_s if step_s is not None else max(1.0, delta / 3.0)
        rows.append(
            {
                "timestamp": start + timedelta(seconds=elapsed),
                "latitude": lat,
                "longitude": lon,
                "distance": distance,
                "altitude": altitude,
                "heart_rate": 150,
                "speed": 3.2,
            }
        )
        previous = (lat, lon)
    return pd.DataFrame(rows)


def loop(points: int = 80, radius_m: float = 400, lat0: float = 59.91, lon0: float = 10.75, laps: int = 1):
    coords = []
    total = points * laps
    for index in range(total):
        angle = 2 * math.pi * (index % points) / points
        lat = lat0 + (radius_m * math.sin(angle)) / 111_320
        lon = lon0 + (radius_m * math.cos(angle)) / (111_320 * math.cos(math.radians(lat0)))
        coords.append((lat, lon))
    return coords


def out_and_back(distance_m: float = 2000, points: int = 80):
    half = northbound(distance_m, points)
    return half + list(reversed(half[:-1]))


def figure_eight(points: int = 100):
    coords = []
    for index in range(points):
        t = 2 * math.pi * index / points
        lat = 59.91 + (250 * math.sin(t)) / 111_320
        lon = 10.75 + (250 * math.sin(2 * t)) / (111_320 * math.cos(math.radians(59.91)))
        coords.append((lat, lon))
    return coords
