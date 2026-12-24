"""Beregninger for temperatur- og terrengjustering.

Originale målinger endres ikke. Funksjonene er deterministiske og kan testes
uten database.
"""

from __future__ import annotations

import math
from typing import Optional, Sequence

REFERENCE_TEMPERATURE_C = 10.0
REFERENCE_GRADE_PCT = 0.0
GRADE_WINDOWS_M = (30.0, 50.0, 100.0, 200.0)
HR_LAG_CANDIDATES_S = (15.0, 30.0, 45.0, 60.0, 90.0, 120.0)
MAX_ABS_GRADE_PCT = 25.0


def temperature_effect_bpm(coefficient_bpm_per_c: float, observed_c: float, reference_c: float = REFERENCE_TEMPERATURE_C) -> float:
    return float(coefficient_bpm_per_c) * (float(observed_c) - float(reference_c))


def grade_effect_bpm(coefficient_bpm_per_pct: float, observed_grade_pct: float, reference_grade_pct: float = REFERENCE_GRADE_PCT) -> float:
    return float(coefficient_bpm_per_pct) * (float(observed_grade_pct) - float(reference_grade_pct))


def adjusted_heart_rate(observed_hr: float, effect_bpm: float) -> float:
    """Bevar residualen: justert puls er observert puls minus modellert effekt."""
    return float(observed_hr) - float(effect_bpm)


def shapley_contributions(f00: float, f10: float, f01: float, f11: float) -> dict[str, float]:
    """Symmetrisk fordeling av to faktorer. Summen er f11 - f00."""
    temperature = 0.5 * ((f10 - f00) + (f11 - f01))
    grade = 0.5 * ((f01 - f00) + (f11 - f10))
    return {
        "temperature_bpm": temperature,
        "grade_bpm": grade,
        "combined_bpm": f11 - f00,
    }


def local_grades(
    distance_m: Sequence[float],
    elevation_m: Sequence[Optional[float]],
    window_m: float,
) -> list[Optional[float]]:
    """Lokal stigning over et avstandsvindu. To nabopunkter brukes ikke alene."""
    grades: list[Optional[float]] = []
    start = 0
    for index, distance in enumerate(distance_m):
        elevation = elevation_m[index]
        if elevation is None or not math.isfinite(elevation):
            grades.append(None)
            continue
        while start < index and distance - distance_m[start] > window_m:
            start += 1
        origin_distance = distance_m[start]
        origin_elevation = elevation_m[start]
        span = distance - origin_distance
        if origin_elevation is None or span < window_m * 0.8:
            grades.append(None)
            continue
        grade = 100.0 * (elevation - origin_elevation) / span
        if abs(grade) > MAX_ABS_GRADE_PCT:
            grades.append(None)
            continue
        grades.append(grade)
    return grades


def choose_grade_window(series: dict[float, list[Optional[float]]], reference: Sequence[float]) -> float:
    """Velg vinduet med lavest median absolutt avvik mot en kjent fasit."""
    best_window = GRADE_WINDOWS_M[0]
    best_error = math.inf
    for window, grades in series.items():
        errors = [
            abs(grade - expected)
            for grade, expected in zip(grades, reference)
            if grade is not None
        ]
        if not errors:
            continue
        error = sorted(errors)[len(errors) // 2]
        if error < best_error:
            best_error = error
            best_window = window
    return best_window


def lag_heart_rate(heart_rate: Sequence[float], elapsed_s: Sequence[float], tau_s: float) -> list[float]:
    """Eksponentielt vektet pulsrespons. Samme tidskonstant brukes for hele serien."""
    if not heart_rate:
        return []
    lagged = [float(heart_rate[0])]
    for index in range(1, len(heart_rate)):
        dt = max(0.0, float(elapsed_s[index]) - float(elapsed_s[index - 1]))
        alpha = 1.0 - math.exp(-dt / tau_s) if tau_s > 0 else 1.0
        lagged.append(lagged[-1] + alpha * (float(heart_rate[index]) - lagged[-1]))
    return lagged


def choose_lag_tau(
    observed: Sequence[float],
    elapsed_s: Sequence[float],
    target: Sequence[float],
) -> float:
    best_tau = HR_LAG_CANDIDATES_S[0]
    best_error = math.inf
    for tau in HR_LAG_CANDIDATES_S:
        predicted = lag_heart_rate(target, elapsed_s, tau)
        error = sum(abs(a - b) for a, b in zip(predicted, observed)) / max(len(observed), 1)
        if error < best_error:
            best_error = error
            best_tau = tau
    return best_tau


def equivalent_speed_kmh(
    target_hr: float,
    speed_grid: Sequence[float],
    predicted_hr: Sequence[float],
) -> Optional[float]:
    """Finn farten som gir samme modellerte puls. Krever monoton sammenheng."""
    if len(speed_grid) < 2 or len(speed_grid) != len(predicted_hr):
        return None
    deltas = [predicted_hr[index] - predicted_hr[index - 1] for index in range(1, len(predicted_hr))]
    if any(delta <= 0 for delta in deltas):
        return None
    if target_hr < predicted_hr[0] or target_hr > predicted_hr[-1]:
        return None
    for index in range(1, len(speed_grid)):
        left_hr = predicted_hr[index - 1]
        right_hr = predicted_hr[index]
        if left_hr <= target_hr <= right_hr:
            share = 0.0 if right_hr == left_hr else (target_hr - left_hr) / (right_hr - left_hr)
            return float(speed_grid[index - 1] + share * (speed_grid[index] - speed_grid[index - 1]))
    return None


def equivalent_time_seconds(distances_m: Sequence[float], speeds_mps: Sequence[Optional[float]]) -> Optional[float]:
    """Integrer delstrekninger. Manglende fart gjør hele tiden utilgjengelig."""
    if len(distances_m) != len(speeds_mps) or not distances_m:
        return None
    total = 0.0
    for distance, speed in zip(distances_m, speeds_mps):
        if speed is None or speed <= 0:
            return None
        total += float(distance) / float(speed)
    return total


def identification_status(temperatures: Sequence[float], day_index: Sequence[float]) -> str:
    """Flagg når temperatur og kalendertid er for sammenblandet til sikker korreksjon."""
    if len(temperatures) < 8 or len(temperatures) != len(day_index):
        return "INSUFFICIENT_DATA"
    temp_span = max(temperatures) - min(temperatures)
    if temp_span < 5:
        return "INSUFFICIENT_DATA"
    mean_t = sum(temperatures) / len(temperatures)
    mean_d = sum(day_index) / len(day_index)
    cov = sum((t - mean_t) * (d - mean_d) for t, d in zip(temperatures, day_index))
    var_t = sum((t - mean_t) ** 2 for t in temperatures)
    var_d = sum((d - mean_d) ** 2 for d in day_index)
    if var_t <= 0 or var_d <= 0:
        return "INSUFFICIENT_DATA"
    correlation = cov / math.sqrt(var_t * var_d)
    if abs(correlation) >= 0.95:
        return "CONFOUNDED"
    return "IDENTIFIABLE"


def joint_support(count: int, minimum: int = 3) -> bool:
    return count >= minimum
