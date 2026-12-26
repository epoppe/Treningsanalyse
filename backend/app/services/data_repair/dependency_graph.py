"""Avhengighetsstyrt rekalkuleringsplan. Gjenbruker eksisterende metrikk-graf."""

from __future__ import annotations

from typing import Iterable

from ...metrics.dependency_graph import dependents_of

LOAD_CHAIN = ("activity.tss", "daily.ctl", "daily.atl", "daily.tsb", "daily.acwr")
HEALTH_CHAIN = ("health.hrv_night", "health.sleep", "health.resting_hr", "health.stress", "health.body_battery")


def recalculation_plan(changed_inputs: Iterable[str]) -> dict[str, list[str]]:
    changed = set(changed_inputs)
    dependents = dependents_of(changed)
    metrics: list[str] = []
    if changed & {"duration", "average_heart_rate", "original_tss", "intensity_factor", "lactate_threshold_heart_rate", "activity.tss"}:
        metrics.extend(LOAD_CHAIN)
    if changed & set(HEALTH_CHAIN) or changed & {"hrv", "sleep", "resting_heart_rate"}:
        metrics.append("dashboard.snapshot")
    if "fit_series" in changed or dependents:
        metrics.extend(sorted(dependents))
    unique = list(dict.fromkeys(metrics))
    return {
        "changed_inputs": sorted(changed),
        "recalculate": unique,
        "from_date_rule": "last_validated_day_before_change_through_today",
    }
