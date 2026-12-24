"""Detaljert geografisk rutesammenligning."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Optional

import numpy as np

from .config import DEFAULT_CONFIG, RouteMatchConfig
from .geo import distances_to_segments, haversine_m
from .route_preprocessing import PreparedTrack, flatten_segments


@dataclass
class RouteMatchResult:
    similarity: float
    category: str
    same_route: bool
    secure: bool
    direction: str
    shape: str
    coverage_a: float
    coverage_b: float
    coverage_a_normal: float
    coverage_b_normal: float
    median_distance_m: float
    p90_distance_m: float
    p95_distance_m: float
    max_distance_m: float
    deviating_share: float
    distance_similarity: float
    sequence_score: float
    start_distance_m: Optional[float]
    end_distance_m: Optional[float]
    confidence: str
    comparable: bool
    warnings: list[str]

    def as_dict(self) -> dict:
        return asdict(self)


def _category(score: float) -> str:
    if score >= 95:
        return "same_route"
    if score >= 90:
        return "very_similar"
    if score >= 80:
        return "similar"
    if score >= 65:
        return "partial_overlap"
    return "different"


def _coverage(distances: np.ndarray, tolerance: float) -> float:
    if len(distances) == 0:
        return 0.0
    return float(np.mean(distances <= tolerance))


def _sequence_score(first_xy: np.ndarray, second_xy: np.ndarray, tolerance_m: float) -> float:
    if len(first_xy) == 0 or len(second_xy) == 0:
        return 0.0
    first = first_xy.tolist()
    second = second_xy.tolist()
    last = 0
    hits = 0
    window = max(4, len(second) // 8)
    limit = tolerance_m * tolerance_m
    last_index = len(second) - 1
    for px, py in first:
        end = min(len(second), last + window + 1)
        best = 0
        best_distance = float("inf")
        for offset, (sx, sy) in enumerate(second[last:end]):
            dx = sx - px
            dy = sy - py
            distance = dx * dx + dy * dy
            if distance < best_distance:
                best_distance = distance
                best = offset
        if best_distance <= limit:
            hits += 1
            last = last + best
        else:
            last = min(last_index, last + 1)
    return hits / len(first)


def _rotate(points: np.ndarray, offset: int) -> np.ndarray:
    if len(points) == 0:
        return points
    offset = offset % len(points)
    if offset == 0:
        return points
    return np.vstack((points[offset:], points[:offset]))


def _best_loop_alignment(first: np.ndarray, second: np.ndarray) -> np.ndarray:
    if len(first) < 4 or len(second) < 4:
        return second
    anchor = first[0]
    deltas = np.array(
        [haversine_m(float(anchor[0]), float(anchor[1]), float(point[0]), float(point[1])) for point in second]
    )
    offset = int(np.argmin(deltas))
    return _rotate(second, offset)


def _pair_metrics(
    first_segments: list[np.ndarray],
    second_segments: list[np.ndarray],
    config: RouteMatchConfig,
) -> dict:
    first = flatten_segments(first_segments)
    second = flatten_segments(second_segments)
    if len(first) == 0 or len(second) == 0:
        return {
            "coverage_a": 0.0,
            "coverage_b": 0.0,
            "coverage_a_normal": 0.0,
            "coverage_b_normal": 0.0,
            "distances": np.array([np.inf]),
            "sequence": 0.0,
        }
    lat0 = float(np.mean(np.concatenate((first[:, 0], second[:, 0]))))
    lon0 = float(np.mean(np.concatenate((first[:, 1], second[:, 1]))))
    dist_a = distances_to_segments(first, second_segments, lat0, lon0)
    dist_b = distances_to_segments(second, first_segments, lat0, lon0)
    combined = np.concatenate((dist_a, dist_b))
    from .geo import project_xy

    first_xy = project_xy(first, lat0, lon0)
    second_xy = project_xy(second, lat0, lon0)
    sequence = 0.5 * (
        _sequence_score(first_xy, second_xy, config.extended_tolerance_m)
        + _sequence_score(second_xy, first_xy, config.extended_tolerance_m)
    )
    return {
        "coverage_a": _coverage(dist_a, config.extended_tolerance_m),
        "coverage_b": _coverage(dist_b, config.extended_tolerance_m),
        "coverage_a_normal": _coverage(dist_a, config.normal_tolerance_m),
        "coverage_b_normal": _coverage(dist_b, config.normal_tolerance_m),
        "distances": combined,
        "sequence": sequence,
        "first": first,
        "second": second,
    }


def _aligned_segments(track: PreparedTrack, reverse: bool, loop_against: Optional[PreparedTrack]) -> list[np.ndarray]:
    segments = [segment[::-1] if reverse else segment for segment in (track.coarse_segments or track.segments)]
    if reverse:
        segments = list(reversed(segments))
    if loop_against is not None and track.is_loop and loop_against.is_loop:
        flat = flatten_segments(segments)
        other = flatten_segments(loop_against.coarse_segments or loop_against.segments)
        aligned = _best_loop_alignment(other, flat)
        return [aligned]
    return segments


def compare_tracks(
    first: PreparedTrack,
    second: PreparedTrack,
    config: RouteMatchConfig = DEFAULT_CONFIG,
) -> RouteMatchResult:
    warnings: list[str] = []
    if not first.usable or not second.usable:
        return RouteMatchResult(
            similarity=0.0,
            category="different",
            same_route=False,
            secure=False,
            direction="UNKNOWN_DIRECTION",
            shape=first.shape,
            coverage_a=0.0,
            coverage_b=0.0,
            coverage_a_normal=0.0,
            coverage_b_normal=0.0,
            median_distance_m=float("inf"),
            p90_distance_m=float("inf"),
            p95_distance_m=float("inf"),
            max_distance_m=float("inf"),
            deviating_share=1.0,
            distance_similarity=0.0,
            sequence_score=0.0,
            start_distance_m=None,
            end_distance_m=None,
            confidence="lav",
            comparable=False,
            warnings=["insufficient_gps"],
        )

    first_segments = first.coarse_segments or first.segments
    second_forward = second.coarse_segments or second.segments
    candidates: list[tuple[str, list[np.ndarray], list[np.ndarray]]] = []
    if first.is_loop and second.is_loop:
        candidates.append(("LOOP_SHIFTED_START", first_segments, _aligned_segments(second, False, first)))
        forward_metrics = _pair_metrics(candidates[0][1], candidates[0][2], config)
        forward_strong = (
            forward_metrics["sequence"] >= 0.9
            and min(forward_metrics["coverage_a"], forward_metrics["coverage_b"]) >= 0.9
        )
        if not forward_strong:
            candidates.append(("REVERSE_DIRECTION", first_segments, _aligned_segments(second, True, first)))
    else:
        candidates.append(("SAME_DIRECTION", first_segments, second_forward))
        forward_metrics = _pair_metrics(first_segments, second_forward, config)
        forward_strong = (
            forward_metrics["sequence"] >= 0.9
            and min(forward_metrics["coverage_a"], forward_metrics["coverage_b"]) >= 0.9
        )
        if not forward_strong:
            reverse_segments = [segment[::-1] for segment in reversed(second_forward)]
            candidates.append(("REVERSE_DIRECTION", first_segments, reverse_segments))

    best_direction = candidates[0][0]
    best_metrics = forward_metrics
    best_sequence = forward_metrics["sequence"] + 0.15 * min(
        forward_metrics["coverage_a"], forward_metrics["coverage_b"]
    )
    for direction, left, right in candidates[1:]:
        metrics = _pair_metrics(left, right, config)
        rank = metrics["sequence"] + 0.15 * min(metrics["coverage_a"], metrics["coverage_b"])
        if rank > best_sequence:
            best_sequence = rank
            best_metrics = metrics
            best_direction = direction

    assert best_metrics is not None
    distances = best_metrics["distances"]
    finite = distances[np.isfinite(distances)]
    if len(finite) == 0:
        finite = np.array([1e9])
    median = float(np.median(finite))
    p90 = float(np.percentile(finite, 90))
    p95 = float(np.percentile(finite, 95))
    max_distance = float(np.max(finite))
    deviating = float(np.mean(finite > config.extended_tolerance_m))

    length_a = first.recorded_distance_m or first.match_distance_m or first.observed_distance_m or 0.0
    length_b = second.recorded_distance_m or second.match_distance_m or second.observed_distance_m or 0.0
    distance_similarity = 0.0
    if length_a > 0 and length_b > 0:
        distance_similarity = min(length_a, length_b) / max(length_a, length_b)

    short = max(length_a, length_b) < config.short_route_m
    min_distance_similarity = config.short_min_distance_similarity if short else config.min_distance_similarity
    loop = first.is_loop and second.is_loop
    start_distance = end_distance = None
    if first.start and second.start and first.end and second.end:
        if best_direction == "REVERSE_DIRECTION":
            start_distance = haversine_m(first.start[0], first.start[1], second.end[0], second.end[1])
            end_distance = haversine_m(first.end[0], first.end[1], second.start[0], second.start[1])
        else:
            start_distance = haversine_m(first.start[0], first.start[1], second.start[0], second.start[1])
            end_distance = haversine_m(first.end[0], first.end[1], second.end[0], second.end[1])

    mutual = min(best_metrics["coverage_a"], best_metrics["coverage_b"])
    mutual_normal = min(best_metrics["coverage_a_normal"], best_metrics["coverage_b_normal"])
    coverage_score = 0.5 * mutual + 0.5 * mutual_normal
    proximity_score = max(0.0, 1.0 - median / config.extended_tolerance_m) * 0.6 + max(
        0.0, 1.0 - p90 / (config.extended_tolerance_m * 1.6)
    ) * 0.4
    sequence_score = float(best_metrics["sequence"])
    weights = {
        "coverage": 0.40,
        "proximity": 0.20,
        "sequence": 0.20,
        "distance": 0.15,
        "endpoint": 0.05,
    }
    endpoint_score = 0.0
    if loop or best_direction == "LOOP_SHIFTED_START":
        weights["endpoint"] = 0.0
        weights["coverage"] += 0.05
    elif start_distance is not None and end_distance is not None:
        endpoint_limit = 80.0 if short else config.start_tolerance_m
        endpoint_score = max(0.0, 1.0 - max(start_distance, end_distance) / endpoint_limit)
    weight_sum = sum(weights.values()) or 1.0
    score = 100.0 * (
        weights["coverage"] * coverage_score
        + weights["proximity"] * proximity_score
        + weights["sequence"] * sequence_score
        + weights["distance"] * distance_similarity
        + weights["endpoint"] * endpoint_score
    ) / weight_sum
    score = float(max(0.0, min(100.0, score)))

    multiple_laps = (
        loop
        and distance_similarity < 0.7
        and distance_similarity > 0.4
        and mutual >= 0.85
    )
    shape = "loop" if loop else first.shape if first.shape == second.shape else "mixed"
    direction = best_direction
    if multiple_laps:
        direction = "MULTIPLE_LAPS"
        warnings.append("multiple_laps")
    elif first.shape == "out_and_back" or second.shape == "out_and_back":
        shape = "out_and_back"
        if direction == "SAME_DIRECTION" and sequence_score < config.min_sequence:
            direction = "OUT_AND_BACK"

    mins_ok = (
        mutual >= config.min_coverage_extended
        and mutual_normal >= config.min_coverage_normal
        and sequence_score >= config.min_sequence
        and distance_similarity >= min_distance_similarity
        and not multiple_laps
    )
    if mutual < 0.70:
        score = min(score, 79.99)
        warnings.append("coverage_below_70")
    if not mins_ok and score >= config.same_route_score:
        score = min(score, 94.99)
        warnings.append("minimumskrav_ikke_oppfylt")

    category = _category(score)
    if category == "same_route" and not mins_ok:
        category = "very_similar"
    secure = category == "same_route" and mins_ok and direction in {"SAME_DIRECTION", "LOOP_SHIFTED_START"}
    same_route = secure or (
        mins_ok and direction == "REVERSE_DIRECTION" and score >= 90 and mutual >= config.min_coverage_extended
    )
    if direction == "REVERSE_DIRECTION" and same_route:
        warnings.append("reverse_direction")
    if loop and direction == "LOOP_SHIFTED_START":
        warnings.append("shifted_loop_start")

    quality = min(first.quality_score, second.quality_score)
    if quality < 0.6:
        warnings.append("low_gps_quality")
    if first.elevation_profile and second.elevation_profile:
        first_alt = [value for value in first.elevation_profile if value is not None]
        second_alt = [value for value in second.elevation_profile if value is not None]
        if first_alt and second_alt and abs(float(np.median(first_alt)) - float(np.median(second_alt))) > 40:
            warnings.append("elevation_profile_differs")
    elif not first.elevation_profile or not second.elevation_profile:
        warnings.append("elevation_unavailable")

    confidence = "hoy" if secure and quality >= 0.7 else "middels" if same_route else "lav"
    comparable = secure and quality >= 0.55
    # Identiske spor skal kunne nå 100 når alle delmål er perfekte.
    if (
        mutual >= 0.999
        and median <= 1.0
        and sequence_score >= 0.999
        and distance_similarity >= 0.999
        and direction in {"SAME_DIRECTION", "LOOP_SHIFTED_START"}
    ):
        score = 100.0
        category = "same_route"
        secure = True
        same_route = True
        comparable = quality >= 0.55

    return RouteMatchResult(
        similarity=round(score, 2),
        category=category,
        same_route=bool(same_route),
        secure=bool(secure),
        direction=direction,
        shape=shape,
        coverage_a=round(best_metrics["coverage_a"], 4),
        coverage_b=round(best_metrics["coverage_b"], 4),
        coverage_a_normal=round(best_metrics["coverage_a_normal"], 4),
        coverage_b_normal=round(best_metrics["coverage_b_normal"], 4),
        median_distance_m=round(median, 2),
        p90_distance_m=round(p90, 2),
        p95_distance_m=round(p95, 2),
        max_distance_m=round(max_distance, 2),
        deviating_share=round(deviating, 4),
        distance_similarity=round(distance_similarity, 4),
        sequence_score=round(sequence_score, 4),
        start_distance_m=None if start_distance is None else round(start_distance, 1),
        end_distance_m=None if end_distance is None else round(end_distance, 1),
        confidence=confidence,
        comparable=bool(comparable),
        warnings=warnings,
    )
