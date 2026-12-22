"""Eksplorativ sammenheng mellom klassifiserte VO2-intervalløkter og fart ved samme puls.

Gjenbruker analyseblokker, klassifisering og historiske terskler fra terskelanalysen.
Skriver ingenting og kaller ikke Garmin.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..storage import DataStorage
from .classified_session_basis import (
    MIN_CLASSIFICATION_COVERAGE_PCT,
    MIN_RUNNING_ACTIVITIES,
    classify_running_activities,
    load_period_classifications,
    load_running_activities,
    manual_review_block_diagnostics,
    manual_review_summary,
)
from .load_speed_response_service import (
    DEFAULT_MONTHS,
    DEFAULT_TARGET_HR_BPM,
    LOAD_DAYS,
    MIN_BLOCKS_FOR_CORRELATION,
    _correlation,
    load_speed_response,
    spearman_rho,
)
from .individual_session_frequency_service import analyze_vo2_individual_frequencies
from .vo2_dose_response_service import analyze_vo2_dose_response
from .vo2_work_duration_response_service import analyze_work_duration_response, block_work_duration

MIN_VO2_LEVELS = 3
HIGH_CONFOUNDING_ABS_RHO = 0.7
LOAD_WEEKS = LOAD_DAYS / 7
VO2_SESSION_TYPE = "vo2_intervals"
THRESHOLD_SESSION_TYPE = "threshold"

METHOD = (
    "Analyseblokkene er de samme 70-dagersblokkene som threshold-speed-response: "
    "21 dagers referanse, 28 dagers belastning og 21 dagers oppfølging. "
    "Prestasjonsendringen er den samme observerte prosentvise endringen i løpsfart ved målpulsen. "
    "I belastningsperioden telles løpeaktiviteter klassifisert som vo2_intervals av SessionClassifierService. "
    "Terskler hentes etter lokal observasjonsdato, og senere terskelverdier brukes ikke. "
    "En aktivitet telles høyst én gang, uavhengig av antall arbeidsdrag. "
    "Hele øktens varighet rapporteres som løpstid, ikke som tid ved VO2max. "
    "En blokk må allerede være godkjent av load-speed-response, ha minst én relevant løpeaktivitet, "
    "minst 80 prosent klassifiseringsdekning og dokumenterbar historisk klassifisering. "
    "Spearman-rangkorrelasjon krever minst 8 gyldige blokker, minst 3 ulike antall VO2-økter "
    "og variasjon i fartsendringen."
)
LIMITATIONS = (
    "Analysen er eksplorativ og beskriver historisk samvariasjon, ikke en dokumentert effekt av VO2-trening. "
    "Klassifiseringen vo2_intervals er ikke dokumentert tid ved VO2max og ikke fysiologisk bekreftet VO2max-trening. "
    "Intervallstrukturen krever dokumentert veksling mellom arbeidsdrag og restitusjon. "
    "Sammenhengende kilometerrunder uten pause telles ikke som gjentatte arbeidsdrag. "
    "Når arbeid og pause ligger inne i samme runde, kan strukturen ikke leses ut. "
    "Når sluttklassifiseringen ikke er vo2_intervals, telles økten ikke. "
    "Terskelintervaller med arbeidsdrag mellom 92 og 100 prosent av LT2 klassifiseres ikke som vo2_intervals av intervallregelen. "
    "Gjennomsnittspuls per arbeidsdrag kan undervurdere korte drag, og grenseområdet mellom terskel og høy intensitet forblir usikkert. "
    "HIGH_LOAD_CONFOUNDING_RISK og HIGH_THRESHOLD_CONFOUNDING_RISK er operative heuristikker "
    "ved absolutt Spearman-korrelasjon på minst 0,7. De isolerer ikke en selvstendig treningseffekt. "
    "Manglende klassifisering og manglende historiske terskler er ikke dokumentert fravær av VO2-økter. "
    "Det gjøres ingen multivariat regresjon, ingen temperaturkorreksjon og ingen beregning av optimal øktfrekvens. "
    "Analysen gir ingen treningsanbefaling."
)


def _diagnostic(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "activity_id": row["activity_id"],
        "session_type": row["session_type"],
        "classification_confidence": row["classification_confidence"],
        "classification_evidence": row["classification_evidence"],
        "detected_work_repeats": row["detected_work_repeats"],
        "candidate_work_laps": row["candidate_work_laps"],
        "detected_recovery_segments": row["detected_recovery_segments"],
        "interval_structure_quality": row["interval_structure_quality"],
        "interval_structure_flags": row["interval_structure_flags"],
        "interval_intensity_class": row["interval_intensity_class"],
        "interval_intensity_quality": row["interval_intensity_quality"],
        "median_work_hr_bpm": row["median_work_hr_bpm"],
        "median_work_hr_relative_to_lt2_pct": row["median_work_hr_relative_to_lt2_pct"],
        "work_hr_coverage_pct": row["work_hr_coverage_pct"],
        "work_bouts_above_lt2_pct": row["work_bouts_above_lt2_pct"],
        "interval_intensity_flags": row["interval_intensity_flags"],
        "lap_data_available": row["lap_data_available"],
        "historical_thresholds_available": row["historical_thresholds_available"],
        **(
            {
                "automatic_session_type": row.get("automatic_session_type"),
                "effective_session_type": row.get("effective_session_type"),
                "classification_origin": row.get("classification_origin"),
                "manual_review_applied": row.get("manual_review_applied"),
            }
            if "automatic_session_type" in row
            else {}
        ),
        **(
            {
                "interval_structure_source": row.get("interval_structure_source"),
                "lap_structure_quality": row.get("lap_structure_quality"),
                "fit_structure_quality": row.get("fit_structure_quality"),
                "fit_fallback_attempted": row.get("fit_fallback_attempted"),
                "fit_fallback_used": row.get("fit_fallback_used"),
                "fit_fallback_reason": row.get("fit_fallback_reason"),
                "selected_work_repeats": row.get("selected_work_repeats"),
                "selected_recovery_segments": row.get("selected_recovery_segments"),
            }
            if "interval_structure_source" in row
            else {}
        ),
    }


def _block_training(
    block: dict[str, Any],
    activities: list[Any],
    classifications: dict[str, dict[str, Any]],
    use_manual_session_reviews: bool = False,
) -> dict[str, Any]:
    rows = load_period_classifications(block, activities, classifications)
    running_count = len(rows)
    classified_count = sum(1 for row in rows if row["classified"])
    unknown_count = running_count - classified_count
    coverage = None if running_count == 0 else 100.0 * classified_count / running_count
    vo2_count = sum(1 for row in rows if row["classified"] and row["session_type"] == VO2_SESSION_TYPE)
    threshold_count = sum(
        1 for row in rows if row["classified"] and row["session_type"] == THRESHOLD_SESSION_TYPE
    )
    duration = sum(row["duration_minutes"] or 0.0 for row in rows)
    documented = running_count > 0 and all(row["historical_thresholds_documented"] for row in rows)
    reasons: list[str] = []
    if not block["valid"]:
        reasons.extend(block["exclusion_reasons"] or ["LOAD_SPEED_BLOCK_EXCLUDED"])
    if running_count < MIN_RUNNING_ACTIVITIES:
        reasons.append("NO_RUNNING_ACTIVITIES")
    elif not documented:
        reasons.append("MISSING_HISTORICAL_THRESHOLDS")
    elif classified_count == 0:
        reasons.append("MISSING_CLASSIFICATION")
    if running_count >= MIN_RUNNING_ACTIVITIES and (coverage is None or coverage < MIN_CLASSIFICATION_COVERAGE_PCT):
        reasons.append("INSUFFICIENT_CLASSIFICATION_COVERAGE")
    valid = (
        bool(block["valid"])
        and running_count >= MIN_RUNNING_ACTIVITIES
        and coverage is not None
        and coverage >= MIN_CLASSIFICATION_COVERAGE_PCT
        and documented
        and block["speed_change_pct"] is not None
        and block["average_weekly_tss"] is not None
    )
    result = {
        **block,
        "running_activity_count": running_count,
        "classified_running_activity_count": classified_count,
        "unknown_running_activity_count": unknown_count,
        "classification_coverage_pct": coverage,
        "vo2_session_count": vo2_count,
        "vo2_sessions_per_week": vo2_count / LOAD_WEEKS,
        "threshold_session_count": threshold_count,
        "total_running_duration_minutes": duration,
        "historical_classification_documented": documented and running_count >= MIN_RUNNING_ACTIVITIES,
        "classification_diagnostics": [_diagnostic(row) for row in rows],
        "vo2_valid": valid,
        "vo2_exclusion_reasons": reasons,
    }
    if use_manual_session_reviews:
        result.update(manual_review_block_diagnostics(rows))
    result.update(block_work_duration(result, rows))
    return result


def _association(blocks: list[dict[str, Any]], exposure_key: str, outcome_key: str, flag: str) -> dict[str, Any]:
    if len(blocks) < 2:
        return {
            "status": "INSUFFICIENT_DATA",
            "spearman_rho": None,
            "quality_reasons": ["INSUFFICIENT_BLOCKS"],
            "confounding_risk": False,
            "flag": flag,
            "heuristic_threshold": HIGH_CONFOUNDING_ABS_RHO,
        }
    xs = [float(block[exposure_key]) for block in blocks]
    ys = [float(block[outcome_key]) for block in blocks]
    rho = spearman_rho(xs, ys)
    reasons: list[str] = []
    if rho is None:
        if len(set(xs)) < 2:
            reasons.append("NO_EXPOSURE_VARIATION")
        if len(set(ys)) < 2:
            reasons.append("NO_OUTCOME_VARIATION")
        if not reasons:
            reasons.append("INSUFFICIENT_DATA")
    risk = rho is not None and abs(rho) >= HIGH_CONFOUNDING_ABS_RHO
    return {
        "status": "VALID" if rho is not None else "INSUFFICIENT_DATA",
        "spearman_rho": rho,
        "quality_reasons": reasons,
        "confounding_risk": risk,
        "flag": flag,
        "heuristic_threshold": HIGH_CONFOUNDING_ABS_RHO,
        "note": (
            "Operativ heuristikk. Samvariasjon dokumenterer ikke en selvstendig fysiologisk treningseffekt. "
            "Konstant eksponering eller utfall gir ingen korrelasjon, ikke null."
        ),
    }


def vo2_speed_response(
    db: Session,
    as_of: date,
    months: int = DEFAULT_MONTHS,
    target_hr_bpm: float = DEFAULT_TARGET_HR_BPM,
    storage: Optional[DataStorage] = None,
    use_fit_interval_fallback: bool = False,
    use_manual_session_reviews: bool = False,
    base: Optional[dict[str, Any]] = None,
    activities: Optional[list[Any]] = None,
    classifications: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    base = base if base is not None else load_speed_response(db, as_of, months, target_hr_bpm)
    start = date.fromisoformat(base["start_date"])
    end = date.fromisoformat(base["end_date"])
    if activities is None:
        activities = load_running_activities(db, start, end) if base["blocks"] else []
    if classifications is None:
        classifications = classify_running_activities(
            db,
            storage,
            activities,
            use_fit_interval_fallback=use_fit_interval_fallback,
            use_manual_session_reviews=use_manual_session_reviews,
            as_of_date=as_of,
        )
    blocks = [
        _block_training(block, activities, classifications, use_manual_session_reviews)
        for block in base["blocks"]
    ]
    valid_blocks = [block for block in blocks if block["vo2_valid"]]
    exclusion_counts: dict[str, int] = {}
    for block in blocks:
        for reason in block["vo2_exclusion_reasons"]:
            exclusion_counts[reason] = exclusion_counts.get(reason, 0) + 1

    correlation = _correlation(
        valid_blocks,
        exposure_key="vo2_session_count",
        min_levels=MIN_VO2_LEVELS,
        insufficient_levels_reason="INSUFFICIENT_VO2_LEVELS",
        minimum_levels_key="minimum_vo2_levels",
    )
    correlation["valid_block_count"] = len(valid_blocks)
    correlation["excluded_block_count"] = len(blocks) - len(valid_blocks)
    load_confounding = _association(
        valid_blocks,
        "vo2_session_count",
        "average_weekly_tss",
        "HIGH_LOAD_CONFOUNDING_RISK",
    )
    threshold_confounding = _association(
        valid_blocks,
        "vo2_session_count",
        "threshold_session_count",
        "HIGH_THRESHOLD_CONFOUNDING_RISK",
    )
    dose_response = analyze_vo2_dose_response(valid_blocks)
    quality_reasons = list(correlation["quality_reasons"])
    if load_confounding["confounding_risk"]:
        quality_reasons.append("HIGH_LOAD_CONFOUNDING_RISK")
        if "HIGH_LOAD_CONFOUNDING_RISK" not in dose_response["quality_flags"]:
            dose_response["quality_flags"].append("HIGH_LOAD_CONFOUNDING_RISK")
    if threshold_confounding["confounding_risk"]:
        quality_reasons.append("HIGH_THRESHOLD_CONFOUNDING_RISK")
        if "HIGH_THRESHOLD_CONFOUNDING_RISK" not in dose_response["quality_flags"]:
            dose_response["quality_flags"].append("HIGH_THRESHOLD_CONFOUNDING_RISK")
    if any("MISSING_HISTORICAL_THRESHOLDS" in block["vo2_exclusion_reasons"] for block in blocks):
        quality_reasons.append("HISTORICAL_CLASSIFICATION_UNCERTAIN")

    running_total = sum(block["running_activity_count"] for block in blocks)
    classified_total = sum(block["classified_running_activity_count"] for block in blocks)
    vo2_total = sum(block["vo2_session_count"] for block in blocks)
    payload = {
        "as_of_date": base["as_of_date"],
        "target_hr_bpm": base["target_hr_bpm"],
        "months": base["months"],
        "start_date": base["start_date"],
        "end_date": base["end_date"],
        "reference_days": base["reference_days"],
        "load_days": base["load_days"],
        "follow_up_days": base["follow_up_days"],
        "block_days": base["block_days"],
        "possible_block_count": len(blocks),
        "valid_block_count": len(valid_blocks),
        "excluded_block_count": len(blocks) - len(valid_blocks),
        "exclusion_counts": dict(sorted(exclusion_counts.items())),
        "classification_coverage_pct": None if running_total == 0 else 100.0 * classified_total / running_total,
        "running_activity_count": running_total,
        "classified_running_activity_count": classified_total,
        "vo2_session_count": vo2_total,
        "quality": "VALID" if correlation["status"] == "VALID" else "INSUFFICIENT_DATA",
        "quality_reasons": quality_reasons,
        "status": correlation["status"],
        "correlation": correlation,
        "load_confounding": load_confounding,
        "threshold_confounding": threshold_confounding,
        "dose_response": dose_response,
        "individual_frequency_ranges": analyze_vo2_individual_frequencies(
            valid_blocks,
            dose_response,
            {"start": base["start_date"], "end": base["end_date"]},
            quality_flags=list(dose_response.get("quality_flags") or []),
            quality_reasons=quality_reasons,
        ),
        "work_duration_response": analyze_work_duration_response(blocks),
        "blocks": blocks,
        "method": METHOD,
        "limitations": LIMITATIONS,
        "parameters": {
            "min_classification_coverage_pct": MIN_CLASSIFICATION_COVERAGE_PCT,
            "min_running_activities": MIN_RUNNING_ACTIVITIES,
            "min_blocks_for_correlation": MIN_BLOCKS_FOR_CORRELATION,
            "min_vo2_levels": MIN_VO2_LEVELS,
            "high_confounding_abs_rho": HIGH_CONFOUNDING_ABS_RHO,
            "vo2_session_type": VO2_SESSION_TYPE,
            "observed_speed_only": True,
        },
    }
    if use_fit_interval_fallback:
        from .interval_structure_resolver import summarize_interval_sources

        payload["interval_source_summary"] = summarize_interval_sources(list(classifications.values()))
    if use_manual_session_reviews:
        payload["manual_session_review_summary"] = manual_review_summary(blocks, activities, classifications)
    return payload
