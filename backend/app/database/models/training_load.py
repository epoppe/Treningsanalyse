"""Versjonert tilstand etter hver dag, med full presisjon for neste oppdatering."""

from sqlalchemy import Column, Date, DateTime, Float, String

from .base import Base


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
