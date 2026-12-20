"""Identifiser stabile løpssegmenter i normaliserte FIT-tidsserier.

Lag 3: leser bare lag 2-felter. Ingen Garmin JSON, database eller nettverk.
Alle terskler er foreløpige heuristikker.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from ..utils.activity_filters import RUNNING_TYPE_KEYS
from .comparable_session_service import pace_seconds_per_km, speed_kmh

ALGORITHM_VERSION = "steady-run-v1"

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
    smoothed = series.rolling(points, center=True, min_periods=1).median()
    return smoothed.to_numpy(dtype=float)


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


def _prepare_frame(frame: pd.DataFrame) -> Optional[pd.DataFrame]:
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
    if len(speed) >= 3:
        local = pd.Series(speed).rolling(5, center=True, min_periods=1).median().to_numpy()
        spike = np.isfinite(speed) & np.isfinite(local) & (speed >= GPS_SPIKE_SPEED_MPS) & ((speed - local) >= GPS_SPIKE_DELTA_MPS)
        speed = speed.copy()
        speed[spike] = np.nan
    speed = _interpolate_short_gaps(speed, times, MAX_GAP_SECONDS)
    altitude = _interpolate_short_gaps(df["altitude"].to_numpy(dtype=float), times, MAX_GAP_SECONDS)
    heart_rate_values = _interpolate_short_gaps(df["heart_rate"].to_numpy(dtype=float), times, MAX_GAP_SECONDS)
    df["elapsed_s"] = times
    df["speed_raw"] = df["speed"]
    df["speed"] = speed
    df["altitude"] = altitude
    df["heart_rate"] = heart_rate_values
    df["speed_smooth"] = _rolling_median(speed, times, SPEED_SMOOTH_SECONDS)
    df["altitude_smooth"] = _rolling_median(altitude, times, ALTITUDE_SMOOTH_SECONDS)
    next_elapsed = np.append(times[1:], times[-1])
    dt = next_elapsed - times
    df["dt_s"] = dt
    df["gap_after"] = dt > MAX_GAP_SECONDS
    stopped = ~np.isfinite(df["speed_smooth"].to_numpy()) | (df["speed_smooth"].to_numpy() < STOP_SPEED_MPS)
    df["stopped"] = stopped
    stabilizing = np.zeros(len(df), dtype=bool)
    last_stop_end = None
    for index, is_stopped in enumerate(stopped):
        if is_stopped:
            last_stop_end = times[index]
        elif last_stop_end is not None and times[index] - last_stop_end < STABILIZATION_SECONDS:
            stabilizing[index] = True
    df["stabilizing"] = stabilizing
    return df


def _sample_weights(times: np.ndarray, start: float, end: float) -> np.ndarray:
    if len(times) == 0:
        return np.array([])
    next_times = np.append(times[1:], end)
    raw = np.maximum(0.0, np.minimum(next_times, end) - np.maximum(times, start))
    # Ikke la én måling dekke et datagap eller en pause.
    capped = np.where(raw > MAX_GAP_SECONDS, 0.0, raw)
    return capped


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
    return 100.0 * math_sqrt(variance) / mean


def math_sqrt(value: float) -> float:
    return float(np.sqrt(max(value, 0.0)))


def _mad(values: np.ndarray) -> Optional[float]:
    finite = values[np.isfinite(values)]
    if len(finite) == 0:
        return None
    median = float(np.median(finite))
    return float(np.median(np.abs(finite - median)))


def _local_grades(times: np.ndarray, altitude: np.ndarray, speed: np.ndarray, weights: np.ndarray) -> np.ndarray:
    grades: List[float] = []
    distance = 0.0
    start_alt = None
    start_index = None
    for index in range(len(times)):
        if weights[index] <= 0 or not np.isfinite(altitude[index]) or not np.isfinite(speed[index]):
            distance = 0.0
            start_alt = None
            start_index = None
            continue
        if start_index is None:
            start_index = index
            start_alt = altitude[index]
            distance = 0.0
        distance += max(speed[index], 0.0) * weights[index]
        if distance >= MIN_GRADE_DISTANCE_M and start_alt is not None:
            grades.append(100.0 * (altitude[index] - start_alt) / distance)
            start_index = index
            start_alt = altitude[index]
            distance = 0.0
    return np.asarray(grades, dtype=float)


def _elevation_change(altitude: np.ndarray, weights: np.ndarray) -> Tuple[Optional[float], Optional[float]]:
    finite_idx = [index for index, value in enumerate(altitude) if weights[index] > 0 and np.isfinite(value)]
    if len(finite_idx) < 2:
        return None, None
    gain = 0.0
    loss = 0.0
    previous = altitude[finite_idx[0]]
    for index in finite_idx[1:]:
        delta = altitude[index] - previous
        if delta > 0:
            gain += delta
        elif delta < 0:
            loss += -delta
        previous = altitude[index]
    return float(gain), float(loss)


def _window_slice(df: pd.DataFrame, start: float, end: float) -> pd.DataFrame:
    return df[(df["elapsed_s"] >= start) & (df["elapsed_s"] < end)]


def _evaluate_span(df: pd.DataFrame, start: float, end: float) -> Tuple[Optional[Dict[str, Any]], Optional[str], bool]:
    duration = end - start
    if duration + 1e-9 < MIN_SEGMENT_SECONDS:
        return None, "TOO_SHORT", False
    if start < WARMUP_SECONDS:
        return None, "WARMUP", False
    window = _window_slice(df, start, end)
    if window.empty:
        return None, "DATA_GAP", False
    times = window["elapsed_s"].to_numpy(dtype=float)
    weights = _sample_weights(times, start, end)
    gap_inside = window["gap_after"].to_numpy() & (window["dt_s"].to_numpy() > MAX_GAP_SECONDS)
    if np.any(gap_inside):
        return None, "DATA_GAP", False
    if times[-1] + MAX_GAP_SECONDS < end - 1e-9:
        return None, "DATA_GAP", False
    if bool(window["stopped"].any() or window["stabilizing"].any()):
        return None, "STOP_DETECTED", False

    speed = window["speed_smooth"].to_numpy(dtype=float)
    heart_rate = window["heart_rate"].to_numpy(dtype=float)
    altitude = window["altitude_smooth"].to_numpy(dtype=float)
    speed_coverage = _weighted_coverage(speed, weights, duration)
    hr_coverage = _weighted_coverage(heart_rate, weights, duration)
    if speed_coverage < MIN_SPEED_COVERAGE:
        return None, "MISSING_SPEED", False
    if hr_coverage < MIN_HEART_RATE_COVERAGE:
        return None, "MISSING_HEART_RATE", False

    mean_speed = _weighted_mean(speed, weights)
    speed_cv = _time_weighted_cv_pct(speed, weights)
    if mean_speed is None or speed_cv is None:
        return None, "MISSING_SPEED", False
    if mean_speed < MIN_MEAN_SPEED_MPS or mean_speed > MAX_MEAN_SPEED_MPS:
        return None, "SPEED_OUT_OF_RANGE", False
    if speed_cv > MAX_SPEED_CV_PCT:
        return None, "SPEED_UNSTABLE", False

    altitude_coverage = _weighted_coverage(altitude, weights, duration)
    grade_unknown = altitude_coverage < MIN_ALTITUDE_COVERAGE
    mean_grade = None
    median_grade = None
    grade_variability = None
    gain = None
    loss = None
    if not grade_unknown:
        distance = float(np.nansum(np.where(np.isfinite(speed), speed, 0.0) * weights))
        finite_alt = altitude[np.isfinite(altitude)]
        if distance < MIN_GRADE_DISTANCE_M or len(finite_alt) < 2:
            grade_unknown = True
        else:
            first_alt = finite_alt[0]
            last_alt = finite_alt[-1]
            mean_grade = 100.0 * (last_alt - first_alt) / distance
            local = _local_grades(times, altitude, speed, weights)
            if len(local) == 0:
                grade_unknown = True
            else:
                median_grade = float(np.median(local))
                grade_variability = float(np.median(np.abs(local - median_grade)))
                gain, loss = _elevation_change(altitude, weights)
                if abs(mean_grade) > MAX_ABS_MEAN_GRADE_PCT or abs(median_grade) > MAX_ABS_MEDIAN_LOCAL_GRADE_PCT:
                    return None, "EXCESSIVE_GRADE", False
                steep_share = float(np.mean(np.abs(local) > MAX_ABS_LOCAL_GRADE_PCT))
                if (
                    grade_variability > MAX_GRADE_VARIABILITY_PCT
                    or float(np.max(np.abs(local))) > MAX_ABS_LOCAL_GRADE_PCT
                    or steep_share > MAX_STEEP_LOCAL_GRADE_SHARE
                ):
                    return None, "VARIABLE_TERRAIN", False
                if gain is not None and loss is not None and distance > 0:
                    # Motbakke og påfølgende nedoverbakke skal ikke se flate ut.
                    if (gain + loss) / distance * 100.0 > 3.0 and abs(mean_grade) <= MAX_ABS_MEAN_GRADE_PCT:
                        return None, "VARIABLE_TERRAIN", False

    distance_m = None
    if "distance" in window.columns and window["distance"].notna().sum() >= 2:
        distance_values = window["distance"].to_numpy(dtype=float)
        finite_distance = distance_values[np.isfinite(distance_values)]
        if len(finite_distance) >= 2 and finite_distance[-1] >= finite_distance[0]:
            distance_m = float(finite_distance[-1] - finite_distance[0])
    if distance_m is None and mean_speed is not None:
        distance_m = float(mean_speed * duration)

    hr_values = heart_rate[np.isfinite(heart_rate)]
    midpoint = start + duration / 2.0
    first_half = window["elapsed_s"] < midpoint
    drift = None
    if hr_values.size:
        first_mean = _weighted_mean(heart_rate[first_half.to_numpy()], weights[first_half.to_numpy()])
        second_mean = _weighted_mean(heart_rate[~first_half.to_numpy()], weights[~first_half.to_numpy()])
        if first_mean is not None and second_mean is not None:
            drift = second_mean - first_mean

    metrics = {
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
        "mean_cadence": _weighted_mean(window["cadence"].to_numpy(dtype=float), weights),
        "mean_temperature": _weighted_mean(window["temperature"].to_numpy(dtype=float), weights),
        "heart_rate_coverage_pct": 100.0 * hr_coverage,
        "speed_coverage_pct": 100.0 * speed_coverage,
        "grade_unknown": grade_unknown,
        "start_timestamp": window["timestamp"].iloc[0],
        "end_timestamp": window["timestamp"].iloc[-1],
    }
    if grade_unknown:
        return metrics, "INSUFFICIENT_ALTITUDE", True
    return metrics, None, True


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
    }


def _segment_from_metrics(activity_id: str, index: int, metrics: Dict[str, Any], flags: Sequence[str]) -> SteadyRunningSegment:
    mean_speed = metrics["mean_speed_mps"]
    return SteadyRunningSegment(
        activity_id=str(activity_id),
        segment_index=index,
        start_timestamp=pd.Timestamp(metrics["start_timestamp"]).isoformat(),
        end_timestamp=pd.Timestamp(metrics["end_timestamp"]).isoformat(),
        start_offset_seconds=round(float(metrics["start"]), 3),
        end_offset_seconds=round(float(metrics["end"]), 3),
        duration_seconds=round(float(metrics["duration"]), 3),
        distance_m=None if metrics["distance_m"] is None else round(float(metrics["distance_m"]), 2),
        mean_speed_mps=None if mean_speed is None else round(float(mean_speed), 4),
        mean_speed_kmh=None if mean_speed is None else round(speed_kmh(mean_speed), 3),
        pace_seconds_per_km=None if mean_speed is None else (
            None if pace_seconds_per_km(mean_speed) is None else round(float(pace_seconds_per_km(mean_speed)), 2)
        ),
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
    if prepared is None or prepared.empty:
        return {"segments": [], "grade_unknown_segments": [], "diagnostics": diagnostics}

    activity_duration = float(prepared["elapsed_s"].iloc[-1] - prepared["elapsed_s"].iloc[0])
    if activity_duration < MIN_SEGMENT_SECONDS:
        diagnostics["rejections"]["TOO_SHORT"] = 1
        return {"segments": [], "grade_unknown_segments": [], "diagnostics": diagnostics}

    approved: List[SteadyRunningSegment] = []
    unknown: List[SteadyRunningSegment] = []
    cursor = WARMUP_SECONDS
    activity_end = float(prepared["elapsed_s"].iloc[-1])
    if cursor >= activity_end:
        diagnostics["rejections"]["WARMUP"] = 1
        diagnostics["rejections"]["TOO_SHORT"] = 1
        return {"segments": [], "grade_unknown_segments": [], "diagnostics": diagnostics}

    while cursor + MIN_SEGMENT_SECONDS <= activity_end + 1e-9:
        window_end = cursor + MIN_SEGMENT_SECONDS
        diagnostics["candidates_evaluated"] += 1
        metrics, reason, usable = _evaluate_span(prepared, cursor, window_end)
        if not usable or metrics is None:
            if reason:
                diagnostics["rejections"][reason] = diagnostics["rejections"].get(reason, 0) + 1
            cursor += WINDOW_STEP_SECONDS
            continue

        best = metrics
        extend_end = window_end
        while extend_end + WINDOW_STEP_SECONDS <= min(activity_end, cursor + MAX_SEGMENT_SECONDS) + 1e-9:
            candidate_end = extend_end + WINDOW_STEP_SECONDS
            extended, _reason, extended_ok = _evaluate_span(prepared, cursor, candidate_end)
            if not extended_ok or extended is None:
                break
            if bool(extended.get("grade_unknown")) != bool(best.get("grade_unknown")):
                break
            best = extended
            extend_end = candidate_end

        flags = ["grade_unknown", "reduced_comparison_suitability"] if best.get("grade_unknown") else []
        segment = _segment_from_metrics(activity_id, len(approved) + len(unknown), best, flags)
        if best.get("grade_unknown"):
            unknown.append(segment)
            diagnostics["grade_unknown_segments"] += 1
            diagnostics["rejections"]["INSUFFICIENT_ALTITUDE"] += 1
        else:
            approved.append(segment)
        cursor = float(best["end"])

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
