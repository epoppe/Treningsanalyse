"""Normalisering av Garmin-helsetidsserier til kompakt lagring."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from .training_effect_values import first_present as first_present_value
from .health_series_quality import (
    SCHEMA_VERSION,
    coverage_status,
    epoch_ms,
    finite_number,
    median_interval_seconds,
    parse_timestamp_utc,
)

# Garmin Connect sleepLevels.activityLevel. Original kode bevares alltid.
SLEEP_STAGE_BY_CODE = {
    0: "DEEP",
    1: "LIGHT",
    2: "REM",
    3: "AWAKE",
}


def _row_pair(row: Any) -> tuple[Optional[datetime], Optional[float]]:
    if isinstance(row, (list, tuple)) and len(row) >= 2:
        return parse_timestamp_utc(row[0]), finite_number(row[1])
    if isinstance(row, dict):
        stamp = (
            row.get("timestamp")
            or row.get("readingTimeGMT")
            or row.get("startGMT")
            or row.get("startTimeGMT")
            or row.get("epochTimestamp")
            or row.get("gmt")
            or row.get("time")
        )
        value = first_present_value(
            row.get("value"),
            row.get("hrvValue"),
            row.get("heartRate"),
            row.get("spo2"),
            row.get("spo2Reading"),
            row.get("respiration"),
            row.get("respirationValue"),
            row.get("steps"),
        )
        return parse_timestamp_utc(stamp), finite_number(value)
    return None, None


def normalize_numeric_series(
    *,
    calendar_date: str,
    metric_type: str,
    source: str,
    source_endpoint: str,
    measurement_unit: str,
    rows: Any,
    min_value: float,
    max_value: float,
    context: Optional[str] = None,
    extra_flags: Optional[dict[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    if not rows:
        return None
    chosen: dict[int, float] = {}
    status_codes = 0
    invalid = 0
    conflicts = 0
    unsorted = False
    previous_ts: Optional[int] = None
    iterable = rows if isinstance(rows, list) else []
    for row in iterable:
        stamp, value = _row_pair(row)
        if stamp is None:
            invalid += 1
            continue
        ts_key = epoch_ms(stamp)
        if previous_ts is not None and ts_key < previous_ts:
            unsorted = True
        previous_ts = ts_key
        if value is None:
            invalid += 1
            continue
        if value < 0:
            status_codes += 1
            chosen[ts_key] = value
            continue
        if value < min_value or value > max_value:
            invalid += 1
            continue
        if ts_key in chosen and chosen[ts_key] != value:
            conflicts += 1
        chosen[ts_key] = value

    samples = [[ts, chosen[ts]] for ts in sorted(chosen)]
    valid = [sample for sample in samples if sample[1] >= 0]
    timestamps = [sample[0] for sample in samples]
    flags = {
        "negative_status_count": status_codes,
        "duplicate_conflict_count": conflicts,
        "unsorted_input": unsorted,
        **(extra_flags or {}),
    }
    if context:
        flags["context"] = context
    first = parse_timestamp_utc(timestamps[0]) if timestamps else None
    last = parse_timestamp_utc(timestamps[-1]) if timestamps else None
    return {
        "schema_version": SCHEMA_VERSION,
        "calendar_date": calendar_date,
        "metric_type": metric_type,
        "source": source,
        "source_endpoint": source_endpoint,
        "measurement_unit": measurement_unit,
        "timestamp_unit": "epoch_ms",
        "sample_count": len(samples) + invalid,
        "valid_sample_count": len(valid),
        "invalid_sample_count": invalid,
        "first_sample_utc": first.replace(tzinfo=None) if first else None,
        "last_sample_utc": last.replace(tzinfo=None) if last else None,
        "nominal_interval_seconds": median_interval_seconds(timestamps),
        "coverage_status": coverage_status(len(valid), invalid + status_codes, len(samples) + invalid),
        "quality_flags": flags,
        "samples": samples,
    }


def normalize_heart_rate_day(calendar_date: str, payload: dict[str, Any]) -> Optional[dict[str, Any]]:
    return normalize_numeric_series(
        calendar_date=calendar_date,
        metric_type="heart_rate_day",
        source="GARMIN_DAILY_HEART_RATE",
        source_endpoint="/wellness-service/wellness/dailyHeartRate/{username}",
        measurement_unit="bpm",
        rows=payload.get("heartRateValues") or payload.get("heart_rate_values"),
        min_value=20,
        max_value=250,
        extra_flags={
            "resting_heart_rate_present": payload.get("restingHeartRate") is not None,
            "min_heart_rate": finite_number(payload.get("minHeartRate")),
            "max_heart_rate": finite_number(payload.get("maxHeartRate")),
        },
    )


def normalize_hrv_night(calendar_date: str, payload: dict[str, Any]) -> Optional[dict[str, Any]]:
    readings = payload.get("hrvReadings") or payload.get("hrv_readings") or []
    rows = []
    for reading in readings if isinstance(readings, list) else []:
        if not isinstance(reading, dict):
            continue
        stamp = reading.get("readingTimeGMT") or reading.get("reading_time_gmt")
        if stamp is None and reading.get("readingTimeLocal"):
            stamp = reading.get("readingTimeLocal")
        rows.append({"timestamp": stamp, "value": reading.get("hrvValue", reading.get("hrv_value"))})
    return normalize_numeric_series(
        calendar_date=calendar_date,
        metric_type="hrv_night",
        source="GARMIN_HRV_READINGS",
        source_endpoint="/hrv-service/hrv/{date}",
        measurement_unit="ms",
        rows=rows,
        min_value=1,
        max_value=300,
        context="night",
        extra_flags={"not_rr_intervals": True},
    )


def normalize_respiration_day(calendar_date: str, payload: dict[str, Any], *, context: str = "unknown") -> Optional[dict[str, Any]]:
    rows = (
        payload.get("respirationValuesArray")
        or payload.get("respirationValues")
        or payload.get("wellnessEpochRespirationDataDTOList")
        or payload.get("respiration_values")
    )
    return normalize_numeric_series(
        calendar_date=calendar_date,
        metric_type="respiration_day",
        source="GARMIN_DAILY_RESPIRATION",
        source_endpoint="/wellness-service/wellness/daily/respiration/{date}",
        measurement_unit="breaths_per_minute",
        rows=rows,
        min_value=1,
        max_value=80,
        context=context,
    )


def normalize_spo2_day(calendar_date: str, payload: dict[str, Any], *, context: str = "unknown") -> Optional[dict[str, Any]]:
    rows = (
        payload.get("spO2SingleValues")
        or payload.get("continuousReadingDTOList")
        or payload.get("spO2ValuesArray")
        or payload.get("spo2ValuesArray")
        or payload.get("wellnessEpochSPO2DataDTOList")
        or payload.get("spO2HourlyAverages")
        or payload.get("spo2_values")
    )
    return normalize_numeric_series(
        calendar_date=calendar_date,
        metric_type="spo2_day",
        source="GARMIN_DAILY_SPO2",
        source_endpoint="/wellness-service/wellness/daily/spo2/{date}",
        measurement_unit="percent",
        rows=rows,
        min_value=50,
        max_value=100,
        context=context,
    )


def normalize_steps_intervals(calendar_date: str, payload: Any) -> Optional[dict[str, Any]]:
    rows = payload if isinstance(payload, list) else (payload or {}).get("steps") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return None
    samples = []
    invalid = 0
    cumulative_detected = False
    previous_value: Optional[float] = None
    for row in rows:
        stamp = None
        value = None
        end_stamp = None
        if isinstance(row, dict):
            stamp = parse_timestamp_utc(row.get("startGMT") or row.get("startTimeGMT") or row.get("startTime"))
            end_stamp = parse_timestamp_utc(row.get("endGMT") or row.get("endTimeGMT") or row.get("endTime"))
            value = finite_number(row.get("steps") if row.get("steps") is not None else row.get("value"))
        elif isinstance(row, (list, tuple)) and len(row) >= 2:
            stamp, value = parse_timestamp_utc(row[0]), finite_number(row[1])
        if stamp is None or value is None or value < 0:
            invalid += 1
            continue
        if previous_value is not None and value >= previous_value and value > 0:
            # Intervallverdier svinger; strengt økende lange serier kan være kumulative.
            if value > previous_value * 2 and previous_value > 0:
                cumulative_detected = True
        previous_value = value
        samples.append({
            "start_ms": epoch_ms(stamp),
            "end_ms": epoch_ms(end_stamp) if end_stamp else None,
            "steps": int(value),
            "kind": "interval",
        })
    if not samples and invalid == 0:
        return None
    timestamps = [item["start_ms"] for item in samples]
    first = parse_timestamp_utc(timestamps[0]) if timestamps else None
    last = parse_timestamp_utc(timestamps[-1]) if timestamps else None
    return {
        "schema_version": SCHEMA_VERSION,
        "calendar_date": calendar_date,
        "metric_type": "steps_interval",
        "source": "GARMIN_DAILY_STEPS_CHART",
        "source_endpoint": "/wellness-service/wellness/dailySummaryChart/{displayName}",
        "measurement_unit": "steps",
        "timestamp_unit": "epoch_ms",
        "sample_count": len(samples) + invalid,
        "valid_sample_count": len(samples),
        "invalid_sample_count": invalid,
        "first_sample_utc": first.replace(tzinfo=None) if first else None,
        "last_sample_utc": last.replace(tzinfo=None) if last else None,
        "nominal_interval_seconds": median_interval_seconds(timestamps),
        "coverage_status": coverage_status(len(samples), invalid, len(samples) + invalid),
        "quality_flags": {
            "value_kind": "interval",
            "possible_cumulative_values": cumulative_detected,
        },
        "samples": samples,
    }


def _sleep_stage_name(code: Any) -> str:
    number = finite_number(code)
    if number is None:
        if isinstance(code, str) and code.strip():
            mapped = code.strip().upper()
            return mapped if mapped in {"AWAKE", "LIGHT", "DEEP", "REM", "UNKNOWN"} else "UNKNOWN"
        return "UNKNOWN"
    return SLEEP_STAGE_BY_CODE.get(int(number), "UNKNOWN")


def normalize_sleep_timeline(calendar_date: str, payload: dict[str, Any]) -> Optional[dict[str, Any]]:
    levels = payload.get("sleepLevels") or payload.get("sleep_levels") or []
    movement = payload.get("sleepMovement") or payload.get("sleep_movement") or []
    samples = []
    invalid = 0
    for row in levels if isinstance(levels, list) else []:
        if not isinstance(row, dict):
            invalid += 1
            continue
        start = parse_timestamp_utc(row.get("startGMT") or row.get("start_gmt") or row.get("startTimeGMT"))
        end = parse_timestamp_utc(row.get("endGMT") or row.get("end_gmt") or row.get("endTimeGMT"))
        code = row.get("activityLevel", row.get("activity_level", row.get("sleepLevel")))
        if start is None or end is None or end <= start:
            invalid += 1
            continue
        duration = (end - start).total_seconds()
        samples.append({
            "start_ms": epoch_ms(start),
            "end_ms": epoch_ms(end),
            "duration_seconds": duration,
            "stage": _sleep_stage_name(code),
            "garmin_code": code,
            "movement": None,
        })
    if isinstance(movement, list) and samples:
        movement_points = []
        for item in movement:
            if isinstance(item, dict):
                stamp = parse_timestamp_utc(item.get("startGMT") or item.get("startTimeGMT"))
                value = finite_number(item.get("activityLevel") or item.get("value"))
                if stamp is not None:
                    movement_points.append((epoch_ms(stamp), value))
        for sample in samples:
            matches = [value for ts, value in movement_points if sample["start_ms"] <= ts < sample["end_ms"]]
            if matches:
                sample["movement"] = matches[-1]
    if not samples:
        return None
    timestamps = [item["start_ms"] for item in samples]
    first = parse_timestamp_utc(timestamps[0])
    last = parse_timestamp_utc(samples[-1]["end_ms"])
    return {
        "schema_version": SCHEMA_VERSION,
        "calendar_date": calendar_date,
        "metric_type": "sleep_timeline",
        "source": "GARMIN_DAILY_SLEEP",
        "source_endpoint": "/wellness-service/wellness/dailySleepData/{username}",
        "measurement_unit": "stage",
        "timestamp_unit": "epoch_ms",
        "sample_count": len(samples) + invalid,
        "valid_sample_count": len(samples),
        "invalid_sample_count": invalid,
        "first_sample_utc": first.replace(tzinfo=None) if first else None,
        "last_sample_utc": last.replace(tzinfo=None) if last else None,
        "nominal_interval_seconds": None,
        "coverage_status": coverage_status(len(samples), invalid, len(samples) + invalid),
        "quality_flags": {"crosses_midnight": bool(first and last and first.date() != last.date())},
        "samples": samples,
    }


def extract_daily_steps(payload: dict[str, Any]) -> dict[str, Optional[int | str]]:
    steps = finite_number(
        payload.get("totalSteps")
        if payload.get("totalSteps") is not None
        else payload.get("steps")
    )
    goal = finite_number(payload.get("dailyStepGoal") or payload.get("stepGoal") or payload.get("stepsGoal"))
    return {
        "steps": int(steps) if steps is not None and steps >= 0 else None,
        "step_goal": int(goal) if goal is not None and goal >= 0 else None,
        "calendar_date": payload.get("calendarDate") or payload.get("date"),
    }


def extract_intensity_minutes(payload: dict[str, Any]) -> dict[str, Optional[float]]:
    moderate = finite_number(
        payload.get("moderateIntensityMinutes")
        if payload.get("moderateIntensityMinutes") is not None
        else payload.get("moderateMinutes")
    )
    vigorous = finite_number(
        payload.get("vigorousIntensityMinutes")
        if payload.get("vigorousIntensityMinutes") is not None
        else payload.get("vigorousMinutes")
    )
    weighted = finite_number(
        payload.get("intensityMinutes")
        if payload.get("intensityMinutes") is not None
        else payload.get("weeklyIntensityMinutes")
    )
    weekly_goal = finite_number(
        payload.get("intensityMinutesGoal")
        or payload.get("weeklyGoal")
        or payload.get("weekGoal")
        or payload.get("userIntensityMinutesGoal")
    )
    return {
        "moderate_minutes": moderate if moderate is None or moderate >= 0 else None,
        "vigorous_minutes": vigorous if vigorous is None or vigorous >= 0 else None,
        "weighted_minutes": weighted if weighted is None or weighted >= 0 else None,
        "weekly_goal": weekly_goal if weekly_goal is None or weekly_goal >= 0 else None,
    }


def naive_utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)
