"""Felles tjeneste for temperatur- og terrengjustering.

Tjenesten gjenbruker temperaturmodellen, stigningsmodellen og den kombinerte
justeringen. Den skriver ikke over observerte aktivitetsdata.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

from sqlalchemy.orm import Session

from ...database.models.activity import Activity
from ..combined_hr_adjustment_service import REFERENCE_GRADE_PCT, qualify_grade_model
from ..grade_hr_model_service import MODEL_VERSION as GRADE_MODEL_VERSION
from ..grade_hr_model_service import grade_hr_model
from ..segment_hr_trend_service import load_segment_observations
from ..temperature_hr_adjustment_service import REFERENCE_TEMPERATURE_C, qualify_model, validate_temperature_model
from ..temperature_hr_model_service import MODEL_VERSION as TEMPERATURE_MODEL_VERSION
from ..temperature_hr_model_service import _eligible, model_bounds, temperature_hr_model
from ..temperature_quality import SOURCE_EXTERNAL_WEATHER
from ..temperature_quality import assess_temperature
from ..weather.weather_alignment_service import align_temperature
from ..weather.weather_quality_service import weather_diagnostics
from .adjustment_math import (
    adjusted_heart_rate,
    grade_effect_bpm,
    identification_status,
    shapley_contributions,
    temperature_effect_bpm,
)
from .adjustment_observation_service import coverage_report
from .adjustment_quality import confidence_label, domain_reasons, joint_cell_supported, quality_payload
from .adjustment_registry import get_cached_overview, remember_overview
from .adjustment_validation import validation_report

MIN_TEMPERATURE_DAYS = 40
MIN_GRADE_DAYS = 30
MIN_COMBINED_DAYS = 60


def _best_speed(model: dict[str, Any]) -> Optional[dict[str, Any]]:
    speeds = model.get("speeds") or []
    ranked = sorted(speeds, key=lambda item: item.get("matched_pair_count") or item.get("activity_count") or 0, reverse=True)
    return ranked[0] if ranked else None


def _status_from_existing(qualified: bool, pair_count: int, day_count: int, minimum_days: int) -> str:
    if day_count < minimum_days or pair_count <= 0:
        return "INSUFFICIENT_DATA"
    if qualified:
        return "VALIDATED"
    return "DIAGNOSTIC_ONLY"


def _activation_status(status: str, coefficient: Optional[float], low: Optional[float], high: Optional[float]) -> str:
    """VALIDATED blir ACTIVE først når koeffisient og gyldighetsområde finnes."""
    if status != "VALIDATED":
        return status
    if coefficient is None or low is None or high is None:
        return "VALIDATED"
    return "ACTIVE"


def build_snapshot(db: Session, day: Optional[date] = None) -> dict[str, Any]:
    reference_day = day or date.today()
    temperature = temperature_hr_model(db, reference_day, 24)
    grade = grade_hr_model(db, reference_day, 24)
    coverage = coverage_report(db, include_fit=False)
    temp_speed = _best_speed(temperature) or {}
    grade_speed = _best_speed(grade) or {}
    qualification = qualify_model(temp_speed) if temp_speed else {"qualified": False, "reasons": ["INSUFFICIENT_PAIRS"], "status": "INSUFFICIENT_PAIRS"}
    temp_validation = {"status": "VALIDATION_INSUFFICIENT_DATA"}
    if qualification.get("qualified") and temp_speed.get("target_speed_kmh") is not None:
        bounds = model_bounds(reference_day, 24)
        loaded = load_segment_observations(db, reference_day, bounds["start"], bounds["end"])
        rows = [
            row
            for row in loaded.get("observations") or []
            if row.get("target_speed_kmh") == temp_speed.get("target_speed_kmh") and _eligible(row, SOURCE_EXTERNAL_WEATHER)
        ]
        temp_validation = validate_temperature_model(rows)
    grade_qualification = qualify_grade_model(grade_speed, {"validation_status": grade_speed.get("validation_status") or "VALIDATION_INSUFFICIENT_DATA"})
    temp_validated = bool(qualification.get("qualified")) and temp_validation.get("status") == "VALIDATION_PASSED"
    grade_validated = bool(grade_qualification.get("qualified")) and grade_speed.get("validation_status") == "VALIDATION_PASSED"
    temp_status = _status_from_existing(
        temp_validated,
        int(temp_speed.get("matched_pair_count") or 0),
        int(coverage["activity_days"]),
        MIN_TEMPERATURE_DAYS,
    )
    grade_pairs = int(grade_speed.get("matched_pair_count") or grade_speed.get("activity_count") or 0)
    grade_status = _status_from_existing(
        grade_validated,
        grade_pairs,
        int(coverage["activity_days"]),
        MIN_GRADE_DAYS,
    )
    if coverage["steady_segments"] == 0:
        temp_status = "INSUFFICIENT_DATA"
        grade_status = "INSUFFICIENT_DATA"
    if coverage["with_documented_weather_source"] == 0 and temp_status == "VALIDATED":
        temp_status = "DIAGNOSTIC_ONLY"
    temp_status = _activation_status(
        temp_status,
        temp_speed.get("coefficient_bpm_per_c"),
        temp_speed.get("observed_temperature_min"),
        temp_speed.get("observed_temperature_max"),
    )
    grade_status = _activation_status(
        grade_status,
        grade_speed.get("coefficient_bpm_per_pct")
        or grade_speed.get("coefficient_bpm_per_grade_pct")
        or grade_speed.get("grade_coefficient"),
        grade_speed.get("observed_grade_min"),
        grade_speed.get("observed_grade_max"),
    )
    if temp_status != "ACTIVE" or grade_status != "ACTIVE":
        if temp_status == "INSUFFICIENT_DATA" and grade_status == "INSUFFICIENT_DATA":
            combined_status = "INSUFFICIENT_DATA"
        elif temp_status in {"VALIDATED", "ACTIVE"} and grade_status in {"VALIDATED", "ACTIVE"}:
            combined_status = "VALIDATED"
        else:
            combined_status = "DIAGNOSTIC_ONLY"
    else:
        combined_status = "ACTIVE"
    snapshot = {
        "model_version": f"{TEMPERATURE_MODEL_VERSION}+{GRADE_MODEL_VERSION}",
        "reference_temperature_c": REFERENCE_TEMPERATURE_C,
        "reference_grade_pct": REFERENCE_GRADE_PCT,
        "temperature_status": temp_status,
        "grade_status": grade_status,
        "combined_status": combined_status,
        "temperature_model": {
            "version": temperature.get("model_version"),
            "usable_activities": temperature.get("activities_with_usable_segments"),
            "best_speed": temp_speed,
            "qualification": qualification,
            "validation": temp_validation,
        },
        "grade_model": {
            "version": grade.get("model_version"),
            "usable_activities": grade.get("available_activity_count"),
            "best_speed": grade_speed,
            "qualification": grade_qualification,
            "validation_status": grade_speed.get("validation_status"),
        },
        "coverage": coverage,
        "weather": weather_diagnostics(db),
        "equivalent_pace_status": "UNAVAILABLE",
        "mechanical_gap": "Garmin eller Minetti-basert grade adjusted speed er en separat mekanisk modell.",
        "updated_for": reference_day.isoformat(),
        "confidence": confidence_label(int(coverage["activity_days"]), False),
    }
    snapshot["validation"] = validation_report(snapshot)
    return snapshot


def overview(db: Session) -> dict[str, Any]:
    cached = get_cached_overview()
    snapshot = cached or build_snapshot(db)
    if cached is None:
        remember_overview(snapshot)
    return {
        "observed_preserved": True,
        "model_version": snapshot["model_version"],
        "model_status": snapshot["combined_status"],
        "temperature_status": snapshot["temperature_status"],
        "grade_status": snapshot["grade_status"],
        "combined_status": snapshot["combined_status"],
        "reference_temperature_c": snapshot["reference_temperature_c"],
        "reference_grade_pct": snapshot["reference_grade_pct"],
        "coverage": snapshot["coverage"],
        "weather": snapshot["weather"],
        "equivalent_pace_status": snapshot["equivalent_pace_status"],
        "mechanical_gap": snapshot["mechanical_gap"],
        "warnings": _warnings(snapshot),
        "cached": cached is not None,
        "updated_for": snapshot.get("updated_for"),
        "confidence": snapshot.get("confidence"),
        "temperature_profile": _profile(snapshot, "temperature"),
        "grade_profile": _profile(snapshot, "grade"),
        "quality": quality_payload(snapshot["combined_status"], int(snapshot["coverage"]["activity_days"]), False),
    }


def _profile(snapshot: dict[str, Any], kind: str) -> dict[str, Any]:
    status = snapshot["temperature_status"] if kind == "temperature" else snapshot["grade_status"]
    return {
        "model_status": status,
        "curve_available": status == "ACTIVE",
        "message": None if status == "ACTIVE" else "For få sammenlignbare observasjoner til å beregne et pålitelig estimat.",
        "coverage": snapshot["coverage"],
    }


def _warnings(snapshot: dict[str, Any]) -> list[str]:
    warnings = []
    coverage = snapshot["coverage"]
    if coverage["steady_segments"] == 0:
        warnings.append("Ingen lagrede stabile løpssegmenter. Modellene kan ikke trenes på dette grunnlaget.")
    if coverage["with_documented_weather_source"] == 0:
        warnings.append("Temperaturkilden er ikke dokumentert som Frost eller MET. Temperaturjustering aktiveres ikke.")
    if coverage.get("with_activity_reported_temperature"):
        warnings.append("Aktivitetstemperatur er aktivitetsrapportert. FIT-temperatur blandes ikke inn.")
    paired = coverage.get("paired_activity_and_fit_temperature") or {}
    if paired.get("median_abs_difference_c", 0) >= 3:
        warnings.append("Aktivitetstemperatur og FIT-temperatur avviker systematisk og blandes ikke.")
    if snapshot["temperature_status"] != "ACTIVE":
        warnings.append("Temperaturjustering er ikke aktiv. Observerte verdier vises uendret.")
    if snapshot["grade_status"] != "ACTIVE":
        warnings.append("Terrengjustering er ikke aktiv. Observerte verdier vises uendret.")
    if snapshot["combined_status"] != "ACTIVE":
        warnings.append("Kombinert justering er ikke aktiv. Observerte verdier vises uendret.")
    return warnings


def _usable(status: str) -> bool:
    return status == "ACTIVE"


def activity_adjustment(
    db: Session,
    activity_id: str,
    reference_temperature_c: float = REFERENCE_TEMPERATURE_C,
    adjustment_type: str = "combined",
    snapshot: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    activity = db.query(Activity).filter(Activity.activity_id == str(activity_id)).first()
    if activity is None:
        return {"error": "Aktiviteten finnes ikke."}
    assessed = assess_temperature(
        activity_temperature=activity.temperature,
        weather_condition=activity.weather_condition,
        weather_source=getattr(activity, "weather_source", None),
    )
    snapshot = snapshot or get_cached_overview() or build_snapshot(db)
    reasons: list[str] = []
    temperature_c = activity.temperature if activity.temperature is not None else assessed.get("temperature_c")
    source = assessed.get("activity_temperature_source") or assessed.get("temperature_source")
    grade_pct = None
    if activity.distance and activity.total_ascent is not None and activity.distance > 0:
        grade_pct = 100.0 * float(activity.total_ascent) / float(activity.distance)
    observed_hr = activity.average_heart_rate
    if observed_hr is None:
        reasons.append("MISSING_HEART_RATE")

    temp_speed = (snapshot.get("temperature_model") or {}).get("best_speed") or {}
    grade_speed = (snapshot.get("grade_model") or {}).get("best_speed") or {}
    temp_coef = temp_speed.get("coefficient_bpm_per_c")
    grade_coef = (
        grade_speed.get("coefficient_bpm_per_pct")
        or grade_speed.get("coefficient_bpm_per_grade_pct")
        or grade_speed.get("grade_coefficient")
    )
    wanted = adjustment_type if adjustment_type in {"temperature", "grade", "combined"} else "combined"
    use_temp = wanted in {"temperature", "combined"}
    use_grade = wanted in {"grade", "combined"}

    if use_temp:
        if temperature_c is None:
            reasons.append("MISSING_TEMPERATURE")
        if source != "EXTERNAL_WEATHER":
            reasons.append("UNDOCUMENTED_TEMPERATURE_SOURCE")
        if not _usable(snapshot.get("temperature_status") or ""):
            reasons.append("TEMPERATURE_MODEL_NOT_ACTIVE")
        if temp_coef is None:
            reasons.append("MISSING_TEMPERATURE_COEFFICIENT")
        low = temp_speed.get("observed_temperature_min")
        high = temp_speed.get("observed_temperature_max")
        if temperature_c is not None and low is not None and high is not None and not (low <= temperature_c <= high):
            reasons.append("TEMPERATURE_OUTSIDE_VALID_DOMAIN")
        if low is not None and high is not None and not (low <= reference_temperature_c <= high):
            reasons.append("REFERENCE_OUTSIDE_VALID_DOMAIN")
    if use_grade:
        if grade_pct is None:
            reasons.append("MISSING_ELEVATION")
        if not _usable(snapshot.get("grade_status") or ""):
            reasons.append("GRADE_MODEL_NOT_ACTIVE")
        if grade_coef is None:
            reasons.append("MISSING_GRADE_COEFFICIENT")
        glow = grade_speed.get("observed_grade_min")
        ghigh = grade_speed.get("observed_grade_max")
        if grade_pct is not None and glow is not None and ghigh is not None and not (glow <= grade_pct <= ghigh):
            reasons.append("GRADE_OUTSIDE_VALID_DOMAIN")

    adjusted = None
    amount = None
    applied = "none"
    coverage = 0.0
    if observed_hr is not None and not reasons:
        temp_effect = 0.0
        grade_effect = 0.0
        if use_temp:
            temp_effect = temperature_effect_bpm(float(temp_coef), float(temperature_c), reference_temperature_c)
        if use_grade:
            grade_effect = grade_effect_bpm(float(grade_coef), float(grade_pct), REFERENCE_GRADE_PCT)
        amount = temp_effect + grade_effect
        adjusted = adjusted_heart_rate(float(observed_hr), amount)
        applied = wanted
        coverage = 1.0
        reasons = []

    status_for_type = {
        "temperature": snapshot.get("temperature_status"),
        "grade": snapshot.get("grade_status"),
        "combined": snapshot.get("combined_status"),
    }[wanted]
    return {
        "activity_id": activity.activity_id,
        "observed_value": observed_hr,
        "adjusted_value": adjusted,
        "adjustment_amount": amount,
        "adjustment_type": applied,
        "requested_adjustment_type": wanted,
        "reference_temperature_c": reference_temperature_c,
        "reference_grade_pct": REFERENCE_GRADE_PCT,
        "model_version": snapshot["model_version"],
        "model_status": status_for_type,
        "temperature_status": snapshot.get("temperature_status"),
        "grade_status": snapshot.get("grade_status"),
        "combined_status": snapshot.get("combined_status"),
        "confidence": "MODERATE" if adjusted is not None else "INSUFFICIENT",
        "coverage": coverage,
        "valid_domain": None if adjusted is None else {"temperature_c": temperature_c, "grade_pct": grade_pct},
        "warnings": _warnings(snapshot),
        "exclusion_reasons": reasons,
        "temperature": {
            **assessed,
            **align_temperature(activity.temperature),
            "temperature_value": temperature_c,
            "observation_timestamp": activity.start_time.isoformat() if activity.start_time else None,
            "distance_to_weather_station": None,
            "weather_resolution": "activity_level" if activity.temperature is not None else "missing",
        },
        "observed_pace_s_per_km": activity.average_pace,
        "adjusted_pace_s_per_km": None,
        "observed_unchanged": True,
        "personal_records_unchanged": True,
    }


def batch_activity_adjustments(
    db: Session,
    activity_ids: list[str],
    *,
    adjustment_type: str = "combined",
    reference_temperature_c: float = REFERENCE_TEMPERATURE_C,
) -> dict[str, Any]:
    snapshot = get_cached_overview() or build_snapshot(db)
    results = []
    for activity_id in activity_ids:
        payload = activity_adjustment(
            db,
            str(activity_id),
            reference_temperature_c,
            adjustment_type=adjustment_type,
            snapshot=snapshot,
        )
        if payload.get("error"):
            results.append({
                "activity_id": str(activity_id),
                "error": payload["error"],
                "adjusted_value": None,
                "exclusion_reasons": ["NOT_FOUND"],
            })
        else:
            results.append(payload)
    return {
        "adjustment_type": adjustment_type,
        "reference_temperature_c": reference_temperature_c,
        "model_version": snapshot.get("model_version"),
        "results": results,
    }


def simulate(
    db: Session,
    speed_kmh: float,
    temperature_c: float,
    grade_pct: float,
    reference_temperature_c: float = REFERENCE_TEMPERATURE_C,
) -> dict[str, Any]:
    snapshot = get_cached_overview() or build_snapshot(db)
    supported = snapshot["temperature_status"] == "VALIDATED" and snapshot["grade_status"] == "VALIDATED"
    temp_band = "<10" if temperature_c < 10 else "<15" if temperature_c < 15 else "<20" if temperature_c < 20 else "<25" if temperature_c < 25 else ">=25"
    speed_band = "<10" if speed_kmh < 10 else "<11" if speed_kmh < 11 else "<12" if speed_kmh < 12 else "<13" if speed_kmh < 13 else "<14" if speed_kmh < 14 else ">=14"
    joint = joint_cell_supported(snapshot["coverage"].get("temperature_speed_activities") or {}, f"{temp_band}|{speed_band}")
    unavailable = {
        "available": False,
        "message": "For få sammenlignbare observasjoner til å beregne et pålitelig estimat.",
        "model_status": snapshot["combined_status"],
        "speed_kmh": speed_kmh,
        "temperature_c": temperature_c,
        "grade_pct": grade_pct,
        "reference_temperature_c": reference_temperature_c,
        "observed_preserved": True,
        "joint_support": joint,
    }
    if not supported:
        return unavailable
    temp_speed = snapshot["temperature_model"]["best_speed"]
    grade_speed = snapshot["grade_model"]["best_speed"]
    temp_coef = temp_speed.get("coefficient_bpm_per_c")
    grade_coef = grade_speed.get("coefficient_bpm_per_pct") or grade_speed.get("grade_coefficient")
    domain = domain_reasons(
        speed_kmh=speed_kmh,
        temperature_c=temperature_c,
        grade_pct=grade_pct,
        speed_range=(temp_speed.get("observed_speed_min"), temp_speed.get("observed_speed_max")),
        temperature_range=(temp_speed.get("observed_temperature_min"), temp_speed.get("observed_temperature_max")),
        grade_range=(grade_speed.get("observed_grade_min"), grade_speed.get("observed_grade_max")),
    )
    if temp_coef is None or grade_coef is None or domain or not joint:
        unavailable["exclusion_reasons"] = domain or ["MISSING_JOINT_SUPPORT"]
        return unavailable
    f00 = 0.0
    f10 = temperature_effect_bpm(temp_coef, temperature_c, reference_temperature_c)
    f01 = grade_effect_bpm(grade_coef, grade_pct)
    f11 = f10 + f01
    parts = shapley_contributions(f00, f10, f01, f11)
    return {
        "available": True,
        "temperature_effect_bpm": parts["temperature_bpm"],
        "grade_effect_bpm": parts["grade_bpm"],
        "combined_effect_bpm": parts["combined_bpm"],
        "reference_temperature_c": reference_temperature_c,
        "model_version": snapshot["model_version"],
    }


def apply_known_adjustment(observed_hr: float, temperature_c: float, coefficient: float, reference_c: float = 10.0) -> dict[str, float]:
    effect = temperature_effect_bpm(coefficient, temperature_c, reference_c)
    return {
        "observed_hr": observed_hr,
        "temperature_effect_bpm": effect,
        "adjusted_hr": adjusted_heart_rate(observed_hr, effect),
    }


def season_identification(temperatures: list[float], days: list[float]) -> str:
    return identification_status(temperatures, days)


def validation(db: Session) -> dict[str, Any]:
    snapshot = get_cached_overview() or build_snapshot(db)
    payload = validation_report(snapshot)
    payload["warnings"] = _warnings(snapshot)
    return payload
