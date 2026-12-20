"""Valgfri standardisering av puls før fart ved samme puls grupperes.

Observert hastighet endres ikke. Pulsen standardiseres med eksisterende
temperatur- og stigningsmodeller, og segmentene grupperes deretter etter
standardisert puls. Ingen interpolasjon mellom hastighetsmodeller.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from statistics import median
from typing import Any, Optional

from sqlalchemy.orm import Session

from .combined_hr_adjustment_service import (
    MAX_ABS_COMBINED_ADJUSTMENT_BPM,
    MAX_ABS_GRADE_ADJUSTMENT_BPM,
    REFERENCE_GRADE_PCT,
    _grade_gates,
    _loaded_in_window,
    activity_observations_from_segments,
    grade_segment_adjustment,
    history_segments,
    validate_combined_models,
)
from .comparable_session_service import format_pace_min_per_km
from .grade_hr_model_service import grade_hr_model_from_loaded, qualify_segments
from .segment_hr_history_service import SUMMARY_MONTHS, _month_keys, _percentile, history_bounds
from .segment_hr_trend_service import (
    QUALITY_LOW_MIN,
    SPEED_TOLERANCE_KMH,
    TARGET_SPEEDS_KMH,
    _downgrade,
    _mad,
    _quality_from_count,
    _speed_bucket,
    load_stored_segment_rows,
)
from .segment_speed_at_hr_service import (
    HR_TOLERANCE_BPM,
    SMALL_SPEED_CHANGE_KMH,
    SYSTEMATIC_HR_DIFF_BPM,
    TARGET_HEART_RATES_BPM,
    _heart_rate_bucket,
    _kmh_to_mps,
    _nb,
    _segment_usable,
    pace_seconds_from_kmh,
    segment_speed_at_hr,
)
from .temperature_hr_adjustment_service import (
    MAX_ABS_ADJUSTMENT_BPM,
    REFERENCE_TEMPERATURE_C,
    observation_adjustment,
    qualify_model,
    validate_temperature_model,
)
from .temperature_hr_model_service import (
    DEFAULT_MODEL_MONTHS,
    _eligible,
    model_bounds,
    temperature_hr_model_from_loaded,
)
from .temperature_quality import SOURCE_EXTERNAL_WEATHER, assess_temperature, finite_temperature

ADJUSTMENT_MODES = ("observed", "temperature", "combined")
ADJUSTMENT_MODEL_MONTHS = DEFAULT_MODEL_MONTHS
MIN_MONTH_STANDARDIZED_ACTIVITIES = 3
MIN_COVERAGE_PCT = 60.0
SPEED_SELECTION_MEDIAN_DIFF_KMH = 0.5
COVERAGE_PERIOD_DIFF_PCT = 20.0

STANDARDIZATION_METHOD = (
    "Pulsen standardiseres per segment med den eksisterende hastighetsmodellen som segmentets målte fart faktisk tilhører. "
    "Deretter grupperes segmentets opprinnelige hastighet etter standardisert puls. "
    "Hastigheten konverteres ikke fra pulsforskjellen, og koeffisienter interpoleres ikke mellom hastigheter."
)
STANDARDIZATION_LIMITATIONS = (
    "Standardisert fart er en retrospektiv modellbasert analyse, ikke en direkte måling av fysisk kapasitet. "
    "Bare segmenter innenfor en dokumentert hastighetsmodell kan standardiseres. "
    "Manglende modellgrunnlag, lav dekning eller skjev hastighetsfordeling skjuler de standardiserte estimatene. "
    "Analysen gir ingen treningsanbefaling."
)

QUALITY_FAILURES = {
    "INSUFFICIENT_PAIRS",
    "MODEL_QUALITY",
    "UNCERTAIN_ASSOCIATION",
    "BOOTSTRAP_INCLUDES_ZERO",
    "LIMITED_TEMPERATURE_SPAN",
    "SENSITIVITY_UNSTABLE",
    "VALIDATION_INSUFFICIENT_DATA",
    "VALIDATION_NO_IMPROVEMENT",
    "INSUFFICIENT_GRADE_PAIRS",
    "COMBINED_VALIDATION_INSUFFICIENT_DATA",
    "COMBINED_VALIDATION_NO_IMPROVEMENT",
    "SINGLE_MODEL_PREFERRED",
}


def resolve_speed_adjustment_mode(adjustment_mode: Optional[str]) -> str:
    if adjustment_mode in (None, "", "observed"):
        return "observed"
    if adjustment_mode in {"temperature", "combined"}:
        return adjustment_mode
    raise ValueError("adjustment_mode må være observed, temperature eller combined")


def _speed_model_target(speed_mps: float) -> tuple[Optional[float], Optional[str]]:
    bucket = _speed_bucket(speed_mps)
    if bucket is not None:
        return bucket, None
    speed = float(speed_mps) * 3.6
    low = TARGET_SPEEDS_KMH[0] - SPEED_TOLERANCE_KMH
    high = TARGET_SPEEDS_KMH[-1] + SPEED_TOLERANCE_KMH
    if speed < low - 1e-9 or speed > high + 1e-9:
        return None, "NO_SPEED_MODEL"
    return None, "SPEED_OUTSIDE_MODEL_SUPPORT"


def _quality_reason(status: Optional[str], fallback: str) -> str:
    if status in QUALITY_FAILURES:
        return "INSUFFICIENT_MODEL_QUALITY"
    return fallback


def _map_temperature_reason(reason: Optional[str]) -> Optional[str]:
    if reason is None:
        return None
    if reason == "MISSING_TEMPERATURE":
        return "MISSING_TEMPERATURE"
    if reason == "CORRECTION_OUT_OF_RANGE":
        return "CORRECTION_OUT_OF_RANGE"
    if reason in QUALITY_FAILURES or reason == "MODEL_QUALITY":
        return "INSUFFICIENT_MODEL_QUALITY"
    return "TEMPERATURE_MODEL_UNAVAILABLE"


def _map_grade_reason(reason: Optional[str]) -> Optional[str]:
    if reason is None:
        return None
    if reason in {"GRADE_CORRECTION_OUT_OF_RANGE", "COMBINED_CORRECTION_OUT_OF_RANGE"}:
        return "CORRECTION_OUT_OF_RANGE"
    if reason in QUALITY_FAILURES:
        return "INSUFFICIENT_MODEL_QUALITY"
    return "GRADE_MODEL_UNAVAILABLE"


def _month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def _usable_segments(loaded: dict[str, Any], start: date, end: date) -> list[dict[str, Any]]:
    rows = []
    for row in loaded["segments"]:
        activity_id = str(row.activity_id)
        local_day = loaded["local_day_by_activity"].get(activity_id)
        if local_day is None or activity_id not in loaded["current_ids"]:
            continue
        if local_day < start or local_day > end or not _segment_usable(row):
            continue
        rows.append(
            {
                "activity_id": activity_id,
                "local_day": local_day,
                "segment_index": int(row.segment_index),
                "speed_kmh": float(row.mean_speed_mps) * 3.6,
                "speed_mps": float(row.mean_speed_mps),
                "heart_rate": float(row.mean_heart_rate),
                "grade_pct": float(row.mean_grade_pct),
                "duration_seconds": float(row.duration_seconds or 0.0),
                "row": row,
            }
        )
    return rows


def _activity_temperature(loaded: dict[str, Any], activity_id: str, segments: list[dict[str, Any]]) -> dict[str, Any]:
    temps = [finite_temperature(item["row"].mean_temperature) for item in segments]
    fit_temperature = float(median([value for value in temps if value is not None])) if any(value is not None for value in temps) else None
    return assess_temperature(
        fit_temperature,
        loaded["activity_temperature_by_id"].get(activity_id),
        loaded["weather_condition_by_id"].get(activity_id),
        loaded["weather_source_by_id"].get(activity_id),
    )


def _build_speed_gates(model_loaded: dict[str, Any], day: date, mode: str) -> dict[float, dict[str, Any]]:
    bounds = model_bounds(day, ADJUSTMENT_MODEL_MONTHS)
    windowed = _loaded_in_window(model_loaded, bounds["start"], bounds["end"])
    model_segments = history_segments(windowed, bounds["start"], bounds["end"])
    observations = activity_observations_from_segments(windowed, model_segments)
    temperature_model = temperature_hr_model_from_loaded(
        {
            "observations": [{key: value for key, value in row.items() if key != "segment_rows"} for row in observations],
            "current_hash": windowed["current_hash"],
            "relevant_count": windowed["relevant_count"],
            "usable_ids": {row["activity_id"] for row in observations},
        },
        day,
        ADJUSTMENT_MODEL_MONTHS,
    )
    grade_model = grade_hr_model_from_loaded(windowed, day, ADJUSTMENT_MODEL_MONTHS) if mode == "combined" else None
    grade_qualified = qualify_segments(windowed) if mode == "combined" else None
    temperature_by_speed = {item["target_speed_kmh"]: item for item in temperature_model["speeds"]}
    grade_by_speed = {item["target_speed_kmh"]: item for item in (grade_model or {}).get("speeds", [])}
    gates = {}
    for target in TARGET_SPEEDS_KMH:
        summary = temperature_by_speed[target]
        qualification = qualify_model(summary)
        temp_rows = [
            {key: value for key, value in row.items() if key != "segment_rows"}
            for row in observations
            if row["target_speed_kmh"] == target and _eligible(row, SOURCE_EXTERNAL_WEATHER)
        ]
        validation = (
            validate_temperature_model(temp_rows)
            if qualification["qualified"]
            else {"status": "VALIDATION_INSUFFICIENT_DATA"}
        )
        temp_qualified = qualification["qualified"] and validation.get("status") == "VALIDATION_PASSED"
        temp_status = "ADJUSTED" if temp_qualified else (
            qualification["status"] if not qualification["qualified"] else validation.get("status")
        )
        gate = {
            "target_speed_kmh": target,
            "temperature_qualified": temp_qualified,
            "temperature_status": temp_status,
            "temperature_summary": summary,
            "temperature_coefficient_bpm_per_c": summary.get("coefficient_bpm_per_c"),
            "temperature_pair_count": summary.get("matched_pair_count"),
            "temperature_quality": summary.get("quality"),
            "qualified": temp_qualified,
            "status": temp_status,
        }
        if mode == "combined":
            speed_grade = grade_by_speed.get(target) or {}
            model_grade_segments = [
                row for row in (grade_qualified or {}).get("qualified", []) if row["target_speed_kmh"] == target
            ]
            grade_gates = _grade_gates(speed_grade, model_grade_segments)
            speed_observations = [row for row in observations if row["target_speed_kmh"] == target]
            combined_validation = validate_combined_models(speed_observations, model_grade_segments)
            grade_ok = any(item["qualified"] for item in grade_gates.values())
            combined_ok = (
                temp_qualified
                and grade_ok
                and combined_validation["validation_status"] == "COMBINED_VALIDATION_PASSED"
            )
            if not temp_qualified:
                status = _quality_reason(temp_status, "TEMPERATURE_MODEL_UNAVAILABLE")
            elif not grade_ok:
                status = "GRADE_MODEL_UNAVAILABLE"
            elif combined_validation["validation_status"] != "COMBINED_VALIDATION_PASSED":
                status = "INSUFFICIENT_MODEL_QUALITY"
            else:
                status = "ADJUSTED"
            gate.update(
                {
                    "qualified": combined_ok,
                    "status": status,
                    "grade_qualified": grade_ok,
                    "grade_gates": grade_gates,
                    "grade_model": speed_grade,
                    "grade_coefficient_bpm_per_grade_pct": (speed_grade.get("combined") or {}).get(
                        "coefficient_bpm_per_grade_pct"
                    ),
                    "grade_pair_count": (speed_grade.get("combined") or {}).get("matched_pair_count"),
                    "combined_validation": combined_validation,
                }
            )
        gates[target] = gate
    return {
        "gates": gates,
        "temperature_model": temperature_model,
        "grade_model": grade_model,
        "bounds": bounds,
    }


def _standardize_segment(
    segment: dict[str, Any],
    temperature: dict[str, Any],
    gates: dict[float, dict[str, Any]],
    mode: str,
    model_start: date,
    model_end: date,
) -> dict[str, Any]:
    observed_speed = segment["speed_kmh"]
    observed_hr = segment["heart_rate"]
    result = {
        "observed_speed_kmh": observed_speed,
        "observed_hr": observed_hr,
        "standardized_hr": None,
        "standardized": False,
        "reason": None,
        "target_speed_kmh": None,
    }
    if segment["local_day"] < model_start or segment["local_day"] > model_end:
        result["reason"] = "OUTSIDE_MODEL_PERIOD"
        return result
    target, speed_reason = _speed_model_target(segment["speed_mps"])
    if speed_reason:
        result["reason"] = speed_reason
        return result
    result["target_speed_kmh"] = target
    gate = gates[target]
    if not gate["temperature_qualified"]:
        result["reason"] = _quality_reason(gate["temperature_status"], "TEMPERATURE_MODEL_UNAVAILABLE")
        return result
    temp_row = {
        "hr": observed_hr,
        "temperature": temperature.get("temperature_c"),
        "temperature_flags": temperature.get("temperature_flags") or [],
        "temperature_source": temperature.get("temperature_source"),
    }
    temperature_result = observation_adjustment(temp_row, gate["temperature_summary"])
    mapped = _map_temperature_reason(temperature_result["reason"])
    if mapped:
        result["reason"] = mapped
        return result
    standardized_hr = float(temperature_result["adjusted_hr"])
    if mode == "combined":
        if not gate["qualified"]:
            result["reason"] = gate["status"] if gate["status"] != "ADJUSTED" else "GRADE_MODEL_UNAVAILABLE"
            return result
        grade_result = grade_segment_adjustment(
            {"heart_rate": standardized_hr, "grade_pct": segment["grade_pct"]},
            gate["grade_model"],
            gate["grade_gates"],
        )
        grade_reason = _map_grade_reason(grade_result["reason"])
        if grade_reason:
            result["reason"] = grade_reason
            return result
        grade_effect = float(grade_result["grade_effect_bpm"])
        temp_effect = observed_hr - standardized_hr
        combined_hr = standardized_hr - grade_effect
        if abs(grade_effect) > MAX_ABS_GRADE_ADJUSTMENT_BPM + 1e-12:
            result["reason"] = "CORRECTION_OUT_OF_RANGE"
            return result
        if abs(observed_hr - combined_hr) > MAX_ABS_COMBINED_ADJUSTMENT_BPM + 1e-12:
            result["reason"] = "CORRECTION_OUT_OF_RANGE"
            return result
        if abs(temp_effect) > MAX_ABS_ADJUSTMENT_BPM + 1e-12:
            result["reason"] = "CORRECTION_OUT_OF_RANGE"
            return result
        standardized_hr = combined_hr
    result["standardized_hr"] = standardized_hr
    result["standardized"] = True
    result["observed_speed_kmh"] = observed_speed
    return result


def _activity_bucket_observations(segments: list[dict[str, Any]], hr_key: str) -> dict[tuple[str, float], dict[str, Any]]:
    grouped: dict[tuple[str, float], list[dict[str, Any]]] = defaultdict(list)
    for segment in segments:
        bucket = _heart_rate_bucket(float(segment[hr_key]))
        if bucket is None:
            continue
        grouped[(segment["activity_id"], bucket)].append(segment)
    observations = {}
    for key, rows in grouped.items():
        observations[key] = {
            "activity_id": key[0],
            "target_hr_bpm": key[1],
            "local_day": rows[0]["local_day"],
            "speed_kmh": float(median([item["observed_speed_kmh"] for item in rows])),
            "hr": float(median([item[hr_key] for item in rows])),
            "observed_hr": float(median([item["observed_hr"] for item in rows])),
            "segments": len(rows),
        }
    return observations


def _coverage(relevant_segments: list[dict[str, Any]], eligible_segments: list[dict[str, Any]]) -> dict[str, Any]:
    relevant_activities = {item["activity_id"] for item in relevant_segments}
    eligible_activities = {item["activity_id"] for item in eligible_segments}
    segment_pct = None if not relevant_segments else 100.0 * len(eligible_segments) / len(relevant_segments)
    activity_pct = None if not relevant_activities else 100.0 * len(eligible_activities) / len(relevant_activities)
    return {
        "relevant_activity_count": len(relevant_activities),
        "relevant_segment_count": len(relevant_segments),
        "eligible_activity_count": len(eligible_activities),
        "eligible_segment_count": len(eligible_segments),
        "activity_coverage_pct": activity_pct,
        "segment_coverage_pct": segment_pct,
    }


def _selection_bias(relevant: list[dict[str, Any]], eligible: list[dict[str, Any]]) -> dict[str, Any]:
    relevant_median = None if not relevant else float(median([item["speed_kmh"] for item in relevant]))
    eligible_median = None if not eligible else float(median([item["speed_kmh"] for item in eligible]))
    difference = None if relevant_median is None or eligible_median is None else eligible_median - relevant_median
    skewed = difference is not None and abs(difference) >= SPEED_SELECTION_MEDIAN_DIFF_KMH - 1e-12
    return {
        "relevant_median_speed_kmh": relevant_median,
        "eligible_median_speed_kmh": eligible_median,
        "median_speed_difference_kmh": difference,
        "selection_bias": skewed,
        "threshold_kmh": SPEED_SELECTION_MEDIAN_DIFF_KMH,
    }


def _standardized_comparison(
    target: float,
    early: list[dict[str, Any]],
    late: list[dict[str, Any]],
    early_coverage: Optional[float],
    late_coverage: Optional[float],
    selection_bias: bool,
) -> dict[str, Any]:
    previous = None if not early else float(median([item["speed_kmh"] for item in early]))
    recent = None if not late else float(median([item["speed_kmh"] for item in late]))
    previous_hr = None if not early else float(median([item["hr"] for item in early]))
    recent_hr = None if not late else float(median([item["hr"] for item in late]))
    delta = None if previous is None or recent is None else recent - previous
    delta_pct = None if delta is None or not previous else 100.0 * delta / previous
    previous_pace = pace_seconds_from_kmh(previous)
    recent_pace = pace_seconds_from_kmh(recent)
    pace_delta = None if previous_pace is None or recent_pace is None else previous_pace - recent_pace
    reasons: list[str] = []
    comparable = bool(early and late and delta is not None)
    if min(len(early), len(late)) < QUALITY_LOW_MIN:
        reasons.append("INSUFFICIENT_DATA")
        comparable = False
    if previous_hr is not None and recent_hr is not None and abs(recent_hr - previous_hr) > SYSTEMATIC_HR_DIFF_BPM + 1e-12:
        reasons.append("SYSTEMATIC_HR_DIFFERENCE")
        comparable = False
    if (
        early_coverage is not None
        and late_coverage is not None
        and abs(late_coverage - early_coverage) > COVERAGE_PERIOD_DIFF_PCT + 1e-12
    ):
        reasons.append("COVERAGE_DIFFERENCE")
        comparable = False
    if selection_bias:
        reasons.append("SPEED_SELECTION_BIAS")
        comparable = False
    quality = _quality_from_count(min(len(early), len(late)))
    if quality != "INSUFFICIENT_DATA" and reasons:
        quality = _downgrade(quality) if "INSUFFICIENT_DATA" not in reasons else "INSUFFICIENT_DATA"
    summary = None
    if comparable and quality in {"MODERATE", "GOOD"} and delta is not None and pace_delta is not None:
        hr_label = f"{target:.0f}"
        if abs(delta) < SMALL_SPEED_CHANGE_KMH:
            summary = (
                f"Ved standardisert puls omtrent {hr_label} er den målte løpsfarten omtrent uendret "
                "sammenlignet med starten av perioden."
            )
        elif delta > 0:
            summary = (
                f"Ved standardisert puls omtrent {hr_label} er den målte løpsfarten nå {_nb(delta, 1)} km/t høyere "
                f"enn i starten av perioden. Dette tilsvarer {abs(round(pace_delta))} sekunder raskere per kilometer."
            )
        else:
            summary = (
                f"Ved standardisert puls omtrent {hr_label} er den målte løpsfarten nå {_nb(abs(delta), 1)} km/t lavere "
                f"enn i starten av perioden. Dette tilsvarer {abs(round(pace_delta))} sekunder saktere per kilometer."
            )
        summary += " Dette er en retrospektiv modellbasert sammenligning, ikke en direkte måling av fysisk kapasitet."
    return {
        "previous_standardized_speed_kmh": previous,
        "recent_standardized_speed_kmh": recent,
        "delta_speed_kmh": delta,
        "delta_speed_pct": delta_pct,
        "pace_improvement_seconds_per_km": pace_delta,
        "previous_activity_count": len(early),
        "recent_activity_count": len(late),
        "previous_standardized_hr": previous_hr,
        "recent_standardized_hr": recent_hr,
        "previous_coverage_pct": early_coverage,
        "recent_coverage_pct": late_coverage,
        "quality": quality,
        "quality_reasons": reasons,
        "comparable": comparable and quality != "INSUFFICIENT_DATA",
        "summary": summary,
    }


def apply_speed_standardization(
    db: Session,
    day: date,
    months: int,
    mode: str,
    observed_payload: dict[str, Any],
) -> dict[str, Any]:
    history = history_bounds(day, months)
    model_window = model_bounds(day, ADJUSTMENT_MODEL_MONTHS)
    load_start = min(history["start"], model_window["start"])
    load_end = max(history["end"], model_window["end"])
    loaded = load_stored_segment_rows(db, day, load_start, load_end)
    model = _build_speed_gates(loaded, day, mode)
    history_segments_rows = _usable_segments(loaded, history["start"], history["end"])
    by_activity: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for segment in history_segments_rows:
        by_activity[segment["activity_id"]].append(segment)
    temperatures = {
        activity_id: _activity_temperature(loaded, activity_id, rows) for activity_id, rows in by_activity.items()
    }

    annotated = []
    exclusions: dict[str, int] = {}
    for segment in history_segments_rows:
        standardized = _standardize_segment(
            segment,
            temperatures[segment["activity_id"]],
            model["gates"],
            mode,
            model_window["start"],
            model_window["end"],
        )
        item = {**segment, **standardized}
        annotated.append(item)
        if item["reason"]:
            exclusions[item["reason"]] = exclusions.get(item["reason"], 0) + 1

    eligible = [item for item in annotated if item["standardized"]]
    bias = _selection_bias(annotated, eligible)
    overall = _coverage(annotated, eligible)
    observed_buckets = _activity_bucket_observations(
        [{**item, "observed_speed_kmh": item["speed_kmh"], "observed_hr": item["heart_rate"]} for item in annotated],
        "observed_hr",
    )
    eligible_observed = _activity_bucket_observations(eligible, "observed_hr")
    standardized_buckets = _activity_bucket_observations(eligible, "standardized_hr")

    month_keys = _month_keys(history["start"], history["end"])
    by_month_relevant: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_month_eligible: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in annotated:
        by_month_relevant[_month_key(item["local_day"])].append(item)
    for item in eligible:
        by_month_eligible[_month_key(item["local_day"])].append(item)

    series = []
    for target in TARGET_HEART_RATES_BPM:
        points = []
        for month in month_keys:
            relevant = by_month_relevant.get(month, [])
            month_eligible = by_month_eligible.get(month, [])
            coverage = _coverage(relevant, month_eligible)
            observed_rows = [
                row for row in observed_buckets.values() if row["target_hr_bpm"] == target and _month_key(row["local_day"]) == month
            ]
            eligible_rows = [
                row for row in eligible_observed.values() if row["target_hr_bpm"] == target and _month_key(row["local_day"]) == month
            ]
            standardized_rows = [
                row
                for row in standardized_buckets.values()
                if row["target_hr_bpm"] == target and _month_key(row["local_day"]) == month
            ]
            observed_segment_ids = {
                (item["activity_id"], item["segment_index"])
                for item in relevant
                if _heart_rate_bucket(item["heart_rate"]) == target
            }
            standardized_segment_ids = {
                (item["activity_id"], item["segment_index"])
                for item in month_eligible
                if _heart_rate_bucket(item["standardized_hr"]) == target
            }
            observed_activity_ids = {activity_id for activity_id, _index in observed_segment_ids}
            standardized_activity_ids = {activity_id for activity_id, _index in standardized_segment_ids}
            year = int(month[:4])
            mon = int(month[5:])
            month_start = date(year, mon, 1)
            next_month = date(year + (mon // 12), 1 if mon == 12 else mon + 1, 1)
            month_end = next_month.fromordinal(next_month.toordinal() - 1)
            outside = month_end < model_window["start"] or month_start > model_window["end"]
            show = (
                not outside
                and not bias["selection_bias"]
                and len(standardized_rows) >= MIN_MONTH_STANDARDIZED_ACTIVITIES
                and (coverage["activity_coverage_pct"] or 0) >= MIN_COVERAGE_PCT
                and (coverage["segment_coverage_pct"] or 0) >= MIN_COVERAGE_PCT
            )
            status = "ADJUSTED" if show else "INSUFFICIENT_STANDARDIZED_COVERAGE"
            reasons = []
            if outside:
                status = "OUTSIDE_MODEL_PERIOD"
                reasons.append("OUTSIDE_MODEL_PERIOD")
            elif bias["selection_bias"]:
                status = "SPEED_SELECTION_BIAS"
                reasons.append("SPEED_SELECTION_BIAS")
            elif not show:
                reasons.append("INSUFFICIENT_STANDARDIZED_COVERAGE")
            standardized_speeds = [item["speed_kmh"] for item in standardized_rows]
            standardized_speed = float(median(standardized_speeds)) if show and standardized_speeds else None
            quality = _quality_from_count(len(standardized_rows)) if show else "INSUFFICIENT_DATA"
            if show and (_mad(standardized_speeds) or 0) >= 0.5:
                quality = _downgrade(quality)
                reasons.append("HIGH_SPEED_SPREAD")
            points.append(
                {
                    "month": month,
                    "target_hr_bpm": target,
                    "observed_median_speed_kmh": None
                    if not observed_rows
                    else float(median([item["speed_kmh"] for item in observed_rows])),
                    "eligible_observed_median_speed_kmh": None
                    if not eligible_rows
                    else float(median([item["speed_kmh"] for item in eligible_rows])),
                    "standardized_median_speed_kmh": standardized_speed,
                    "standardized_pace_seconds_per_km": pace_seconds_from_kmh(standardized_speed),
                    "standardized_pace_min_per_km": None
                    if standardized_speed is None
                    else format_pace_min_per_km(_kmh_to_mps(standardized_speed)),
                    "standardized_speed_mad": None if not show else _mad(standardized_speeds),
                    "standardized_speed_p25": None if not show else _percentile(standardized_speeds, 0.25),
                    "standardized_speed_p75": None if not show else _percentile(standardized_speeds, 0.75),
                    "observed_median_hr": None
                    if not standardized_rows and not observed_rows
                    else float(
                        median(
                            [item["observed_hr"] for item in standardized_rows]
                            if standardized_rows
                            else [item["hr"] for item in observed_rows]
                        )
                    ),
                    "standardized_median_hr": None
                    if not show or not standardized_rows
                    else float(median([item["hr"] for item in standardized_rows])),
                    "observed_activity_count": len(observed_rows),
                    "eligible_activity_count": len(eligible_rows),
                    "standardized_activity_count": len(standardized_rows),
                    "eligible_segment_count": sum(item["segments"] for item in eligible_rows),
                    "standardized_segment_count": sum(item["segments"] for item in standardized_rows),
                    "adjustment_coverage_pct": coverage["activity_coverage_pct"],
                    "segment_coverage_pct": coverage["segment_coverage_pct"],
                    "relevant_activity_count": coverage["relevant_activity_count"],
                    "relevant_segment_count": coverage["relevant_segment_count"],
                    "segments_entering_hr_bucket": len(standardized_segment_ids - observed_segment_ids),
                    "segments_leaving_hr_bucket": len(observed_segment_ids - standardized_segment_ids),
                    "activities_entering_hr_bucket": len(standardized_activity_ids - observed_activity_ids),
                    "activities_leaving_hr_bucket": len(observed_activity_ids - standardized_activity_ids),
                    "adjustment_status": status,
                    "quality": quality,
                    "quality_reasons": reasons,
                }
            )
        comparison = None
        if months >= 6:
            early_months = month_keys[:SUMMARY_MONTHS]
            late_months = month_keys[-SUMMARY_MONTHS:]
            early = [
                row
                for row in standardized_buckets.values()
                if row["target_hr_bpm"] == target and _month_key(row["local_day"]) in early_months
            ]
            late = [
                row
                for row in standardized_buckets.values()
                if row["target_hr_bpm"] == target and _month_key(row["local_day"]) in late_months
            ]
            early_coverage = _coverage(
                [item for month in early_months for item in by_month_relevant.get(month, [])],
                [item for month in early_months for item in by_month_eligible.get(month, [])],
            )
            late_coverage = _coverage(
                [item for month in late_months for item in by_month_relevant.get(month, [])],
                [item for month in late_months for item in by_month_eligible.get(month, [])],
            )
            early_cov = early_coverage["activity_coverage_pct"]
            late_cov = late_coverage["activity_coverage_pct"]
            comparison = _standardized_comparison(target, early, late, early_cov, late_cov, bias["selection_bias"])
            comparison["previous_activity_coverage_pct"] = early_cov
            comparison["recent_activity_coverage_pct"] = late_cov
            comparison["previous_segment_coverage_pct"] = early_coverage["segment_coverage_pct"]
            comparison["recent_segment_coverage_pct"] = late_coverage["segment_coverage_pct"]
            insufficient_coverage = any(
                (value or 0) < MIN_COVERAGE_PCT
                for value in (
                    early_cov,
                    late_cov,
                    early_coverage["segment_coverage_pct"],
                    late_coverage["segment_coverage_pct"],
                )
            )
            if insufficient_coverage:
                comparison["comparable"] = False
                comparison["summary"] = None
                comparison["previous_standardized_speed_kmh"] = None
                comparison["recent_standardized_speed_kmh"] = None
                comparison["delta_speed_kmh"] = None
                comparison["delta_speed_pct"] = None
                comparison["pace_improvement_seconds_per_km"] = None
                if "INSUFFICIENT_STANDARDIZED_COVERAGE" not in comparison["quality_reasons"]:
                    comparison["quality_reasons"].append("INSUFFICIENT_STANDARDIZED_COVERAGE")
        usable = sum(1 for point in points if point["standardized_median_speed_kmh"] is not None)
        series.append(
            {
                "target_hr_bpm": target,
                "hr_min_bpm": target - HR_TOLERANCE_BPM,
                "hr_max_bpm": target + HR_TOLERANCE_BPM,
                "points": points,
                "usable_month_count": usable,
                "standardized_comparison": comparison,
            }
        )

    payload = dict(observed_payload)
    payload["adjustment_mode"] = mode
    payload["standardized_series"] = series
    payload["standardization"] = {
        "enabled": True,
        "retrospective": True,
        "adjustment_mode": mode,
        "reference_temperature_c": REFERENCE_TEMPERATURE_C,
        "reference_grade_pct": None if mode == "temperature" else REFERENCE_GRADE_PCT,
        "model_months": ADJUSTMENT_MODEL_MONTHS,
        "start_date": model_window["start"].isoformat(),
        "end_date": model_window["end"].isoformat(),
        "temperature_model_version": model["temperature_model"]["model_version"],
        "grade_model_version": None if model["grade_model"] is None else model["grade_model"]["model_version"],
        "coverage": overall,
        "selection": bias,
        "exclusion_counts": dict(sorted(exclusions.items())),
        "standardized_segment_count": len(eligible),
        "relevant_segment_count": len(annotated),
        "speed_models": [
            {
                "target_speed_kmh": target,
                "qualified": gate["qualified"],
                "status": gate["status"],
                "temperature_coefficient_bpm_per_c": gate["temperature_coefficient_bpm_per_c"],
                "temperature_pair_count": gate["temperature_pair_count"],
                "temperature_quality": gate["temperature_quality"],
                "grade_coefficient_bpm_per_grade_pct": gate.get("grade_coefficient_bpm_per_grade_pct"),
                "grade_pair_count": gate.get("grade_pair_count"),
            }
            for target, gate in model["gates"].items()
        ],
        "method": STANDARDIZATION_METHOD,
        "limitations": STANDARDIZATION_LIMITATIONS,
        "parameters": {
            "hr_tolerance_bpm": HR_TOLERANCE_BPM,
            "speed_tolerance_kmh": SPEED_TOLERANCE_KMH,
            "min_month_standardized_activities": MIN_MONTH_STANDARDIZED_ACTIVITIES,
            "min_coverage_pct": MIN_COVERAGE_PCT,
            "speed_selection_median_diff_kmh": SPEED_SELECTION_MEDIAN_DIFF_KMH,
            "coverage_period_diff_pct": COVERAGE_PERIOD_DIFF_PCT,
            "max_abs_temperature_adjustment_bpm": MAX_ABS_ADJUSTMENT_BPM,
        },
    }
    return payload


def segment_speed_at_hr_with_mode(
    db: Session,
    day: date,
    months: int = 12,
    adjustment_mode: Optional[str] = "observed",
) -> dict[str, Any]:
    mode = resolve_speed_adjustment_mode(adjustment_mode)
    payload = segment_speed_at_hr(db, day, months)
    if mode == "observed":
        return payload
    return apply_speed_standardization(db, day, months, mode, payload)
