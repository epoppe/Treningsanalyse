"""Persistente rutegrupper, medlemskap og manuelle korrigeringer."""

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from .base import Base


class RouteGroup(Base):
    __tablename__ = "route_groups"

    route_id = Column(String(40), primary_key=True)
    auto_name = Column(String(120), nullable=False)
    user_name = Column(String(120), nullable=True)
    representative_activity_id = Column(String(255), ForeignKey("activities.activity_id"), nullable=True)
    typical_distance_m = Column(Float, nullable=True)
    activity_count = Column(Integer, nullable=False, default=0)
    first_activity_at = Column(DateTime, nullable=True)
    last_activity_at = Column(DateTime, nullable=True)
    mean_similarity = Column(Float, nullable=True)
    algorithm_version = Column(String(30), nullable=True)
    updated_at = Column(DateTime, nullable=True)

    memberships = relationship("RouteMembership", back_populates="route", cascade="all, delete-orphan")


class RouteMembership(Base):
    __tablename__ = "route_memberships"
    __table_args__ = (UniqueConstraint("activity_id", name="uq_route_membership_activity"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    route_id = Column(String(40), ForeignKey("route_groups.route_id"), nullable=False, index=True)
    activity_id = Column(String(255), ForeignKey("activities.activity_id"), nullable=False, index=True)
    direction = Column(String(40), nullable=True)
    similarity = Column(Float, nullable=True)
    secure = Column(Boolean, nullable=False, default=False)
    membership_source = Column(String(20), nullable=False, default="auto")
    excluded = Column(Boolean, nullable=False, default=False)

    route = relationship("RouteGroup", back_populates="memberships")


class RouteMatchOverride(Base):
    __tablename__ = "route_match_overrides"

    id = Column(Integer, primary_key=True, autoincrement=True)
    activity_id = Column(String(255), ForeignKey("activities.activity_id"), nullable=False, index=True)
    route_id = Column(String(40), nullable=True, index=True)
    other_activity_id = Column(String(255), nullable=True)
    action = Column(String(30), nullable=False)
    note = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=True)


class RouteIndexJob(Base):
    __tablename__ = "route_index_jobs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    status = Column(String(20), nullable=False, default="idle")
    total = Column(Integer, nullable=False, default=0)
    processed = Column(Integer, nullable=False, default=0)
    valid_gps = Column(Integer, nullable=False, default=0)
    route_count = Column(Integer, nullable=False, default=0)
    matched_activities = Column(Integer, nullable=False, default=0)
    errors = Column(Integer, nullable=False, default=0)
    cursor_activity_id = Column(String(255), nullable=True)
    message = Column(Text, nullable=True)
    algorithm_version = Column(String(30), nullable=True)
    started_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, nullable=True)
