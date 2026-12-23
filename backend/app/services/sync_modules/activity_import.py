"""Validering og normalisering av aktivitetslisten før skriving til databasen."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from ..activity_field_extraction import (
    extract_activity_list_fields,
    extract_garmin_weather_fields,
    extract_vo2_max_precise,
)
from ..activity_metric_backfill import (
    derive_average_pace_sec_per_km,
    derive_total_steps,
    normalize_garmin_average_pace,
)
from ..activity_time import activity_time_basis, garmin_local_date, parse_activity_start_from_json
from ..garmin_client import GarminActivityResponseError, garmin_activity_id


@dataclass(frozen=True)
class ImportRow:
    activity_id: str
    start: datetime
    local_day: date
    time_basis: dict[str, Any]
    data: dict[str, Any]

    @property
    def source_key(self) -> str:
        return f"activity_source:{self.activity_id}"

    @classmethod
    def parse(cls, data: dict) -> ImportRow:
        if not isinstance(data, dict) or not isinstance(data.get("activityType") or {}, dict):
            raise GarminActivityResponseError("Ugyldig aktivitetsrad")
        activity_id = garmin_activity_id(data)
        try:
            start = parse_activity_start_from_json(data)
            local_day = garmin_local_date(data, start)
            basis = activity_time_basis(data, start)
        except (ValueError, TypeError, OverflowError, OSError) as exc:
            raise GarminActivityResponseError("Ugyldig starttid i aktivitetslisten") from exc
        return cls(activity_id, start, local_day, basis, data)

    def fields(self, type_id: int | None) -> dict[str, Any]:
        """Én felles feltmapping for duplikater, nye og oppdaterte aktiviteter."""
        from ..training_effect_values import (
            extract_explicit_epoc,
            extract_garmin_training_load,
            parse_training_effect,
        )

        raw = self.data
        pace = normalize_garmin_average_pace(raw.get("averagePace"))
        speed = raw.get("averageSpeed")
        if not speed or speed <= 0:
            speed = 1000.0 / pace if pace else None
        if pace is None:
            pace = derive_average_pace_sec_per_km(
                average_speed=speed, distance_m=raw.get("distance"), duration_s=raw.get("duration")
            )
        fields = extract_activity_list_fields(raw)
        if fields["total_steps"] is None:
            fields["total_steps"] = derive_total_steps(
                distance_m=raw.get("distance"),
                average_speed_mps=speed,
                average_running_cadence_spm=raw.get("averageRunningCadenceInStepsPerMinute"),
            )

        def first(*keys: str) -> Any:
            return next((raw[key] for key in keys if raw.get(key) is not None), None)

        return {
            **fields,
            **extract_garmin_weather_fields(raw),
            "activity_name": raw.get("activityName"),
            "start_time": self.start.replace(tzinfo=None),
            "local_start_date": self.local_day,
            "distance": raw.get("distance"),
            "duration": raw.get("duration"),
            "calories": raw.get("calories"),
            "vo2_max": raw.get("vO2MaxValue"),
            "vo2_max_precise": extract_vo2_max_precise(raw),
            "average_heart_rate": raw.get("averageHR"),
            "max_heart_rate": raw.get("maxHR"),
            "min_heart_rate": raw.get("minHR"),
            "average_speed": speed,
            "average_moving_speed": raw.get("averageMovingSpeed"),
            "avg_grade_adjusted_speed": raw.get("avgGradeAdjustedSpeed"),
            "average_pace": pace,
            "activity_type_id": type_id,
            "average_running_cadence": raw.get("averageRunningCadenceInStepsPerMinute"),
            "total_training_effect": parse_training_effect(first("aerobicTrainingEffect")),
            "total_anaerobic_training_effect": parse_training_effect(first("anaerobicTrainingEffect")),
            "training_effect_label": raw.get("trainingEffectLabel"),
            "aerobic_training_effect_message": raw.get("aerobicTrainingEffectMessage"),
            "anaerobic_training_effect_message": raw.get("anaerobicTrainingEffectMessage"),
            "epoc": extract_explicit_epoc(raw),
            "garmin_training_load": extract_garmin_training_load(raw),
            "original_tss": first("trainingStressScore", "tss"),
            "intensity_factor": raw.get("intensityFactor"),
            "lactate_threshold_heart_rate": raw.get("lactateThresholdHeartRate"),
            "lactate_threshold_speed": raw.get("lactateThresholdSpeed"),
            "total_ascent": first("elevationGain", "totalElevationGain", "elevationGainMeters"),
            "total_descent": first("elevationLoss", "totalElevationLoss", "elevationLossMeters"),
        }


def ordered_rows(raw: list[dict]) -> list[ImportRow]:
    """Valider alle radene før første commit, også når klienten er injisert."""
    if not isinstance(raw, list):
        raise GarminActivityResponseError("Aktivitetslisten er ikke en liste")
    rows = {}
    for item in raw:
        row = ImportRow.parse(item)
        rows[row.activity_id] = row
    return sorted(rows.values(), key=lambda row: (row.local_day, row.start, int(row.activity_id)))
