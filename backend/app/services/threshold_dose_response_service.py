"""Eksplorativ dose-respons for antall terskeløkter og fart ved samme puls.

Bruker bare ferdigberegnede terskelblokker. Leser ikke databasen, FIT-filer
eller aktivitetsdetaljer, klassifiserer ikke på nytt og beregner ikke
optimal terskelfrekvens.
"""

from __future__ import annotations

from statistics import median
from typing import Any, Optional

from .load_dose_response_service import _block_id, _finite_number, _sign
from .segment_hr_history_service import _percentile

THRESHOLD_MINIMUM_BLOCKS = 3
THRESHOLD_MINIMUM_COMPARISON_GROUP_SIZE = 3
THRESHOLD_LOAD_WEEKS = 4
THRESHOLD_SINGLE_OBSERVATION_COUNT = 1
THRESHOLD_VERY_LIMITED_COUNT = 2
THRESHOLD_LIMITED_MAX_COUNT = 4

GROUP_ZERO = "ZERO"
GROUP_ONE_TO_TWO = "ONE_TO_TWO"
GROUP_THREE_TO_FOUR = "THREE_TO_FOUR"
GROUP_FIVE_TO_SIX = "FIVE_TO_SIX"
GROUP_SEVEN_TO_EIGHT = "SEVEN_TO_EIGHT"
GROUP_NINE_OR_MORE = "NINE_OR_MORE"

ZERO_MIN_SESSIONS = 0
ZERO_MAX_SESSIONS = 0
ONE_TO_TWO_MIN_SESSIONS = 1
ONE_TO_TWO_MAX_SESSIONS = 2
THREE_TO_FOUR_MIN_SESSIONS = 3
THREE_TO_FOUR_MAX_SESSIONS = 4
FIVE_TO_SIX_MIN_SESSIONS = 5
FIVE_TO_SIX_MAX_SESSIONS = 6
SEVEN_TO_EIGHT_MIN_SESSIONS = 7
SEVEN_TO_EIGHT_MAX_SESSIONS = 8
NINE_OR_MORE_MIN_SESSIONS = 9

GROUP_BOUNDS = (
    (GROUP_ZERO, ZERO_MIN_SESSIONS, ZERO_MAX_SESSIONS),
    (GROUP_ONE_TO_TWO, ONE_TO_TWO_MIN_SESSIONS, ONE_TO_TWO_MAX_SESSIONS),
    (GROUP_THREE_TO_FOUR, THREE_TO_FOUR_MIN_SESSIONS, THREE_TO_FOUR_MAX_SESSIONS),
    (GROUP_FIVE_TO_SIX, FIVE_TO_SIX_MIN_SESSIONS, FIVE_TO_SIX_MAX_SESSIONS),
    (GROUP_SEVEN_TO_EIGHT, SEVEN_TO_EIGHT_MIN_SESSIONS, SEVEN_TO_EIGHT_MAX_SESSIONS),
    (GROUP_NINE_OR_MORE, NINE_OR_MORE_MIN_SESSIONS, None),
)
GROUP_IDS = tuple(group_id for group_id, _minimum, _maximum in GROUP_BOUNDS)

DOSE_METHOD = (
    "Gyldige terskelblokker grupperes etter antall identifiserte terskeløkter i den samme 28-dagers belastningsperioden. "
    "Gruppegrensene er faste: 0, 1–2, 3–4, 5–6, 7–8 og 9 eller flere økter. "
    "Grensene tilpasses ikke observert prestasjonsendring, og grupper slås ikke sammen etter resultat. "
    "Faktisk antall økter er den primære eksponeringsvariabelen. Ukentlig frekvens er antall økter delt på fire. "
    "Median prosentvis fartsendring er det primære resultatet i hver gruppe. "
    "Kvartilene q1 og q3 bruker lineær interpolasjon med rang (n-1)*p, samme metode som segmenthistorikken. "
    "Tilgrensende grupper sammenlignes bare når begge har minst 3 gyldige blokker. "
    "En tom mellomliggende gruppe hoppes ikke over. "
    "Sensitiviteten beregnes for grupper med minst 3 blokker ved å fjerne én blokk om gangen, med uendrede gruppegrenser. "
    "Analysen beregner ikke optimal terskelfrekvens."
)

DOSE_LIMITATIONS = (
    "Analysen er eksplorativ og beskriver historiske forskjeller mellom egne frekvensgrupper. "
    "Flere terskeløkter kan også innebære høyere samlet treningsbelastning, så analysen isolerer ikke effekten av terskeltreningen. "
    "Antall terskeløkter sier ikke hvor lenge hver økt varte eller hvor mye tid som faktisk ble tilbrakt ved terskelintensitet. "
    "Ingen identifiserte terskeløkter er ikke alltid dokumentert fravær når deler av treningen mangler klassifisering. "
    "Leave-one-out-intervallet er en følsomhetsanalyse, ikke et statistisk konfidensintervall. "
    "Sammenlignbare grupper betyr bare at den operative minimumsgrensen er oppfylt, ikke statistisk signifikans, kausalitet eller høy evidens. "
    "Analysen rangerer ikke grupper og gir ingen treningsanbefaling."
)


def threshold_frequency_group(session_count: int) -> Optional[str]:
    """Plasser et helt, ikke-negativt antall terskeløkter i den faste gruppen."""
    if isinstance(session_count, bool) or not isinstance(session_count, int) or session_count < 0:
        return None
    for group_id, minimum, maximum in GROUP_BOUNDS:
        if session_count >= minimum and (maximum is None or session_count <= maximum):
            return group_id
    return None


def _session_count(value: Any) -> Optional[int]:
    number = _finite_number(value)
    if number is None or number < 0 or not float(number).is_integer():
        return None
    return int(number)


def _data_quality(block_count: int) -> str:
    if block_count <= 0:
        return "NO_DATA"
    if block_count == THRESHOLD_SINGLE_OBSERVATION_COUNT:
        return "SINGLE_OBSERVATION"
    if block_count == THRESHOLD_VERY_LIMITED_COUNT:
        return "VERY_LIMITED"
    if block_count <= THRESHOLD_LIMITED_MAX_COUNT:
        return "LIMITED"
    return "MORE_OBSERVATIONS"


def _unknown_count(block: dict[str, Any]) -> Optional[int]:
    value = block.get("unknown_running_activity_count")
    if isinstance(value, bool) or value is None:
        return None
    try:
        count = int(value)
    except (TypeError, ValueError):
        return None
    if count < 0 or float(value) != count:
        return None
    return count


def _usable_blocks(blocks: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Behold gyldige terskelblokker med endelig øktantall, TSS og fartsendring."""
    chosen: dict[str, dict[str, Any]] = {}
    anonymous: list[dict[str, Any]] = []
    for block in blocks or []:
        if block.get("threshold_valid") is not True:
            continue
        count = _session_count(block.get("threshold_session_count"))
        change = _finite_number(block.get("speed_change_pct"))
        tss = _finite_number(block.get("average_weekly_tss"))
        if count is None or change is None or tss is None or tss < 0:
            continue
        group_id = threshold_frequency_group(count)
        if group_id is None:
            continue
        identity = _block_id(block)
        coverage = _finite_number(block.get("classification_coverage_pct"))
        row = {
            "id": identity,
            "count": count,
            "change": change,
            "tss": tss,
            "coverage": coverage,
            "unknown": _unknown_count(block),
            "group_id": group_id,
        }
        if identity is None:
            anonymous.append(row)
            continue
        if identity not in chosen:
            chosen[identity] = row
    usable = list(chosen.values()) + anonymous
    usable.sort(key=lambda row: (row["count"], row["id"] or ""))
    return usable


def _empty_group(group_id: str, minimum: int, maximum: Optional[int]) -> dict[str, Any]:
    return {
        "group_id": group_id,
        "min_session_count": minimum,
        "max_session_count": maximum,
        "block_count": 0,
        "median_threshold_session_count": None,
        "median_threshold_sessions_per_week": None,
        "median_weekly_tss": None,
        "median_speed_change_pct": None,
        "mean_speed_change_pct": None,
        "q1_speed_change_pct": None,
        "q3_speed_change_pct": None,
        "min_speed_change_pct": None,
        "max_speed_change_pct": None,
        "improved_block_count": 0,
        "unchanged_block_count": 0,
        "declined_block_count": 0,
        "improvement_rate_pct": None,
        "median_classification_coverage_pct": None,
        "fully_classified_block_count": 0,
        "partially_classified_block_count": 0,
        "unknown_running_activity_count": 0,
        "block_ids": [],
        "data_quality": "NO_DATA",
        "quality_flags": [],
        "leave_one_out_median_min_pct": None,
        "leave_one_out_median_max_pct": None,
        "median_direction_stable": None,
    }


def _classification_counts(rows: list[dict[str, Any]]) -> tuple[int, int, int]:
    fully = 0
    partial = 0
    unknown_total = 0
    for row in rows:
        unknown = row["unknown"]
        if unknown is None:
            continue
        unknown_total += unknown
        if unknown == 0:
            fully += 1
        else:
            partial += 1
    return fully, partial, unknown_total


def _group_summary(group_id: str, minimum: int, maximum: Optional[int], rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return _empty_group(group_id, minimum, maximum)
    counts = [row["count"] for row in rows]
    changes = [row["change"] for row in rows]
    tss_values = [row["tss"] for row in rows]
    coverages = [row["coverage"] for row in rows if row["coverage"] is not None]
    improved = sum(1 for value in changes if value > 0)
    unchanged = sum(1 for value in changes if value == 0)
    declined = sum(1 for value in changes if value < 0)
    original_median = float(median(changes))
    median_count = float(median(counts))
    fully, partial, unknown_total = _classification_counts(rows)
    quality = _data_quality(len(rows))
    flags: list[str] = []
    if quality in {"SINGLE_OBSERVATION", "VERY_LIMITED", "LIMITED"}:
        flags.append(quality)
    leave_one_out: list[float] = []
    direction_stable: Optional[bool] = None
    if len(changes) >= THRESHOLD_MINIMUM_COMPARISON_GROUP_SIZE:
        for index in range(len(changes)):
            remaining = changes[:index] + changes[index + 1 :]
            leave_one_out.append(float(median(remaining)))
        direction_stable = all(_sign(value) == _sign(original_median) for value in leave_one_out)
        if direction_stable is False:
            flags.append("UNSTABLE_GROUP_MEDIAN")
    if group_id == GROUP_ZERO and unknown_total > 0:
        flags.append("ZERO_THRESHOLD_WITH_UNKNOWN_ACTIVITIES")
    show_spread = len(changes) >= THRESHOLD_VERY_LIMITED_COUNT
    return {
        "group_id": group_id,
        "min_session_count": minimum,
        "max_session_count": maximum,
        "block_count": len(rows),
        "median_threshold_session_count": median_count,
        "median_threshold_sessions_per_week": median_count / THRESHOLD_LOAD_WEEKS,
        "median_weekly_tss": float(median(tss_values)),
        "median_speed_change_pct": original_median,
        "mean_speed_change_pct": sum(changes) / len(changes),
        "q1_speed_change_pct": _percentile(changes, 0.25) if show_spread else None,
        "q3_speed_change_pct": _percentile(changes, 0.75) if show_spread else None,
        "min_speed_change_pct": min(changes) if show_spread else None,
        "max_speed_change_pct": max(changes) if show_spread else None,
        "improved_block_count": improved,
        "unchanged_block_count": unchanged,
        "declined_block_count": declined,
        "improvement_rate_pct": 100.0 * improved / len(changes),
        "median_classification_coverage_pct": None if not coverages else float(median(coverages)),
        "fully_classified_block_count": fully,
        "partially_classified_block_count": partial,
        "unknown_running_activity_count": unknown_total,
        "block_ids": [row["id"] for row in rows if row["id"] is not None],
        "data_quality": quality,
        "quality_flags": flags,
        "leave_one_out_median_min_pct": None if not leave_one_out else min(leave_one_out),
        "leave_one_out_median_max_pct": None if not leave_one_out else max(leave_one_out),
        "median_direction_stable": direction_stable,
    }


def _comparisons(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    comparisons: list[dict[str, Any]] = []
    for index in range(len(groups) - 1):
        left = groups[index]
        right = groups[index + 1]
        available = (
            left["block_count"] >= THRESHOLD_MINIMUM_COMPARISON_GROUP_SIZE
            and right["block_count"] >= THRESHOLD_MINIMUM_COMPARISON_GROUP_SIZE
        )
        if not available:
            continue
        flags: list[str] = []
        if left["median_direction_stable"] is False or right["median_direction_stable"] is False:
            flags.append("UNSTABLE_GROUP_MEDIAN")
        comparisons.append(
            {
                "from_group": left["group_id"],
                "to_group": right["group_id"],
                "median_session_count_difference": right["median_threshold_session_count"] - left["median_threshold_session_count"],
                "median_speed_change_difference_pp": right["median_speed_change_pct"] - left["median_speed_change_pct"],
                "median_weekly_tss_difference": right["median_weekly_tss"] - left["median_weekly_tss"],
                "comparison_available": True,
                "quality_flags": flags,
            }
        )
    return comparisons


def analyze_threshold_dose_response(valid_blocks: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Grupper ferdigberegnede terskelblokker etter fast øktfrekvens og oppsummer fartsendringen."""
    usable = _usable_blocks(valid_blocks)
    grouped = {group_id: [] for group_id in GROUP_IDS}
    for row in usable:
        grouped[row["group_id"]].append(row)
    groups = [
        _group_summary(group_id, minimum, maximum, grouped[group_id])
        for group_id, minimum, maximum in GROUP_BOUNDS
    ]
    comparisons = _comparisons(groups)
    populated = sum(1 for group in groups if group["block_count"] > 0)
    comparable = sum(1 for group in groups if group["block_count"] >= THRESHOLD_MINIMUM_COMPARISON_GROUP_SIZE)
    reasons: list[str] = []
    flags: list[str] = []
    for group in groups:
        for flag in group["quality_flags"]:
            if flag not in flags:
                flags.append(flag)
    if len(usable) < THRESHOLD_MINIMUM_BLOCKS:
        status = "INSUFFICIENT_DATA"
        reasons.append("INSUFFICIENT_BLOCKS")
    elif comparisons:
        status = "COMPARABLE_GROUPS"
    else:
        status = "DESCRIPTIVE_ONLY"
        reasons.append("NO_COMPARABLE_ADJACENT_GROUPS")
    return {
        "status": status,
        "method": DOSE_METHOD,
        "exposure_unit": "threshold_sessions_per_28_days",
        "valid_block_count": len(usable),
        "minimum_comparison_group_size": THRESHOLD_MINIMUM_COMPARISON_GROUP_SIZE,
        "populated_group_count": populated,
        "comparable_group_count": comparable,
        "groups": groups,
        "comparisons": comparisons,
        "quality_flags": flags,
        "quality_reasons": reasons,
        "limitations": DOSE_LIMITATIONS,
    }
