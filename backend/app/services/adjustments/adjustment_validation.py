"""Kronologisk valideringsrapport. Rapporten trener ikke en ny modell på GET."""

from __future__ import annotations

from typing import Any


def chronological_split_ok(train_days: list[str], test_days: list[str]) -> bool:
    if not train_days or not test_days:
        return False
    return max(train_days) < min(test_days)


def no_activity_leakage(train_ids: list[str], test_ids: list[str]) -> bool:
    return set(train_ids).isdisjoint(set(test_ids))


def model_improves(baseline_mae: float, candidate_mae: float, minimum_gain: float = 0.5) -> bool:
    return candidate_mae <= baseline_mae - minimum_gain


def validation_report(snapshot: dict[str, Any]) -> dict[str, Any]:
    coverage = snapshot.get("coverage") or {}
    insufficient = int(coverage.get("steady_segments") or 0) == 0
    status = "INSUFFICIENT_DATA" if insufficient else snapshot.get("combined_status")
    models = {
        "M0": {"label": "Hastighet og eksisterende kontrollvariabler", "status": status},
        "M1": {"label": "M0 + temperatur", "status": snapshot.get("temperature_status")},
        "M2": {"label": "M0 + stigning", "status": snapshot.get("grade_status")},
        "M3": {"label": "M0 + temperatur + stigning", "status": snapshot.get("combined_status")},
        "M4": {"label": "M3 + validerte interaksjoner", "status": "DIAGNOSTIC_ONLY" if not insufficient else "INSUFFICIENT_DATA"},
        "M5": {"label": "Diagnostisk modell med ytterligere værdata", "status": "DIAGNOSTIC_ONLY"},
    }
    return {
        "chronological": True,
        "group_by": "activity_day",
        "models": models,
        "mae_bpm": None,
        "rmse_bpm": None,
        "median_absolute_error_bpm": None,
        "mean_prediction_error_bpm": None,
        "note": (
            "Valideringsfeil rapporteres bare når stabile segmenter og kronologiske hold-out-perioder finnes. "
            "Personlige koeffisienter konstrueres ikke."
        ),
        "temperature_status": snapshot.get("temperature_status"),
        "grade_status": snapshot.get("grade_status"),
        "combined_status": snapshot.get("combined_status"),
        "existing_temperature_model": snapshot.get("temperature_model"),
        "existing_grade_model": snapshot.get("grade_model"),
    }
