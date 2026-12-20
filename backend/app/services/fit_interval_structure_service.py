"""Intervallstruktur fra allerede normaliserte FIT-tidsserier.

Lag 3: leser bare normaliserte felt. Ingen database, fil, Garmin eller skriving.
Hastighet er hovedsignalet. Puls er supplerende og kan være forsinket.
Terskler er operative heuristikker.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Optional, Sequence

import numpy as np
import pandas as pd

from .interval_structure import (
    INTERVAL_MIN_WORK_REPEATS,
    INTERVAL_WORK_MIN_SECONDS,
    MIN_INTERVENING_RECOVERIES,
    QUALITY_MODERATE,
    QUALITY_STRONG,
    QUALITY_UNKNOWN,
    QUALITY_WEAK,
    RECOVERY_MIN_SECONDS,
    RECOVERY_SPEED_DROP_RATIO,
    TIME_GAP_SECONDS,
)

FIT_INTERVAL_STRUCTURE_VERSION = "fit-work-recovery-v2"
FIT_INTERVAL_STRUCTURE_SOURCE = "FIT_TIMESERIES"

SPEED_MEDIAN_SECONDS = 5.0
SPEED_MEDIAN_LONG_SECONDS = 11.0
STOP_SPEED_MPS = 1.0
WORK_ENTER_RATIO = 0.90
RECOVERY_ENTER_RATIO = 1.0 - RECOVERY_SPEED_DROP_RATIO
MIN_SPEED_COVERAGE_PCT = 80.0
MIN_MOVING_SECONDS = 180.0
MIN_SPEED_CONTRAST_RATIO = 0.15
WORK_DURATION_CV_STOP_GO = 0.45
TERRAIN_GRADE_PCT = 4.0
SHORT_SPIKE_DELTA_MPS = 1.5
HR_MIN_BPM = 40.0
HR_MAX_BPM = 230.0


def analyze_fit_interval_structure(records: Any) -> dict[str, Any]:
    """Finn arbeidsdrag og pauser i en normalisert tidsserie."""
    frame = _as_frame(records)
    prepared = _prepare(frame)
    if prepared is None:
        return _unknown(["INSUFFICIENT_SPEED_DATA", "NO_INTERVAL_PATTERN"])

    flags = list(prepared["flags"])
    if prepared["significant_gaps"]:
        flags.append("SIGNIFICANT_DATA_GAPS")
    if prepared["speed_coverage_pct"] < MIN_SPEED_COVERAGE_PCT:
        flags.append("INSUFFICIENT_SPEED_DATA")
        return _result(prepared, [], [], flags, QUALITY_UNKNOWN)
    if prepared["hr_coverage_pct"] is None or prepared["hr_coverage_pct"] < MIN_SPEED_COVERAGE_PCT:
        flags.append("INSUFFICIENT_HR_DATA")

    segments = _label_segments(prepared)
    work, recoveries = _collect_bouts(prepared, segments)
    if prepared["spike_count"]:
        flags.append("SHORT_SPEED_SPIKES")
    if prepared["terrain"]:
        flags.append("POSSIBLE_TERRAIN_INFLUENCE")
    if _stop_and_go(work, recoveries):
        flags.append("POSSIBLE_STOP_AND_GO")

    quality = _quality(work, recoveries, prepared, flags)
    if quality in {QUALITY_STRONG, QUALITY_MODERATE}:
        flags.append("CLEAR_WORK_RECOVERY_PATTERN")
    elif len(work) < INTERVAL_MIN_WORK_REPEATS:
        flags.append("INSUFFICIENT_WORK_REPEATS")
        flags.append("NO_INTERVAL_PATTERN")
    elif not recoveries:
        flags.append("NO_INTERVAL_PATTERN")
    if work and recoveries:
        contrasts = [item["speed_reduction_pct"] for item in recoveries if item["speed_reduction_pct"] is not None]
        if contrasts and min(contrasts) < RECOVERY_SPEED_DROP_RATIO * 100.0:
            flags.append("WEAK_SPEED_CONTRAST")
    return _result(prepared, work, recoveries, flags, quality)


def _unknown(flags: list[str]) -> dict[str, Any]:
    return {
        "work_bouts": [],
        "recovery_periods": [],
        "work_repeats": 0,
        "recovery_segments": 0,
        "work_recovery_cycles": 0,
        "interval_structure_quality": QUALITY_UNKNOWN,
        "interval_structure_flags": list(dict.fromkeys(flags)),
        "evidence": [],
        "interval_structure_version": FIT_INTERVAL_STRUCTURE_VERSION,
        "interval_structure_source": FIT_INTERVAL_STRUCTURE_SOURCE,
    }


def _result(
    prepared: dict[str, Any],
    work: list[dict[str, Any]],
    recoveries: list[dict[str, Any]],
    flags: list[str],
    quality: str,
) -> dict[str, Any]:
    cycles = min(len(work), len(recoveries) + 1) if recoveries else 0
    evidence: list[str] = []
    if quality in {QUALITY_STRONG, QUALITY_MODERATE}:
        evidence.append(f"{len(work)} repeated work intervals")
        evidence.append(f"{len(recoveries)} intervening recovery periods")
        evidence.append(f"interval_structure_quality={quality}")
        evidence.append("interval_structure_source=FIT_TIMESERIES")
    return {
        "work_bouts": work,
        "recovery_periods": recoveries,
        "work_repeats": len(work),
        "recovery_segments": len(recoveries),
        "work_recovery_cycles": cycles,
        "interval_structure_quality": quality,
        "interval_structure_flags": list(dict.fromkeys(flags)),
        "evidence": evidence,
        "interval_structure_version": FIT_INTERVAL_STRUCTURE_VERSION,
        "interval_structure_source": FIT_INTERVAL_STRUCTURE_SOURCE,
        "speed_data_coverage_pct": prepared["speed_coverage_pct"],
        "hr_data_coverage_pct": prepared["hr_coverage_pct"],
    }


def _as_frame(records: Any) -> Optional[pd.DataFrame]:
    if records is None:
        return None
    if isinstance(records, pd.DataFrame):
        return records.copy()
    if isinstance(records, Sequence) and not isinstance(records, (str, bytes)):
        return pd.DataFrame(list(records))
    return None


def _prepare(frame: Optional[pd.DataFrame]) -> Optional[dict[str, Any]]:
    if frame is None or frame.empty or "timestamp" not in frame.columns:
        return None
    flags: list[str] = []
    df = frame.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce", utc=True)
    missing_time = int(df["timestamp"].isna().sum())
    df = df.dropna(subset=["timestamp"])
    if df.empty:
        return None
    original = df["timestamp"].tolist()
    df = df.sort_values("timestamp")
    if original != df["timestamp"].tolist():
        flags.append("UNORDERED_TIMESERIES")
    before = len(df)
    df = df.drop_duplicates(subset=["timestamp"], keep="last").reset_index(drop=True)
    if len(df) != before:
        flags.append("DUPLICATE_TIMESTAMPS")
    if missing_time:
        flags.append("MISSING_TIMESTAMPS")

    for column in ("speed", "heart_rate", "distance", "altitude", "cadence"):
        if column not in df.columns:
            df[column] = np.nan
        else:
            df[column] = pd.to_numeric(df[column], errors="coerce")
            df.loc[~np.isfinite(df[column]), column] = np.nan
    df.loc[df["speed"] < 0, "speed"] = np.nan
    df.loc[(df["heart_rate"] < HR_MIN_BPM) | (df["heart_rate"] > HR_MAX_BPM), "heart_rate"] = np.nan

    origin = df["timestamp"].iloc[0]
    times = (df["timestamp"] - origin).dt.total_seconds().to_numpy(dtype=float)
    speed = df["speed"].to_numpy(dtype=float)
    smooth = _rolling_time_median(times, speed, SPEED_MEDIAN_SECONDS)
    long_smooth = _rolling_time_median(times, speed, SPEED_MEDIAN_LONG_SECONDS)
    # Lang glatting brukes bare der den korte medianen fortsatt hopper mer enn et reelt skifte.
    use_long = np.isfinite(smooth) & np.isfinite(long_smooth) & (np.abs(smooth - long_smooth) > SHORT_SPIKE_DELTA_MPS)
    smooth = np.where(use_long, long_smooth, smooth)

    dt = np.diff(times, append=times[-1])
    gap_after = dt > TIME_GAP_SECONDS
    weights = np.where(gap_after, 0.0, np.maximum(dt, 0.0))
    if len(weights):
        weights[-1] = 0.0
    observed = float(np.sum(weights)) if len(weights) else 0.0
    speed_coverage = 0.0 if observed <= 0 else float(np.sum(weights[np.isfinite(speed)]) / observed * 100.0)
    hr = df["heart_rate"].to_numpy(dtype=float)
    hr_coverage = None if not np.any(np.isfinite(hr)) else (
        0.0 if observed <= 0 else float(np.sum(weights[np.isfinite(hr)]) / observed * 100.0)
    )
    spike_count = int(np.count_nonzero(np.isfinite(speed) & np.isfinite(smooth) & (np.abs(speed - smooth) >= SHORT_SPIKE_DELTA_MPS)))
    return {
        "origin": origin,
        "timestamps": df["timestamp"].tolist(),
        "times": times,
        "speed": speed,
        "smooth": smooth,
        "heart_rate": hr,
        "distance": df["distance"].to_numpy(dtype=float),
        "altitude": df["altitude"].to_numpy(dtype=float),
        "weights": weights,
        "gap_after": gap_after,
        "significant_gaps": bool(np.any(gap_after[:-1])) if len(gap_after) else False,
        "speed_coverage_pct": speed_coverage,
        "hr_coverage_pct": hr_coverage,
        "spike_count": spike_count,
        "terrain": False,
        "flags": flags,
        "work_enter": None,
        "recovery_enter": None,
    }


def _rolling_time_median(times: np.ndarray, values: np.ndarray, window_s: float) -> np.ndarray:
    out = np.full(len(values), np.nan)
    half = window_s / 2.0
    left = 0
    right = 0
    for index in range(len(values)):
        while times[left] < times[index] - half:
            left += 1
        if right < index:
            right = index
        while right < len(values) and times[right] <= times[index] + half:
            right += 1
        window = values[left:right]
        finite = window[np.isfinite(window)]
        if finite.size:
            out[index] = float(np.median(finite))
    return out


def _label_segments(prepared: dict[str, Any]) -> list[dict[str, Any]]:
    times = prepared["times"]
    smooth = prepared["smooth"]
    gap_after = prepared["gap_after"]
    moving = np.isfinite(smooth) & (smooth >= STOP_SPEED_MPS)
    moving_seconds = float(np.sum(prepared["weights"][moving])) if len(times) else 0.0
    if moving_seconds < MIN_MOVING_SECONDS or not np.any(moving):
        return []
    high = float(np.percentile(smooth[moving], 90))
    recovery_enter = high * RECOVERY_ENTER_RATIO
    recovery_like = np.isfinite(smooth) & (smooth <= recovery_enter)
    recovery_seconds = float(np.sum(prepared["weights"][recovery_like]))
    if high <= 0 or recovery_seconds < RECOVERY_MIN_SECONDS * MIN_INTERVENING_RECOVERIES:
        prepared["weak_contrast"] = True
        return []
    work_enter = high * WORK_ENTER_RATIO
    prepared["work_enter"] = work_enter
    prepared["recovery_enter"] = recovery_enter
    prepared["terrain"] = _terrain_influence(prepared, recovery_enter)

    labels = np.full(len(times), "other", dtype=object)
    state = "other"
    for index, speed in enumerate(smooth):
        if not np.isfinite(speed):
            labels[index] = "gap"
            state = "other"
            continue
        if state == "work":
            state = "recovery" if speed <= recovery_enter else "work"
        elif state == "recovery":
            state = "work" if speed >= work_enter else "recovery"
        elif speed >= work_enter:
            state = "work"
        elif speed <= recovery_enter:
            state = "recovery"
        labels[index] = state
        if gap_after[index]:
            state = "other"

    segments: list[dict[str, Any]] = []
    start = 0
    for index in range(1, len(labels) + 1):
        split = index == len(labels) or labels[index] != labels[start] or (index < len(labels) and gap_after[index - 1])
        if not split:
            continue
        end = index - 1
        segments.append({"kind": labels[start], "start": start, "end": end, "block_end": bool(gap_after[end])})
        start = index
    return _stabilize(segments, times, gap_after)


def _stabilize(segments: list[dict[str, Any]], times: np.ndarray, gap_after: np.ndarray) -> list[dict[str, Any]]:
    if not segments:
        return []
    merged = [dict(segments[0])]
    for segment in segments[1:]:
        previous = merged[-1]
        duration = _segment_duration(times, gap_after, segment)
        if segment["kind"] == previous["kind"] and not previous.get("block_end"):
            previous["end"] = segment["end"]
            previous["block_end"] = segment.get("block_end")
            continue
        if duration < RECOVERY_MIN_SECONDS and segment["kind"] in {"work", "recovery", "other"} and not previous.get("block_end"):
            previous["end"] = segment["end"]
            previous["block_end"] = segment.get("block_end")
            continue
        merged.append(dict(segment))
    return merged


def _segment_duration(times: np.ndarray, gap_after: np.ndarray, segment: dict[str, Any]) -> float:
    """Varighet fram til neste grense. Siste måleintervall er med når det ikke er et gap."""
    return _span_seconds(times, gap_after, segment["start"], segment["end"])


def _span_seconds(times: np.ndarray, gap_after: np.ndarray, start: int, end: int) -> float:
    if start < 0 or end < start or end >= len(times):
        return 0.0
    if end + 1 < len(times) and not bool(gap_after[end]):
        return float(times[end + 1] - times[start])
    span = float(times[end] - times[start])
    # Siste punkt i serien har ingen neste grense. Bruk forrige observerte intervall.
    if end > start and not bool(gap_after[end]):
        span += float(times[end] - times[end - 1])
    return span


def _collect_bouts(prepared: dict[str, Any], segments: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    times = prepared["times"]
    gap_after = prepared["gap_after"]
    work_segments = []
    for segment in segments:
        if segment["kind"] != "work":
            continue
        if _segment_duration(times, gap_after, segment) < INTERVAL_WORK_MIN_SECONDS:
            continue
        work_segments.append(segment)
    if not work_segments:
        return [], []

    work = [_work_bout(prepared, segment) for segment in work_segments]
    recoveries = []
    for left, right in zip(work_segments, work_segments[1:]):
        if left.get("block_end") or _gap_between(prepared, left["end"], right["start"]):
            continue
        recovery = _recovery_between(prepared, left, right)
        if recovery is not None:
            recoveries.append(recovery)
    # Bare arbeidsdrag som er skilt av dokumentert pause telles som gjentatt struktur.
    if len(recoveries) < len(work) - 1:
        # Behold dragene, men kvalitet faller når pausene ikke er sammenhengende.
        pass
    paired_work = []
    paired_recoveries = []
    recovery_index = 0
    for index, bout in enumerate(work):
        paired_work.append(bout)
        if index < len(work) - 1 and recovery_index < len(recoveries):
            # recoveries er bare de dokumenterte. Knytt dem i rekkefølge.
            paired_recoveries.append(recoveries[recovery_index])
            recovery_index += 1
    return work, recoveries


def _gap_between(prepared: dict[str, Any], left_end: int, right_start: int) -> bool:
    gap_after = prepared["gap_after"]
    for index in range(left_end, right_start):
        if gap_after[index]:
            return True
    return False


def _work_bout(prepared: dict[str, Any], segment: dict[str, Any]) -> dict[str, Any]:
    start = segment["start"]
    end = segment["end"]
    duration = _span_seconds(prepared["times"], prepared["gap_after"], start, end)
    weights = _window_weights(prepared, start, end)
    speed = prepared["speed"][start : end + 1]
    smooth = prepared["smooth"][start : end + 1]
    hr = prepared["heart_rate"][start : end + 1]
    speed_for_mean = np.where(np.isfinite(speed), speed, smooth)
    average_speed = _weighted_mean(speed_for_mean, weights)
    average_hr = _weighted_mean(hr, weights)
    hr_values = hr[np.isfinite(hr)]
    return {
        "start_timestamp": _iso(prepared["timestamps"][start]),
        "end_timestamp": _iso(prepared["timestamps"][end]),
        "duration_seconds": duration,
        "distance_meters": _distance(prepared, start, end, average_speed, duration),
        "average_speed_mps": average_speed,
        "average_hr_bpm": average_hr,
        "max_hr_bpm": None if hr_values.size == 0 else float(np.max(hr_values)),
        "hr_data_coverage_pct": _coverage(hr, weights, duration),
        "speed_data_coverage_pct": _coverage(speed, weights, duration),
        "hr_relative_to_lt2_pct": None,
    }


def _recovery_between(prepared: dict[str, Any], left: dict[str, Any], right: dict[str, Any]) -> Optional[dict[str, Any]]:
    start = left["end"] + 1
    end = right["start"] - 1
    if start > end:
        return None
    duration = _span_seconds(prepared["times"], prepared["gap_after"], start, right["start"] - 1)
    if right["start"] < len(prepared["times"]) and not prepared["gap_after"][right["start"] - 1]:
        duration = float(prepared["times"][right["start"]] - prepared["times"][start])
    if duration < RECOVERY_MIN_SECONDS:
        return None
    weights = _window_weights(prepared, start, end)
    speed = prepared["smooth"][start : end + 1]
    hr = prepared["heart_rate"][start : end + 1]
    average_speed = _weighted_mean(speed, weights)
    left_speed = _weighted_mean(prepared["smooth"][left["start"] : left["end"] + 1], _window_weights(prepared, left["start"], left["end"]))
    reduction = None
    if average_speed is not None and left_speed is not None and left_speed > 0:
        reduction = (left_speed - average_speed) / left_speed * 100.0
    if reduction is None or reduction < RECOVERY_SPEED_DROP_RATIO * 100.0:
        if average_speed is None or average_speed > STOP_SPEED_MPS:
            return None
    return {
        "start_timestamp": _iso(prepared["timestamps"][start]),
        "end_timestamp": _iso(prepared["timestamps"][end]),
        "duration_seconds": duration,
        "average_speed_mps": average_speed,
        "average_hr_bpm": _weighted_mean(hr, weights),
        "speed_reduction_pct": reduction,
    }


def _window_weights(prepared: dict[str, Any], start: int, end: int) -> np.ndarray:
    weights = prepared["weights"][start : end + 1].copy()
    if len(weights):
        # Siste punkt i vinduet representerer tiden fram til neste punkt, men ikke over et gap.
        next_index = end + 1
        if next_index < len(prepared["times"]) and not prepared["gap_after"][end]:
            weights[-1] = max(0.0, float(prepared["times"][next_index] - prepared["times"][end]))
        elif end > start:
            weights[-1] = max(0.0, float(prepared["times"][end] - prepared["times"][end - 1]))
        else:
            weights[-1] = 0.0
    return weights


def _weighted_mean(values: np.ndarray, weights: np.ndarray) -> Optional[float]:
    mask = np.isfinite(values) & (weights > 0)
    if not np.any(mask):
        return None
    total = float(np.sum(weights[mask]))
    if total <= 0:
        return None
    return float(np.sum(values[mask] * weights[mask]) / total)


def _coverage(values: np.ndarray, weights: np.ndarray, duration: float) -> Optional[float]:
    if duration <= 0:
        return None
    mask = np.isfinite(values) & (weights > 0)
    return min(100.0, float(np.sum(weights[mask]) / duration * 100.0))


def _distance(prepared: dict[str, Any], start: int, end: int, speed: Optional[float], duration: float) -> Optional[float]:
    distance = prepared["distance"]
    if np.isfinite(distance[start]) and np.isfinite(distance[end]) and distance[end] >= distance[start]:
        return float(distance[end] - distance[start])
    return None


def _terrain_influence(prepared: dict[str, Any], recovery_enter: float) -> bool:
    altitude = prepared["altitude"]
    times = prepared["times"]
    smooth = prepared["smooth"]
    if np.count_nonzero(np.isfinite(altitude)) < 3:
        return False
    hits = 0
    checks = 0
    for index in range(1, len(times)):
        if prepared["gap_after"][index - 1]:
            continue
        if not (np.isfinite(altitude[index]) and np.isfinite(altitude[index - 1]) and np.isfinite(smooth[index])):
            continue
        dt = times[index] - times[index - 1]
        if dt <= 0 or dt > TIME_GAP_SECONDS:
            continue
        speed = smooth[index] if smooth[index] > 0 else None
        if speed is None:
            continue
        grade = (altitude[index] - altitude[index - 1]) / (speed * dt) * 100.0
        if smooth[index] <= recovery_enter:
            checks += 1
            if abs(grade) >= TERRAIN_GRADE_PCT:
                hits += 1
    return checks >= 5 and hits / checks >= 0.5


def _stop_and_go(work: list[dict[str, Any]], recoveries: list[dict[str, Any]]) -> bool:
    if len(work) < 3 or not recoveries:
        return False
    standing = [
        item for item in recoveries
        if item["average_speed_mps"] is not None and item["average_speed_mps"] <= STOP_SPEED_MPS
    ]
    if len(standing) < len(recoveries):
        return False
    durations = [item["duration_seconds"] for item in work if item["duration_seconds"]]
    if len(durations) < 3:
        return False
    mean = sum(durations) / len(durations)
    if mean <= 0:
        return False
    variance = sum((value - mean) ** 2 for value in durations) / len(durations)
    return math.sqrt(variance) / mean >= WORK_DURATION_CV_STOP_GO


def _quality(work: list[dict[str, Any]], recoveries: list[dict[str, Any]], prepared: dict[str, Any], flags: list[str]) -> str:
    if prepared["speed_coverage_pct"] < MIN_SPEED_COVERAGE_PCT:
        return QUALITY_UNKNOWN
    clear = (
        len(work) >= INTERVAL_MIN_WORK_REPEATS
        and len(recoveries) >= MIN_INTERVENING_RECOVERIES
        and len(recoveries) >= len(work) - 1
    )
    if not clear:
        return QUALITY_WEAK if work else QUALITY_UNKNOWN
    uncertain = any(
        flag in flags
        for flag in ("SIGNIFICANT_DATA_GAPS", "POSSIBLE_TERRAIN_INFLUENCE", "POSSIBLE_STOP_AND_GO", "WEAK_SPEED_CONTRAST")
    )
    if uncertain or prepared["hr_coverage_pct"] is None:
        return QUALITY_MODERATE
    return QUALITY_STRONG


def _iso(value: Any) -> Optional[str]:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        timestamp = timestamp.tz_localize(timezone.utc)
    return timestamp.isoformat()
