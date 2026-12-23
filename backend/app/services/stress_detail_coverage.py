"""Lett dekningsoversikt for lagrede detaljerte stressmålinger."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy.orm import Session, load_only

from ..database.models.stress import Stress
from .stress_detail_series import classify_detail_coverage, payload_needs_backfill


def _as_payload(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) else None


def build_stress_detail_coverage(db: Session) -> dict[str, Any]:
    rows = (
        db.query(Stress)
        .options(load_only(
            Stress.stress_date,
            Stress.stress_level,
            Stress.stress_time,
            Stress.rest_time,
            Stress.detailed_stress_data,
        ))
        .order_by(Stress.stress_date.asc())
        .all()
    )
    summary_dates: list[date] = []
    detailed_days = 0
    complete_days = 0
    partial_days = 0
    unknown_days = 0
    missing_details = 0
    total_sample_count = 0
    valid_sample_count = 0
    negative_status_count = 0

    for row in rows:
        has_summary = row.stress_level is not None or row.stress_time is not None or row.rest_time is not None
        if has_summary:
            summary_dates.append(row.stress_date)
        payload = _as_payload(row.detailed_stress_data)
        if payload and payload.get("samples"):
            detailed_days += 1
            total_sample_count += int(payload.get("sample_count") or len(payload.get("samples") or []))
            valid_sample_count += int(payload.get("valid_sample_count") or 0)
            negative_status_count += int(payload.get("negative_status_count") or 0)
            status = payload.get("coverage_status") or classify_detail_coverage(payload, row.stress_date)
            if status == "complete":
                complete_days += 1
            elif status == "partial":
                partial_days += 1
            else:
                unknown_days += 1
        elif has_summary:
            missing_details += 1

    days_with_summary = len(summary_dates)
    coverage_pct = round((detailed_days / days_with_summary) * 100, 1) if days_with_summary else 0.0
    valid_share_pct = (
        round((valid_sample_count / total_sample_count) * 100, 1) if total_sample_count else 0.0
    )
    remaining = 0
    today = date.today()
    for row in rows:
        if payload_needs_backfill(row.detailed_stress_data, row.stress_date, today):
            remaining += 1

    return {
        "earliest_stress_date": summary_dates[0].isoformat() if summary_dates else None,
        "latest_stress_date": summary_dates[-1].isoformat() if summary_dates else None,
        "days_with_stress_summary": days_with_summary,
        "days_with_detailed_stress": detailed_days,
        "days_with_complete_details": complete_days,
        "days_missing_detailed_stress": missing_details,
        "days_with_partial_details": partial_days,
        "days_with_unknown_detail_coverage": unknown_days,
        "total_sample_count": total_sample_count,
        "valid_sample_count": valid_sample_count,
        "negative_status_count": negative_status_count,
        "detailed_day_coverage_pct": coverage_pct,
        "valid_sample_share_pct": valid_share_pct,
        "days_needing_detail_backfill": remaining,
        "coverage_definition": (
            "detailed_day_coverage_pct er dager med lagret tidsserie delt på "
            "dager med stressaggregater. Ett målepunkt telles som detaljdag, "
            "men ikke som full dekning."
        ),
    }
