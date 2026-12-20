"""Eksplorativ sammenheng mellom rolig løpsvolum og fart ved samme puls.

Gjenbruker analyseblokker, klassifisering og historiske terskler.
Skriver ingenting og kaller ikke Garmin.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..storage import DataStorage
from .activity_time import activity_local_date
from .classified_session_basis import (
    MIN_CLASSIFICATION_COVERAGE_PCT,
    MIN_RUNNING_ACTIVITIES,
    classify_running_activities,
    daterange_contains,
    load_running_activities,
    manual_review_block_diagnostics,
    manual_review_summary,
    validated_duration_minutes,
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

MIN_CLASSIFIED_DURATION_COVERAGE_PCT = 80.0
MIN_DURATION_COVERAGE_PCT = 100.0
MIN_EXPOSURE_LEVELS = 3
HIGH_CONFOUNDING_ABS_RHO = 0.7
LOAD_WEEKS = LOAD_DAYS / 7
EASY_SESSION_TYPES = ("recovery_run", "easy_aerobic", "long_aerobic")
LONG_AEROBIC_SESSION_TYPE = "long_aerobic"
THRESHOLD_SESSION_TYPE = "threshold"
VO2_SESSION_TYPE = "vo2_intervals"

METHOD = (
    "Analyseblokkene er de samme 70-dagersblokkene som load-speed-response, threshold-speed-response "
    "og vo2-speed-response: 21 dagers referanse, 28 dagers belastning og 21 dagers oppfølging. "
    "Prestasjonsendringen er den samme observerte prosentvise endringen i løpsfart ved målpulsen. "
    "Rolig løpsvolum er samlet registrert varighet av aktiviteter klassifisert som recovery_run, "
    "easy_aerobic eller long_aerobic. Langturer inngår i samlet rolig volum og rapporteres også separat. "
    "easy_session_minutes_per_week er dette volumet delt på 4 uker. "
    "Dette er ikke målt tid under LT1 og ikke tid i pulssone 1 eller 2. "
    "Terskler hentes etter lokal observasjonsdato, og senere terskelverdier brukes ikke. "
    "En aktivitet telles høyst én gang. Manglende eller ugyldig varighet erstattes ikke med null. "
    "En blokk må være godkjent av load-speed-response, ha minst én løpeaktivitet, gyldig varighet "
    "for alle relevante løpeaktiviteter, minst 80 prosent klassifiseringsdekning målt i aktiviteter "
    "og målt i kjent varighet, og dokumenterbar historisk klassifisering. "
    "Spearman-rangkorrelasjon krever minst 8 gyldige blokker, minst 3 ulike eksponeringsverdier "
    "og variasjon i fartsendringen."
)
LIMITATIONS = (
    "Analysen er eksplorativ og beskriver historisk samvariasjon, ikke en dokumentert effekt av rolig løping. "
    "easy_session_minutes er samlet varighet av klassifiserte rolige aktiviteter, ikke tid under LT1. "
    "Klassifiseringen følger eksisterende SessionClassifierService og er ikke endret. "
    "Ved delvis klassifisering er rapportert rolig volum identifisert volum og kan være undervurdert. "
    "En uklassifisert langtur påvirker tidsdekningen mer enn en uklassifisert kort økt. "
    "Langturskorrelasjonen isolerer ikke en effekt utover samlet rolig volum. "
    "Rolig løpsvolum inngår i samlet løpsvolum, så høy korrelasjon med total_running_minutes "
    "kan delvis være matematisk forventet. "
    "HIGH_LOAD_CONFOUNDING_RISK, HIGH_TOTAL_VOLUME_ASSOCIATION, HIGH_THRESHOLD_CONFOUNDING_RISK "
    "og HIGH_VO2_CONFOUNDING_RISK er operative heuristikker ved absolutt Spearman-korrelasjon på minst 0,7. "
    "De er ikke statistisk justering og isolerer ikke en selvstendig treningseffekt. "
    "Det gjøres ingen multivariat regresjon, ingen temperaturkorreksjon og ingen optimalisering av treningsvolum. "
    "Analysen gir ingen anbefaling om andel rolig trening og ingen treningsanbefaling."
)


def _association(blocks: list[dict[str, Any]], exposure_key: str, outcome_key: str, flag: str) -> dict[str, Any]:
    if len(blocks) < 2:
        return {
            "status": "INSUFFICIENT_DATA",
            "spearman_rho": None,
            "quality_reasons": ["INSUFFICIENT_BLOCKS"],
            "association_risk": False,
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
        "association_risk": risk,
        "flag": flag,
        "heuristic_threshold": HIGH_CONFOUNDING_ABS_RHO,
        "note": (
            "Operativ heuristikk. Samvariasjon er ikke statistisk justering og dokumenterer ikke "
            "en selvstendig fysiologisk treningseffekt. Konstant eksponering eller utfall gir ingen korrelasjon, ikke null."
        ),
    }


def _load_rows(
    block: dict[str, Any],
    activities: list[Any],
    classifications: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    load_start = date.fromisoformat(block["load_start"])
    load_end = date.fromisoformat(block["load_end"])
    rows = []
    seen: set[str] = set()
    for activity in activities:
        activity_id = str(activity.activity_id)
        if activity_id in seen:
            continue
        local_day = activity_local_date(activity)
        if not daterange_contains(local_day, load_start, load_end):
            continue
        seen.add(activity_id)
        classified = classifications[activity_id]
        duration = validated_duration_minutes(activity.duration)
        rows.append(
            {
                **classified,
                "validated_duration_minutes": duration,
                "duration_valid": duration is not None,
            }
        )
    return rows


def _minutes(rows: list[dict[str, Any]], session_type: str) -> float:
    return sum(
        row["validated_duration_minutes"]
        for row in rows
        if row["classified"] and row["session_type"] == session_type and row["duration_valid"]
    )


def _block_training(
    block: dict[str, Any],
    activities: list[Any],
    classifications: dict[str, dict[str, Any]],
    use_manual_session_reviews: bool = False,
) -> dict[str, Any]:
    rows = _load_rows(block, activities, classifications)
    running_count = len(rows)
    classified_count = sum(1 for row in rows if row["classified"])
    duration_count = sum(1 for row in rows if row["duration_valid"])
    missing_duration_count = running_count - duration_count
    classification_coverage = None if running_count == 0 else 100.0 * classified_count / running_count
    duration_coverage = None if running_count == 0 else 100.0 * duration_count / running_count
    known_minutes = sum(row["validated_duration_minutes"] for row in rows if row["duration_valid"])
    classified_known_minutes = sum(
        row["validated_duration_minutes"] for row in rows if row["duration_valid"] and row["classified"]
    )
    classified_duration_coverage = (
        None if known_minutes <= 0 else 100.0 * classified_known_minutes / known_minutes
    )
    durations_complete = running_count > 0 and missing_duration_count == 0
    recovery_minutes = _minutes(rows, "recovery_run")
    easy_minutes = _minutes(rows, "easy_aerobic")
    long_minutes = _minutes(rows, "long_aerobic")
    easy_session_minutes = recovery_minutes + easy_minutes + long_minutes
    long_durations = [
        row["validated_duration_minutes"]
        for row in rows
        if row["classified"] and row["session_type"] == LONG_AEROBIC_SESSION_TYPE and row["duration_valid"]
    ]
    identified_only = classified_count < running_count or (
        classified_duration_coverage is not None and classified_duration_coverage < 100.0
    )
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
    if running_count >= MIN_RUNNING_ACTIVITIES and (
        classification_coverage is None or classification_coverage < MIN_CLASSIFICATION_COVERAGE_PCT
    ):
        reasons.append("INSUFFICIENT_CLASSIFICATION_COVERAGE")
    if running_count >= MIN_RUNNING_ACTIVITIES and (
        classified_duration_coverage is None
        or classified_duration_coverage < MIN_CLASSIFIED_DURATION_COVERAGE_PCT
    ):
        reasons.append("INSUFFICIENT_CLASSIFIED_DURATION_COVERAGE")
    if running_count >= MIN_RUNNING_ACTIVITIES and (
        duration_coverage is None or duration_coverage < MIN_DURATION_COVERAGE_PCT
    ):
        reasons.append("INVALID_OR_MISSING_DURATION")
    valid = (
        bool(block["valid"])
        and running_count >= MIN_RUNNING_ACTIVITIES
        and classification_coverage is not None
        and classification_coverage >= MIN_CLASSIFICATION_COVERAGE_PCT
        and classified_duration_coverage is not None
        and classified_duration_coverage >= MIN_CLASSIFIED_DURATION_COVERAGE_PCT
        and durations_complete
        and documented
        and block["speed_change_pct"] is not None
        and block["average_weekly_tss"] is not None
    )
    total_running_minutes = known_minutes if durations_complete else None
    share = None
    if total_running_minutes is not None and total_running_minutes > 0:
        share = 100.0 * easy_session_minutes / total_running_minutes
    result = {
        **block,
        "running_activity_count": running_count,
        "classified_running_activity_count": classified_count,
        "unknown_running_activity_count": running_count - classified_count,
        "classification_coverage_pct": classification_coverage,
        "duration_activity_count": duration_count,
        "duration_coverage_pct": duration_coverage,
        "missing_duration_activity_count": missing_duration_count,
        "classified_duration_coverage_pct": classified_duration_coverage,
        "known_running_minutes": known_minutes,
        "classified_known_running_minutes": classified_known_minutes,
        "total_running_minutes": total_running_minutes,
        "recovery_run_minutes": recovery_minutes,
        "easy_aerobic_minutes": easy_minutes,
        "long_aerobic_minutes": long_minutes,
        "easy_session_minutes": easy_session_minutes,
        "easy_session_minutes_per_week": None if not durations_complete else easy_session_minutes / LOAD_WEEKS,
        "easy_session_share_pct": share,
        "long_aerobic_session_count": len(long_durations),
        "longest_aerobic_run_minutes": None if not long_durations else max(long_durations),
        "threshold_session_count": sum(
            1 for row in rows if row["classified"] and row["session_type"] == THRESHOLD_SESSION_TYPE
        ),
        "vo2_session_count": sum(
            1 for row in rows if row["classified"] and row["session_type"] == VO2_SESSION_TYPE
        ),
        "easy_volume_identified_only": identified_only,
        "possible_easy_volume_underestimate": identified_only,
        "historical_classification_documented": documented and running_count >= MIN_RUNNING_ACTIVITIES,
        "easy_volume_valid": valid,
        "easy_volume_exclusion_reasons": reasons,
    }
    if use_manual_session_reviews:
        result.update(manual_review_block_diagnostics(rows))
    return result


def easy_volume_speed_response(
    db: Session,
    as_of: date,
    months: int = DEFAULT_MONTHS,
    target_hr_bpm: float = DEFAULT_TARGET_HR_BPM,
    storage: Optional[DataStorage] = None,
    use_fit_interval_fallback: bool = False,
    use_manual_session_reviews: bool = False,
) -> dict[str, Any]:
    base = load_speed_response(db, as_of, months, target_hr_bpm)
    start = date.fromisoformat(base["start_date"])
    end = date.fromisoformat(base["end_date"])
    activities = load_running_activities(db, start, end) if base["blocks"] else []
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
    valid_blocks = [block for block in blocks if block["easy_volume_valid"]]
    exclusion_counts: dict[str, int] = {}
    for block in blocks:
        for reason in block["easy_volume_exclusion_reasons"]:
            exclusion_counts[reason] = exclusion_counts.get(reason, 0) + 1

    correlation = _correlation(
        valid_blocks,
        exposure_key="easy_session_minutes_per_week",
        min_levels=MIN_EXPOSURE_LEVELS,
        insufficient_levels_reason="INSUFFICIENT_EASY_VOLUME_LEVELS",
        minimum_levels_key="minimum_easy_volume_levels",
    )
    correlation["valid_block_count"] = len(valid_blocks)
    correlation["excluded_block_count"] = len(blocks) - len(valid_blocks)
    long_correlation = _correlation(
        valid_blocks,
        exposure_key="long_aerobic_minutes",
        min_levels=MIN_EXPOSURE_LEVELS,
        insufficient_levels_reason="INSUFFICIENT_LONG_AEROBIC_LEVELS",
        minimum_levels_key="minimum_long_aerobic_levels",
    )
    long_correlation["valid_block_count"] = len(valid_blocks)
    long_correlation["excluded_block_count"] = len(blocks) - len(valid_blocks)
    associations = {
        "average_weekly_tss": _association(
            valid_blocks, "easy_session_minutes_per_week", "average_weekly_tss", "HIGH_LOAD_CONFOUNDING_RISK"
        ),
        "total_running_minutes": _association(
            valid_blocks,
            "easy_session_minutes_per_week",
            "total_running_minutes",
            "HIGH_TOTAL_VOLUME_ASSOCIATION",
        ),
        "threshold_session_count": _association(
            valid_blocks,
            "easy_session_minutes_per_week",
            "threshold_session_count",
            "HIGH_THRESHOLD_CONFOUNDING_RISK",
        ),
        "vo2_session_count": _association(
            valid_blocks,
            "easy_session_minutes_per_week",
            "vo2_session_count",
            "HIGH_VO2_CONFOUNDING_RISK",
        ),
    }
    quality_reasons = list(correlation["quality_reasons"])
    for association in associations.values():
        if association["association_risk"]:
            quality_reasons.append(association["flag"])
    if any(block["possible_easy_volume_underestimate"] for block in valid_blocks):
        quality_reasons.append("EASY_VOLUME_MAY_BE_UNDERESTIMATED")
    if any("MISSING_HISTORICAL_THRESHOLDS" in block["easy_volume_exclusion_reasons"] for block in blocks):
        quality_reasons.append("HISTORICAL_CLASSIFICATION_UNCERTAIN")

    running_total = sum(block["running_activity_count"] for block in blocks)
    classified_total = sum(block["classified_running_activity_count"] for block in blocks)
    duration_total = sum(block["duration_activity_count"] for block in blocks)
    known_minutes = sum(block["known_running_minutes"] for block in blocks)
    classified_known = sum(block["classified_known_running_minutes"] for block in blocks)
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
        "duration_coverage_pct": None if running_total == 0 else 100.0 * duration_total / running_total,
        "classified_duration_coverage_pct": None if known_minutes <= 0 else 100.0 * classified_known / known_minutes,
        "running_activity_count": running_total,
        "classified_running_activity_count": classified_total,
        "quality": "VALID" if correlation["status"] == "VALID" else "INSUFFICIENT_DATA",
        "quality_reasons": quality_reasons,
        "status": correlation["status"],
        "correlation": correlation,
        "long_aerobic_correlation": long_correlation,
        "associations": associations,
        "blocks": blocks,
        "method": METHOD,
        "limitations": LIMITATIONS,
        "parameters": {
            "min_classification_coverage_pct": MIN_CLASSIFICATION_COVERAGE_PCT,
            "min_classified_duration_coverage_pct": MIN_CLASSIFIED_DURATION_COVERAGE_PCT,
            "min_duration_coverage_pct": MIN_DURATION_COVERAGE_PCT,
            "min_running_activities": MIN_RUNNING_ACTIVITIES,
            "min_blocks_for_correlation": MIN_BLOCKS_FOR_CORRELATION,
            "min_exposure_levels": MIN_EXPOSURE_LEVELS,
            "high_confounding_abs_rho": HIGH_CONFOUNDING_ABS_RHO,
            "easy_session_types": list(EASY_SESSION_TYPES),
            "observed_speed_only": True,
        },
    }
    if use_fit_interval_fallback:
        from .interval_structure_resolver import summarize_interval_sources

        payload["interval_source_summary"] = summarize_interval_sources(list(classifications.values()))
    if use_manual_session_reviews:
        payload["manual_session_review_summary"] = manual_review_summary(blocks, activities, classifications)
    return payload
