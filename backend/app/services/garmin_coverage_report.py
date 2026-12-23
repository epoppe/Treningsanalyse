"""Lokal dekningsrapport for Garmin-helsedata og aktivitetsfelter."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Optional

from sqlalchemy import case, func, text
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

SYNC_KEYS = (
    "stress",
    "stress_details_backfill",
    "heart_rate_day",
    "hrv",
    "steps",
    "sleep",
    "intensity_minutes",
    "respiration_day",
    "spo2_day",
)

SERIES_METRICS = (
    "heart_rate_day",
    "hrv_night",
    "sleep_timeline",
    "respiration_day",
    "spo2_day",
)


def _as_date(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _date_span(values: list[date]) -> tuple[Optional[date], Optional[date]]:
    if not values:
        return None, None
    ordered = sorted(values)
    return ordered[0], ordered[-1]


def _sync_stamps(db: Session) -> dict[str, Optional[str]]:
    rows = (
        db.query(SyncState.key, SyncState.last_synced_at)
        .filter(SyncState.key.in_(SYNC_KEYS))
        .all()
    )
    stamps: dict[str, Optional[str]] = {key: None for key in SYNC_KEYS}
    for key, last_synced_at in rows:
        stamps[key] = last_synced_at.isoformat() if last_synced_at else None
    return stamps


def _sync_stamp(stamps: dict[str, Optional[str]], key: str) -> Optional[str]:
    return stamps.get(key)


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


def _stress_coverage_from_payloads(db: Session) -> tuple[list[date], list[date], list[date], int, int]:
    stress_rows = db.query(Stress.stress_date, Stress.detailed_stress_data).all()
    stress_complete: list[date] = []
    stress_partial: list[date] = []
    stress_dates: list[date] = []
    stress_valid = 0
    stress_invalid = 0
    today = date.today()
    for stress_date, payload in stress_rows:
        day = _as_date(stress_date)
        if day is None:
            continue
        stress_dates.append(day)
        if payload_needs_backfill(payload, day, today):
            if payload:
                stress_partial.append(day)
        else:
            stress_complete.append(day)
            if isinstance(payload, dict):
                stress_valid += int(payload.get("valid_sample_count") or 0)
                stress_invalid += int(payload.get("negative_status_count") or 0)
    return stress_dates, stress_complete, stress_partial, stress_valid, stress_invalid


def _stress_coverage(db: Session) -> tuple[list[date], list[date], list[date], int, int]:
    """Bruk lagret metadata når tidsserien ikke trengs for klassifisering."""
    bind = db.get_bind()
    if bind is None or bind.dialect.name != "sqlite":
        return _stress_coverage_from_payloads(db)

    rows = db.execute(
        text(
            """
            SELECT
                stress_date,
                json_extract(detailed_stress_data, '$.coverage_status') AS coverage_status,
                json_extract(detailed_stress_data, '$.valid_sample_count') AS valid_sample_count,
                json_extract(detailed_stress_data, '$.negative_status_count') AS negative_status_count,
                CASE
                    WHEN detailed_stress_data IS NULL THEN 0
                    WHEN json_type(detailed_stress_data) IS NULL THEN 0
                    WHEN json_type(detailed_stress_data, '$.samples') = 'array'
                         AND json_array_length(detailed_stress_data, '$.samples') > 0 THEN 1
                    ELSE 0
                END AS has_samples,
                CASE WHEN detailed_stress_data IS NULL THEN 0 ELSE 1 END AS has_payload
            FROM stress
            """
        )
    ).all()

    today = date.today()
    fallback_dates: list[date] = []
    classified: dict[date, tuple[str, int, int, bool]] = {}
    stress_dates: list[date] = []

    for stress_date, coverage_status, valid_count, invalid_count, has_samples, has_payload in rows:
        day = _as_date(stress_date)
        if day is None:
            continue
        stress_dates.append(day)
        if has_payload and (not has_samples or coverage_status is None):
            fallback_dates.append(day)
            continue
        classified[day] = (
            str(coverage_status) if coverage_status is not None else "",
            int(valid_count or 0),
            int(invalid_count or 0),
            bool(has_payload),
        )

    if fallback_dates:
        payload_rows = (
            db.query(Stress.stress_date, Stress.detailed_stress_data)
            .filter(Stress.stress_date.in_(fallback_dates))
            .all()
        )
        for stress_date, payload in payload_rows:
            day = _as_date(stress_date)
            if day is None:
                continue
            needs = payload_needs_backfill(payload, day, today)
            if needs:
                classified[day] = ("partial" if payload else "", 0, 0, bool(payload))
            else:
                valid = int(payload.get("valid_sample_count") or 0) if isinstance(payload, dict) else 0
                invalid = int(payload.get("negative_status_count") or 0) if isinstance(payload, dict) else 0
                classified[day] = ("complete", valid, invalid, True)

    stress_complete: list[date] = []
    stress_partial: list[date] = []
    stress_valid = 0
    stress_invalid = 0
    for day in stress_dates:
        status, valid, invalid, has_payload = classified.get(day, ("", 0, 0, False))
        needs_backfill = (not has_payload) or day >= today or status in {"", "partial", "unknown"}
        if needs_backfill:
            if has_payload:
                stress_partial.append(day)
        else:
            stress_complete.append(day)
            stress_valid += valid
            stress_invalid += invalid
    return stress_dates, stress_complete, stress_partial, stress_valid, stress_invalid


def _wellness_coverage(db: Session) -> dict[str, Any]:
    steps_complete = case((GarminDailyWellness.steps.isnot(None), 1), else_=0)
    steps_partial = case(
        (
            GarminDailyWellness.steps.is_(None) & GarminDailyWellness.step_goal.isnot(None),
            1,
        ),
        else_=0,
    )
    steps_valid = case(
        (
            GarminDailyWellness.steps.isnot(None) & (GarminDailyWellness.steps >= 0),
            1,
        ),
        else_=0,
    )
    intensity_complete = case(
        (
            GarminDailyWellness.intensity_moderate_minutes.isnot(None)
            | GarminDailyWellness.intensity_vigorous_minutes.isnot(None),
            1,
        ),
        else_=0,
    )
    row = db.query(
        func.min(
            case(
                (
                    GarminDailyWellness.steps.isnot(None) | GarminDailyWellness.step_goal.isnot(None),
                    GarminDailyWellness.calendar_date,
                )
            )
        ),
        func.max(
            case(
                (
                    GarminDailyWellness.steps.isnot(None) | GarminDailyWellness.step_goal.isnot(None),
                    GarminDailyWellness.calendar_date,
                )
            )
        ),
        func.coalesce(func.sum(steps_complete), 0),
        func.coalesce(func.sum(steps_partial), 0),
        func.coalesce(func.sum(steps_valid), 0),
        func.min(
            case(
                (
                    GarminDailyWellness.intensity_moderate_minutes.isnot(None)
                    | GarminDailyWellness.intensity_vigorous_minutes.isnot(None),
                    GarminDailyWellness.calendar_date,
                )
            )
        ),
        func.max(
            case(
                (
                    GarminDailyWellness.intensity_moderate_minutes.isnot(None)
                    | GarminDailyWellness.intensity_vigorous_minutes.isnot(None),
                    GarminDailyWellness.calendar_date,
                )
            )
        ),
        func.coalesce(func.sum(intensity_complete), 0),
    ).one()
    steps_first, steps_last, steps_complete_count, steps_partial_count, steps_valid_count, intensity_first, intensity_last, intensity_count = row
    return {
        "steps_span": (_as_date(steps_first), _as_date(steps_last)),
        "steps_complete": int(steps_complete_count or 0),
        "steps_partial": int(steps_partial_count or 0),
        "steps_valid": int(steps_valid_count or 0),
        "intensity_span": (_as_date(intensity_first), _as_date(intensity_last)),
        "intensity_complete": int(intensity_count or 0),
    }


def _span_dates(span: tuple[Optional[date], Optional[date]], count: int) -> list[date]:
    """Lag unike datoer med samme første, siste og antall som aggregatet.

    `_daily_metric_report` bruker bare first/last, unik telling og listelengde.
    """
    first, last = span
    if not first or not last or count <= 0:
        return []
    if count == 1:
        return [first]
    dates = [first]
    cursor = first
    while len(dates) < count - 1:
        cursor = cursor + timedelta(days=1)
        if cursor >= last:
            break
        dates.append(cursor)
    dates.append(last)
    if len(set(dates)) != count or min(dates) != first or max(dates) != last:
        raise RuntimeError("Kunne ikke rekonstruere unike dekningsdatoer fra aggregat")
    return dates


def _series_aggregates(db: Session) -> dict[str, dict[str, Any]]:
    complete_sleep = case((GarminHealthTimeseries.coverage_status == "complete", 1), else_=0)
    partial_sleep = case((GarminHealthTimeseries.coverage_status != "complete", 1), else_=0)
    complete_hrv = case((GarminHealthTimeseries.valid_sample_count > 0, 1), else_=0)
    complete_other = case(
        (
            (GarminHealthTimeseries.valid_sample_count > 0)
            & (GarminHealthTimeseries.coverage_status == "complete"),
            1,
        ),
        else_=0,
    )
    partial_other = case(
        (
            (GarminHealthTimeseries.valid_sample_count > 0)
            & (GarminHealthTimeseries.coverage_status != "complete"),
            1,
        ),
        else_=0,
    )
    dated_other = case((GarminHealthTimeseries.valid_sample_count > 0, GarminHealthTimeseries.calendar_date))
    rows = (
        db.query(
            GarminHealthTimeseries.metric_type,
            func.min(GarminHealthTimeseries.calendar_date),
            func.max(GarminHealthTimeseries.calendar_date),
            func.count(GarminHealthTimeseries.id),
            func.coalesce(func.sum(GarminHealthTimeseries.valid_sample_count), 0),
            func.coalesce(func.sum(GarminHealthTimeseries.invalid_sample_count), 0),
            func.coalesce(func.sum(complete_sleep), 0),
            func.coalesce(func.sum(partial_sleep), 0),
            func.coalesce(func.sum(complete_hrv), 0),
            func.min(case((GarminHealthTimeseries.valid_sample_count > 0, GarminHealthTimeseries.calendar_date))),
            func.max(case((GarminHealthTimeseries.valid_sample_count > 0, GarminHealthTimeseries.calendar_date))),
            func.coalesce(func.sum(complete_other), 0),
            func.coalesce(func.sum(partial_other), 0),
            func.min(dated_other),
            func.max(dated_other),
        )
        .filter(GarminHealthTimeseries.metric_type.in_(SERIES_METRICS))
        .group_by(GarminHealthTimeseries.metric_type)
        .all()
    )
    result: dict[str, dict[str, Any]] = {}
    for (
        metric_type,
        series_first,
        series_last,
        series_count,
        valid_samples,
        invalid_samples,
        sleep_complete,
        sleep_partial,
        hrv_complete,
        hrv_first,
        hrv_last,
        other_complete,
        other_partial,
        other_first,
        other_last,
    ) in rows:
        result[metric_type] = {
            "series_span": (_as_date(series_first), _as_date(series_last)),
            "series_count": int(series_count or 0),
            "valid_samples": int(valid_samples or 0),
            "invalid_samples": int(invalid_samples or 0),
            "sleep_complete": int(sleep_complete or 0),
            "sleep_partial": int(sleep_partial or 0),
            "hrv_complete": int(hrv_complete or 0),
            "hrv_span": (_as_date(hrv_first), _as_date(hrv_last)),
            "other_complete": int(other_complete or 0),
            "other_partial": int(other_partial or 0),
            "other_span": (_as_date(other_first), _as_date(other_last)),
        }
    return result


def _table_span(db: Session, column) -> tuple[Optional[tuple[Optional[date], Optional[date]]], bool]:
    first, last, count = db.query(func.min(column), func.max(column), func.count()).one()
    if not count:
        return None, False
    return (_as_date(first), _as_date(last)), True


def build_garmin_coverage_report(db: Session) -> dict[str, Any]:
    stamps = _sync_stamps(db)
    stress_dates, stress_complete, stress_partial, stress_valid, stress_invalid = _stress_coverage(db)

    daily = []
    daily.append(
        _daily_metric_report(
            key="stress_detail",
            label="Stress gjennom døgnet",
            dates_complete=stress_complete,
            dates_partial=stress_partial,
            valid_samples=stress_valid,
            invalid_samples=stress_invalid,
            last_sync=_sync_stamp(stamps, "stress") or _sync_stamp(stamps, "stress_details_backfill"),
            source_status="DATA_AVAILABLE" if stress_complete else ("PARTIAL_DATA" if stress_dates else "NOT_VERIFIED"),
            examined_span=_date_span(stress_dates),
        )
    )

    series = _series_aggregates(db)
    wellness = _wellness_coverage(db)
    sleep_span, sleep_exists = _table_span(db, Sleep.sleep_date)
    hrv_span, hrv_exists = _table_span(db, HRV.measurement_date)

    for metric_type, label, sync_key in DAILY_METRICS[1:]:
        if metric_type == "steps_interval":
            combined = _span_dates(
                wellness["steps_span"],
                wellness["steps_complete"] + wellness["steps_partial"],
            )
            complete_list = combined[: wellness["steps_complete"]]
            partial_list = combined[wellness["steps_complete"] :]
            daily.append(
                _daily_metric_report(
                    key=metric_type,
                    label=label,
                    dates_complete=complete_list,
                    dates_partial=partial_list,
                    valid_samples=wellness["steps_valid"],
                    invalid_samples=0,
                    last_sync=_sync_stamp(stamps, sync_key),
                    source_status="DATA_AVAILABLE" if wellness["steps_complete"] else "NOT_VERIFIED",
                )
            )
            continue
        if metric_type == "intensity_minutes":
            complete_list = _span_dates(wellness["intensity_span"], wellness["intensity_complete"])
            daily.append(
                _daily_metric_report(
                    key=metric_type,
                    label=label,
                    dates_complete=complete_list,
                    dates_partial=[],
                    valid_samples=len(complete_list),
                    invalid_samples=0,
                    last_sync=_sync_stamp(stamps, sync_key),
                    source_status="DATA_AVAILABLE" if complete_list else "NOT_VERIFIED",
                )
            )
            continue
        metric = series.get(metric_type, {})
        if metric_type == "sleep_timeline":
            complete_list = _span_dates(metric.get("series_span", (None, None)), metric.get("sleep_complete", 0))
            # Sleep partial uses all non-complete series dates. Combined first/last is series span.
            combined = _span_dates(
                metric.get("series_span", (None, None)),
                metric.get("sleep_complete", 0) + metric.get("sleep_partial", 0),
            )
            complete_list = combined[: metric.get("sleep_complete", 0)]
            partial_list = combined[metric.get("sleep_complete", 0) :]
            daily.append(
                _daily_metric_report(
                    key=metric_type,
                    label=label,
                    dates_complete=complete_list,
                    dates_partial=partial_list,
                    valid_samples=metric.get("valid_samples", 0),
                    invalid_samples=metric.get("invalid_samples", 0),
                    last_sync=_sync_stamp(stamps, "sleep"),
                    source_status="DATA_AVAILABLE" if metric.get("sleep_complete") else ("PARTIAL_DATA" if sleep_exists else "NOT_VERIFIED"),
                    examined_span=sleep_span,
                )
            )
            continue
        if metric_type == "hrv_night":
            complete_list = _span_dates(metric.get("hrv_span", (None, None)), metric.get("hrv_complete", 0))
            daily.append(
                _daily_metric_report(
                    key=metric_type,
                    label=label,
                    dates_complete=complete_list,
                    dates_partial=[],
                    valid_samples=metric.get("valid_samples", 0),
                    invalid_samples=metric.get("invalid_samples", 0),
                    last_sync=_sync_stamp(stamps, "hrv"),
                    source_status="DATA_AVAILABLE" if metric.get("hrv_complete") else ("PARTIAL_DATA" if hrv_exists else "NOT_VERIFIED"),
                    examined_span=hrv_span,
                )
            )
            continue
        combined_count = metric.get("other_complete", 0) + metric.get("other_partial", 0)
        combined = _span_dates(metric.get("other_span", (None, None)), combined_count)
        complete_list = combined[: metric.get("other_complete", 0)]
        partial_list = combined[metric.get("other_complete", 0) :]
        daily.append(
            _daily_metric_report(
                key=metric_type,
                label=label,
                dates_complete=complete_list,
                dates_partial=partial_list,
                valid_samples=metric.get("valid_samples", 0),
                invalid_samples=metric.get("invalid_samples", 0),
                last_sync=_sync_stamp(stamps, sync_key),
                source_status="DATA_AVAILABLE" if metric.get("other_complete") else "NOT_VERIFIED",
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
