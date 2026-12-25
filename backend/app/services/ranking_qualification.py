"""Felles tidsgrunnlag og kvalifisering for rute, segment og rekordarkiv.

Konkurranser og observerte rekorder rangeres på elapsed time. Duration brukes
bare som dokumentert fallback når elapsed mangler, og tidsgrunnlaget returneres
alltid sammen med verdien. Inkompatible grunnlag blandes ikke i samme rangering
uten at det merkes.
"""

from __future__ import annotations

from typing import Any, Optional

from .routes.config import DEFAULT_CONFIG

RANKING_DISTANCE_RATIO = DEFAULT_CONFIG.ranking_distance_ratio


def ranking_time(activity: Any) -> tuple[Optional[float], str]:
    elapsed = getattr(activity, "elapsed_duration", None)
    duration = getattr(activity, "duration", None)
    if elapsed is not None and float(elapsed) > 0:
        return float(elapsed), "elapsed"
    if duration is not None and float(duration) > 0:
        return float(duration), "duration_fallback"
    return None, "missing"


def compatible_time_basis(bases: set[str]) -> str:
    cleaned = {basis for basis in bases if basis and basis != "missing"}
    if cleaned == {"elapsed"}:
        return "elapsed"
    if cleaned == {"duration_fallback"}:
        return "duration_fallback"
    if not cleaned:
        return "missing"
    return "mixed"


def distance_comparable(activity_distance_m: Optional[float], typical_distance_m: Optional[float], *, manual: bool = False) -> bool:
    if manual:
        return True
    if not typical_distance_m or not activity_distance_m:
        return True
    ratio = abs(float(activity_distance_m) - float(typical_distance_m)) / float(typical_distance_m)
    return ratio <= RANKING_DISTANCE_RATIO


def inferred_lap_count(activity_distance_m: Optional[float], typical_distance_m: Optional[float]) -> Optional[int]:
    if not activity_distance_m or not typical_distance_m or typical_distance_m <= 0:
        return None
    ratio = float(activity_distance_m) / float(typical_distance_m)
    nearest = int(round(ratio))
    if nearest < 1:
        return None
    if abs(ratio - nearest) <= RANKING_DISTANCE_RATIO * max(nearest, 1):
        return nearest
    return None


def route_rank_eligible(
    activity: Any,
    membership: Any,
    typical_distance_m: Optional[float],
    *,
    include_reverse: bool = False,
) -> dict[str, Any]:
    reasons: list[str] = []
    manual = getattr(membership, "membership_source", None) == "manual"
    if getattr(membership, "excluded", False):
        reasons.append("EXCLUDED")
    if not getattr(membership, "secure", False) and not manual:
        reasons.append("UNCERTAIN_ROUTE_MATCH")
    direction = getattr(membership, "direction", None)
    if direction == "REVERSE_DIRECTION" and not include_reverse:
        reasons.append("REVERSE_DIRECTION")
    if not distance_comparable(getattr(activity, "distance", None), typical_distance_m, manual=manual):
        reasons.append("DISTANCE_MISMATCH")
    laps = inferred_lap_count(getattr(activity, "distance", None), typical_distance_m)
    if typical_distance_m and laps not in {None, 1} and not manual:
        reasons.append("LAP_COUNT")
    time_s, basis = ranking_time(activity)
    if time_s is None:
        reasons.append("MISSING_TIME")
    return {
        "eligible": not reasons,
        "reasons": reasons,
        "time_s": time_s,
        "time_basis": basis,
        "lap_count": laps,
        "manual": manual,
        "direction": direction or "ANY",
    }


def segment_record_status(*, approved: bool, rankable: bool, rejected: bool) -> str:
    """Geografisk treff er ikke automatisk rekordgodkjent.

    approved: geografisk godkjent passering.
    rankable: tidsmessig pålitelig og egnet for rangering.
    Rekordgodkjent krever både approved og rankable.
    """
    if rejected:
        return "REJECTED"
    if approved and rankable:
        return "AUTO_ACCEPTED"
    return "REVIEW_REQUIRED"
