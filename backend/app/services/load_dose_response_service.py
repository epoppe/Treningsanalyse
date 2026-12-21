"""Eksplorativ dose-respons for ukentlig TSS og fart ved samme puls.

Bruker bare ferdigberegnede analyseblokker. Leser ikke databasen, FIT-filer
eller aktivitetsdetaljer, og beregner ikke optimal treningsbelastning.
"""

from __future__ import annotations

import math
from statistics import median
from typing import Any, Optional

from .segment_hr_history_service import _percentile

DOSE_MINIMUM_BLOCKS = 9
DOSE_MINIMUM_GROUP_SIZE = 3
DOSE_MINIMUM_DISTINCT_LOADS = 3
DOSE_LIMITED_RELATIVE_RANGE = 0.15

GROUP_IDS = ("LOWER_LOAD", "MIDDLE_LOAD", "HIGHER_LOAD")

DOSE_METHOD = (
    "Gyldige 70-dagersblokker deles i tre grupper etter observert gjennomsnittlig ukentlig TSS. "
    "Grensene bestemmes bare av TSS, aldri av prestasjonsendringen, og like TSS-verdier holdes i samme gruppe. "
    "Blant inndelinger der hver gruppe har minst 3 blokker, velges den som gir minst forskjell i gruppestørrelse. "
    "Ved lik forskjell velges inndelingen nærmest like store grupper, deretter den laveste første grensen og så den laveste andre grensen. "
    "Median prosentvis fartsendring er det primære resultatet i hver gruppe. "
    "Kvartilene q1 og q3 bruker lineær interpolasjon med rang (n-1)*p, samme metode som segmenthistorikken. "
    "Forskjeller mellom grupper oppgis i prosentpoeng som differansen mellom medianene. "
    "Sensitiviteten beregnes ved å fjerne én blokk om gangen innenfor gruppen, med uendrede gruppegrenser. "
    "Analysen beregner ikke optimal treningsbelastning."
)

DOSE_LIMITATIONS = (
    "Analysen er eksplorativ og beskriver historiske forskjeller mellom egne belastningsnivåer. "
    "Positiv fartsendring er ikke automatisk praktisk eller statistisk betydningsfull fremgang. "
    "Leave-one-out-intervallet er en følsomhetsanalyse, ikke et statistisk konfidensintervall. "
    "Resultatene kan påvirkes av treningsinnhold, tidligere formnivå, restitusjon, sesong og tilfeldige variasjoner. "
    "Analysen dokumenterer ikke hvilken treningsbelastning som er optimal."
)


def _finite_number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _block_id(block: dict[str, Any]) -> Optional[str]:
    start = block.get("start_date")
    end = block.get("end_date")
    if start and end:
        return "|".join(
            [
                str(start),
                str(end),
                str(block.get("load_start") or ""),
                str(block.get("load_end") or ""),
            ]
        )
    if block.get("block_index") is not None:
        return f"index:{block['block_index']}"
    return None


def _sign(value: float) -> int:
    if value > 0:
        return 1
    if value < 0:
        return -1
    return 0


def _usable_blocks(blocks: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Behold endelige, ikke-negative TSS-verdier og endelig fartsendring. TSS 0 er gyldig."""
    chosen: dict[str, dict[str, Any]] = {}
    anonymous: list[dict[str, Any]] = []
    for block in blocks or []:
        tss = _finite_number(block.get("average_weekly_tss"))
        change = _finite_number(block.get("speed_change_pct"))
        if tss is None or change is None or tss < 0:
            continue
        identity = _block_id(block)
        row = {"id": identity, "tss": tss, "change": change}
        if identity is None:
            anonymous.append(row)
            continue
        if identity not in chosen:
            chosen[identity] = row
    usable = list(chosen.values()) + anonymous
    usable.sort(key=lambda row: (row["tss"], row["id"] or ""))
    return usable


def _limited_variation(tss_values: list[float]) -> bool:
    if len(tss_values) < 2:
        return False
    span = max(tss_values) - min(tss_values)
    mid = float(median(tss_values))
    reference = mid if mid > 0 else max(tss_values)
    if reference <= 0:
        return True
    return (span / reference) < DOSE_LIMITED_RELATIVE_RANGE


def _choose_cuts(usable: list[dict[str, Any]]) -> Optional[tuple[float, float]]:
    """Velg to TSS-grenser mellom ulike observerte verdier. Like verdier splittes ikke."""
    uniques: list[dict[str, float]] = []
    for row in usable:
        if not uniques or uniques[-1]["tss"] != row["tss"]:
            uniques.append({"tss": row["tss"], "count": 1})
        else:
            uniques[-1]["count"] += 1
    if len(uniques) < DOSE_MINIMUM_DISTINCT_LOADS:
        return None
    prefix: list[int] = []
    running = 0
    for item in uniques:
        running += int(item["count"])
        prefix.append(running)
    total = len(usable)
    best: Optional[tuple[tuple[float, float, float, int, int], float, float]] = None
    for first in range(len(uniques) - 2):
        for second in range(first + 1, len(uniques) - 1):
            lower = prefix[first]
            middle = prefix[second] - prefix[first]
            higher = total - prefix[second]
            if min(lower, middle, higher) < DOSE_MINIMUM_GROUP_SIZE:
                continue
            sizes = (lower, middle, higher)
            imbalance = max(sizes) - min(sizes)
            target = total / 3
            deviation = sum(abs(size - target) for size in sizes)
            cut_distance = abs(lower - total / 3) + abs(lower + middle - 2 * total / 3)
            key = (imbalance, deviation, cut_distance, first, second)
            candidate = (key, float(uniques[first]["tss"]), float(uniques[second]["tss"]))
            if best is None or candidate[0] < best[0]:
                best = candidate
    if best is None:
        return None
    return best[1], best[2]


def _group_summary(group_id: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    tss_values = [row["tss"] for row in rows]
    changes = [row["change"] for row in rows]
    improved = sum(1 for value in changes if value > 0)
    unchanged = sum(1 for value in changes if value == 0)
    declined = sum(1 for value in changes if value < 0)
    original_median = float(median(changes))
    leave_one_out: list[float] = []
    if len(changes) >= 2:
        for index in range(len(changes)):
            remaining = changes[:index] + changes[index + 1 :]
            leave_one_out.append(float(median(remaining)))
    direction_stable = bool(leave_one_out) and all(
        _sign(value) == _sign(original_median) for value in leave_one_out
    )
    return {
        "group_id": group_id,
        "block_count": len(rows),
        "min_weekly_tss": min(tss_values),
        "max_weekly_tss": max(tss_values),
        "median_weekly_tss": float(median(tss_values)),
        "median_speed_change_pct": original_median,
        "mean_speed_change_pct": sum(changes) / len(changes),
        "q1_speed_change_pct": _percentile(changes, 0.25),
        "q3_speed_change_pct": _percentile(changes, 0.75),
        "min_speed_change_pct": min(changes),
        "max_speed_change_pct": max(changes),
        "improved_block_count": improved,
        "unchanged_block_count": unchanged,
        "declined_block_count": declined,
        "improvement_rate_pct": 100.0 * improved / len(changes),
        "block_ids": [row["id"] for row in rows if row["id"] is not None],
        "leave_one_out_median_min_pct": None if not leave_one_out else min(leave_one_out),
        "leave_one_out_median_max_pct": None if not leave_one_out else max(leave_one_out),
        "median_direction_stable": direction_stable,
    }


def _empty_result(
    valid_block_count: int,
    reasons: list[str],
    flags: list[str],
) -> dict[str, Any]:
    return {
        "status": "INSUFFICIENT_DATA",
        "method": DOSE_METHOD,
        "valid_block_count": valid_block_count,
        "minimum_block_count": DOSE_MINIMUM_BLOCKS,
        "minimum_group_size": DOSE_MINIMUM_GROUP_SIZE,
        "groups": [],
        "comparisons": {
            "middle_minus_lower_pp": None,
            "higher_minus_middle_pp": None,
            "higher_minus_lower_pp": None,
        },
        "quality_reasons": reasons,
        "quality_flags": flags,
        "limitations": DOSE_LIMITATIONS,
    }


def analyze_load_dose_response(valid_blocks: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Del ferdigberegnede blokker i personlige TSS-grupper og oppsummer fartsendringen."""
    usable = _usable_blocks(valid_blocks)
    tss_values = [row["tss"] for row in usable]
    reasons: list[str] = []
    flags: list[str] = []
    if len(usable) < DOSE_MINIMUM_BLOCKS:
        reasons.append("INSUFFICIENT_BLOCKS")
    if len(set(tss_values)) < DOSE_MINIMUM_DISTINCT_LOADS:
        reasons.append("INSUFFICIENT_DISTINCT_LOAD_LEVELS")
    if _limited_variation(tss_values):
        flags.append("LIMITED_LOAD_VARIATION")
    cuts = None if reasons else _choose_cuts(usable)
    if not reasons and cuts is None:
        reasons.append("INSUFFICIENT_BLOCKS_PER_GROUP")
    if reasons or cuts is None:
        return _empty_result(len(usable), reasons or ["INSUFFICIENT_DATA"], flags)

    lower_cut, middle_cut = cuts
    grouped = {
        "LOWER_LOAD": [row for row in usable if row["tss"] <= lower_cut],
        "MIDDLE_LOAD": [row for row in usable if lower_cut < row["tss"] <= middle_cut],
        "HIGHER_LOAD": [row for row in usable if row["tss"] > middle_cut],
    }
    groups = [_group_summary(group_id, grouped[group_id]) for group_id in GROUP_IDS]
    if any(group["block_count"] < DOSE_MINIMUM_GROUP_SIZE for group in groups):
        return _empty_result(len(usable), ["INSUFFICIENT_BLOCKS_PER_GROUP"], flags)
    if any(group["block_count"] == DOSE_MINIMUM_GROUP_SIZE for group in groups):
        flags.append("SMALL_GROUP_SIZE")
    if any(group["median_direction_stable"] is False for group in groups):
        flags.append("UNSTABLE_GROUP_MEDIAN")
    medians = {group["group_id"]: group["median_speed_change_pct"] for group in groups}
    return {
        "status": "VALID",
        "method": DOSE_METHOD,
        "valid_block_count": len(usable),
        "minimum_block_count": DOSE_MINIMUM_BLOCKS,
        "minimum_group_size": DOSE_MINIMUM_GROUP_SIZE,
        "groups": groups,
        "comparisons": {
            "middle_minus_lower_pp": medians["MIDDLE_LOAD"] - medians["LOWER_LOAD"],
            "higher_minus_middle_pp": medians["HIGHER_LOAD"] - medians["MIDDLE_LOAD"],
            "higher_minus_lower_pp": medians["HIGHER_LOAD"] - medians["LOWER_LOAD"],
        },
        "quality_reasons": [],
        "quality_flags": flags,
        "limitations": DOSE_LIMITATIONS,
    }
