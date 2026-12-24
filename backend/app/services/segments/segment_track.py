"""Les GPS-tidsserier for segmentanalyse. Originale parquet-rader endres ikke."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

import numpy as np
import pandas as pd

from ..routes.config import DEFAULT_CONFIG as ROUTE_CONFIG
from ..routes.geo import haversine_m
from ..routes.route_preprocessing import prepare_track
from .config import DEFAULT_CONFIG, SegmentConfig


@dataclass
class SegmentPoint:
    timestamp: Optional[datetime]
    epoch: Optional[float]
    lat: float
    lon: float
    altitude: Optional[float]
    distance_m: Optional[float]
    heart_rate: Optional[float]
    cadence: Optional[float]
    speed_mps: Optional[float]
    temperature: Optional[float]
    power: Optional[float]


@dataclass
class SegmentTrack:
    activity_id: str
    points: list[SegmentPoint]
    breaks: list[int]
    source_hash: str
    usable: bool
    reason: Optional[str] = None
    median_spacing_m: Optional[float] = None
    median_dt_s: Optional[float] = None
    observed_distance_m: float = 0.0
    quality_flags: list[str] = field(default_factory=list)

    def coords(self) -> np.ndarray:
        if not self.points:
            return np.zeros((0, 2), dtype=float)
        return np.asarray([(point.lat, point.lon) for point in self.points], dtype=float)


def _finite(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _positive(value: Any) -> Optional[float]:
    number = _finite(value)
    if number is None or number <= 0:
        return None
    return number


def _as_datetime(value: Any) -> Optional[datetime]:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value
    try:
        parsed = pd.to_datetime(value, utc=True)
    except (TypeError, ValueError):
        return None
    if pd.isna(parsed):
        return None
    return parsed.to_pydatetime().replace(tzinfo=None)


def _valid_coord(lat: Any, lon: Any) -> bool:
    lat_f = _finite(lat)
    lon_f = _finite(lon)
    if lat_f is None or lon_f is None:
        return False
    if lat_f == 0.0 and lon_f == 0.0:
        return False
    return -90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0


def load_segment_track(
    activity_id: str,
    records: pd.DataFrame | list[dict[str, Any]] | None,
    recorded_distance_m: Optional[float] = None,
    config: SegmentConfig = DEFAULT_CONFIG,
) -> SegmentTrack:
    prepared = prepare_track(str(activity_id), records, recorded_distance_m)
    empty = SegmentTrack(
        activity_id=str(activity_id),
        points=[],
        breaks=[],
        source_hash=prepared.source_hash,
        usable=False,
        reason=prepared.reason or "missing_gps",
    )
    if records is None:
        return empty
    frame = records if isinstance(records, pd.DataFrame) else pd.DataFrame(records)
    if frame.empty or not {"latitude", "longitude"}.issubset(frame.columns):
        return empty

    rows: list[SegmentPoint] = []
    for record in frame.itertuples(index=False):
        lat = getattr(record, "latitude", None)
        lon = getattr(record, "longitude", None)
        if not _valid_coord(lat, lon):
            continue
        stamp = _as_datetime(getattr(record, "timestamp", None))
        rows.append(
            SegmentPoint(
                timestamp=stamp,
                epoch=stamp.replace(tzinfo=timezone.utc).timestamp() if stamp else None,
                lat=float(lat),
                lon=float(lon),
                altitude=_finite(getattr(record, "altitude", None)),
                distance_m=_finite(getattr(record, "distance", None)),
                heart_rate=_positive(getattr(record, "heart_rate", None)),
                cadence=_positive(getattr(record, "cadence", None)),
                speed_mps=_finite(getattr(record, "speed", None)),
                temperature=_finite(getattr(record, "temperature", None)),
                power=_positive(getattr(record, "power", None)),
            )
        )

    rows.sort(key=lambda item: (item.timestamp is None, item.timestamp or datetime.min))
    deduped: list[SegmentPoint] = []
    seen: set[datetime] = set()
    for point in rows:
        if point.timestamp is not None and point.timestamp in seen:
            continue
        if point.timestamp is not None:
            seen.add(point.timestamp)
        deduped.append(point)

    kept: list[SegmentPoint] = []
    breaks: list[int] = []
    previous: Optional[SegmentPoint] = None
    spacings: list[float] = []
    deltas: list[float] = []
    flags: list[str] = []
    for point in deduped:
        if previous is None:
            kept.append(point)
            previous = point
            continue
        distance = haversine_m(previous.lat, previous.lon, point.lat, point.lon)
        dt = None
        if point.epoch is not None and previous.epoch is not None:
            dt = point.epoch - previous.epoch
        broken = False
        if dt is not None and dt > ROUTE_CONFIG.gap_seconds:
            broken = True
            flags.append("GPS_GAP")
        elif distance >= 300 or (
            dt is not None
            and 0 < dt <= 8
            and distance >= ROUTE_CONFIG.jump_min_distance_m
            and distance / dt > ROUTE_CONFIG.max_speed_mps
        ):
            broken = True
        if broken:
            breaks.append(len(kept))
        else:
            if distance > 0:
                spacings.append(distance)
            if dt is not None and dt > 0:
                deltas.append(dt)
        kept.append(point)
        previous = point

    observed = 0.0
    for index in range(1, len(kept)):
        if index in breaks:
            continue
        observed += haversine_m(kept[index - 1].lat, kept[index - 1].lon, kept[index].lat, kept[index].lon)

    hash_parts = [
        f"{point.timestamp.isoformat() if point.timestamp else ''}:{point.lat:.5f}:{point.lon:.5f}"
        for point in kept
    ]
    source_hash = hashlib.sha256("|".join(hash_parts).encode("utf-8")).hexdigest()
    usable = prepared.usable and len(kept) >= 2
    return SegmentTrack(
        activity_id=str(activity_id),
        points=kept,
        breaks=breaks,
        source_hash=source_hash or prepared.source_hash,
        usable=usable,
        reason=None if usable else (prepared.reason or "missing_gps"),
        median_spacing_m=float(np.median(spacings)) if spacings else None,
        median_dt_s=float(np.median(deltas)) if deltas else None,
        observed_distance_m=observed,
        quality_flags=sorted(set(flags)),
    )


def resample_points(points: list[SegmentPoint], step_m: float) -> list[SegmentPoint]:
    if len(points) < 2:
        return list(points)
    sampled = [points[0]]
    carried = 0.0
    for index in range(1, len(points)):
        start = points[index - 1]
        end = points[index]
        span = haversine_m(start.lat, start.lon, end.lat, end.lon)
        if span <= 0:
            continue
        traveled = step_m - carried
        while traveled <= span:
            fraction = traveled / span
            sampled.append(_interpolate(start, end, fraction))
            traveled += step_m
        carried = span - (traveled - step_m)
    if sampled[-1] is not points[-1]:
        sampled.append(points[-1])
    return sampled


def _interpolate(start: SegmentPoint, end: SegmentPoint, fraction: float) -> SegmentPoint:
    def mix(left: Optional[float], right: Optional[float]) -> Optional[float]:
        if left is None or right is None:
            return None
        return left + (right - left) * fraction

    stamp = None
    epoch = None
    if start.timestamp is not None and end.timestamp is not None and start.epoch is not None and end.epoch is not None:
        epoch = start.epoch + (end.epoch - start.epoch) * fraction
        stamp = datetime.fromtimestamp(epoch, tz=timezone.utc).replace(tzinfo=None)
    return SegmentPoint(
        timestamp=stamp,
        epoch=epoch,
        lat=start.lat + (end.lat - start.lat) * fraction,
        lon=start.lon + (end.lon - start.lon) * fraction,
        altitude=mix(start.altitude, end.altitude),
        distance_m=mix(start.distance_m, end.distance_m),
        heart_rate=mix(start.heart_rate, end.heart_rate),
        cadence=mix(start.cadence, end.cadence),
        speed_mps=mix(start.speed_mps, end.speed_mps),
        temperature=mix(start.temperature, end.temperature),
        power=mix(start.power, end.power),
    )


def continuous_slices(track: SegmentTrack) -> list[list[SegmentPoint]]:
    if not track.points:
        return []
    cuts = [0, *track.breaks, len(track.points)]
    slices = []
    for start, end in zip(cuts, cuts[1:]):
        piece = track.points[start:end]
        if len(piece) >= 2:
            slices.append(piece)
    return slices
