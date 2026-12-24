"""Stabile rekorddefinisjoner."""

from __future__ import annotations

from typing import Any

from . import DEFINITION_VERSION

STANDARD_DISTANCES_M = [
    100, 200, 300, 400, 500, 600, 800, 1000, 1500, 1609.344,
    2000, 3000, 5000, 10000, 15000, 16093.44, 20000, 21097.5,
    25000, 30000, 42195,
]

DEFAULT_FAVORITE_DISTANCES_M = [400, 600, 1000, 3000, 5000, 10000, 21097.5]

STANDARD_DURATIONS_S = [
    10, 15, 30, 60, 120, 180, 240, 300, 360, 480, 600, 720,
    900, 1200, 1800, 2700, 3600, 5400, 7200,
]

HR_CAPS = [120, 125, 130, 135, 140, 145, 150, 155, 160, 165, 170]
HR_CAP_DISTANCES_M = [1000, 3000, 5000, 10000, 15000, 21097.5]
LOW_HR_SPEEDS_KMH = [10, 11, 12, 13, 14]
LOW_HR_DISTANCE_M = 5000

DURABILITY_SPECS = [
    ("dur_1k_after_5k", 1000, 5000, None),
    ("dur_1k_after_10k", 1000, 10000, None),
    ("dur_1k_after_15k", 1000, 15000, None),
    ("dur_1k_after_20k", 1000, 20000, None),
    ("dur_3k_after_10k", 3000, 10000, None),
    ("dur_5k_after_10k", 5000, 10000, None),
    ("dur_5k_after_15k", 5000, 15000, None),
    ("dur_5k_after_20k", 5000, 20000, None),
    ("dur_1k_after_30min", 1000, None, 1800),
    ("dur_1k_after_60min", 1000, None, 3600),
    ("dur_1k_after_90min", 1000, None, 5400),
    ("dur_5k_after_60min", 5000, None, 3600),
    ("dur_5k_after_90min", 5000, None, 5400),
]

CLOSING_DISTANCES_M = [400, 600, 1000, 3000, 5000]
CLOSING_MIN_ACTIVITY_M = [5000, 10000, 15000, 21097.5]

DEFAULT_MILESTONES = [
    ("ms_5k_30", 5000, 1800, "UNDER"),
    ("ms_5k_25", 5000, 1500, "UNDER"),
    ("ms_5k_22", 5000, 1320, "UNDER"),
    ("ms_5k_20", 5000, 1200, "UNDER"),
    ("ms_10k_60", 10000, 3600, "UNDER"),
    ("ms_10k_50", 10000, 3000, "UNDER"),
    ("ms_10k_45", 10000, 2700, "UNDER"),
    ("ms_hm_120", 21097.5, 7200, "UNDER"),
    ("ms_hm_110", 21097.5, 6600, "UNDER"),
    ("ms_hm_105", 21097.5, 6300, "UNDER"),
    ("ms_hm_100", 21097.5, 6000, "UNDER"),
    ("ms_1k_4", 1000, 240, "UNDER"),
    ("ms_1k_345", 1000, 225, "UNDER"),
    ("ms_1k_330", 1000, 210, "UNDER"),
    ("ms_600_215", 600, 135, "UNDER"),
    ("ms_600_210", 600, 130, "UNDER"),
    ("ms_600_205", 600, 125, "UNDER"),
    ("ms_600_200", 600, 120, "UNDER"),
]


def _distance_label(distance_m: float) -> str:
    if abs(distance_m - 1609.344) < 0.01:
        return "1 mile"
    if abs(distance_m - 16093.44) < 0.01:
        return "10 miles"
    if abs(distance_m - 21097.5) < 0.01:
        return "Halvmaraton"
    if abs(distance_m - 42195) < 0.01:
        return "Maraton"
    if distance_m >= 1000:
        km = distance_m / 1000
        return f"{km:g} km"
    return f"{int(distance_m)} m"


def _definition(**kwargs: Any) -> dict[str, Any]:
    payload = {
        "sport_type": "running",
        "definition_version": DEFINITION_VERSION,
        "quality_policy": "standard",
        "time_basis": "elapsed",
        "adjustment_type": "observed",
        "start_type": "unknown",
    }
    payload.update(kwargs)
    return payload


def all_definitions() -> list[dict[str, Any]]:
    definitions: list[dict[str, Any]] = []
    for distance in STANDARD_DISTANCES_M:
        definitions.append(_definition(
            record_definition_id=f"dist_{distance:g}",
            name=f"Raskeste {_distance_label(distance)}",
            description="Raskeste sammenhengende gjennomføring av distansen i én aktivitet.",
            category="distance",
            metric="elapsed_seconds",
            optimization_direction="MINIMIZE",
            distance_m=distance,
        ))
    for duration in STANDARD_DURATIONS_S:
        definitions.append(_definition(
            record_definition_id=f"time_{duration}",
            name=f"Lengste distanse på {duration} s",
            description="Lengste sammenhengende distanse i et fast tidsvindu.",
            category="duration",
            metric="distance_m",
            optimization_direction="MAXIMIZE",
            duration_seconds=duration,
            quality_policy="strict_short" if duration <= 30 else "standard",
        ))
    for distance in HR_CAP_DISTANCES_M:
        for cap in HR_CAPS:
            definitions.append(_definition(
                record_definition_id=f"hrcap_{distance:g}_{cap}",
                name=f"Raskeste {_distance_label(distance)} med snittpuls ≤ {cap}",
                description="AVERAGE_HR_CAP: tidsvektet snittpuls må være under eller lik grensen.",
                category="heart_rate_cap",
                metric="elapsed_seconds",
                optimization_direction="MINIMIZE",
                distance_m=distance,
                maximum_average_hr=cap,
                hr_rule="AVERAGE_HR_CAP",
            ))
    for speed in LOW_HR_SPEEDS_KMH:
        definitions.append(_definition(
            record_definition_id=f"lowhr_{LOW_HR_DISTANCE_M}_{speed}",
            name=f"Laveste puls på 5 km ved {speed} km/t",
            description="Laveste observerte snittpuls ved sammenlignbar hastighet.",
            category="lowest_hr",
            metric="average_hr",
            optimization_direction="MINIMIZE",
            distance_m=LOW_HR_DISTANCE_M,
            target_speed=speed,
            speed_tolerance=0.2,
        ))
    for definition_id, distance, prior_m, prior_s in DURABILITY_SPECS:
        definitions.append(_definition(
            record_definition_id=definition_id,
            name=definition_id.replace("_", " "),
            description="Beste prestasjon etter tidligere belastning i samme aktivitet.",
            category="durability",
            metric="elapsed_seconds",
            optimization_direction="MINIMIZE",
            distance_m=distance,
            minimum_prior_distance_m=prior_m,
            minimum_prior_duration_seconds=prior_s,
        ))
    for minimum in CLOSING_MIN_ACTIVITY_M:
        for distance in CLOSING_DISTANCES_M:
            if distance >= minimum:
                continue
            definitions.append(_definition(
                record_definition_id=f"close_{distance:g}_min_{minimum:g}",
                name=f"Raskeste avsluttende {_distance_label(distance)} på minst {_distance_label(minimum)}",
                description="Siste geografiske del av aktiviteten. Nedjogg fjernes ikke automatisk.",
                category="closing",
                metric="elapsed_seconds",
                optimization_direction="MINIMIZE",
                distance_m=distance,
                minimum_prior_distance_m=minimum - distance,
            ))
    for definition_id, name, metric, direction in [
        ("vol_longest_run", "Lengste registrerte løpetur", "distance_m", "MAXIMIZE"),
        ("vol_longest_time", "Lengste løpetid", "elapsed_seconds", "MAXIMIZE"),
        ("vol_most_ascent", "Flest høydemeter i én løpetur", "elevation_gain_m", "MAXIMIZE"),
        ("vol_week", "Største løpsdistanse i en kalenderuke", "distance_m", "MAXIMIZE"),
        ("vol_month", "Største løpsdistanse i en kalendermåned", "distance_m", "MAXIMIZE"),
        ("vol_7d", "Største løpsdistanse over 7 dager", "distance_m", "MAXIMIZE"),
        ("vol_28d", "Største løpsdistanse over 28 dager", "distance_m", "MAXIMIZE"),
        ("vol_365d", "Største løpsdistanse over 365 dager", "distance_m", "MAXIMIZE"),
    ]:
        definitions.append(_definition(
            record_definition_id=definition_id,
            name=name,
            description="Volumprestasjon, adskilt fra fysiologisk formutvikling.",
            category="volume",
            metric=metric,
            optimization_direction=direction,
        ))
    definitions.append(_definition(
        record_definition_id="adjusted_temperature_5k",
        name="Beste estimerte 5 km ved 10 °C",
        description="Modellestimert prestasjon. Krever validert temperaturmodell.",
        category="adjusted",
        metric="elapsed_seconds",
        optimization_direction="MINIMIZE",
        distance_m=5000,
        adjustment_type="TEMPERATURE_ADJUSTED_BEST",
    ))
    definitions.append(_definition(
        record_definition_id="adjusted_grade_5k",
        name="Beste estimerte 5 km på flatt terreng",
        description="Modellestimert prestasjon. Krever validert stigningsmodell.",
        category="adjusted",
        metric="elapsed_seconds",
        optimization_direction="MINIMIZE",
        distance_m=5000,
        adjustment_type="GRADE_ADJUSTED_BEST",
    ))
    definitions.append(_definition(
        record_definition_id="adjusted_combined_5k",
        name="Beste estimerte 5 km ved 10 °C på flatt terreng",
        description="Modellestimert prestasjon. Krever validert kombinert modell.",
        category="adjusted",
        metric="elapsed_seconds",
        optimization_direction="MINIMIZE",
        distance_m=5000,
        adjustment_type="COMBINED_ADJUSTED_BEST",
    ))
    return definitions


def definition_map() -> dict[str, dict[str, Any]]:
    return {item["record_definition_id"]: item for item in all_definitions()}


def distance_label(distance_m: float) -> str:
    return _distance_label(distance_m)
