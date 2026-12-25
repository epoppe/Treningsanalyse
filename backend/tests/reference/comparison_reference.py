"""Uavhengig referanse for sammenligningsdifferanser.

comparison_time_gain = reference_time - comparison_time
reference_time_lead = competitor_time - reference_time
Bytte av rekkefølge inverterer fortegnet. Summen av segmentgevinster over
sammenhengende, ikke-overlappende segmenter er lik samlet tidsgevinst når
hvert segment bruker de samme interpolerte passeringstidene.
"""

from __future__ import annotations

from typing import Optional, Sequence


def comparison_time_gain(reference_time: Optional[float], comparison_time: Optional[float]) -> Optional[float]:
    if reference_time is None or comparison_time is None:
        return None
    return float(reference_time) - float(comparison_time)


def reference_time_lead(reference_time: Optional[float], competitor_time: Optional[float]) -> Optional[float]:
    if reference_time is None or competitor_time is None:
        return None
    return float(competitor_time) - float(reference_time)


def segment_gain_sum(gains: Sequence[Optional[float]]) -> Optional[float]:
    values = [float(value) for value in gains if value is not None]
    if not values:
        return None
    return float(sum(values))


def standardize_heart_rate(observed_hr: float, coefficient: float, observed_c: float, target_c: float) -> float:
    """Flytt puls fra observert temperatur til måltemperatur med additiv effekt."""
    return float(observed_hr) - float(coefficient) * (float(observed_c) - float(target_c))
