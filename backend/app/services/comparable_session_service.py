"""Finn historisk sammenlignbare økter og percentile vs personlig baseline."""

from __future__ import annotations

import heapq
import re
from datetime import date, timedelta
from math import isfinite
from statistics import median
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session, defer, joinedload, selectinload

from ..database.models import BodyBattery, HRV, RestingHeartRate, Sleep
from ..database.models.activity import Activity, ActivityLap, ActivityRouteFingerprint
from ..storage import DataStorage
from ..utils.activity_filters import TREADMILL_TYPE_KEYS, is_running_activity
from .activity_time import activity_local_date
from .training_stress_service import activity_date_bounds
from .session_classifier_service import (
    INTERVAL_MIN_WORK_REPEATS,
    INTERVAL_WORK_MIN_SECONDS,
    SessionClassifierService,
)
from .coaching_request_cache import coaching_request_cache, get_cache, prefetch_activity_details
from .session_quality_service import SessionQualityService

DISTANCE_TOLERANCE_PCT = 0.15
DURATION_TOLERANCE_PCT = 0.20
TEMP_TOLERANCE_C = 8.0
ELEVATION_TOLERANCE_M = 80.0
HR_TOLERANCE_BPM = 12.0
WIND_TOLERANCE_MPS = 3.0
MIN_COMPARABLE = 3
BASELINE_WINDOWS = (7, 28, 42, 90)
# Puls ved jevn fart sammenlignes mot utøverens egen medianfart i vinduet.
PERSONAL_STEADY_SPEED_TOLERANCE = 0.08
# Operative heuristikker for puls ved sammenlignbar løpsfart, ikke kalibrerte sannsynligheter.
HR_SPEED_WINDOW_DAYS = 42
HR_SPEED_MIN_DURATION_S = 20 * 60
HR_SPEED_MAX_SPEED_DIFF = 0.02
HR_SPEED_MAX_DURATION_DIFF = 0.20
HR_SPEED_MIN_HR = 40.0
HR_SPEED_MAX_HR = 230.0
HR_SPEED_QUALITY_LOW = 3
HR_SPEED_QUALITY_MODERATE = 6
HR_SPEED_QUALITY_GOOD = 10
HR_SPEED_HIGH_DELTA_MAD = 6.0
HR_SPEED_SYSTEMATIC_SPEED = 0.01
HR_SPEED_TEMP_DIFF_C = 8.0
HR_SPEED_ASCENT_DIFF_M_PER_KM = 15.0
HR_SPEED_MISSING_CONTEXT_SHARE = 0.5
# Matching-score er en operativ heuristikk, ikke en kalibrert sannsynlighet.
# Høyere score betyr mer sammenlignbar økt. Puls inngår aldri.
HR_SPEED_SCORE_BASE = 1.0
HR_SPEED_WEIGHT_SPEED = 0.50
HR_SPEED_WEIGHT_DURATION = 0.18
HR_SPEED_WEIGHT_SURFACE_MATCH = 0.12
HR_SPEED_WEIGHT_SURFACE_MISMATCH = 0.08
HR_SPEED_WEIGHT_ROUTE_MATCH = 0.20
HR_SPEED_WEIGHT_ROUTE_MISMATCH = 0.04
HR_SPEED_WEIGHT_ROUTE_MISSING = 0.03
HR_SPEED_WEIGHT_TEMP = 0.20
HR_SPEED_TEMP_PENALTY_SCALE_C = 40.0
HR_SPEED_WEIGHT_TEMP_MISSING = 0.06
HR_SPEED_WEIGHT_WIND = 0.10
HR_SPEED_WIND_PENALTY_SCALE = 20.0
HR_SPEED_WEIGHT_WIND_MISSING = 0.03
HR_SPEED_WEIGHT_ASCENT = 0.16
HR_SPEED_ASCENT_PENALTY_SCALE = 80.0
HR_SPEED_WEIGHT_ASCENT_MISSING = 0.04
HR_SPEED_SCORE_SCALE = 1_000_000
HR_SPEED_SCORE_COST_OFFSET = 2_000_000
HR_SPEED_RELATIVE_EPS = 1e-12
INTERVAL_NAME_PATTERN = re.compile(r"\b(intervall|interval|intervaller)\b", re.IGNORECASE)
# Snevrere enn klassifisererens løp-token, som ellers ville merket vanlige norske øktnavn som konkurranse.
CLEAR_RACE_NAME_PATTERN = re.compile(
    r"\b(race|marathon|half\s*marathon|konkurranse|parkrun)\b",
    re.IGNORECASE,
)


class ComparableSessionService:
    """Matcher økter på rute, distanse, varighet, type, vær og intensitet."""

    def __init__(
        self,
        db: Session,
        storage: Optional[DataStorage] = None,
    ):
        self.db = db
        self.storage = storage
        self._classifier = SessionClassifierService(db, storage)
        self._quality = SessionQualityService(db, storage)
        self._quality._classifier = self._classifier

    def find_comparable_sessions(
        self,
        activity_id: str,
        *,
        limit: int = 10,
        include_treadmill: bool = False,
    ) -> Dict[str, Any]:
        if get_cache() is None:
            with coaching_request_cache():
                return self._find_comparable_sessions(
                    activity_id,
                    limit=limit,
                    include_treadmill=include_treadmill,
                )
        return self._find_comparable_sessions(
            activity_id,
            limit=limit,
            include_treadmill=include_treadmill,
        )

    def _find_comparable_sessions(
        self,
        activity_id: str,
        *,
        limit: int = 10,
        include_treadmill: bool = False,
    ) -> Dict[str, Any]:
        activity = (
            self.db.query(Activity)
            .options(
                joinedload(Activity.activity_type),
                selectinload(Activity.laps),
                defer(Activity.detailed_metrics),
            )
            .filter_by(activity_id=str(activity_id))
            .first()
        )
        if activity is None or not is_running_activity(activity, include_treadmill=include_treadmill):
            return {"status": "not_found", "activity_id": activity_id, "matches": []}

        self._prime_thresholds([activity], include_treadmill)
        prefetch_activity_details(self.storage, [activity.activity_id])
        classification = self._classifier.classify_activity(
            activity,
            include_treadmill=include_treadmill,
        )
        session_type = classification.get("session_type", "unknown")
        fingerprint = (
            self.db.query(ActivityRouteFingerprint)
            .filter_by(activity_id=str(activity.activity_id))
            .first()
        )

        candidates = (
            self.db.query(Activity)
            .options(
                joinedload(Activity.activity_type),
                selectinload(Activity.laps),
                defer(Activity.detailed_metrics),
            )
            .filter(Activity.activity_id != str(activity.activity_id))
            .order_by(Activity.start_time.desc())
            .limit(500)
            .all()
        )

        running: List[Activity] = []
        reference_indoor = _is_treadmill(activity)
        for candidate in candidates:
            if not is_running_activity(candidate, include_treadmill=include_treadmill):
                continue
            if _is_treadmill(candidate) != reference_indoor:
                continue
            running.append(candidate)

        # Kandidatene klassifiseres uten treadmill-flagg, slik den tidligere løkken gjorde.
        self._prime_thresholds(running, False)
        prefetch_activity_details(self.storage, [candidate.activity_id for candidate in running])
        candidate_fingerprints = self._fingerprints_for(running)

        scored: List[Tuple[float, Activity, Dict[str, Any]]] = []
        for candidate in running:
            match = self._score_similarity(
                activity,
                candidate,
                session_type,
                fingerprint,
                candidate_fingerprints,
            )
            if match["similarity"] >= 0.45:
                scored.append((match["similarity"], candidate, match))

        scored.sort(key=lambda item: item[0], reverse=True)
        matches = []
        for similarity, candidate, details in scored[:limit]:
            quality = self._quality.evaluate(candidate, include_treadmill=include_treadmill)
            matches.append(
                {
                    "activity_id": candidate.activity_id,
                    "activity_name": candidate.activity_name,
                    "date": activity_local_date(candidate).isoformat() if candidate.start_time else None,
                    "similarity": round(similarity, 3),
                    "match_reasons": details.get("reasons", []),
                    "distance_m": candidate.distance,
                    "duration_s": candidate.duration,
                    "average_heart_rate": candidate.average_heart_rate,
                    "average_speed": candidate.average_speed,
                    "temperature": candidate.temperature,
                    "wind_speed": candidate.wind_speed,
                    "surface": "treadmill" if _is_treadmill(candidate) else "outdoor",
                    "running_economy": candidate.running_economy,
                    "hr_drift_pct": candidate.hr_drift_pct,
                    "decoupling_percent": candidate.decoupling_percent,
                    "recovery_time_h": _recovery_hours(candidate.recovery_time),
                    "quality_score": quality.get("quality_score"),
                    "session_type": quality.get("session_type"),
                }
            )

        return {
            "status": "ok",
            "activity_id": str(activity.activity_id),
            "session_type": session_type,
            "matches": matches,
            "count": len(matches),
            "surface": "treadmill" if _is_treadmill(activity) else "outdoor",
            "uncertainty": _uncertainty(len(matches)),
        }

    def compare_to_personal_baseline(
        self,
        activity_id: str,
        *,
        include_treadmill: bool = False,
    ) -> Dict[str, Any]:
        if get_cache() is None:
            with coaching_request_cache():
                return self._compare_to_personal_baseline(
                    activity_id,
                    include_treadmill=include_treadmill,
                )
        return self._compare_to_personal_baseline(
            activity_id,
            include_treadmill=include_treadmill,
        )

    def _compare_to_personal_baseline(
        self,
        activity_id: str,
        *,
        include_treadmill: bool = False,
    ) -> Dict[str, Any]:
        comparable = self._find_comparable_sessions(
            activity_id,
            limit=25,
            include_treadmill=include_treadmill,
        )
        if comparable.get("status") != "ok":
            return comparable

        activity = (
            self.db.query(Activity)
            .options(
                joinedload(Activity.activity_type),
                selectinload(Activity.laps),
                defer(Activity.detailed_metrics),
            )
            .filter_by(activity_id=str(activity_id))
            .first()
        )
        current_quality = self._quality.evaluate(activity, include_treadmill=include_treadmill)
        current_score = current_quality.get("quality_score")

        peer_scores = [
            m["quality_score"]
            for m in comparable.get("matches", [])
            if m.get("quality_score") is not None
        ]

        percentile = None
        rank = None
        if current_score is not None and peer_scores:
            better = sum(1 for s in peer_scores if s < current_score)
            percentile = round(better / len(peer_scores) * 100.0, 1)
            rank = len(peer_scores) - better + 1

        return {
            "status": "ok",
            "activity_id": str(activity_id),
            "current_quality": current_quality,
            "comparable_count": len(peer_scores),
            "percentile_vs_comparable": percentile,
            "rank": rank,
            "baseline_median_quality": (
                round(sorted(peer_scores)[len(peer_scores) // 2], 1) if peer_scores else None
            ),
            "matches": comparable.get("matches", [])[:10],
            "limitations": (
                []
                if len(peer_scores) >= MIN_COMPARABLE
                else ["few_comparable_sessions — percentile uncertain"]
            ),
            "uncertainty": _uncertainty(len(peer_scores)),
            "surface": comparable.get("surface"),
        }

    def _prime_thresholds(self, activities: Sequence[Activity], include_treadmill: bool) -> None:
        days = [activity.start_time.date() for activity in activities if activity.start_time is not None]
        if not days:
            return
        resolved = self._classifier._coaching.resolve_lt_heart_rates_many(
            days,
            include_treadmill=include_treadmill,
        )
        for day, bounds in resolved.items():
            self._classifier._threshold_cache[(day, include_treadmill)] = bounds

    def _fingerprints_for(self, activities: Sequence[Activity]) -> Dict[str, ActivityRouteFingerprint]:
        ids = [str(activity.activity_id) for activity in activities if activity.activity_id is not None]
        if not ids:
            return {}
        rows = (
            self.db.query(ActivityRouteFingerprint)
            .filter(ActivityRouteFingerprint.activity_id.in_(ids))
            .all()
        )
        return {str(row.activity_id): row for row in rows}

    def _score_similarity(
        self,
        reference: Activity,
        candidate: Activity,
        session_type: str,
        fingerprint: Optional[ActivityRouteFingerprint],
        candidate_fingerprints: Optional[Dict[str, ActivityRouteFingerprint]] = None,
    ) -> Dict[str, Any]:
        score = 0.0
        weight = 0.0
        reasons: List[str] = []

        cand_class = self._classifier.classify_activity(candidate)
        if cand_class.get("session_type") == session_type:
            score += 0.25
            reasons.append("same_session_type")
        weight += 0.25

        if fingerprint and fingerprint.route_group_key:
            if candidate_fingerprints is not None:
                cand_fp = candidate_fingerprints.get(str(candidate.activity_id))
            else:
                cand_fp = (
                    self.db.query(ActivityRouteFingerprint)
                    .filter_by(activity_id=str(candidate.activity_id))
                    .first()
                )
            if cand_fp and cand_fp.route_group_key == fingerprint.route_group_key:
                score += 0.30
                reasons.append("same_route")
            weight += 0.30

        if reference.distance and candidate.distance and reference.distance > 0:
            ratio = abs(float(candidate.distance) - float(reference.distance)) / float(reference.distance)
            if ratio <= DISTANCE_TOLERANCE_PCT:
                score += 0.15 * (1 - ratio / DISTANCE_TOLERANCE_PCT)
                reasons.append("similar_distance")
            weight += 0.15

        if reference.duration and candidate.duration and reference.duration > 0:
            ratio = abs(float(candidate.duration) - float(reference.duration)) / float(reference.duration)
            if ratio <= DURATION_TOLERANCE_PCT:
                score += 0.10 * (1 - ratio / DURATION_TOLERANCE_PCT)
                reasons.append("similar_duration")
            weight += 0.10

        if reference.temperature is not None and candidate.temperature is not None:
            delta = abs(float(candidate.temperature) - float(reference.temperature))
            if delta <= TEMP_TOLERANCE_C:
                score += 0.08 * (1 - delta / TEMP_TOLERANCE_C)
                reasons.append("similar_temperature")
            weight += 0.08

        if reference.total_ascent is not None and candidate.total_ascent is not None:
            delta = abs(float(candidate.total_ascent) - float(reference.total_ascent))
            if delta <= ELEVATION_TOLERANCE_M:
                score += 0.07 * (1 - delta / ELEVATION_TOLERANCE_M)
                reasons.append("similar_elevation")
            weight += 0.07

        if reference.average_heart_rate and candidate.average_heart_rate:
            delta = abs(float(candidate.average_heart_rate) - float(reference.average_heart_rate))
            if delta <= HR_TOLERANCE_BPM:
                score += 0.05 * (1 - delta / HR_TOLERANCE_BPM)
                reasons.append("similar_hr_intensity")
            weight += 0.05

        if reference.average_speed and candidate.average_speed and reference.average_speed > 0:
            ratio = abs(float(candidate.average_speed) - float(reference.average_speed)) / float(reference.average_speed)
            if ratio <= 0.08:
                score += 0.06 * (1 - ratio / 0.08)
                reasons.append("similar_speed")
            weight += 0.06

        if reference.wind_speed is not None and candidate.wind_speed is not None:
            delta = abs(float(candidate.wind_speed) - float(reference.wind_speed))
            if delta <= WIND_TOLERANCE_MPS:
                score += 0.04 * (1 - delta / WIND_TOLERANCE_MPS)
                reasons.append("similar_wind")
            weight += 0.04

        similarity = score / weight if weight > 0 else 0.0
        return {"similarity": similarity, "reasons": reasons}


def _is_treadmill(activity: Activity) -> bool:
    type_key = activity.activity_type.type_key if activity.activity_type is not None else ""
    return (type_key or "").lower() in TREADMILL_TYPE_KEYS


def _recovery_hours(minutes: Optional[float]) -> Optional[float]:
    """Garmin recoveryTime lagres i minutter. Vis timer i personlig analyse."""
    if minutes is None:
        return None
    return round(float(minutes) / 60.0, 2)


def _uncertainty(count: int) -> str:
    if count < MIN_COMPARABLE:
        return "high"
    if count < 8:
        return "medium"
    return "low"


def _personal_steady_hr(activities: Sequence[Activity]) -> List[float]:
    """Puls fra økter nær utøverens egen medianfart, inkludert tredemølle."""
    candidates: List[Tuple[float, float]] = []
    for activity in activities:
        speed = _valid_speed(activity.average_speed)
        heart_rate = _valid_hr(activity.average_heart_rate)
        if speed is None or heart_rate is None:
            continue
        candidates.append((speed, heart_rate))
    if not candidates:
        return []
    center = float(median([speed for speed, _heart_rate in candidates]))
    return [
        heart_rate
        for speed, heart_rate in candidates
        if not _exceeds_relative_limit(speed, center, PERSONAL_STEADY_SPEED_TOLERANCE)
    ]


def _missing_baseline_reasons(
    metrics: Dict[str, Any],
    runs: Sequence[Activity],
) -> Dict[str, str]:
    reasons: Dict[str, str] = {}
    if metrics.get("hr_at_standardized_speed") is None:
        reasons["hr_at_standardized_speed"] = (
            "Ingen løpeøkter med fart og puls nær din vanlige fart i perioden."
            if runs
            else "Ingen løpeøkter i perioden."
        )
    if metrics.get("running_economy") is None:
        reasons["running_economy"] = (
            "Ingen løpeøkter med lagret løpsøkonomi i perioden."
            if runs
            else "Ingen løpeøkter i perioden."
        )
    if metrics.get("aerobic_decoupling") is None:
        reasons["aerobic_decoupling"] = (
            "Ingen løpeøkter med lagret aerob dekobling i perioden."
            if runs
            else "Ingen løpeøkter i perioden."
        )
    if metrics.get("recovery_after_hard_h") is None:
        reasons["recovery_after_hard_h"] = (
            "Garmin har ikke lagret anbefalt restitusjonstid på øktene. "
            "Verdien kan ikke beregnes fra lokale aktivitetsfiler."
        )
    return reasons


def _robust(values: Sequence[float]) -> Optional[Dict[str, Any]]:
    clean = sorted(float(value) for value in values if value is not None)
    if not clean:
        return None
    center = float(median(clean))
    mad = float(median([abs(value - center) for value in clean]))
    return {
        "n": len(clean),
        "median": round(center, 2),
        "mad": round(mad, 2),
        "p25": round(clean[max(0, (len(clean) - 1) // 4)], 2),
        "p75": round(clean[min(len(clean) - 1, (3 * (len(clean) - 1)) // 4)], 2),
    }


def speed_kmh(speed_mps: float) -> float:
    return float(speed_mps) * 3.6


def pace_seconds_per_km(speed_mps: float) -> Optional[float]:
    if speed_mps is None or not isfinite(speed_mps) or speed_mps <= 0:
        return None
    return 1000.0 / float(speed_mps)


def format_pace_min_per_km(speed_mps: Optional[float]) -> Optional[str]:
    seconds = pace_seconds_per_km(speed_mps) if speed_mps is not None else None
    if seconds is None:
        return None
    total = int(round(seconds))
    return f"{total // 60}:{total % 60:02d}"


def _finite(value: Any) -> Optional[float]:
    if isinstance(value, (int, float)) and isfinite(value):
        return float(value)
    return None


def _valid_hr(value: Any) -> Optional[float]:
    number = _finite(value)
    if number is None or not HR_SPEED_MIN_HR <= number <= HR_SPEED_MAX_HR:
        return None
    return number


def _valid_speed(value: Any) -> Optional[float]:
    number = _finite(value)
    if number is None or number <= 0:
        return None
    return number


def _ascent_per_km(activity: Activity) -> Optional[float]:
    ascent = _finite(activity.total_ascent)
    distance = _finite(activity.distance)
    if ascent is None or distance is None or distance <= 0:
        return None
    return ascent / (distance / 1000.0)


def _surface_key(activity: Activity) -> str:
    type_key = activity.activity_type.type_key if activity.activity_type is not None else ""
    return (type_key or "outdoor").lower()


def _is_race_or_interval(activity: Activity, laps: Sequence[ActivityLap]) -> bool:
    name = activity.activity_name or ""
    if CLEAR_RACE_NAME_PATTERN.search(name) or INTERVAL_NAME_PATTERN.search(name):
        return True
    if len(laps) < INTERVAL_MIN_WORK_REPEATS + 1:
        return False
    session_speed = _valid_speed(activity.average_speed)
    work_repeats = 0
    for lap in laps:
        duration = _finite(lap.duration) or 0.0
        if duration < INTERVAL_WORK_MIN_SECONDS:
            continue
        lap_speed = _valid_speed(lap.average_speed)
        if session_speed and lap_speed and lap_speed >= session_speed * 1.12:
            work_repeats += 1
    return work_repeats >= INTERVAL_MIN_WORK_REPEATS


def _eligible_hr_speed_session(
    activity: Activity, laps: Sequence[ActivityLap],
) -> Optional[Dict[str, Any]]:
    if not is_running_activity(activity, include_treadmill=False) or _is_treadmill(activity):
        return None
    duration = _finite(activity.duration)
    speed = _valid_speed(activity.average_speed)
    heart_rate = _valid_hr(activity.average_heart_rate)
    if duration is None or duration < HR_SPEED_MIN_DURATION_S or speed is None or heart_rate is None:
        return None
    if _is_race_or_interval(activity, laps):
        return None
    local_day = activity_local_date(activity)
    return {
        "activity_id": str(activity.activity_id),
        "date": local_day,
        "duration": duration,
        "speed": speed,
        "heart_rate": heart_rate,
        "temperature": _finite(activity.temperature),
        "wind_speed": _finite(activity.wind_speed),
        "ascent_per_km": _ascent_per_km(activity),
        "surface": _surface_key(activity),
    }


def _absolute_relative_diff(left: float, right: float) -> float:
    """Absolutt relativ forskjell: |a-b| / max(|a|, |b|)."""
    scale = max(abs(left), abs(right), 1e-9)
    return abs(left - right) / scale


def _exceeds_relative_limit(left: float, right: float, limit: float) -> bool:
    """Inklusiv grense: |a-b| > limit * max(|a|, |b|), uten divisjonsavrunding."""
    scale = max(abs(left), abs(right), 1e-9)
    return abs(left - right) > limit * scale + HR_SPEED_RELATIVE_EPS


def _signed_relative_diff(recent: float, previous: float) -> float:
    """Fortegnsbevart endring relativt til forrige periode."""
    if previous == 0:
        return 0.0
    return (recent - previous) / previous


def _pair_score(recent: Dict[str, Any], previous: Dict[str, Any], routes: Dict[str, str]) -> Optional[float]:
    speed_diff = _absolute_relative_diff(recent["speed"], previous["speed"])
    duration_diff = _absolute_relative_diff(recent["duration"], previous["duration"])
    if _exceeds_relative_limit(recent["speed"], previous["speed"], HR_SPEED_MAX_SPEED_DIFF):
        return None
    if _exceeds_relative_limit(recent["duration"], previous["duration"], HR_SPEED_MAX_DURATION_DIFF):
        return None
    score = HR_SPEED_SCORE_BASE
    score -= HR_SPEED_WEIGHT_SPEED * (speed_diff / HR_SPEED_MAX_SPEED_DIFF)
    score -= HR_SPEED_WEIGHT_DURATION * (duration_diff / HR_SPEED_MAX_DURATION_DIFF)
    if recent["surface"] == previous["surface"]:
        score += HR_SPEED_WEIGHT_SURFACE_MATCH
    else:
        score -= HR_SPEED_WEIGHT_SURFACE_MISMATCH
    recent_route = routes.get(recent["activity_id"])
    previous_route = routes.get(previous["activity_id"])
    if recent_route and previous_route:
        score += HR_SPEED_WEIGHT_ROUTE_MATCH if recent_route == previous_route else -HR_SPEED_WEIGHT_ROUTE_MISMATCH
    else:
        score -= HR_SPEED_WEIGHT_ROUTE_MISSING
    if recent["temperature"] is not None and previous["temperature"] is not None:
        score -= min(
            HR_SPEED_WEIGHT_TEMP,
            abs(recent["temperature"] - previous["temperature"]) / HR_SPEED_TEMP_PENALTY_SCALE_C,
        )
    else:
        score -= HR_SPEED_WEIGHT_TEMP_MISSING
    if recent["wind_speed"] is not None and previous["wind_speed"] is not None:
        score -= min(
            HR_SPEED_WEIGHT_WIND,
            abs(recent["wind_speed"] - previous["wind_speed"]) / HR_SPEED_WIND_PENALTY_SCALE,
        )
    else:
        score -= HR_SPEED_WEIGHT_WIND_MISSING
    if recent["ascent_per_km"] is not None and previous["ascent_per_km"] is not None:
        score -= min(
            HR_SPEED_WEIGHT_ASCENT,
            abs(recent["ascent_per_km"] - previous["ascent_per_km"]) / HR_SPEED_ASCENT_PENALTY_SCALE,
        )
    else:
        score -= HR_SPEED_WEIGHT_ASCENT_MISSING
    return score


def _add_flow_edge(graph: List[List[List[int]]], src: int, dst: int, cap: int, cost: int) -> None:
    graph[src].append([dst, len(graph[dst]), cap, cost])
    graph[dst].append([src, len(graph[src]) - 1, 0, -cost])


def _min_cost_max_matching(
    n_left: int,
    n_right: int,
    edges: Sequence[Tuple[int, int, int]],
) -> List[Tuple[int, int]]:
    """Bipartitt matching: maks antall par, deretter lavest kostnad. O(FVE) med potensialer."""
    if n_left == 0 or n_right == 0 or not edges:
        return []
    source = 0
    left_offset = 1
    right_offset = 1 + n_left
    sink = 1 + n_left + n_right
    graph: List[List[List[int]]] = [[] for _ in range(sink + 1)]
    for index in range(n_left):
        _add_flow_edge(graph, source, left_offset + index, 1, 0)
    for index in range(n_right):
        _add_flow_edge(graph, right_offset + index, sink, 1, 0)
    for left, right, cost in edges:
        _add_flow_edge(graph, left_offset + left, right_offset + right, 1, cost)

    node_count = sink + 1
    unreachable = 10**18
    potential = [0] * node_count
    while True:
        dist = [unreachable] * node_count
        prev_node = [-1] * node_count
        prev_edge = [-1] * node_count
        dist[source] = 0
        heap: List[Tuple[int, int]] = [(0, source)]
        while heap:
            current_dist, node = heapq.heappop(heap)
            if current_dist != dist[node]:
                continue
            for edge_index, edge in enumerate(graph[node]):
                if edge[2] <= 0:
                    continue
                nxt = edge[0]
                reduced = edge[3] + potential[node] - potential[nxt]
                next_dist = current_dist + reduced
                if next_dist < dist[nxt]:
                    dist[nxt] = next_dist
                    prev_node[nxt] = node
                    prev_edge[nxt] = edge_index
                    heapq.heappush(heap, (next_dist, nxt))
        if prev_node[sink] < 0:
            break
        for node in range(node_count):
            if dist[node] < unreachable:
                potential[node] += dist[node]
        node = sink
        while node != source:
            parent = prev_node[node]
            edge_index = prev_edge[node]
            edge = graph[parent][edge_index]
            edge[2] -= 1
            graph[node][edge[1]][2] += 1
            node = parent

    matched: List[Tuple[int, int]] = []
    for left in range(n_left):
        for edge in graph[left_offset + left]:
            right_node = edge[0]
            if right_offset <= right_node < sink and edge[2] == 0:
                matched.append((left, right_node - right_offset))
                break
    matched.sort()
    return matched


def _optimal_hr_speed_pairs(
    recent: Sequence[Dict[str, Any]],
    previous: Sequence[Dict[str, Any]],
    routes: Dict[str, str],
) -> List[Tuple[Dict[str, Any], Dict[str, Any], float]]:
    """Velg unike øktpar med flest par, deretter høyest samlet score, deretter ID-rang."""
    recent_rows = sorted(recent, key=lambda row: row["activity_id"])
    previous_rows = sorted(previous, key=lambda row: row["activity_id"])
    scored: List[Tuple[int, int, float]] = []
    for left, recent_row in enumerate(recent_rows):
        for right, previous_row in enumerate(previous_rows):
            score = _pair_score(recent_row, previous_row, routes)
            if score is None:
                continue
            scored.append((left, right, score))
    tie_base = len(recent_rows) * (len(previous_rows) + 1) + len(previous_rows) + 2
    flow_edges = []
    for left, right, score in scored:
        score_units = int(round(score * HR_SPEED_SCORE_SCALE))
        inverted = HR_SPEED_SCORE_COST_OFFSET - score_units
        tie = left * (len(previous_rows) + 1) + right
        flow_edges.append((left, right, inverted * tie_base + tie))
    matched = _min_cost_max_matching(len(recent_rows), len(previous_rows), flow_edges)
    score_by_index = {(left, right): score for left, right, score in scored}
    pairs = [
        (recent_rows[left], previous_rows[right], score_by_index[(left, right)])
        for left, right in matched
    ]
    pairs.sort(key=lambda item: (item[0]["activity_id"], item[1]["activity_id"]))
    return pairs


def _quality_from_pairs(pair_count: int) -> str:
    if pair_count < HR_SPEED_QUALITY_LOW:
        return "INSUFFICIENT_DATA"
    if pair_count < HR_SPEED_QUALITY_MODERATE:
        return "LOW"
    if pair_count < HR_SPEED_QUALITY_GOOD:
        return "MODERATE"
    return "GOOD"


def _downgrade(quality: str) -> str:
    order = ["INSUFFICIENT_DATA", "LOW", "MODERATE", "GOOD"]
    index = order.index(quality)
    return order[max(1, index - 1)] if quality != "INSUFFICIENT_DATA" else quality


def _hr_speed_explanation(quality: str, delta: Optional[float], mad: Optional[float]) -> str:
    if quality == "INSUFFICIENT_DATA" or delta is None:
        return "Det er for få sammenlignbare øktpar til å vurdere utviklingen i puls."
    uncertain = quality in {"LOW", "INSUFFICIENT_DATA"} or (mad is not None and mad >= HR_SPEED_HIGH_DELTA_MAD) or abs(delta) < 2
    if uncertain:
        return "Endringen er liten eller variasjonen er stor, så utviklingen i puls er usikker."
    if delta < 0:
        return (
            "Pulsen er lavere ved sammenlignbar løpsfart. "
            "Dette er forenlig med forbedret aerob effektivitet."
        )
    return (
        "Pulsen er høyere ved sammenlignbar løpsfart. "
        "Dette kan ha flere årsaker og sier ikke alene noe sikkert om formen."
    )


def compare_hr_at_comparable_speed(
    activities: Sequence[Activity],
    day: date,
    *,
    laps_by_activity: Optional[Dict[str, List[ActivityLap]]] = None,
    routes: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Sammenlign puls ved matchet løpsfart. Puls brukes ikke i matchingen."""
    recent_end = day - timedelta(days=1)
    recent_start = day - timedelta(days=HR_SPEED_WINDOW_DAYS)
    previous_end = recent_start - timedelta(days=1)
    previous_start = previous_end - timedelta(days=HR_SPEED_WINDOW_DAYS - 1)
    laps_by_activity = laps_by_activity or {}
    routes = routes or {}
    previous: List[Dict[str, Any]] = []
    recent: List[Dict[str, Any]] = []
    for activity in activities:
        if activity.start_time is None:
            continue
        local_day = activity_local_date(activity)
        if local_day >= day:
            continue
        session = _eligible_hr_speed_session(activity, laps_by_activity.get(str(activity.activity_id), []))
        if session is None:
            continue
        if previous_start <= local_day <= previous_end:
            previous.append(session)
        elif recent_start <= local_day <= recent_end:
            recent.append(session)
    previous.sort(key=lambda row: (row["date"].isoformat(), row["activity_id"]))
    recent.sort(key=lambda row: (row["date"].isoformat(), row["activity_id"]))

    pairs = []
    for recent_row, previous_row, _score in _optimal_hr_speed_pairs(recent, previous, routes):
        recent_id = recent_row["activity_id"]
        previous_id = previous_row["activity_id"]
        speed_rel = _signed_relative_diff(recent_row["speed"], previous_row["speed"])
        pairs.append({
            "recent_activity_id": recent_id,
            "previous_activity_id": previous_id,
            "hr_delta": round(recent_row["heart_rate"] - previous_row["heart_rate"], 2),
            "speed_delta_mps": round(recent_row["speed"] - previous_row["speed"], 4),
            "duration_delta_s": round(recent_row["duration"] - previous_row["duration"], 1),
            "relative_speed_diff": round(speed_rel, 4),
            "temperature_delta": (
                None if recent_row["temperature"] is None or previous_row["temperature"] is None
                else round(recent_row["temperature"] - previous_row["temperature"], 2)
            ),
            "ascent_per_km_delta": (
                None if recent_row["ascent_per_km"] is None or previous_row["ascent_per_km"] is None
                else round(recent_row["ascent_per_km"] - previous_row["ascent_per_km"], 2)
            ),
            "recent_hr": recent_row["heart_rate"],
            "previous_hr": previous_row["heart_rate"],
            "recent_speed": recent_row["speed"],
            "previous_speed": previous_row["speed"],
            "missing_temperature": recent_row["temperature"] is None or previous_row["temperature"] is None,
        })

    hr_deltas = [pair["hr_delta"] for pair in pairs]
    robust_delta = _robust(hr_deltas)
    quality = _quality_from_pairs(len(pairs))
    reasons = []
    if pairs:
        if robust_delta and robust_delta["mad"] >= HR_SPEED_HIGH_DELTA_MAD:
            quality = _downgrade(quality)
            reasons.append("high_hr_delta_variation")
        median_speed_rel = float(median([
            _absolute_relative_diff(pair["recent_speed"], pair["previous_speed"]) for pair in pairs
        ]))
        if median_speed_rel >= HR_SPEED_SYSTEMATIC_SPEED:
            quality = _downgrade(quality)
            reasons.append("systematic_speed_difference")
        temp_deltas = [abs(pair["temperature_delta"]) for pair in pairs if pair["temperature_delta"] is not None]
        if temp_deltas and float(median(temp_deltas)) >= HR_SPEED_TEMP_DIFF_C:
            quality = _downgrade(quality)
            reasons.append("large_temperature_difference")
        ascent_deltas = [abs(pair["ascent_per_km_delta"]) for pair in pairs if pair["ascent_per_km_delta"] is not None]
        if ascent_deltas and float(median(ascent_deltas)) >= HR_SPEED_ASCENT_DIFF_M_PER_KM:
            quality = _downgrade(quality)
            reasons.append("large_ascent_difference")
        missing_share = sum(1 for pair in pairs if pair["missing_temperature"]) / len(pairs)
        if missing_share >= HR_SPEED_MISSING_CONTEXT_SHARE:
            quality = _downgrade(quality)
            reasons.append("missing_context")
    median_recent_speed = float(median([pair["recent_speed"] for pair in pairs])) if pairs else None
    median_previous_speed = float(median([pair["previous_speed"] for pair in pairs])) if pairs else None
    comparable_speed = None
    if median_recent_speed is not None and median_previous_speed is not None:
        comparable_speed = (median_recent_speed + median_previous_speed) / 2.0
    delta = None if not robust_delta or quality == "INSUFFICIENT_DATA" else robust_delta["median"]
    return {
        "recent_period": {"start": recent_start.isoformat(), "end": recent_end.isoformat()},
        "previous_period": {"start": previous_start.isoformat(), "end": previous_end.isoformat()},
        "pair_count": len(pairs),
        "quality": quality,
        "quality_reasons": reasons,
        "median_hr_previous": None if not pairs else round(float(median([pair["previous_hr"] for pair in pairs])), 2),
        "median_hr_recent": None if not pairs else round(float(median([pair["recent_hr"] for pair in pairs])), 2),
        "median_speed_previous_mps": None if median_previous_speed is None else round(median_previous_speed, 3),
        "median_speed_recent_mps": None if median_recent_speed is None else round(median_recent_speed, 3),
        "median_speed_previous_kmh": None if median_previous_speed is None else round(speed_kmh(median_previous_speed), 2),
        "median_speed_recent_kmh": None if median_recent_speed is None else round(speed_kmh(median_recent_speed), 2),
        "comparable_speed_mps": None if comparable_speed is None else round(comparable_speed, 3),
        "comparable_speed_kmh": None if comparable_speed is None else round(speed_kmh(comparable_speed), 2),
        "comparable_pace_min_per_km": format_pace_min_per_km(comparable_speed),
        "median_hr_delta": None if robust_delta is None else robust_delta["median"],
        "hr_delta_mad": None if robust_delta is None else robust_delta["mad"],
        "share_lower_hr": None if not pairs else round(sum(1 for value in hr_deltas if value < 0) / len(pairs), 3),
        "median_relative_speed_diff": (
            None if not pairs else round(float(median([pair["relative_speed_diff"] for pair in pairs])), 4)
        ),
        "conclude": quality != "INSUFFICIENT_DATA" and delta is not None,
        "explanation": _hr_speed_explanation(quality, None if robust_delta is None else robust_delta["median"], None if robust_delta is None else robust_delta["mad"]),
        "method": "paired_outdoor_runs_speed_duration",
        "limitations": [
            "heart_rate_not_used_for_matching",
            "reference_day_excluded",
            "quality_is_operational_heuristic",
            "not_a_direct_running_economy_measurement",
        ],
        "pairs": pairs,
    }


def personal_baselines(db: Session, day: date) -> Dict[str, Any]:
    """Robuste personlige normalverdier. Vinduet slutter dagen før `day`."""
    windows: Dict[str, Dict[str, Any]] = {}
    window_start = day - timedelta(days=max(BASELINE_WINDOWS))
    window_end = day - timedelta(days=1)
    activities = (
        db.query(Activity)
        .options(joinedload(Activity.activity_type), defer(Activity.detailed_metrics))
        .filter(activity_date_bounds(window_start, window_end))
        .all()
    )
    activity_ids = [str(activity.activity_id) for activity in activities]
    laps_by_activity: Dict[str, List[ActivityLap]] = {}
    routes: Dict[str, str] = {}
    if activity_ids:
        for lap in db.query(ActivityLap).filter(ActivityLap.activity_id.in_(activity_ids)).all():
            laps_by_activity.setdefault(str(lap.activity_id), []).append(lap)
        routes = {
            str(row.activity_id): row.route_group_key
            for row in db.query(ActivityRouteFingerprint)
            .filter(ActivityRouteFingerprint.activity_id.in_(activity_ids))
            .all()
            if row.route_group_key
        }
    primary_runs: List[Activity] = []
    for window in BASELINE_WINDOWS:
        start = day - timedelta(days=window)
        end = day - timedelta(days=1)
        hrv = [
            float(row.rmssd)
            for row in db.query(HRV.rmssd).filter(
                HRV.measurement_date >= start,
                HRV.measurement_date <= end,
                HRV.rmssd.isnot(None),
            )
        ]
        rhr = [
            float(row.resting_heart_rate)
            for row in db.query(RestingHeartRate.resting_heart_rate).filter(
                RestingHeartRate.measurement_date >= start,
                RestingHeartRate.measurement_date <= end,
                RestingHeartRate.resting_heart_rate.isnot(None),
            )
        ]
        sleep = [
            float(row.total_sleep_time) / 3600.0
            for row in db.query(Sleep.total_sleep_time).filter(
                Sleep.sleep_date >= start,
                Sleep.sleep_date <= end,
                Sleep.total_sleep_time.isnot(None),
            )
        ]
        battery = [
            float(row.max_body_battery)
            for row in db.query(BodyBattery.max_body_battery).filter(
                BodyBattery.date >= start,
                BodyBattery.date <= end,
                BodyBattery.max_body_battery.isnot(None),
            )
        ]
        window_runs: List[Activity] = []
        economy: List[float] = []
        decoupling: List[float] = []
        recovery: List[float] = []
        for activity in activities:
            local_day = activity_local_date(activity)
            if local_day < start or local_day > end:
                continue
            if not is_running_activity(activity, include_treadmill=True):
                continue
            window_runs.append(activity)
            if activity.running_economy is not None:
                economy.append(float(activity.running_economy))
            if activity.decoupling_percent is not None:
                decoupling.append(float(activity.decoupling_percent))
            if (
                activity.total_training_effect is not None
                and float(activity.total_training_effect) >= 3.5
                and activity.recovery_time is not None
            ):
                hours = _recovery_hours(activity.recovery_time)
                if hours is not None:
                    recovery.append(hours)
        windows[str(window)] = {
            "hrv_rmssd": _robust(hrv),
            "resting_heart_rate": _robust(rhr),
            "sleep_hours": _robust(sleep),
            "body_battery_max": _robust(battery),
            "hr_at_standardized_speed": _robust(_personal_steady_hr(window_runs)),
            "running_economy": _robust(economy),
            "aerobic_decoupling": _robust(decoupling),
            "recovery_after_hard_h": _robust(recovery),
        }
        if window == 28:
            primary_runs = window_runs
    missing_reasons = _missing_baseline_reasons(windows["28"], primary_runs)
    return {
        "as_of": day.isoformat(),
        "baseline_ends": (day - timedelta(days=1)).isoformat(),
        "windows_days": list(BASELINE_WINDOWS),
        "primary_window_days": 28,
        "metrics": windows["28"],
        "missing_reasons": missing_reasons,
        "by_window": windows,
        "method": "median_mad_percentiles",
        "limitations": [
            "baseline_excludes_as_of_day",
            "treadmill_included_in_personal_running_baselines",
            "steady_hr_uses_personal_median_speed",
            "missing_values_are_omitted_not_imputed",
        ],
        "comparable_hr_at_speed": compare_hr_at_comparable_speed(
            activities, day, laps_by_activity=laps_by_activity, routes=routes,
        ),
    }
