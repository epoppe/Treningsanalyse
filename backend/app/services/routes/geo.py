"""Geodesiske hjelpefunksjoner. Avstander er i meter."""

from __future__ import annotations

import math

import numpy as np

EARTH_RADIUS_M = 6371000.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return EARTH_RADIUS_M * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a)))


def haversine_pairs_m(first: np.ndarray, second: np.ndarray) -> np.ndarray:
    lat1 = np.radians(first[:, 0])
    lon1 = np.radians(first[:, 1])
    lat2 = np.radians(second[:, 0])
    lon2 = np.radians(second[:, 1])
    d_lat = lat2 - lat1
    d_lon = lon2 - lon1
    a = np.sin(d_lat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(d_lon / 2) ** 2
    return EARTH_RADIUS_M * 2 * np.arctan2(np.sqrt(a), np.sqrt(np.clip(1 - a, 0, 1)))


def path_length_m(points: np.ndarray) -> float:
    if points is None or len(points) < 2:
        return 0.0
    return float(np.sum(haversine_pairs_m(points[:-1], points[1:])))


def project_xy(points: np.ndarray, lat0: float, lon0: float) -> np.ndarray:
    if len(points) == 0:
        return np.zeros((0, 2), dtype=float)
    lat = np.radians(points[:, 0])
    lon = np.radians(points[:, 1])
    lat0_r = math.radians(lat0)
    lon0_r = math.radians(lon0)
    x = (lon - lon0_r) * math.cos(lat0_r) * EARTH_RADIUS_M
    y = (lat - lat0_r) * EARTH_RADIUS_M
    return np.column_stack((x, y))


def meters_to_deg(lat: float, meters: float) -> tuple[float, float]:
    d_lat = meters / 111_320.0
    cos_lat = max(0.2, math.cos(math.radians(lat)))
    d_lon = meters / (111_320.0 * cos_lat)
    return d_lat, d_lon


def point_to_segments_m(points_xy: np.ndarray, line_xy: np.ndarray) -> np.ndarray:
    """Korteste avstand fra hvert punkt til en polylinje, i meter."""
    if len(points_xy) == 0:
        return np.zeros(0, dtype=float)
    if len(line_xy) == 0:
        return np.full(len(points_xy), np.inf)
    if len(line_xy) == 1:
        delta = points_xy - line_xy[0]
        return np.sqrt(np.sum(delta * delta, axis=1))

    starts = line_xy[:-1]
    segments = line_xy[1:] - starts
    denom = np.sum(segments * segments, axis=1)
    delta = points_xy[:, None, :] - starts[None, :, :]
    safe_denom = np.where(denom <= 1e-9, 1.0, denom)
    t = np.sum(delta * segments[None, :, :], axis=2) / safe_denom
    t = np.clip(t, 0.0, 1.0)
    t = np.where(denom <= 1e-9, 0.0, t)
    projected = starts[None, :, :] + t[:, :, None] * segments[None, :, :]
    dist = np.sqrt(np.sum((points_xy[:, None, :] - projected) ** 2, axis=2))
    return np.min(dist, axis=1)


def distances_to_segments(points: np.ndarray, segments: list[np.ndarray], lat0: float, lon0: float) -> np.ndarray:
    if len(points) == 0:
        return np.zeros(0, dtype=float)
    points_xy = project_xy(points, lat0, lon0)
    best = np.full(len(points), np.inf)
    for segment in segments:
        if len(segment) == 0:
            continue
        line_xy = project_xy(segment, lat0, lon0)
        best = np.minimum(best, point_to_segments_m(points_xy, line_xy))
    return best
