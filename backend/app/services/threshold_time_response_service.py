"""Eksplorativ sammenheng mellom registrert tid nær LT2 og fart ved samme puls.

Gjenbruker analyseblokkene fra load-speed-response og aktivitetsmålingen
calculate_threshold_time. Leser lagrede tidsserier i batch. Skriver ingenting
og kaller ikke Garmin. Gruppegrensene er beskrivende, ikke treningsdoser.
"""

from __future__ import annotations

import time
from datetime import date, datetime, time as time_of_day, timedelta
from statistics import median
from typing import Any, Optional

from sqlalchemy.orm import Session, joinedload

from ..database.models.activity import Activity
from ..storage import DataStorage
from ..utils.activity_filters import is_running_activity
from .activity_time import activity_local_date, local_date_from_utc
from .classified_session_basis import (
    daterange_contains,
    threshold_history_rows,
    thresholds_on_local_day,
    validated_duration_minutes,
)
from .load_dose_response_service import _finite_number
from .intensity_pattern_service import analyze_intensity_patterns
from .lt1_sensitivity_service import (
    LT1_SHIFT_BPM,
    SCENARIO_HIGHER,
    SCENARIO_LOWER,
    analyze_lt1_sensitivity,
    scenario_zone_measurement,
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
from .segment_hr_history_service import _percentile
from .session_frequency_dose_response import data_quality
from .threshold_time_coverage import (
    build_coverage_diagnostics,
    fit_reason_for_status,
    fit_status_is_technical,
    ordered_reasons,
)
from .three_zone_intensity_service import (
    STATUS_OK as THREE_ZONE_OK,
    calculate_three_zone_distribution,
    threshold_information,
)
from .threshold_time_service import (
    QUALITY_GOOD,
    QUALITY_LOW,
    QUALITY_MISSING,
    QUALITY_MODERATE,
    QUALITY_UNCERTAIN,
    calculate_threshold_time,
    historical_lt2_observation,
    prepare_hr_timeline,
)

LOAD_WEEKS = LOAD_DAYS / 7
FIT_BATCH_SIZE = 40
MIN_THRESHOLD_TIME_LEVELS = 3
MIN_INTENSITY_LEVELS = 3
HIGH_LOAD_CONFOUNDING_ABS_RHO = 0.7

MIN_ACTIVITY_COVERAGE_PCT = 90.0
MIN_DURATION_COVERAGE_PCT = 95.0
MIN_BLOCK_HR_COVERAGE_PCT = 90.0
USABLE_ACTIVITY_QUALITIES = frozenset({QUALITY_GOOD, QUALITY_MODERATE})

GROUP_BOUNDS = (
    ("UNDER_15", 0.0, 15.0),
    ("FROM_15_TO_30", 15.0, 30.0),
    ("FROM_30_TO_45", 30.0, 45.0),
    ("FROM_45_TO_60", 45.0, 60.0),
    ("FROM_60", 60.0, None),
)

METHOD = (
    "Analyseblokkene er de samme 70-dagersblokkene som load-speed-response. "
    "En blokk må allerede være gyldig der. I belastningsperioden summeres registrert tid "
    "med puls mellom 92 og 100 prosent av historisk LT2 for alle relevante løpeaktiviteter, "
    "uavhengig av økttype. Hver aktivitet beregnes med calculate_threshold_time og samme "
    "historiske LT2-oppslag som enkeltaktivitetsanalysen. "
    "near_lt2_minutes_per_week er samlet registrert tid delt på 60 og deretter på 4. "
    "Bare aktiviteter med kvalitet GOOD eller MODERATE inngår som brukbare målinger. "
    "Manglende dekning skaleres ikke opp. "
    "Spearman-rangkorrelasjon krever minst 8 gyldige blokker, minst 3 ulike eksponeringsnivåer "
    "og variasjon i fartsendringen."
)
LIMITATIONS = (
    "Analysen er eksplorativ og beskriver historisk samvariasjon, ikke en dokumentert effekt "
    "av tid nær terskelpuls. Puls reagerer med forsinkelse, så registrert tid kan avvike fra "
    "faktisk arbeidstid ved terskelintensitet. Perioder med flere minutter nær LT2 kan også ha "
    "høyere samlet treningsbelastning. Det gjøres ingen statistisk korreksjon for TSS. "
    "Kvalitetsgrensene for dekning er operative heuristikker. "
    "Analysen beregner ikke optimal terskeldose og gir ingen treningsanbefaling."
)

INTENSITY_METHOD = (
    "Intensitetsfordelingen bruker samme 28-dagers belastningsperiode som terskeltidsanalysen. "
    "For hver relevant løpeaktivitet hentes historisk LT1 og LT2 på aktivitetens lokale dato. "
    "Pulstidsserien forbehandles én gang og fordeles med calculate_three_zone_distribution(). "
    "Lav intensitet er puls til og med LT1. Moderat intensitet er puls over LT1 og til og med LT2. "
    "Høy intensitet er puls over LT2. Tid nær LT2 telles ikke på nytt. "
    "Sekundene i hver sone summeres over de brukbare aktivitetene. "
    "Prosentene beregnes deretter fra samlet gyldig pulstid. "
    "Gjennomsnitt av aktivitetsprosenter brukes ikke. Ukjent pulstid inngår ikke i nevneren. "
    "Sammenhengen undersøker bare andelen lav intensitet mot prosentvis fartsendring "
    "ved den valgte standardiserte pulsen. Intensitetsandelene summerer til 100 prosent "
    "og er derfor innbyrdes avhengige. Separate korrelasjoner for moderat og høy intensitet beregnes ikke."
)
INTENSITY_LIMITATIONS = (
    "Analysen er deskriptiv og eksplorativ. Den beskriver historisk samvariasjon, ikke årsak. "
    "Grensen mellom lav og moderat intensitet er estimert fra historisk terskelpuls. "
    "Medianene for lav, moderat og høy intensitet er beregnet hver for seg over gyldige blokker "
    "og summerer ikke nødvendigvis til 100 prosent. "
    "Treningsmengde og andre treningsforhold kan påvirke sammenhengen. "
    "Det gjøres ingen statistisk korreksjon. "
    "Analysen klassifiserer ikke polarisert eller pyramidal trening og gir ingen treningsanbefaling."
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
    for group_id, lower, upper in GROUP_BOUNDS:
        if value >= lower and (upper is None or value < upper):
            return group_id
    return None


def load_period_running_activities(db: Session, start: date, end: date) -> list[Activity]:
    """Løpeaktiviteter i belastningsvinduet, uten runder og uten hele historikken."""
    window_start = start - timedelta(days=1)
    window_end = end + timedelta(days=1)
    rows = (
        db.query(Activity)
        .options(joinedload(Activity.activity_type))
        .filter(
            Activity.start_time >= datetime.combine(window_start, time_of_day.min),
            Activity.start_time < datetime.combine(window_end + timedelta(days=1), time_of_day.min),
        )
        .all()
    )
    selected = []
    seen: set[str] = set()
    for activity in rows:
        activity_id = str(activity.activity_id)
        if activity_id in seen or not is_running_activity(activity, include_treadmill=False):
            continue
        if not daterange_contains(activity_local_date(activity), start, end):
            continue
        seen.add(activity_id)
        selected.append(activity)
    return selected


def load_fit_series_map(
    storage: DataStorage,
    activity_ids: list[Any],
) -> tuple[dict[str, Any], dict[str, str], int]:
    """Filtrert batchinnlesing. Returnerer serier, status og antall parquet-oppslag."""
    found: dict[str, Any] = {}
    status: dict[str, str] = {}
    numeric_ids: list[str] = []
    seen: set[str] = set()
    for activity_id in activity_ids:
        key = str(activity_id)
        if key in seen:
            continue
        seen.add(key)
        try:
            int(key)
        except (TypeError, ValueError):
            status[key] = "invalid_activity_id"
            continue
        numeric_ids.append(int(key))

    reads = 0
    for offset in range(0, len(numeric_ids), FIT_BATCH_SIZE):
        batch = numeric_ids[offset : offset + FIT_BATCH_SIZE]
        if not batch:
            continue
        reads += 1
        try:
            series, batch_status = storage.get_activity_details_map(batch)
        except Exception:
            series, batch_status = {}, {str(activity_id): "processing_error" for activity_id in batch}
        found.update(series or {})
        for activity_id in batch:
            key = str(activity_id)
            if batch_status and key in batch_status:
                status[key] = batch_status[key]
            elif key in found:
                status[key] = "available"
            else:
                status[key] = "unavailable"
    return found, status, reads


def _series_has_hr_column(series: Any) -> bool:
    """Pulsserie finnes når kolonnen er lagret og minst én verdi kan leses."""
    if series is None:
        return False
    columns = getattr(series, "columns", None)
    if columns is not None:
        if "heart_rate" not in columns:
            return False
        values = series["heart_rate"]
        try:
            return bool(values.notna().any())
        except Exception:
            return False
    if isinstance(series, list):
        return any(isinstance(row, dict) and row.get("heart_rate") is not None for row in series)
    return False


def measure_activity(
    activity: Activity,
    history: list[Any],
    series: Any,
    fit_read_status: Optional[str] = None,
) -> dict[str, Any]:
    local_day = activity_local_date(activity)
    lt1, lt2 = thresholds_on_local_day(history, local_day)
    observation = historical_lt2_observation(history, local_day)
    duration_minutes = validated_duration_minutes(activity.duration)
    duration_seconds = None if duration_minutes is None else duration_minutes * 60.0
    processing_failed = False
    timeline = None
    try:
        timeline = prepare_hr_timeline(series)
        measurement = calculate_threshold_time(
            series,
            lt2,
            activity.duration,
            elapsed_duration_seconds=activity.elapsed_duration,
            timeline=timeline,
        )
    except Exception:
        processing_failed = True
        measurement = {
            "quality": QUALITY_MISSING,
            "near_lt2_time_seconds": None,
            "valid_hr_seconds": None,
            "hr_coverage_pct": None,
            "quality_flags": [],
        }
    try:
        observed_date = None
        age_days = None
        source = None
        if observation is not None and observation.observed_at is not None:
            observed_day = local_date_from_utc(observation.observed_at)
            if observed_day <= local_day:
                observed_date = observed_day.isoformat()
                age_days = (local_day - observed_day).days
                source = observation.source
        zones = calculate_three_zone_distribution(
            series,
            lt1,
            lt2,
            activity.duration,
            elapsed_duration_seconds=activity.elapsed_duration,
            threshold_info=threshold_information(
                lt1_hr_bpm=lt1,
                lt2_hr_bpm=lt2,
                lt2_source=source,
                lt2_observed_date=observed_date,
                lt2_age_days=age_days,
                lt2_is_fallback=bool(observation.is_fallback) if observation is not None else False,
            ),
            timeline=timeline,
        )
        try:
            lt1_scenarios = {
                SCENARIO_LOWER: scenario_zone_measurement(
                    series,
                    lt1,
                    lt2,
                    activity.duration,
                    elapsed_duration_seconds=activity.elapsed_duration,
                    timeline=timeline,
                    delta_bpm=-LT1_SHIFT_BPM,
                    duration_seconds=duration_seconds,
                    usable_qualities=set(USABLE_ACTIVITY_QUALITIES),
                    ok_status=THREE_ZONE_OK,
                    lt2_source=source,
                    lt2_observed_date=observed_date,
                    lt2_age_days=age_days,
                    lt2_is_fallback=bool(observation.is_fallback) if observation is not None else False,
                ),
                SCENARIO_HIGHER: scenario_zone_measurement(
                    series,
                    lt1,
                    lt2,
                    activity.duration,
                    elapsed_duration_seconds=activity.elapsed_duration,
                    timeline=timeline,
                    delta_bpm=LT1_SHIFT_BPM,
                    duration_seconds=duration_seconds,
                    usable_qualities=set(USABLE_ACTIVITY_QUALITIES),
                    ok_status=THREE_ZONE_OK,
                    lt2_source=source,
                    lt2_observed_date=observed_date,
                    lt2_age_days=age_days,
                    lt2_is_fallback=bool(observation.is_fallback) if observation is not None else False,
                ),
            }
        except Exception:
            lt1_scenarios = {}
    except Exception:
        lt1_scenarios = {}
        zones = {
            "status": "INSUFFICIENT_DATA",
            "quality": QUALITY_MISSING,
            "low_intensity_seconds": None,
            "moderate_intensity_seconds": None,
            "high_intensity_seconds": None,
            "low_intensity_pct": None,
            "moderate_intensity_pct": None,
            "high_intensity_pct": None,
            "valid_hr_seconds": None,
            "hr_coverage_pct": None,
            "quality_flags": [],
        }

    status = fit_read_status
    if processing_failed and not fit_status_is_technical(status):
        status = "processing_error"
    if status is None:
        status = "available" if series is not None else "unavailable"

    fit_available = series is not None and status == "available"
    fit_technical_error = fit_status_is_technical(status)
    lt2_value = _finite_number(lt2)
    historical_lt2_available = observation is not None
    historical_lt2_valid = lt2_value is not None and lt2_value > 0
    observed_date = None
    age_days = None
    if observation is not None and observation.observed_at is not None:
        observed_day = local_date_from_utc(observation.observed_at)
        if observed_day <= local_day:
            observed_date = observed_day.isoformat()
            age_days = (local_day - observed_day).days

    quality = measurement.get("quality") or QUALITY_MISSING
    usable = (
        quality in USABLE_ACTIVITY_QUALITIES
        and measurement.get("near_lt2_time_seconds") is not None
        and duration_seconds is not None
    )
    flags = list(measurement.get("quality_flags") or [])
    reasons: list[str] = []
    fit_reason = fit_reason_for_status(status, fit_available)
    if fit_reason:
        reasons.append(fit_reason)
    if not historical_lt2_available:
        reasons.append("MISSING_HISTORICAL_LT2")
    elif not historical_lt2_valid or "INVALID_LT2" in flags:
        reasons.append("INVALID_LT2")
    if duration_seconds is None:
        reasons.append("MISSING_ACTIVITY_DURATION")
    if fit_available and (not _series_has_hr_column(series) or "MISSING_HR_TIMESERIES" in flags):
        reasons.append("MISSING_HR_TIMESERIES")
    if "INSUFFICIENT_HR_COVERAGE" in flags or quality == QUALITY_LOW:
        reasons.append("LOW_HR_COVERAGE")
    if quality == QUALITY_UNCERTAIN or "UNKNOWN_ACTIVE_DURATION" in flags:
        reasons.append("UNCERTAIN_DURATION")
    if "SIGNIFICANT_DATA_GAPS" in flags:
        reasons.append("SIGNIFICANT_DATA_GAPS")
    if "DURATION_MISMATCH" in flags:
        reasons.append("DURATION_MISMATCH")
    if fit_technical_error:
        reasons.append("FIT_PROCESSING_ERROR")

    return {
        "activity_id": str(activity.activity_id),
        "local_date": local_day.isoformat(),
        "duration_seconds": duration_seconds,
        "has_fit": series is not None,
        "has_historical_lt2": lt2 is not None,
        "lt2_hr_bpm": lt2,
        "quality": quality,
        "usable": usable,
        "near_lt2_time_seconds": measurement.get("near_lt2_time_seconds") if usable else None,
        "valid_hr_seconds": measurement.get("valid_hr_seconds"),
        "hr_coverage_pct": measurement.get("hr_coverage_pct"),
        "quality_flags": flags,
        "fit_available": fit_available,
        "fit_read_status": status,
        "fit_technical_error": fit_technical_error,
        "historical_lt2_available": historical_lt2_available,
        "historical_lt2_valid": historical_lt2_valid,
        "lt2_observed_date": observed_date,
        "lt2_age_days": age_days,
        "duration_available": duration_seconds is not None,
        "hr_timeseries_available": fit_available and _series_has_hr_column(series),
        "measurement_quality": quality,
        "measurement_usable": usable,
        "exclusion_reasons": ordered_reasons(reasons),
        "intensity_status": zones.get("status"),
        "intensity_quality": zones.get("quality") or QUALITY_MISSING,
        "intensity_usable": (
            zones.get("status") == THREE_ZONE_OK
            and zones.get("quality") in USABLE_ACTIVITY_QUALITIES
            and zones.get("low_intensity_seconds") is not None
            and zones.get("moderate_intensity_seconds") is not None
            and zones.get("high_intensity_seconds") is not None
            and zones.get("valid_hr_seconds") is not None
            and duration_seconds is not None
        ),
        "low_intensity_seconds": zones.get("low_intensity_seconds"),
        "moderate_intensity_seconds": zones.get("moderate_intensity_seconds"),
        "high_intensity_seconds": zones.get("high_intensity_seconds"),
        "intensity_valid_hr_seconds": zones.get("valid_hr_seconds"),
        "intensity_hr_coverage_pct": zones.get("hr_coverage_pct"),
        "intensity_quality_flags": list(zones.get("quality_flags") or []),
        "lt1_hr_bpm": lt1,
        "lt1_scenarios": lt1_scenarios,
    }


def _block_activities(block: dict[str, Any], activities: list[Activity]) -> list[Activity]:
    start = date.fromisoformat(block["load_start"])
    end = date.fromisoformat(block["load_end"])
    return [
        activity
        for activity in activities
        if daterange_contains(activity_local_date(activity), start, end)
    ]


def summarize_load_period(
    block: dict[str, Any],
    activities: list[Activity],
    measurements: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    rows = _block_activities(block, activities)
    running_count = len(rows)
    fit_count = 0
    lt2_count = 0
    measurable_count = 0
    low_count = 0
    uncertain_count = 0
    missing_duration = False
    total_duration = 0.0
    measured_duration = 0.0
    valid_hr = 0.0
    near_seconds = 0.0
    known_duration_count = 0

    for activity in rows:
        measured = measurements[str(activity.activity_id)]
        if measured["has_fit"]:
            fit_count += 1
        if measured["has_historical_lt2"]:
            lt2_count += 1
        if measured["quality"] == QUALITY_LOW:
            low_count += 1
        if measured["quality"] == QUALITY_UNCERTAIN:
            uncertain_count += 1
        duration = measured["duration_seconds"]
        if duration is None:
            missing_duration = True
        else:
            known_duration_count += 1
            total_duration += duration
        valid = _finite_number(measured.get("valid_hr_seconds"))
        if valid is not None and valid > 0:
            valid_hr += valid
        if measured["usable"]:
            measurable_count += 1
            if duration is not None:
                measured_duration += duration
            near_seconds += float(measured["near_lt2_time_seconds"])

    missing_count = running_count - measurable_count
    activity_coverage = None if running_count == 0 else 100.0 * measurable_count / running_count
    duration_coverage = None if missing_duration or total_duration <= 0 else 100.0 * measured_duration / total_duration
    hr_coverage = None if missing_duration or total_duration <= 0 else 100.0 * valid_hr / total_duration
    minutes_total = near_seconds / 60.0
    minutes_per_week = minutes_total / LOAD_WEEKS

    reasons: list[str] = []
    if not block.get("valid"):
        reasons.extend(block.get("exclusion_reasons") or ["LOAD_SPEED_BLOCK_EXCLUDED"])
    if running_count < 1:
        reasons.append("NO_RUNNING_ACTIVITIES")
    if missing_duration:
        reasons.append("MISSING_ACTIVITY_DURATION")
    if activity_coverage is None or activity_coverage < MIN_ACTIVITY_COVERAGE_PCT:
        reasons.append("INSUFFICIENT_ACTIVITY_COVERAGE")
    if duration_coverage is None or duration_coverage < MIN_DURATION_COVERAGE_PCT:
        reasons.append("INSUFFICIENT_DURATION_COVERAGE")
    if hr_coverage is None or hr_coverage < MIN_BLOCK_HR_COVERAGE_PCT:
        reasons.append("INSUFFICIENT_HR_COVERAGE")
    if lt2_count < running_count and running_count > 0:
        reasons.append("MISSING_HISTORICAL_LT2")
    if fit_count < running_count and running_count > 0:
        reasons.append("MISSING_FIT_TIMESERIES")

    incomplete = (
        activity_coverage is None
        or activity_coverage < 100.0
        or duration_coverage is None
        or duration_coverage < 100.0
        or missing_duration
    )
    if near_seconds == 0 and incomplete and running_count > 0:
        reasons.append("ZERO_OBSERVED_WITH_INCOMPLETE_COVERAGE")

    valid = (
        bool(block.get("valid"))
        and running_count >= 1
        and not missing_duration
        and activity_coverage is not None
        and activity_coverage >= MIN_ACTIVITY_COVERAGE_PCT
        and duration_coverage is not None
        and duration_coverage >= MIN_DURATION_COVERAGE_PCT
        and hr_coverage is not None
        and hr_coverage >= MIN_BLOCK_HR_COVERAGE_PCT
        and block.get("speed_change_pct") is not None
        and block.get("average_weekly_tss") is not None
    )
    if valid:
        quality = QUALITY_GOOD if hr_coverage >= 95.0 else QUALITY_MODERATE
    elif running_count == 0 or measurable_count == 0:
        quality = QUALITY_MISSING
    elif missing_duration or uncertain_count:
        quality = QUALITY_UNCERTAIN
    else:
        quality = QUALITY_LOW

    # Diagnostiske minutter returneres også når blokken er ugyldig, men bare fra brukbare målinger.
    return {
        **block,
        "running_activity_count": running_count,
        "activities_with_fit_count": fit_count,
        "activities_with_historical_lt2_count": lt2_count,
        "measurable_activity_count": measurable_count,
        "missing_activity_count": missing_count,
        "low_quality_activity_count": low_count,
        "uncertain_activity_count": uncertain_count,
        "total_running_duration_seconds": None if missing_duration else total_duration,
        "measured_running_duration_seconds": None if missing_duration else measured_duration,
        "valid_hr_seconds": valid_hr,
        "near_lt2_time_seconds": near_seconds,
        "near_lt2_minutes_total": minutes_total,
        "near_lt2_minutes_per_week": minutes_per_week,
        "activity_coverage_pct": activity_coverage,
        "duration_coverage_pct": duration_coverage,
        "hr_coverage_pct": hr_coverage,
        "threshold_time_valid": valid,
        "threshold_time_quality": quality,
        "threshold_time_quality_reasons": list(dict.fromkeys(reasons)),
        "threshold_time_exclusion_reasons": [] if valid else list(dict.fromkeys(reasons)),
    }


def summarize_intensity_distribution(
    block: dict[str, Any],
    activities: list[Activity],
    measurements: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Summer faktisk pulstid i intensitetssonene. Prosentene kommer fra samlet gyldig pulstid."""
    rows = _block_activities(block, activities)
    running_count = len(rows)
    missing_duration = False
    total_duration = 0.0
    measured_duration = 0.0
    valid_hr = 0.0
    low_seconds = 0.0
    moderate_seconds = 0.0
    high_seconds = 0.0
    measured_count = 0
    estimated_lt1 = False
    fit_count = 0
    lt2_count = 0

    for activity in rows:
        measured = measurements[str(activity.activity_id)]
        if measured.get("has_fit"):
            fit_count += 1
        if measured.get("has_historical_lt2"):
            lt2_count += 1
        duration = measured.get("duration_seconds")
        if duration is None:
            missing_duration = True
        else:
            total_duration += float(duration)
        valid = _finite_number(measured.get("intensity_valid_hr_seconds"))
        if valid is not None and valid > 0:
            valid_hr += valid
        if measured.get("intensity_usable"):
            measured_count += 1
            if duration is not None:
                measured_duration += float(duration)
            low_seconds += float(measured["low_intensity_seconds"])
            moderate_seconds += float(measured["moderate_intensity_seconds"])
            high_seconds += float(measured["high_intensity_seconds"])
            if "ESTIMATED_LT1" in (measured.get("intensity_quality_flags") or []):
                estimated_lt1 = True

    activity_coverage = None if running_count == 0 else 100.0 * measured_count / running_count
    duration_coverage = None if missing_duration or total_duration <= 0 else 100.0 * measured_duration / total_duration
    hr_coverage = None if missing_duration or total_duration <= 0 else 100.0 * valid_hr / total_duration
    included_valid = low_seconds + moderate_seconds + high_seconds
    has_measurement = measured_count > 0 and included_valid > 0

    reasons: list[str] = []
    if not block.get("valid"):
        reasons.extend(block.get("exclusion_reasons") or ["LOAD_SPEED_BLOCK_EXCLUDED"])
    if running_count < 1:
        reasons.append("NO_RUNNING_ACTIVITIES")
    if missing_duration:
        reasons.append("MISSING_ACTIVITY_DURATION")
    if activity_coverage is None or activity_coverage < MIN_ACTIVITY_COVERAGE_PCT:
        reasons.append("INSUFFICIENT_ACTIVITY_COVERAGE")
    if duration_coverage is None or duration_coverage < MIN_DURATION_COVERAGE_PCT:
        reasons.append("INSUFFICIENT_DURATION_COVERAGE")
    if hr_coverage is None or hr_coverage < MIN_BLOCK_HR_COVERAGE_PCT:
        reasons.append("INSUFFICIENT_HR_COVERAGE")
    if lt2_count < running_count and running_count > 0:
        reasons.append("MISSING_HISTORICAL_LT2")
    if fit_count < running_count and running_count > 0:
        reasons.append("MISSING_FIT_TIMESERIES")
    if estimated_lt1:
        reasons.append("ESTIMATED_LT1")

    valid = (
        bool(block.get("valid"))
        and running_count >= 1
        and not missing_duration
        and activity_coverage is not None
        and activity_coverage >= MIN_ACTIVITY_COVERAGE_PCT
        and duration_coverage is not None
        and duration_coverage >= MIN_DURATION_COVERAGE_PCT
        and hr_coverage is not None
        and hr_coverage >= MIN_BLOCK_HR_COVERAGE_PCT
        and block.get("speed_change_pct") is not None
        and has_measurement
    )
    if valid:
        quality = QUALITY_GOOD if hr_coverage >= 95.0 else QUALITY_MODERATE
    elif running_count == 0 or measured_count == 0:
        quality = QUALITY_MISSING
    elif missing_duration:
        quality = QUALITY_UNCERTAIN
    else:
        quality = QUALITY_LOW

    exclusion_reasons = [
        reason for reason in dict.fromkeys(reasons) if reason != "ESTIMATED_LT1"
    ]
    return {
        "low_intensity_seconds": low_seconds if has_measurement else None,
        "moderate_intensity_seconds": moderate_seconds if has_measurement else None,
        "high_intensity_seconds": high_seconds if has_measurement else None,
        "valid_hr_seconds": included_valid if has_measurement else None,
        "low_intensity_pct": None if not has_measurement else 100.0 * low_seconds / included_valid,
        "moderate_intensity_pct": None if not has_measurement else 100.0 * moderate_seconds / included_valid,
        "high_intensity_pct": None if not has_measurement else 100.0 * high_seconds / included_valid,
        "measured_activity_count": measured_count,
        "activity_coverage_pct": activity_coverage,
        "duration_coverage_pct": duration_coverage,
        "hr_coverage_pct": hr_coverage,
        "quality": quality,
        "quality_reasons": list(dict.fromkeys(reasons)),
        "valid": valid,
        "exclusion_reasons": [] if valid else exclusion_reasons,
    }


def _confounding(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    if len(blocks) < 2:
        return {
            "status": "INSUFFICIENT_DATA",
            "spearman_rho": None,
            "quality_reasons": ["INSUFFICIENT_BLOCKS"],
            "high_load_confounding_risk": False,
            "heuristic_threshold": HIGH_LOAD_CONFOUNDING_ABS_RHO,
        }
    xs = [float(block["near_lt2_minutes_per_week"]) for block in blocks]
    ys = [float(block["average_weekly_tss"]) for block in blocks]
    rho = spearman_rho(xs, ys)
    risk = rho is not None and abs(rho) >= HIGH_LOAD_CONFOUNDING_ABS_RHO
    return {
        "status": "VALID" if rho is not None else "INSUFFICIENT_DATA",
        "spearman_rho": rho,
        "quality_reasons": [] if rho is not None else ["INSUFFICIENT_DATA"],
        "high_load_confounding_risk": risk,
        "heuristic_threshold": HIGH_LOAD_CONFOUNDING_ABS_RHO,
        "note": (
            "Diagnostisk heuristikk. Perioder med mer registrert tid nær terskelpuls kan også ha "
            "høyere samlet treningsbelastning. En svak korrelasjon med TSS dokumenterer ikke en "
            "uavhengig effekt. Det gjøres ingen statistisk korreksjon."
        ),
    }


def _empty_group(group_id: str, lower: float, upper: Optional[float]) -> dict[str, Any]:
    return {
        "group_id": group_id,
        "lower_bound_minutes": lower,
        "upper_bound_minutes": upper,
        "block_count": 0,
        "median_near_lt2_minutes_per_week": None,
        "median_weekly_tss": None,
        "median_speed_change_pct": None,
        "q1_speed_change_pct": None,
        "q3_speed_change_pct": None,
        "improved_block_count": 0,
        "improvement_rate_pct": None,
        "median_hr_coverage_pct": None,
        "block_ids": [],
        "data_quality": "NO_DATA",
    }


def analyze_threshold_time_dose_response(valid_blocks: list[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = {group_id: [] for group_id, _lower, _upper in GROUP_BOUNDS}
    seen: set[str] = set()
    for block in valid_blocks:
        if block.get("threshold_time_valid") is not True:
            continue
        minutes = _finite_number(block.get("near_lt2_minutes_per_week"))
        change = _finite_number(block.get("speed_change_pct"))
        tss = _finite_number(block.get("average_weekly_tss"))
        if minutes is None or minutes < 0 or change is None or tss is None or tss < 0:
            continue
        group_id = minutes_group(minutes)
        if group_id is None:
            continue
        identity = f"{block.get('start_date')}|{block.get('end_date')}"
        if identity in seen:
            continue
        seen.add(identity)
        grouped[group_id].append(block)

    groups = []
    for group_id, lower, upper in GROUP_BOUNDS:
        rows = grouped[group_id]
        if not rows:
            groups.append(_empty_group(group_id, lower, upper))
            continue
        changes = [float(row["speed_change_pct"]) for row in rows]
        improved = sum(1 for value in changes if value > 0)
        coverages = [
            float(row["hr_coverage_pct"])
            for row in rows
            if _finite_number(row.get("hr_coverage_pct")) is not None
        ]
        show_spread = len(rows) >= 2
        groups.append(
            {
                "group_id": group_id,
                "lower_bound_minutes": lower,
                "upper_bound_minutes": upper,
                "block_count": len(rows),
                "median_near_lt2_minutes_per_week": float(
                    median([float(row["near_lt2_minutes_per_week"]) for row in rows])
                ),
                "median_weekly_tss": float(median([float(row["average_weekly_tss"]) for row in rows])),
                "median_speed_change_pct": float(median(changes)),
                "q1_speed_change_pct": _percentile(changes, 0.25) if show_spread else None,
                "q3_speed_change_pct": _percentile(changes, 0.75) if show_spread else None,
                "improved_block_count": improved,
                "improvement_rate_pct": 100.0 * improved / len(rows),
                "median_hr_coverage_pct": None if not coverages else float(median(coverages)),
                "block_ids": [f"{row.get('start_date')}|{row.get('end_date')}" for row in rows],
                "data_quality": data_quality(len(rows)),
            }
        )
    nonempty = sum(1 for group in groups if group["block_count"] > 0)
    return {
        "status": "INSUFFICIENT_DATA" if not valid_blocks else "DESCRIPTIVE_ONLY",
        "groups": groups,
        "group_count_with_data": nonempty,
        "limitations": (
            "Gruppene er faste beskrivende intervaller for registrerte minutter per uke. "
            "De er ikke anbefalte treningsdoser og er ikke tilpasset observert fremgang."
        ),
    }


def threshold_time_response(
    db: Session,
    storage: DataStorage,
    as_of: date,
    months: int = DEFAULT_MONTHS,
    target_hr_bpm: float = DEFAULT_TARGET_HR_BPM,
) -> dict[str, Any]:
    started = time.perf_counter()
    # Én historikklesing dekker både TSS-belastningen og målingen nær LT2.
    history = threshold_history_rows(db)
    base = load_speed_response(db, as_of, months, target_hr_bpm, history=history)
    blocks_in = base["blocks"]
    activities: list[Activity] = []
    load_days: set[date] = set()
    if blocks_in:
        load_start = min(date.fromisoformat(block["load_start"]) for block in blocks_in)
        load_end = max(date.fromisoformat(block["load_end"]) for block in blocks_in)
        activities = load_period_running_activities(db, load_start, load_end)
        load_days = {
            day
            for block in blocks_in
            for day in _days(date.fromisoformat(block["load_start"]), date.fromisoformat(block["load_end"]))
        }
        activities = [activity for activity in activities if activity_local_date(activity) in load_days]
    series_map, fit_status, parquet_reads = load_fit_series_map(
        storage,
        [str(activity.activity_id) for activity in activities],
    )
    measurements: dict[str, dict[str, Any]] = {}
    for activity in activities:
        activity_id = str(activity.activity_id)
        if activity_id in measurements:
            continue
        measurements[activity_id] = measure_activity(
            activity,
            history,
            series_map.get(activity_id),
            fit_status.get(activity_id),
        )

    blocks = []
    for block in blocks_in:
        summary = summarize_load_period(block, activities, measurements)
        summary["intensity_distribution"] = summarize_intensity_distribution(summary, activities, measurements)
        blocks.append(summary)
    intensity_pattern_response = analyze_intensity_patterns(blocks)
    lt1_sensitivity = analyze_lt1_sensitivity(
        blocks,
        activities,
        measurements,
        summarize_intensity_distribution,
        lambda block, rows: [str(activity.activity_id) for activity in _block_activities(block, rows)],
    )
    valid_blocks = [block for block in blocks if block["threshold_time_valid"]]
    intensity_blocks = [
        block
        for block in blocks
        if block["intensity_distribution"]["valid"]
        and block["intensity_distribution"]["low_intensity_pct"] is not None
        and block.get("speed_change_pct") is not None
    ]
    intensity_exclusion_counts: dict[str, int] = {}
    for block in blocks:
        for reason in block["intensity_distribution"]["exclusion_reasons"]:
            intensity_exclusion_counts[reason] = intensity_exclusion_counts.get(reason, 0) + 1
    intensity_pairs = [
        {
            "low_intensity_pct": block["intensity_distribution"]["low_intensity_pct"],
            "speed_change_pct": block["speed_change_pct"],
        }
        for block in intensity_blocks
    ]
    intensity_correlation = _correlation(
        intensity_pairs,
        exposure_key="low_intensity_pct",
        min_levels=MIN_INTENSITY_LEVELS,
        insufficient_levels_reason="INSUFFICIENT_INTENSITY_LEVELS",
        minimum_levels_key="minimum_intensity_levels",
    )
    intensity_correlation["valid_block_count"] = len(intensity_blocks)
    intensity_correlation["excluded_block_count"] = len(blocks) - len(intensity_blocks)
    intensity_quality_reasons = list(intensity_correlation["quality_reasons"])
    if any("ESTIMATED_LT1" in block["intensity_distribution"]["quality_reasons"] for block in intensity_blocks):
        intensity_quality_reasons.append("ESTIMATED_LT1")
    intensity_response = {
        "status": intensity_correlation["status"],
        "valid_block_count": len(intensity_blocks),
        "excluded_block_count": len(blocks) - len(intensity_blocks),
        "exclusion_counts": dict(sorted(intensity_exclusion_counts.items())),
        "median_low_intensity_pct": (
            None
            if not intensity_blocks
            else float(median([block["intensity_distribution"]["low_intensity_pct"] for block in intensity_blocks]))
        ),
        "median_moderate_intensity_pct": (
            None
            if not intensity_blocks
            else float(median([block["intensity_distribution"]["moderate_intensity_pct"] for block in intensity_blocks]))
        ),
        "median_high_intensity_pct": (
            None
            if not intensity_blocks
            else float(median([block["intensity_distribution"]["high_intensity_pct"] for block in intensity_blocks]))
        ),
        "correlation": intensity_correlation,
        "quality_reasons": intensity_quality_reasons,
        "limitations": INTENSITY_LIMITATIONS,
        "method": INTENSITY_METHOD,
    }
    exclusion_counts: dict[str, int] = {}
    for block in blocks:
        for reason in block["threshold_time_exclusion_reasons"]:
            exclusion_counts[reason] = exclusion_counts.get(reason, 0) + 1

    correlation = _correlation(
        valid_blocks,
        exposure_key="near_lt2_minutes_per_week",
        min_levels=MIN_THRESHOLD_TIME_LEVELS,
        insufficient_levels_reason="INSUFFICIENT_THRESHOLD_TIME_LEVELS",
        minimum_levels_key="minimum_threshold_time_levels",
    )
    correlation["valid_block_count"] = len(valid_blocks)
    correlation["excluded_block_count"] = len(blocks) - len(valid_blocks)
    confounding = _confounding(valid_blocks)
    dose_response = analyze_threshold_time_dose_response(valid_blocks)
    quality_reasons = list(correlation["quality_reasons"])
    if confounding["high_load_confounding_risk"]:
        quality_reasons.append("HIGH_LOAD_CONFOUNDING_RISK")

    running_total = len({str(activity.activity_id) for activity in activities})
    fit_total = sum(1 for activity in activities if measurements[str(activity.activity_id)]["has_fit"])
    lt2_total = sum(1 for activity in activities if measurements[str(activity.activity_id)]["has_historical_lt2"])
    measurable_total = sum(1 for activity in activities if measurements[str(activity.activity_id)]["usable"])
    duration_values = [
        measurements[str(activity.activity_id)]["duration_seconds"]
        for activity in activities
        if measurements[str(activity.activity_id)]["duration_seconds"] is not None
    ]
    valid_hr_total = sum(
        float(measurements[str(activity.activity_id)]["valid_hr_seconds"] or 0)
        for activity in activities
        if _finite_number(measurements[str(activity.activity_id)].get("valid_hr_seconds"))
    )
    duration_total = sum(duration_values) if len(duration_values) == len(activities) and activities else None
    elapsed = time.perf_counter() - started
    coverage_diagnostics = build_coverage_diagnostics(
        measurements=measurements,
        blocks=blocks,
        history=history if activities else [],
        as_of=as_of,
        load_days=load_days,
    )
    return {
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
        "running_activity_count": running_total,
        "activities_with_fit_count": fit_total,
        "activities_with_historical_lt2_count": lt2_total,
        "measurable_activity_count": measurable_total,
        "fit_coverage_pct": None if running_total == 0 else 100.0 * fit_total / running_total,
        "historical_lt2_coverage_pct": None if running_total == 0 else 100.0 * lt2_total / running_total,
        "hr_coverage_pct": None if not duration_total else 100.0 * valid_hr_total / duration_total,
        "median_near_lt2_minutes_per_week": (
            None
            if not valid_blocks
            else float(median([block["near_lt2_minutes_per_week"] for block in valid_blocks]))
        ),
        "quality": "VALID" if correlation["status"] == "VALID" else "INSUFFICIENT_DATA",
        "quality_reasons": quality_reasons,
        "status": correlation["status"],
        "correlation": correlation,
        "load_confounding": confounding,
        "dose_response": dose_response,
        "coverage_diagnostics": coverage_diagnostics,
        "intensity_distribution_response": intensity_response,
        "intensity_pattern_response": intensity_pattern_response,
        "lt1_sensitivity": lt1_sensitivity,
        "blocks": blocks,
        "method": METHOD,
        "limitations": LIMITATIONS,
        "calculation_seconds": round(elapsed, 4),
        "fit_batch_reads": parquet_reads,
        "parameters": {
            "min_activity_coverage_pct": MIN_ACTIVITY_COVERAGE_PCT,
            "min_duration_coverage_pct": MIN_DURATION_COVERAGE_PCT,
            "min_block_hr_coverage_pct": MIN_BLOCK_HR_COVERAGE_PCT,
            "usable_activity_qualities": sorted(USABLE_ACTIVITY_QUALITIES),
            "min_blocks_for_correlation": MIN_BLOCKS_FOR_CORRELATION,
            "min_threshold_time_levels": MIN_THRESHOLD_TIME_LEVELS,
            "min_intensity_levels": MIN_INTENSITY_LEVELS,
            "high_load_confounding_abs_rho": HIGH_LOAD_CONFOUNDING_ABS_RHO,
            "fit_batch_size": FIT_BATCH_SIZE,
            "load_weeks": LOAD_WEEKS,
            "observed_speed_only": True,
        },
    }


def _days(start: date, end: date) -> list[date]:
    days = []
    cursor = start
    while cursor <= end:
        days.append(cursor)
        cursor += timedelta(days=1)
    return days
