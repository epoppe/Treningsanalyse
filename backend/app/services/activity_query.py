"""Aktivitetsspørringer for analyse og plan skal ikke laste detailed_metrics."""

from __future__ import annotations

from sqlalchemy.orm import Query, Session, defer, joinedload

from ..database.models.activity import Activity


def activity_summary_query(db: Session) -> Query:
    """Last aktivitetsrader uten det store detailed_metrics-feltet."""
    return db.query(Activity).options(
        joinedload(Activity.activity_type),
        defer(Activity.detailed_metrics),
    )
