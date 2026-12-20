"""Vinduer på den felles TSS-serien. Ukjent belastning er ikke en hviledag."""

from statistics import mean, pstdev
from typing import Sequence


def complete_sum(values: Sequence[float | None]) -> float | None:
    if not values or None in values:
        return None
    return sum(values)


def load_ratio_7_28(values: Sequence[float | None]) -> float | None:
    """Koblet ACWR: siste 7 døgn / gjennomsnittsuke siste 28 døgn."""
    if len(values) < 28:
        return None
    total = complete_sum(values[-28:])
    return sum(values[-7:]) / (total / 4) if total else None


def foster(values: Sequence[float | None]) -> tuple[float | None, float | None, float | None]:
    """Returner monotoni, strain og populasjonsavvik uten mellomavrunding."""
    total = complete_sum(values)
    if total is None or len(values) < 3:
        return None, None, None
    std = pstdev(values)
    if not std:
        return None, None, 0.0
    monotony = mean(values) / std
    return round(monotony, 2), round(total * monotony, 1), round(std, 2)
