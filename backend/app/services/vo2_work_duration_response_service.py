"""Eksplorativ sammenheng mellom dokumentert høyintensiv arbeidstid og fart ved samme puls.

Bruker ferdigberegnede VO2-blokker og aggregerte arbeidstidsfelt fra klassifiseringen.
Leser ikke databasen, FIT-filer eller aktivitetsdetaljer. Estimerer ikke manglende arbeidstid.
"""

from __future__ import annotations

from statistics import median
from typing import Any, Optional

from .load_dose_response_service import _finite_number
from .load_speed_response_service import _correlation, spearman_rho
from .session_frequency_dose_response import data_quality
from .segment_hr_history_service import _percentile

VO2_SESSION_TYPE = "vo2_intervals"
LOAD_WEEKS = 4
MIN_WORK_TIME_LEVELS = 3
HIGH_CONFOUNDING_ABS_RHO = 0.7

GROUP_ZERO = "ZERO"
GROUP_OVER_0_TO_UNDER_10 = "OVER_0_TO_UNDER_10"
GROUP_FROM_10_TO_UNDER_20 = "FROM_10_TO_UNDER_20"
GROUP_FROM_20_TO_UNDER_30 = "FROM_20_TO_UNDER_30"
GROUP_FROM_30 = "FROM_30"

GROUP_BOUNDS = (
    (GROUP_ZERO, 0.0, 0.0),
    (GROUP_OVER_0_TO_UNDER_10, 0.0, 10.0),
    (GROUP_FROM_10_TO_UNDER_20, 10.0, 20.0),
    (GROUP_FROM_20_TO_UNDER_30, 20.0, 30.0),
    (GROUP_FROM_30, 30.0, None),
)

ZERO_NOTE = "Ingen identifiserte VO2-økter i perioden."

METHOD = (
    "Arbeidstidsanalysen bruker de samme 70-dagersblokkene som VO2-frekvensanalysen. "
    "En blokk må være vo2_valid før den kan godkjennes som high_intensity_work_valid. "
    "Eksponeringen er high_intensity_work_minutes_per_week: summen av dokumentert "
    "high_intensity_work_duration_seconds for aktiviteter med effektiv økttype vo2_intervals "
    "i den 28-dagers belastningsperioden, delt på 60 og deretter på fire. "
    "Bare build_interval_work_summary med gyldig høyintensiv arbeidstid inngår. "
    "Arbeidstid konstrueres ikke fra aktivitetsvarighet, antall drag, gjennomsnittspuls, "
    "Training Effect eller manuell klassifisering alene. "
    "Målet er hele varigheten av identifiserte arbeidsdrag i en samlet høyintensiv intervallstruktur. "
    "Det er ikke fysiologisk tid ved VO2max. "
    "Når en blokk har identifiserte VO2-økter, kreves dokumentert høyintensiv arbeidstid for samtlige. "
    "Observert arbeidstid skaleres ikke opp for manglende økter. "
    "Spearman-rangkorrelasjon krever minst 8 gyldige blokker, minst 3 ulike eksponeringsnivåer "
    "og variasjon i fartsendringen."
)

LIMITATIONS = (
    "Analysen er eksplorativ og beskriver historisk samvariasjon, ikke en dokumentert effekt av arbeidstid. "
    "Registrert arbeidstid er ikke det samme som fysiologisk tid ved VO2max eller maksimalt oksygenopptak. "
    "Antall klassifiserte VO2-økter, samlet dokumentert arbeidstid og registrert tid med puls over LT2 er ulike mål og summeres ikke. "
    "En manuelt klassifisert VO2-økt uten dokumenterte arbeidsdrag er en manglende måling, ikke null minutter. "
    "Ingen identifiserte VO2-økter betyr ikke at høyintensiv trening ikke er gjennomført. "
    "Samvariasjon med TSS, terskeløkter eller øktfrekvens er ikke statistisk justering og ikke kausal analyse. "
    "To sterkt samvarierende eksponeringsvariabler kan representere mye av den samme informasjonen. "
    "Den høyeste korrelasjonen er ikke dokumentasjon på den viktigste treningsfaktoren. "
    "Gruppegrensene er beskrivende kategorier, ikke anbefalte treningsdoser. "
    "Analysen gir ingen treningsanbefaling."
)


def minutes_group(minutes_per_week: float) -> Optional[str]:
    """Plasser en uavrundet, ikke-negativ minuttverdi i de faste intervallene."""
    if isinstance(minutes_per_week, bool) or minutes_per_week is None:
        return None
    try:
        value = float(minutes_per_week)
    except (TypeError, ValueError):
        return None
    if value != value or value < 0:
        return None
    if value == 0:
        return GROUP_ZERO
    if value < 10:
        return GROUP_OVER_0_TO_UNDER_10
    if value < 20:
        return GROUP_FROM_10_TO_UNDER_20
    if value < 30:
        return GROUP_FROM_20_TO_UNDER_30
    return GROUP_FROM_30


def _session_coverage(row: dict[str, Any]) -> str:
    """Én gjensidig utelukkende kategori for en klassifisert VO2-økt."""
    duration_quality = row.get("work_duration_quality")
    high_intensity = _finite_number(row.get("high_intensity_work_duration_seconds"))
    if duration_quality == "PARTIAL" or row.get("partial_work_duration_seconds") is not None:
        return "partial"
    if (
        row.get("work_duration_complete") is True
        and high_intensity is not None
        and high_intensity >= 0
    ):
        return "complete"
    if row.get("work_duration_complete") is True:
        return "without_intensity"
    return "without_duration"


def _unresolved_high_intensity(row: dict[str, Any]) -> bool:
    if row.get("session_type") == VO2_SESSION_TYPE:
        return False
    if _finite_number(row.get("high_intensity_work_duration_seconds")) is not None:
        return True
    return row.get("interval_intensity_class") == "HIGH_INTENSITY" and row.get("interval_structure_quality") in {
        "STRONG",
        "MODERATE",
    }


def block_work_duration(block: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Dekning og eksponering for én belastningsperiode. Endrer ikke vo2_valid."""
    vo2_rows = [
        row
        for row in rows
        if row.get("classified") and row.get("session_type") == VO2_SESSION_TYPE
    ]
    categories = {"complete": 0, "partial": 0, "without_duration": 0, "without_intensity": 0}
    complete_seconds: list[float] = []
    partial_seconds = 0.0
    partial_known = False
    for row in vo2_rows:
        category = _session_coverage(row)
        categories[category] += 1
        if category == "complete":
            complete_seconds.append(float(row["high_intensity_work_duration_seconds"]))
        partial = _finite_number(row.get("partial_work_duration_seconds"))
        if category == "partial" and partial is not None:
            partial_seconds += partial
            partial_known = True

    vo2_count = len(vo2_rows)
    complete_count = categories["complete"]
    coverage = None if vo2_count == 0 else 100.0 * complete_count / vo2_count
    unknown_count = int(block.get("unknown_running_activity_count") or 0)
    unresolved = any(_unresolved_high_intensity(row) for row in rows if row.get("classified"))
    reasons: list[str] = []
    note = None
    valid = False
    seconds = None
    minutes_total = None
    minutes_per_week = None
    quality = "EXCLUDED"

    if block.get("vo2_valid") is not True:
        reasons.append("VO2_BLOCK_EXCLUDED")
    elif vo2_count == 0:
        if unknown_count > 0:
            reasons.append("UNCERTAIN_ZERO_WITH_UNKNOWN_ACTIVITIES")
            quality = "UNCERTAIN"
        elif unresolved:
            reasons.append("UNRESOLVED_HIGH_INTENSITY_MEASUREMENT")
            quality = "UNCERTAIN"
        else:
            valid = True
            seconds = 0.0
            minutes_total = 0.0
            minutes_per_week = 0.0
            quality = "VALID"
            note = ZERO_NOTE
            reasons.append(ZERO_NOTE)
    elif complete_count != vo2_count:
        quality = "INCOMPLETE"
        if categories["partial"]:
            reasons.append("PARTIAL_WORK_DURATION")
        if categories["without_duration"]:
            reasons.append("MISSING_WORK_DURATION")
        if categories["without_intensity"]:
            reasons.append("MISSING_INTENSITY_EVIDENCE")
    else:
        valid = True
        seconds = float(sum(complete_seconds))
        minutes_total = seconds / 60.0
        minutes_per_week = minutes_total / LOAD_WEEKS
        quality = "VALID"

    session_minutes = [value / 60.0 for value in complete_seconds]
    return {
        "vo2_sessions_with_complete_work_duration": complete_count,
        "vo2_sessions_with_partial_work_duration": categories["partial"],
        "vo2_sessions_without_work_duration": categories["without_duration"],
        "vo2_sessions_without_intensity_evidence": categories["without_intensity"],
        "work_duration_session_coverage_pct": coverage,
        "high_intensity_work_seconds": seconds,
        "high_intensity_work_minutes_total": minutes_total,
        "high_intensity_work_minutes_per_week": minutes_per_week,
        "median_work_minutes_per_vo2_session": None if not session_minutes else float(median(session_minutes)),
        "partial_work_duration_seconds": partial_seconds if partial_known else None,
        "high_intensity_work_valid": valid,
        "high_intensity_work_quality": quality,
        "high_intensity_work_quality_reasons": reasons,
        "high_intensity_work_note": note,
    }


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
            "Operativ heuristikk. Samvariasjon dokumenterer ikke en selvstendig fysiologisk treningseffekt "
            "og er ikke statistisk justering."
        ),
    }


def _block_id(block: dict[str, Any]) -> str:
    return f"{block.get('start_date')}|{block.get('end_date')}"


def _empty_group(group_id: str) -> dict[str, Any]:
    return {
        "group_id": group_id,
        "block_count": 0,
        "median_work_minutes_per_week": None,
        "median_vo2_session_count": None,
        "median_threshold_session_count": None,
        "median_weekly_tss": None,
        "median_speed_change_pct": None,
        "q1_speed_change_pct": None,
        "q3_speed_change_pct": None,
        "improved_block_count": 0,
        "improvement_rate_pct": None,
        "data_quality": "NO_DATA",
        "block_ids": [],
    }


def analyze_work_duration_dose_response(valid_blocks: list[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = {group_id: [] for group_id, _lower, _upper in GROUP_BOUNDS}
    seen: set[str] = set()
    for block in valid_blocks:
        if block.get("high_intensity_work_valid") is not True:
            continue
        minutes = _finite_number(block.get("high_intensity_work_minutes_per_week"))
        change = _finite_number(block.get("speed_change_pct"))
        tss = _finite_number(block.get("average_weekly_tss"))
        if minutes is None or minutes < 0 or change is None or tss is None or tss < 0:
            continue
        group_id = minutes_group(minutes)
        if group_id is None:
            continue
        identity = _block_id(block)
        if identity in seen:
            continue
        seen.add(identity)
        grouped[group_id].append(block)

    groups = []
    for group_id, _lower, _upper in GROUP_BOUNDS:
        rows = grouped[group_id]
        if not rows:
            groups.append(_empty_group(group_id))
            continue
        changes = [float(row["speed_change_pct"]) for row in rows]
        improved = sum(1 for value in changes if value > 0)
        show_spread = len(rows) >= 2
        groups.append(
            {
                "group_id": group_id,
                "block_count": len(rows),
                "median_work_minutes_per_week": float(
                    median([float(row["high_intensity_work_minutes_per_week"]) for row in rows])
                ),
                "median_vo2_session_count": float(median([float(row["vo2_session_count"]) for row in rows])),
                "median_threshold_session_count": float(
                    median([float(row["threshold_session_count"]) for row in rows])
                ),
                "median_weekly_tss": float(median([float(row["average_weekly_tss"]) for row in rows])),
                "median_speed_change_pct": float(median(changes)),
                "q1_speed_change_pct": _percentile(changes, 0.25) if show_spread else None,
                "q3_speed_change_pct": _percentile(changes, 0.75) if show_spread else None,
                "improved_block_count": improved,
                "improvement_rate_pct": 100.0 * improved / len(rows),
                "data_quality": data_quality(len(rows)),
                "block_ids": [_block_id(row) for row in rows],
            }
        )
    nonempty = sum(1 for group in groups if group["block_count"] > 0)
    return {
        "status": "INSUFFICIENT_DATA" if not valid_blocks else "DESCRIPTIVE_ONLY",
        "groups": groups,
        "group_count_with_data": nonempty,
        "limitations": (
            "Gruppene er faste beskrivende intervaller for høyintensiv arbeidstid per uke. "
            "De er ikke anbefalte treningsdoser og er ikke tilpasset observert fremgang."
        ),
    }


def _matched_correlation(blocks: list[dict[str, Any]], exposure_key: str, outcome_key: str) -> dict[str, Any]:
    return _correlation(
        blocks,
        exposure_key=exposure_key,
        outcome_key=outcome_key,
        min_levels=MIN_WORK_TIME_LEVELS,
        insufficient_levels_reason="INSUFFICIENT_EXPOSURE_LEVELS",
        minimum_levels_key="minimum_exposure_levels",
    )


def analyze_work_duration_response(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    valid_blocks = [block for block in blocks if block.get("high_intensity_work_valid") is True]
    exclusion_counts: dict[str, int] = {}
    for block in blocks:
        if block.get("high_intensity_work_valid") is True:
            continue
        for reason in block.get("high_intensity_work_quality_reasons") or []:
            if reason == ZERO_NOTE:
                continue
            exclusion_counts[reason] = exclusion_counts.get(reason, 0) + 1

    correlation = _matched_correlation(
        valid_blocks,
        "high_intensity_work_minutes_per_week",
        "speed_change_pct",
    )
    correlation["valid_block_count"] = len(valid_blocks)
    correlation["excluded_block_count"] = len(blocks) - len(valid_blocks)

    common_ids = [_block_id(block) for block in valid_blocks]
    matched = {
        "common_block_count": len(valid_blocks),
        "common_block_ids": common_ids,
        "frequency_speed_correlation": _matched_correlation(valid_blocks, "vo2_session_count", "speed_change_pct"),
        "work_time_speed_correlation": _matched_correlation(
            valid_blocks, "high_intensity_work_minutes_per_week", "speed_change_pct"
        ),
        "frequency_work_time_correlation": _matched_correlation(
            valid_blocks, "vo2_session_count", "high_intensity_work_minutes_per_week"
        ),
        "note": "Begge sammenhengene er beregnet på de samme analyseperiodene.",
    }

    load_confounding = _association(
        valid_blocks,
        "high_intensity_work_minutes_per_week",
        "average_weekly_tss",
        "HIGH_LOAD_CONFOUNDING_RISK",
    )
    threshold_confounding = _association(
        valid_blocks,
        "high_intensity_work_minutes_per_week",
        "threshold_session_count",
        "HIGH_THRESHOLD_CONFOUNDING_RISK",
    )
    frequency_association = _association(
        valid_blocks,
        "vo2_session_count",
        "high_intensity_work_minutes_per_week",
        "HIGH_FREQUENCY_WORK_TIME_ASSOCIATION",
    )

    dose_response = analyze_work_duration_dose_response(valid_blocks)
    quality_flags: list[str] = []
    if load_confounding["confounding_risk"]:
        quality_flags.append("HIGH_LOAD_CONFOUNDING_RISK")
    if threshold_confounding["confounding_risk"]:
        quality_flags.append("HIGH_THRESHOLD_CONFOUNDING_RISK")
    if frequency_association["confounding_risk"]:
        quality_flags.append("HIGH_FREQUENCY_WORK_TIME_ASSOCIATION")

    vo2_sessions = sum(int(block.get("vo2_session_count") or 0) for block in blocks)
    complete_sessions = sum(int(block.get("vo2_sessions_with_complete_work_duration") or 0) for block in blocks)
    partial_sessions = sum(int(block.get("vo2_sessions_with_partial_work_duration") or 0) for block in blocks)
    missing_sessions = sum(int(block.get("vo2_sessions_without_work_duration") or 0) for block in blocks)
    missing_intensity = sum(int(block.get("vo2_sessions_without_intensity_evidence") or 0) for block in blocks)
    excluded_missing = sum(
        1
        for block in blocks
        if block.get("vo2_valid") is True
        and block.get("high_intensity_work_valid") is not True
        and int(block.get("vo2_session_count") or 0) > 0
    )

    return {
        "status": correlation["status"],
        "valid_block_count": len(valid_blocks),
        "excluded_block_count": len(blocks) - len(valid_blocks),
        "work_duration_coverage": {
            "vo2_session_count": vo2_sessions,
            "vo2_sessions_with_complete_work_duration": complete_sessions,
            "vo2_sessions_with_partial_work_duration": partial_sessions,
            "vo2_sessions_without_work_duration": missing_sessions,
            "vo2_sessions_without_intensity_evidence": missing_intensity,
            "work_duration_session_coverage_pct": (
                None if vo2_sessions == 0 else 100.0 * complete_sessions / vo2_sessions
            ),
            "blocks_excluded_for_missing_work_duration": excluded_missing,
        },
        "correlation": correlation,
        "matched_block_comparison": matched,
        "load_confounding": load_confounding,
        "threshold_confounding": threshold_confounding,
        "frequency_work_time_association": frequency_association,
        "dose_response": dose_response,
        "quality_flags": quality_flags,
        "exclusion_counts": dict(sorted(exclusion_counts.items())),
        "method": METHOD,
        "limitations": LIMITATIONS,
    }
