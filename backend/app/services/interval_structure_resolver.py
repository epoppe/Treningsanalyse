"""Velg intervallkilde uten å endre rundebasert eller FIT-basert deteksjon.

Runder med STRONG eller MODERATE struktur beholdes. FIT brukes bare som
valgfri reservekilde når rundene er WEAK, UNKNOWN eller mangler, og bare
når FIT-strukturen er STRONG og uten vesentlige kvalitetsflagg.
"""

from __future__ import annotations

from typing import Any, Optional

from .fit_interval_structure_service import (
    FIT_INTERVAL_STRUCTURE_VERSION,
    MIN_SPEED_COVERAGE_PCT,
    analyze_fit_interval_structure,
)
from .interval_intensity import INTERVAL_INTENSITY_VERSION, assess_interval_intensity
from .interval_structure import (
    INTERVAL_MIN_WORK_REPEATS,
    INTERVAL_STRUCTURE_VERSION,
    MIN_INTERVENING_RECOVERIES,
    QUALITY_MODERATE,
    QUALITY_STRONG,
    QUALITY_UNKNOWN,
    QUALITY_WEAK,
)

INTERVAL_SOURCE_RESOLVER_VERSION = "interval-source-v1"

SOURCE_ACTIVITY_LAPS = "ACTIVITY_LAPS"
SOURCE_FIT_TIMESERIES = "FIT_TIMESERIES"
SOURCE_NONE = "NONE"

REASON_LAP_STRUCTURE_SUFFICIENT = "LAP_STRUCTURE_SUFFICIENT"
REASON_FIT_FALLBACK_DISABLED = "FIT_FALLBACK_DISABLED"
REASON_MISSING_LAP_DATA = "MISSING_LAP_DATA"
REASON_WEAK_LAP_STRUCTURE = "WEAK_LAP_STRUCTURE"
REASON_FIT_STRUCTURE_SELECTED = "FIT_STRUCTURE_SELECTED"
REASON_FIT_DATA_UNAVAILABLE = "FIT_DATA_UNAVAILABLE"
REASON_FIT_STRUCTURE_INSUFFICIENT = "FIT_STRUCTURE_INSUFFICIENT"
REASON_FIT_QUALITY_REJECTED = "FIT_QUALITY_REJECTED"
REASON_FIT_PROCESSING_ERROR = "FIT_PROCESSING_ERROR"

FIT_REJECT_FLAGS = (
    "POSSIBLE_TERRAIN_INFLUENCE",
    "POSSIBLE_STOP_AND_GO",
    "SIGNIFICANT_DATA_GAPS",
    "INSUFFICIENT_SPEED_DATA",
)


def lap_structure_needs_fit(lap_structure: dict[str, Any], lap_data_available: bool) -> bool:
    quality = lap_structure.get("interval_structure_quality")
    if not lap_data_available or quality in {QUALITY_WEAK, QUALITY_UNKNOWN, None}:
        return True
    return False


def resolve_interval_structure(
    lap_structure: dict[str, Any],
    *,
    lap_data_available: bool,
    use_fit_interval_fallback: bool = False,
    fit_records: Any = None,
    fit_load_status: Optional[str] = None,
    lt1_hr: Optional[float] = None,
    lt2_hr: Optional[float] = None,
    fit_analysis: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Returner valgt struktur, kilde og begrunnelse. FIT analyseres bare når det trengs."""
    lap_quality = lap_structure.get("interval_structure_quality")
    diagnostics = _empty_diagnostics(lap_quality, lap_data_available)
    if not use_fit_interval_fallback:
        diagnostics["fit_fallback_reason"] = REASON_FIT_FALLBACK_DISABLED
        diagnostics["interval_structure_source"] = _lap_source(lap_structure, lap_data_available)
        return _selected(lap_structure, diagnostics, lt1_hr, lt2_hr)

    if lap_quality in {QUALITY_STRONG, QUALITY_MODERATE} and lap_data_available:
        diagnostics["fit_fallback_reason"] = REASON_LAP_STRUCTURE_SUFFICIENT
        diagnostics["interval_structure_source"] = SOURCE_ACTIVITY_LAPS
        return _selected(lap_structure, diagnostics, lt1_hr, lt2_hr)

    diagnostics["fit_fallback_attempted"] = True
    trigger = REASON_MISSING_LAP_DATA if not lap_data_available else REASON_WEAK_LAP_STRUCTURE
    if fit_load_status == "processing_error":
        diagnostics["fit_fallback_reason"] = REASON_FIT_PROCESSING_ERROR
        diagnostics["interval_structure_source"] = _lap_source(lap_structure, lap_data_available)
        diagnostics["fit_fallback_trigger"] = trigger
        return _selected(lap_structure, diagnostics, lt1_hr, lt2_hr)
    if fit_records is None and fit_analysis is None:
        diagnostics["fit_fallback_reason"] = REASON_FIT_DATA_UNAVAILABLE
        diagnostics["interval_structure_source"] = _lap_source(lap_structure, lap_data_available)
        diagnostics["fit_fallback_trigger"] = trigger
        return _selected(lap_structure, diagnostics, lt1_hr, lt2_hr)

    analysis = fit_analysis
    if analysis is None:
        analysis = analyze_fit_interval_structure(fit_records)
    diagnostics["fit_structure_quality"] = analysis.get("interval_structure_quality")
    accepted, reject_reason = _fit_acceptable(analysis)
    if not accepted:
        diagnostics["fit_fallback_reason"] = reject_reason
        diagnostics["interval_structure_source"] = _lap_source(lap_structure, lap_data_available)
        diagnostics["fit_fallback_trigger"] = trigger
        return _selected(lap_structure, diagnostics, lt1_hr, lt2_hr)

    diagnostics["fit_fallback_used"] = True
    diagnostics["fit_fallback_reason"] = REASON_FIT_STRUCTURE_SELECTED
    diagnostics["fit_fallback_trigger"] = trigger
    diagnostics["interval_structure_source"] = SOURCE_FIT_TIMESERIES
    selected = dict(analysis)
    selected["candidate_work_laps"] = lap_structure.get("candidate_work_laps")
    return _selected(selected, diagnostics, lt1_hr, lt2_hr)


def summarize_interval_sources(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Tell unik aktivitet én gang. Nevneren er evaluerte løpeaktiviteter i forespørselen."""
    summary = {
        "evaluated_activity_count": 0,
        "lap_structure_selected_count": 0,
        "fit_fallback_attempted_count": 0,
        "fit_fallback_used_count": 0,
        "fit_unavailable_count": 0,
        "fit_quality_rejected_count": 0,
        "fit_processing_error_count": 0,
        "no_usable_structure_count": 0,
    }
    seen: set[str] = set()
    for row in rows:
        activity_id = str(row.get("activity_id"))
        if activity_id in seen:
            continue
        seen.add(activity_id)
        summary["evaluated_activity_count"] += 1
        if row.get("interval_structure_source") == SOURCE_ACTIVITY_LAPS:
            summary["lap_structure_selected_count"] += 1
        if row.get("fit_fallback_attempted"):
            summary["fit_fallback_attempted_count"] += 1
        if row.get("fit_fallback_used"):
            summary["fit_fallback_used_count"] += 1
        reason = row.get("fit_fallback_reason")
        if reason == REASON_FIT_DATA_UNAVAILABLE:
            summary["fit_unavailable_count"] += 1
        elif reason == REASON_FIT_QUALITY_REJECTED:
            summary["fit_quality_rejected_count"] += 1
        elif reason == REASON_FIT_PROCESSING_ERROR:
            summary["fit_processing_error_count"] += 1
        quality = row.get("interval_structure_quality")
        if quality not in {QUALITY_STRONG, QUALITY_MODERATE}:
            summary["no_usable_structure_count"] += 1
    return summary


def resolver_cache_parts(use_fit_interval_fallback: bool) -> tuple[Any, ...]:
    return (
        bool(use_fit_interval_fallback),
        INTERVAL_STRUCTURE_VERSION,
        FIT_INTERVAL_STRUCTURE_VERSION,
        INTERVAL_INTENSITY_VERSION,
        INTERVAL_SOURCE_RESOLVER_VERSION,
    )


def _fit_acceptable(analysis: dict[str, Any]) -> tuple[bool, str]:
    flags = set(analysis.get("interval_structure_flags") or [])
    coverage = analysis.get("speed_data_coverage_pct")
    if analysis.get("interval_structure_quality") != QUALITY_STRONG:
        return False, REASON_FIT_STRUCTURE_INSUFFICIENT
    if int(analysis.get("work_repeats") or 0) < INTERVAL_MIN_WORK_REPEATS:
        return False, REASON_FIT_STRUCTURE_INSUFFICIENT
    if int(analysis.get("recovery_segments") or 0) < MIN_INTERVENING_RECOVERIES:
        return False, REASON_FIT_STRUCTURE_INSUFFICIENT
    if coverage is None or float(coverage) < MIN_SPEED_COVERAGE_PCT:
        return False, REASON_FIT_QUALITY_REJECTED
    if flags.intersection(FIT_REJECT_FLAGS):
        return False, REASON_FIT_QUALITY_REJECTED
    return True, REASON_FIT_STRUCTURE_SELECTED


def _lap_source(lap_structure: dict[str, Any], lap_data_available: bool) -> str:
    if not lap_data_available:
        return SOURCE_NONE
    if lap_structure.get("interval_structure_quality") in {QUALITY_STRONG, QUALITY_MODERATE, QUALITY_WEAK}:
        return SOURCE_ACTIVITY_LAPS
    return SOURCE_NONE


def _empty_diagnostics(lap_quality: Optional[str], lap_data_available: bool) -> dict[str, Any]:
    return {
        "interval_structure_source": SOURCE_NONE if not lap_data_available else SOURCE_ACTIVITY_LAPS,
        "lap_structure_quality": lap_quality,
        "fit_structure_quality": None,
        "fit_fallback_attempted": False,
        "fit_fallback_used": False,
        "fit_fallback_reason": None,
        "fit_fallback_trigger": None,
        "selected_work_repeats": None,
        "selected_recovery_segments": None,
    }


def _selected(
    structure: dict[str, Any],
    diagnostics: dict[str, Any],
    lt1_hr: Optional[float],
    lt2_hr: Optional[float],
) -> dict[str, Any]:
    selected = dict(structure)
    intensity = assess_interval_intensity(selected, lt1_hr, lt2_hr)
    selected["interval_intensity"] = intensity
    diagnostics["selected_work_repeats"] = selected.get("work_repeats")
    diagnostics["selected_recovery_segments"] = selected.get("recovery_segments")
    diagnostics["interval_intensity_class"] = intensity.get("interval_intensity_class")
    diagnostics["interval_intensity_quality"] = intensity.get("interval_intensity_quality")
    selected["source_resolution"] = diagnostics
    selected["interval_structure_source"] = diagnostics["interval_structure_source"]
    return selected
