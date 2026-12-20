"""Lagret tilstand og segmenter for stabile løpssegmenter."""

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import foreign, relationship

from .base import Base


class SteadyRunningSegmentState(Base):
    """Siste beregning og siste forsøk for én aktivitet."""

    __tablename__ = "steady_running_segment_state"

    activity_id = Column(
        String(255),
        ForeignKey("activities.activity_id", ondelete="CASCADE"),
        primary_key=True,
    )
    algorithm_version = Column(String(64), nullable=True)
    source_hash = Column(String(64), nullable=True)
    parameter_hash = Column(String(64), nullable=True)
    calculated_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(32), nullable=False)
    segment_count = Column(Integer, nullable=False, default=0)
    grade_unknown_count = Column(Integer, nullable=False, default=0)
    approved_duration_seconds = Column(Float, nullable=False, default=0.0)
    approved_distance_m = Column(Float, nullable=False, default=0.0)
    diagnostics_json = Column(JSON, nullable=True)
    last_attempt_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    last_attempt_status = Column(String(32), nullable=True)

    activity = relationship("Activity", back_populates="steady_running_segment_state")
    segments = relationship(
        "SteadyRunningSegmentRecord",
        primaryjoin="SteadyRunningSegmentState.activity_id==foreign(SteadyRunningSegmentRecord.activity_id)",
        viewonly=True,
    )


class SteadyRunningSegmentRecord(Base):
    """Ett lagret stabilt løpssegment. Hastighet lagres i m/s."""

    __tablename__ = "steady_running_segments"
    __table_args__ = (
        UniqueConstraint("activity_id", "segment_index", name="uq_steady_running_segment_activity_index"),
        Index("ix_steady_running_segments_activity_id", "activity_id"),
        Index("ix_steady_running_segments_mean_speed_mps", "mean_speed_mps"),
        Index(
            "ix_steady_running_segments_speed_grade",
            "mean_speed_mps",
            "grade_unknown",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    activity_id = Column(
        String(255),
        ForeignKey("activities.activity_id", ondelete="CASCADE"),
        nullable=False,
    )
    segment_index = Column(Integer, nullable=False)
    start_timestamp = Column(String(64), nullable=False)
    end_timestamp = Column(String(64), nullable=False)
    start_offset_seconds = Column(Float, nullable=False)
    end_offset_seconds = Column(Float, nullable=False)
    duration_seconds = Column(Float, nullable=False)
    distance_m = Column(Float, nullable=True)
    mean_speed_mps = Column(Float, nullable=True)
    speed_cv_pct = Column(Float, nullable=True)
    mean_heart_rate = Column(Float, nullable=True)
    median_heart_rate = Column(Float, nullable=True)
    heart_rate_mad = Column(Float, nullable=True)
    heart_rate_drift_bpm = Column(Float, nullable=True)
    mean_grade_pct = Column(Float, nullable=True)
    median_grade_pct = Column(Float, nullable=True)
    grade_variability = Column(Float, nullable=True)
    elevation_gain_m = Column(Float, nullable=True)
    elevation_loss_m = Column(Float, nullable=True)
    mean_cadence = Column(Float, nullable=True)
    mean_temperature = Column(Float, nullable=True)
    heart_rate_coverage_pct = Column(Float, nullable=True)
    speed_coverage_pct = Column(Float, nullable=True)
    grade_unknown = Column(Boolean, nullable=False, default=False)
    quality_flags = Column(JSON, nullable=True)
    algorithm_version = Column(String(64), nullable=False)
