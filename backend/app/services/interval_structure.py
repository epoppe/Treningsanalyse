"""Ren analyse av arbeidsdrag og restitusjon fra eksisterende rundedata.

Distanse er meter, varighet sekunder og hastighet m/s.
Manglende målinger konstrueres ikke.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Optional, Sequence

INTERVAL_STRUCTURE_VERSION = "work-recovery-v1"
INTERVAL_MIN_WORK_REPEATS = 3
INTERVAL_WORK_MIN_SECONDS = 60
MIN_INTERVENING_RECOVERIES = 2
RECOVERY_MIN_SECONDS = 20.0
RECOVERY_SPEED_DROP_RATIO = 0.20
RECOVERY_HR_DROP_BPM = 8.0
AUTO_LAP_DISTANCE_M = 1000.0
AUTO_LAP_DISTANCE_TOLERANCE_M = 50.0
AUTO_LAP_MIN_SHARE = 0.8
AUTO_LAP_SPEED_CV_MAX = 0.08
TIME_GAP_SECONDS = 5.0

QUALITY_STRONG = "STRONG"
QUALITY_MODERATE = "MODERATE"
QUALITY_WEAK = "WEAK"
QUALITY_UNKNOWN = "UNKNOWN"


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


def _positive(value: Any) -> Optional[float]:
    number = _finite(value)
    if number is None or number <= 0:
        return None
    return number


def _present_invalid(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return False
    try:
        number = float(value)
    except (TypeError, ValueError):
        return True
    return not math.isfinite(number) or number < 0


def _lap_speed(lap: Any) -> Optional[float]:
    raw_speed = getattr(lap, "average_speed", None)
    speed = _finite(raw_speed)
    if speed is not None and speed >= 0:
        return speed
    if _present_invalid(raw_speed):
        return None
    distance = _positive(getattr(lap, "distance", None))
    duration = _positive(getattr(lap, "duration", None))
    if distance is None or duration is None:
        return None
    return distance / duration


def _is_work_candidate(lap_hr: Optional[float], duration: Optional[float], lt1_hr: Optional[float], lt2_hr: Optional[float]) -> bool:
    if lap_hr is None or duration is None or duration < INTERVAL_WORK_MIN_SECONDS:
        return False
    if lt2_hr is not None and lap_hr >= float(lt2_hr) * 0.97:
        return True
    return bool(lt1_hr is not None and lt2_hr is not None and float(lt1_hr) < lap_hr <= float(lt2_hr) * 1.02)


def _ordered_laps(laps: Sequence[Any]) -> tuple[list[Any], list[str]]:
    flags: list[str] = []
    decorated = []
    seen_numbers: set[int] = set()
    duplicate = False
    for index, lap in enumerate(laps):
        number = getattr(lap, "lap_number", None)
        start = getattr(lap, "start_time", None)
        if isinstance(number, int):
            if number in seen_numbers:
                duplicate = True
            seen_numbers.add(number)
        decorated.append((number if isinstance(number, int) else 10**9, start or datetime.min, index, lap))
    numbers = [item[0] for item in decorated if item[0] != 10**9]
    if numbers and numbers != sorted(numbers):
        flags.append("UNORDERED_LAPS")
    if duplicate:
        flags.append("DUPLICATE_LAPS")
    decorated.sort(key=lambda item: (item[0], item[1], item[2]))
    ordered = []
    seen: set[int] = set()
    for number, _start, _index, lap in decorated:
        if number != 10**9 and number in seen:
            continue
        if number != 10**9:
            seen.add(number)
        ordered.append(lap)
    return ordered, flags


def _demote_lagged_speed_recoveries(parsed: list[dict[str, Any]]) -> None:
    """Puls kan henge etter. Tydelig fartfall kan derfor skille en ellers høy puls fra arbeidsdraget."""
    provisional = [bool(lap["work"]) for lap in parsed]
    for index, lap in enumerate(parsed):
        if not provisional[index] or lap["speed"] is None:
            continue
        if lap["duration"] is None or lap["duration"] < RECOVERY_MIN_SECONDS:
            continue
        neighbor_speeds = []
        for neighbor_index in (index - 1, index + 1):
            if not 0 <= neighbor_index < len(parsed) or not provisional[neighbor_index]:
                continue
            neighbor_speed = parsed[neighbor_index]["speed"]
            if neighbor_speed is not None and neighbor_speed > 0:
                neighbor_speeds.append(neighbor_speed)
        if not neighbor_speeds:
            continue
        reference = max(neighbor_speeds)
        if lap["speed"] == 0 or lap["speed"] <= reference * (1.0 - RECOVERY_SPEED_DROP_RATIO):
            lap["work"] = False
            lap["speed_recovery"] = True


def _recovery_duration(laps: list[dict[str, Any]]) -> Optional[float]:
    if not laps or any(lap["duration"] is None for lap in laps):
        return None
    return sum(lap["duration"] for lap in laps)


def _recovery_against_work(recovery: dict[str, Any], work: dict[str, Any]) -> Optional[str]:
    if recovery["duration"] is None or recovery["duration"] < RECOVERY_MIN_SECONDS:
        return None
    speed_signal = None
    if recovery["speed"] is not None and work["speed"] is not None and work["speed"] > 0:
        if recovery["speed"] == 0 or recovery["speed"] <= work["speed"] * (1.0 - RECOVERY_SPEED_DROP_RATIO):
            speed_signal = "speed"
    hr_signal = None
    if recovery["hr"] is not None and work["hr"] is not None and work["hr"] - recovery["hr"] >= RECOVERY_HR_DROP_BPM:
        hr_signal = "hr"
    if speed_signal:
        return "speed"
    if recovery["speed"] is None and hr_signal:
        return "hr"
    return None


def analyze_interval_structure(
    laps: Sequence[Any],
    lt1_hr: Optional[float],
    lt2_hr: Optional[float],
) -> dict[str, Any]:
    empty = {
        "candidate_work_laps": 0,
        "work_repeats": 0,
        "recovery_segments": 0,
        "work_recovery_cycles": 0,
        "interval_structure_quality": QUALITY_UNKNOWN,
        "interval_structure_flags": ["INSUFFICIENT_LAP_DATA"],
        "evidence": [],
        "work_bouts": [],
        "interval_structure_version": INTERVAL_STRUCTURE_VERSION,
    }
    if not laps or len(laps) < INTERVAL_MIN_WORK_REPEATS + 1:
        return empty

    ordered, flags = _ordered_laps(laps)
    parsed = []
    invalid = False
    for lap in ordered:
        raw_duration = getattr(lap, "duration", None)
        raw_hr = getattr(lap, "average_heart_rate", None)
        raw_speed = getattr(lap, "average_speed", None)
        raw_distance = getattr(lap, "distance", None)
        if any(_present_invalid(value) for value in (raw_duration, raw_hr, raw_speed, raw_distance)):
            invalid = True
        duration = _positive(raw_duration)
        hr = _positive(raw_hr)
        speed = _lap_speed(lap)
        distance = _positive(raw_distance)
        parsed.append(
            {
                "duration": duration if duration is not None and duration > 0 else None,
                "hr": hr,
                "speed": speed,
                "distance": distance if distance is not None and distance > 0 else None,
                "start": getattr(lap, "start_time", None),
                "end": getattr(lap, "end_time", None),
                "work": _is_work_candidate(hr, duration if duration and duration > 0 else None, lt1_hr, lt2_hr),
                "speed_recovery": False,
            }
        )
    _demote_lagged_speed_recoveries(parsed)
    if invalid:
        flags.append("INVALID_LAP_VALUES")
    if lt1_hr is None or lt2_hr is None:
        flags.append("INSUFFICIENT_LAP_DATA")
        return {**empty, "interval_structure_flags": flags or ["INSUFFICIENT_LAP_DATA"], "work_bouts": []}

    for previous, current in zip(parsed, parsed[1:]):
        if isinstance(previous["end"], datetime) and isinstance(current["start"], datetime):
            gap = (current["start"] - previous["end"]).total_seconds()
            if gap > TIME_GAP_SECONDS:
                flags.append("UNEXPLAINED_TIME_GAP")
                break

    candidate_work_laps = sum(
        1 for lap in parsed if lap["work"] or lap["speed_recovery"]
    )
    segments: list[dict[str, Any]] = []
    for lap in parsed:
        kind = "work" if lap["work"] else "other"
        if segments and segments[-1]["kind"] == kind:
            segments[-1]["laps"].append(lap)
        else:
            segments.append({"kind": kind, "laps": [lap]})

    work_bouts: list[list[dict[str, Any]]] = []
    recoveries: list[str] = []
    hr_only_recoveries = 0
    speed_recoveries = 0
    pending_gap: list[dict[str, Any]] = []
    current_bout: list[dict[str, Any]] = []
    for segment in segments:
        if segment["kind"] == "work":
            if not current_bout:
                current_bout = list(segment["laps"])
            elif pending_gap:
                signal = _gap_recovery_signal(pending_gap, current_bout, segment["laps"])
                if signal:
                    work_bouts.append(current_bout)
                    recoveries.append(signal)
                    if signal == "speed":
                        speed_recoveries += 1
                    else:
                        hr_only_recoveries += 1
                    current_bout = list(segment["laps"])
                else:
                    current_bout.extend(pending_gap)
                    current_bout.extend(segment["laps"])
            else:
                current_bout.extend(segment["laps"])
            pending_gap = []
        elif current_bout:
            pending_gap.extend(segment["laps"])
    if current_bout:
        work_bouts.append(current_bout)

    work_repeats = len(work_bouts)
    recovery_segments = len(recoveries)
    cycles = min(work_repeats, recovery_segments + 1) if recovery_segments else 0

    distances = [lap["distance"] for lap in parsed if lap["distance"] is not None]
    speeds = [lap["speed"] for lap in parsed if lap["speed"] is not None and lap["speed"] > 0]
    if distances and len(distances) >= AUTO_LAP_MIN_SHARE * len(parsed):
        near_km = sum(1 for distance in distances if abs(distance - AUTO_LAP_DISTANCE_M) <= AUTO_LAP_DISTANCE_TOLERANCE_M)
        if near_km >= AUTO_LAP_MIN_SHARE * len(parsed):
            speed_cv = None
            if len(speeds) >= 3:
                mean_speed = sum(speeds) / len(speeds)
                if mean_speed > 0:
                    variance = sum((speed - mean_speed) ** 2 for speed in speeds) / len(speeds)
                    speed_cv = math.sqrt(variance) / mean_speed
            if recovery_segments == 0 and (speed_cv is None or speed_cv <= AUTO_LAP_SPEED_CV_MAX):
                flags.append("POSSIBLE_AUTO_LAPS")

    if candidate_work_laps >= INTERVAL_MIN_WORK_REPEATS and recovery_segments == 0:
        flags.append("NO_RECOVERY_PATTERN")
        if work_repeats <= 1:
            flags.append("CONTINUOUS_HIGH_INTENSITY")

    clear = (
        work_repeats >= INTERVAL_MIN_WORK_REPEATS
        and recovery_segments >= MIN_INTERVENING_RECOVERIES
        and recovery_segments >= work_repeats - 1
    )
    if clear and speed_recoveries >= MIN_INTERVENING_RECOVERIES and hr_only_recoveries == 0:
        quality = QUALITY_STRONG
        flags.append("CLEAR_WORK_RECOVERY_PATTERN")
    elif clear:
        quality = QUALITY_MODERATE
        flags.append("CLEAR_WORK_RECOVERY_PATTERN")
    elif candidate_work_laps > 0:
        quality = QUALITY_WEAK
    else:
        quality = QUALITY_UNKNOWN
        if "INSUFFICIENT_LAP_DATA" not in flags:
            flags.append("INSUFFICIENT_LAP_DATA")

    evidence: list[str] = []
    if quality in {QUALITY_STRONG, QUALITY_MODERATE}:
        evidence.append(f"{work_repeats} repeated work intervals")
        evidence.append(f"{recovery_segments} intervening recovery periods")
        evidence.append(f"interval_structure_quality={quality}")

    # Preserve order and uniqueness of flags.
    unique_flags = list(dict.fromkeys(flags))
    return {
        "candidate_work_laps": candidate_work_laps,
        "work_repeats": work_repeats,
        "recovery_segments": recovery_segments,
        "work_recovery_cycles": cycles,
        "interval_structure_quality": quality,
        "interval_structure_flags": unique_flags,
        "evidence": evidence,
        "work_bouts": [_work_bout_summary(bout, lt2_hr) for bout in work_bouts],
        "interval_structure_version": INTERVAL_STRUCTURE_VERSION,
    }


def _gap_recovery_signal(
    gap_laps: list[dict[str, Any]],
    left_laps: list[dict[str, Any]],
    right_laps: list[dict[str, Any]],
) -> Optional[str]:
    duration = _recovery_duration(gap_laps)
    speeds = [lap["speed"] for lap in gap_laps if lap["speed"] is not None]
    heart_rates = [lap["hr"] for lap in gap_laps if lap["hr"] is not None]
    recovery = {
        "duration": duration,
        "speed": None if not speeds else sum(speeds) / len(speeds),
        "hr": None if not heart_rates else sum(heart_rates) / len(heart_rates),
    }
    left_signal = _recovery_against_work(recovery, _segment_metrics(left_laps))
    right_signal = _recovery_against_work(recovery, _segment_metrics(right_laps))
    signal = left_signal or right_signal
    if signal and duration is not None and duration >= RECOVERY_MIN_SECONDS:
        return signal
    return None


def _work_bout_summary(laps: list[dict[str, Any]], lt2_hr: Optional[float]) -> dict[str, Any]:
    """Varighetsvektet oppsummering av arbeidsrunder. Pause og oppvarming er ikke med."""
    work_laps = [lap for lap in laps if lap.get("work") and lap.get("duration")]
    duration = sum(lap["duration"] for lap in work_laps)
    hr_laps = [lap for lap in work_laps if lap.get("hr") is not None]
    speed_laps = [lap for lap in work_laps if lap.get("speed") is not None]
    hr_duration = sum(lap["duration"] for lap in hr_laps)
    speed_duration = sum(lap["duration"] for lap in speed_laps)
    average_hr = None if hr_duration <= 0 else sum(lap["hr"] * lap["duration"] for lap in hr_laps) / hr_duration
    average_speed = None if speed_duration <= 0 else sum(lap["speed"] * lap["duration"] for lap in speed_laps) / speed_duration
    relative = None
    if average_hr is not None and lt2_hr is not None and float(lt2_hr) > 0:
        relative = average_hr / float(lt2_hr) * 100.0
    coverage = None if duration <= 0 else hr_duration / duration * 100.0
    return {
        "duration_seconds": duration if duration > 0 else None,
        "average_hr_bpm": average_hr,
        "average_speed_mps": average_speed,
        "hr_relative_to_lt2_pct": relative,
        "hr_data_coverage_pct": coverage,
    }


def _segment_metrics(laps: list[dict[str, Any]]) -> dict[str, Any]:
    speeds = [lap["speed"] for lap in laps if lap["speed"] is not None]
    heart_rates = [lap["hr"] for lap in laps if lap["hr"] is not None]
    duration = sum(lap["duration"] or 0.0 for lap in laps)
    return {
        "duration": duration if duration > 0 else None,
        "speed": None if not speeds else sum(speeds) / len(speeds),
        "hr": None if not heart_rates else sum(heart_rates) / len(heart_rates),
    }


def contributes_interval_candidate(structure: dict[str, Any]) -> bool:
    return (
        structure.get("interval_structure_quality") in {QUALITY_STRONG, QUALITY_MODERATE}
        and int(structure.get("work_repeats") or 0) >= INTERVAL_MIN_WORK_REPEATS
        and int(structure.get("recovery_segments") or 0) >= MIN_INTERVENING_RECOVERIES
    )
