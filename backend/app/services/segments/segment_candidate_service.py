"""Geografisk kandidatsøk for segmenter."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from ...database.models.segment import Segment
from ..routes.geo import meters_to_deg


def ensure_segment_rtree(db: Session) -> bool:
    bind = db.get_bind()
    if bind.dialect.name != "sqlite":
        return False
    try:
        db.execute(
            text(
                "CREATE VIRTUAL TABLE IF NOT EXISTS segment_rtree USING rtree("
                "id, min_lat, max_lat, min_lon, max_lon)"
            )
        )
        return True
    except Exception:
        db.rollback()
        return False


def upsert_segment_rtree(db: Session, segment: Segment) -> None:
    if segment.rtree_id is None or segment.bbox_min_lat is None:
        return
    if not ensure_segment_rtree(db):
        return
    db.execute(text("DELETE FROM segment_rtree WHERE id = :id"), {"id": segment.rtree_id})
    db.execute(
        text(
            "INSERT INTO segment_rtree(id, min_lat, max_lat, min_lon, max_lon) "
            "VALUES (:id, :min_lat, :max_lat, :min_lon, :max_lon)"
        ),
        {
            "id": segment.rtree_id,
            "min_lat": segment.bbox_min_lat,
            "max_lat": segment.bbox_max_lat,
            "min_lon": segment.bbox_min_lon,
            "max_lon": segment.bbox_max_lon,
        },
    )


def delete_segment_rtree(db: Session, rtree_id: int | None) -> None:
    if rtree_id is None or not ensure_segment_rtree(db):
        return
    db.execute(text("DELETE FROM segment_rtree WHERE id = :id"), {"id": rtree_id})


def candidate_segment_ids(db: Session, bbox: tuple[float, float, float, float], buffer_m: float = 80.0) -> list[str]:
    min_lat, max_lat, min_lon, max_lon = bbox
    d_lat, d_lon = meters_to_deg((min_lat + max_lat) / 2.0, buffer_m)
    min_lat -= d_lat
    max_lat += d_lat
    min_lon -= d_lon
    max_lon += d_lon
    if ensure_segment_rtree(db):
        rows = db.execute(
            text(
                "SELECT id FROM segment_rtree "
                "WHERE max_lat >= :min_lat AND min_lat <= :max_lat "
                "AND max_lon >= :min_lon AND min_lon <= :max_lon"
            ),
            {"min_lat": min_lat, "max_lat": max_lat, "min_lon": min_lon, "max_lon": max_lon},
        ).fetchall()
        ids = [int(row[0]) for row in rows]
        if not ids:
            return []
        segments = db.query(Segment.segment_id).filter(Segment.rtree_id.in_(ids), Segment.is_hidden.is_(False)).all()
        return [row[0] for row in segments]
    segments = (
        db.query(Segment)
        .filter(
            Segment.is_hidden.is_(False),
            Segment.bbox_max_lat >= min_lat,
            Segment.bbox_min_lat <= max_lat,
            Segment.bbox_max_lon >= min_lon,
            Segment.bbox_min_lon <= max_lon,
        )
        .all()
    )
    return [segment.segment_id for segment in segments]
