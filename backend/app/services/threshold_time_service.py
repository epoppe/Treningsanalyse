"""Registrert tid nær historisk LT2 for én løpeaktivitet.

Målingen bruker normaliserte pulsmålinger og siste dokumenterte LT2 på eller
før aktivitetsdatoen. Grensene 92–100 prosent av LT2 er gjenbrukt fra
intervallintensiteten, men brukes her på individuelle målinger. Det er en ny
operativ heuristikk, ikke fysiologisk dokumentert tid ved laktatterskel.

Funksjonen calculate_threshold_time er ren: ingen database, fil eller Garmin.
"""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any, Optional

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session, joinedload

from ..database.models.activity import Activity
from ..database.models.lactate_threshold_history import LactateThresholdHistory
from ..storage import DataStorage
from ..utils.activity_filters import is_running_activity
from .activity_time import activity_local_date, local_date_from_utc
from .classified_session_basis import threshold_history_rows, thresholds_on_local_day
from .interval_intensity import THRESHOLD_LIKE_MAX_LT2_PCT, THRESHOLD_LIKE_MIN_LT2_PCT
from .steady_running_segment_service import HR_MAX_BPM, HR_MIN_BPM, MAX_GAP_SECONDS

THRESHOLD_TIME_VERSION = "near-lt2-time-v1"
THRESHOLD_TIME_METHOD = "forward_hold_until_next_sample"

HR_COVERAGE_GOOD_PCT = 95.0
HR_COVERAGE_MODERATE_PCT = 80.0
DURATION_MISMATCH_TOLERANCE_PCT = 5.0
SIGNIFICANT_GAP_SHARE_PCT = 5.0
SECONDS_TOLERANCE = 1e-6

QUALITY_GOOD = "GOOD"
QUALITY_MODERATE = "MODERATE"
QUALITY_LOW = "LOW"
QUALITY_MISSING = "MISSING"
QUALITY_UNCERTAIN = "UNCERTAIN"

STATUS_OK = "OK"
STATUS_INSUFFICIENT = "INSUFFICIENT_DATA"

COVERAGE_ACTIVITY_DURATION = "ACTIVITY_DURATION"
COVERAGE_TIMESERIES_SPAN = "TIMESERIES_SPAN"
COVERAGE_UNKNOWN = "UNKNOWN"

LIMITATIONS = (
    "Registrert tid med puls mellom 92 og 100 prosent av historisk LT2 er en operativ "
    "heuristikk. Dette er ikke fysiologisk dokumentert tid ved laktatterskel. "
    "Puls reagerer med forsinkelse og kan forbli høy i restitusjon. "
    "Målingen gjelder hele løpeaktiviteten, uavhengig av økttype og arbeidsdrag. "
    "Tid under 92 prosent av LT2 er ikke det samme som rolig løping, og tid over LT2 "
    "er ikke det samme som VO2-trening. Tidsavbrudd klassifiseres verken som pause "
    "eller som aktiv trening. Eldre terskelobservasjoner kan gjøre pulsgrensene mindre presise."
)

METHOD_TEXT = (
    "Gyldig puls ved tidspunkt t representerer intervallet frem til neste måling "
    "når avstanden er høyst 5 sekunder. Siste måling gir ingen ekstra varighet. "
    "Lengre avbrudd tilordnes ikke en intensitetskategori."
)


class ThresholdTimeError(Exception):
    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


def _finite(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _positive_duration(value: Any) -> Optional[float]:
    number = _finite(value)
    if number is None or number <= 0:
        return None
    return number


def near_lt2_bounds(lt2_hr_bpm: float) -> tuple[float, float]:
    lower = lt2_hr_bpm * THRESHOLD_LIKE_MIN_LT2_PCT / 100.0
    upper = lt2_hr_bpm * THRESHOLD_LIKE_MAX_LT2_PCT / 100.0
    return lower, upper


def display_hr_bounds(lower_hr_bpm: float, upper_hr_bpm: float) -> tuple[int, int]:
    """Heltallsgrenser som samsvarer med regelen når pulsmålingene er heltall."""
    display_lower = math.ceil(lower_hr_bpm - 1e-9)
    display_upper = math.floor(upper_hr_bpm + 1e-9)
    return int(display_lower), int(display_upper)


def _empty_result(
    *,
    status: str,
    flags: list[str],
    lt2_hr_bpm: Optional[float] = None,
    activity_duration_seconds: Optional[float] = None,
    elapsed_time_seconds: Optional[float] = None,
) -> dict[str, Any]:
    lower = upper = None
    display_lower = display_upper = None
    if lt2_hr_bpm is not None:
        lower, upper = near_lt2_bounds(lt2_hr_bpm)
        display_lower, display_upper = display_hr_bounds(lower, upper)
    return {
        "status": status,
        "algorithm_version": THRESHOLD_TIME_VERSION,
        "method": THRESHOLD_TIME_METHOD,
        "method_text": METHOD_TEXT,
        "limitations": LIMITATIONS,
        "lt2_hr_bpm": lt2_hr_bpm,
        "near_lt2_lower_hr_bpm": None if lower is None else round(lower, 4),
        "near_lt2_upper_hr_bpm": None if upper is None else round(upper, 4),
        "display_lower_hr_bpm": display_lower,
        "display_upper_hr_bpm": display_upper,
        "near_lt2_min_pct": THRESHOLD_LIKE_MIN_LT2_PCT,
        "near_lt2_max_pct": THRESHOLD_LIKE_MAX_LT2_PCT,
        "below_near_lt2_seconds": None,
        "near_lt2_time_seconds": None,
        "above_lt2_time_seconds": None,
        "unknown_hr_seconds": None,
        "valid_hr_seconds": None,
        "near_lt2_share_pct": None,
        "above_lt2_share_pct": None,
        "activity_duration_seconds": activity_duration_seconds,
        "elapsed_time_seconds": elapsed_time_seconds,
        "data_gap_seconds": None,
        "hr_coverage_pct": None,
        "coverage_basis": COVERAGE_UNKNOWN,
        "quality": QUALITY_MISSING,
        "quality_flags": list(dict.fromkeys(flags)),
        "max_gap_seconds": MAX_GAP_SECONDS,
        "hr_min_bpm": HR_MIN_BPM,
        "hr_max_bpm": HR_MAX_BPM,
        "hr_coverage_good_pct": HR_COVERAGE_GOOD_PCT,
        "hr_coverage_moderate_pct": HR_COVERAGE_MODERATE_PCT,
    }


def _as_frame(series: Any) -> Optional[pd.DataFrame]:
    if series is None:
        return None
    if isinstance(series, pd.DataFrame):
        if series.empty:
            return None
        return series.copy()
    if isinstance(series, list):
        if not series:
            return None
        return pd.DataFrame(series)
    return None


def _valid_hr_mask(values: np.ndarray) -> np.ndarray:
    finite = np.isfinite(values)
    return finite & (values >= HR_MIN_BPM) & (values <= HR_MAX_BPM)


def prepare_hr_timeline(series: Any) -> dict[str, Any]:
    """Valider, sorter og tidsvekt en normalisert pulsserie.

    Returnerer samme intervaller som terskeltidsanalysen. Leser ikke FIT på nytt.
    """
    flags: list[str] = []
    frame = _as_frame(series)
    if frame is None or "timestamp" not in frame.columns:
        return {"ok": False, "flags": ["MISSING_HR_TIMESERIES"], "elapsed": None}

    timestamps = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True)
    if int(timestamps.isna().sum()):
        flags.append("MISSING_TIMESTAMPS")
    valid_time = timestamps.notna()
    if not bool(valid_time.any()):
        flags.append("MISSING_HR_TIMESERIES")
        return {"ok": False, "flags": flags, "elapsed": None}

    frame = frame.loc[valid_time].copy()
    timestamps = timestamps.loc[valid_time]
    original_order = timestamps.tolist()
    order = np.argsort(timestamps.to_numpy(), kind="mergesort")
    frame = frame.iloc[order].reset_index(drop=True)
    timestamps = timestamps.iloc[order].reset_index(drop=True)
    if original_order != timestamps.tolist():
        flags.append("UNORDERED_TIMESERIES")

    duplicated = timestamps.duplicated(keep="last")
    if bool(duplicated.any()):
        flags.append("DUPLICATE_TIMESTAMPS")
        frame = frame.loc[~duplicated].reset_index(drop=True)
        timestamps = timestamps.loc[~duplicated].reset_index(drop=True)

    if "heart_rate" not in frame.columns:
        heart_rate = np.full(len(frame), np.nan)
        flags.append("MISSING_HR_TIMESERIES")
    else:
        heart_rate = pd.to_numeric(frame["heart_rate"], errors="coerce").to_numpy(dtype=float)

    if bool(np.any(~_valid_hr_mask(heart_rate))):
        flags.append("INVALID_HR_VALUES")

    times = (timestamps - timestamps.iloc[0]).dt.total_seconds().to_numpy(dtype=float)
    elapsed = float(times[-1] - times[0]) if len(times) else 0.0
    if len(times) < 2:
        flags.append("MISSING_HR_TIMESERIES")
        return {"ok": False, "flags": flags, "elapsed": elapsed if len(times) else None}

    dt = np.diff(times, append=times[-1])
    dt[-1] = 0.0
    gap = dt > MAX_GAP_SECONDS
    connected = (dt > 0) & ~gap
    valid = _valid_hr_mask(heart_rate)
    return {
        "ok": True,
        "flags": flags,
        "elapsed": elapsed,
        "dt": dt,
        "heart_rate": heart_rate,
        "gap": gap,
        "connected": connected,
        "valid": valid,
        "usable": connected & valid,
        "unknown": connected & ~valid,
    }


def calculate_threshold_time(
    series: Any,
    lt2_hr_bpm: Any,
    activity_duration_seconds: Any = None,
    *,
    elapsed_duration_seconds: Any = None,
    timeline: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Beregn registrert tid i pulsintervall nær LT2 fra en normalisert tidsserie."""
    duration = _positive_duration(activity_duration_seconds)
    elapsed_duration = _positive_duration(elapsed_duration_seconds)
    flags: list[str] = []

    lt2 = _finite(lt2_hr_bpm)
    if lt2_hr_bpm is None:
        flags.append("MISSING_HISTORICAL_LT2")
        return _empty_result(status=STATUS_INSUFFICIENT, flags=flags, activity_duration_seconds=duration)
    if lt2 is None or lt2 <= 0:
        flags.append("INVALID_LT2")
        return _empty_result(status=STATUS_INSUFFICIENT, flags=flags, activity_duration_seconds=duration)

    prepared = timeline if timeline is not None else prepare_hr_timeline(series)
    flags.extend(prepared["flags"])
    if not prepared["ok"]:
        return _empty_result(
            status=STATUS_INSUFFICIENT,
            flags=flags,
            lt2_hr_bpm=lt2,
            activity_duration_seconds=duration,
            elapsed_time_seconds=prepared.get("elapsed"),
        )

    dt = prepared["dt"]
    heart_rate = prepared["heart_rate"]
    gap = prepared["gap"]
    usable = prepared["usable"]
    unknown = prepared["unknown"]
    elapsed = prepared["elapsed"]

    lower, upper = near_lt2_bounds(lt2)
    below = usable & (heart_rate < lower)
    near = usable & (heart_rate >= lower) & (heart_rate <= upper)
    above = usable & (heart_rate > upper)

    below_seconds = float(np.sum(dt[below]))
    near_seconds = float(np.sum(dt[near]))
    above_seconds = float(np.sum(dt[above]))
    unknown_seconds = float(np.sum(dt[unknown]))
    gap_seconds = float(np.sum(dt[gap]))
    valid_seconds = below_seconds + near_seconds + above_seconds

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

    inconsistent = coverage_basis != COVERAGE_ACTIVITY_DURATION or "DURATION_MISMATCH" in flags
    if valid_seconds <= SECONDS_TOLERANCE:
        quality = QUALITY_MISSING
        status = STATUS_INSUFFICIENT
        below_out = near_out = above_out = None
        valid_out = None
        near_share = above_share = None
    else:
        status = STATUS_OK
        below_out = round(below_seconds, 6)
        near_out = round(near_seconds, 6)
        above_out = round(above_seconds, 6)
        valid_out = round(valid_seconds, 6)
        near_share = round(near_seconds / valid_seconds * 100.0, 4)
        above_share = round(above_seconds / valid_seconds * 100.0, 4)
        if inconsistent or coverage is None:
            quality = QUALITY_UNCERTAIN
        elif coverage >= HR_COVERAGE_GOOD_PCT:
            quality = QUALITY_GOOD
        elif coverage >= HR_COVERAGE_MODERATE_PCT:
            quality = QUALITY_MODERATE
        else:
            quality = QUALITY_LOW

    display_lower, display_upper = display_hr_bounds(lower, upper)
    return {
        "status": status,
        "algorithm_version": THRESHOLD_TIME_VERSION,
        "method": THRESHOLD_TIME_METHOD,
        "method_text": METHOD_TEXT,
        "limitations": LIMITATIONS,
        "lt2_hr_bpm": lt2,
        "near_lt2_lower_hr_bpm": round(lower, 4),
        "near_lt2_upper_hr_bpm": round(upper, 4),
        "display_lower_hr_bpm": display_lower,
        "display_upper_hr_bpm": display_upper,
        "near_lt2_min_pct": THRESHOLD_LIKE_MIN_LT2_PCT,
        "near_lt2_max_pct": THRESHOLD_LIKE_MAX_LT2_PCT,
        "below_near_lt2_seconds": below_out,
        "near_lt2_time_seconds": near_out,
        "above_lt2_time_seconds": above_out,
        "unknown_hr_seconds": round(unknown_seconds, 6),
        "valid_hr_seconds": valid_out,
        "near_lt2_share_pct": near_share,
        "above_lt2_share_pct": above_share,
        "activity_duration_seconds": duration,
        "elapsed_time_seconds": round(elapsed, 6),
        "data_gap_seconds": round(gap_seconds, 6),
        "hr_coverage_pct": None if coverage is None else round(coverage, 4),
        "coverage_basis": coverage_basis,
        "quality": quality,
        "quality_flags": list(dict.fromkeys(flags)),
        "max_gap_seconds": MAX_GAP_SECONDS,
        "hr_min_bpm": HR_MIN_BPM,
        "hr_max_bpm": HR_MAX_BPM,
        "hr_coverage_good_pct": HR_COVERAGE_GOOD_PCT,
        "hr_coverage_moderate_pct": HR_COVERAGE_MODERATE_PCT,
    }


def historical_lt2_observation(
    rows: list[LactateThresholdHistory],
    local_day: date,
) -> Optional[LactateThresholdHistory]:
    """Siste terskelrad med lokal observasjonsdato på eller før aktivitetsdatoen."""
    chosen = None
    for row in rows:
        if row.observed_at is None or row.lactate_threshold_heart_rate is None:
            continue
        observed = row.observed_at
        if not isinstance(observed, datetime):
            continue
        if local_date_from_utc(observed) <= local_day:
            chosen = row
    return chosen


def build_activity_threshold_time(
    db: Session,
    storage: DataStorage,
    activity_id: str,
) -> dict[str, Any]:
    """Les én aktivitet og dens lagrede tidsserie. Ingen Garmin-kall."""
    activity = (
        db.query(Activity)
        .options(joinedload(Activity.activity_type))
        .filter(Activity.activity_id == str(activity_id))
        .first()
    )
    if activity is None:
        raise ThresholdTimeError("activity not found", 404)
    if not is_running_activity(activity, include_treadmill=False):
        raise ThresholdTimeError("activity is not a run", 422)

    local_day = activity_local_date(activity)
    history = threshold_history_rows(db)
    lt1, lt2 = thresholds_on_local_day(history, local_day)
    observation = historical_lt2_observation(history, local_day)

    series = None
    try:
        numeric_id = int(str(activity.activity_id))
    except (TypeError, ValueError):
        numeric_id = None
    if numeric_id is not None:
        series = storage.get_activity_details(numeric_id)

    payload = calculate_threshold_time(
        series,
        lt2,
        activity.duration,
        elapsed_duration_seconds=activity.elapsed_duration,
    )
    payload["activity_id"] = str(activity.activity_id)
    payload["activity_local_date"] = local_day.isoformat()
    payload["lt2_observed_date"] = None
    payload["lt2_age_days"] = None
    payload["threshold_source"] = None
    if observation is not None and lt2 is not None:
        observed_day = local_date_from_utc(observation.observed_at)
        payload["lt2_observed_date"] = observed_day.isoformat()
        payload["lt2_age_days"] = (local_day - observed_day).days
        payload["threshold_source"] = observation.source
        payload["lt2_hr_bpm"] = lt2
        lower, upper = near_lt2_bounds(float(lt2))
        payload["near_lt2_lower_hr_bpm"] = round(lower, 4)
        payload["near_lt2_upper_hr_bpm"] = round(upper, 4)
        display_lower, display_upper = display_hr_bounds(lower, upper)
        payload["display_lower_hr_bpm"] = display_lower
        payload["display_upper_hr_bpm"] = display_upper
    elif lt2 is None:
        payload["quality_flags"] = list(
            dict.fromkeys([*(payload.get("quality_flags") or []), "MISSING_HISTORICAL_LT2"])
        )
        if "INVALID_LT2" not in payload["quality_flags"]:
            payload["status"] = STATUS_INSUFFICIENT
            payload["quality"] = QUALITY_MISSING
            payload["near_lt2_time_seconds"] = None
            payload["below_near_lt2_seconds"] = None
            payload["above_lt2_time_seconds"] = None
            payload["valid_hr_seconds"] = None
    from .three_zone_intensity_service import calculate_three_zone_distribution, threshold_information

    info = threshold_information(
        lt1_hr_bpm=lt1,
        lt2_hr_bpm=lt2,
        lt2_source=payload.get("threshold_source"),
        lt2_observed_date=payload.get("lt2_observed_date"),
        lt2_age_days=payload.get("lt2_age_days"),
        lt2_is_fallback=bool(observation.is_fallback) if observation is not None else False,
    )
    payload["intensity_distribution"] = calculate_three_zone_distribution(
        series,
        lt1,
        lt2,
        activity.duration,
        elapsed_duration_seconds=activity.elapsed_duration,
        threshold_info=info,
    )
    return payload
