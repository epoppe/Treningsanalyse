"""Lokal dekningsrapport for Garmin-helsedata og aktivitetsfelter."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database.models.garmin_health import GarminDailyWellness, GarminHealthTimeseries
from ..database.models.sleep import HRV, Sleep
from ..database.models.stress import Stress
from ..database.models.sync_state import SyncState
from .stress_detail_series import payload_needs_backfill
from .training_effect_backfill import build_training_effect_coverage

DAILY_METRICS = (
    ("stress_detail", "Stress gjennom døgnet", "stress"),
    ("heart_rate_day", "Døgnpuls", "heart_rate_day"),
    ("hrv_night", "Nattlig HRV", "hrv"),
    ("steps_interval", "Skritt", "steps"),
    ("sleep_timeline", "Søvnforløp", "sleep"),
    ("intensity_minutes", "Intensitetsminutter", "intensity_minutes"),
    ("respiration_day", "Respirasjon", "respiration_day"),
    ("spo2_day", "SpO2", "spo2_day"),
)


def _date_span(values: list[date]) -> tuple[Optional[date], Optional[date]]:
    if not values:
        return None, None
    ordered = sorted(values)
    return ordered[0], ordered[-1]


def _sync_stamp(db: Session, key: str) -> Optional[str]:
    row = db.query(SyncState).filter_by(key=key).first()
    if row and row.last_synced_at:
        return row.last_synced_at.isoformat()
    return None


def _series_dates(db: Session, metric_type: str) -> list[tuple[date, str, int, int]]:
    rows = (
        db.query(
            GarminHealthTimeseries.calendar_date,
            GarminHealthTimeseries.coverage_status,
            GarminHealthTimeseries.valid_sample_count,
            GarminHealthTimeseries.invalid_sample_count,
        )
        .filter(GarminHealthTimeseries.metric_type == metric_type)
        .all()
    )
    return [(row[0], row[1], int(row[2] or 0), int(row[3] or 0)) for row in rows]


def _daily_metric_report(
    *,
    key: str,
    label: str,
    dates_complete: list[date],
    dates_partial: list[date],
    valid_samples: int,
    invalid_samples: int,
    last_sync: Optional[str],
    source_status: str,
    examined_span: Optional[tuple[Optional[date], Optional[date]]] = None,
) -> dict[str, Any]:
    all_dates = dates_complete + dates_partial
    first, last = _date_span(all_dates)
    span_first, span_last = examined_span if examined_span and examined_span[0] else (first, last)
    if first is None:
        first, last = span_first, span_last
    days_in_span = 0
    if span_first and span_last:
        days_in_span = (span_last - span_first).days + 1
    missing = max(0, days_in_span - len(set(all_dates))) if days_in_span else 0
    coverage_pct = round((len(dates_complete) / days_in_span) * 100, 1) if days_in_span else 0.0
    return {
        "key": key,
        "label": label,
        "first_date": first.isoformat() if first else None,
        "last_date": last.isoformat() if last else None,
        "days_with_data": len(dates_complete),
        "days_partial": len(dates_partial),
        "days_without_data": missing,
        "days_not_examined": None,
        "valid_sample_count": valid_samples,
        "invalid_sample_count": invalid_samples,
        "day_coverage_pct": coverage_pct,
        "last_successful_sync": last_sync,
        "source_status": source_status,
        "missing_count": missing + len(dates_partial),
    }


def build_garmin_coverage_report(db: Session) -> dict[str, Any]:
    stress_rows = db.query(Stress.stress_date, Stress.detailed_stress_data).all()
    stress_complete = []
    stress_partial = []
    stress_valid = 0
    stress_invalid = 0
    stress_dates = []
    for stress_date, payload in stress_rows:
        stress_dates.append(stress_date)
        if payload_needs_backfill(payload, stress_date, date.today()):
            if payload:
                stress_partial.append(stress_date)
        else:
            stress_complete.append(stress_date)
            if isinstance(payload, dict):
                stress_valid += int(payload.get("valid_sample_count") or 0)
                stress_invalid += int(payload.get("negative_status_count") or 0)

    daily = []
    daily.append(
        _daily_metric_report(
            key="stress_detail",
            label="Stress gjennom døgnet",
            dates_complete=stress_complete,
            dates_partial=stress_partial,
            valid_samples=stress_valid,
            invalid_samples=stress_invalid,
            last_sync=_sync_stamp(db, "stress") or _sync_stamp(db, "stress_details_backfill"),
            source_status="DATA_AVAILABLE" if stress_complete else ("PARTIAL_DATA" if stress_dates else "NOT_VERIFIED"),
            examined_span=_date_span(stress_dates),
        )
    )

    for metric_type, label, sync_key in DAILY_METRICS[1:]:
        if metric_type == "steps_interval":
            wellness = db.query(GarminDailyWellness).all()
            complete = [row.calendar_date for row in wellness if row.steps is not None]
            partial = [row.calendar_date for row in wellness if row.steps is None and row.step_goal is not None]
            daily.append(
                _daily_metric_report(
                    key=metric_type,
                    label=label,
                    dates_complete=complete,
                    dates_partial=partial,
                    valid_samples=sum(int(row.steps or 0) >= 0 and row.steps is not None for row in wellness),
                    invalid_samples=0,
                    last_sync=_sync_stamp(db, sync_key),
                    source_status="DATA_AVAILABLE" if complete else "NOT_VERIFIED",
                )
            )
            continue
        if metric_type == "intensity_minutes":
            wellness = db.query(GarminDailyWellness).all()
            complete = [
                row.calendar_date
                for row in wellness
                if row.intensity_moderate_minutes is not None or row.intensity_vigorous_minutes is not None
            ]
            daily.append(
                _daily_metric_report(
                    key=metric_type,
                    label=label,
                    dates_complete=complete,
                    dates_partial=[],
                    valid_samples=len(complete),
                    invalid_samples=0,
                    last_sync=_sync_stamp(db, sync_key),
                    source_status="DATA_AVAILABLE" if complete else "NOT_VERIFIED",
                )
            )
            continue
        if metric_type == "sleep_timeline":
            sleep_dates = [row[0] for row in db.query(Sleep.sleep_date).all()]
            series = _series_dates(db, "sleep_timeline")
            complete = [item[0] for item in series if item[1] == "complete"]
            partial = [item[0] for item in series if item[1] != "complete"]
            daily.append(
                _daily_metric_report(
                    key=metric_type,
                    label=label,
                    dates_complete=complete,
                    dates_partial=partial,
                    valid_samples=sum(item[2] for item in series),
                    invalid_samples=sum(item[3] for item in series),
                    last_sync=_sync_stamp(db, "sleep"),
                    source_status="DATA_AVAILABLE" if complete else ("PARTIAL_DATA" if sleep_dates else "NOT_VERIFIED"),
                    examined_span=_date_span(sleep_dates),
                )
            )
            continue
        if metric_type == "hrv_night":
            hrv_dates = [row[0] for row in db.query(HRV.measurement_date).all()]
            series = _series_dates(db, "hrv_night")
            complete = [item[0] for item in series if item[2] > 0]
            daily.append(
                _daily_metric_report(
                    key=metric_type,
                    label=label,
                    dates_complete=complete,
                    dates_partial=[],
                    valid_samples=sum(item[2] for item in series),
                    invalid_samples=sum(item[3] for item in series),
                    last_sync=_sync_stamp(db, "hrv"),
                    source_status="DATA_AVAILABLE" if complete else ("PARTIAL_DATA" if hrv_dates else "NOT_VERIFIED"),
                    examined_span=_date_span(hrv_dates),
                )
            )
            continue
        series = _series_dates(db, metric_type)
        complete = [item[0] for item in series if item[2] > 0 and item[1] == "complete"]
        partial = [item[0] for item in series if item[2] > 0 and item[1] != "complete"]
        daily.append(
            _daily_metric_report(
                key=metric_type,
                label=label,
                dates_complete=complete,
                dates_partial=partial,
                valid_samples=sum(item[2] for item in series),
                invalid_samples=sum(item[3] for item in series),
                last_sync=_sync_stamp(db, sync_key),
                source_status="DATA_AVAILABLE" if complete else "NOT_VERIFIED",
            )
        )

    te = build_training_effect_coverage(db)
    total = te["total_activity_count"] or 0

    def activity_row(key: str, label: str, present: int, zeros: int, missing: int) -> dict[str, Any]:
        return {
            "key": key,
            "label": label,
            "total_activity_count": total,
            "present_count": present,
            "zero_count": zeros,
            "missing_count": missing,
            "unsupported_count": None,
            "not_examined_count": missing,
            "coverage_pct": round((present / total) * 100, 1) if total else 0.0,
            "source_status": "DATA_AVAILABLE" if present else "NOT_VERIFIED",
        }

    activity_rows = [
        activity_row(
            "aerobic_te",
            "Aerob Training Effect",
            te["aerobic_te_present_count"],
            te["aerobic_te_zero_count"],
            te["missing_aerobic_te_count"],
        ),
        activity_row(
            "anaerobic_te",
            "Anaerob Training Effect",
            te["anaerobic_te_present_count"],
            te["anaerobic_te_zero_count"],
            te["missing_anaerobic_te_count"],
        ),
        activity_row(
            "garmin_training_load",
            "Garmin Training Load",
            te["garmin_training_load_count"],
            0,
            max(0, total - te["garmin_training_load_count"]),
        ),
        activity_row(
            "explicit_epoc",
            "Eksplisitt EPOC",
            te["explicit_epoc_count"],
            0,
            max(0, total - te["explicit_epoc_count"]),
        ),
        activity_row(
            "legacy_epoc",
            "Legacy EPOC med ukjent kilde",
            te["legacy_epoc_count"],
            0,
            max(0, total - te["legacy_epoc_count"]),
        ),
    ]
    return {
        "generated_locally": True,
        "garmin_calls": 0,
        "daily": daily,
        "activity": activity_rows,
        "training_effect": te,
        "storage_estimate_note": "Syntetiske lagringsestimater, ikke målte databaseverdier.",
        "storage_estimates": {
            "heart_rate_day": {"1y": "8-15 MB", "5y": "40-75 MB", "10y": "80-150 MB"},
            "stress_detail": {"1y": "6-12 MB", "5y": "30-60 MB", "10y": "60-120 MB"},
            "sleep_timeline": {"1y": "2-4 MB", "5y": "10-20 MB", "10y": "20-40 MB"},
            "hrv_night": {"1y": "1-3 MB", "5y": "5-15 MB", "10y": "10-30 MB"},
            "respiration_day": {"1y": "4-8 MB", "5y": "20-40 MB", "10y": "40-80 MB"},
            "spo2_day": {"1y": "1-3 MB", "5y": "5-15 MB", "10y": "10-30 MB"},
        },
    }
