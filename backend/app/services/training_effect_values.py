"""Validering og kildevalg for Training Effect og eksplisitt EPOC."""

from __future__ import annotations

from typing import Any, Optional

from .health_series_quality import finite_number

TE_MIN = 0.0
TE_MAX = 5.0
FIT_TE_SCALE_THRESHOLD = 5.0


def parse_training_effect(value: Any) -> Optional[float]:
    """Returner gyldig TE 0.0–5.0. None betyr manglende eller ugyldig verdi."""
    number = finite_number(value)
    if number is None:
        return None
    if number < TE_MIN or number > TE_MAX:
        return None
    return round(number, 1) if abs(number * 10 - round(number * 10)) < 1e-6 else number


def parse_fit_training_effect(value: Any) -> Optional[float]:
    """FIT-session kan levere TE som 0–5 eller som tidels heltall 0–50."""
    number = finite_number(value)
    if number is None:
        return None
    if 0.0 <= number <= TE_MAX:
        return parse_training_effect(number)
    if TE_MAX < number <= 50:
        return parse_training_effect(number / 10.0)
    return None


def first_present(*values: Any) -> Any:
    for value in values:
        if value is not None:
            return value
    return None


def extract_aerobic_training_effect(
    payload: dict[str, Any],
    *,
    allow_summary_training_effect: bool = False,
) -> Optional[float]:
    """Hent aerob Training Effect fra verifiserte Garmin-felt.

    Aktivitetslisten bruker ``aerobicTrainingEffect``.
    Activity-service summaryDTO utelater ofte det feltet og leverer i stedet
    ``trainingEffect`` sammen med separat ``anaerobicTrainingEffect``.
    Live-sammenligning 23. desember 2026 viste at summary ``trainingEffect``
    matcher lagret aerob TE, mens aktivitetslisten har ``aerobicTrainingEffect``.
    """
    aerobic = parse_training_effect(
        first_present(
            payload.get("aerobicTrainingEffect"),
            payload.get("aerobic_training_effect"),
            payload.get("total_training_effect"),
        )
    )
    if aerobic is not None:
        return aerobic
    if allow_summary_training_effect and payload.get("aerobicTrainingEffect") is None:
        return parse_training_effect(payload.get("trainingEffect"))
    return None


def extract_anaerobic_training_effect(payload: dict[str, Any]) -> Optional[float]:
    return parse_training_effect(
        first_present(
            payload.get("anaerobicTrainingEffect"),
            payload.get("anaerobic_training_effect"),
            payload.get("total_anaerobic_training_effect"),
        )
    )


def extract_explicit_epoc(payload: dict[str, Any]) -> Optional[float]:
    """EPOC lagres bare når feltnavnet er eksplisitt epoc/EPOC."""
    number = finite_number(
        first_present(
            payload.get("epoc"),
            payload.get("EPOC"),
            payload.get("explicit_epoc"),
        )
    )
    if number is None or number < 0:
        return None
    return number


def extract_garmin_training_load(payload: dict[str, Any]) -> Optional[float]:
    number = finite_number(
        first_present(
            payload.get("activityTrainingLoad"),
            payload.get("training_load"),
            payload.get("garmin_training_load"),
        )
    )
    if number is None or number < 0:
        return None
    return number


def should_replace_training_effect(existing: Optional[float], incoming: Optional[float]) -> bool:
    if incoming is None:
        return False
    if existing is None:
        return True
    return existing != incoming
