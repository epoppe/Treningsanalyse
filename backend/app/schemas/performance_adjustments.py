"""Kontrakt for temperatur- og terrengjustering. Observerte felt endres ikke."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class AdjustmentResponse(BaseModel):
    observed_value: Optional[float] = None
    adjusted_value: Optional[float] = None
    adjustment_amount: Optional[float] = None
    adjustment_type: str = "none"
    reference_temperature_c: float = 10.0
    reference_grade_pct: float = 0.0
    model_version: Optional[str] = None
    model_status: str = "INSUFFICIENT_DATA"
    confidence: str = "INSUFFICIENT"
    coverage: float = 0.0
    valid_domain: Optional[dict[str, Any]] = None
    warnings: list[str] = Field(default_factory=list)
    exclusion_reasons: list[str] = Field(default_factory=list)
