"""Valgfri temperaturjustering av historisk puls ved standardisert løpsfart.

Justeringen er skrivebeskyttet og eksplorativ. Observerte pulsverdier endres
ikke, og justerte verdier lagres ikke.
"""

from __future__ import annotations

from datetime import date
from statistics import median
from typing import Any, Optional

from .segment_hr_history_service import _percentile
from .temperature_hr_model_service import (
    DEFAULT_MODEL_MONTHS,
    MAX_PAIR_DAYS,
    _eligible,
    _pair_observation,
    match_activity_pairs,
    model_bounds,
    temperature_hr_model_from_loaded,
)
from .temperature_quality import (
    FLAG_LARGE_SOURCE_DIFFERENCE,
    SOURCE_EXTERNAL_WEATHER,
    SOURCE_FIT_RECORDED,
    finite_temperature,
)

REFERENCE_TEMPERATURE_C = 10.0
MAX_ABS_ADJUSTMENT_BPM = 8.0
MIN_ADJUSTMENT_PAIRS = 10
MIN_VALIDATION_TRAIN_PAIRS = 5
MIN_VALIDATION_PAIRS = 5
VALIDATION_HOLDOUT_SHARE = 0.30
MIN_MONTH_ADJUSTED_ACTIVITIES = 3
MIN_MONTH_ADJUSTMENT_COVERAGE_PCT = 60.0
ADJUSTMENT_MODEL_MONTHS = DEFAULT_MODEL_MONTHS

ADJUSTMENT_METHOD = (
    "Temperaturjustert puls beregnes per aktivitet før månedlig median. "
    "Justert puls er observert puls minus koeffisienten ganger differansen mellom observert temperatur og 10 °C. "
    "Koeffisientens fortegn beholdes. Justeringen er en retrospektiv modellberegning, ikke en prognose "
    "som var tilgjengelig på aktivitetstidspunktet."
)
ADJUSTMENT_LIMITATIONS = (
    "Temperaturjusteringen er eksplorativ. Den endrer ikke observerte pulsverdier og lagrer ikke justerte verdier. "
    "Bare dokumentert lufttemperatur fra Frost/MET brukes. FIT-temperatur brukes ikke som utetemperatur. "
    "Sikkerhetsgrensen på 8 slag er en operativ heuristikk. Justeringen klippes ikke til grensen; observasjonen utelates. "
    "Modellen kan ikke fullt ut skille temperatur fra sesong og treningsutvikling. "
    "Stigning korrigeres ikke."
)

STATUS_MESSAGES = {
    "ADJUSTED": "Temperaturjustert til 10 °C basert på din individuelle temperaturmodell.",
    "INSUFFICIENT_PAIRS": "For få sammenlignbare løpeturer til å beregne en personlig temperaturjustering.",
    "MODEL_QUALITY": "Temperaturmodellen har ikke tilstrekkelig kvalitet til å justere pulsen.",
    "UNCERTAIN_ASSOCIATION": "Modellen har ikke en tilstrekkelig tydelig sammenheng mellom temperatur og puls.",
    "BOOTSTRAP_INCLUDES_ZERO": "Modellen har ikke en tilstrekkelig tydelig sammenheng mellom temperatur og puls.",
    "LIMITED_TEMPERATURE_SPAN": "Temperaturen ligger utenfor området modellen har tilstrekkelig datagrunnlag for.",
    "REFERENCE_OUTSIDE_MODEL_RANGE": "Temperaturen ligger utenfor området modellen har tilstrekkelig datagrunnlag for.",
    "SENSITIVITY_UNSTABLE": "Modellen endrer seg for mye når tidsavstanden mellom løpeturene kortes ned.",
    "UNDOCUMENTED_TEMPERATURE_SOURCE": "Temperaturmålingene har ikke tilstrekkelig dokumentert kilde.",
    "VALIDATION_INSUFFICIENT_DATA": "Modellen har ikke vist tilstrekkelig presisjon på uavhengige treningsøkter.",
    "VALIDATION_NO_IMPROVEMENT": "Modellen har ikke vist tilstrekkelig presisjon på uavhengige treningsøkter.",
    "INSUFFICIENT_MONTH_COVERAGE": "For få løpeturer i måneden kan temperaturjusteres til å vise et justert månedspunkt.",
}


def adjusted_heart_rate(observed_hr: float, coefficient: float, temperature_c: float, reference_c: float = REFERENCE_TEMPERATURE_C) -> float:
    return float(observed_hr) - float(coefficient) * (float(temperature_c) - float(reference_c))


def _message(status: str) -> str:
    return STATUS_MESSAGES.get(status, "Temperaturjustering er ikke tilgjengelig for dette grunnlaget.")


STATUS_PRIORITY = (
    "INSUFFICIENT_PAIRS",
    "UNDOCUMENTED_TEMPERATURE_SOURCE",
    "SENSITIVITY_UNSTABLE",
    "LIMITED_TEMPERATURE_SPAN",
    "REFERENCE_OUTSIDE_MODEL_RANGE",
    "BOOTSTRAP_INCLUDES_ZERO",
    "UNCERTAIN_ASSOCIATION",
    "MODEL_QUALITY",
)


def qualify_model(summary: dict[str, Any]) -> dict[str, Any]:
    reasons: list[str] = []
    source = summary.get("temperature_source")
    pair_count = summary.get("matched_pair_count", 0)
    if pair_count < MIN_ADJUSTMENT_PAIRS:
        reasons.append("INSUFFICIENT_PAIRS")
    if source == SOURCE_FIT_RECORDED or (source not in {None, SOURCE_EXTERNAL_WEATHER}):
        reasons.append("UNDOCUMENTED_TEMPERATURE_SOURCE")
    elif source != SOURCE_EXTERNAL_WEATHER and pair_count >= MIN_ADJUSTMENT_PAIRS:
        reasons.append("UNDOCUMENTED_TEMPERATURE_SOURCE")
    if summary.get("quality") not in {"MODERATE", "GOOD"}:
        reasons.append("MODEL_QUALITY")
    lower = summary.get("bootstrap_lower")
    upper = summary.get("bootstrap_upper")
    if pair_count >= MIN_ADJUSTMENT_PAIRS and (lower is None or upper is None or lower <= 0 <= upper):
        reasons.append("BOOTSTRAP_INCLUDES_ZERO")
    if summary.get("association_status") not in {"POSITIVE_ASSOCIATION", "NEGATIVE_ASSOCIATION"}:
        reasons.append("UNCERTAIN_ASSOCIATION")
    quality_reasons = summary.get("quality_reasons") or []
    if "LIMITED_TEMPERATURE_SPAN" in quality_reasons:
        reasons.append("LIMITED_TEMPERATURE_SPAN")
    if "SENSITIVITY_UNSTABLE" in quality_reasons:
        reasons.append("SENSITIVITY_UNSTABLE")
    low = summary.get("observed_temperature_min")
    high = summary.get("observed_temperature_max")
    if pair_count >= MIN_ADJUSTMENT_PAIRS and (
        low is None or high is None or not (low <= REFERENCE_TEMPERATURE_C <= high)
    ):
        reasons.append("REFERENCE_OUTSIDE_MODEL_RANGE")
    status = "QUALIFIED" if not reasons else next(item for item in STATUS_PRIORITY if item in reasons)
    return {
        "qualified": not reasons,
        "status": status,
        "reasons": reasons,
        "message": _message("ADJUSTED" if not reasons else status),
    }


def _coefficient_from_rows(rows: list[dict[str, Any]]) -> tuple[Optional[float], int]:
    pairs = [_pair_observation(pair) for pair in match_activity_pairs(rows, MAX_PAIR_DAYS)]
    if not pairs:
        return None, 0
    return float(median([pair["coefficient"] for pair in pairs])), len(pairs)


def validate_temperature_model(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Kronologisk hold-out. Treningsaktiviteter ligger før testaktivitetene."""
    ordered = sorted(rows, key=lambda row: (row["local_day"], row["activity_id"]))
    empty = {
        "status": "VALIDATION_INSUFFICIENT_DATA",
        "train_pair_count": 0,
        "validation_pair_count": 0,
        "median_abs_hr_delta_before": None,
        "median_abs_hr_delta_after": None,
        "train_coefficient_bpm_per_c": None,
        "cutoff_day": None,
        "train_activity_count": 0,
        "test_activity_count": 0,
    }
    if len(ordered) < 4:
        return empty
    split = max(1, int(len(ordered) * (1 - VALIDATION_HOLDOUT_SHARE)))
    if split >= len(ordered):
        return empty
    cutoff = ordered[split]["local_day"]
    train = [row for row in ordered if row["local_day"] < cutoff]
    test = [row for row in ordered if row["local_day"] >= cutoff]
    if not train or not test:
        return empty
    train_ids = {row["activity_id"] for row in train}
    test_ids = {row["activity_id"] for row in test}
    if train_ids & test_ids:
        return empty
    if any(row["local_day"] >= cutoff for row in train) or any(row["local_day"] < cutoff for row in test):
        return empty
    coefficient, train_pairs = _coefficient_from_rows(train)
    test_pairs = [_pair_observation(pair) for pair in match_activity_pairs(test, MAX_PAIR_DAYS)]
    result = {
        **empty,
        "train_pair_count": train_pairs,
        "validation_pair_count": len(test_pairs),
        "train_coefficient_bpm_per_c": coefficient,
        "cutoff_day": cutoff.isoformat(),
        "train_activity_count": len(train),
        "test_activity_count": len(test),
    }
    if coefficient is None or train_pairs < MIN_VALIDATION_TRAIN_PAIRS or len(test_pairs) < MIN_VALIDATION_PAIRS:
        return result
    before = []
    after = []
    by_id = {row["activity_id"]: row for row in test}
    for pair in test_pairs:
        cold = by_id[pair["cold_id"]]
        warm = by_id[pair["warm_id"]]
        before.append(abs(float(warm["hr"]) - float(cold["hr"])))
        cold_adj = adjusted_heart_rate(cold["hr"], coefficient, cold["temperature"])
        warm_adj = adjusted_heart_rate(warm["hr"], coefficient, warm["temperature"])
        after.append(abs(warm_adj - cold_adj))
    before_median = float(median(before))
    after_median = float(median(after))
    result["median_abs_hr_delta_before"] = before_median
    result["median_abs_hr_delta_after"] = after_median
    result["status"] = "VALIDATION_PASSED" if after_median < before_median else "VALIDATION_NO_IMPROVEMENT"
    return result


def observation_adjustment(row: dict[str, Any], summary: dict[str, Any]) -> dict[str, Any]:
    temperature = finite_temperature(row.get("temperature"))
    flags = row.get("temperature_flags") or []
    if temperature is None:
        return {"adjusted_hr": None, "adjustment_bpm": None, "reason": "MISSING_TEMPERATURE"}
    if FLAG_LARGE_SOURCE_DIFFERENCE in flags:
        return {"adjusted_hr": None, "adjustment_bpm": None, "reason": "LARGE_SOURCE_DIFFERENCE"}
    if row.get("temperature_source") != SOURCE_EXTERNAL_WEATHER:
        return {"adjusted_hr": None, "adjustment_bpm": None, "reason": "SOURCE_NOT_EXTERNAL_WEATHER"}
    if summary.get("temperature_source") != row.get("temperature_source"):
        return {"adjusted_hr": None, "adjustment_bpm": None, "reason": "SOURCE_MISMATCH"}
    low = summary.get("observed_temperature_min")
    high = summary.get("observed_temperature_max")
    if low is None or high is None or temperature < low or temperature > high:
        return {"adjusted_hr": None, "adjustment_bpm": None, "reason": "TEMPERATURE_OUTSIDE_MODEL_RANGE"}
    max_delta = summary.get("max_pair_temperature_delta")
    if max_delta is None or abs(temperature - REFERENCE_TEMPERATURE_C) > float(max_delta) + 1e-12:
        return {"adjusted_hr": None, "adjustment_bpm": None, "reason": "TEMPERATURE_DELTA_UNSUPPORTED"}
    coefficient = summary.get("coefficient_bpm_per_c")
    if coefficient is None:
        return {"adjusted_hr": None, "adjustment_bpm": None, "reason": "MODEL_QUALITY"}
    adjusted = adjusted_heart_rate(row["hr"], coefficient, temperature)
    delta = adjusted - float(row["hr"])
    if abs(delta) > MAX_ABS_ADJUSTMENT_BPM + 1e-12:
        return {"adjusted_hr": None, "adjustment_bpm": delta, "reason": "CORRECTION_OUT_OF_RANGE"}
    return {"adjusted_hr": adjusted, "adjustment_bpm": delta, "reason": None}


def _month_adjustment(
    rows: list[dict[str, Any]],
    summary: dict[str, Any],
    gate: dict[str, Any],
    relevant_count: Optional[int] = None,
    model_start: Optional[date] = None,
    model_end: Optional[date] = None,
) -> dict[str, Any]:
    exclusions: dict[str, int] = {}
    adjusted_values = []
    matched_observed = []
    adjustments = []
    if gate["qualified"]:
        for row in rows:
            if model_start and model_end and (row["local_day"] < model_start or row["local_day"] > model_end):
                exclusions["OUTSIDE_MODEL_PERIOD"] = exclusions.get("OUTSIDE_MODEL_PERIOD", 0) + 1
                continue
            result = observation_adjustment(row, summary)
            if result["reason"]:
                exclusions[result["reason"]] = exclusions.get(result["reason"], 0) + 1
                continue
            adjusted_values.append(result["adjusted_hr"])
            matched_observed.append(float(row["hr"]))
            adjustments.append(result["adjustment_bpm"])
    elif rows:
        exclusions[gate["status"]] = len(rows)

    applied = len(adjusted_values)
    eligible = len(rows) if relevant_count is None else relevant_count
    coverage = None if eligible == 0 else 100.0 * applied / eligible
    show = (
        gate["qualified"]
        and applied >= MIN_MONTH_ADJUSTED_ACTIVITIES
        and coverage is not None
        and coverage + 1e-12 >= MIN_MONTH_ADJUSTMENT_COVERAGE_PCT
    )
    status = "ADJUSTED" if show else (gate["status"] if not gate["qualified"] else "INSUFFICIENT_MONTH_COVERAGE")
    reasons = list(gate["reasons"])
    if gate["qualified"] and not show:
        reasons.append("INSUFFICIENT_MONTH_COVERAGE")
    return {
        "observed_median_hr": None if not rows else float(median([row["hr"] for row in rows])),
        "matched_observed_median_hr": None if not show else float(median(matched_observed)),
        "adjusted_median_hr": None if not show else float(median(adjusted_values)),
        "adjusted_hr_p25": None if not show else _percentile(adjusted_values, 0.25),
        "adjusted_hr_p75": None if not show else _percentile(adjusted_values, 0.75),
        "adjustment_eligible_activity_count": eligible,
        "adjustment_applied_activity_count": applied if gate["qualified"] else 0,
        "adjustment_coverage_pct": coverage,
        "median_adjustment_bpm": None if not show else float(median(adjustments)),
        "reference_temperature_c": REFERENCE_TEMPERATURE_C,
        "model_coefficient_bpm_per_c": summary.get("coefficient_bpm_per_c"),
        "model_quality": summary.get("quality"),
        "model_temperature_source": summary.get("temperature_source"),
        "adjustment_status": status,
        "adjustment_quality_reasons": reasons,
        "adjustment_exclusion_counts": exclusions,
        "adjustment_message": _message(status),
    }


def apply_temperature_adjustment(
    payload: dict[str, Any],
    history_observations: list[dict[str, Any]],
    model_loaded: dict[str, Any],
    day: date,
) -> dict[str, Any]:
    model = temperature_hr_model_from_loaded(model_loaded, day, ADJUSTMENT_MODEL_MONTHS)
    bounds = model_bounds(day, ADJUSTMENT_MODEL_MONTHS)
    by_speed = {item["target_speed_kmh"]: item for item in model["speeds"]}
    gates = {}
    for target, summary in by_speed.items():
        qualification = qualify_model(summary)
        rows = [
            row
            for row in model_loaded["observations"]
            if row["target_speed_kmh"] == target and _eligible(row, SOURCE_EXTERNAL_WEATHER)
        ]
        validation = validate_temperature_model(rows) if qualification["qualified"] else {
            "status": "VALIDATION_INSUFFICIENT_DATA",
            "train_pair_count": 0,
            "validation_pair_count": 0,
            "median_abs_hr_delta_before": None,
            "median_abs_hr_delta_after": None,
            "train_coefficient_bpm_per_c": None,
            "cutoff_day": None,
            "train_activity_count": 0,
            "test_activity_count": 0,
        }
        qualified = qualification["qualified"] and validation["status"] == "VALIDATION_PASSED"
        status = qualification["status"] if not qualification["qualified"] else validation["status"]
        if qualified:
            status = "ADJUSTED"
        gates[target] = {
            "qualified": qualified,
            "status": status,
            "reasons": qualification["reasons"] + ([] if validation["status"] == "VALIDATION_PASSED" or not qualification["qualified"] else [validation["status"]]),
            "message": _message(status if status != "VALIDATION_PASSED" else "ADJUSTED"),
            "validation": validation,
            "summary": summary,
        }

        history_by_key: dict[tuple[float, str], list[dict[str, Any]]] = {}
    for observation in history_observations:
        local_day = observation["local_day"]
        key = (observation["target_speed_kmh"], f"{local_day.year:04d}-{local_day.month:02d}")
        history_by_key.setdefault(key, []).append(observation)

    for series in payload["series"]:
        target = series["target_speed_kmh"]
        gate = gates[target]
        summary = gate["summary"]
        for point in series["points"]:
            rows = history_by_key.get((target, point["month"]), [])
            point.update(
                _month_adjustment(
                    rows,
                    summary,
                    gate,
                    relevant_count=point.get("activity_count") or len(rows),
                    model_start=bounds["start"],
                    model_end=bounds["end"],
                )
            )
            point["observed_median_hr"] = point.get("median_hr")
        series["temperature_adjustment"] = {
            "qualified": gate["qualified"],
            "status": gate["status"],
            "message": gate["message"],
            "model_pair_count": summary.get("matched_pair_count"),
            "bootstrap_lower": summary.get("bootstrap_lower"),
            "bootstrap_upper": summary.get("bootstrap_upper"),
            "coefficient_bpm_per_c": summary.get("coefficient_bpm_per_c"),
            "quality": summary.get("quality"),
            "temperature_source": summary.get("temperature_source"),
            "observed_temperature_min": summary.get("observed_temperature_min"),
            "observed_temperature_max": summary.get("observed_temperature_max"),
            "max_pair_temperature_delta": summary.get("max_pair_temperature_delta"),
            "validation": gate["validation"],
        }

    payload["temperature_adjustment"] = {
        "enabled": True,
        "retrospective": True,
        "reference_temperature_c": REFERENCE_TEMPERATURE_C,
        "max_abs_adjustment_bpm": MAX_ABS_ADJUSTMENT_BPM,
        "model_version": model["model_version"],
        "model_months": ADJUSTMENT_MODEL_MONTHS,
        "start_date": model["start_date"],
        "end_date": model["end_date"],
        "method": ADJUSTMENT_METHOD,
        "limitations": ADJUSTMENT_LIMITATIONS,
        "parameters": {
            "min_adjustment_pairs": MIN_ADJUSTMENT_PAIRS,
            "min_validation_train_pairs": MIN_VALIDATION_TRAIN_PAIRS,
            "min_validation_pairs": MIN_VALIDATION_PAIRS,
            "validation_holdout_share": VALIDATION_HOLDOUT_SHARE,
            "min_month_adjusted_activities": MIN_MONTH_ADJUSTED_ACTIVITIES,
            "min_month_adjustment_coverage_pct": MIN_MONTH_ADJUSTMENT_COVERAGE_PCT,
        },
    }
    return payload
