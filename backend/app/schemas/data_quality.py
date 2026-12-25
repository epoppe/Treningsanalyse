"""Skjema for datakvalitets-API."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class QualityMetric(BaseModel):
    metric_id: str
    dataset: str
    source: str
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    eligible_count: int
    available_count: int
    valid_count: int
    invalid_count: int
    missing_count: int
    unknown_count: int
    not_applicable_count: int
    coverage_pct: Optional[float] = None
    validity_pct: Optional[float] = None
    quality_status: str
    reason_codes: list[str] = Field(default_factory=list)
    recommended_action: Optional[str] = None
    last_updated: str
    algorithm_version: str


class DataQualityOverview(BaseModel):
    generated_locally: bool
    garmin_calls: int
    read_only: bool
    activity_count: int
    running_count: int
    activity_days: int
    metrics: list[dict[str, Any]]
    readiness_counts: dict[str, int]
    deviation_count: int
