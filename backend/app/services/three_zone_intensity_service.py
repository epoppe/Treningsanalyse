"""Tredelt, tidsvektet intensitetsfordeling for én løpeaktivitet.

Bruker samme forbehandlede pulstidsserie som terskeltidsanalysen.
LT1 estimeres med eksisterende praksis når dokumentert LT1 mangler.
Ingen reserve fra gjennomsnittspuls, økttype eller aktivitetsnavn.
"""

from __future__ import annotations

from typing import Any, Optional

from .threshold_time_service import (
    COVERAGE_ACTIVITY_DURATION,
    COVERAGE_TIMESERIES_SPAN,
    COVERAGE_UNKNOWN,
    DURATION_MISMATCH_TOLERANCE_PCT,
    HR_COVERAGE_GOOD_PCT,
    HR_COVERAGE_MODERATE_PCT,
    QUALITY_GOOD,
    QUALITY_LOW,
    QUALITY_MISSING,
    QUALITY_MODERATE,
    QUALITY_UNCERTAIN,
    SECONDS_TOLERANCE,
    SIGNIFICANT_GAP_SHARE_PCT,
    STATUS_INSUFFICIENT,
    STATUS_OK,
    _finite,
    _positive_duration,
    prepare_hr_timeline,
)

THREE_ZONE_VERSION = "three-zone-intensity-v1"
THREE_ZONE_MODEL = "three_zone_lt1_lt2"
PERCENT_TOLERANCE = 1e-6

METHOD = (
    "Gyldig puls ved tidspunkt t representerer intervallet frem til neste måling "
    "når avstanden er høyst 5 sekunder. Lav intensitet er puls til og med LT1. "
    "Moderat intensitet er puls over LT1 og til og med LT2. Høy intensitet er puls over LT2. "
    "Prosentene bruker gyldig observert pulstid som nevner."
)
LIMITATIONS = (
    "Dette er en tredelt intensitetsmodell, ikke Garmins fem pulssoner og ikke en eksakt fysiologisk måling. "
    "Når dokumentert LT1 mangler, estimeres LT1 som 85 prosent av historisk LT2. "
    "Fordelingen mellom lav og moderat intensitet er da usikker. "
    "Registrert puls påvirkes av pulsforsinkelse og pulsdrift. "
    "Manglende puls erstattes ikke med gjennomsnittspuls."
)


def _empty_distribution(flags: list[str], threshold_information: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": STATUS_INSUFFICIENT,
        "model": THREE_ZONE_MODEL,
        "algorithm_version": THREE_ZONE_VERSION,
        "threshold_information": threshold_information,
        "low_intensity_seconds": None,
        "moderate_intensity_seconds": None,
        "high_intensity_seconds": None,
        "low_intensity_pct": None,
        "moderate_intensity_pct": None,
        "high_intensity_pct": None,
        "valid_hr_seconds": None,
        "unknown_hr_seconds": None,
        "data_gap_seconds": None,
        "hr_coverage_pct": None,
        "quality": QUALITY_MISSING,
        "quality_flags": list(dict.fromkeys(flags)),
        "method": METHOD,
        "limitations": LIMITATIONS,
    }


def threshold_information(
    *,
    lt1_hr_bpm: Optional[float],
    lt2_hr_bpm: Optional[float],
    lt2_source: Optional[str],
    lt2_observed_date: Optional[str],
    lt2_age_days: Optional[int],
    lt2_is_fallback: bool,
) -> dict[str, Any]:
    lt1_estimated = lt1_hr_bpm is not None and lt2_hr_bpm is not None
    return {
        "lt1_hr_bpm": lt1_hr_bpm,
        "lt2_hr_bpm": lt2_hr_bpm,
        "lt1_source": "ESTIMATED_FROM_LT2" if lt1_estimated else "MISSING",
        "lt2_source": lt2_source or ("MISSING" if lt2_hr_bpm is None else "UNKNOWN"),
        "lt1_is_estimated": lt1_estimated,
        "lt2_observed_date": lt2_observed_date,
        "lt2_age_days": lt2_age_days,
        "lt2_is_fallback": bool(lt2_is_fallback),
        "low_display_hr": None if lt1_hr_bpm is None else f"≤{int(round(lt1_hr_bpm))} bpm",
        "moderate_display_hr": (
            None
            if lt1_hr_bpm is None or lt2_hr_bpm is None
            else f"{int(round(lt1_hr_bpm)) + 1}–{int(round(lt2_hr_bpm))} bpm"
        ),
        "high_display_hr": None if lt2_hr_bpm is None else f">{int(round(lt2_hr_bpm))} bpm",
    }


def calculate_three_zone_distribution(
    series: Any,
    lt1_hr_bpm: Any,
    lt2_hr_bpm: Any,
    activity_duration_seconds: Any = None,
    *,
    elapsed_duration_seconds: Any = None,
    threshold_info: Optional[dict[str, Any]] = None,
    timeline: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Fordel gyldig pulstid i lav, moderat og høy intensitet."""
    duration = _positive_duration(activity_duration_seconds)
    elapsed_duration = _positive_duration(elapsed_duration_seconds)
    info = threshold_info or threshold_information(
        lt1_hr_bpm=_finite(lt1_hr_bpm),
        lt2_hr_bpm=_finite(lt2_hr_bpm),
        lt2_source=None,
        lt2_observed_date=None,
        lt2_age_days=None,
        lt2_is_fallback=False,
    )
    flags: list[str] = []
    lt1 = _finite(lt1_hr_bpm)
    lt2 = _finite(lt2_hr_bpm)
    if lt2 is None:
        flags.extend(["MISSING_LT2", "MISSING_HISTORICAL_LT2"])
    if lt1 is None:
        flags.append("MISSING_LT1")
    if lt1 is not None and lt2 is not None and lt1 >= lt2:
        flags.append("INVALID_THRESHOLD_ORDER")
    if info.get("lt1_is_estimated"):
        flags.append("ESTIMATED_LT1")
    if info.get("lt2_is_fallback"):
        flags.append("HISTORICAL_LT2_FALLBACK")
    if lt1 is None or lt2 is None or lt2 <= 0 or lt1 >= lt2:
        return _empty_distribution(flags, info)

    prepared = timeline if timeline is not None else prepare_hr_timeline(series)
    flags.extend(prepared.get("flags") or [])
    if not prepared.get("ok"):
        return _empty_distribution(flags, info)

    dt = prepared["dt"]
    heart_rate = prepared["heart_rate"]
    usable = prepared["usable"]
    unknown = prepared["unknown"]
    gap = prepared["gap"]
    elapsed = float(prepared["elapsed"] or 0.0)

    low = usable & (heart_rate <= lt1)
    moderate = usable & (heart_rate > lt1) & (heart_rate <= lt2)
    high = usable & (heart_rate > lt2)
    low_seconds = float(dt[low].sum())
    moderate_seconds = float(dt[moderate].sum())
    high_seconds = float(dt[high].sum())
    unknown_seconds = float(dt[unknown].sum())
    gap_seconds = float(dt[gap].sum())
    valid_seconds = low_seconds + moderate_seconds + high_seconds

    if gap_seconds > 0 and elapsed > 0 and (gap_seconds / elapsed) * 100.0 >= SIGNIFICANT_GAP_SHARE_PCT:
        flags.append("SIGNIFICANT_DATA_GAPS")

    if duration is None:
        flags.append("UNKNOWN_ACTIVE_DURATION")
        coverage_basis = COVERAGE_TIMESERIES_SPAN if elapsed > 0 else COVERAGE_UNKNOWN
        denominator = elapsed if elapsed > 0 else None
    else:
        coverage_basis = COVERAGE_ACTIVITY_DURATION
        denominator = duration
        if elapsed > 0 and abs(elapsed - duration) / duration * 100.0 > DURATION_MISMATCH_TOLERANCE_PCT:
            flags.append("DURATION_MISMATCH")

    coverage = None if denominator is None or denominator <= 0 else valid_seconds / denominator * 100.0
    if coverage is not None and coverage < HR_COVERAGE_MODERATE_PCT:
        flags.append("INSUFFICIENT_HR_COVERAGE")

    pause_reference = elapsed_duration if elapsed_duration is not None else elapsed
    if (
        duration is not None
        and pause_reference is not None
        and pause_reference > duration * (1.0 + DURATION_MISMATCH_TOLERANCE_PCT / 100.0)
        and gap_seconds > 0
    ):
        flags.append("POSSIBLE_AUTOPAUSE")

    if valid_seconds <= SECONDS_TOLERANCE:
        result = _empty_distribution(flags, info)
        result["unknown_hr_seconds"] = unknown_seconds
        result["data_gap_seconds"] = gap_seconds
        return result

    inconsistent = coverage_basis != COVERAGE_ACTIVITY_DURATION or "DURATION_MISMATCH" in flags
    if inconsistent or coverage is None:
        quality = QUALITY_UNCERTAIN
    elif coverage >= HR_COVERAGE_GOOD_PCT:
        quality = QUALITY_GOOD
    elif coverage >= HR_COVERAGE_MODERATE_PCT:
        quality = QUALITY_MODERATE
    else:
        quality = QUALITY_LOW

    return {
        "status": STATUS_OK,
        "model": THREE_ZONE_MODEL,
        "algorithm_version": THREE_ZONE_VERSION,
        "threshold_information": info,
        "low_intensity_seconds": low_seconds,
        "moderate_intensity_seconds": moderate_seconds,
        "high_intensity_seconds": high_seconds,
        "low_intensity_pct": low_seconds / valid_seconds * 100.0,
        "moderate_intensity_pct": moderate_seconds / valid_seconds * 100.0,
        "high_intensity_pct": high_seconds / valid_seconds * 100.0,
        "valid_hr_seconds": valid_seconds,
        "unknown_hr_seconds": unknown_seconds,
        "data_gap_seconds": gap_seconds,
        "hr_coverage_pct": coverage,
        "quality": quality,
        "quality_flags": list(dict.fromkeys(flags)),
        "method": METHOD,
        "limitations": LIMITATIONS,
    }
