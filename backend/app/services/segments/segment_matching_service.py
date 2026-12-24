"""Finn komplette segmentpasseringer med interpolerte start- og sluttider."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import numpy as np

from ..routes.geo import distances_to_segments, haversine_m
from .config import DEFAULT_CONFIG, SegmentConfig
from .segment_track import SegmentPoint, SegmentTrack, continuous_slices


@dataclass
class Passage:
    passage_number: int
    start_time: Optional[datetime]
    end_time: Optional[datetime]
    start_epoch: Optional[float]
    end_epoch: Optional[float]
    elapsed_seconds: Optional[float]
    start_distance_m: Optional[float]
    end_distance_m: Optional[float]
    actual_distance_m: Optional[float]
    coverage: float
    sequence_score: float
    match_score: float
    timing_precision_s: Optional[float]
    approved: bool
    rankable: bool
    partial: bool
    flags: list[str] = field(default_factory=list)
    start_index: int = 0
    end_index: int = 0


def _local_xy(lat: float, lon: float, lat0: float, lon0: float) -> tuple[float, float]:
    lat_r = math.radians((lat + lat0) / 2.0)
    x = (lon - lon0) * 111_320.0 * math.cos(lat_r)
    y = (lat - lat0) * 111_320.0
    return x, y


def _heading(points: list[tuple[float, float]]) -> tuple[float, float]:
    if len(points) < 2:
        return 0.0, 1.0
    x, y = _local_xy(points[1][0], points[1][1], points[0][0], points[0][1])
    norm = math.hypot(x, y) or 1.0
    return x / norm, y / norm


def _gate_coords(points: list[tuple[float, float]], at_start: bool) -> tuple[tuple[float, float], tuple[float, float]]:
    if at_start:
        origin = points[0]
        look = points[min(len(points) - 1, 3)]
        hx, hy = _heading([origin, look] if look != origin else points[:2])
    else:
        origin = points[-1]
        look = points[max(0, len(points) - 4)]
        hx, hy = _heading([look, origin] if look != origin else points[-2:])
    return origin, (hx, hy)


def _along_lateral(
    lat: float,
    lon: float,
    origin: tuple[float, float],
    heading: tuple[float, float],
) -> tuple[float, float]:
    x, y = _local_xy(lat, lon, origin[0], origin[1])
    along = x * heading[0] + y * heading[1]
    lateral = abs(-x * heading[1] + y * heading[0])
    return along, lateral


def _crossing(
    previous: SegmentPoint,
    current: SegmentPoint,
    origin: tuple[float, float],
    heading: tuple[float, float],
    corridor_m: float,
    config: SegmentConfig,
) -> Optional[tuple[float, float, float, Optional[float], list[str]]]:
    prev_along, _prev_lat = _along_lateral(previous.lat, previous.lon, origin, heading)
    curr_along, _curr_lat = _along_lateral(current.lat, current.lon, origin, heading)
    if not (prev_along < 0 <= curr_along):
        return None
    span = curr_along - prev_along
    if span <= 1e-6:
        return None
    fraction = -prev_along / span
    lat = previous.lat + (current.lat - previous.lat) * fraction
    lon = previous.lon + (current.lon - previous.lon) * fraction
    _along, lateral = _along_lateral(lat, lon, origin, heading)
    if lateral > corridor_m:
        return None
    if haversine_m(lat, lon, origin[0], origin[1]) > corridor_m + 5:
        return None
    flags: list[str] = []
    epoch = None
    precision = None
    if previous.epoch is not None and current.epoch is not None:
        dt = current.epoch - previous.epoch
        if dt <= 0 or dt > config.max_gap_seconds:
            flags.append("GPS_GAP")
            epoch = None
        else:
            epoch = previous.epoch + dt * fraction
            precision = dt / 2.0
    else:
        flags.append("GPS_GAP")
    return fraction, lat, lon, epoch, flags if precision is None else flags


def _interp_distance(previous: SegmentPoint, current: SegmentPoint, fraction: float) -> Optional[float]:
    if previous.distance_m is None or current.distance_m is None:
        return None
    return previous.distance_m + (current.distance_m - previous.distance_m) * fraction


def _point_at(previous: SegmentPoint, current: SegmentPoint, fraction: float) -> SegmentPoint:
    def mix(left: Optional[float], right: Optional[float]) -> Optional[float]:
        if left is None or right is None:
            return None
        return left + (right - left) * fraction

    epoch = None
    stamp = None
    if previous.epoch is not None and current.epoch is not None:
        epoch = previous.epoch + (current.epoch - previous.epoch) * fraction
        stamp = _epoch_to_datetime(epoch)
    return SegmentPoint(
        timestamp=stamp,
        epoch=epoch,
        lat=previous.lat + (current.lat - previous.lat) * fraction,
        lon=previous.lon + (current.lon - previous.lon) * fraction,
        altitude=mix(previous.altitude, current.altitude),
        distance_m=mix(previous.distance_m, current.distance_m),
        heart_rate=mix(previous.heart_rate, current.heart_rate),
        cadence=mix(previous.cadence, current.cadence),
        speed_mps=mix(previous.speed_mps, current.speed_mps),
        temperature=mix(previous.temperature, current.temperature),
        power=mix(previous.power, current.power),
    )


def _epoch_to_datetime(epoch: Optional[float]) -> Optional[datetime]:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, tz=timezone.utc).replace(tzinfo=None)


def _progress_metrics(
    points: list[SegmentPoint],
    reference: np.ndarray,
    tolerance_m: float,
) -> tuple[float, float, float]:
    if len(points) < 2 or len(reference) < 2:
        return 0.0, 0.0, 0.0
    coords = np.asarray([(point.lat, point.lon) for point in points], dtype=float)
    lat0 = float(np.mean(reference[:, 0]))
    lon0 = float(np.mean(reference[:, 1]))
    distances = distances_to_segments(coords, [reference], lat0, lon0)
    coverage = float(np.mean(distances <= tolerance_m)) if len(distances) else 0.0
    # Monoton progresjon: nærmeste referansepunkt skal i hovedsak øke.
    ref_index = []
    for lat, lon in coords:
        best = 0
        best_d = float("inf")
        for idx, (rlat, rlon) in enumerate(reference):
            dist = haversine_m(float(lat), float(lon), float(rlat), float(rlon))
            if dist < best_d:
                best_d = dist
                best = idx
        ref_index.append(best)
    increases = sum(1 for left, right in zip(ref_index, ref_index[1:]) if right >= left)
    sequence = increases / max(len(ref_index) - 1, 1)
    actual = 0.0
    for left, right in zip(points, points[1:]):
        actual += haversine_m(left.lat, left.lon, right.lat, right.lon)
    return coverage, float(sequence), actual


def find_passages(
    track: SegmentTrack,
    geometry: list[list[float]],
    segment_length_m: float,
    config: SegmentConfig = DEFAULT_CONFIG,
) -> list[Passage]:
    if not track.usable or len(geometry) < 2:
        return []
    reference = np.asarray(geometry, dtype=float)
    start_origin, start_heading = _gate_coords([(float(p[0]), float(p[1])) for p in geometry], True)
    end_origin, end_heading = _gate_coords([(float(p[0]), float(p[1])) for p in geometry], False)
    corridor = config.corridor_m if segment_length_m >= config.short_segment_m else min(config.corridor_m, 25.0)
    passages: list[Passage] = []
    passage_number = 0

    for piece in continuous_slices(track):
        state = "OUTSIDE"
        armed = False
        start_epoch = None
        start_time = None
        start_distance = None
        start_flags: list[str] = []
        start_precision = None
        collected: list[SegmentPoint] = []
        start_index = 0

        first = piece[0]
        first_along, first_lateral = _along_lateral(first.lat, first.lon, start_origin, start_heading)
        first_gap = haversine_m(first.lat, first.lon, start_origin[0], start_origin[1])
        # Start på selve startstreken er en gyldig passering. Start midt inne i segmentet er det ikke.
        if first_gap <= 20 and first_lateral <= corridor and -5 <= first_along <= 20 and first.epoch is not None:
            state = "IN_PROGRESS"
            start_epoch = first.epoch
            start_time = first.timestamp
            start_distance = first.distance_m
            start_flags = []
            start_precision = track.median_dt_s / 2.0 if track.median_dt_s else None
            collected = [first]
            start_index = 0
            armed = False

        for index in range(1, len(piece)):
            previous = piece[index - 1]
            current = piece[index]
            prev_along, prev_lat = _along_lateral(previous.lat, previous.lon, start_origin, start_heading)
            if prev_along < -config.approach_m and prev_lat <= corridor:
                armed = True

            if state in {"OUTSIDE", "COMPLETED"}:
                crossing = _crossing(previous, current, start_origin, start_heading, corridor, config)
                if crossing and armed and state != "IN_PROGRESS":
                    fraction, _lat, _lon, epoch, flags = crossing
                    state = "IN_PROGRESS"
                    start_epoch = epoch
                    start_time = _epoch_to_datetime(epoch)
                    start_distance = _interp_distance(previous, current, fraction)
                    start_flags = list(flags)
                    if epoch is None:
                        start_flags.append("UNCERTAIN_START")
                    start_precision = None
                    if previous.epoch is not None and current.epoch is not None and epoch is not None:
                        start_precision = (current.epoch - previous.epoch) / 2.0
                    collected = [_point_at(previous, current, fraction), current]
                    start_index = index
                    armed = False
                continue

            if state != "IN_PROGRESS":
                continue

            collected.append(current)
            lateral = haversine_m(current.lat, current.lon, start_origin[0], start_origin[1])
            # Avvik måles mot referanselinjen, ikke bare startpunktet.
            end_cross = _crossing(previous, current, end_origin, end_heading, corridor, config)
            if end_cross is None:
                # Lang avstikker avbryter passeringen.
                coords = np.asarray([(current.lat, current.lon)], dtype=float)
                lat0 = float(reference[0, 0])
                lon0 = float(reference[0, 1])
                deviation = float(distances_to_segments(coords, [reference], lat0, lon0)[0])
                if deviation > config.extended_tolerance_m and lateral > segment_length_m + config.detour_fail_m:
                    state = "OUTSIDE"
                    collected = []
                elif deviation > config.extended_tolerance_m * 2:
                    state = "OUTSIDE"
                    collected = []
                    start_flags.append("ROUTE_DEVIATION")
                continue

            fraction, _lat, _lon, end_epoch, end_flags = end_cross
            passage_number += 1
            end_distance = _interp_distance(previous, current, fraction)
            flags = list(start_flags) + list(end_flags)
            if end_epoch is None:
                flags.append("UNCERTAIN_END")
            measured = collected[:-1] + [_point_at(previous, current, fraction)]
            coverage, sequence, actual = _progress_metrics(measured, reference, config.tolerance_m)
            elapsed = None
            if start_epoch is not None and end_epoch is not None and end_epoch > start_epoch:
                elapsed = end_epoch - start_epoch
            distance_ratio = None
            if segment_length_m > 0 and actual > 0:
                distance_ratio = abs(actual - segment_length_m) / segment_length_m
            if coverage < config.min_coverage:
                flags.append("PARTIAL_COVERAGE")
            if distance_ratio is not None and distance_ratio > config.max_distance_ratio:
                flags.append("DISTANCE_MISMATCH")
            if sequence < config.min_sequence:
                flags.append("AMBIGUOUS_DIRECTION")
            short_uncertain = False
            if segment_length_m < config.short_segment_m:
                spacing = track.median_spacing_m
                if spacing is None or spacing > config.short_max_spacing_m:
                    flags.append("SHORT_SEGMENT_UNCERTAINTY")
                    short_uncertain = True
                if track.median_dt_s is not None and track.median_dt_s > 2.5:
                    flags.append("LOW_SAMPLING_RATE")
                    short_uncertain = True
            precision = None
            if start_precision is not None or end_epoch is not None:
                end_precision = None
                if previous.epoch is not None and current.epoch is not None and end_epoch is not None:
                    end_precision = (current.epoch - previous.epoch) / 2.0
                parts = [value for value in (start_precision, end_precision) if value is not None]
                precision = max(parts) if parts else None
            approved = (
                elapsed is not None
                and coverage >= config.min_coverage
                and sequence >= config.min_sequence
                and (distance_ratio is None or distance_ratio <= config.max_distance_ratio)
                and "UNCERTAIN_START" not in flags
                and "UNCERTAIN_END" not in flags
                and "GPS_GAP" not in flags
                and not short_uncertain
            )
            showable = coverage >= config.show_coverage and elapsed is not None
            if not showable and not approved:
                passage_number -= 1
                state = "COMPLETED"
                collected = []
                continue
            rankable = approved and (precision is None or precision <= 2.5) and not short_uncertain
            match_score = round(100.0 * (0.6 * coverage + 0.4 * sequence), 1)
            passages.append(
                Passage(
                    passage_number=passage_number,
                    start_time=start_time,
                    end_time=_epoch_to_datetime(end_epoch),
                    start_epoch=start_epoch,
                    end_epoch=end_epoch,
                    elapsed_seconds=elapsed,
                    start_distance_m=start_distance,
                    end_distance_m=end_distance,
                    actual_distance_m=actual if actual > 0 else None,
                    coverage=coverage,
                    sequence_score=sequence,
                    match_score=match_score,
                    timing_precision_s=precision,
                    approved=approved,
                    rankable=rankable,
                    partial=not approved,
                    flags=sorted(set(flags)),
                    start_index=start_index,
                    end_index=index,
                )
            )
            state = "COMPLETED"
            collected = []
            # Ny passering krever at løperen forlater målområdet.
            armed = False

        if state == "IN_PROGRESS" and collected:
            last = collected[-1]
            end_gap = haversine_m(last.lat, last.lon, end_origin[0], end_origin[1])
            end_along, end_lateral = _along_lateral(last.lat, last.lon, end_origin, end_heading)
            if end_gap <= 20 and end_lateral <= corridor and abs(end_along) <= 20 and last.epoch is not None and start_epoch is not None:
                passage_number += 1
                coverage, sequence, actual = _progress_metrics(collected, reference, config.tolerance_m)
                elapsed = last.epoch - start_epoch if last.epoch > start_epoch else None
                distance_ratio = abs(actual - segment_length_m) / segment_length_m if segment_length_m and actual else None
                flags = list(start_flags)
                approved = (
                    elapsed is not None
                    and coverage >= config.min_coverage
                    and sequence >= config.min_sequence
                    and (distance_ratio is None or distance_ratio <= config.max_distance_ratio)
                    and "UNCERTAIN_START" not in flags
                    and "GPS_GAP" not in flags
                )
                passages.append(
                    Passage(
                        passage_number=passage_number,
                        start_time=start_time,
                        end_time=last.timestamp,
                        start_epoch=start_epoch,
                        end_epoch=last.epoch,
                        elapsed_seconds=elapsed,
                        start_distance_m=start_distance,
                        end_distance_m=last.distance_m,
                        actual_distance_m=actual if actual > 0 else None,
                        coverage=coverage,
                        sequence_score=sequence,
                        match_score=round(100.0 * (0.6 * coverage + 0.4 * sequence), 1),
                        timing_precision_s=start_precision,
                        approved=approved,
                        rankable=approved,
                        partial=not approved,
                        flags=sorted(set(flags)),
                        start_index=start_index,
                        end_index=start_index + len(collected) - 1,
                    )
                )
                state = "COMPLETED"
                collected = []

        # Ufullstendig passering der aktiviteten starter eller slutter inne i segmentet.
        if state == "IN_PROGRESS" and collected:
            passage_number += 1
            coverage, sequence, actual = _progress_metrics(collected, reference, config.tolerance_m)
            flags = ["PARTIAL_COVERAGE"]
            if start_epoch is None:
                flags.append("UNCERTAIN_START")
            else:
                flags.append("UNCERTAIN_END")
            passages.append(
                Passage(
                    passage_number=passage_number,
                    start_time=start_time,
                    end_time=None,
                    start_epoch=start_epoch,
                    end_epoch=None,
                    elapsed_seconds=None,
                    start_distance_m=start_distance,
                    end_distance_m=None,
                    actual_distance_m=actual if actual > 0 else None,
                    coverage=coverage,
                    sequence_score=sequence,
                    match_score=round(100.0 * coverage, 1),
                    timing_precision_s=None,
                    approved=False,
                    rankable=False,
                    partial=True,
                    flags=flags,
                    start_index=start_index,
                    end_index=start_index + len(collected),
                )
            )

    return passages
