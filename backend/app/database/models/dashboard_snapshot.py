"""Varige, versjonerte dashboard- og coachingsnapshots."""

from sqlalchemy import Column, Date, DateTime, Integer, JSON, String, UniqueConstraint
from sqlalchemy.sql import func

from .base import Base


class DashboardSnapshot(Base):
    __tablename__ = "dashboard_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "as_of_date",
            "calculation_mode",
            "data_version",
            name="uq_dashboard_snapshot_version",
        ),
    )

    snapshot_id = Column(String(40), primary_key=True)
    profile_id = Column(String(40), nullable=False, default="local")
    as_of_date = Column(Date, nullable=False, index=True)
    calculated_at = Column(DateTime, nullable=False, server_default=func.now())
    data_version = Column(String(160), nullable=False, index=True)
    activity_version = Column(String(80), nullable=True)
    health_version = Column(String(80), nullable=True)
    goal_version = Column(String(80), nullable=True)
    plan_version = Column(String(80), nullable=True)
    model_version = Column(String(40), nullable=True)
    algorithm_version = Column(String(40), nullable=True)
    calculation_mode = Column(String(20), nullable=False, default="preview")
    quality_status = Column(String(30), nullable=True)
    payload = Column(JSON, nullable=True)
    status = Column(String(20), nullable=False, default="MISSING", index=True)
    error_type = Column(String(80), nullable=True)
    job_id = Column(String(40), nullable=True)
    generation = Column(Integer, nullable=False, default=1)
