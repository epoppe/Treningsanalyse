"""Grupperer aktiviteter mot representativ rutegeometri, uten kjedekobling."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ...database.models.activity import Activity, ActivityRouteFingerprint, ActivityRouteMatch
from ...database.models.route import RouteGroup, RouteMatchOverride, RouteMembership
from .config import ALGORITHM_VERSION


def _next_route_id(db: Session) -> str:
    existing = [row[0] for row in db.query(RouteGroup.route_id).all()]
    numbers = []
    for route_id in existing:
        if route_id.startswith("route-"):
            try:
                numbers.append(int(route_id.split("-", 1)[1]))
            except ValueError:
                continue
    return f"route-{(max(numbers) + 1) if numbers else 1:04d}"


def _auto_name(route_id: str, distance_m: float | None) -> str:
    number = route_id.split("-")[-1]
    if distance_m:
        km = f"{distance_m / 1000:.2f}".replace(".", ",")
        return f"Rute {number} – {km} km"
    return f"Rute {number}"


def refresh_group(db: Session, route_id: str) -> None:
    group = db.query(RouteGroup).filter_by(route_id=route_id).first()
    if group is None:
        return
    memberships = (
        db.query(RouteMembership)
        .filter_by(route_id=route_id, excluded=False)
        .all()
    )
    activities = {
        activity.activity_id: activity
        for activity in db.query(Activity).filter(
            Activity.activity_id.in_([item.activity_id for item in memberships] or [""])
        )
    }
    times = [activities[item.activity_id].start_time for item in memberships if item.activity_id in activities]
    times = [stamp for stamp in times if stamp is not None]
    distances = [
        activities[item.activity_id].distance
        for item in memberships
        if item.activity_id in activities and activities[item.activity_id].distance
    ]
    similarities = [item.similarity for item in memberships if item.similarity is not None]
    group.activity_count = len(memberships)
    group.first_activity_at = min(times) if times else None
    group.last_activity_at = max(times) if times else None
    group.typical_distance_m = sorted(distances)[len(distances) // 2] if distances else group.typical_distance_m
    group.mean_similarity = sum(similarities) / len(similarities) if similarities else None
    group.auto_name = _auto_name(route_id, group.typical_distance_m)
    group.algorithm_version = ALGORITHM_VERSION
    group.updated_at = datetime.now(timezone.utc)
    if group.representative_activity_id not in {item.activity_id for item in memberships} and memberships:
        group.representative_activity_id = memberships[0].activity_id


def assign_group(db: Session, activity_id: str) -> str | None:
    fingerprint = db.query(ActivityRouteFingerprint).filter_by(activity_id=activity_id).first()
    if fingerprint is None or not fingerprint.coarse_segments:
        membership = db.query(RouteMembership).filter_by(activity_id=activity_id).first()
        if membership and membership.membership_source != "manual":
            route_id = membership.route_id
            db.delete(membership)
            refresh_group(db, route_id)
        fingerprint_key = None
        if fingerprint is not None:
            fingerprint.route_group_key = None
        return fingerprint_key

    manual = (
        db.query(RouteMembership)
        .filter_by(activity_id=activity_id, membership_source="manual")
        .first()
    )
    if manual and manual.excluded:
        fingerprint.route_group_key = None
        refresh_group(db, manual.route_id)
        return None
    if manual and not manual.excluded:
        fingerprint.route_group_key = manual.route_id
        refresh_group(db, manual.route_id)
        return manual.route_id

    excluded_routes = {
        row.route_id
        for row in db.query(RouteMatchOverride).filter_by(activity_id=activity_id, action="exclude")
        if row.route_id
    }
    rejected = {
        row.other_activity_id
        for row in db.query(RouteMatchOverride).filter_by(activity_id=activity_id, action="reject_match")
        if row.other_activity_id
    }

    groups = db.query(RouteGroup).all()
    best: tuple[float, RouteGroup, str] | None = None
    for group in groups:
        if group.route_id in excluded_routes or not group.representative_activity_id:
            continue
        representative_id = group.representative_activity_id
        if representative_id in rejected or representative_id == activity_id:
            continue
        left, right = sorted([activity_id, representative_id])
        stored = (
            db.query(ActivityRouteMatch)
            .filter_by(activity_id=left, matched_activity_id=right)
            .first()
        )
        if stored is None or not stored.same_route:
            continue
        direction = stored.direction or ("REVERSE_DIRECTION" if stored.reverse_direction else "SAME_DIRECTION")
        if direction not in {"SAME_DIRECTION", "REVERSE_DIRECTION", "LOOP_SHIFTED_START"}:
            continue
        similarity = stored.similarity_pct if stored.similarity_pct is not None else (stored.similarity_score or 0) * 100
        if best is None or similarity > best[0]:
            best = (similarity, group, direction)

    existing = db.query(RouteMembership).filter_by(activity_id=activity_id).first()
    own_route_id = existing.route_id if existing and existing.membership_source != "manual" else None
    if best is None and own_route_id and own_route_id not in excluded_routes:
        own_group = db.query(RouteGroup).filter_by(route_id=own_route_id).first()
        if own_group is not None:
            other_ids = [
                row.activity_id
                for row in db.query(RouteMembership).filter(
                    RouteMembership.route_id == own_route_id,
                    RouteMembership.activity_id != activity_id,
                    RouteMembership.excluded.is_(False),
                )
            ]
            if not other_ids and own_group.representative_activity_id == activity_id:
                best = (100.0, own_group, existing.direction or "SAME_DIRECTION")
            for other_id in other_ids:
                left, right = sorted([activity_id, other_id])
                stored = (
                    db.query(ActivityRouteMatch)
                    .filter_by(activity_id=left, matched_activity_id=right)
                    .first()
                )
                if stored is None or not stored.same_route:
                    continue
                direction = stored.direction or ("REVERSE_DIRECTION" if stored.reverse_direction else "SAME_DIRECTION")
                if direction not in {"SAME_DIRECTION", "REVERSE_DIRECTION", "LOOP_SHIFTED_START"}:
                    continue
                similarity = stored.similarity_pct if stored.similarity_pct is not None else (stored.similarity_score or 0) * 100
                if best is None or similarity > best[0]:
                    best = (similarity, own_group, direction)

    if existing and existing.membership_source != "manual":
        old_route = existing.route_id
        db.delete(existing)
        db.flush()
        refresh_group(db, old_route)

    if best is None:
        route_id = _next_route_id(db)
        group = RouteGroup(
            route_id=route_id,
            auto_name=_auto_name(route_id, fingerprint.route_distance_m),
            representative_activity_id=activity_id,
            typical_distance_m=fingerprint.route_distance_m,
            algorithm_version=ALGORITHM_VERSION,
        )
        db.add(group)
        db.flush()
        direction = "SAME_DIRECTION"
        similarity = 100.0
        secure = True
    else:
        similarity, group, direction = best
        route_id = group.route_id
        secure = direction != "REVERSE_DIRECTION"

    db.add(
        RouteMembership(
            route_id=route_id,
            activity_id=activity_id,
            direction=direction,
            similarity=similarity,
            secure=secure,
            membership_source="auto",
            excluded=False,
        )
    )
    fingerprint.route_group_key = route_id
    db.flush()
    refresh_group(db, route_id)
    return route_id
