"""Manuell vurdering av automatisk økttype. Endrer ikke AthleteFeedback."""

from __future__ import annotations

from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.sql import func

from .base import Base


class SessionTypeReview(Base):
    __tablename__ = "session_type_reviews"
    __table_args__ = (UniqueConstraint("activity_id", name="uq_session_type_review_activity"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    activity_id = Column(String(255), ForeignKey("activities.activity_id"), nullable=False)
    manual_session_type = Column(String(64), nullable=False)
    review_status = Column(String(32), nullable=False)
    reviewed_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    predicted_session_type_at_review = Column(String(64), nullable=True)
    predicted_confidence_at_review = Column(Float, nullable=True)
    classifier_version_at_review = Column(String(64), nullable=True)
    classification_source_at_review = Column(String(32), nullable=True)
