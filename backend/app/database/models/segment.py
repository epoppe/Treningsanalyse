"""Personlig segmentbibliotek: geometri, passeringer og oppdagelsesjobb."""

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from .base import Base


class Segment(Base):
    __tablename__ = "segments"

    segment_id = Column(String(40), primary_key=True)
    family_id = Column(String(40), nullable=False, index=True)
    name = Column(String(160), nullable=False)
    custom_name = Column(String(160), nullable=True)
    source_type = Column(String(30), nullable=False, default="AUTO_DISCOVERED")
    length_class = Column(String(30), nullable=True)
    topography = Column(String(20), nullable=True)
    grade_class = Column(String(30), nullable=True)
    geometry_type = Column(String(20), nullable=True)
    direction = Column(String(16), nullable=False, default="FORWARD")
    distance_m = Column(Float, nullable=False)
    elevation_gain_m = Column(Float, nullable=True)
    elevation_loss_m = Column(Float, nullable=True)
    average_grade = Column(Float, nullable=True)
    start_lat = Column(Float, nullable=False)
    start_lon = Column(Float, nullable=False)
    end_lat = Column(Float, nullable=False)
    end_lon = Column(Float, nullable=False)
    bbox_min_lat = Column(Float, nullable=True)
    bbox_max_lat = Column(Float, nullable=True)
    bbox_min_lon = Column(Float, nullable=True)
    bbox_max_lon = Column(Float, nullable=True)
    geometry_version = Column(Integer, nullable=False, default=1)
    quality_score = Column(Float, nullable=True)
    is_favorite = Column(Boolean, nullable=False, default=False)
    is_hidden = Column(Boolean, nullable=False, default=False)
    parent_segment_id = Column(String(40), nullable=True, index=True)
    activity_count = Column(Integer, nullable=False, default=0)
    day_count = Column(Integer, nullable=False, default=0)
    effort_count = Column(Integer, nullable=False, default=0)
    approved_effort_count = Column(Integer, nullable=False, default=0)
    best_elapsed_seconds = Column(Float, nullable=True)
    median_elapsed_seconds = Column(Float, nullable=True)
    last_elapsed_seconds = Column(Float, nullable=True)
    last_effort_at = Column(DateTime, nullable=True)
    first_effort_at = Column(DateTime, nullable=True)
    rtree_id = Column(Integer, nullable=True, unique=True)
    algorithm_version = Column(String(30), nullable=True)
    created_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, nullable=True)

    geometry = relationship("SegmentGeometry", back_populates="segment", uselist=False, cascade="all, delete-orphan")
    efforts = relationship("SegmentEffort", back_populates="segment", cascade="all, delete-orphan")


class SegmentGeometry(Base):
    __tablename__ = "segment_geometries"
    __table_args__ = (UniqueConstraint("segment_id", "geometry_version", name="uq_segment_geometry_version"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    segment_id = Column(String(40), ForeignKey("segments.segment_id"), nullable=False, index=True)
    geometry_version = Column(Integer, nullable=False, default=1)
    points = Column(JSON, nullable=False)
    elevation_profile = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=True)

    segment = relationship("Segment", back_populates="geometry")


class SegmentEffort(Base):
    __tablename__ = "segment_efforts"
    __table_args__ = (
        UniqueConstraint(
            "segment_id",
            "geometry_version",
            "activity_id",
            "passage_number",
            name="uq_segment_effort_passage",
        ),
    )

    effort_id = Column(String(40), primary_key=True)
    segment_id = Column(String(40), ForeignKey("segments.segment_id"), nullable=False, index=True)
    geometry_version = Column(Integer, nullable=False, default=1)
    activity_id = Column(String(255), ForeignKey("activities.activity_id"), nullable=False, index=True)
    passage_number = Column(Integer, nullable=False)
    start_timestamp = Column(DateTime, nullable=True)
    end_timestamp = Column(DateTime, nullable=True)
    start_distance_m = Column(Float, nullable=True)
    end_distance_m = Column(Float, nullable=True)
    elapsed_seconds = Column(Float, nullable=True)
    equal_length_seconds = Column(Float, nullable=True)
    equal_length_computed = Column(Boolean, nullable=False, default=False)
    moving_seconds = Column(Float, nullable=True)
    paused_seconds = Column(Float, nullable=True)
    actual_distance_m = Column(Float, nullable=True)
    average_pace = Column(Float, nullable=True)
    average_speed_kmh = Column(Float, nullable=True)
    average_hr = Column(Float, nullable=True)
    median_hr = Column(Float, nullable=True)
    maximum_hr = Column(Float, nullable=True)
    start_hr = Column(Float, nullable=True)
    end_hr = Column(Float, nullable=True)
    hr_change = Column(Float, nullable=True)
    hr_coverage = Column(Float, nullable=True)
    average_cadence = Column(Float, nullable=True)
    average_power = Column(Float, nullable=True)
    power_per_kg = Column(Float, nullable=True)
    temperature = Column(Float, nullable=True)
    elevation_gain_m = Column(Float, nullable=True)
    elevation_loss_m = Column(Float, nullable=True)
    net_elevation_m = Column(Float, nullable=True)
    average_grade = Column(Float, nullable=True)
    distance_before_m = Column(Float, nullable=True)
    time_before_s = Column(Float, nullable=True)
    activity_fraction_before = Column(Float, nullable=True)
    activity_type = Column(String(50), nullable=True)
    match_score = Column(Float, nullable=True)
    gps_coverage = Column(Float, nullable=True)
    sequence_score = Column(Float, nullable=True)
    timing_quality = Column(String(20), nullable=True)
    timing_precision_s = Column(Float, nullable=True)
    quality = Column(String(20), nullable=True)
    quality_flags = Column(JSON, nullable=True)
    approved = Column(Boolean, nullable=False, default=False)
    rankable = Column(Boolean, nullable=False, default=False)
    rejected = Column(Boolean, nullable=False, default=False)
    source_data_hash = Column(String(64), nullable=True)
    algorithm_version = Column(String(30), nullable=True)
    created_at = Column(DateTime, nullable=True)

    segment = relationship("Segment", back_populates="efforts")


class SegmentRelation(Base):
    __tablename__ = "segment_relations"
    __table_args__ = (
        UniqueConstraint("parent_segment_id", "child_segment_id", "relation_type", name="uq_segment_relation"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    parent_segment_id = Column(String(40), ForeignKey("segments.segment_id"), nullable=False, index=True)
    child_segment_id = Column(String(40), ForeignKey("segments.segment_id"), nullable=False, index=True)
    relation_type = Column(String(30), nullable=False)


class SegmentOverride(Base):
    __tablename__ = "segment_overrides"

    id = Column(Integer, primary_key=True, autoincrement=True)
    segment_id = Column(String(40), nullable=True, index=True)
    effort_id = Column(String(40), nullable=True, index=True)
    activity_id = Column(String(255), nullable=True, index=True)
    action = Column(String(30), nullable=False)
    note = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=True)


class SegmentTrackCell(Base):
    __tablename__ = "segment_track_cells"

    id = Column(Integer, primary_key=True, autoincrement=True)
    activity_id = Column(String(255), nullable=False, index=True)
    seq = Column(Integer, nullable=False)
    cell_x = Column(Integer, nullable=False)
    cell_y = Column(Integer, nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    altitude = Column(Float, nullable=True)
    distance_m = Column(Float, nullable=True)


class SegmentActivityState(Base):
    __tablename__ = "segment_activity_state"

    activity_id = Column(String(255), primary_key=True)
    source_data_hash = Column(String(64), nullable=True)
    algorithm_version = Column(String(30), nullable=True)
    status = Column(String(20), nullable=False, default="pending")
    updated_at = Column(DateTime, nullable=True)


class SegmentDiscoveryJob(Base):
    __tablename__ = "segment_discovery_jobs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    status = Column(String(20), nullable=False, default="idle")
    phase = Column(String(30), nullable=True)
    total = Column(Integer, nullable=False, default=0)
    processed = Column(Integer, nullable=False, default=0)
    valid_gps = Column(Integer, nullable=False, default=0)
    candidate_count = Column(Integer, nullable=False, default=0)
    segment_count = Column(Integer, nullable=False, default=0)
    effort_count = Column(Integer, nullable=False, default=0)
    duplicate_count = Column(Integer, nullable=False, default=0)
    rejected_count = Column(Integer, nullable=False, default=0)
    errors = Column(Integer, nullable=False, default=0)
    cursor_activity_id = Column(String(255), nullable=True)
    message = Column(Text, nullable=True)
    algorithm_version = Column(String(30), nullable=True)
    metrics = Column(JSON, nullable=True)
    started_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, nullable=True)
