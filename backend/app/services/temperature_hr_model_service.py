"""Diagnostisk modell for temperatur og puls ved standardisert løpsfart.

Tjenesten leser lagrede segmentobservasjoner. Den skriver ikke, leser ikke FIT,
kaller ikke Garmin og korrigerer ikke puls.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from statistics import median
from typing import Any, Optional

from sqlalchemy.orm import Session

from .comparable_session_service import format_pace_min_per_km
from .segment_hr_history_service import _percentile
from .segment_hr_trend_service import TARGET_SPEEDS_KMH, _kmh_to_mps, _mad, load_segment_observations
from .steady_running_segment_service import ALGORITHM_VERSION
from .temperature_quality import (
    FLAG_LARGE_SOURCE_DIFFERENCE,
    SOURCE_EXTERNAL_WEATHER,
    SOURCE_FIT_RECORDED,
    finite_temperature,
    summarize_temperature,
)

ALLOWED_MODEL_MONTHS = (12, 24, 36)
DEFAULT_MODEL_MONTHS = 24
MODEL_VERSION = "temperature-hr-v2"
MAX_SPEED_DIFF_KMH = 0.15
MAX_GRADE_DIFF_PCT = 0.3
MAX_PAIR_DAYS = 42
SENSITIVITY_PAIR_DAYS = 21
MIN_TEMPERATURE_DELTA_C = 5.0
MIN_PAIRS_LOW = 5
MIN_PAIRS_MODERATE = 10
MIN_PAIRS_GOOD = 20
BOOTSTRAP_SAMPLES = 1000
BOOTSTRAP_SEED = 20261220
BOOTSTRAP_MIN_PAIRS = 10
HIGH_COEFFICIENT_MAD = 0.40
LIMITED_TEMPERATURE_SPAN_C = 8.0
SEASON_SHARE_LIMIT = 0.80
WARM_LATER_SHARE_LIMIT = 0.80
SENSITIVITY_COEFFICIENT_DELTA = 0.30
ELIGIBLE_SOURCES = (SOURCE_EXTERNAL_WEATHER, SOURCE_FIT_RECORDED)

METHOD = (
    "Hver aktivitet gir én observasjon per standardisert hastighet. "
    "Modellen pares bare innenfor samme hastighet og samme temperaturkilde. "
    "Matchingen maksimerer antall unike par, og velger deretter minst forskjell i fart, "
    "stigning, tidsavstand og segmentvarighet. En paret aktivitet kan byttes mot en uparet "
    "aktivitet når antallet par er uendret og kostnaden blir lavere. Puls inngår ikke i matchingen. "
    "Temperaturkoeffisienten er medianen av parvise forskjeller i puls delt på forskjell i temperatur, "
    "regnet fra den kaldeste til den varmeste aktiviteten i paret."
)
LIMITATIONS = (
    "Modellen er diagnostisk. Den korrigerer ikke puls, historiske grafer eller anbefalinger. "
    "Sammenlignbare par reduserer forskjeller i fart, stigning og tid, men isolerer ikke temperaturens årsakseffekt. "
    "Sesong, treningsutvikling og dagsform kan fortsatt påvirke resultatet. "
    "Bootstrap-intervallet gjelder de valgte parene og den valgte matchingen, ikke en fysiologisk årsak. "
    "FIT-temperatur er registrert temperatur og skal ikke leses som sikker utetemperatur."
)


def model_bounds(day: date, months: int) -> dict[str, date]:
    end = day - timedelta(days=1)
    start = _add_months(day, -months)
    return {"start": start, "end": end}


def _add_months(day: date, delta: int) -> date:
    month_index = day.year * 12 + (day.month - 1) + delta
    year, month = divmod(month_index, 12)
    month += 1
    if month == 2:
        leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
        last = 29 if leap else 28
    elif month in {4, 6, 9, 11}:
        last = 30
    else:
        last = 31
    return date(year, month, min(day.day, last))


def _season(day: date) -> str:
    if day.month in {12, 1, 2}:
        return "vinter"
    if day.month in {3, 4, 5}:
        return "vår"
    if day.month in {6, 7, 8}:
        return "sommer"
    return "høst"


def _eligible(observation: dict[str, Any], source: str) -> bool:
    temperature = finite_temperature(observation.get("temperature"))
    if temperature is None:
        return False
    if observation.get("temperature_source") != source:
        return False
    flags = observation.get("temperature_flags") or []
    if FLAG_LARGE_SOURCE_DIFFERENCE in flags:
        return False
    return True


def _candidate_pairs(rows: list[dict[str, Any]], max_days: int) -> list[dict[str, Any]]:
    ordered = sorted(rows, key=lambda row: (row["local_day"], row["activity_id"]))
    pairs = []
    for index, left in enumerate(ordered):
        for right in ordered[index + 1 :]:
            days = (right["local_day"] - left["local_day"]).days
            if days > max_days:
                break
            speed_diff = abs(float(left["speed_kmh"]) - float(right["speed_kmh"]))
            grade_diff = abs(float(left["grade"]) - float(right["grade"]))
            temp_diff = abs(float(left["temperature"]) - float(right["temperature"]))
            if speed_diff > MAX_SPEED_DIFF_KMH + 1e-12:
                continue
            if grade_diff > MAX_GRADE_DIFF_PCT + 1e-12:
                continue
            if temp_diff + 1e-12 < MIN_TEMPERATURE_DELTA_C:
                continue
            duration_left = float(left.get("duration") or 0.0)
            duration_right = float(right.get("duration") or 0.0)
            duration_base = max(duration_left, duration_right, 1.0)
            pairs.append(
                {
                    "left": left,
                    "right": right,
                    "speed_diff": speed_diff,
                    "grade_diff": grade_diff,
                    "days": days,
                    "duration_diff": abs(duration_left - duration_right) / duration_base,
                    "temperature_delta": temp_diff,
                }
            )
    return pairs


def _edge_cost(pair: dict[str, Any]) -> tuple[float, float, int, float, str, str]:
    left_id = pair["left"]["activity_id"]
    right_id = pair["right"]["activity_id"]
    first, second = sorted((left_id, right_id))
    return (pair["speed_diff"], pair["grade_diff"], pair["days"], pair["duration_diff"], first, second)


def _maximum_matching(node_count: int, adjacency: list[list[int]]) -> list[int]:
    """Edmonds matching. Naboer besøkes i sortert rekkefølge, så resultatet er deterministisk."""
    mate = [-1] * node_count
    parent = [-1] * node_count
    base = list(range(node_count))

    def least_common_ancestor(left: int, right: int) -> int:
        seen = [False] * node_count
        while True:
            left = base[left]
            seen[left] = True
            if mate[left] == -1:
                break
            left = parent[mate[left]]
        while True:
            right = base[right]
            if seen[right]:
                return right
            right = parent[mate[right]]

    def mark_path(vertex: int, root_base: int, child: int, blossom: list[bool]) -> None:
        while base[vertex] != root_base:
            blossom[base[vertex]] = True
            blossom[base[mate[vertex]]] = True
            parent[vertex] = child
            child = mate[vertex]
            vertex = parent[mate[vertex]]

    def find_path(root: int) -> int:
        used = [False] * node_count
        parent[:] = [-1] * node_count
        base[:] = list(range(node_count))
        queue = [root]
        used[root] = True
        head = 0
        while head < len(queue):
            vertex = queue[head]
            head += 1
            for neighbor in adjacency[vertex]:
                if base[vertex] == base[neighbor] or mate[vertex] == neighbor:
                    continue
                if neighbor == root or (mate[neighbor] != -1 and parent[mate[neighbor]] != -1):
                    blossom = [False] * node_count
                    root_base = least_common_ancestor(vertex, neighbor)
                    mark_path(vertex, root_base, neighbor, blossom)
                    mark_path(neighbor, root_base, vertex, blossom)
                    for index in range(node_count):
                        if blossom[base[index]]:
                            base[index] = root_base
                            if not used[index]:
                                used[index] = True
                                queue.append(index)
                elif parent[neighbor] == -1:
                    parent[neighbor] = vertex
                    if mate[neighbor] == -1:
                        return neighbor
                    matched = mate[neighbor]
                    if not used[matched]:
                        used[matched] = True
                        queue.append(matched)
        return -1

    for root in range(node_count):
        if mate[root] != -1:
            continue
        finish = find_path(root)
        if finish == -1:
            continue
        vertex = finish
        while vertex != -1:
            previous = parent[vertex]
            matched = mate[previous]
            mate[vertex] = previous
            mate[previous] = vertex
            vertex = matched
    return mate


def match_activity_pairs(rows: list[dict[str, Any]], max_days: int = MAX_PAIR_DAYS) -> list[dict[str, Any]]:
    """Par aktiviteter uten gjenbruk. Puls brukes ikke i utvalget."""
    candidates = _candidate_pairs(rows, max_days)
    if not candidates:
        return []
    activity_ids = sorted({row["activity_id"] for row in rows})
    index_by_id = {activity_id: index for index, activity_id in enumerate(activity_ids)}
    adjacency = [[] for _ in activity_ids]
    edge_pairs: dict[tuple[int, int], dict[str, Any]] = {}
    for pair in candidates:
        left = index_by_id[pair["left"]["activity_id"]]
        right = index_by_id[pair["right"]["activity_id"]]
        key = (left, right) if left < right else (right, left)
        edge_pairs[key] = pair
        adjacency[left].append(right)
        adjacency[right].append(left)
    for neighbors in adjacency:
        neighbors.sort()

    mate = _maximum_matching(len(activity_ids), adjacency)
    matched_keys = []
    for index, partner in enumerate(mate):
        if partner > index:
            matched_keys.append((index, partner))

    def total_cost(keys: list[tuple[int, int]]) -> tuple:
        costs = [_edge_cost(edge_pairs[key])[:4] for key in keys]
        return (
            round(sum(item[0] for item in costs), 9),
            round(sum(item[1] for item in costs), 9),
            sum(item[2] for item in costs),
            round(sum(item[3] for item in costs), 9),
        )

    improved = True
    while improved:
        improved = False
        current = total_cost(matched_keys)
        for left_index in range(len(matched_keys)):
            for right_index in range(left_index + 1, len(matched_keys)):
                a, b = matched_keys[left_index]
                c, d = matched_keys[right_index]
                for first, second in (((a, c), (b, d)), ((a, d), (b, c))):
                    key_one = (min(first), max(first))
                    key_two = (min(second), max(second))
                    if key_one not in edge_pairs or key_two not in edge_pairs:
                        continue
                    proposal = list(matched_keys)
                    proposal[left_index] = key_one
                    proposal[right_index] = key_two
                    if total_cost(proposal) < current:
                        matched_keys = proposal
                        improved = True
                        break
                if improved:
                    break
            if improved:
                break
        if improved:
            continue

        matched_nodes = {node for key in matched_keys for node in key}
        unmatched = [index for index in range(len(activity_ids)) if index not in matched_nodes]
        for pair_index, (left, right) in enumerate(matched_keys):
            for free in unmatched:
                for kept in (left, right):
                    key = (min(kept, free), max(kept, free))
                    if key not in edge_pairs:
                        continue
                    proposal = list(matched_keys)
                    proposal[pair_index] = key
                    if total_cost(proposal) < current:
                        matched_keys = proposal
                        improved = True
                        break
                if improved:
                    break
            if improved:
                break

    selected = [edge_pairs[key] for key in matched_keys]
    selected.sort(key=lambda pair: (pair["left"]["activity_id"], pair["right"]["activity_id"]))
    return selected


def _pair_observation(pair: dict[str, Any]) -> dict[str, Any]:
    left = pair["left"]
    right = pair["right"]
    if float(left["temperature"]) <= float(right["temperature"]):
        cold, warm = left, right
    else:
        cold, warm = right, left
    delta_temperature = float(warm["temperature"]) - float(cold["temperature"])
    delta_hr = float(warm["hr"]) - float(cold["hr"])
    return {
        "cold_id": cold["activity_id"],
        "warm_id": warm["activity_id"],
        "delta_temperature": delta_temperature,
        "delta_hr": delta_hr,
        "coefficient": delta_hr / delta_temperature,
        "days": pair["days"],
        "warm_later": warm["local_day"] > cold["local_day"],
        "cold_day": cold["local_day"],
        "warm_day": warm["local_day"],
        "cold_temperature": float(cold["temperature"]),
        "warm_temperature": float(warm["temperature"]),
    }


def _bootstrap_interval(coefficients: list[float]) -> tuple[Optional[float], Optional[float]]:
    if len(coefficients) < BOOTSTRAP_MIN_PAIRS:
        return None, None
    rng = random.Random(BOOTSTRAP_SEED)
    medians = []
    count = len(coefficients)
    for _ in range(BOOTSTRAP_SAMPLES):
        sample = [coefficients[rng.randrange(count)] for _ in range(count)]
        medians.append(float(median(sample)))
    return _percentile(medians, 0.025), _percentile(medians, 0.975)


def _quality_from_pairs(pair_count: int) -> str:
    if pair_count < MIN_PAIRS_LOW:
        return "INSUFFICIENT_DATA"
    if pair_count < MIN_PAIRS_MODERATE:
        return "LOW"
    if pair_count < MIN_PAIRS_GOOD:
        return "MODERATE"
    return "GOOD"


def _downgrade(quality: str) -> str:
    order = ["GOOD", "MODERATE", "LOW", "INSUFFICIENT_DATA"]
    return order[min(order.index(quality) + 1, len(order) - 1)]


def _summarize_pairs(
    rows: list[dict[str, Any]],
    source: str,
    *,
    max_days: int,
    with_sensitivity: bool,
) -> dict[str, Any]:
    matched = match_activity_pairs(rows, max_days)
    pairs = [_pair_observation(pair) for pair in matched]
    coefficients = [pair["coefficient"] for pair in pairs]
    matched_ids = {pair["cold_id"] for pair in pairs} | {pair["warm_id"] for pair in pairs}
    temperatures = [
        float(row["temperature"])
        for row in rows
        if not pairs or row["activity_id"] in matched_ids
    ]
    pair_days = sorted({pair["cold_day"] for pair in pairs} | {pair["warm_day"] for pair in pairs})
    seasons: dict[str, int] = {}
    for day in pair_days:
        season = _season(day)
        seasons[season] = seasons.get(season, 0) + 1
    warm_later_share = None if not pairs else sum(1 for pair in pairs if pair["warm_later"]) / len(pairs)
    coefficient = None if not coefficients else float(median(coefficients))
    coefficient_mad = _mad(coefficients)
    lower, upper = _bootstrap_interval(coefficients)
    quality = _quality_from_pairs(len(pairs))
    reasons: list[str] = []
    if quality == "INSUFFICIENT_DATA":
        reasons.append("INSUFFICIENT_PAIRS")
    if coefficient_mad is not None and coefficient_mad >= HIGH_COEFFICIENT_MAD:
        reasons.append("HIGH_COEFFICIENT_SPREAD")
    span = None if not temperatures else max(temperatures) - min(temperatures)
    if span is not None and span < LIMITED_TEMPERATURE_SPAN_C:
        reasons.append("LIMITED_TEMPERATURE_SPAN")
    months = sorted({f"{day.year:04d}-{day.month:02d}" for day in pair_days})
    if pairs and (len(months) <= 2 or (seasons and max(seasons.values()) / len(pair_days) >= SEASON_SHARE_LIMIT)):
        reasons.append("SHORT_SEASON")
    if warm_later_share is not None and (
        warm_later_share >= WARM_LATER_SHARE_LIMIT or warm_later_share <= 1 - WARM_LATER_SHARE_LIMIT
    ):
        reasons.append("SEASONAL_BIAS")
    if source == SOURCE_FIT_RECORDED:
        reasons.append("UNCERTAIN_TEMPERATURE_SOURCE")

    sensitivity = None
    if with_sensitivity:
        shorter = _summarize_pairs(rows, source, max_days=SENSITIVITY_PAIR_DAYS, with_sensitivity=False)
        sensitivity = {
            "max_pair_days": SENSITIVITY_PAIR_DAYS,
            "matched_pair_count": shorter["matched_pair_count"],
            "coefficient_bpm_per_c": shorter["coefficient_bpm_per_c"],
            "quality": shorter["quality"],
            "sufficient": shorter["matched_pair_count"] >= MIN_PAIRS_LOW,
        }
        if (
            sensitivity["sufficient"]
            and coefficient is not None
            and shorter["coefficient_bpm_per_c"] is not None
            and (
                abs(coefficient - shorter["coefficient_bpm_per_c"]) >= SENSITIVITY_COEFFICIENT_DELTA
                or (coefficient > 0) != (shorter["coefficient_bpm_per_c"] > 0)
            )
        ):
            reasons.append("SENSITIVITY_UNSTABLE")

    downgrade_reasons = {
        "HIGH_COEFFICIENT_SPREAD",
        "LIMITED_TEMPERATURE_SPAN",
        "SHORT_SEASON",
        "SEASONAL_BIAS",
        "UNCERTAIN_TEMPERATURE_SOURCE",
        "SENSITIVITY_UNSTABLE",
    }
    if quality != "INSUFFICIENT_DATA":
        for reason in reasons:
            if reason in downgrade_reasons and quality != "LOW":
                quality = _downgrade(quality)

    if quality == "INSUFFICIENT_DATA":
        association = "INSUFFICIENT_DATA"
    elif lower is None or upper is None or lower <= 0 <= upper:
        association = "UNCERTAIN_RELATIONSHIP"
    elif lower > 0:
        association = "POSITIVE_ASSOCIATION"
    else:
        association = "NEGATIVE_ASSOCIATION"

    max_pair_delta = max((pair["delta_temperature"] for pair in pairs), default=None)
    stable_direction = association in {"POSITIVE_ASSOCIATION", "NEGATIVE_ASSOCIATION"} and quality in {"MODERATE", "GOOD"}
    expected_5 = None
    expected_10 = None
    if stable_direction and coefficient is not None and span is not None and max_pair_delta is not None:
        if span + 1e-12 >= 5 and max_pair_delta + 1e-12 >= 5:
            expected_5 = coefficient * 5
        if span + 1e-12 >= 10 and max_pair_delta + 1e-12 >= 10:
            expected_10 = coefficient * 10

    return {
        "temperature_source": source,
        "eligible_activity_count": len(rows),
        "matched_pair_count": len(pairs),
        "median_temperature_delta": None if not pairs else float(median([pair["delta_temperature"] for pair in pairs])),
        "max_pair_temperature_delta": max_pair_delta,
        "median_hr_delta": None if not pairs else float(median([pair["delta_hr"] for pair in pairs])),
        "coefficient_bpm_per_c": coefficient,
        "coefficient_mad": coefficient_mad,
        "coefficient_p25": _percentile(coefficients, 0.25),
        "coefficient_p75": _percentile(coefficients, 0.75),
        "bootstrap_lower": lower,
        "bootstrap_upper": upper,
        "observed_temperature_min": None if not temperatures else min(temperatures),
        "observed_temperature_max": None if not temperatures else max(temperatures),
        "median_days_between_pairs": None if not pairs else float(median([pair["days"] for pair in pairs])),
        "represented_months": len(months),
        "represented_years": len({day.year for day in pair_days}),
        "positive_pair_share": None if not pairs else sum(1 for pair in pairs if pair["coefficient"] > 0) / len(pairs),
        "warm_later_share": warm_later_share,
        "season_counts": seasons,
        "quality": quality,
        "quality_reasons": reasons,
        "association_status": association,
        "sensitivity_analysis": sensitivity,
        "expected_hr_delta_5c": expected_5,
        "expected_hr_delta_10c": expected_10,
        "matched_activity_ids": sorted({pair["cold_id"] for pair in pairs} | {pair["warm_id"] for pair in pairs}),
    }


def _interpretation(target: float, summary: dict[str, Any]) -> str:
    speed = f"{target:.0f}"
    source = summary["temperature_source"]
    source_text = (
        "registrert FIT-temperatur"
        if source == SOURCE_FIT_RECORDED
        else "lufttemperatur fra Frost/MET"
        if source == SOURCE_EXTERNAL_WEATHER
        else "valgt temperaturkilde"
    )
    if summary["association_status"] == "INSUFFICIENT_DATA":
        return (
            f"Ved {speed} km/t er det for få sammenlignbare par til å beskrive sammenhengen "
            f"mellom {source_text} og puls."
        )
    coefficient = summary["coefficient_bpm_per_c"]
    coefficient_text = "ukjent" if coefficient is None else f"{coefficient:.2f}".replace(".", ",")
    if summary["association_status"] == "UNCERTAIN_RELATIONSHIP":
        return (
            f"Ved {speed} km/t er median koeffisient {coefficient_text} slag per °C for {source_text}. "
            "Intervallet eller datagrunnlaget gir ingen tydelig retning. "
            "Dette betyr ikke at temperatur er uten betydning, og pulsen er ikke korrigert."
        )
    direction = "høyere" if summary["association_status"] == "POSITIVE_ASSOCIATION" else "lavere"
    fit_note = " Sammenhengen gjelder registrert FIT-temperatur, ikke sikker utetemperatur." if source == SOURCE_FIT_RECORDED else ""
    return (
        f"Ved {speed} km/t er median koeffisient {coefficient_text} slag per °C, med {direction} puls i de varmere parene. "
        f"Grunnlaget er {source_text}.{fit_note} "
        "Dette er en diagnostisk sammenheng og korrigerer ikke pulsen."
    )


def _empty_speed(target: float) -> dict[str, Any]:
    return {
        "target_speed_kmh": target,
        "pace_min_per_km": format_pace_min_per_km(_kmh_to_mps(target)),
        "temperature_source": None,
        "activity_count": 0,
        "eligible_activity_count": 0,
        "matched_pair_count": 0,
        "median_temperature_delta": None,
        "max_pair_temperature_delta": None,
        "median_hr_delta": None,
        "coefficient_bpm_per_c": None,
        "coefficient_mad": None,
        "coefficient_p25": None,
        "coefficient_p75": None,
        "bootstrap_lower": None,
        "bootstrap_upper": None,
        "observed_temperature_min": None,
        "observed_temperature_max": None,
        "median_days_between_pairs": None,
        "represented_months": 0,
        "represented_years": 0,
        "positive_pair_share": None,
        "quality": "INSUFFICIENT_DATA",
        "quality_reasons": ["NO_SEGMENTS_AT_SPEED"],
        "association_status": "INSUFFICIENT_DATA",
        "sensitivity_analysis": None,
        "expected_hr_delta_5c": None,
        "expected_hr_delta_10c": None,
        "interpretation": f"Ved {target:.0f} km/t finnes ingen lagrede stabile løpssegmenter i perioden.",
        "source_candidates": {},
        "temperature_flags": {},
    }


def _choose_source(candidates: dict[str, dict[str, Any]]) -> Optional[str]:
    sufficient = [
        source
        for source in ELIGIBLE_SOURCES
        if candidates.get(source, {}).get("matched_pair_count", 0) >= MIN_PAIRS_LOW
    ]
    if sufficient:
        return sufficient[0]
    ranked = sorted(
        (source for source in ELIGIBLE_SOURCES if source in candidates),
        key=lambda source: (-candidates[source]["matched_pair_count"], ELIGIBLE_SOURCES.index(source)),
    )
    return ranked[0] if ranked else None


def temperature_hr_model_from_loaded(loaded: dict[str, Any], day: date, months: int = DEFAULT_MODEL_MONTHS) -> dict[str, Any]:
    if months not in ALLOWED_MODEL_MONTHS:
        raise ValueError("months må være 12, 24 eller 36")
    bounds = model_bounds(day, months)
    observations = loaded["observations"]
    speeds = []
    for target in TARGET_SPEEDS_KMH:
        rows = [row for row in observations if row["target_speed_kmh"] == target]
        if not rows:
            speeds.append(_empty_speed(target))
            continue
        flag_counts: dict[str, int] = {}
        for row in rows:
            for flag in row.get("temperature_flags") or []:
                flag_counts[flag] = flag_counts.get(flag, 0) + 1
        candidates = {}
        for source in ELIGIBLE_SOURCES:
            eligible = [row for row in rows if _eligible(row, source)]
            if eligible:
                candidates[source] = _summarize_pairs(eligible, source, max_days=MAX_PAIR_DAYS, with_sensitivity=True)
        chosen = _choose_source(candidates)
        payload = _empty_speed(target)
        payload["activity_count"] = len(rows)
        payload["temperature_flags"] = flag_counts
        payload["source_candidates"] = {
            source: {
                "eligible_activity_count": summary["eligible_activity_count"],
                "matched_pair_count": summary["matched_pair_count"],
                "coefficient_bpm_per_c": summary["coefficient_bpm_per_c"],
                "quality": summary["quality"],
            }
            for source, summary in candidates.items()
        }
        if chosen is None:
            payload["quality_reasons"] = ["INSUFFICIENT_TEMPERATURE_DATA"]
            payload["interpretation"] = (
                f"Ved {target:.0f} km/t mangler gyldig temperatur fra en kilde som kan brukes i modellen."
            )
            speeds.append(payload)
            continue
        summary = candidates[chosen]
        payload.update({key: summary[key] for key in summary if key != "matched_activity_ids"})
        payload["activity_count"] = len(rows)
        payload["interpretation"] = _interpretation(target, summary)
        payload["temperature_summary"] = summarize_temperature(
            [
                {
                    "temperature": row.get("temperature"),
                    "temperature_source": row.get("temperature_source"),
                    "temperature_flags": row.get("temperature_flags") or [],
                }
                for row in rows
            ]
        )
        speeds.append(payload)

    return {
        "reference_day": day.isoformat(),
        "months": months,
        "start_date": bounds["start"].isoformat(),
        "end_date": bounds["end"].isoformat(),
        "model_version": MODEL_VERSION,
        "algorithm_version": ALGORITHM_VERSION,
        "parameter_hash": loaded["current_hash"],
        "relevant_activity_count": loaded["relevant_count"],
        "activities_with_usable_segments": len(loaded["usable_ids"]),
        "parameters": {
            "max_speed_diff_kmh": MAX_SPEED_DIFF_KMH,
            "max_grade_diff_pct": MAX_GRADE_DIFF_PCT,
            "max_pair_days": MAX_PAIR_DAYS,
            "sensitivity_pair_days": SENSITIVITY_PAIR_DAYS,
            "min_temperature_delta_c": MIN_TEMPERATURE_DELTA_C,
            "bootstrap_samples": BOOTSTRAP_SAMPLES,
            "bootstrap_seed": BOOTSTRAP_SEED,
            "sources": list(ELIGIBLE_SOURCES),
        },
        "method": METHOD,
        "limitations": LIMITATIONS,
        "speeds": speeds,
    }


def temperature_hr_model(db: Session, day: date, months: int = DEFAULT_MODEL_MONTHS) -> dict[str, Any]:
    if months not in ALLOWED_MODEL_MONTHS:
        raise ValueError("months må være 12, 24 eller 36")
    bounds = model_bounds(day, months)
    loaded = load_segment_observations(db, day, bounds["start"], bounds["end"])
    return temperature_hr_model_from_loaded(loaded, day, months)
