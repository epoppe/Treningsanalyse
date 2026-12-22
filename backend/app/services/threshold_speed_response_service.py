"""Eksplorativ sammenheng mellom antall terskeløkter og fart ved samme puls.

Gjenbruker analyseblokkene og prestasjonsendringen fra load_speed_response.
Klassifiserer løpeøkter med SessionClassifierService og historiske terskler.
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
from .individual_session_frequency_service import analyze_threshold_individual_frequencies
from .threshold_dose_response_service import analyze_threshold_dose_response

MIN_THRESHOLD_LEVELS = 3
HIGH_LOAD_CONFOUNDING_ABS_RHO = 0.7
LOAD_WEEKS = LOAD_DAYS / 7
THRESHOLD_SESSION_TYPE = "threshold"

METHOD = (
    "Analyseblokkene er de samme 70-dagersblokkene som load-speed-response: "
    "21 dagers referanse, 28 dagers belastning og 21 dagers oppfølging. "
    "Prestasjonsendringen er den samme observerte prosentvise endringen i løpsfart ved målpulsen. "
    "I belastningsperioden telles løpeaktiviteter klassifisert som threshold av SessionClassifierService. "
    "Terskler hentes for aktivitetsdatoen etter lokal observasjonsdato, og senere terskelverdier brukes ikke. "
    "En aktivitet telles høyst én gang, uavhengig av antall intervaller. "
    "Hele øktens varighet rapporteres som løpstid, ikke som tid ved terskelintensitet. "
    "En blokk må allerede være godkjent av load-speed-response, ha minst én relevant løpeaktivitet "
    "og minst 80 prosent klassifiseringsdekning. "
    "Spearman-rangkorrelasjon krever minst 8 gyldige blokker, minst 3 ulike antall terskeløkter "
    "og variasjon i fartsendringen. Like verdier får gjennomsnittlig rang."
)
LIMITATIONS = (
    "Analysen er eksplorativ og beskriver historisk samvariasjon, ikke en dokumentert effekt av terskeltrening. "
    "Perioder med flere terskeløkter kan også ha høyere samlet treningsbelastning. "
    "HIGH_LOAD_CONFOUNDING_RISK er en diagnostisk heuristikk når absolutt Spearman-korrelasjon "
    "mellom antall terskeløkter og gjennomsnittlig ukentlig TSS er minst 0,7. "
    "En svak korrelasjon med TSS dokumenterer ikke en uavhengig terskeleffekt. "
    "Manglende klassifisering er ikke det samme som dokumentert fravær av terskeltrening. "
    "Tempo, VO2-intervaller, anaerobe økter, blandede økter og konkurranser telles ikke som terskeløkter. "
    "Det gjøres ingen multivariat regresjon, ingen temperaturkorreksjon og ingen beregning av optimal øktfrekvens. "
    "Analysen gir ingen treningsanbefaling."
)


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
    elif classified_count == 0:
        reasons.append("MISSING_CLASSIFICATION")
    if running_count >= MIN_RUNNING_ACTIVITIES and (coverage is None or coverage < MIN_CLASSIFICATION_COVERAGE_PCT):
        reasons.append("INSUFFICIENT_CLASSIFICATION_COVERAGE")
    if running_count >= MIN_RUNNING_ACTIVITIES and not documented:
        reasons.append("HISTORICAL_CLASSIFICATION_UNDOCUMENTED")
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
        "threshold_session_count": threshold_count,
        "threshold_sessions_per_week": threshold_count / LOAD_WEEKS,
        "total_running_duration_minutes": duration,
        "historical_classification_documented": documented and running_count >= MIN_RUNNING_ACTIVITIES,
        "threshold_valid": valid,
        "threshold_exclusion_reasons": reasons,
    }
    if use_manual_session_reviews:
        result.update(manual_review_block_diagnostics(rows))
    return result


def _confounding(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    if len(blocks) < 2:
        return {
            "status": "INSUFFICIENT_DATA",
            "spearman_rho": None,
            "quality_reasons": ["INSUFFICIENT_BLOCKS"],
            "high_load_confounding_risk": False,
            "heuristic_threshold": HIGH_LOAD_CONFOUNDING_ABS_RHO,
        }
    xs = [float(block["threshold_session_count"]) for block in blocks]
    ys = [float(block["average_weekly_tss"]) for block in blocks]
    rho = spearman_rho(xs, ys)
    reasons = [] if rho is not None else ["INSUFFICIENT_DATA"]
    risk = rho is not None and abs(rho) >= HIGH_LOAD_CONFOUNDING_ABS_RHO
    return {
        "status": "VALID" if rho is not None else "INSUFFICIENT_DATA",
        "spearman_rho": rho,
        "quality_reasons": reasons,
        "high_load_confounding_risk": risk,
        "heuristic_threshold": HIGH_LOAD_CONFOUNDING_ABS_RHO,
        "note": (
            "Diagnostisk heuristikk. Perioder med flere terskeløkter kan også ha høyere samlet treningsbelastning. "
            "En svak korrelasjon med TSS er ikke dokumentasjon på en uavhengig terskeleffekt."
        ),
    }


def threshold_speed_response(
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
    valid_blocks = [block for block in blocks if block["threshold_valid"]]
    exclusion_counts: dict[str, int] = {}
    for block in blocks:
        for reason in block["threshold_exclusion_reasons"]:
            exclusion_counts[reason] = exclusion_counts.get(reason, 0) + 1

    correlation = _correlation(
        valid_blocks,
        exposure_key="threshold_session_count",
        min_levels=MIN_THRESHOLD_LEVELS,
        insufficient_levels_reason="INSUFFICIENT_THRESHOLD_LEVELS",
        minimum_levels_key="minimum_threshold_levels",
    )
    correlation["valid_block_count"] = len(valid_blocks)
    correlation["excluded_block_count"] = len(blocks) - len(valid_blocks)
    confounding = _confounding(valid_blocks)
    dose_response = analyze_threshold_dose_response(valid_blocks)
    quality_reasons = list(correlation["quality_reasons"])
    if confounding["high_load_confounding_risk"]:
        quality_reasons.append("HIGH_LOAD_CONFOUNDING_RISK")
        if "HIGH_LOAD_CONFOUNDING_RISK" not in dose_response["quality_flags"]:
            dose_response["quality_flags"].append("HIGH_LOAD_CONFOUNDING_RISK")
    if any("HISTORICAL_CLASSIFICATION_UNDOCUMENTED" in block["threshold_exclusion_reasons"] for block in blocks):
        quality_reasons.append("HISTORICAL_CLASSIFICATION_UNCERTAIN")

    running_total = sum(block["running_activity_count"] for block in blocks)
    classified_total = sum(block["classified_running_activity_count"] for block in blocks)
    threshold_total = sum(block["threshold_session_count"] for block in blocks)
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
        "threshold_session_count": threshold_total,
        "quality": "VALID" if correlation["status"] == "VALID" else "INSUFFICIENT_DATA",
        "quality_reasons": quality_reasons,
        "status": correlation["status"],
        "correlation": correlation,
        "load_confounding": confounding,
        "dose_response": dose_response,
        "individual_frequency_ranges": analyze_threshold_individual_frequencies(
            valid_blocks,
            dose_response,
            {"start": base["start_date"], "end": base["end_date"]},
            quality_flags=list(dose_response.get("quality_flags") or []),
            quality_reasons=quality_reasons,
        ),
        "blocks": blocks,
        "method": METHOD,
        "limitations": LIMITATIONS,
        "parameters": {
            "min_classification_coverage_pct": MIN_CLASSIFICATION_COVERAGE_PCT,
            "min_running_activities": MIN_RUNNING_ACTIVITIES,
            "min_blocks_for_correlation": MIN_BLOCKS_FOR_CORRELATION,
            "min_threshold_levels": MIN_THRESHOLD_LEVELS,
            "high_load_confounding_abs_rho": HIGH_LOAD_CONFOUNDING_ABS_RHO,
            "threshold_session_type": THRESHOLD_SESSION_TYPE,
            "observed_speed_only": True,
        },
    }
    if use_fit_interval_fallback:
        from .interval_structure_resolver import summarize_interval_sources

        payload["interval_source_summary"] = summarize_interval_sources(list(classifications.values()))
    if use_manual_session_reviews:
        payload["manual_session_review_summary"] = manual_review_summary(blocks, activities, classifications)
    return payload
