"""Persistent reparasjonsjobber, kontrollpunkter og forsøksregister."""

from sqlalchemy import Column, Date, DateTime, Integer, JSON, String, UniqueConstraint
from sqlalchemy.sql import func

from .base import Base


class DataRepairJob(Base):
    __tablename__ = "data_repair_jobs"

    job_id = Column(String(40), primary_key=True)
    status = Column(String(32), nullable=False, default="queued", index=True)
    outcome = Column(String(32), nullable=True)
    mode = Column(String(32), nullable=False, default="automatic")
    params = Column(JSON, nullable=True)
    progress = Column(JSON, nullable=True)
    result = Column(JSON, nullable=True)
    error = Column(String(255), nullable=True)
    created_at = Column(DateTime, nullable=False, default=func.now())
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=func.now(), onupdate=func.now())


class DataRepairCheckpoint(Base):
    __tablename__ = "data_repair_checkpoints"
    __table_args__ = (
        UniqueConstraint("job_id", "phase", name="uq_data_repair_checkpoint_job_phase"),
    )

    id = Column(Integer, primary_key=True)
    job_id = Column(String(40), nullable=False, index=True)
    phase = Column(String(64), nullable=False)
    last_completed_date = Column(Date, nullable=True)
    last_activity_id = Column(String(255), nullable=True)
    status = Column(String(32), nullable=False, default="running")
    payload = Column(JSON, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=func.now(), onupdate=func.now())


class DataRepairAttempt(Base):
    __tablename__ = "data_repair_attempts"
    __table_args__ = (
        UniqueConstraint("metric_id", "target_key", "source", name="uq_data_repair_attempt_metric_target"),
    )

    id = Column(Integer, primary_key=True)
    metric_id = Column(String(64), nullable=False, index=True)
    target_key = Column(String(255), nullable=False, index=True)
    last_attempt_at = Column(DateTime, nullable=True)
    attempt_count = Column(Integer, nullable=False, default=0)
    last_outcome = Column(String(64), nullable=True)
    next_retry_at = Column(DateTime, nullable=True)
    source = Column(String(32), nullable=False, default="garmin")
    reason_code = Column(String(64), nullable=True)
    updated_at = Column(DateTime, nullable=False, default=func.now(), onupdate=func.now())
