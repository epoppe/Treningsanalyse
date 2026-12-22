"""Samlet deknings- og kvalitetskontroll for restitusjonsanalyser.

Leser resultatene fra de eksisterende analysetjenestene. Beregner ikke
korrelasjoner på nytt og skriver ingenting.
"""

from __future__ import annotations

import time
from datetime import date
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from ..storage import DataStorage
from .hrv_speed_response_service import hrv_speed_response
from .load_speed_response_service import history_window
from .quality_session_spacing_response_service import quality_session_spacing_response
from .resting_hr_speed_response_service import resting_hr_speed_response
from .segment_speed_at_hr_service import TARGET_HEART_RATES_BPM, load_speed_observations
from .sleep_speed_response_service import sleep_speed_response

RECOVERY_MONTHS = 12
SPACING_MONTHS = 36
DEFAULT_TARGET_HR_BPM = 150.0

ANALYSIS_SLEEP = "SLEEP_DURATION"
ANALYSIS_CUMULATIVE = "CUMULATIVE_SLEEP_DEVIATION"
ANALYSIS_HRV = "NIGHTLY_HRV"
ANALYSIS_RESTING = "RESTING_HR_DEVIATION"
ANALYSIS_SPACING = "QUALITY_SESSION_SPACING"
ANALYSIS_IDS = (
    ANALYSIS_SLEEP,
    ANALYSIS_CUMULATIVE,
    ANALYSIS_HRV,
    ANALYSIS_RESTING,
    ANALYSIS_SPACING,
)

STATUS_VALID = "VALID"
STATUS_INSUFFICIENT = "INSUFFICIENT_DATA"
STATUS_UNAVAILABLE = "UNAVAILABLE"
STATUS_ERROR = "ERROR"
STATUS_PARTIAL = "PARTIAL"

SPEED_REASONS = {
    "MISSING_SPEED_OBSERVATION",
}
SOURCE_REASONS = {
    "MISSING_SLEEP_DATA",
    "MISSING_LAST_NIGHT_SLEEP",
    "MISSING_EARLIER_NIGHTS",
    "MISSING_HRV",
    "MISSING_RESTING_HR",
    "MISSING_PREVIOUS_QUALITY_SESSION",
    "INCOMPLETE_ACTIVITY",
}
TIME_REASONS = {
    "DATE_ONLY_SLEEP_MATCH",
    "UNCERTAIN_TIME_MATCH",
    "UNCERTAIN_DATE_MATCH",
    "WAKE_AFTER_ACTIVITY_START",
    "SLEEP_MATCH_OUTSIDE_24H",
    "INVALID_ACTIVITY_START",
    "INVALID_SLEEP_TIMESTAMP",
    "CONFLICTING_SLEEP_TIMES",
    "CONFLICTING_SLEEP_RECORDS",
    "MISSING_TIMESTAMP",
    "OVERLAPPING_ACTIVITIES",
    "INVALID_INTERVAL",
}
BASELINE_REASONS = {"INSUFFICIENT_BASELINE_HISTORY"}
METHOD_REASONS = {
    "MISSING_SLEEP_DURATION",
    "INVALID_SLEEP_DURATION",
    "ZERO_SLEEP_DURATION",
    "SLEEP_DURATION_OUT_OF_RANGE",
    "POOR_HRV_QUALITY",
    "UNKNOWN_HRV_SOURCE",
    "INVALID_HRV",
    "CONFLICTING_HRV_MEASUREMENTS",
    "POOR_RESTING_HR_QUALITY",
    "INVALID_RESTING_HR",
    "MANUAL_RESTING_HR",
    "UNKNOWN_MEASUREMENT_METHOD",
    "CONFLICTING_RESTING_HR",
    "INTERVAL_OUTSIDE_BOUNDS",
    "UNCERTAIN_CLASSIFICATION",
    "INTERVENING_HARD_SESSION",
    "MULTIPLE_ACTIVITIES_AFTER_SAME_SLEEP",
    "MULTIPLE_ACTIVITIES_ON_SAME_WAKE_DATE",
    "MULTIPLE_ACTIVITIES_AFTER_SAME_NIGHT",
    "MULTIPLE_ACTIVITIES_SAME_DAY",
}

LIMITATIONS = (
    "Oversikten beskriver datagrunnlaget for de eksisterende restitusjonsanalysene. "
    "Ulike analyseperioder er ikke direkte sammenlignbare. "
    "Metodekrav oppfylt betyr bare at den eksisterende metoden kunne beregne en korrelasjon. "
    "Det er ikke dokumentasjon på årsakseffekt, og korrelasjonene rangeres ikke. "
    "Manglende registreringer tolkes ikke som synkroniseringsfeil eller manglende trening. "
    "Eksklusjonsårsaker kan overlappe og skal ikke summeres."
)


def _metric(
    name: str,
    numerator: Optional[int],
    denominator: Optional[int],
    denominator_unit: str,
    percentage: Optional[float],
) -> dict[str, Any]:
    if denominator == 0:
        percentage = None
    return {
        "name": name,
        "numerator": numerator,
        "denominator": denominator,
        "denominator_unit": denominator_unit,
        "percentage": percentage,
    }


def _normalize_status(raw: Any) -> str:
    if raw == STATUS_VALID:
        return STATUS_VALID
    if raw == STATUS_UNAVAILABLE:
        return STATUS_UNAVAILABLE
    if raw == STATUS_ERROR:
        return STATUS_ERROR
    return STATUS_INSUFFICIENT


def _stage_for(reason: str) -> str:
    if reason in SPEED_REASONS:
        return "SPEED"
    if reason in SOURCE_REASONS:
        return "SOURCE"
    if reason in TIME_REASONS:
        return "TIME_LINK"
    if reason in BASELINE_REASONS:
        return "BASELINE"
    if reason in METHOD_REASONS:
        return "METHOD"
    return "OTHER"


def _bottlenecks(exclusion_counts: dict[str, int]) -> list[dict[str, Any]]:
    ordered = sorted(
        (
            (int(count), str(reason), _stage_for(str(reason)))
            for reason, count in exclusion_counts.items()
            if int(count) > 0
        ),
        key=lambda item: (-item[0], item[1]),
    )
    return [{"reason": reason, "count": count, "stage": stage} for count, reason, stage in ordered]


def _group_counts(groups: Any, count_key: str) -> dict[str, int]:
    if not isinstance(groups, list):
        return {}
    counts: dict[str, int] = {}
    for group in groups:
        if isinstance(group, dict) and group.get("group") is not None:
            counts[str(group["group"])] = int(group.get(count_key) or 0)
    return counts


def _primary_reason(status: str, correlation_reasons: list[str], bottlenecks: list[dict[str, Any]]) -> Optional[str]:
    if status == STATUS_ERROR:
        return "CALCULATION_ERROR"
    if status == STATUS_UNAVAILABLE:
        return "ANALYSIS_UNAVAILABLE"
    if status == STATUS_VALID:
        return None
    if correlation_reasons:
        return correlation_reasons[0]
    if bottlenecks:
        return str(bottlenecks[0]["reason"])
    return STATUS_INSUFFICIENT


def _error_row(analysis_id: str, months: int, as_of: date, observation_unit: str) -> dict[str, Any]:
    window = history_window(as_of, months)
    return {
        "analysis_id": analysis_id,
        "status": STATUS_ERROR,
        "observation_unit": observation_unit,
        "analysis_period": {
            "as_of_date": as_of.isoformat(),
            "months": months,
            "start": window["start"].isoformat(),
            "end": window["end"].isoformat(),
        },
        "valid_observation_count": None,
        "source_coverage": None,
        "coverage_metrics": [],
        "coverage": {},
        "correlation_status": STATUS_ERROR,
        "spearman_rho": None,
        "correlation_quality_reasons": [],
        "quality_reasons": [],
        "limitations": None,
        "exclusion_counts": {},
        "bottlenecks": [],
        "minimum_requirements": {},
        "group_counts": {},
        "first_observation_date": None,
        "last_observation_date": None,
        "primary_reason": "CALCULATION_ERROR",
        "error_message": "Analysen kunne ikke beregnes.",
    }


def _unavailable_row(analysis_id: str, period: dict[str, Any], observation_unit: str) -> dict[str, Any]:
    row = _error_row(analysis_id, int(period["months"]), date.fromisoformat(period["as_of_date"]), observation_unit)
    row["status"] = STATUS_UNAVAILABLE
    row["correlation_status"] = STATUS_UNAVAILABLE
    row["primary_reason"] = "ANALYSIS_UNAVAILABLE"
    row["error_message"] = "Analysen er ikke tilgjengelig i dette svaret."
    row["analysis_period"] = period
    return row


def _row_from_payload(
    analysis_id: str,
    payload: dict[str, Any],
    *,
    period: dict[str, Any],
    observation_unit: str,
    coverage_metrics: list[dict[str, Any]],
    source_coverage: Optional[dict[str, Any]],
    group_key: Optional[str],
    group_count_key: str,
    minimum_requirements: dict[str, Any],
) -> dict[str, Any]:
    coverage_value = payload.get("coverage")
    correlation_value = payload.get("correlation")
    coverage: dict[str, Any] = coverage_value if isinstance(coverage_value, dict) else {}
    correlation: dict[str, Any] = correlation_value if isinstance(correlation_value, dict) else {}
    status = _normalize_status(correlation.get("status") or payload.get("status"))
    correlation_reasons = list(correlation.get("quality_reasons") or [])
    exclusion_counts = dict(coverage.get("exclusion_counts") or {})
    bottlenecks = _bottlenecks(exclusion_counts)
    valid_count = coverage.get("valid_observation_count")
    if analysis_id == ANALYSIS_SPACING:
        valid_count = coverage.get("valid_pair_count")
    return {
        "analysis_id": analysis_id,
        "status": status,
        "observation_unit": observation_unit,
        "analysis_period": period,
        "valid_observation_count": valid_count,
        "source_coverage": source_coverage,
        "coverage_metrics": coverage_metrics,
        "coverage": {
            key: coverage.get(key)
            for key in coverage
            if key != "exclusion_counts"
        },
        "correlation_status": status,
        "spearman_rho": correlation.get("spearman_rho"),
        "correlation_quality_reasons": correlation_reasons,
        "quality_reasons": list(payload.get("quality_reasons") or []),
        "limitations": payload.get("limitations"),
        "exclusion_counts": exclusion_counts,
        "bottlenecks": bottlenecks,
        "minimum_requirements": minimum_requirements,
        "group_counts": _group_counts(payload.get(group_key) if group_key else None, group_count_key),
        "first_observation_date": coverage.get("first_observation_date"),
        "last_observation_date": coverage.get("last_observation_date"),
        "primary_reason": _primary_reason(status, correlation_reasons, bottlenecks),
        "error_message": None,
    }


def _sleep_row(payload: dict[str, Any]) -> dict[str, Any]:
    coverage = payload["coverage"]
    correlation = payload["correlation"]
    eligible = int(coverage["eligible_activity_count"])
    return _row_from_payload(
        ANALYSIS_SLEEP,
        payload,
        period=payload["analysis_period"],
        observation_unit="runs",
        coverage_metrics=[
            _metric(
                "sleep_coverage_pct",
                int(coverage["valid_observation_count"]),
                eligible,
                "eligible_activities",
                coverage.get("sleep_coverage_pct"),
            ),
            _metric(
                "matched_sleep_share_pct",
                int(coverage["matched_sleep_count"]),
                eligible,
                "eligible_activities",
                None if eligible == 0 else 100.0 * int(coverage["matched_sleep_count"]) / eligible,
            ),
        ],
        source_coverage=_metric(
            "matched_sleep_share_pct",
            int(coverage["matched_sleep_count"]),
            eligible,
            "eligible_activities",
            None if eligible == 0 else 100.0 * int(coverage["matched_sleep_count"]) / eligible,
        ),
        group_key="sleep_groups",
        group_count_key="activity_count",
        minimum_requirements={
            "minimum_observations": correlation.get("minimum_observations"),
            "minimum_span_days": correlation.get("minimum_span_days"),
            "minimum_sleep_iqr_hours": correlation.get("minimum_sleep_iqr_hours"),
        },
    )


def _cumulative_row(payload: dict[str, Any], period: dict[str, Any]) -> dict[str, Any]:
    coverage = payload["coverage"]
    correlation = payload["correlation"]
    eligible = int(coverage["eligible_activity_count"])
    row_payload = {
        **payload,
        "analysis_period": period,
    }
    return _row_from_payload(
        ANALYSIS_CUMULATIVE,
        row_payload,
        period=period,
        observation_unit="runs",
        coverage_metrics=[
            _metric(
                "three_night_coverage_pct",
                int(coverage["complete_three_night_count"]),
                eligible,
                "eligible_activities",
                coverage.get("three_night_coverage_pct"),
            ),
            _metric(
                "analysis_coverage_pct",
                int(coverage["valid_observation_count"]),
                eligible,
                "eligible_activities",
                coverage.get("analysis_coverage_pct"),
            ),
        ],
        source_coverage=_metric(
            "matched_last_night_share_pct",
            int(coverage["matched_last_night_count"]),
            eligible,
            "eligible_activities",
            None if eligible == 0 else 100.0 * int(coverage["matched_last_night_count"]) / eligible,
        ),
        group_key="sleep_groups",
        group_count_key="activity_count",
        minimum_requirements={
            "minimum_observations": correlation.get("minimum_observations"),
            "minimum_span_days": correlation.get("minimum_span_days"),
            "minimum_deviation_iqr_hours": correlation.get("minimum_deviation_iqr_hours"),
            "minimum_baseline_nights": (payload.get("baseline_method") or {}).get("minimum_valid_nights"),
        },
    )


def _hrv_row(payload: dict[str, Any]) -> dict[str, Any]:
    coverage = payload["coverage"]
    correlation = payload["correlation"]
    eligible = int(coverage["eligible_activity_count"])
    selected = coverage.get("selected_night_count")
    if selected is None:
        raise ValueError("selected_night_count mangler")
    selected_count = int(selected)
    return _row_from_payload(
        ANALYSIS_HRV,
        payload,
        period=payload["analysis_period"],
        observation_unit="nights",
        coverage_metrics=[
            _metric(
                "hrv_coverage_pct",
                int(coverage["matched_hrv_count"]),
                eligible,
                "eligible_activities",
                coverage.get("hrv_coverage_pct"),
            ),
            _metric(
                "baseline_coverage_pct",
                int(coverage["valid_baseline_count"]),
                selected_count,
                "selected_nights",
                coverage.get("baseline_coverage_pct"),
            ),
        ],
        source_coverage=_metric(
            "hrv_coverage_pct",
            int(coverage["matched_hrv_count"]),
            eligible,
            "eligible_activities",
            coverage.get("hrv_coverage_pct"),
        ),
        group_key="hrv_groups",
        group_count_key="activity_count",
        minimum_requirements={
            "minimum_observations": correlation.get("minimum_observations"),
            "minimum_span_days": correlation.get("minimum_span_days"),
            "minimum_deviation_iqr_pct": correlation.get("minimum_deviation_iqr_pct"),
            "minimum_baseline_nights": (payload.get("baseline_method") or {}).get("minimum_valid_nights"),
        },
    )


def _resting_row(payload: dict[str, Any]) -> dict[str, Any]:
    coverage = payload["coverage"]
    correlation = payload["correlation"]
    eligible = int(coverage["eligible_activity_count"])
    eligible_days = int(coverage["eligible_day_count"])
    return _row_from_payload(
        ANALYSIS_RESTING,
        payload,
        period=payload["analysis_period"],
        observation_unit="run_days",
        coverage_metrics=[
            _metric(
                "resting_hr_coverage_pct",
                int(coverage["matched_resting_hr_count"]),
                eligible,
                "eligible_activities",
                coverage.get("resting_hr_coverage_pct"),
            ),
            _metric(
                "analysis_coverage_pct",
                int(coverage["valid_observation_count"]),
                eligible_days,
                "eligible_run_days",
                coverage.get("analysis_coverage_pct"),
            ),
        ],
        source_coverage=_metric(
            "resting_hr_coverage_pct",
            int(coverage["matched_resting_hr_count"]),
            eligible,
            "eligible_activities",
            coverage.get("resting_hr_coverage_pct"),
        ),
        group_key="resting_hr_groups",
        group_count_key="activity_count",
        minimum_requirements={
            "minimum_observations": correlation.get("minimum_observations"),
            "minimum_span_days": correlation.get("minimum_span_days"),
            "minimum_deviation_iqr_bpm": correlation.get("minimum_deviation_iqr_bpm"),
            "minimum_baseline_days": (payload.get("baseline_method") or {}).get("minimum_valid_days"),
        },
    )


def _spacing_row(payload: dict[str, Any]) -> dict[str, Any]:
    coverage = payload["coverage"]
    correlation = payload["correlation"]
    candidates = int(coverage["candidate_pair_count"])
    return _row_from_payload(
        ANALYSIS_SPACING,
        payload,
        period=payload["analysis_period"],
        observation_unit="session_pairs",
        coverage_metrics=[
            _metric(
                "pair_coverage_pct",
                int(coverage["valid_pair_count"]),
                candidates,
                "candidate_pairs",
                coverage.get("pair_coverage_pct"),
            ),
        ],
        source_coverage=_metric(
            "pair_coverage_pct",
            int(coverage["valid_pair_count"]),
            candidates,
            "candidate_pairs",
            coverage.get("pair_coverage_pct"),
        ),
        group_key="interval_groups",
        group_count_key="session_pair_count",
        minimum_requirements={
            "minimum_pairs": correlation.get("minimum_pairs"),
            "minimum_span_days": correlation.get("minimum_span_days"),
            "minimum_interval_iqr_hours": correlation.get("minimum_interval_iqr_hours"),
        },
    )


def _run_analysis(
    db: Session,
    analysis_id: str,
    months: int,
    as_of: date,
    observation_unit: str,
    builder: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    try:
        return builder()
    except Exception:
        db.rollback()
        return _error_row(analysis_id, months, as_of, observation_unit)


def _overview_status(rows: list[dict[str, Any]]) -> str:
    statuses = [row["status"] for row in rows]
    if statuses and all(status == STATUS_ERROR for status in statuses):
        return STATUS_ERROR
    if any(status == STATUS_ERROR for status in statuses):
        return STATUS_PARTIAL
    if statuses and all(status == STATUS_VALID for status in statuses):
        return STATUS_VALID
    if any(status == STATUS_UNAVAILABLE for status in statuses) and not any(
        status == STATUS_INSUFFICIENT for status in statuses
    ):
        return STATUS_UNAVAILABLE
    return STATUS_INSUFFICIENT


def recovery_analysis_coverage(
    db: Session,
    as_of: date,
    target_hr_bpm: float = DEFAULT_TARGET_HR_BPM,
    storage: Optional[DataStorage] = None,
    use_fit_interval_fallback: bool = False,
    use_manual_session_reviews: bool = False,
) -> dict[str, Any]:
    started = time.perf_counter()
    target = float(target_hr_bpm)
    if target not in TARGET_HEART_RATES_BPM:
        raise ValueError("target_hr_bpm må være 120, 130, 140, 150, 160 eller 170")

    recovery_window = history_window(as_of, RECOVERY_MONTHS)
    spacing_window = history_window(as_of, SPACING_MONTHS)
    segment_load_count = 0
    sleep_calculation_count = 0

    recovery_loaded = load_speed_observations(db, as_of, recovery_window["start"], recovery_window["end"])
    segment_load_count += 1
    spacing_loaded = load_speed_observations(db, as_of, spacing_window["start"], spacing_window["end"])
    segment_load_count += 1

    sleep_payload: Optional[dict[str, Any]] = None

    def build_sleep() -> dict[str, Any]:
        nonlocal sleep_payload, sleep_calculation_count
        sleep_payload = sleep_speed_response(db, as_of, RECOVERY_MONTHS, target, loaded=recovery_loaded)
        sleep_calculation_count += 1
        return _sleep_row(sleep_payload)

    sleep_row = _run_analysis(db, ANALYSIS_SLEEP, RECOVERY_MONTHS, as_of, "runs", build_sleep)

    def build_cumulative() -> dict[str, Any]:
        if sleep_payload is None:
            return _unavailable_row(
                ANALYSIS_CUMULATIVE,
                sleep_row["analysis_period"],
                "runs",
            )
        cumulative = sleep_payload.get("cumulative_sleep_response")
        if not isinstance(cumulative, dict):
            return _unavailable_row(ANALYSIS_CUMULATIVE, sleep_payload["analysis_period"], "runs")
        return _cumulative_row(cumulative, sleep_payload["analysis_period"])

    cumulative_row = _run_analysis(db, ANALYSIS_CUMULATIVE, RECOVERY_MONTHS, as_of, "runs", build_cumulative)
    hrv_row = _run_analysis(
        db,
        ANALYSIS_HRV,
        RECOVERY_MONTHS,
        as_of,
        "nights",
        lambda: _hrv_row(hrv_speed_response(db, as_of, RECOVERY_MONTHS, target, loaded=recovery_loaded)),
    )
    resting_row = _run_analysis(
        db,
        ANALYSIS_RESTING,
        RECOVERY_MONTHS,
        as_of,
        "run_days",
        lambda: _resting_row(resting_hr_speed_response(db, as_of, RECOVERY_MONTHS, target, loaded=recovery_loaded)),
    )
    spacing_row = _run_analysis(
        db,
        ANALYSIS_SPACING,
        SPACING_MONTHS,
        as_of,
        "session_pairs",
        lambda: _spacing_row(
            quality_session_spacing_response(
                db,
                as_of,
                SPACING_MONTHS,
                target,
                storage,
                use_fit_interval_fallback,
                use_manual_session_reviews,
                loaded=spacing_loaded,
            )
        ),
    )

    rows = [sleep_row, cumulative_row, hrv_row, resting_row, spacing_row]
    status_counts = {
        STATUS_VALID: 0,
        STATUS_INSUFFICIENT: 0,
        STATUS_UNAVAILABLE: 0,
        STATUS_ERROR: 0,
    }
    for row in rows:
        status_counts[row["status"]] = status_counts.get(row["status"], 0) + 1

    return {
        "status": _overview_status(rows),
        "as_of_date": as_of.isoformat(),
        "target_hr_bpm": target,
        "classification_basis": {
            "use_fit_interval_fallback": bool(use_fit_interval_fallback),
            "use_manual_session_reviews": bool(use_manual_session_reviews),
        },
        "analysis_count": len(rows),
        "analyses": rows,
        "status_counts": status_counts,
        "segment_load_count": segment_load_count,
        "sleep_calculation_count": sleep_calculation_count,
        "limitations": LIMITATIONS,
        "calculation_seconds": round(time.perf_counter() - started, 4),
    }
