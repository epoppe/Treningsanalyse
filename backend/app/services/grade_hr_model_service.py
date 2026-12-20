"""Diagnostisk modell for stigning og puls ved standardisert løpsfart.

Tjenesten leser lagrede stabile segmenter på segmentnivå. Den skriver ikke,
leser ikke FIT, kaller ikke Garmin og endrer ikke observerte pulsverdier.
"""

from __future__ import annotations

import random
from collections import defaultdict
from datetime import date
from statistics import median
from typing import Any, Optional

from sqlalchemy.orm import Session

from .comparable_session_service import speed_kmh
from .segment_hr_history_service import _percentile
from .segment_hr_trend_service import (
    MAX_HEART_RATE_BPM,
    MIN_HEART_RATE_BPM,
    MIN_HEART_RATE_COVERAGE_PCT,
    MIN_SPEED_COVERAGE_PCT,
    TARGET_SPEEDS_KMH,
    _mad,
    _speed_bucket,
    load_stored_segment_rows,
)
from .steady_running_segment_service import (
    ALGORITHM_VERSION,
    MAX_ABS_MEAN_GRADE_PCT,
    MAX_GRADE_VARIABILITY_PCT,
)
from .temperature_hr_model_service import ALLOWED_MODEL_MONTHS, DEFAULT_MODEL_MONTHS, model_bounds

MODEL_VERSION = "grade-hr-v1"
MAX_SPEED_DIFF_KMH = 0.15
MIN_GRADE_DIFF_PCT = 0.5
MAX_MIDPOINT_GAP_SECONDS = 25 * 60
SENSITIVITY_MIDPOINT_GAP_SECONDS = 15 * 60
FLAT_ABS_GRADE_PCT = 0.2
MAX_ABS_MEAN_MEDIAN_GRADE_DIFF_PCT = 0.75
MAX_UNDULATION_PCT = 3.0
MIN_ACTIVITIES_LOW = 5
MIN_ACTIVITIES_MODERATE = 10
MIN_ACTIVITIES_GOOD = 20
BOOTSTRAP_SAMPLES = 1000
BOOTSTRAP_SEED = 20261221
BOOTSTRAP_MIN_ACTIVITIES = 10
HIGH_COEFFICIENT_MAD = 2.0
LIMITED_GRADE_SPAN_PCT = 1.0
ORDER_SHARE_LIMIT = 0.80
ORDER_SPLIT_COEFFICIENT_DELTA = 2.0
HIGH_MEDIAN_SPEED_DIFF_KMH = 0.10
SENSITIVITY_COEFFICIENT_DELTA = 1.0
MONTH_SHARE_LIMIT = 0.80
MIN_VALIDATION_TRAIN_ACTIVITIES = 5
MIN_VALIDATION_ACTIVITIES = 5
VALIDATION_HOLDOUT_SHARE = 0.30
SUBMODELS = ("combined", "uphill", "downhill")

METHOD = (
    "Modellen sammenligner stabile segmenter innenfor samme aktivitet og samme standardiserte hastighet. "
    "Hvert segmentpar gir én koeffisient: pulsforskjell delt på stigningsforskjell, fra lavere til høyere stigning. "
    "Hovedestimatet er medianen av disse parvise koeffisientene. "
    "Hver aktivitet bidrar med høyst ett representativt par per hastighet og delmodell. "
    "Matchingen rangerer liten hastighetsforskjell, kort tidsavstand, tydelig stigningsforskjell, "
    "sammenlignbar varighet og lav terrengvariasjon. Puls inngår ikke i valget av par."
)
LIMITATIONS = (
    "Modellen er diagnostisk. Den korrigerer ikke puls, historiske grafer eller anbefalinger. "
    "Parene er sammenlignbare bare innenfor samme løpetur og de målte kriteriene. "
    "Pulsdrift, dagsform, underlag og vind kan fortsatt påvirke resultatet. "
    "En positiv eller negativ koeffisient er en observert sammenheng, ikke en dokumentert årsakseffekt. "
    "Motbakke og utforbakke antas ikke å ha like stor og motsatt effekt. "
    "Eksisterende pulsanalyser beholder grensen på ±1,0 prosentpoeng stigning."
)


def _finite(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in {float("inf"), float("-inf")}:
        return None
    return number


def _midpoint(segment: dict[str, Any]) -> float:
    return (float(segment["start_offset_seconds"]) + float(segment["end_offset_seconds"])) / 2.0


def _terrain_variation(segment: dict[str, Any]) -> float:
    variability = _finite(segment.get("grade_variability")) or 0.0
    gain = _finite(segment.get("elevation_gain_m"))
    loss = _finite(segment.get("elevation_loss_m"))
    distance = _finite(segment.get("distance_m"))
    undulation = 0.0
    if gain is not None and loss is not None and distance is not None and distance > 0:
        undulation = (gain + loss) / distance * 100.0
    return max(variability, undulation)


def _rejection_reason(row: Any) -> Optional[str]:
    if bool(row.grade_unknown) or _finite(row.mean_grade_pct) is None:
        return "GRADE_UNKNOWN"
    heart_rate = _finite(row.mean_heart_rate)
    if heart_rate is None:
        return "MISSING_HEART_RATE"
    speed = _finite(row.mean_speed_mps)
    if speed is None or speed <= 0:
        return "MISSING_SPEED"
    if not (MIN_HEART_RATE_BPM <= heart_rate <= MAX_HEART_RATE_BPM):
        return "HEART_RATE_OUT_OF_RANGE"
    grade = float(row.mean_grade_pct)
    if abs(grade) > MAX_ABS_MEAN_GRADE_PCT + 1e-12:
        return "GRADE_OUT_OF_RANGE"
    if row.heart_rate_coverage_pct is None or float(row.heart_rate_coverage_pct) < MIN_HEART_RATE_COVERAGE_PCT:
        return "INSUFFICIENT_HEART_RATE_COVERAGE"
    if row.speed_coverage_pct is None or float(row.speed_coverage_pct) < MIN_SPEED_COVERAGE_PCT:
        return "INSUFFICIENT_SPEED_COVERAGE"
    median_grade = _finite(row.median_grade_pct)
    if median_grade is not None and abs(grade - median_grade) > MAX_ABS_MEAN_MEDIAN_GRADE_DIFF_PCT + 1e-12:
        return "MEAN_MEDIAN_GRADE_DIFF"
    variability = _finite(row.grade_variability)
    if variability is not None and variability > MAX_GRADE_VARIABILITY_PCT + 1e-12:
        return "HIGH_GRADE_VARIABILITY"
    gain = _finite(row.elevation_gain_m)
    loss = _finite(row.elevation_loss_m)
    distance = _finite(row.distance_m)
    if gain is not None and loss is not None and distance is not None and distance > 0:
        if (gain + loss) / distance * 100.0 > MAX_UNDULATION_PCT + 1e-12 and abs(grade) <= MAX_ABS_MEAN_GRADE_PCT:
            return "VARIABLE_TERRAIN"
    if _speed_bucket(speed) is None:
        return "NO_SPEED_BUCKET"
    return None


def qualify_segments(loaded: dict[str, Any]) -> dict[str, Any]:
    """Filtrer lagrede segmenter og registrer avvisning per årsak."""
    local_days = loaded["local_day_by_activity"]
    rejections: dict[str, int] = {}
    qualified = []
    rejected = 0
    for row in loaded["segments"]:
        reason = _rejection_reason(row)
        if reason is not None:
            rejections[reason] = rejections.get(reason, 0) + 1
            rejected += 1
            continue
        activity_id = str(row.activity_id)
        qualified.append(
            {
                "activity_id": activity_id,
                "local_day": local_days[activity_id],
                "segment_index": int(row.segment_index),
                "start_offset_seconds": float(row.start_offset_seconds),
                "end_offset_seconds": float(row.end_offset_seconds),
                "duration_seconds": float(row.duration_seconds or 0.0),
                "speed_kmh": float(speed_kmh(float(row.mean_speed_mps))),
                "heart_rate": float(row.mean_heart_rate),
                "grade_pct": float(row.mean_grade_pct),
                "median_grade_pct": _finite(row.median_grade_pct),
                "grade_variability": _finite(row.grade_variability),
                "elevation_gain_m": _finite(row.elevation_gain_m),
                "elevation_loss_m": _finite(row.elevation_loss_m),
                "distance_m": _finite(row.distance_m),
                "target_speed_kmh": _speed_bucket(float(row.mean_speed_mps)),
            }
        )
    return {
        "qualified": qualified,
        "rejected_segment_count": rejected,
        "rejections_by_reason": dict(sorted(rejections.items())),
        "available_segment_count": len(loaded["segments"]),
        "available_activity_count": len({str(row.activity_id) for row in loaded["segments"]}),
    }


def _is_flat(grade: float) -> bool:
    return -FLAT_ABS_GRADE_PCT - 1e-12 <= grade <= FLAT_ABS_GRADE_PCT + 1e-12


def _submodel_ok(left: dict[str, Any], right: dict[str, Any], submodel: str) -> bool:
    if submodel == "combined":
        return True
    grades = (float(left["grade_pct"]), float(right["grade_pct"]))
    if submodel == "uphill":
        return any(_is_flat(grade) for grade in grades) and any(grade > FLAT_ABS_GRADE_PCT for grade in grades)
    if submodel == "downhill":
        return any(_is_flat(grade) for grade in grades) and any(grade < -FLAT_ABS_GRADE_PCT for grade in grades)
    return False


def _pair_key(left: dict[str, Any], right: dict[str, Any]) -> tuple:
    speed_diff = abs(float(left["speed_kmh"]) - float(right["speed_kmh"]))
    time_diff = abs(_midpoint(left) - _midpoint(right))
    grade_diff = abs(float(left["grade_pct"]) - float(right["grade_pct"]))
    duration_diff = abs(float(left["duration_seconds"]) - float(right["duration_seconds"]))
    terrain = _terrain_variation(left) + _terrain_variation(right)
    first_index = min(int(left["segment_index"]), int(right["segment_index"]))
    second_index = max(int(left["segment_index"]), int(right["segment_index"]))
    return (speed_diff, time_diff, -grade_diff, duration_diff, terrain, first_index, second_index)


def _candidate_pairs(
    segments: list[dict[str, Any]],
    *,
    submodel: str,
    max_gap_seconds: float,
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    ordered = sorted(segments, key=lambda row: (row["segment_index"], row["start_offset_seconds"]))
    candidates = []
    for index, left in enumerate(ordered):
        for right in ordered[index + 1 :]:
            if abs(float(left["speed_kmh"]) - float(right["speed_kmh"])) > MAX_SPEED_DIFF_KMH + 1e-12:
                continue
            if abs(float(left["grade_pct"]) - float(right["grade_pct"])) + 1e-12 < MIN_GRADE_DIFF_PCT:
                continue
            if abs(_midpoint(left) - _midpoint(right)) > max_gap_seconds + 1e-9:
                continue
            if not _submodel_ok(left, right, submodel):
                continue
            candidates.append((left, right))
    return candidates


def select_activity_pair(
    segments: list[dict[str, Any]],
    *,
    submodel: str = "combined",
    max_gap_seconds: float = MAX_MIDPOINT_GAP_SECONDS,
) -> Optional[dict[str, Any]]:
    """Velg ett deterministisk segmentpar. Puls brukes ikke i rangeringen."""
    candidates = _candidate_pairs(segments, submodel=submodel, max_gap_seconds=max_gap_seconds)
    if not candidates:
        return None
    left, right = min(candidates, key=lambda pair: _pair_key(pair[0], pair[1]))
    return _pair_observation(left, right)


def match_speed_pairs(
    segments: list[dict[str, Any]],
    *,
    submodel: str = "combined",
    max_gap_seconds: float = MAX_MIDPOINT_GAP_SECONDS,
) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for segment in segments:
        grouped[str(segment["activity_id"])].append(segment)
    pairs = []
    for activity_id in sorted(grouped):
        selected = select_activity_pair(
            grouped[activity_id],
            submodel=submodel,
            max_gap_seconds=max_gap_seconds,
        )
        if selected is not None:
            pairs.append(selected)
    return pairs


def _pair_observation(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    higher, lower = (left, right) if float(left["grade_pct"]) >= float(right["grade_pct"]) else (right, left)
    delta_grade = float(higher["grade_pct"]) - float(lower["grade_pct"])
    delta_hr = float(higher["heart_rate"]) - float(lower["heart_rate"])
    higher_mid = _midpoint(higher)
    lower_mid = _midpoint(lower)
    return {
        "activity_id": left["activity_id"],
        "local_day": left["local_day"],
        "higher_segment_index": higher["segment_index"],
        "lower_segment_index": lower["segment_index"],
        "higher_grade_pct": float(higher["grade_pct"]),
        "lower_grade_pct": float(lower["grade_pct"]),
        "higher_grade_hr": float(higher["heart_rate"]),
        "lower_grade_hr": float(lower["heart_rate"]),
        "delta_grade": delta_grade,
        "delta_hr": delta_hr,
        "coefficient": None if abs(delta_grade) < 1e-12 else delta_hr / delta_grade,
        "speed_diff_kmh": abs(float(left["speed_kmh"]) - float(right["speed_kmh"])),
        "time_diff_seconds": abs(higher_mid - lower_mid),
        "higher_grade_first": higher_mid < lower_mid,
        "higher_grade_last": higher_mid > lower_mid,
        "higher_midpoint_seconds": higher_mid,
        "lower_midpoint_seconds": lower_mid,
        "pair_segments": (left, right),
    }


def _bootstrap_interval(coefficients: list[float]) -> tuple[Optional[float], Optional[float]]:
    if len(coefficients) < BOOTSTRAP_MIN_ACTIVITIES:
        return None, None
    rng = random.Random(BOOTSTRAP_SEED)
    medians = []
    count = len(coefficients)
    for _ in range(BOOTSTRAP_SAMPLES):
        sample = [coefficients[rng.randrange(count)] for _ in range(count)]
        medians.append(float(median(sample)))
    return _percentile(medians, 0.025), _percentile(medians, 0.975)


def _quality_from_activities(activity_count: int) -> str:
    if activity_count < MIN_ACTIVITIES_LOW:
        return "INSUFFICIENT_DATA"
    if activity_count < MIN_ACTIVITIES_MODERATE:
        return "LOW"
    if activity_count < MIN_ACTIVITIES_GOOD:
        return "MODERATE"
    return "GOOD"


def _downgrade(quality: str) -> str:
    order = ["GOOD", "MODERATE", "LOW", "INSUFFICIENT_DATA"]
    return order[min(order.index(quality) + 1, len(order) - 1)]


def _coefficient_of(pairs: list[dict[str, Any]]) -> Optional[float]:
    values = [pair["coefficient"] for pair in pairs if pair["coefficient"] is not None]
    if not values:
        return None
    return float(median(values))


def _order_split(pairs: list[dict[str, Any]]) -> dict[str, Any]:
    first = [pair for pair in pairs if pair["higher_grade_first"]]
    last = [pair for pair in pairs if pair["higher_grade_last"]]
    first_coef = _coefficient_of(first) if len(first) >= MIN_ACTIVITIES_LOW else None
    last_coef = _coefficient_of(last) if len(last) >= MIN_ACTIVITIES_LOW else None
    difference = None if first_coef is None or last_coef is None else abs(first_coef - last_coef)
    return {
        "higher_grade_first_count": len(first),
        "higher_grade_last_count": len(last),
        "higher_grade_first_coefficient": first_coef,
        "higher_grade_last_coefficient": last_coef,
        "coefficient_difference": difference,
        "substantial_difference": difference is not None and difference >= ORDER_SPLIT_COEFFICIENT_DELTA,
    }


def summarize_pairs(
    segments: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    *,
    with_sensitivity: bool,
    submodel: str,
) -> dict[str, Any]:
    coefficients = [pair["coefficient"] for pair in pairs if pair["coefficient"] is not None]
    grades = []
    for pair in pairs:
        grades.append(float(pair["higher_grade_pct"]))
        grades.append(float(pair["lower_grade_pct"]))
    if not grades:
        grades = [float(segment["grade_pct"]) for segment in segments]
    coefficient = None if not coefficients else float(median(coefficients))
    coefficient_mad = _mad(coefficients)
    lower, upper = _bootstrap_interval(coefficients)
    quality = _quality_from_activities(len(pairs))
    reasons: list[str] = []
    if quality == "INSUFFICIENT_DATA":
        reasons.append("INSUFFICIENT_ACTIVITIES")

    span = None if not grades else max(grades) - min(grades)
    if coefficient_mad is not None and coefficient_mad >= HIGH_COEFFICIENT_MAD:
        reasons.append("HIGH_COEFFICIENT_SPREAD")
    if span is not None and pairs and span < LIMITED_GRADE_SPAN_PCT:
        reasons.append("LIMITED_GRADE_SPAN")

    first_share = None if not pairs else sum(1 for pair in pairs if pair["higher_grade_first"]) / len(pairs)
    last_share = None if not pairs else sum(1 for pair in pairs if pair["higher_grade_last"]) / len(pairs)
    if first_share is not None and (first_share >= ORDER_SHARE_LIMIT or last_share >= ORDER_SHARE_LIMIT):
        reasons.append("SYSTEMATIC_SEGMENT_ORDER")

    median_speed_diff = None if not pairs else float(median([pair["speed_diff_kmh"] for pair in pairs]))
    if median_speed_diff is not None and median_speed_diff >= HIGH_MEDIAN_SPEED_DIFF_KMH:
        reasons.append("HIGH_SPEED_DIFFERENCE")

    months = sorted({f"{pair['local_day'].year:04d}-{pair['local_day'].month:02d}" for pair in pairs})
    month_counts: dict[str, int] = {}
    for pair in pairs:
        key = f"{pair['local_day'].year:04d}-{pair['local_day'].month:02d}"
        month_counts[key] = month_counts.get(key, 0) + 1
    if pairs and (len(months) <= 2 or max(month_counts.values()) / len(pairs) >= MONTH_SHARE_LIMIT):
        reasons.append("MONTH_CONCENTRATION")

    order_split = _order_split(pairs)
    if order_split["substantial_difference"]:
        reasons.append("ORDER_SPLIT_DIFFERENCE")

    sensitivity = None
    if with_sensitivity:
        shorter = match_speed_pairs(
            segments,
            submodel=submodel,
            max_gap_seconds=SENSITIVITY_MIDPOINT_GAP_SECONDS,
        )
        shorter_coef = _coefficient_of(shorter)
        sensitivity = {
            "max_midpoint_gap_seconds": SENSITIVITY_MIDPOINT_GAP_SECONDS,
            "matched_pair_count": len(shorter),
            "coefficient_bpm_per_grade_pct": shorter_coef,
            "quality": _quality_from_activities(len(shorter)),
            "sufficient": len(shorter) >= MIN_ACTIVITIES_LOW,
        }
        if (
            sensitivity["sufficient"]
            and coefficient is not None
            and shorter_coef is not None
            and (
                abs(coefficient - shorter_coef) >= SENSITIVITY_COEFFICIENT_DELTA
                or (coefficient > 0) != (shorter_coef > 0)
            )
        ):
            reasons.append("SENSITIVITY_UNSTABLE")

    downgrade_reasons = {
        "HIGH_COEFFICIENT_SPREAD",
        "LIMITED_GRADE_SPAN",
        "SYSTEMATIC_SEGMENT_ORDER",
        "HIGH_SPEED_DIFFERENCE",
        "MONTH_CONCENTRATION",
        "ORDER_SPLIT_DIFFERENCE",
        "SENSITIVITY_UNSTABLE",
    }
    if quality != "INSUFFICIENT_DATA":
        for reason in reasons:
            if reason in downgrade_reasons and quality != "LOW":
                quality = _downgrade(quality)

    if quality == "INSUFFICIENT_DATA" or len(pairs) < MIN_ACTIVITIES_LOW:
        association = "INSUFFICIENT_DATA"
    elif lower is None or upper is None or lower <= 0 <= upper:
        association = "UNCERTAIN_RELATIONSHIP"
    elif lower > 0:
        association = "POSITIVE_ASSOCIATION"
    else:
        association = "NEGATIVE_ASSOCIATION"

    max_pair_delta = max((pair["delta_grade"] for pair in pairs), default=None)
    stable_direction = association in {"POSITIVE_ASSOCIATION", "NEGATIVE_ASSOCIATION"} and quality in {"MODERATE", "GOOD"}
    expected_half = None
    expected_one = None
    if stable_direction and coefficient is not None and span is not None and max_pair_delta is not None:
        if span + 1e-12 >= 0.5 and max_pair_delta + 1e-12 >= 0.5:
            expected_half = coefficient * 0.5
        if span + 1e-12 >= 1.0 and max_pair_delta + 1e-12 >= 1.0:
            expected_one = coefficient * 1.0

    placement = []
    for pair in pairs:
        placement.append(pair["higher_midpoint_seconds"])
        placement.append(pair["lower_midpoint_seconds"])

    present = quality != "INSUFFICIENT_DATA"
    return {
        "submodel": submodel,
        "relevant_activity_count": len({segment["activity_id"] for segment in segments}),
        "qualified_segment_count": len(segments),
        "matched_pair_count": len(pairs),
        "median_grade_delta_pct": None if not pairs else float(median([pair["delta_grade"] for pair in pairs])),
        "median_hr_delta": None if not pairs else float(median([pair["delta_hr"] for pair in pairs])),
        "median_speed_diff_kmh": median_speed_diff,
        "coefficient_bpm_per_grade_pct": coefficient if present else None,
        "coefficient_mad": coefficient_mad if present else None,
        "coefficient_p25": _percentile(coefficients, 0.25) if present else None,
        "coefficient_p75": _percentile(coefficients, 0.75) if present else None,
        "positive_coefficient_share": None if not pairs or not present else sum(1 for value in coefficients if value > 0) / len(coefficients),
        "observed_grade_min": None if not grades else min(grades),
        "observed_grade_max": None if not grades else max(grades),
        "max_pair_grade_delta_pct": max_pair_delta,
        "represented_months": len(months),
        "higher_grade_first_share": first_share,
        "higher_grade_last_share": last_share,
        "median_time_diff_seconds": None if not pairs else float(median([pair["time_diff_seconds"] for pair in pairs])),
        "median_segment_midpoint_seconds": None if not placement else float(median(placement)),
        "order_split": order_split,
        "bootstrap_lower": lower if present else None,
        "bootstrap_upper": upper if present else None,
        "quality": quality,
        "quality_reasons": reasons,
        "association_status": association if present or quality == "INSUFFICIENT_DATA" else association,
        "sensitivity_analysis": sensitivity,
        "expected_hr_delta_0_5": expected_half if present else None,
        "expected_hr_delta_1_0": expected_one if present else None,
        "estimate_presented": present and coefficient is not None,
    }


def validate_grade_model(pairs: list[dict[str, Any]]) -> dict[str, Any]:
    """Kronologisk hold-out. Koeffisienten estimeres bare på treningsaktiviteter."""
    ordered = sorted(pairs, key=lambda pair: (pair["local_day"], pair["activity_id"]))
    empty = {
        "training_activity_count": 0,
        "validation_activity_count": 0,
        "median_absolute_error_before": None,
        "median_absolute_error_after": None,
        "improvement_pct": None,
        "validation_status": "VALIDATION_INSUFFICIENT_DATA",
        "train_coefficient_bpm_per_grade_pct": None,
        "cutoff_day": None,
    }
    if len(ordered) < 4:
        return empty
    split = max(1, int(len(ordered) * (1 - VALIDATION_HOLDOUT_SHARE)))
    if split >= len(ordered):
        return empty
    cutoff = ordered[split]["local_day"]
    train = [pair for pair in ordered if pair["local_day"] < cutoff]
    test = [pair for pair in ordered if pair["local_day"] >= cutoff]
    if not train or not test:
        return empty
    train_ids = {pair["activity_id"] for pair in train}
    test_ids = {pair["activity_id"] for pair in test}
    if train_ids & test_ids:
        return empty
    if any(pair["local_day"] >= cutoff for pair in train) or any(pair["local_day"] < cutoff for pair in test):
        return empty
    coefficient = _coefficient_of(train)
    result = {
        **empty,
        "training_activity_count": len(train),
        "validation_activity_count": len(test),
        "train_coefficient_bpm_per_grade_pct": coefficient,
        "cutoff_day": cutoff.isoformat(),
    }
    if (
        coefficient is None
        or len(train) < MIN_VALIDATION_TRAIN_ACTIVITIES
        or len(test) < MIN_VALIDATION_ACTIVITIES
    ):
        return result
    before = [abs(float(pair["delta_hr"])) for pair in test]
    after = [abs(float(pair["delta_hr"]) - float(coefficient) * float(pair["delta_grade"])) for pair in test]
    before_median = float(median(before))
    after_median = float(median(after))
    improvement = None if before_median <= 0 else 100.0 * (before_median - after_median) / before_median
    result["median_absolute_error_before"] = before_median
    result["median_absolute_error_after"] = after_median
    result["improvement_pct"] = improvement
    result["validation_status"] = (
        "VALIDATION_PASSED" if after_median < before_median else "VALIDATION_NO_IMPROVEMENT"
    )
    return result


def _empty_submodel(submodel: str) -> dict[str, Any]:
    return {
        "submodel": submodel,
        "relevant_activity_count": 0,
        "qualified_segment_count": 0,
        "matched_pair_count": 0,
        "median_grade_delta_pct": None,
        "median_hr_delta": None,
        "median_speed_diff_kmh": None,
        "coefficient_bpm_per_grade_pct": None,
        "coefficient_mad": None,
        "coefficient_p25": None,
        "coefficient_p75": None,
        "positive_coefficient_share": None,
        "observed_grade_min": None,
        "observed_grade_max": None,
        "max_pair_grade_delta_pct": None,
        "represented_months": 0,
        "higher_grade_first_share": None,
        "higher_grade_last_share": None,
        "median_time_diff_seconds": None,
        "median_segment_midpoint_seconds": None,
        "order_split": {
            "higher_grade_first_count": 0,
            "higher_grade_last_count": 0,
            "higher_grade_first_coefficient": None,
            "higher_grade_last_coefficient": None,
            "coefficient_difference": None,
            "substantial_difference": False,
        },
        "bootstrap_lower": None,
        "bootstrap_upper": None,
        "quality": "INSUFFICIENT_DATA",
        "quality_reasons": ["INSUFFICIENT_ACTIVITIES"],
        "association_status": "INSUFFICIENT_DATA",
        "sensitivity_analysis": None,
        "expected_hr_delta_0_5": None,
        "expected_hr_delta_1_0": None,
        "estimate_presented": False,
    }


def grade_hr_model_from_loaded(loaded: dict[str, Any], day: date, months: int = DEFAULT_MODEL_MONTHS) -> dict[str, Any]:
    if months not in ALLOWED_MODEL_MONTHS:
        raise ValueError("months må være 12, 24 eller 36")
    bounds = model_bounds(day, months)
    qualified = qualify_segments(loaded)
    # Modellvinduet er bindende selv om innlastede segmenter dekker et lengre historikkvindu.
    windowed = [
        row
        for row in qualified["qualified"]
        if bounds["start"] <= row["local_day"] <= bounds["end"]
    ]
    speeds = []
    for target in TARGET_SPEEDS_KMH:
        rows = [row for row in windowed if row["target_speed_kmh"] == target]
        speed_payload = {
            "target_speed_kmh": target,
            "relevant_activity_count": len({row["activity_id"] for row in rows}),
            "qualified_segment_count": len(rows),
        }
        if not rows:
            speed_payload.update(
                {
                    "combined": _empty_submodel("combined"),
                    "uphill": _empty_submodel("uphill"),
                    "downhill": _empty_submodel("downhill"),
                    "validation": validate_grade_model([]),
                    "status": "NO_SEGMENTS_AT_SPEED",
                }
            )
            speeds.append(speed_payload)
            continue
        for submodel in SUBMODELS:
            pairs = match_speed_pairs(rows, submodel=submodel)
            summary = summarize_pairs(rows, pairs, with_sensitivity=True, submodel=submodel)
            if submodel != "combined" and not summary["estimate_presented"]:
                summary["coefficient_bpm_per_grade_pct"] = None
                summary["estimate_presented"] = False
            speed_payload[submodel] = summary
            if submodel == "combined":
                speed_payload["validation"] = validate_grade_model(pairs)
        speed_payload["status"] = (
            "INSUFFICIENT_DATA"
            if speed_payload["combined"]["quality"] == "INSUFFICIENT_DATA"
            else "VALID"
        )
        speeds.append(speed_payload)

    status = "VALID"
    if not loaded["any_state"] and loaded["relevant_count"] == 0:
        status = "NO_HISTORICAL_SEGMENTS"
    elif loaded["stale_ids"] and not windowed:
        status = "STALE_SEGMENT_RESULTS"
    elif not windowed:
        status = "NO_QUALIFIED_SEGMENTS"

    return {
        "reference_day": day.isoformat(),
        "months": months,
        "start_date": bounds["start"].isoformat(),
        "end_date": bounds["end"].isoformat(),
        "model_version": MODEL_VERSION,
        "algorithm_version": ALGORITHM_VERSION,
        "parameter_hash": loaded["current_hash"],
        "relevant_activity_count": loaded["relevant_count"],
        "available_activity_count": qualified["available_activity_count"],
        "available_segment_count": qualified["available_segment_count"],
        "qualified_segment_count": len(qualified["qualified"]),
        "rejected_segment_count": qualified["rejected_segment_count"],
        "rejections_by_reason": qualified["rejections_by_reason"],
        "matching_criteria": {
            "same_activity": True,
            "same_speed_bucket": True,
            "max_speed_diff_kmh": MAX_SPEED_DIFF_KMH,
            "min_grade_diff_pct": MIN_GRADE_DIFF_PCT,
            "max_midpoint_gap_seconds": MAX_MIDPOINT_GAP_SECONDS,
            "sensitivity_midpoint_gap_seconds": SENSITIVITY_MIDPOINT_GAP_SECONDS,
            "flat_abs_grade_pct": FLAT_ABS_GRADE_PCT,
            "one_pair_per_activity_speed_submodel": True,
            "ranking": [
                "speed_diff",
                "time_diff",
                "grade_diff_desc",
                "duration_diff",
                "terrain_variation",
                "segment_index",
            ],
        },
        "quality_rules": {
            "max_abs_mean_grade_pct": MAX_ABS_MEAN_GRADE_PCT,
            "existing_hr_analysis_max_abs_grade_pct": 1.0,
            "max_abs_mean_median_grade_diff_pct": MAX_ABS_MEAN_MEDIAN_GRADE_DIFF_PCT,
            "max_grade_variability_pct": MAX_GRADE_VARIABILITY_PCT,
            "max_undulation_pct": MAX_UNDULATION_PCT,
            "min_heart_rate_coverage_pct": MIN_HEART_RATE_COVERAGE_PCT,
            "min_speed_coverage_pct": MIN_SPEED_COVERAGE_PCT,
        },
        "parameters": {
            "bootstrap_samples": BOOTSTRAP_SAMPLES,
            "bootstrap_seed": BOOTSTRAP_SEED,
            "bootstrap_min_activities": BOOTSTRAP_MIN_ACTIVITIES,
            "high_coefficient_mad": HIGH_COEFFICIENT_MAD,
            "limited_grade_span_pct": LIMITED_GRADE_SPAN_PCT,
            "order_share_limit": ORDER_SHARE_LIMIT,
            "order_split_coefficient_delta": ORDER_SPLIT_COEFFICIENT_DELTA,
            "high_median_speed_diff_kmh": HIGH_MEDIAN_SPEED_DIFF_KMH,
            "sensitivity_coefficient_delta": SENSITIVITY_COEFFICIENT_DELTA,
            "month_share_limit": MONTH_SHARE_LIMIT,
            "heuristic_note": "Tersklene er operative heuristikker, ikke kalibrerte fysiologiske grenser.",
        },
        "method": METHOD,
        "limitations": LIMITATIONS,
        "status": status,
        "speeds": speeds,
    }


def grade_hr_model(db: Session, day: date, months: int = DEFAULT_MODEL_MONTHS) -> dict[str, Any]:
    if months not in ALLOWED_MODEL_MONTHS:
        raise ValueError("months må være 12, 24 eller 36")
    bounds = model_bounds(day, months)
    loaded = load_stored_segment_rows(db, day, bounds["start"], bounds["end"])
    return grade_hr_model_from_loaded(loaded, day, months)
