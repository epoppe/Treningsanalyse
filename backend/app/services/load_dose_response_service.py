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

MARGINAL_MIN_MEDIAN_SEPARATION_FRACTION = 0.05
MARGINAL_NEAR_ZERO_PP_PER_100_TSS = 0.25
MARGINAL_DIMINISHING_RATIO = 0.50
MARGINAL_LOO_MINIMUM_GROUP_SIZE = 2
MARGINAL_MIN_VALID_ITERATION_FRACTION = 0.80
MARGINAL_STABLE_PATTERN_PCT = 80.0
MARGINAL_MODERATE_PATTERN_PCT = 60.0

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

MARGINAL_LIMITATIONS = (
    "Vurderingen er observasjonell. Tre gruppemedianer gir begrenset informasjon om formen på en dose-respons-kurve. "
    "Stigningstallene er deskriptive forskjeller mellom observerte gruppemedianer per 100 ukentlige TSS, "
    "ikke en forventet fysiologisk effekt av å øke treningen. De ekstrapoleres ikke utenfor de observerte belastningsnivåene. "
    "Enkeltperioder kan påvirke resultatet. Gruppene kan være dominert av ulike årstider eller perioder, "
    "og tidligere formnivå, treningsinnhold, sykdom, skade, søvn og restitusjon kan påvirke fremgangen. "
    "Gruppene bygger på brukerens egen historikk. Sensitivitetsanalysen er ingen test av statistisk signifikans "
    "og ikke et konfidensintervall. Terskler for mønster og stabilitet er diagnostiske heuristikker, "
    "ikke kalibrerte grenser for optimal trening eller praktisk relevant effekt."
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


def block_identity(block: dict[str, Any]) -> Optional[str]:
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


_block_id = block_identity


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
        identity = block_identity(block)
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
        "marginal_response": _empty_marginal(reasons or ["INSUFFICIENT_DATA"], flags),
    }


def _empty_marginal(reasons: list[str], flags: list[str]) -> dict[str, Any]:
    return {
        "status": "INSUFFICIENT_DATA",
        "lower_to_middle_tss_delta": None,
        "middle_to_higher_tss_delta": None,
        "lower_to_middle_pp_per_100_tss": None,
        "middle_to_higher_pp_per_100_tss": None,
        "slope_change_pp_per_100_tss": None,
        "observed_pattern": "INSUFFICIENT_DATA",
        "pattern_stability": "INSUFFICIENT_DATA",
        "interpretation_available": False,
        "sensitivity": {
            "leave_one_out_total_count": 0,
            "leave_one_out_valid_count": 0,
            "leave_one_out_invalid_count": 0,
            "same_pattern_count": 0,
            "same_pattern_pct": None,
            "lower_slope_min": None,
            "lower_slope_max": None,
            "higher_slope_min": None,
            "higher_slope_max": None,
            "pattern_stability": "INSUFFICIENT_DATA",
        },
        "quality_flags": list(flags),
        "quality_reasons": list(reasons),
        "limitations": MARGINAL_LIMITATIONS,
    }


def classify_marginal_pattern(lower_slope: float, higher_slope: float) -> str:
    """Klassifiser deskriptivt mønster. Første stigningstall må være tydelig positivt før avtakende utbytte vurderes."""
    first = _finite_number(lower_slope)
    second = _finite_number(higher_slope)
    if first is None or second is None:
        return "INSUFFICIENT_DATA"
    if first <= MARGINAL_NEAR_ZERO_PP_PER_100_TSS:
        return "NO_CLEAR_PATTERN"
    if second < -MARGINAL_NEAR_ZERO_PP_PER_100_TSS:
        return "POSSIBLE_REVERSAL"
    if abs(second) <= MARGINAL_NEAR_ZERO_PP_PER_100_TSS:
        return "POSSIBLE_PLATEAU"
    if second > MARGINAL_NEAR_ZERO_PP_PER_100_TSS and second <= MARGINAL_DIMINISHING_RATIO * first:
        return "POSSIBLE_DIMINISHING_RETURNS"
    if second > MARGINAL_NEAR_ZERO_PP_PER_100_TSS:
        return "CONTINUED_POSITIVE_ASSOCIATION"
    return "NO_CLEAR_PATTERN"


def _group_medians(rows: list[dict[str, Any]]) -> Optional[tuple[float, float]]:
    if len(rows) < MARGINAL_LOO_MINIMUM_GROUP_SIZE:
        return None
    tss = _finite_number(median([row["tss"] for row in rows]))
    change = _finite_number(median([row["change"] for row in rows]))
    if tss is None or change is None:
        return None
    return tss, change


def _slopes_from_medians(
    lower_tss: float,
    middle_tss: float,
    higher_tss: float,
    lower_change: float,
    middle_change: float,
    higher_change: float,
) -> Optional[dict[str, float]]:
    values = [lower_tss, middle_tss, higher_tss, lower_change, middle_change, higher_change]
    if any(_finite_number(value) is None for value in values):
        return None
    lower_delta = middle_tss - lower_tss
    higher_delta = higher_tss - middle_tss
    if lower_delta <= 0 or higher_delta <= 0:
        return None
    minimum_separation = MARGINAL_MIN_MEDIAN_SEPARATION_FRACTION * middle_tss
    if lower_delta < minimum_separation or higher_delta < minimum_separation:
        return None
    lower_slope = (middle_change - lower_change) / lower_delta * 100.0
    higher_slope = (higher_change - middle_change) / higher_delta * 100.0
    if _finite_number(lower_slope) is None or _finite_number(higher_slope) is None:
        return None
    return {
        "lower_to_middle_tss_delta": lower_delta,
        "middle_to_higher_tss_delta": higher_delta,
        "lower_to_middle_pp_per_100_tss": lower_slope,
        "middle_to_higher_pp_per_100_tss": higher_slope,
        "slope_change_pp_per_100_tss": higher_slope - lower_slope,
    }


def _pattern_stability(valid_count: int, total_count: int, same_count: int) -> tuple[str, Optional[float]]:
    if total_count <= 0 or valid_count / total_count < MARGINAL_MIN_VALID_ITERATION_FRACTION:
        return "INSUFFICIENT_DATA", None if valid_count == 0 else 100.0 * same_count / valid_count
    same_pct = 100.0 * same_count / valid_count
    if same_pct >= MARGINAL_STABLE_PATTERN_PCT:
        return "STABLE", same_pct
    if same_pct >= MARGINAL_MODERATE_PATTERN_PCT:
        return "MODERATE", same_pct
    return "UNSTABLE", same_pct


def analyze_load_marginal_response(
    dose_response: dict[str, Any],
    grouped_rows: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Beskriv stigning mellom eksisterende gruppemedianer. Endrer ikke gruppene."""
    flags = list(dose_response.get("quality_flags") or [])
    if dose_response.get("status") != "VALID":
        return _empty_marginal(list(dose_response.get("quality_reasons") or ["INSUFFICIENT_DATA"]), flags)
    groups = {group.get("group_id"): group for group in dose_response.get("groups") or []}
    if set(groups) != set(GROUP_IDS):
        return _empty_marginal(["INSUFFICIENT_DATA"], flags)
    medians = []
    for group_id in GROUP_IDS:
        tss = _finite_number(groups[group_id].get("median_weekly_tss"))
        change = _finite_number(groups[group_id].get("median_speed_change_pct"))
        if tss is None or change is None:
            return _empty_marginal(["INSUFFICIENT_DATA"], flags)
        medians.append((tss, change))
    slopes = _slopes_from_medians(
        medians[0][0],
        medians[1][0],
        medians[2][0],
        medians[0][1],
        medians[1][1],
        medians[2][1],
    )
    reasons: list[str] = []
    if slopes is None:
        reasons.append("INSUFFICIENT_TSS_SEPARATION")
        if "INSUFFICIENT_TSS_SEPARATION" not in flags:
            flags.append("INSUFFICIENT_TSS_SEPARATION")
        empty = _empty_marginal(reasons, flags)
        empty["lower_to_middle_tss_delta"] = medians[1][0] - medians[0][0]
        empty["middle_to_higher_tss_delta"] = medians[2][0] - medians[1][0]
        return empty

    pattern = classify_marginal_pattern(
        slopes["lower_to_middle_pp_per_100_tss"],
        slopes["middle_to_higher_pp_per_100_tss"],
    )
    sensitivity = _marginal_sensitivity(grouped_rows or {}, pattern)
    stability = sensitivity["pattern_stability"]
    if stability == "UNSTABLE" and "UNSTABLE_DOSE_RESPONSE_PATTERN" not in flags:
        flags.append("UNSTABLE_DOSE_RESPONSE_PATTERN")
    if stability == "INSUFFICIENT_DATA" and "INCOMPLETE_SENSITIVITY_ANALYSIS" not in flags:
        flags.append("INCOMPLETE_SENSITIVITY_ANALYSIS")
    interpretation = (
        pattern != "INSUFFICIENT_DATA"
        and "LIMITED_LOAD_VARIATION" not in flags
        and stability in {"STABLE", "MODERATE"}
    )
    return {
        "status": "VALID",
        **slopes,
        "observed_pattern": pattern,
        "pattern_stability": stability,
        "interpretation_available": interpretation,
        "sensitivity": sensitivity,
        "quality_flags": flags,
        "quality_reasons": reasons,
        "limitations": MARGINAL_LIMITATIONS,
    }


def _marginal_sensitivity(
    grouped_rows: dict[str, list[dict[str, Any]]],
    original_pattern: str,
) -> dict[str, Any]:
    members: list[tuple[str, dict[str, Any]]] = []
    for group_id in GROUP_IDS:
        for row in grouped_rows.get(group_id) or []:
            members.append((group_id, row))
    total = len(members)
    valid_patterns: list[str] = []
    lower_slopes: list[float] = []
    higher_slopes: list[float] = []
    for removed_index in range(total):
        remaining = {group_id: [] for group_id in GROUP_IDS}
        for index, (group_id, row) in enumerate(members):
            if index != removed_index:
                remaining[group_id].append(row)
        medians = []
        usable = True
        for group_id in GROUP_IDS:
            summary = _group_medians(remaining[group_id])
            if summary is None:
                usable = False
                break
            medians.append(summary)
        if not usable:
            continue
        slopes = _slopes_from_medians(
            medians[0][0],
            medians[1][0],
            medians[2][0],
            medians[0][1],
            medians[1][1],
            medians[2][1],
        )
        if slopes is None:
            continue
        valid_patterns.append(
            classify_marginal_pattern(
                slopes["lower_to_middle_pp_per_100_tss"],
                slopes["middle_to_higher_pp_per_100_tss"],
            )
        )
        lower_slopes.append(slopes["lower_to_middle_pp_per_100_tss"])
        higher_slopes.append(slopes["middle_to_higher_pp_per_100_tss"])
    valid_count = len(valid_patterns)
    same_count = sum(1 for pattern in valid_patterns if pattern == original_pattern)
    stability, same_pct = _pattern_stability(valid_count, total, same_count)
    return {
        "leave_one_out_total_count": total,
        "leave_one_out_valid_count": valid_count,
        "leave_one_out_invalid_count": total - valid_count,
        "same_pattern_count": same_count,
        "same_pattern_pct": same_pct,
        "lower_slope_min": None if not lower_slopes else min(lower_slopes),
        "lower_slope_max": None if not lower_slopes else max(lower_slopes),
        "higher_slope_min": None if not higher_slopes else min(higher_slopes),
        "higher_slope_max": None if not higher_slopes else max(higher_slopes),
        "pattern_stability": stability,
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
        "marginal_response": analyze_load_marginal_response(
            {
                "status": "VALID",
                "groups": groups,
                "quality_flags": flags,
                "quality_reasons": [],
            },
            grouped,
        ),
    }
