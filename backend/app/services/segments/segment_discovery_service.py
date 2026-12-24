"""Finn tilbakevendende delstrekninger fra celle-sekvenser og høydeprofiler."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional

from ..routes.geo import haversine_m
from .config import DEFAULT_CONFIG, SegmentConfig
from .segment_classification_service import elevation_stats
from .segment_track import SegmentPoint, SegmentTrack, continuous_slices, resample_points


@dataclass
class DiscoveredSegment:
    points: list[list[float]]
    altitudes: list[Optional[float]]
    distance_m: float
    direction: str
    activity_ids: list[str]
    day_keys: list[str]
    kind: str
    parent_hint: Optional[str] = None
    flags: list[str] = field(default_factory=list)


def cell_of(lat: float, lon: float, cell_m: float) -> tuple[int, int]:
    lat_m = lat * 111_320.0
    lon_m = lon * 111_320.0 * math.cos(math.radians(lat))
    return int(math.floor(lat_m / cell_m)), int(math.floor(lon_m / cell_m))


def track_cells(track: SegmentTrack, config: SegmentConfig = DEFAULT_CONFIG) -> list[dict]:
    rows = []
    seq = 0
    for piece in continuous_slices(track):
        sampled = resample_points(piece, config.discovery_step_m)
        previous = None
        for point in sampled:
            cell = cell_of(point.lat, point.lon, config.cell_m)
            if cell == previous:
                continue
            rows.append(
                {
                    "seq": seq,
                    "cell_x": cell[0],
                    "cell_y": cell[1],
                    "latitude": point.lat,
                    "longitude": point.lon,
                    "altitude": point.altitude,
                    "distance_m": point.distance_m,
                }
            )
            seq += 1
            previous = cell
    return rows


def _day_key(activity_id: str, days: dict[str, str]) -> str:
    return days.get(activity_id, activity_id)


def _neighbors(cell: tuple[int, int]) -> list[tuple[int, int]]:
    x, y = cell
    return [(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]


def _path_length(points: list[tuple[float, float, Optional[float]]], start: int, end: int) -> float:
    distance = 0.0
    for index in range(start + 1, end + 1):
        distance += haversine_m(points[index - 1][0], points[index - 1][1], points[index][0], points[index][1])
    return distance


def _follows(
    seed: list[tuple[float, float, Optional[float]]],
    other: list[tuple[float, float, Optional[float]]],
    start: int,
    end: int,
    tolerance_m: float,
) -> bool:
    """Sjekk at det andre sporet følger frøstrekket i samme rekkefølge."""
    if end - start < 2 or len(other) < 2:
        return False
    cursor = 0
    matched = 0
    needed = end - start + 1
    for index in range(start, end + 1):
        lat, lon, _alt = seed[index]
        best = None
        best_d = tolerance_m
        search_from = cursor
        for other_index in range(search_from, len(other)):
            dist = haversine_m(lat, lon, other[other_index][0], other[other_index][1])
            if dist <= best_d:
                best_d = dist
                best = other_index
                if dist <= tolerance_m * 0.5:
                    break
            elif best is not None and other_index > best + 8:
                break
        if best is None:
            continue
        matched += 1
        cursor = best
    return matched / needed >= 0.9


def discover_from_sequences(
    sequences: dict[str, list[tuple[int, int]]],
    coordinates: dict[str, list[tuple[float, float, Optional[float]]]],
    days: dict[str, str],
    config: SegmentConfig = DEFAULT_CONFIG,
) -> list[DiscoveredSegment]:
    """Finn felles korridorer med cellekandidater og geografisk seed-and-extend.

    Cellesekvenser brukes bare til å finne aktiviteter i samme område. Selve
    strekket avgjøres av geografisk følge, fordi resamplede punkter ikke treffer
    identiske celler selv når løperne følger samme vei.
    """
    cell_index: dict[tuple[int, int], set[str]] = defaultdict(set)
    for activity_id, cells in sequences.items():
        for cell in cells:
            cell_index[cell].add(activity_id)

    discovered: list[DiscoveredSegment] = []
    for seed_id, seed_cells in sequences.items():
        seed = coordinates.get(seed_id) or []
        if len(seed) < 4:
            continue
        index = 0
        while index < len(seed) - 2:
            end = index
            while end + 1 < len(seed) and _path_length(seed, index, end) < config.min_auto_length_m:
                end += 1
            if _path_length(seed, index, end) < config.min_auto_length_m:
                break
            supporters = _supporters(seed_id, seed, index, end, sequences, coordinates, cell_index, config)
            dayset = {_day_key(activity_id, days) for activity_id in supporters}
            if len(supporters) < config.min_activities or len(dayset) < config.min_activity_days:
                index += 1
                continue
            # Utvid så lenge minst to andre aktiviteter fortsatt følger strekket.
            while end + 1 < len(seed):
                nxt = _supporters(seed_id, seed, index, end + 1, sequences, coordinates, cell_index, config)
                if len(nxt) < config.min_activities:
                    break
                supporters = nxt
                end += 1
            while index > 0:
                prev = _supporters(seed_id, seed, index - 1, end, sequences, coordinates, cell_index, config)
                if len(prev) < config.min_activities:
                    break
                supporters = prev
                index -= 1
            dayset = {_day_key(activity_id, days) for activity_id in supporters}
            points = [[lat, lon] for lat, lon, _alt in seed[index : end + 1]]
            altitudes = [alt for _lat, _lon, alt in seed[index : end + 1]]
            distance = _path_length(seed, index, end)
            discovered.append(
                DiscoveredSegment(
                    points=points,
                    altitudes=altitudes,
                    distance_m=distance,
                    direction="FORWARD",
                    activity_ids=sorted(supporters),
                    day_keys=sorted(dayset),
                    kind="corridor",
                )
            )
            index = end + 1

    discovered.extend(_discover_climbs(sequences, coordinates, days, config))
    return discovered


def _supporters(
    seed_id: str,
    seed: list[tuple[float, float, Optional[float]]],
    start: int,
    end: int,
    sequences: dict[str, list[tuple[int, int]]],
    coordinates: dict[str, list[tuple[float, float, Optional[float]]]],
    cell_index: dict[tuple[int, int], set[str]],
    config: SegmentConfig,
) -> set[str]:
    seed_cells = sequences.get(seed_id) or []
    candidates: set[str] = set()
    for cell in seed_cells[start : end + 1]:
        for neighbor in _neighbors(cell):
            candidates.update(cell_index.get(neighbor, ()))
    supporters = {seed_id}
    for activity_id in candidates:
        if activity_id == seed_id:
            continue
        other = coordinates.get(activity_id) or []
        if _follows(seed, other, start, end, config.extended_tolerance_m):
            supporters.add(activity_id)
    return supporters


def _chain_support(chain, sequences, days) -> dict:
    activities = set()
    dayset = set()
    needed = list(zip(chain, chain[1:]))
    for activity_id, cells in sequences.items():
        edges = set(zip(cells, cells[1:]))
        if all(edge in edges for edge in needed):
            activities.add(activity_id)
            dayset.add(_day_key(activity_id, days))
    return {"activities": activities, "days": dayset}


def _representative_geometry(chain, sequences, coordinates):
    best = None
    for activity_id, cells in sequences.items():
        index = _find_chain(cells, chain)
        if index is None:
            continue
        start, end = index
        coords = coordinates.get(activity_id) or []
        if end >= len(coords) or start >= len(coords):
            continue
        slice_coords = coords[start : end + 1]
        if len(slice_coords) < 2:
            continue
        points = [[lat, lon] for lat, lon, _alt in slice_coords]
        distance = 0.0
        for left, right in zip(points, points[1:]):
            distance += haversine_m(left[0], left[1], right[0], right[1])
        candidate = (abs(distance), points, [alt for _lat, _lon, alt in slice_coords], distance)
        if best is None or candidate[0] < best[0]:
            # Velg sporet nærmest median ved å foretrekke første gyldige, deretter kortere avvik senere.
            best = candidate if best is None else best
            if best is candidate or distance < best[3]:
                best = candidate
    if best is None:
        return None
    return best[1], best[2], best[3]


def _find_chain(cells: list[tuple[int, int]], chain: list[tuple[int, int]]) -> Optional[tuple[int, int]]:
    length = len(chain)
    if length == 0 or len(cells) < length:
        return None
    for index in range(0, len(cells) - length + 1):
        if cells[index : index + length] == chain:
            return index, index + length - 1
    return None


def _discover_climbs(sequences, coordinates, days, config: SegmentConfig) -> list[DiscoveredSegment]:
    climbs = []
    for activity_id, coords in coordinates.items():
        points = [[lat, lon] for lat, lon, _alt in coords]
        altitudes = [alt for _lat, _lon, alt in coords]
        climbs.extend(_climbs_on_track(activity_id, points, altitudes, config))

    clusters: list[dict] = []
    for climb in climbs:
        placed = False
        for cluster in clusters:
            if _same_climb(cluster["sample"], climb):
                cluster["items"].append(climb)
                placed = True
                break
        if not placed:
            clusters.append({"sample": climb, "items": [climb]})

    found = []
    for cluster in clusters:
        activity_ids = {item["activity_id"] for item in cluster["items"]}
        dayset = {_day_key(activity_id, days) for activity_id in activity_ids}
        if len(activity_ids) < config.min_activities or len(dayset) < config.min_activity_days:
            continue
        sample = cluster["items"][0]
        found.append(
            DiscoveredSegment(
                points=sample["points"],
                altitudes=sample["altitudes"],
                distance_m=sample["distance_m"],
                direction="FORWARD",
                activity_ids=sorted(activity_ids),
                day_keys=sorted(dayset),
                kind="climb",
            )
        )
    return found


def _climbs_on_track(activity_id, points, altitudes, config: SegmentConfig) -> list[dict]:
    if len(points) < 6 or sum(alt is not None for alt in altitudes) < 6:
        return []
    stats_ready = [(point, alt) for point, alt in zip(points, altitudes)]
    climbs = []
    index = 1
    while index < len(stats_ready):
        if stats_ready[index][1] is None or stats_ready[index - 1][1] is None:
            index += 1
            continue
        if stats_ready[index][1] <= stats_ready[index - 1][1]:
            index += 1
            continue
        start = index - 1
        end = index
        flat = 0.0
        gain = stats_ready[index][1] - stats_ready[index - 1][1]
        distance = haversine_m(stats_ready[index - 1][0][0], stats_ready[index - 1][0][1], stats_ready[index][0][0], stats_ready[index][0][1])
        cursor = index + 1
        while cursor < len(stats_ready):
            prev_alt = stats_ready[cursor - 1][1]
            alt = stats_ready[cursor][1]
            if prev_alt is None or alt is None:
                break
            span = haversine_m(
                stats_ready[cursor - 1][0][0],
                stats_ready[cursor - 1][0][1],
                stats_ready[cursor][0][0],
                stats_ready[cursor][0][1],
            )
            delta = alt - prev_alt
            if delta >= -0.3:
                if delta < 0.2:
                    flat += span
                else:
                    flat = 0.0
                if flat > config.climb_flat_gap_m:
                    break
                gain += max(0.0, delta)
                distance += span
                end = cursor
                cursor += 1
                continue
            break
        grade = gain / distance if distance > 0 else 0.0
        if distance >= config.min_climb_length_m and gain >= config.climb_min_gain_m and grade >= config.climb_min_grade:
            slice_points = [item[0] for item in stats_ready[start : end + 1]]
            slice_alts = [item[1] for item in stats_ready[start : end + 1]]
            elevation = elevation_stats(slice_points, slice_alts)
            if elevation["topography"] == "UPHILL":
                climbs.append(
                    {
                        "activity_id": activity_id,
                        "points": slice_points,
                        "altitudes": slice_alts,
                        "distance_m": distance,
                    }
                )
            index = end + 1
            continue
        index += 1
    return climbs


def _same_climb(left: dict, right: dict) -> bool:
    if not left["points"] or not right["points"]:
        return False
    start = haversine_m(left["points"][0][0], left["points"][0][1], right["points"][0][0], right["points"][0][1])
    end = haversine_m(left["points"][-1][0], left["points"][-1][1], right["points"][-1][0], right["points"][-1][1])
    length_ratio = abs(left["distance_m"] - right["distance_m"]) / max(left["distance_m"], 1.0)
    return start <= 45 and end <= 45 and length_ratio <= 0.2
