"""Varige analyseresultater som overlever backend-omstart."""

from sqlalchemy import Column, Date, DateTime, Integer, JSON, String, UniqueConstraint
from sqlalchemy.sql import func

from .base import Base


class AnalysisResultSnapshot(Base):
    __tablename__ = "analysis_result_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "kind",
            "cache_key",
            "data_version",
            name="uq_analysis_result_snapshot_version",
        ),
    )

    snapshot_id = Column(String(40), primary_key=True)
    kind = Column(String(40), nullable=False, index=True)
    cache_key = Column(String(240), nullable=False, index=True)
    period = Column(String(20), nullable=True)
    start_date = Column(Date, nullable=True)
    end_date = Column(Date, nullable=True)
    params = Column(JSON, nullable=True)
    calculated_at = Column(DateTime, nullable=False, server_default=func.now())
    data_version = Column(String(160), nullable=False, index=True)
    algorithm_version = Column(String(40), nullable=True)
    model_version = Column(String(40), nullable=True)
    payload = Column(JSON, nullable=True)
    status = Column(String(20), nullable=False, default="MISSING", index=True)
    error_type = Column(String(80), nullable=True)
    job_id = Column(String(40), nullable=True)
    generation = Column(Integer, nullable=False, default=1)
