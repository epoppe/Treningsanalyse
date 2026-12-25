"""HRV, søvn, Body Battery og stress. Sentinelverdier konverteres ikke til 0."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session, load_only

from ...database.models.body_battery import BodyBattery
from ...database.models.garmin_health import GarminHealthTimeseries
from ...database.models.sleep import HRV, RestingHeartRate, Sleep
from ...database.models.stress import Stress
from ..data_coverage_service import KNOWN_API_FLOORS
from ..health_series_quality import finite_number
from .quality_rules import (
    AVAILABLE_INVALID,
    AVAILABLE_PARTIAL,
    AVAILABLE_VALID,
    MISSING_EXPECTED,
    NOT_SUPPORTED,
    quality_metric,
)


def _day_status(day: date, present: bool, valid: bool, floor: Optional[date], first_seen: Optional[date]) -> str:
    support_start = first_seen or floor
    if support_start and day < support_start and not present:
        return NOT_SUPPORTED
    if not present:
        return MISSING_EXPECTED
    if valid:
        return AVAILABLE_VALID
    return AVAILABLE_INVALID


def _span_days(start: Optional[date], end: Optional[date]) -> list[date]:
    if start is None or end is None or end < start:
        return []
    days = []
    current = start
    while current <= end:
        days.append(current)
        current += timedelta(days=1)
    return days


def _longest_gap(dates: list[date]) -> int:
    if len(dates) < 2:
        return 0
    ordered = sorted(dates)
    longest = 0
    for left, right in zip(ordered, ordered[1:]):
        longest = max(longest, (right - left).days - 1)
    return longest


def assess_sleep_row(row: Sleep) -> dict[str, Any]:
    reasons = []
    if row.bedtime is None or row.wake_time is None:
        reasons.append("SLEEP_MISSING_TIMES")
    elif row.wake_time <= row.bedtime:
        reasons.append("SLEEP_CROSSES_MIDNIGHT_OR_INVALID")
        if row.wake_time.date() < row.bedtime.date():
            reasons.append("SLEEP_END_BEFORE_START")
    duration = row.total_sleep_time
    if duration is None:
        reasons.append("SLEEP_DURATION_MISSING")
    elif duration <= 0:
        reasons.append("SLEEP_DURATION_INVALID")
    stages = any(
        value is not None
        for value in (row.deep_sleep_time, row.light_sleep_time, row.rem_sleep_time)
    )
    return {
        "sleep_date": row.sleep_date.isoformat() if row.sleep_date else None,
        "has_score": row.sleep_score is not None or row.overall_score is not None,
        "has_stages": stages,
        "has_times": row.bedtime is not None and row.wake_time is not None,
        "duration_s": duration,
        "reason_codes": reasons,
        "valid": not reasons or reasons == ["SLEEP_CROSSES_MIDNIGHT_OR_INVALID"],
    }


def build_health_quality(db: Session) -> dict[str, Any]:
    sleep_rows = (
        db.query(Sleep)
        .options(load_only(
            Sleep.sleep_date,
            Sleep.bedtime,
            Sleep.wake_time,
            Sleep.total_sleep_time,
            Sleep.deep_sleep_time,
            Sleep.light_sleep_time,
            Sleep.rem_sleep_time,
            Sleep.sleep_score,
            Sleep.overall_score,
        ))
        .all()
    )
    hrv_rows = db.query(HRV.measurement_date, HRV.rmssd, HRV.measurement_type).all()
    resting = db.query(RestingHeartRate.measurement_date, RestingHeartRate.resting_heart_rate).all()
    battery_rows = db.query(BodyBattery.date, BodyBattery.max_body_battery, BodyBattery.min_body_battery).all()
    stress_rows = db.query(Stress.stress_date, Stress.stress_level).all()
    series_rows = (
        db.query(
            GarminHealthTimeseries.calendar_date,
            GarminHealthTimeseries.metric_type,
            GarminHealthTimeseries.sample_count,
            GarminHealthTimeseries.valid_sample_count,
            GarminHealthTimeseries.invalid_sample_count,
            GarminHealthTimeseries.coverage_status,
            GarminHealthTimeseries.nominal_interval_seconds,
        )
        .all()
    )

    sleep_dates = [row.sleep_date for row in sleep_rows if row.sleep_date]
    hrv_dates = [row.measurement_date for row in hrv_rows if row.measurement_date]
    battery_dates = [row.date for row in battery_rows if row.date]
    stress_dates = [row.stress_date for row in stress_rows if row.stress_date]
    first_sleep = min(sleep_dates) if sleep_dates else None
    last_sleep = max(sleep_dates) if sleep_dates else None
    first_hrv = min(hrv_dates) if hrv_dates else None
    last_hrv = max(hrv_dates) if hrv_dates else None

    sleep_assessed = [assess_sleep_row(row) for row in sleep_rows]
    duplicate_nights = len(sleep_dates) - len(set(sleep_dates))
    hrv_night_dates = {
        row.calendar_date
        for row in series_rows
        if row.metric_type == "hrv_night" and (row.valid_sample_count or 0) > 0
    }
    detailed_hrv_intervals = {
        row.calendar_date: row.valid_sample_count
        for row in series_rows
        if row.metric_type == "hrv_night"
    }

    start = min([d for d in (first_sleep, first_hrv, min(battery_dates) if battery_dates else None, min(stress_dates) if stress_dates else None) if d], default=None)
    end = max([d for d in (last_sleep, last_hrv, max(battery_dates) if battery_dates else None, max(stress_dates) if stress_dates else None) if d], default=None)
    calendar = _span_days(start, end)

    sleep_set = set(sleep_dates)
    hrv_set = set(hrv_dates)
    battery_set = set(battery_dates)
    stress_set = set(stress_dates)

    sleep_statuses = [
        _day_status(day, day in sleep_set, True, KNOWN_API_FLOORS.get("sleep"), first_sleep)
        for day in calendar
    ]
    hrv_statuses = [
        _day_status(day, day in hrv_set, True, KNOWN_API_FLOORS.get("hrv"), first_hrv)
        for day in calendar
    ]
    battery_statuses = [
        _day_status(day, day in battery_set, True, KNOWN_API_FLOORS.get("body_battery"), min(battery_dates) if battery_dates else None)
        for day in calendar
    ]
    stress_statuses = []
    invalid_stress = 0
    sentinel_stress = 0
    stress_by_day = {row.stress_date: row for row in stress_rows}
    for day in calendar:
        row = stress_by_day.get(day)
        if day not in stress_set:
            stress_statuses.append(_day_status(day, False, False, KNOWN_API_FLOORS.get("stress"), min(stress_dates) if stress_dates else None))
            continue
        level = finite_number(row.stress_level) if row else None
        if level is not None and level < 0:
            sentinel_stress += 1
            stress_statuses.append(AVAILABLE_INVALID)
            invalid_stress += 1
        elif level is None:
            stress_statuses.append(AVAILABLE_PARTIAL)
        else:
            stress_statuses.append(AVAILABLE_VALID)

    day_series = defaultdict(list)
    for row in series_rows:
        day_series[row.metric_type].append(row)

    series_quality = {}
    for metric_type, rows in day_series.items():
        valid_points = sum(int(row.valid_sample_count or 0) for row in rows)
        invalid_points = sum(int(row.invalid_sample_count or 0) for row in rows)
        series_quality[metric_type] = {
            "days": len(rows),
            "valid_sample_count": valid_points,
            "invalid_sample_count": invalid_points,
            "median_interval_seconds": None,
            "complete_days": sum(1 for row in rows if row.coverage_status == "complete"),
        }
        intervals = [row.nominal_interval_seconds for row in rows if row.nominal_interval_seconds]
        if intervals:
            series_quality[metric_type]["median_interval_seconds"] = sorted(intervals)[len(intervals) // 2]

    return {
        "sleep": quality_metric(
            metric_id="sleep_nights",
            dataset="health",
            source="garmin_sleep",
            statuses=sleep_statuses,
            period_start=start,
            period_end=end,
            reason_codes=["DUPLICATE_NIGHTS"] if duplicate_nights else [],
        ),
        "sleep_detail": {
            "nights": len(sleep_rows),
            "nights_with_score": sum(1 for item in sleep_assessed if item["has_score"]),
            "nights_with_stages": sum(1 for item in sleep_assessed if item["has_stages"]),
            "nights_with_times": sum(1 for item in sleep_assessed if item["has_times"]),
            "nights_missing_times": sum(1 for item in sleep_assessed if not item["has_times"]),
            "duplicate_nights": duplicate_nights,
            "longest_gap_days": _longest_gap(sleep_dates),
            "required_hours": None,
        },
        "hrv": quality_metric(
            metric_id="hrv_night",
            dataset="health",
            source="garmin_hrv",
            statuses=hrv_statuses,
            period_start=start,
            period_end=end,
            reason_codes=[] if first_hrv else ["HRV_NOT_OBSERVED"],
            recommended_action="SOURCE_LIMITATION" if not first_hrv else None,
        ),
        "hrv_detail": {
            "nights_with_hrv": len(hrv_set),
            "nights_with_detailed_hrv": len(hrv_night_dates),
            "valid_intervals_by_night_sample": len(detailed_hrv_intervals),
            "first_date": first_hrv.isoformat() if first_hrv else None,
            "last_date": last_hrv.isoformat() if last_hrv else None,
            "longest_gap_days": _longest_gap(hrv_dates),
            "support_floor": KNOWN_API_FLOORS["hrv"].isoformat(),
        },
        "body_battery": quality_metric(
            metric_id="body_battery",
            dataset="health",
            source="garmin_body_battery",
            statuses=battery_statuses,
            period_start=start,
            period_end=end,
        ),
        "stress": quality_metric(
            metric_id="daily_stress",
            dataset="health",
            source="garmin_stress",
            statuses=stress_statuses,
            period_start=start,
            period_end=end,
            reason_codes=["STRESS_SENTINEL"] if sentinel_stress else [],
        ),
        "stress_detail": {
            "days": len(stress_dates),
            "sentinel_or_negative": sentinel_stress,
            "invalid_count": invalid_stress,
            "note": "Manglende stress konverteres ikke til 0.",
        },
        "series": series_quality,
        "resting_heart_rate_days": len(resting),
        "calendar_span_days": len(calendar),
    }
