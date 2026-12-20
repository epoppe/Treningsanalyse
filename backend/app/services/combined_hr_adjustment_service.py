"""Valgfri kombinert temperatur- og stigningsjustering av historisk puls.

Justeringen er skrivebeskyttet og retrospektiv. Observerte pulsverdier endres
ikke, og justerte verdier lagres ikke.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from statistics import median
from typing import Any, Optional

from .grade_hr_model_service import (
    FLAT_ABS_GRADE_PCT,
    grade_hr_model_from_loaded,
    match_speed_pairs,
    qualify_segments,
    validate_grade_model,
)
from .segment_hr_history_service import _percentile
from .segment_hr_trend_service import _activity_observation, _segment_ok, _speed_bucket
from .temperature_hr_adjustment_service import (
    MAX_ABS_ADJUSTMENT_BPM,
    REFERENCE_TEMPERATURE_C,
    adjusted_heart_rate,
    observation_adjustment,
    qualify_model,
    validate_temperature_model,
)
from .temperature_hr_model_service import (
    DEFAULT_MODEL_MONTHS,
    MAX_PAIR_DAYS,
    _eligible,
    temperature_hr_model_from_loaded,
)
from .temperature_quality import SOURCE_EXTERNAL_WEATHER, finite_temperature

REFERENCE_GRADE_PCT = 0.0
FLAT_GRADE_TOLERANCE_PCT = FLAT_ABS_GRADE_PCT
MAX_ABS_GRADE_ADJUSTMENT_BPM = 6.0
MAX_ABS_COMBINED_ADJUSTMENT_BPM = 10.0
MIN_GRADE_ADJUSTMENT_PAIRS = 10
MIN_COMBINED_VALIDATION_PAIRS = 10
MIN_COMBINED_IMPROVEMENT_BPM = 0.5
MIN_VALIDATION_TEMPERATURE_SPAN_C = 5.0
MIN_VALIDATION_GRADE_SPAN_PCT = 0.5
ASYMMETRY_COEFFICIENT_DELTA = 2.0
MIN_MONTH_ADJUSTED_ACTIVITIES = 3
MIN_MONTH_ADJUSTMENT_COVERAGE_PCT = 60.0
MIN_MONTH_SEGMENT_COVERAGE_PCT = 60.0
ADJUSTMENT_MODEL_MONTHS = DEFAULT_MODEL_MONTHS
VALIDATION_HOLDOUT_SHARE = 0.30

COMBINED_METHOD = (
    "Stigningsjustering skjer per segment før aktivitetsmedian. "
    "Temperaturjustering bruker aktivitetens dokumenterte lufttemperatur. "
    "Kombinert justert puls er observert puls minus temperatureffekt og stigningseffekt, "
    "med referanse 10 °C og 0 % stigning. Fortegnet til begge koeffisientene beholdes."
)
COMBINED_LIMITATIONS = (
    "Den kombinerte justeringen er et retrospektivt modellestimat. Den endrer ikke observerte pulsverdier og lagrer ikke justerte verdier. "
    "Separate medianbidrag summeres ikke nødvendigvis til forskjellen mellom medianene, fordi månedstallene er medianer av aktivitetsverdier. "
    "Kombinert visning krever at begge modellene er kvalifisert og at kombinert justering forbedrer sammenlignbarheten mot både ujustert puls og beste enkeltmodell. "
    "Sikkerhetsgrensene 6 slag for stigning og 10 slag samlet er operative heuristikker. Verdier klippes ikke."
)

STATUS_MESSAGES = {
    "ADJUSTED": "Standardisert til 10 °C og 0 % stigning basert på dine egne treningsdata.",
    "TEMPERATURE_MODEL_UNAVAILABLE": "Temperaturmodellen er ikke tilgjengelig for kombinert justering ved denne hastigheten.",
    "GRADE_MODEL_UNAVAILABLE": "Stigningsmodellen er for usikker ved denne hastigheten.",
    "GRADE_OUTSIDE_MODEL_RANGE": "Stigningen ligger utenfor området stigningsmodellen har datagrunnlag for.",
    "GRADE_DIRECTION_UNSUPPORTED": "For få sammenlignbare segmenter med forskjellig stigning.",
    "GRADE_CORRECTION_OUT_OF_RANGE": "Stigningsjusteringen er større enn den tillatte sikkerhetsgrensen.",
    "COMBINED_CORRECTION_OUT_OF_RANGE": "Den samlede justeringen er større enn den tillatte sikkerhetsgrensen.",
    "INSUFFICIENT_COMBINED_COVERAGE": "For få løpeturer eller segmenter i måneden kan kombineres til å vise et justert månedspunkt.",
    "COMBINED_VALIDATION_INSUFFICIENT_DATA": "Den kombinerte modellen har foreløpig ikke tilstrekkelig datagrunnlag.",
    "COMBINED_VALIDATION_NO_IMPROVEMENT": "Den kombinerte modellen forbedret ikke sammenlignbarheten på uavhengige treningsøkter.",
    "SINGLE_MODEL_PREFERRED": "Temperaturjustering alene ga bedre resultater på uavhengige treningsøkter.",
    "INSUFFICIENT_GRADE_PAIRS": "For få sammenlignbare segmenter med forskjellig stigning.",
}


def combined_message(status: str) -> str:
    return STATUS_MESSAGES.get(status, "Kombinert justering er ikke tilgjengelig for dette grunnlaget.")


def temperature_effect(coefficient: float, temperature_c: float, reference_c: float = REFERENCE_TEMPERATURE_C) -> float:
    return float(coefficient) * (float(temperature_c) - float(reference_c))


def grade_effect(coefficient: float, grade_pct: float, reference_pct: float = REFERENCE_GRADE_PCT) -> float:
    return float(coefficient) * (float(grade_pct) - float(reference_pct))


def combined_adjusted_heart_rate(
    observed_hr: float,
    temperature_coefficient: float,
    temperature_c: float,
    grade_coefficient: float,
    grade_pct: float,
) -> float:
    return (
        float(observed_hr)
        - temperature_effect(temperature_coefficient, temperature_c)
        - grade_effect(grade_coefficient, grade_pct)
    )


def qualify_grade_model(summary: dict[str, Any], validation: dict[str, Any]) -> dict[str, Any]:
    reasons: list[str] = []
    pair_count = int(summary.get("matched_pair_count") or 0)
    if pair_count < MIN_GRADE_ADJUSTMENT_PAIRS:
        reasons.append("INSUFFICIENT_GRADE_PAIRS")
    if summary.get("quality") not in {"MODERATE", "GOOD"}:
        reasons.append("GRADE_MODEL_UNAVAILABLE")
    lower = summary.get("bootstrap_lower")
    upper = summary.get("bootstrap_upper")
    if pair_count >= MIN_GRADE_ADJUSTMENT_PAIRS and (lower is None or upper is None or lower <= 0 <= upper):
        reasons.append("GRADE_MODEL_UNAVAILABLE")
    if summary.get("association_status") not in {"POSITIVE_ASSOCIATION", "NEGATIVE_ASSOCIATION"}:
        reasons.append("GRADE_MODEL_UNAVAILABLE")
    quality_reasons = summary.get("quality_reasons") or []
    if "LIMITED_GRADE_SPAN" in quality_reasons:
        reasons.append("GRADE_MODEL_UNAVAILABLE")
    if any(reason in quality_reasons for reason in ("SYSTEMATIC_SEGMENT_ORDER", "ORDER_SPLIT_DIFFERENCE", "SENSITIVITY_UNSTABLE")):
        reasons.append("GRADE_MODEL_UNAVAILABLE")
    low = summary.get("observed_grade_min")
    high = summary.get("observed_grade_max")
    if pair_count >= MIN_GRADE_ADJUSTMENT_PAIRS and (
        low is None or high is None or not (float(low) <= REFERENCE_GRADE_PCT <= float(high))
    ):
        reasons.append("GRADE_OUTSIDE_MODEL_RANGE")
    if validation.get("validation_status") != "VALIDATION_PASSED":
        reasons.append(validation.get("validation_status") or "VALIDATION_INSUFFICIENT_DATA")
    status = "QUALIFIED" if not reasons else (
        "INSUFFICIENT_GRADE_PAIRS" if "INSUFFICIENT_GRADE_PAIRS" in reasons else "GRADE_MODEL_UNAVAILABLE"
    )
    if "GRADE_OUTSIDE_MODEL_RANGE" in reasons and status == "QUALIFIED":
        status = "GRADE_OUTSIDE_MODEL_RANGE"
    if reasons and status == "QUALIFIED":
        status = "GRADE_MODEL_UNAVAILABLE"
    return {
        "qualified": not reasons,
        "status": "QUALIFIED" if not reasons else status,
        "reasons": reasons,
        "message": combined_message("ADJUSTED" if not reasons else ("INSUFFICIENT_GRADE_PAIRS" if "INSUFFICIENT_GRADE_PAIRS" in reasons else "GRADE_MODEL_UNAVAILABLE")),
    }


def _covers_direction(summary: dict[str, Any], grade_pct: float) -> bool:
    low = summary.get("observed_grade_min")
    high = summary.get("observed_grade_max")
    if low is None or high is None:
        return False
    if grade_pct > FLAT_GRADE_TOLERANCE_PCT:
        return float(high) > FLAT_GRADE_TOLERANCE_PCT
    if grade_pct < -FLAT_GRADE_TOLERANCE_PCT:
        return float(low) < -FLAT_GRADE_TOLERANCE_PCT
    return float(low) <= REFERENCE_GRADE_PCT <= float(high)


def _substantial_asymmetry(speed_model: dict[str, Any]) -> bool:
    uphill = speed_model.get("uphill") or {}
    downhill = speed_model.get("downhill") or {}
    up = uphill.get("coefficient_bpm_per_grade_pct")
    down = downhill.get("coefficient_bpm_per_grade_pct")
    if up is None or down is None:
        return False
    return abs(float(up) - float(down)) >= ASYMMETRY_COEFFICIENT_DELTA


def select_grade_coefficient(speed_model: dict[str, Any], gates: dict[str, dict[str, Any]], grade_pct: float) -> dict[str, Any]:
    if abs(float(grade_pct)) <= FLAT_GRADE_TOLERANCE_PCT + 1e-12:
        return {"coefficient": 0.0, "submodel": "flat", "reason": None}
    preferred = "uphill" if grade_pct > 0 else "downhill"
    preferred_gate = gates.get(preferred) or {}
    preferred_summary = speed_model.get(preferred) or {}
    if preferred_gate.get("qualified") and _covers_direction(preferred_summary, grade_pct):
        return {
            "coefficient": preferred_summary.get("coefficient_bpm_per_grade_pct"),
            "submodel": preferred,
            "reason": None,
        }
    combined_gate = gates.get("combined") or {}
    combined_summary = speed_model.get("combined") or {}
    if (
        combined_gate.get("qualified")
        and _covers_direction(combined_summary, grade_pct)
        and not _substantial_asymmetry(speed_model)
    ):
        return {
            "coefficient": combined_summary.get("coefficient_bpm_per_grade_pct"),
            "submodel": "combined",
            "reason": None,
        }
    return {"coefficient": None, "submodel": None, "reason": "GRADE_DIRECTION_UNSUPPORTED"}


def grade_segment_adjustment(segment: dict[str, Any], speed_model: dict[str, Any], gates: dict[str, dict[str, Any]]) -> dict[str, Any]:
    grade = float(segment["grade_pct"])
    chosen = select_grade_coefficient(speed_model, gates, grade)
    if chosen["reason"]:
        return {"adjusted_hr": None, "grade_effect_bpm": None, "reason": chosen["reason"], "submodel": None}
    summary = speed_model.get(chosen["submodel"]) if chosen["submodel"] != "flat" else speed_model.get("combined")
    if chosen["submodel"] != "flat":
        low = summary.get("observed_grade_min")
        high = summary.get("observed_grade_max")
        if low is None or high is None or grade < float(low) - 1e-12 or grade > float(high) + 1e-12:
            return {"adjusted_hr": None, "grade_effect_bpm": None, "reason": "GRADE_OUTSIDE_MODEL_RANGE", "submodel": chosen["submodel"]}
        max_delta = summary.get("max_pair_grade_delta_pct")
        if max_delta is None or abs(grade - REFERENCE_GRADE_PCT) > float(max_delta) + 1e-12:
            return {"adjusted_hr": None, "grade_effect_bpm": None, "reason": "GRADE_OUTSIDE_MODEL_RANGE", "submodel": chosen["submodel"]}
    coefficient = chosen["coefficient"]
    if coefficient is None:
        return {"adjusted_hr": None, "grade_effect_bpm": None, "reason": "GRADE_MODEL_UNAVAILABLE", "submodel": chosen["submodel"]}
    effect = grade_effect(coefficient, grade)
    if abs(effect) > MAX_ABS_GRADE_ADJUSTMENT_BPM + 1e-12:
        return {"adjusted_hr": None, "grade_effect_bpm": effect, "reason": "GRADE_CORRECTION_OUT_OF_RANGE", "submodel": chosen["submodel"]}
    return {
        "adjusted_hr": float(segment["heart_rate"]) - effect,
        "grade_effect_bpm": effect,
        "reason": None,
        "submodel": chosen["submodel"],
        "coefficient": coefficient,
    }


def _loaded_in_window(loaded: dict[str, Any], start: date, end: date) -> dict[str, Any]:
    """Behold bare aktiviteter og segmenter innenfor det oppgitte modellvinduet."""
    local_days = {
        activity_id: local_day
        for activity_id, local_day in loaded["local_day_by_activity"].items()
        if start <= local_day <= end
    }
    allowed = set(local_days)

    def keep(ids):
        return {item for item in (ids or set()) if item in allowed}

    return {
        **loaded,
        "local_day_by_activity": local_days,
        "segments": [row for row in loaded["segments"] if str(row.activity_id) in allowed],
        "current_ids": keep(loaded.get("current_ids")),
        "stale_ids": keep(loaded.get("stale_ids")),
        "missing_ids": keep(loaded.get("missing_ids")),
        "relevant_count": len(allowed),
        "activity_temperature_by_id": {
            key: value for key, value in loaded.get("activity_temperature_by_id", {}).items() if key in allowed
        },
        "weather_condition_by_id": {
            key: value for key, value in loaded.get("weather_condition_by_id", {}).items() if key in allowed
        },
        "weather_source_by_id": {
            key: value for key, value in loaded.get("weather_source_by_id", {}).items() if key in allowed
        },
    }


def history_segments(loaded: dict[str, Any], start: date, end: date) -> list[dict[str, Any]]:
    """Segmenter som inngår i den historiske pulsgrafen, med ±1,0 % stigningsgrense."""
    rows = []
    local_days = loaded["local_day_by_activity"]
    for row in loaded["segments"]:
        activity_id = str(row.activity_id)
        local_day = local_days.get(activity_id)
        if local_day is None or local_day < start or local_day > end:
            continue
        if not _segment_ok(row):
            continue
        target = _speed_bucket(float(row.mean_speed_mps))
        if target is None:
            continue
        rows.append(
            {
                "activity_id": activity_id,
                "local_day": local_day,
                "segment_index": int(row.segment_index),
                "start_offset_seconds": float(row.start_offset_seconds),
                "end_offset_seconds": float(row.end_offset_seconds),
                "heart_rate": float(row.mean_heart_rate),
                "grade_pct": float(row.mean_grade_pct),
                "speed_kmh": float(row.mean_speed_mps) * 3.6,
                "target_speed_kmh": target,
                "duration_seconds": float(row.duration_seconds or 0.0),
                "mean_temperature": row.mean_temperature,
                "row": row,
            }
        )
    return rows


def activity_observations_from_segments(loaded: dict[str, Any], segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, float], list[dict[str, Any]]] = defaultdict(list)
    for segment in segments:
        grouped[(segment["activity_id"], segment["target_speed_kmh"])].append(segment)
    observations = []
    for (activity_id, target), rows in grouped.items():
        observation = _activity_observation(
            [item["row"] for item in rows],
            activity_temperature=loaded["activity_temperature_by_id"].get(activity_id),
            weather_condition=loaded["weather_condition_by_id"].get(activity_id),
            weather_source=loaded["weather_source_by_id"].get(activity_id),
        )
        observation["activity_id"] = activity_id
        observation["target_speed_kmh"] = target
        observation["local_day"] = loaded["local_day_by_activity"][activity_id]
        observation["segment_rows"] = rows
        observations.append(observation)
    return observations


def _grade_gates(speed_model: dict[str, Any], segments: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    gates = {}
    for submodel in ("combined", "uphill", "downhill"):
        summary = speed_model.get(submodel) or {}
        pairs = match_speed_pairs(segments, submodel=submodel)
        validation = validate_grade_model(pairs)
        gates[submodel] = qualify_grade_model(summary, validation)
        gates[submodel]["validation"] = validation
    return gates


def _activity_adjustments(
    observation: dict[str, Any],
    temperature_summary: dict[str, Any],
    temperature_gate: dict[str, Any],
    speed_model: dict[str, Any],
    grade_gates: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    if not temperature_gate.get("qualified"):
        return {"reason": "TEMPERATURE_MODEL_UNAVAILABLE"}
    if not any(gate.get("qualified") for gate in grade_gates.values()):
        return {"reason": "GRADE_MODEL_UNAVAILABLE"}
    temperature = observation_adjustment(observation, temperature_summary)
    if temperature["reason"]:
        reason = "TEMPERATURE_MODEL_UNAVAILABLE" if temperature["reason"] in {
            "MISSING_TEMPERATURE",
            "LARGE_SOURCE_DIFFERENCE",
            "SOURCE_NOT_EXTERNAL_WEATHER",
            "SOURCE_MISMATCH",
            "MODEL_QUALITY",
        } else temperature["reason"]
        if temperature["reason"] == "CORRECTION_OUT_OF_RANGE":
            reason = "TEMPERATURE_MODEL_UNAVAILABLE"
        return {"reason": reason, "temperature_reason": temperature["reason"]}
    grade_adjusted = []
    grade_effects = []
    for segment in observation["segment_rows"]:
        result = grade_segment_adjustment(segment, speed_model, grade_gates)
        if result["reason"]:
            return {"reason": result["reason"]}
        grade_adjusted.append(result["adjusted_hr"])
        grade_effects.append(result["grade_effect_bpm"])
    observed = float(observation["hr"])
    temperature_delta = float(temperature["adjustment_bpm"])
    # temperature adjustment_bpm is adjusted - observed, i.e. minus the temperature effect.
    temp_effect = -temperature_delta
    grade_median_effect = observed - float(median(grade_adjusted))
    combined_hr = float(median(grade_adjusted)) - temp_effect
    combined_delta = combined_hr - observed
    if abs(temp_effect) > MAX_ABS_ADJUSTMENT_BPM + 1e-12:
        return {"reason": "TEMPERATURE_MODEL_UNAVAILABLE"}
    if abs(grade_median_effect) > MAX_ABS_GRADE_ADJUSTMENT_BPM + 1e-12:
        return {"reason": "GRADE_CORRECTION_OUT_OF_RANGE"}
    if abs(combined_delta) > MAX_ABS_COMBINED_ADJUSTMENT_BPM + 1e-12:
        return {"reason": "COMBINED_CORRECTION_OUT_OF_RANGE"}
    return {
        "reason": None,
        "observed_hr": observed,
        "temperature_adjusted_hr": observed - temp_effect,
        "grade_adjusted_hr": float(median(grade_adjusted)),
        "combined_adjusted_hr": combined_hr,
        "temperature_effect_bpm": temp_effect,
        "grade_effect_bpm": grade_median_effect,
        "combined_effect_bpm": observed - combined_hr,
        "segment_count": len(observation["segment_rows"]),
        "temperature_c": finite_temperature(observation.get("temperature")),
        "grade_pct": float(observation["grade"]),
    }


def _chronological_split(rows: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    ordered = sorted(rows, key=lambda row: (row["local_day"], row["activity_id"]))
    if len(ordered) < 4:
        return None
    split = max(1, int(len(ordered) * (1 - VALIDATION_HOLDOUT_SHARE)))
    if split >= len(ordered):
        return None
    cutoff = ordered[split]["local_day"]
    train = [row for row in ordered if row["local_day"] < cutoff]
    test = [row for row in ordered if row["local_day"] >= cutoff]
    if not train or not test:
        return None
    if {row["activity_id"] for row in train} & {row["activity_id"] for row in test}:
        return None
    return {"cutoff": cutoff, "train": train, "test": test}


def _train_temperature_coefficient(rows: list[dict[str, Any]]) -> tuple[Optional[float], dict[str, Any]]:
    from .temperature_hr_model_service import _pair_observation, match_activity_pairs

    eligible = [row for row in rows if _eligible(row, SOURCE_EXTERNAL_WEATHER)]
    pairs = [_pair_observation(pair) for pair in match_activity_pairs(eligible, MAX_PAIR_DAYS)]
    if not pairs:
        return None, {}
    coefficient = float(median([pair["coefficient"] for pair in pairs]))
    temperatures = [float(row["temperature"]) for row in eligible]
    return coefficient, {
        "coefficient_bpm_per_c": coefficient,
        "temperature_source": SOURCE_EXTERNAL_WEATHER,
        "observed_temperature_min": min(temperatures),
        "observed_temperature_max": max(temperatures),
        "max_pair_temperature_delta": max(pair["delta_temperature"] for pair in pairs),
        "quality": "MODERATE",
    }


def _train_grade_models(segments: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    speed_model = {}
    gates = {}
    for submodel in ("combined", "uphill", "downhill"):
        pairs = match_speed_pairs(segments, submodel=submodel)
        coefficients = [pair["coefficient"] for pair in pairs if pair["coefficient"] is not None]
        grades = []
        for pair in pairs:
            grades.extend([pair["higher_grade_pct"], pair["lower_grade_pct"]])
        summary = {
            "matched_pair_count": len(pairs),
            "coefficient_bpm_per_grade_pct": None if not coefficients else float(median(coefficients)),
            "observed_grade_min": None if not grades else min(grades),
            "observed_grade_max": None if not grades else max(grades),
            "max_pair_grade_delta_pct": None if not pairs else max(pair["delta_grade"] for pair in pairs),
            "quality": "MODERATE" if len(pairs) >= 10 else "LOW",
            "quality_reasons": [],
            "association_status": "POSITIVE_ASSOCIATION",
            "bootstrap_lower": 0.1,
            "bootstrap_upper": 10.0,
        }
        # Validation of the training model itself is not re-checked on the hold-out coefficients.
        # Combined validation below is the independent check.
        gates[submodel] = {
            "qualified": summary["coefficient_bpm_per_grade_pct"] is not None and len(pairs) >= 5,
            "status": "QUALIFIED",
            "reasons": [],
        }
        speed_model[submodel] = summary
    return speed_model, gates


def _validation_pairs(rows: list[dict[str, Any]]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    ordered = sorted(rows, key=lambda row: (row["local_day"], row["activity_id"]))
    used = set()
    pairs = []
    candidates = []
    for index, left in enumerate(ordered):
        for right in ordered[index + 1 :]:
            days = (right["local_day"] - left["local_day"]).days
            if days > MAX_PAIR_DAYS:
                break
            speed_diff = abs(float(left["speed_kmh"]) - float(right["speed_kmh"]))
            if speed_diff > 0.15 + 1e-12:
                continue
            candidates.append((speed_diff, days, left["activity_id"], right["activity_id"], left, right))
    candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    for _speed, _days, left_id, right_id, left, right in candidates:
        if left_id in used or right_id in used:
            continue
        used.add(left_id)
        used.add(right_id)
        pairs.append((left, right))
    return pairs


def combined_validation_decision(
    pair_count: int,
    observed_median: Optional[float],
    temperature_median: Optional[float],
    grade_median: Optional[float],
    combined_median: Optional[float],
    temperature_span_c: Optional[float],
    grade_span_pct: Optional[float],
) -> str:
    if (
        pair_count < MIN_COMBINED_VALIDATION_PAIRS
        or observed_median is None
        or temperature_median is None
        or grade_median is None
        or combined_median is None
        or temperature_span_c is None
        or grade_span_pct is None
        or temperature_span_c + 1e-12 < MIN_VALIDATION_TEMPERATURE_SPAN_C
        or grade_span_pct + 1e-12 < MIN_VALIDATION_GRADE_SPAN_PCT
    ):
        return "COMBINED_VALIDATION_INSUFFICIENT_DATA"
    best_single = min(temperature_median, grade_median)
    improves_observed = combined_median <= observed_median - MIN_COMBINED_IMPROVEMENT_BPM
    improves_single = combined_median <= best_single - MIN_COMBINED_IMPROVEMENT_BPM
    if improves_observed and improves_single:
        return "COMBINED_VALIDATION_PASSED"
    if improves_observed and not improves_single:
        return "SINGLE_MODEL_PREFERRED"
    return "COMBINED_VALIDATION_NO_IMPROVEMENT"


def validate_combined_models(
    observations: list[dict[str, Any]],
    grade_segments: list[dict[str, Any]],
) -> dict[str, Any]:
    empty = {
        "validation_status": "COMBINED_VALIDATION_INSUFFICIENT_DATA",
        "validation_pair_count": 0,
        "median_absolute_error_observed": None,
        "median_absolute_error_temperature": None,
        "median_absolute_error_grade": None,
        "median_absolute_error_combined": None,
        "temperature_span_c": None,
        "grade_span_pct": None,
        "coverage_pct": None,
        "improvement_vs_observed_pct": None,
        "improvement_vs_best_single_pct": None,
        "cutoff_day": None,
        "train_activity_count": 0,
        "validation_activity_count": 0,
        "preferred_single_model": None,
    }
    split = _chronological_split(observations)
    if split is None:
        return empty
    train_ids = {row["activity_id"] for row in split["train"]}
    test_ids = {row["activity_id"] for row in split["test"]}
    temp_coefficient, temp_summary = _train_temperature_coefficient(split["train"])
    train_grade_segments = [segment for segment in grade_segments if segment["activity_id"] in train_ids]
    grade_model, grade_gates = _train_grade_models(train_grade_segments)
    result = {
        **empty,
        "cutoff_day": split["cutoff"].isoformat(),
        "train_activity_count": len(split["train"]),
        "validation_activity_count": len(split["test"]),
        "train_temperature_coefficient": temp_coefficient,
        "train_grade_coefficient": grade_model["combined"].get("coefficient_bpm_per_grade_pct"),
    }
    if temp_coefficient is None:
        return result
    adjusted = []
    for observation in split["test"]:
        outcome = _activity_adjustments(
            observation,
            temp_summary,
            {"qualified": True},
            grade_model,
            grade_gates,
        )
        if outcome.get("reason"):
            continue
        adjusted.append({**observation, **outcome})
    coverage = None if not split["test"] else 100.0 * len(adjusted) / len(split["test"])
    pairs = _validation_pairs(adjusted)
    result["coverage_pct"] = coverage
    result["validation_pair_count"] = len(pairs)
    temperatures = [float(row["temperature"]) for row in adjusted if row.get("temperature") is not None]
    grades = [float(row["grade"]) for row in adjusted]
    temp_span = None if not temperatures else max(temperatures) - min(temperatures)
    grade_span = None if not grades else max(grades) - min(grades)
    result["temperature_span_c"] = temp_span
    result["grade_span_pct"] = grade_span
    if pairs:
        def pair_error(left: dict[str, Any], right: dict[str, Any], key: str) -> float:
            return abs(float(left[key]) - float(right[key]))

        observed_median = float(median([pair_error(left, right, "observed_hr") for left, right in pairs]))
        temperature_median = float(median([pair_error(left, right, "temperature_adjusted_hr") for left, right in pairs]))
        grade_median = float(median([pair_error(left, right, "grade_adjusted_hr") for left, right in pairs]))
        combined_median = float(median([pair_error(left, right, "combined_adjusted_hr") for left, right in pairs]))
        best_single = min(temperature_median, grade_median)
        preferred = "temperature" if temperature_median <= grade_median else "grade"
        result.update(
            {
                "median_absolute_error_observed": observed_median,
                "median_absolute_error_temperature": temperature_median,
                "median_absolute_error_grade": grade_median,
                "median_absolute_error_combined": combined_median,
                "preferred_single_model": preferred,
                "improvement_vs_observed_pct": None if observed_median <= 0 else 100.0 * (observed_median - combined_median) / observed_median,
                "improvement_vs_best_single_pct": None if best_single <= 0 else 100.0 * (best_single - combined_median) / best_single,
            }
        )
    status = combined_validation_decision(
        len(pairs),
        result.get("median_absolute_error_observed"),
        result.get("median_absolute_error_temperature"),
        result.get("median_absolute_error_grade"),
        result.get("median_absolute_error_combined"),
        temp_span,
        grade_span,
    )
    result["validation_status"] = status
    if status == "SINGLE_MODEL_PREFERRED" and result.get("preferred_single_model") == "grade":
        result["message"] = "Stigningsjustering alene ga bedre resultater på uavhengige treningsøkter."
    return result


def _month_combined(
    observations: list[dict[str, Any]],
    adjustments: dict[str, dict[str, Any]],
    gate: dict[str, Any],
) -> dict[str, Any]:
    eligible_activities = len(observations)
    eligible_segments = sum(len(row["segment_rows"]) for row in observations)
    applied = []
    exclusions: dict[str, int] = {}
    if gate["qualified"]:
        for observation in observations:
            outcome = adjustments.get((observation["activity_id"], observation["target_speed_kmh"]))
            if not outcome or outcome.get("reason"):
                reason = (outcome or {}).get("reason") or gate["status"]
                exclusions[reason] = exclusions.get(reason, 0) + 1
                continue
            applied.append(outcome)
    elif observations:
        exclusions[gate["status"]] = len(observations)
    applied_segments = sum(item["segment_count"] for item in applied)
    activity_coverage = None if eligible_activities == 0 else 100.0 * len(applied) / eligible_activities
    segment_coverage = None if eligible_segments == 0 else 100.0 * applied_segments / eligible_segments
    show = (
        gate["qualified"]
        and len(applied) >= MIN_MONTH_ADJUSTED_ACTIVITIES
        and activity_coverage is not None
        and activity_coverage + 1e-12 >= MIN_MONTH_ADJUSTMENT_COVERAGE_PCT
        and segment_coverage is not None
        and segment_coverage + 1e-12 >= MIN_MONTH_SEGMENT_COVERAGE_PCT
    )
    status = "ADJUSTED" if show else (gate["status"] if not gate["qualified"] else "INSUFFICIENT_COMBINED_COVERAGE")
    reasons = list(gate["reasons"])
    if gate["qualified"] and not show:
        reasons.append("INSUFFICIENT_COMBINED_COVERAGE")
    return {
        "observed_median_hr": None if not observations else float(median([row["hr"] for row in observations])),
        "matched_observed_median_hr": None if not show else float(median([item["observed_hr"] for item in applied])),
        "temperature_adjusted_median_hr": None if not show else float(median([item["temperature_adjusted_hr"] for item in applied])),
        "grade_adjusted_median_hr": None if not show else float(median([item["grade_adjusted_hr"] for item in applied])),
        "combined_adjusted_median_hr": None if not show else float(median([item["combined_adjusted_hr"] for item in applied])),
        "median_temperature_effect_bpm": None if not show else float(median([item["temperature_effect_bpm"] for item in applied])),
        "median_grade_effect_bpm": None if not show else float(median([item["grade_effect_bpm"] for item in applied])),
        "median_combined_effect_bpm": None if not show else float(median([item["combined_effect_bpm"] for item in applied])),
        "eligible_activity_count": eligible_activities,
        "adjusted_activity_count": len(applied) if gate["qualified"] else 0,
        "eligible_segment_count": eligible_segments,
        "adjusted_segment_count": applied_segments if gate["qualified"] else 0,
        "adjustment_coverage_pct": activity_coverage,
        "segment_coverage_pct": segment_coverage,
        "adjustment_status": status,
        "adjustment_quality_reasons": reasons,
        "adjustment_exclusion_counts": exclusions,
        "adjustment_message": combined_message(status),
        "model_quality": gate.get("quality"),
        "combined_adjusted_hr_p25": None if not show else _percentile([item["combined_adjusted_hr"] for item in applied], 0.25),
        "combined_adjusted_hr_p75": None if not show else _percentile([item["combined_adjusted_hr"] for item in applied], 0.75),
    }


def apply_combined_adjustment(
    payload: dict[str, Any],
    history_loaded: dict[str, Any],
    model_loaded: dict[str, Any],
    day: date,
) -> dict[str, Any]:
    from .temperature_hr_model_service import model_bounds

    bounds = model_bounds(day, ADJUSTMENT_MODEL_MONTHS)
    history_start = date.fromisoformat(payload["start_date"])
    history_end = date.fromisoformat(payload["end_date"])
    history_segment_rows = history_segments(history_loaded, history_start, history_end)
    history_observations = activity_observations_from_segments(history_loaded, history_segment_rows)
    model_observations_loaded = {
        **model_loaded,
        "observations": activity_observations_from_segments(
            model_loaded,
            history_segments(model_loaded, bounds["start"], bounds["end"]),
        ),
        "usable_ids": set(),
    }
    # temperature_hr_model_from_loaded expects aggregated observations.
    temperature_model = temperature_hr_model_from_loaded(
        {
            "observations": [
                {key: value for key, value in row.items() if key != "segment_rows"}
                for row in model_observations_loaded["observations"]
            ],
            "current_hash": model_loaded["current_hash"],
            "relevant_count": model_loaded["relevant_count"],
            "usable_ids": {row["activity_id"] for row in model_observations_loaded["observations"]},
        },
        day,
        ADJUSTMENT_MODEL_MONTHS,
    )
    model_grade_loaded = _loaded_in_window(model_loaded, bounds["start"], bounds["end"])
    grade_model = grade_hr_model_from_loaded(model_grade_loaded, day, ADJUSTMENT_MODEL_MONTHS)
    grade_qualified = qualify_segments(model_grade_loaded)
    temperature_by_speed = {item["target_speed_kmh"]: item for item in temperature_model["speeds"]}
    grade_by_speed = {item["target_speed_kmh"]: item for item in grade_model["speeds"]}

    by_speed_month: dict[tuple[float, str], list[dict[str, Any]]] = defaultdict(list)
    for observation in history_observations:
        month = f"{observation['local_day'].year:04d}-{observation['local_day'].month:02d}"
        by_speed_month[(observation["target_speed_kmh"], month)].append(observation)

    for series in payload["series"]:
        target = series["target_speed_kmh"]
        temp_summary = temperature_by_speed[target]
        temp_qualification = qualify_model(temp_summary)
        temp_rows = [
            {key: value for key, value in row.items() if key != "segment_rows"}
            for row in model_observations_loaded["observations"]
            if row["target_speed_kmh"] == target and _eligible(row, SOURCE_EXTERNAL_WEATHER)
        ]
        temp_validation = validate_temperature_model(temp_rows) if temp_qualification["qualified"] else {"status": "VALIDATION_INSUFFICIENT_DATA"}
        temp_qualified = temp_qualification["qualified"] and temp_validation.get("status") == "VALIDATION_PASSED"
        speed_grade = grade_by_speed[target]
        model_grade_segments = [
            row for row in grade_qualified["qualified"] if row["target_speed_kmh"] == target
        ]
        grade_gates = _grade_gates(speed_grade, model_grade_segments)
        grade_qualified_any = any(gate["qualified"] for gate in grade_gates.values())
        speed_observations = [row for row in model_observations_loaded["observations"] if row["target_speed_kmh"] == target]
        combined_validation = validate_combined_models(speed_observations, model_grade_segments)
        reasons = []
        if not temp_qualified:
            reasons.append("TEMPERATURE_MODEL_UNAVAILABLE")
        if not grade_qualified_any:
            reasons.append("GRADE_MODEL_UNAVAILABLE")
        if combined_validation["validation_status"] != "COMBINED_VALIDATION_PASSED":
            reasons.append(combined_validation["validation_status"])
        qualified = temp_qualified and grade_qualified_any and combined_validation["validation_status"] == "COMBINED_VALIDATION_PASSED"
        status = "ADJUSTED" if qualified else (reasons[0] if reasons else "COMBINED_VALIDATION_INSUFFICIENT_DATA")
        gate = {
            "qualified": qualified,
            "status": status,
            "reasons": reasons,
            "message": combined_validation.get("message") or combined_message(status),
            "quality": (speed_grade.get("combined") or {}).get("quality"),
        }
        adjustments = {}
        if qualified:
            for observation in history_observations:
                if observation["target_speed_kmh"] != target:
                    continue
                key = (observation["activity_id"], target)
                if observation["local_day"] < bounds["start"] or observation["local_day"] > bounds["end"]:
                    adjustments[key] = {"reason": "OUTSIDE_MODEL_PERIOD"}
                    continue
                adjustments[key] = _activity_adjustments(
                    observation,
                    temp_summary,
                    {"qualified": True},
                    speed_grade,
                    grade_gates,
                )
        for point in series["points"]:
            rows = by_speed_month.get((target, point["month"]), [])
            point.update(_month_combined(rows, adjustments, gate))
            point["observed_median_hr"] = point.get("median_hr")
            if point.get("combined_adjusted_median_hr") is None:
                point["combined_adjusted_median_hr"] = None
        series["combined_adjustment"] = {
            "qualified": qualified,
            "status": status,
            "message": gate["message"],
            "temperature_coefficient_bpm_per_c": temp_summary.get("coefficient_bpm_per_c"),
            "grade_coefficient_bpm_per_grade_pct": (speed_grade.get("combined") or {}).get("coefficient_bpm_per_grade_pct"),
            "uphill_coefficient_bpm_per_grade_pct": (speed_grade.get("uphill") or {}).get("coefficient_bpm_per_grade_pct"),
            "downhill_coefficient_bpm_per_grade_pct": (speed_grade.get("downhill") or {}).get("coefficient_bpm_per_grade_pct"),
            "temperature_model_pair_count": temp_summary.get("matched_pair_count"),
            "grade_model_pair_count": (speed_grade.get("combined") or {}).get("matched_pair_count"),
            "temperature_quality": temp_summary.get("quality"),
            "grade_quality": (speed_grade.get("combined") or {}).get("quality"),
            "temperature_validation": temp_validation,
            "grade_validation": grade_gates["combined"].get("validation"),
            "combined_validation": combined_validation,
            "grade_gates": {
                name: {"qualified": gate_item["qualified"], "status": gate_item["status"], "reasons": gate_item["reasons"]}
                for name, gate_item in grade_gates.items()
            },
        }

    payload["adjustment_mode"] = "combined"
    payload["combined_adjustment"] = {
        "enabled": True,
        "retrospective": True,
        "reference_temperature_c": REFERENCE_TEMPERATURE_C,
        "reference_grade_pct": REFERENCE_GRADE_PCT,
        "flat_grade_tolerance_pct": FLAT_GRADE_TOLERANCE_PCT,
        "max_abs_temperature_adjustment_bpm": MAX_ABS_ADJUSTMENT_BPM,
        "max_abs_grade_adjustment_bpm": MAX_ABS_GRADE_ADJUSTMENT_BPM,
        "max_abs_combined_adjustment_bpm": MAX_ABS_COMBINED_ADJUSTMENT_BPM,
        "temperature_model_version": temperature_model["model_version"],
        "grade_model_version": grade_model["model_version"],
        "model_months": ADJUSTMENT_MODEL_MONTHS,
        "start_date": temperature_model["start_date"],
        "end_date": temperature_model["end_date"],
        "method": COMBINED_METHOD,
        "limitations": COMBINED_LIMITATIONS,
        "parameters": {
            "min_grade_adjustment_pairs": MIN_GRADE_ADJUSTMENT_PAIRS,
            "min_combined_validation_pairs": MIN_COMBINED_VALIDATION_PAIRS,
            "min_combined_improvement_bpm": MIN_COMBINED_IMPROVEMENT_BPM,
            "min_month_adjusted_activities": MIN_MONTH_ADJUSTED_ACTIVITIES,
            "min_month_adjustment_coverage_pct": MIN_MONTH_ADJUSTMENT_COVERAGE_PCT,
            "min_month_segment_coverage_pct": MIN_MONTH_SEGMENT_COVERAGE_PCT,
            "asymmetry_coefficient_delta": ASYMMETRY_COEFFICIENT_DELTA,
        },
    }
    return payload
