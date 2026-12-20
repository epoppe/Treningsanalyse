"""Identifiser stabile løpssegmenter i normaliserte FIT-tidsserier.

Lag 3: leser bare lag 2-felter. Ingen Garmin JSON, database eller nettverk.
Alle terskler er foreløpige heuristikker.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from ..utils.activity_filters import RUNNING_TYPE_KEYS
from .comparable_session_service import pace_seconds_per_km, speed_kmh

ALGORITHM_VERSION = "steady-run-v3"

# Foreløpige heuristikker, ikke kalibrerte grenser.
WARMUP_SECONDS = 600.0
MIN_SEGMENT_SECONDS = 180.0
MAX_SEGMENT_SECONDS = 600.0
WINDOW_STEP_SECONDS = 30.0
MIN_MEAN_SPEED_MPS = 2.2
MAX_MEAN_SPEED_MPS = 6.0
MAX_SPEED_CV_PCT = 5.0
MAX_ABS_MEAN_GRADE_PCT = 1.5
MIN_SPEED_COVERAGE = 0.95
MIN_HEART_RATE_COVERAGE = 0.90
MAX_GAP_SECONDS = 5.0
STOP_SPEED_MPS = 1.0
STABILIZATION_SECONDS = 20.0
SPEED_SMOOTH_SECONDS = 7.0
ALTITUDE_SMOOTH_SECONDS = 11.0
GPS_SPIKE_DELTA_MPS = 2.0
GPS_SPIKE_SPEED_MPS = 6.5
MIN_GRADE_DISTANCE_M = 20.0
MIN_ALTITUDE_COVERAGE = 0.90
MAX_ABS_MEDIAN_LOCAL_GRADE_PCT = 2.5
MAX_GRADE_VARIABILITY_PCT = 2.0
MAX_ABS_LOCAL_GRADE_PCT = 3.5
MAX_STEEP_LOCAL_GRADE_SHARE = 0.10
HR_MIN_BPM = 40.0
HR_MAX_BPM = 230.0


def algorithm_parameters() -> Dict[str, float]:
    """Terskler og konfigurasjon som kan endre segmentresultatet."""
    return {
        "WARMUP_SECONDS": WARMUP_SECONDS,
        "MIN_SEGMENT_SECONDS": MIN_SEGMENT_SECONDS,
        "MAX_SEGMENT_SECONDS": MAX_SEGMENT_SECONDS,
        "WINDOW_STEP_SECONDS": WINDOW_STEP_SECONDS,
        "MIN_MEAN_SPEED_MPS": MIN_MEAN_SPEED_MPS,
        "MAX_MEAN_SPEED_MPS": MAX_MEAN_SPEED_MPS,
        "MAX_SPEED_CV_PCT": MAX_SPEED_CV_PCT,
        "MAX_ABS_MEAN_GRADE_PCT": MAX_ABS_MEAN_GRADE_PCT,
        "MIN_SPEED_COVERAGE": MIN_SPEED_COVERAGE,
        "MIN_HEART_RATE_COVERAGE": MIN_HEART_RATE_COVERAGE,
        "MAX_GAP_SECONDS": MAX_GAP_SECONDS,
        "STOP_SPEED_MPS": STOP_SPEED_MPS,
        "STABILIZATION_SECONDS": STABILIZATION_SECONDS,
        "SPEED_SMOOTH_SECONDS": SPEED_SMOOTH_SECONDS,
        "ALTITUDE_SMOOTH_SECONDS": ALTITUDE_SMOOTH_SECONDS,
        "GPS_SPIKE_DELTA_MPS": GPS_SPIKE_DELTA_MPS,
        "GPS_SPIKE_SPEED_MPS": GPS_SPIKE_SPEED_MPS,
        "MIN_GRADE_DISTANCE_M": MIN_GRADE_DISTANCE_M,
        "MIN_ALTITUDE_COVERAGE": MIN_ALTITUDE_COVERAGE,
        "MAX_ABS_MEDIAN_LOCAL_GRADE_PCT": MAX_ABS_MEDIAN_LOCAL_GRADE_PCT,
        "MAX_GRADE_VARIABILITY_PCT": MAX_GRADE_VARIABILITY_PCT,
        "MAX_ABS_LOCAL_GRADE_PCT": MAX_ABS_LOCAL_GRADE_PCT,
        "MAX_STEEP_LOCAL_GRADE_SHARE": MAX_STEEP_LOCAL_GRADE_SHARE,
        "HR_MIN_BPM": HR_MIN_BPM,
        "HR_MAX_BPM": HR_MAX_BPM,
    }

REJECTION_REASONS = (
    "WARMUP",
    "TOO_SHORT",
    "SPEED_UNSTABLE",
    "EXCESSIVE_GRADE",
    "VARIABLE_TERRAIN",
    "MISSING_HEART_RATE",
    "MISSING_SPEED",
    "INSUFFICIENT_ALTITUDE",
    "DATA_GAP",
    "STOP_DETECTED",
    "SPEED_OUT_OF_RANGE",
    "NOT_OUTDOOR_RUN",
)


@dataclass(frozen=True)
class SteadyRunningSegment:
    activity_id: str
    segment_index: int
    start_timestamp: str
    end_timestamp: str
    start_offset_seconds: float
    end_offset_seconds: float
    duration_seconds: float
    distance_m: Optional[float]
    mean_speed_mps: Optional[float]
    mean_speed_kmh: Optional[float]
    pace_seconds_per_km: Optional[float]
    speed_cv_pct: Optional[float]
    mean_heart_rate: Optional[float]
    median_heart_rate: Optional[float]
    heart_rate_mad: Optional[float]
    heart_rate_drift_bpm: Optional[float]
    mean_grade_pct: Optional[float]
    median_grade_pct: Optional[float]
    grade_variability: Optional[float]
    elevation_gain_m: Optional[float]
    elevation_loss_m: Optional[float]
    mean_cadence: Optional[float]
    mean_temperature: Optional[float]
    heart_rate_coverage_pct: Optional[float]
    speed_coverage_pct: Optional[float]
    quality_flags: Tuple[str, ...]
    algorithm_version: str

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["quality_flags"] = list(self.quality_flags)
        return payload


@dataclass
class _PreparedSeries:
    origin: pd.Timestamp
    elapsed: np.ndarray
    speed_raw: np.ndarray
    speed: np.ndarray
    speed_smooth: np.ndarray
    heart_rate: np.ndarray
    distance: np.ndarray
    altitude: np.ndarray
    altitude_smooth: np.ndarray
    cadence: np.ndarray
    temperature: np.ndarray
    dt: np.ndarray
    gap_after: np.ndarray
    stopped: np.ndarray
    stabilizing: np.ndarray
    gps_spike_count: int


@dataclass(frozen=True)
class _Partition:
    known_seconds: float
    suitable_seconds: float
    segment_count: int
    sum_squared_duration: float
    bounds: Tuple[Tuple[float, float], ...]
    choices: Tuple[Tuple[float, float, bool], ...]

    def rank(self) -> Tuple[Any, ...]:
        # Høyere er bedre. Ved likhet velges leksikografisk minste grenser.
        return (
            round(self.known_seconds, 6),
            round(self.suitable_seconds, 6),
            -self.segment_count,
            -round(self.sum_squared_duration, 6),
            tuple((-start, -end) for start, end in self.bounds),
        )


_EMPTY_PARTITION = _Partition(0.0, 0.0, 0, 0.0, tuple(), tuple())


def _finite_series(series: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(series, errors="coerce")
    return numeric.where(np.isfinite(numeric))


def _rolling_median(values: np.ndarray, times: np.ndarray, window_s: float) -> np.ndarray:
    if len(values) == 0:
        return values
    series = pd.Series(values)
    # Bruk et oddetalls punktvindu som tilsvarer ønsket tid ved typisk sampling.
    median_dt = np.median(np.diff(times)) if len(times) > 1 else 1.0
    if not np.isfinite(median_dt) or median_dt <= 0:
        median_dt = 1.0
    points = max(3, int(round(window_s / median_dt)))
    if points % 2 == 0:
        points += 1
    smoothed = series.rolling(points, center=True, min_periods=1).median().to_numpy(dtype=float)
    # Glatting skal ikke fylle hull som interpolasjonen lot stå åpne.
    smoothed[~np.isfinite(values)] = np.nan
    return smoothed


def _interpolate_short_gaps(values: np.ndarray, times: np.ndarray, max_gap_s: float) -> np.ndarray:
    result = values.astype(float).copy()
    n = len(result)
    index = 0
    while index < n:
        if np.isfinite(result[index]):
            index += 1
            continue
        start = index
        while index < n and not np.isfinite(result[index]):
            index += 1
        end = index
        left = start - 1
        right = end if end < n else None
        if left < 0 or right is None:
            continue
        gap = times[right] - times[left]
        if gap <= max_gap_s and np.isfinite(result[left]) and np.isfinite(result[right]):
            span = times[right] - times[left]
            if span <= 0:
                result[start:end] = result[left]
            else:
                for fill in range(start, end):
                    weight = (times[fill] - times[left]) / span
                    result[fill] = result[left] + weight * (result[right] - result[left])
    return result


def _prepare_frame(frame: pd.DataFrame) -> Optional[_PreparedSeries]:
    if frame is None or frame.empty or "timestamp" not in frame.columns:
        return None
    df = frame.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce", utc=True)
    df = df.dropna(subset=["timestamp"]).sort_values("timestamp")
    df = df.drop_duplicates(subset=["timestamp"], keep="last").reset_index(drop=True)
    if df.empty:
        return None
    for column in ("speed", "heart_rate", "distance", "altitude", "cadence", "temperature"):
        if column not in df.columns:
            df[column] = np.nan
        else:
            df[column] = _finite_series(df[column])
    heart_rate = df["heart_rate"]
    df.loc[(heart_rate < HR_MIN_BPM) | (heart_rate > HR_MAX_BPM), "heart_rate"] = np.nan
    df.loc[df["speed"] < 0, "speed"] = np.nan
    times = (df["timestamp"] - df["timestamp"].iloc[0]).dt.total_seconds().to_numpy(dtype=float)
    speed = df["speed"].to_numpy(dtype=float)
    spike_count = 0
    if len(speed) >= 3:
        local = pd.Series(speed).rolling(5, center=True, min_periods=1).median().to_numpy()
        spike = (
            np.isfinite(speed)
            & np.isfinite(local)
            & (speed >= GPS_SPIKE_SPEED_MPS)
            & ((speed - local) >= GPS_SPIKE_DELTA_MPS)
        )
        spike_count = int(np.count_nonzero(spike))
        speed = speed.copy()
        speed[spike] = np.nan
    speed_raw = df["speed"].to_numpy(dtype=float)
    speed = _interpolate_short_gaps(speed, times, MAX_GAP_SECONDS)
    altitude = _interpolate_short_gaps(df["altitude"].to_numpy(dtype=float), times, MAX_GAP_SECONDS)
    heart_rate_values = _interpolate_short_gaps(df["heart_rate"].to_numpy(dtype=float), times, MAX_GAP_SECONDS)
    speed_smooth = _rolling_median(speed, times, SPEED_SMOOTH_SECONDS)
    altitude_smooth = _rolling_median(altitude, times, ALTITUDE_SMOOTH_SECONDS)
    next_elapsed = np.append(times[1:], times[-1])
    dt = next_elapsed - times
    gap_after = dt > MAX_GAP_SECONDS
    # Manglende hastighet er datamangel, ikke stopp.
    stopped = np.isfinite(speed_smooth) & (speed_smooth < STOP_SPEED_MPS)
    stabilizing = np.zeros(len(times), dtype=bool)
    last_stop_end = None
    for index, is_stopped in enumerate(stopped):
        if is_stopped:
            last_stop_end = times[index]
        elif last_stop_end is not None and times[index] - last_stop_end < STABILIZATION_SECONDS:
            stabilizing[index] = True
    return _PreparedSeries(
        origin=pd.Timestamp(df["timestamp"].iloc[0]),
        elapsed=times,
        speed_raw=speed_raw,
        speed=speed,
        speed_smooth=speed_smooth,
        heart_rate=heart_rate_values,
        distance=df["distance"].to_numpy(dtype=float),
        altitude=altitude,
        altitude_smooth=altitude_smooth,
        cadence=df["cadence"].to_numpy(dtype=float),
        temperature=df["temperature"].to_numpy(dtype=float),
        dt=dt,
        gap_after=gap_after,
        stopped=stopped,
        stabilizing=stabilizing,
        gps_spike_count=spike_count,
    )


def _sample_weights(times: np.ndarray, start: float, end: float) -> np.ndarray:
    if len(times) == 0:
        return np.array([])
    next_times = np.append(times[1:], end)
    raw = np.maximum(0.0, np.minimum(next_times, end) - np.maximum(times, start))
    # Ikke la én måling dekke et datagap eller en pause.
    return np.where(raw > MAX_GAP_SECONDS, 0.0, raw)


def _weighted_mean(values: np.ndarray, weights: np.ndarray) -> Optional[float]:
    mask = np.isfinite(values) & (weights > 0)
    if not np.any(mask):
        return None
    total = float(np.sum(weights[mask]))
    if total <= 0:
        return None
    return float(np.sum(values[mask] * weights[mask]) / total)


def _weighted_coverage(values: np.ndarray, weights: np.ndarray, duration: float) -> float:
    if duration <= 0:
        return 0.0
    mask = np.isfinite(values) & (weights > 0)
    return float(np.sum(weights[mask]) / duration)


def _time_weighted_cv_pct(values: np.ndarray, weights: np.ndarray) -> Optional[float]:
    mean = _weighted_mean(values, weights)
    if mean is None or mean <= 0:
        return None
    mask = np.isfinite(values) & (weights > 0)
    variance = float(np.sum(weights[mask] * (values[mask] - mean) ** 2) / np.sum(weights[mask]))
    return 100.0 * float(np.sqrt(max(variance, 0.0))) / mean


def _mad(values: np.ndarray) -> Optional[float]:
    finite = values[np.isfinite(values)]
    if len(finite) == 0:
        return None
    median = float(np.median(finite))
    return float(np.median(np.abs(finite - median)))


def _local_grades(altitude: np.ndarray, speed: np.ndarray, weights: np.ndarray) -> List[float]:
    grades: List[float] = []
    distance = 0.0
    start_alt = None
    altitudes = altitude.tolist()
    speeds = speed.tolist()
    sample_weights = weights.tolist()
    for index, weight in enumerate(sample_weights):
        alt = altitudes[index]
        spd = speeds[index]
        if weight <= 0 or alt != alt or spd != spd:
            distance = 0.0
            start_alt = None
            continue
        if start_alt is None:
            start_alt = alt
            distance = 0.0
        distance += (spd if spd > 0 else 0.0) * weight
        if distance >= MIN_GRADE_DISTANCE_M and start_alt is not None:
            grades.append(100.0 * (alt - start_alt) / distance)
            start_alt = alt
            distance = 0.0
    return grades


def _median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    count = len(ordered)
    middle = count // 2
    if count % 2:
        return float(ordered[middle])
    return float((ordered[middle - 1] + ordered[middle]) / 2.0)


def _elevation_change(altitude: np.ndarray, weights: np.ndarray) -> Tuple[Optional[float], Optional[float]]:
    finite_idx = np.flatnonzero((weights > 0) & np.isfinite(altitude))
    if len(finite_idx) < 2:
        return None, None
    selected = altitude[finite_idx]
    deltas = np.diff(selected)
    gain = float(np.sum(deltas[deltas > 0])) if np.any(deltas > 0) else 0.0
    loss = float(np.sum(-deltas[deltas < 0])) if np.any(deltas < 0) else 0.0
    return gain, loss


def _interpolate_at(elapsed: np.ndarray, values: np.ndarray, moment: float) -> Optional[float]:
    if len(elapsed) == 0:
        return None
    index = int(np.searchsorted(elapsed, moment, side="left"))
    if index < len(elapsed) and abs(float(elapsed[index]) - moment) <= 1e-6:
        value = values[index]
        return float(value) if np.isfinite(value) else None
    if index == 0 or index >= len(elapsed):
        return None
    left = index - 1
    right = index
    if not (np.isfinite(values[left]) and np.isfinite(values[right])):
        return None
    gap = float(elapsed[right] - elapsed[left])
    if gap <= 0 or gap > MAX_GAP_SECONDS:
        return None
    weight = (moment - float(elapsed[left])) / gap
    return float(values[left] + weight * (values[right] - values[left]))


def _window_bounds(elapsed: np.ndarray, start: float, end: float) -> Tuple[int, int]:
    left = int(np.searchsorted(elapsed, start, side="left"))
    right = int(np.searchsorted(elapsed, end, side="left"))
    return left, right


def _timestamp_at(origin: pd.Timestamp, offset: float) -> str:
    return (origin + pd.to_timedelta(offset, unit="s")).isoformat()


def _assess_span(
    series: _PreparedSeries,
    start: float,
    end: float,
) -> Tuple[Optional[str], bool, bool]:
    """Valider ett vindu. Returnerer (årsak, brukbar, ukjent_høyde)."""
    duration = end - start
    if duration + 1e-9 < MIN_SEGMENT_SECONDS:
        return "TOO_SHORT", False, False
    if start < WARMUP_SECONDS:
        return "WARMUP", False, False
    left, right = _window_bounds(series.elapsed, start, end)
    if right <= left:
        return "DATA_GAP", False, False
    times = series.elapsed[left:right]
    weights = _sample_weights(times, start, end)
    gap_inside = series.gap_after[left:right] & (series.dt[left:right] > MAX_GAP_SECONDS)
    if np.any(gap_inside):
        return "DATA_GAP", False, False
    if times[-1] + MAX_GAP_SECONDS < end - 1e-9:
        return "DATA_GAP", False, False
    if bool(np.any(series.stopped[left:right]) or np.any(series.stabilizing[left:right])):
        return "STOP_DETECTED", False, False

    speed = series.speed_smooth[left:right]
    heart_rate = series.heart_rate[left:right]
    altitude = series.altitude_smooth[left:right]
    speed_coverage = _weighted_coverage(speed, weights, duration)
    hr_coverage = _weighted_coverage(heart_rate, weights, duration)
    if speed_coverage < MIN_SPEED_COVERAGE:
        return "MISSING_SPEED", False, False
    if hr_coverage < MIN_HEART_RATE_COVERAGE:
        return "MISSING_HEART_RATE", False, False

    mean_speed = _weighted_mean(speed, weights)
    speed_cv = _time_weighted_cv_pct(speed, weights)
    if mean_speed is None or speed_cv is None:
        return "MISSING_SPEED", False, False
    if mean_speed < MIN_MEAN_SPEED_MPS or mean_speed > MAX_MEAN_SPEED_MPS:
        return "SPEED_OUT_OF_RANGE", False, False
    if speed_cv > MAX_SPEED_CV_PCT:
        return "SPEED_UNSTABLE", False, False

    altitude_coverage = _weighted_coverage(altitude, weights, duration)
    if altitude_coverage < MIN_ALTITUDE_COVERAGE:
        return "INSUFFICIENT_ALTITUDE", True, True
    distance = float(np.nansum(np.where(np.isfinite(speed), speed, 0.0) * weights))
    finite_alt = altitude[np.isfinite(altitude)]
    if distance < MIN_GRADE_DISTANCE_M or len(finite_alt) < 2:
        return "INSUFFICIENT_ALTITUDE", True, True
    mean_grade = 100.0 * (float(finite_alt[-1]) - float(finite_alt[0])) / distance
    local = _local_grades(altitude, speed, weights)
    if not local:
        return "INSUFFICIENT_ALTITUDE", True, True
    median_grade = _median(local)
    grade_variability = _median([abs(value - median_grade) for value in local])
    if abs(mean_grade) > MAX_ABS_MEAN_GRADE_PCT or abs(median_grade) > MAX_ABS_MEDIAN_LOCAL_GRADE_PCT:
        return "EXCESSIVE_GRADE", False, False
    steep_share = sum(1 for value in local if abs(value) > MAX_ABS_LOCAL_GRADE_PCT) / len(local)
    if (
        grade_variability > MAX_GRADE_VARIABILITY_PCT
        or max(abs(value) for value in local) > MAX_ABS_LOCAL_GRADE_PCT
        or steep_share > MAX_STEEP_LOCAL_GRADE_SHARE
    ):
        return "VARIABLE_TERRAIN", False, False
    gain, loss = _elevation_change(altitude, weights)
    if gain is not None and loss is not None and distance > 0:
        # Motbakke og påfølgende nedoverbakke skal ikke se flate ut.
        if (gain + loss) / distance * 100.0 > 3.0 and abs(mean_grade) <= MAX_ABS_MEAN_GRADE_PCT:
            return "VARIABLE_TERRAIN", False, False
    return None, True, False


def _evaluate_prepared(
    series: _PreparedSeries,
    start: float,
    end: float,
) -> Tuple[Optional[Dict[str, Any]], Optional[str], bool]:
    reason, usable, grade_unknown = _assess_span(series, start, end)
    if not usable:
        return None, reason, False
    metrics = _describe_span(series, start, end, grade_unknown)
    if grade_unknown:
        return metrics, "INSUFFICIENT_ALTITUDE", True
    return metrics, None, True


def _describe_span(
    series: _PreparedSeries,
    start: float,
    end: float,
    grade_unknown: bool,
) -> Dict[str, Any]:
    duration = end - start
    left, right = _window_bounds(series.elapsed, start, end)
    times = series.elapsed[left:right]
    weights = _sample_weights(times, start, end)
    speed = series.speed_smooth[left:right]
    heart_rate = series.heart_rate[left:right]
    altitude = series.altitude_smooth[left:right]
    speed_coverage = _weighted_coverage(speed, weights, duration)
    hr_coverage = _weighted_coverage(heart_rate, weights, duration)
    mean_speed = _weighted_mean(speed, weights)
    speed_cv = _time_weighted_cv_pct(speed, weights)

    mean_grade = None
    median_grade = None
    grade_variability = None
    gain = None
    loss = None
    if not grade_unknown:
        distance = float(np.nansum(np.where(np.isfinite(speed), speed, 0.0) * weights))
        finite_alt = altitude[np.isfinite(altitude)]
        if distance >= MIN_GRADE_DISTANCE_M and len(finite_alt) >= 2:
            mean_grade = 100.0 * (float(finite_alt[-1]) - float(finite_alt[0])) / distance
            local = _local_grades(altitude, speed, weights)
            if local:
                median_grade = _median(local)
                grade_variability = _median([abs(value - median_grade) for value in local])
                gain, loss = _elevation_change(altitude, weights)

    distance_m = None
    start_distance = _interpolate_at(series.elapsed, series.distance, start)
    end_distance = _interpolate_at(series.elapsed, series.distance, end)
    if start_distance is not None and end_distance is not None and end_distance >= start_distance:
        distance_m = float(end_distance - start_distance)
    if distance_m is None and mean_speed is not None:
        distance_m = float(mean_speed * duration)

    hr_values = heart_rate[np.isfinite(heart_rate)]
    midpoint = start + duration / 2.0
    first_half = times < midpoint
    drift = None
    if hr_values.size:
        first_mean = _weighted_mean(heart_rate[first_half], weights[first_half])
        second_mean = _weighted_mean(heart_rate[~first_half], weights[~first_half])
        if first_mean is not None and second_mean is not None:
            drift = second_mean - first_mean

    return {
        "start": start,
        "end": end,
        "duration": duration,
        "distance_m": distance_m,
        "mean_speed_mps": mean_speed,
        "speed_cv_pct": speed_cv,
        "mean_heart_rate": _weighted_mean(heart_rate, weights),
        "median_heart_rate": None if hr_values.size == 0 else float(np.median(hr_values)),
        "heart_rate_mad": _mad(heart_rate),
        "heart_rate_drift_bpm": drift,
        "mean_grade_pct": mean_grade,
        "median_grade_pct": median_grade,
        "grade_variability": grade_variability,
        "elevation_gain_m": gain,
        "elevation_loss_m": loss,
        "mean_cadence": _weighted_mean(series.cadence[left:right], weights),
        "mean_temperature": _weighted_mean(series.temperature[left:right], weights),
        "heart_rate_coverage_pct": 100.0 * hr_coverage,
        "speed_coverage_pct": 100.0 * speed_coverage,
        "grade_unknown": grade_unknown,
        "start_timestamp": _timestamp_at(series.origin, start),
        "end_timestamp": _timestamp_at(series.origin, end),
    }


def _evaluate_span(df: pd.DataFrame, start: float, end: float) -> Tuple[Optional[Dict[str, Any]], Optional[str], bool]:
    """Felles validering av ett tidsvindu. Beholder kallflaten fra v1."""
    prepared = df if isinstance(df, _PreparedSeries) else _prepare_frame(df)
    if prepared is None:
        return None, "DATA_GAP", False
    return _evaluate_prepared(prepared, start, end)


def _availability(series: _PreparedSeries) -> Dict[str, float]:
    elapsed = series.elapsed
    activity_end = float(elapsed[-1])
    activity_duration = activity_end - float(elapsed[0])
    post_start = min(activity_end, WARMUP_SECONDS)
    post_warmup = max(0.0, activity_end - post_start)
    excluded = 0.0
    gap_count = 0
    for index in range(len(elapsed) - 1):
        interval_start = float(elapsed[index])
        interval_end = float(elapsed[index + 1])
        overlap_start = max(interval_start, post_start)
        overlap_end = min(interval_end, activity_end)
        overlap = max(0.0, overlap_end - overlap_start)
        if overlap <= 0:
            if series.gap_after[index] and interval_end > post_start:
                gap_count += 1
            continue
        if series.gap_after[index]:
            excluded += overlap
            gap_count += 1
        elif series.stopped[index] or series.stabilizing[index]:
            excluded += overlap
    analyzable = max(0.0, post_warmup - excluded)
    weights = _sample_weights(elapsed, float(elapsed[0]), activity_end if activity_duration > 0 else float(elapsed[0]) + 1.0)
    # Siste sample har dt 0; gi den ingen ekstra vekt utover observert slutt.
    duration_for_coverage = activity_duration if activity_duration > 0 else 1.0
    return {
        "activity_duration_seconds": activity_duration,
        "post_warmup_duration_seconds": post_warmup,
        "excluded_stop_gap_seconds": excluded,
        "analyzable_duration_seconds": analyzable,
        "data_gap_count": float(gap_count),
        "speed_coverage_pct": 100.0 * _weighted_coverage(series.speed_smooth, weights, duration_for_coverage),
        "heart_rate_coverage_pct": 100.0 * _weighted_coverage(series.heart_rate, weights, duration_for_coverage),
        "altitude_coverage_pct": 100.0 * _weighted_coverage(series.altitude_smooth, weights, duration_for_coverage),
    }


def _empty_diagnostics(reason: Optional[str] = None) -> Dict[str, Any]:
    rejections = {key: 0 for key in REJECTION_REASONS}
    if reason:
        rejections[reason] = 1
    return {
        "candidates_evaluated": 0,
        "approved_segments": 0,
        "grade_unknown_segments": 0,
        "approved_duration_seconds": 0.0,
        "approved_distance_m": 0.0,
        "suitable_share": 0.0,
        "rejections": rejections,
        "algorithm_version": ALGORITHM_VERSION,
        "activity_duration_seconds": 0.0,
        "post_warmup_duration_seconds": 0.0,
        "excluded_stop_gap_seconds": 0.0,
        "analyzable_duration_seconds": 0.0,
        "data_gap_count": 0,
        "gps_spike_count": 0,
        "speed_coverage_pct": None,
        "heart_rate_coverage_pct": None,
        "altitude_coverage_pct": None,
    }


def _segment_from_metrics(activity_id: str, index: int, metrics: Dict[str, Any], flags: Sequence[str]) -> SteadyRunningSegment:
    mean_speed = metrics["mean_speed_mps"]
    pace = None if mean_speed is None else pace_seconds_per_km(mean_speed)
    return SteadyRunningSegment(
        activity_id=str(activity_id),
        segment_index=index,
        start_timestamp=str(metrics["start_timestamp"]),
        end_timestamp=str(metrics["end_timestamp"]),
        start_offset_seconds=round(float(metrics["start"]), 3),
        end_offset_seconds=round(float(metrics["end"]), 3),
        duration_seconds=round(float(metrics["duration"]), 3),
        distance_m=None if metrics["distance_m"] is None else round(float(metrics["distance_m"]), 2),
        mean_speed_mps=None if mean_speed is None else round(float(mean_speed), 4),
        mean_speed_kmh=None if mean_speed is None else round(speed_kmh(mean_speed), 3),
        pace_seconds_per_km=None if pace is None else round(float(pace), 2),
        speed_cv_pct=None if metrics["speed_cv_pct"] is None else round(float(metrics["speed_cv_pct"]), 3),
        mean_heart_rate=None if metrics["mean_heart_rate"] is None else round(float(metrics["mean_heart_rate"]), 2),
        median_heart_rate=None if metrics["median_heart_rate"] is None else round(float(metrics["median_heart_rate"]), 2),
        heart_rate_mad=None if metrics["heart_rate_mad"] is None else round(float(metrics["heart_rate_mad"]), 2),
        heart_rate_drift_bpm=None if metrics["heart_rate_drift_bpm"] is None else round(float(metrics["heart_rate_drift_bpm"]), 2),
        mean_grade_pct=None if metrics["mean_grade_pct"] is None else round(float(metrics["mean_grade_pct"]), 3),
        median_grade_pct=None if metrics["median_grade_pct"] is None else round(float(metrics["median_grade_pct"]), 3),
        grade_variability=None if metrics["grade_variability"] is None else round(float(metrics["grade_variability"]), 3),
        elevation_gain_m=None if metrics["elevation_gain_m"] is None else round(float(metrics["elevation_gain_m"]), 2),
        elevation_loss_m=None if metrics["elevation_loss_m"] is None else round(float(metrics["elevation_loss_m"]), 2),
        mean_cadence=None if metrics["mean_cadence"] is None else round(float(metrics["mean_cadence"]), 2),
        mean_temperature=None if metrics["mean_temperature"] is None else round(float(metrics["mean_temperature"]), 2),
        heart_rate_coverage_pct=None if metrics["heart_rate_coverage_pct"] is None else round(float(metrics["heart_rate_coverage_pct"]), 2),
        speed_coverage_pct=None if metrics["speed_coverage_pct"] is None else round(float(metrics["speed_coverage_pct"]), 2),
        quality_flags=tuple(flags),
        algorithm_version=ALGORITHM_VERSION,
    )


def _better(candidate: _Partition, incumbent: _Partition) -> bool:
    return candidate.rank() > incumbent.rank()


def _prepend(start: float, end: float, grade_unknown: bool, suffix: _Partition) -> _Partition:
    duration = end - start
    known = 0.0 if grade_unknown else duration
    return _Partition(
        known_seconds=known + suffix.known_seconds,
        suitable_seconds=duration + suffix.suitable_seconds,
        segment_count=1 + suffix.segment_count,
        sum_squared_duration=duration * duration + suffix.sum_squared_duration,
        bounds=((start, end),) + suffix.bounds,
        choices=((start, end, grade_unknown),) + suffix.choices,
    )


def _select_partition(series: _PreparedSeries, diagnostics: Dict[str, Any]) -> _Partition:
    activity_end = float(series.elapsed[-1])
    starts: List[float] = []
    cursor = WARMUP_SECONDS
    while cursor + MIN_SEGMENT_SECONDS <= activity_end + 1e-9:
        starts.append(cursor)
        cursor += WINDOW_STEP_SECONDS
    if not starts:
        return _EMPTY_PARTITION

    best: List[_Partition] = [_EMPTY_PARTITION] * (len(starts) + 1)
    cache: Dict[Tuple[float, float], Tuple[Optional[str], bool, bool]] = {}

    def evaluate(start: float, end: float) -> Tuple[Optional[str], bool, bool]:
        key = (round(start, 6), round(end, 6))
        cached = cache.get(key)
        if cached is None:
            cached = _assess_span(series, start, end)
            cache[key] = cached
            diagnostics["candidates_evaluated"] += 1
            reason, usable, _grade_unknown = cached
            if not usable and reason:
                diagnostics["rejections"][reason] = diagnostics["rejections"].get(reason, 0) + 1
        return cached

    for index in range(len(starts) - 1, -1, -1):
        choice = best[index + 1]
        start = starts[index]
        duration = MIN_SEGMENT_SECONDS
        while duration <= MAX_SEGMENT_SECONDS + 1e-9:
            end = start + duration
            if end > activity_end + 1e-9:
                break
            _reason, usable, grade_unknown = evaluate(start, end)
            if usable:
                next_index = bisect_left(starts, end - 1e-9)
                combined = _prepend(start, end, grade_unknown, best[next_index])
                if _better(combined, choice):
                    choice = combined
            duration += WINDOW_STEP_SECONDS
        best[index] = choice
    return best[0]


def identify_steady_running_segments(
    activity_id: Any,
    frame: pd.DataFrame,
    *,
    activity_type_key: str = "running",
) -> Dict[str, Any]:
    """Finn stabile løpssegmenter i én normalisert tidsserie."""
    type_key = (activity_type_key or "").lower()
    if type_key not in RUNNING_TYPE_KEYS:
        return {
            "segments": [],
            "grade_unknown_segments": [],
            "diagnostics": _empty_diagnostics("NOT_OUTDOOR_RUN"),
        }

    prepared = _prepare_frame(frame)
    diagnostics = _empty_diagnostics()
    if prepared is None or len(prepared.elapsed) == 0:
        return {"segments": [], "grade_unknown_segments": [], "diagnostics": diagnostics}

    availability = _availability(prepared)
    diagnostics.update(
        {
            "activity_duration_seconds": round(availability["activity_duration_seconds"], 3),
            "post_warmup_duration_seconds": round(availability["post_warmup_duration_seconds"], 3),
            "excluded_stop_gap_seconds": round(availability["excluded_stop_gap_seconds"], 3),
            "analyzable_duration_seconds": round(availability["analyzable_duration_seconds"], 3),
            "data_gap_count": int(availability["data_gap_count"]),
            "gps_spike_count": prepared.gps_spike_count,
            "speed_coverage_pct": round(availability["speed_coverage_pct"], 2),
            "heart_rate_coverage_pct": round(availability["heart_rate_coverage_pct"], 2),
            "altitude_coverage_pct": round(availability["altitude_coverage_pct"], 2),
        }
    )

    activity_duration = float(availability["activity_duration_seconds"])
    if activity_duration < MIN_SEGMENT_SECONDS:
        diagnostics["rejections"]["TOO_SHORT"] = 1
        return {"segments": [], "grade_unknown_segments": [], "diagnostics": diagnostics}

    activity_end = float(prepared.elapsed[-1])
    if WARMUP_SECONDS >= activity_end:
        diagnostics["rejections"]["WARMUP"] = 1
        diagnostics["rejections"]["TOO_SHORT"] = 1
        return {"segments": [], "grade_unknown_segments": [], "diagnostics": diagnostics}

    partition = _select_partition(prepared, diagnostics)
    approved: List[SteadyRunningSegment] = []
    unknown: List[SteadyRunningSegment] = []
    for start, end, grade_unknown in partition.choices:
        metrics = _describe_span(prepared, start, end, grade_unknown)
        flags = ["grade_unknown", "reduced_comparison_suitability"] if grade_unknown else []
        segment = _segment_from_metrics(activity_id, len(approved) + len(unknown), metrics, flags)
        if grade_unknown:
            unknown.append(segment)
            diagnostics["grade_unknown_segments"] += 1
            diagnostics["rejections"]["INSUFFICIENT_ALTITUDE"] += 1
        else:
            approved.append(segment)

    approved_duration = float(sum(segment.duration_seconds for segment in approved))
    approved_distance = float(sum(segment.distance_m or 0.0 for segment in approved))
    diagnostics["approved_segments"] = len(approved)
    diagnostics["approved_duration_seconds"] = round(approved_duration, 3)
    diagnostics["approved_distance_m"] = round(approved_distance, 2)
    diagnostics["suitable_share"] = 0.0 if activity_duration <= 0 else round(approved_duration / activity_duration, 4)
    return {
        "segments": [segment.to_dict() for segment in approved],
        "grade_unknown_segments": [segment.to_dict() for segment in unknown],
        "diagnostics": diagnostics,
    }
