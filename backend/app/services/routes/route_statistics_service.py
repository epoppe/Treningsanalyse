"""Rutestatistikk for sikre gjennomføringer med sammenlignbar distanse og retning."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Optional

from sqlalchemy.orm import Session

from ...database.models.activity import Activity
from ...database.models.route import RouteGroup, RouteMembership
from ..ranking_qualification import compatible_time_basis, ranking_time, route_rank_eligible


def _ranking_time(activity: Activity) -> tuple[Optional[float], str]:
    value, basis = ranking_time(activity)
    if basis == "duration_fallback":
        return value, "duration"
    return value, basis


def route_statistics(
    db: Session,
    route_id: str,
    *,
    activity_id: Optional[str] = None,
    include_reverse: bool = False,
) -> dict:
    group = db.query(RouteGroup).filter_by(route_id=route_id).first()
    if group is None:
        return {"status": "not_found", "routeId": route_id}

    memberships = db.query(RouteMembership).filter_by(route_id=route_id, excluded=False).all()
    activities = {
        activity.activity_id: activity
        for activity in db.query(Activity).filter(
            Activity.activity_id.in_([item.activity_id for item in memberships] or [""])
        )
    }
    typical = group.typical_distance_m or 0.0
    eligible = []
    for membership in memberships:
        activity = activities.get(membership.activity_id)
        if activity is None:
            continue
        qualification = route_rank_eligible(
            activity,
            membership,
            typical,
            include_reverse=include_reverse,
        )
        if not qualification["eligible"]:
            continue
        ranking_value, basis = _ranking_time(activity)
        if ranking_value is None:
            continue
        eligible.append((activity, membership, ranking_value, basis))

    bases = {("duration_fallback" if item[3] == "duration" else item[3]) for item in eligible}
    basis_label = compatible_time_basis(bases)
    excluded_incompatible = 0
    if basis_label == "mixed":
        kept = [item for item in eligible if item[3] == "elapsed"]
        excluded_incompatible = len(eligible) - len(kept)
        eligible = kept
        basis_label = "elapsed" if eligible else "mixed"
    elif basis_label == "duration_fallback":
        basis_label = "duration"

    eligible.sort(key=lambda item: item[0].start_time or datetime.min)
    times = [item[2] for item in eligible]
    paces = []
    heart_rates = []
    for activity, _membership, ranking_time, _basis in eligible:
        if activity.distance:
            paces.append(ranking_time / (activity.distance / 1000.0))
        if activity.average_heart_rate:
            heart_rates.append(activity.average_heart_rate)

    best = min(eligible, key=lambda item: item[2]) if eligible else None
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    recent = [
        item
        for item in eligible
        if item[0].start_time and item[0].start_time.replace(tzinfo=None) >= now - timedelta(days=365)
    ]
    best_recent = min(recent, key=lambda item: item[2]) if recent else None

    placement = None
    delta_best = None
    delta_previous = None
    previous_id = None
    if activity_id:
        ordered = sorted(eligible, key=lambda item: item[2])
        for index, item in enumerate(ordered, start=1):
            if item[0].activity_id == str(activity_id):
                placement = index
                if best:
                    delta_best = item[2] - best[2]
                break
        chronological = [item for item in eligible if item[0].activity_id != str(activity_id)]
        current = activities.get(str(activity_id))
        if current and current.start_time:
            earlier = [
                item
                for item in chronological
                if item[0].start_time and item[0].start_time < current.start_time
            ]
            if earlier:
                previous = earlier[-1]
                previous_id = previous[0].activity_id
                current_time, _basis = _ranking_time(current)
                if current_time is not None:
                    delta_previous = current_time - previous[2]

    return {
        "status": "ok",
        "routeId": route_id,
        "routeName": group.user_name or group.auto_name,
        "activityCount": len(memberships),
        "rankedCount": len(eligible),
        "timeBasis": basis_label,
        "excludedIncompatibleTimeBasis": excluded_incompatible,
        "firstActivityAt": group.first_activity_at.isoformat() if group.first_activity_at else None,
        "lastActivityAt": group.last_activity_at.isoformat() if group.last_activity_at else None,
        "bestTimeS": None if best is None else best[2],
        "bestActivityId": None if best is None else best[0].activity_id,
        "averageTimeS": None if not times else sum(times) / len(times),
        "medianTimeS": None if not times else float(median(times)),
        "bestPaceSPerKm": None if not paces else min(paces),
        "averageHeartRate": None if not heart_rates else sum(heart_rates) / len(heart_rates),
        "bestLast12MonthsActivityId": None if best_recent is None else best_recent[0].activity_id,
        "bestLast12MonthsTimeS": None if best_recent is None else best_recent[2],
        "placement": placement,
        "deltaBestS": delta_best,
        "previousActivityId": previous_id,
        "deltaPreviousS": delta_previous,
        "includeReverse": include_reverse,
    }
