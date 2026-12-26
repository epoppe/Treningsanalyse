"""Lagring for detaljerte Garmin-helsetidsserier og daglige aktivitetsaggregater."""

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    Float,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from .base import Base


class GarminHealthTimeseries(Base):
    """Én kompakt tidsserie per kalenderdato og datatype."""

    __tablename__ = "garmin_health_timeseries"
    __table_args__ = (
        UniqueConstraint("calendar_date", "metric_type", name="uq_garmin_health_timeseries_day_metric"),
    )

    id = Column(Integer, primary_key=True, index=True)
    calendar_date = Column(Date, nullable=False, index=True)
    metric_type = Column(String(64), nullable=False, index=True)
    source = Column(String(64), nullable=False)
    source_endpoint = Column(String(255), nullable=False)
    schema_version = Column(Integer, nullable=False, default=1)
    measurement_unit = Column(String(32), nullable=True)
    timestamp_unit = Column(String(32), nullable=True)
    sample_count = Column(Integer, nullable=False, default=0)
    valid_sample_count = Column(Integer, nullable=False, default=0)
    invalid_sample_count = Column(Integer, nullable=False, default=0)
    first_sample_utc = Column(DateTime, nullable=True)
    last_sample_utc = Column(DateTime, nullable=True)
    nominal_interval_seconds = Column(Float, nullable=True)
    coverage_status = Column(String(32), nullable=False, default="unknown")
    quality_flags = Column(JSON, nullable=True)
    samples = Column(JSON, nullable=True)
    fetched_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=func.now(), onupdate=func.now())


class GarminDailyWellness(Base):
    """Daglige skritt og intensitetsminutter, adskilt fra tidsserier."""

    __tablename__ = "garmin_daily_wellness"

    calendar_date = Column(Date, primary_key=True)
    steps = Column(Integer, nullable=True)
    step_goal = Column(Integer, nullable=True)
    steps_source = Column(String(64), nullable=True)
    intensity_moderate_minutes = Column(Float, nullable=True)
    intensity_vigorous_minutes = Column(Float, nullable=True)
    intensity_weighted_minutes = Column(Float, nullable=True)
    intensity_weekly_goal = Column(Float, nullable=True)
    intensity_source = Column(String(64), nullable=True)
    source_endpoint = Column(String(255), nullable=True)
    coverage_status = Column(String(32), nullable=True)
    quality_flags = Column(JSON, nullable=True)
    fetched_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=func.now(), onupdate=func.now())


class GarminHistoryCheckpoint(Base):
    """Gjenopptakbar fremdrift for eksplisitt historisk etterfylling."""

    __tablename__ = "garmin_history_checkpoints"
    __table_args__ = (
        UniqueConstraint("job_key", "metric_type", name="uq_garmin_history_checkpoint_job_metric"),
    )

    id = Column(Integer, primary_key=True, index=True)
    job_key = Column(String(128), nullable=False, index=True)
    metric_type = Column(String(64), nullable=False)
    last_completed_date = Column(Date, nullable=True)
    last_activity_id = Column(String(255), nullable=True)
    status = Column(String(32), nullable=False, default="queued")
    garmin_calls = Column(Integer, nullable=False, default=0)
    result = Column(JSON, nullable=True)
    job_id = Column(String(40), nullable=True)
    start_date = Column(Date, nullable=True)
    end_date = Column(Date, nullable=True)
    selected_metrics = Column(JSON, nullable=True)
    repair_mode = Column(String(32), nullable=True)
    phase = Column(String(32), nullable=True)
    parameters_hash = Column(String(64), nullable=True)
    updated_at = Column(DateTime, nullable=False, default=func.now(), onupdate=func.now())
