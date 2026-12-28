"""Normalisering av Personal API-svar til sammenlignbare felt.

Ukjente felt beholdes ikke i rapporten. Null og 0 skilles. Enheter settes bare
når swagger dokumenterer dem.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional


def first_present(*values: Any) -> Any:
    for value in values:
        if value is not None:
            return value
    return None


def calendar_date_value(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, dict):
        local = value.get("localDate") or value.get("date")
        return calendar_date_value(local)
    text = str(value).strip()
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    return None


def parse_instant(value: Any) -> Optional[datetime]:
    """Tolk epoch-ms eller ISO uten offset som UTC. Returnerer None ved ukjent form."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if number > 10_000_000_000:
            return datetime.fromtimestamp(number / 1000.0, tz=timezone.utc)
        if number > 1_000_000_000:
            return datetime.fromtimestamp(number, tz=timezone.utc)
        return None
    text = str(value).strip()
    if text.isdigit():
        return parse_instant(int(text))
    cleaned = text.replace("Z", "")
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(cleaned[:26], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def series_stats(rows: Any, descriptors: Any, value_keys: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(rows, list):
        return {"sample_count": 0, "valid_count": 0, "null_count": 0, "zero_count": 0, "status_code_count": 0}
    index_by_key: dict[str, int] = {}
    if isinstance(descriptors, list):
        for item in descriptors:
            if not isinstance(item, dict):
                continue
            key = item.get("key") or item.get("bodyBatteryValueDescriptorKey")
            index = item.get("index")
            if index is None:
                index = item.get("bodyBatteryValueDescriptorIndex")
            if key is not None and index is not None:
                index_by_key[str(key)] = int(index)
    value_index = None
    for key in value_keys:
        if key in index_by_key:
            value_index = index_by_key[key]
            break
    if value_index is None and rows and isinstance(rows[0], (list, tuple)) and len(rows[0]) >= 2:
        value_index = 1
    valid = 0
    nulls = 0
    zeros = 0
    status_codes = 0
    for row in rows:
        value = None
        if isinstance(row, (list, tuple)) and value_index is not None and len(row) > value_index:
            value = row[value_index]
        elif isinstance(row, dict):
            value = first_present(*(row.get(key) for key in value_keys))
        if value is None:
            nulls += 1
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            status_codes += 1
            continue
        if number < 0:
            status_codes += 1
            continue
        valid += 1
        if number == 0:
            zeros += 1
    return {
        "sample_count": len(rows),
        "valid_count": valid,
        "null_count": nulls,
        "zero_count": zeros,
        "status_code_count": status_codes,
    }


def normalize_activity_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "activity_id": None if row.get("activityId") is None else str(row.get("activityId")),
        "start_time_gmt": row.get("startTimeGMT"),
        "start_time_local": row.get("startTimeLocal"),
        "calendar_date": calendar_date_value(row.get("startTimeLocal")),
        "distance_m": row.get("distance"),
        "duration_s": row.get("duration"),
        "average_hr_bpm": row.get("averageHR"),
        "aerobic_training_effect": first_present(row.get("aerobicTrainingEffect"), row.get("trainingEffect")),
        "anaerobic_training_effect": row.get("anaerobicTrainingEffect"),
        "activity_training_load": row.get("activityTrainingLoad"),
        "training_stress_score": row.get("trainingStressScore"),
        "vo2_max": row.get("vO2MaxValue"),
        "epoc": row.get("epoc") if "epoc" in row else None,
        "epoc_present": "epoc" in row or "EPOC" in row,
        "recovery_time_present": any(key in row for key in ("recoveryTime", "timeToRecover")),
        "units": {
            "distance": "m",
            "duration": "s",
            "average_hr": "bpm",
            "training_effect": "0-5, enhet ikke ytterligere spesifisert",
            "activity_training_load": "ikke dokumentert i swagger",
        },
    }


def normalize_activity_detail(payload: dict[str, Any]) -> dict[str, Any]:
    summary = payload.get("summaryDTO") if isinstance(payload.get("summaryDTO"), dict) else {}
    merged = dict(summary)
    merged["activityId"] = payload.get("activityId")
    normalized = normalize_activity_summary(merged)
    normalized["aerobic_training_effect"] = first_present(
        summary.get("trainingEffect"),
        summary.get("aerobicTrainingEffect"),
        payload.get("aerobicTrainingEffect"),
    )
    normalized["anaerobic_training_effect"] = first_present(
        summary.get("anaerobicTrainingEffect"),
        payload.get("anaerobicTrainingEffect"),
    )
    normalized["activity_training_load"] = first_present(
        summary.get("activityTrainingLoad"),
        payload.get("activityTrainingLoad"),
    )
    normalized["recovery_time_present"] = any(
        key in summary or key in payload for key in ("recoveryTime", "timeToRecover")
    )
    normalized["epoc_present"] = any(key in summary or key in payload for key in ("epoc", "EPOC"))
    return normalized


def normalize_sleep(payload: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if not isinstance(payload, dict):
        return None
    dto = payload.get("dailySleepDTO") if isinstance(payload.get("dailySleepDTO"), dict) else payload
    naps = dto.get("dailyNapDTOS") if isinstance(dto.get("dailyNapDTOS"), list) else []
    need = dto.get("sleepNeed") if isinstance(dto.get("sleepNeed"), dict) else {}
    return {
        "calendar_date": calendar_date_value(dto.get("calendarDate")),
        "sleep_time_seconds": dto.get("sleepTimeSeconds"),
        "nap_time_seconds": dto.get("napTimeSeconds"),
        "deep_sleep_seconds": dto.get("deepSleepSeconds"),
        "light_sleep_seconds": dto.get("lightSleepSeconds"),
        "rem_sleep_seconds": dto.get("remSleepSeconds"),
        "awake_sleep_seconds": dto.get("awakeSleepSeconds"),
        "sleep_start_utc": _iso(parse_instant(dto.get("sleepStartTimestampGMT"))),
        "sleep_end_utc": _iso(parse_instant(dto.get("sleepEndTimestampGMT"))),
        "sleep_levels_present": isinstance(payload.get("sleepLevels"), list),
        "sleep_need_baseline": need.get("baseline"),
        "sleep_need_actual": need.get("actual"),
        "sleep_need_unit_status": "undocumented",
        "nap_count": len(naps),
        "naps": [
            {
                "nap_time_seconds": nap.get("napTimeSec"),
                "start_utc": _iso(parse_instant(nap.get("napStartTimestampGMT"))),
                "end_utc": _iso(parse_instant(nap.get("napEndTimestampGMT"))),
                "source_code": nap.get("napSource"),
                "source_label": {0: "automatic", 1: "manual_device"}.get(nap.get("napSource"), "unknown"),
            }
            for nap in naps
            if isinstance(nap, dict)
        ],
        "sleep_window_confirmation": dto.get("sleepWindowConfirmationType"),
        "sleep_from_device": dto.get("sleepFromDevice"),
    }


def normalize_hrv(payload: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if not isinstance(payload, dict):
        return None
    summary = payload.get("hrvSummary") if isinstance(payload.get("hrvSummary"), dict) else {}
    readings = payload.get("hrvReadings") if isinstance(payload.get("hrvReadings"), list) else []
    return {
        "calendar_date": calendar_date_value(summary.get("calendarDate")),
        "last_night_avg": summary.get("lastNightAvg"),
        "weekly_avg": summary.get("weeklyAvg"),
        "status": summary.get("status"),
        "unit": "ms ifølge feltbeskrivelse for overnight HRV; swagger oppgir ikke enhet eksplisitt på lastNightAvg",
        "reading_count": len(readings),
        "start_gmt": payload.get("startTimestampGMT"),
        "end_gmt": payload.get("endTimestampGMT"),
    }


def normalize_heart_rate_day(payload: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if not isinstance(payload, dict):
        return None
    stats = series_stats(payload.get("heartRateValues"), payload.get("heartRateValueDescriptors"), ("heartrate", "heartRate"))
    return {
        "calendar_date": calendar_date_value(payload.get("calendarDate")),
        "resting_heart_rate": payload.get("restingHeartRate"),
        "min_heart_rate": payload.get("minHeartRate"),
        "max_heart_rate": payload.get("maxHeartRate"),
        "unit": "bpm",
        **stats,
    }


def normalize_zones(payload: Any) -> list[dict[str, Any]]:
    rows = payload if isinstance(payload, list) else []
    normalized = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        normalized.append({
            "sport": row.get("sport"),
            "training_method": row.get("trainingMethod"),
            "zone_floors": [row.get(f"zone{index}Floor") for index in range(1, 6)],
            "max_heart_rate_used": row.get("maxHeartRateUsed"),
            "resting_heart_rate_used": row.get("restingHeartRateUsed"),
            "lactate_threshold_heart_rate_used": row.get("lactateThresholdHeartRateUsed"),
            "unit": None,
            "unit_status": "undocumented",
        })
    return normalized


def normalize_weight(row: dict[str, Any]) -> dict[str, Any]:
    measured = parse_instant(row.get("timestampGMT"))
    calendar = calendar_date_value(row.get("calendarDate"))
    weight = row.get("weight")
    key_time = measured.isoformat() if measured else "no-time"
    return {
        "record_key": f"{calendar or 'unknown'}:{key_time}:{weight}",
        "calendar_date": calendar,
        "measured_at_utc": _iso(measured),
        "weight_kg": weight,
        "weight_unit": "kg",
        "bmi": row.get("bmi"),
        "body_fat": row.get("bodyFat"),
        "body_water": row.get("bodyWater"),
        "bone_mass_raw": row.get("boneMass"),
        "muscle_mass_raw": row.get("muscleMass"),
        "visceral_fat": row.get("visceralFat"),
        "metabolic_age": row.get("metabolicAge"),
        "composition_unit_status": "undocumented",
    }


def normalize_workout(activity_id: str, row: dict[str, Any], fallback_index: int) -> dict[str, Any]:
    steps = row.get("steps") if isinstance(row.get("steps"), list) else []
    index = row.get("index")
    if index is None:
        index = fallback_index
    return {
        "activity_id": str(activity_id),
        "workout_index": int(index),
        "workout_name": row.get("workoutName"),
        "sport": row.get("sport"),
        "manufacturer": row.get("manufacturer"),
        "time_created": row.get("timeCreated"),
        "workout_phrase": row.get("workoutPhrase"),
        "steps": [
            {
                "step_index": step.get("stepIndex"),
                "name": step.get("name"),
                "intensity": step.get("intensity"),
                "duration_type": step.get("durationType"),
                "duration_value": step.get("durationValue"),
                "target_type": step.get("targetType"),
                "target_value": step.get("targetValue"),
                "target_value_low": step.get("targetValueLow"),
                "target_value_high": step.get("targetValueHigh"),
            }
            for step in steps
            if isinstance(step, dict)
        ],
        "kind": "planned_steps",
    }


def zip_fit_report(content: bytes) -> dict[str, Any]:
    is_zip = content[:2] == b"PK"
    has_fit = b".fit" in content.lower() or b".FIT" in content
    return {
        "byte_length": len(content),
        "zip_signature": is_zip,
        "fit_name_present": bool(has_fit),
        "stored": False,
    }


def _iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    return value.astimezone(timezone.utc).isoformat()
