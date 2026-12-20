"""Versjonert tilstand etter hver dag, med full presisjon for neste oppdatering."""

from sqlalchemy import Column, Date, DateTime, Float, Integer, JSON, String

from .base import Base


class ActivityLoadEstimate(Base):
    """Historisk revisjon. Endrede innganger gir ny rad, aldri UPDATE."""

    __tablename__ = "activity_load_estimates"

    id = Column(Integer, primary_key=True)
    activity_id = Column(String(255), nullable=False, index=True)
    value = Column(Float)
    metric_type = Column(String(32), nullable=False)
    source = Column(String(64), nullable=False)
    calculation_method = Column(String(64), nullable=False)
    algorithm_version = Column(String(64), nullable=False)
    input_fingerprint = Column(String(64))
    inputs = Column(JSON)
    quality_status = Column(String(32), nullable=False)
    confidence = Column(Float, nullable=False)
    calculated_at = Column(DateTime(timezone=True))
    unit = Column(String(32), nullable=False)


class DailyTrainingLoad(Base):
    __tablename__ = "daily_training_load"

    day = Column(Date, primary_key=True)
    tss = Column(Float)
    coverage_status = Column(String(32), nullable=False)
    ctl_state = Column(Float, nullable=False)
    atl_state = Column(Float, nullable=False)
    algorithm_version = Column(String(64), nullable=False)
    source_hash = Column(String(64), nullable=False)
    calculated_at = Column(DateTime(timezone=True), nullable=False)
