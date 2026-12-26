"""Etterkontroll av reparasjon uten Garmin-kall."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from .repair_planner import scan


def validate(db: Session, params: dict[str, Any], before: dict[str, Any] | None = None) -> dict[str, Any]:
    after = scan(db, params)
    return {
        "garmin_calls": 0,
        "before": before,
        "after": after,
        "coverage_before": None if before is None else before.get("coverage_pct"),
        "coverage_after": after.get("coverage_pct"),
        "missing_after": after.get("missing_values"),
    }
