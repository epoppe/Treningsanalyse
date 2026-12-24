"""Geografisk kandidatsøk før detaljert rutesammenligning."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from ...database.models.activity import ActivityRouteFingerprint
from ...database.models.route import RouteGroup
from .config import DEFAULT_CONFIG, RouteMatchConfig
from .geo import haversine_m, meters_to_deg


def ensure_rtree(db: Session) -> bool:
    bind = db.get_bind()
    if bind.dialect.name != "sqlite":
        return False
    try:
        db.execute(
            text(
                "CREATE VIRTUAL TABLE IF NOT EXISTS activity_route_rtree USING rtree("
                "id, min_lat, max_lat, min_lon, max_lon)"
            )
        )
        return True
    except Exception:
        db.rollback()
        return False


def upsert_rtree(db: Session, row: ActivityRouteFingerprint) -> None:
    if row.rtree_id is None or row.bbox_min_latitude is None:
        return
    if not ensure_rtree(db):
        return
    db.execute(text("DELETE FROM activity_route_rtree WHERE id = :id"), {"id": row.rtree_id})
    db.execute(
        text(
            "INSERT INTO activity_route_rtree(id, min_lat, max_lat, min_lon, max_lon) "
            "VALUES (:id, :min_lat, :max_lat, :min_lon, :max_lon)"
        ),
        {
            "id": row.rtree_id,
            "min_lat": row.bbox_min_latitude,
            "max_lat": row.bbox_max_latitude,
            "min_lon": row.bbox_min_longitude,
            "max_lon": row.bbox_max_longitude,
        },
    )


def delete_rtree(db: Session, rtree_id: int | None) -> None:
    if rtree_id is None:
        return
    if not ensure_rtree(db):
        return
    db.execute(text("DELETE FROM activity_route_rtree WHERE id = :id"), {"id": rtree_id})


def find_candidates(
    db: Session,
    fingerprint: ActivityRouteFingerprint,
    config: RouteMatchConfig = DEFAULT_CONFIG,
) -> list[ActivityRouteFingerprint]:
    if fingerprint.bbox_min_latitude is None or fingerprint.centroid_latitude is None:
        return []
    length = fingerprint.match_distance_m or fingerprint.route_distance_m or 0.0
    buffer_m = config.short_geo_buffer_m if length < config.short_route_m else config.geo_buffer_m
    d_lat, d_lon = meters_to_deg(fingerprint.centroid_latitude, buffer_m)
    min_lat = fingerprint.bbox_min_latitude - d_lat
    max_lat = fingerprint.bbox_max_latitude + d_lat
    min_lon = fingerprint.bbox_min_longitude - d_lon
    max_lon = fingerprint.bbox_max_longitude + d_lon

    query = db.query(
        ActivityRouteFingerprint.activity_id,
        ActivityRouteFingerprint.match_distance_m,
        ActivityRouteFingerprint.route_distance_m,
        ActivityRouteFingerprint.centroid_latitude,
        ActivityRouteFingerprint.centroid_longitude,
        ActivityRouteFingerprint.sport_type,
        ActivityRouteFingerprint.rtree_id,
    ).filter(
        ActivityRouteFingerprint.activity_id != fingerprint.activity_id,
        ActivityRouteFingerprint.bbox_min_latitude.isnot(None),
        ActivityRouteFingerprint.bbox_min_latitude <= max_lat,
        ActivityRouteFingerprint.bbox_max_latitude >= min_lat,
        ActivityRouteFingerprint.bbox_min_longitude <= max_lon,
        ActivityRouteFingerprint.bbox_max_longitude >= min_lon,
    )
    if fingerprint.sport_type:
        query = query.filter(
            (ActivityRouteFingerprint.sport_type == fingerprint.sport_type)
            | (ActivityRouteFingerprint.sport_type.is_(None))
        )

    if ensure_rtree(db) and fingerprint.rtree_id is not None:
        ids = [
            row[0]
            for row in db.execute(
                text(
                    "SELECT id FROM activity_route_rtree "
                    "WHERE max_lat >= :min_lat AND min_lat <= :max_lat "
                    "AND max_lon >= :min_lon AND min_lon <= :max_lon"
                ),
                {"min_lat": min_lat, "max_lat": max_lat, "min_lon": min_lon, "max_lon": max_lon},
            )
        ]
        if ids:
            query = query.filter(ActivityRouteFingerprint.rtree_id.in_(ids))

    ratio_limit = config.short_distance_ratio if length < config.short_route_m else config.max_distance_ratio
    # Flere runder skal fortsatt kunne bli kandidater, men ikke rangeres som samme prestasjon.
    ratio_limit = max(ratio_limit, 0.55)
    rows = []
    for activity_id, match_distance, route_distance, centroid_lat, centroid_lon, _sport, _rtree in query.all():
        other_length = match_distance or route_distance or 0.0
        if length <= 0 or other_length <= 0:
            continue
        ratio = abs(length - other_length) / max(length, other_length)
        if ratio > ratio_limit:
            continue
        if centroid_lat is None or centroid_lon is None:
            continue
        centroid_distance = haversine_m(
            fingerprint.centroid_latitude,
            fingerprint.centroid_longitude,
            centroid_lat,
            centroid_lon,
        )
        if centroid_distance > max(length, other_length) * 0.6 + buffer_m:
            continue
        rows.append((centroid_distance, activity_id))
    rows.sort(key=lambda item: item[0])
    selected_ids = [activity_id for _distance, activity_id in rows[: config.max_candidates]]
    selected_set = set(selected_ids)
    representative_ids = {
        route_id
        for (route_id,) in db.query(RouteGroup.representative_activity_id).all()
        if route_id and route_id != fingerprint.activity_id and route_id not in selected_set
    }
    eligible_ids = {activity_id for _distance, activity_id in rows}
    for route_id in representative_ids:
        if route_id in eligible_ids:
            selected_ids.append(route_id)
    if not selected_ids:
        return []
    loaded = {
        row.activity_id: row
        for row in db.query(ActivityRouteFingerprint).filter(
            ActivityRouteFingerprint.activity_id.in_(selected_ids)
        )
    }
    return [loaded[activity_id] for activity_id in selected_ids if activity_id in loaded]
