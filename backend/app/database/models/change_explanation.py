"""Registrerte datahendelser og forklarbare resultatendringer."""

from sqlalchemy import Boolean, Column, Date, DateTime, Float, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.sql import func

from .base import Base


class DataChangeCause(Base):
    __tablename__ = "data_change_causes"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_data_change_cause_key"),)

    cause_id = Column(String(40), primary_key=True)
    idempotency_key = Column(String(180), nullable=False)
    category = Column(String(40), nullable=False, index=True)
    occurred_at = Column(DateTime, nullable=True)
    recorded_at = Column(DateTime, nullable=False, server_default=func.now(), index=True)
    source_kind = Column(String(40), nullable=False)
    source_ref = Column(String(120), nullable=True)
    affected_start = Column(Date, nullable=True)
    affected_end = Column(Date, nullable=True)
    subject_type = Column(String(40), nullable=True)
    subject_count = Column(Integer, nullable=True)
    detail = Column(JSON, nullable=True)


class ResultChangeEvent(Base):
    __tablename__ = "result_change_events"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_result_change_event_key"),)

    event_id = Column(String(40), primary_key=True)
    idempotency_key = Column(String(220), nullable=False)
    result_type = Column(String(40), nullable=False, index=True)
    result_id = Column(String(240), nullable=False, index=True)
    period = Column(String(40), nullable=True)
    analysis_start = Column(Date, nullable=True)
    analysis_end = Column(Date, nullable=True)
    as_of = Column(Date, nullable=True)
    previous_version = Column(String(160), nullable=True)
    new_version = Column(String(160), nullable=True)
    previous_value = Column(Float, nullable=True)
    new_value = Column(Float, nullable=True)
    previous_text = Column(String(120), nullable=True)
    new_text = Column(String(120), nullable=True)
    unit = Column(String(40), nullable=True)
    calculated_at = Column(DateTime, nullable=False)
    previous_algorithm = Column(String(40), nullable=True)
    new_algorithm = Column(String(40), nullable=True)
    previous_model = Column(String(40), nullable=True)
    new_model = Column(String(40), nullable=True)
    cause_category = Column(String(40), nullable=False)
    cause_status = Column(String(20), nullable=False)
    causes = Column(JSON, nullable=True)
    explanation = Column(Text, nullable=False)
    comparable = Column(Boolean, nullable=False, default=True)
    notify = Column(Boolean, nullable=False, default=False)
    generation = Column(Integer, nullable=True)
    achieved_at = Column(Date, nullable=True)
    detected_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now(), index=True)
