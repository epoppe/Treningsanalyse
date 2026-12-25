"""Deterministiske beregninger på allerede innlastede observasjoner."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from statistics import median
from typing import Any, Optional

from .config import (
    DEFAULT_CONFIG,
    DISTANCE_BANDS,
    GRADE_BANDS,
    MODEL_VERSION,
    STANDARD_DISTANCES_M,
    TIME_BANDS,
    PerformanceConfig,
)
from .observations import exclusion_reasons
from .stats import (
    INSUFFICIENT_TEXT,
    bootstrap_median_ci,
    classify_change,
    confidence_for,
    finite,
    in_period,
    mad,
    median_or_none,
    pace_from_speed_kmh,
    rolling_median,
)


def _day(observation: dict[str, Any]) -> date:
    return date.fromisoformat(observation["activityDate"])


def _prepare(
    observations: list[dict[str, Any]],
    *,
    needs_hr: bool,
    route_id: Optional[str],
    segment_id: Optional[str],
    activity_type: Optional[str],
    direction: Optional[str],
    config: PerformanceConfig,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    included = []
    excluded = []
    for observation in observations:
        if route_id and observation.get("routeId") != route_id:
            continue
        if segment_id and observation.get("segmentId") != segment_id:
            continue
        if activity_type and observation.get("activityType") != activity_type:
            continue
        if direction and observation.get("direction") and observation.get("direction") != direction:
            excluded.append({**observation, "exclusionReasons": ["DIRECTION"]})
            continue
        reasons = exclusion_reasons(observation, needs_hr=needs_hr, config=config)
        if reasons:
            excluded.append({**observation, "exclusionReasons": reasons})
            continue
        included.append(observation)
    return included, excluded


def _activity_points(rows: list[dict[str, Any]], field: str) -> list[dict[str, Any]]:
    """Én verdi per aktivitet og segment. Flere passeringer er ikke uavhengige."""
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        key = (row["activityId"], row.get("segmentId") or row.get("kind") or "steady")
        if finite(row.get(field)) is None:
            continue
        grouped[key].append(row)
    points = []
    for (activity_id, segment_key), members in grouped.items():
        values = [float(member[field]) for member in members]
        sample = members[0]
        points.append({
            "activityId": activity_id,
            "activityDate": sample["activityDate"],
            "segmentId": sample.get("segmentId"),
            "segmentName": sample.get("segmentName"),
            "direction": sample.get("direction"),
            "value": float(median(values)),
            "speedKmh": median_or_none(member.get("speedKmh") for member in members),
            "averageHr": median_or_none(member.get("averageHr") for member in members),
            "temperature": median_or_none(member.get("temperature") for member in members),
            "distanceBeforeM": median_or_none(member.get("distanceBeforeM") for member in members),
            "durationBeforeS": median_or_none(member.get("durationBeforeS") for member in members),
            "observations": len(members),
            "observationIds": [member["observationId"] for member in members],
            "valueKind": sample.get("valueKind", "observed"),
        })
    return points


def _period_points(points: list[dict[str, Any]], start: date, end: date) -> list[dict[str, Any]]:
    return [point for point in points if in_period(date.fromisoformat(point["activityDate"]), start, end)]


def _segment_balanced(current: list[dict[str, Any]], reference: list[dict[str, Any]], higher_is_better: bool) -> dict[str, Any]:
    current_by = defaultdict(list)
    reference_by = defaultdict(list)
    for point in current:
        if point.get("segmentId"):
            current_by[point["segmentId"]].append(point["value"])
    for point in reference:
        if point.get("segmentId"):
            reference_by[point["segmentId"]].append(point["value"])
    shared = sorted(set(current_by) & set(reference_by))
    deltas = []
    details = []
    for segment_id in shared:
        current_value = float(median(current_by[segment_id]))
        reference_value = float(median(reference_by[segment_id]))
        delta = current_value - reference_value
        deltas.append(delta)
        details.append({
            "segmentId": segment_id,
            "current": current_value,
            "reference": reference_value,
            "change": delta,
            "currentObservations": len(current_by[segment_id]),
            "referenceObservations": len(reference_by[segment_id]),
        })
    if not deltas:
        return {"sharedSegments": 0, "change": None, "segments": [], "balanced": False}
    # Lik vekt per segment, uavhengig av hvor ofte segmentet er løpt.
    return {
        "sharedSegments": len(shared),
        "change": float(median(deltas)),
        "segments": details,
        "balanced": True,
        "higherIsBetter": higher_is_better,
    }


def _context(current: list[dict[str, Any]], reference: list[dict[str, Any]]) -> dict[str, Any]:
    current_temp = median_or_none(point.get("temperature") for point in current)
    reference_temp = median_or_none(point.get("temperature") for point in reference)
    current_hr = median_or_none(point.get("averageHr") for point in current)
    reference_hr = median_or_none(point.get("averageHr") for point in reference)
    current_speed = median_or_none(point.get("speedKmh") for point in current)
    reference_speed = median_or_none(point.get("speedKmh") for point in reference)
    temp_gap = None if current_temp is None or reference_temp is None else abs(current_temp - reference_temp)
    intensity_gap = None
    if current_hr and reference_hr:
        intensity_gap = abs(current_hr - reference_hr) / max(current_hr, reference_hr)
    warnings = []
    if temp_gap is not None and temp_gap >= DEFAULT_CONFIG.temperature_gap_c:
        warnings.append("TEMPERATURE_GAP")
    if intensity_gap is not None and intensity_gap >= 0.08:
        warnings.append("INTENSITY_GAP")
    current_segments = {point.get("segmentId") for point in current if point.get("segmentId")}
    reference_segments = {point.get("segmentId") for point in reference if point.get("segmentId")}
    overlap = None
    if current_segments or reference_segments:
        union = current_segments | reference_segments
        overlap = len(current_segments & reference_segments) / len(union) if union else None
        if overlap is not None and overlap < 0.5:
            warnings.append("LOW_GEOGRAPHIC_OVERLAP")
    return {
        "currentTemperature": current_temp,
        "referenceTemperature": reference_temp,
        "temperatureGapC": temp_gap,
        "currentMedianHr": current_hr,
        "referenceMedianHr": reference_hr,
        "currentMedianSpeedKmh": current_speed,
        "referenceMedianSpeedKmh": reference_speed,
        "geographicOverlap": overlap,
        "warnings": warnings,
    }


def _level(points: list[dict[str, Any]]) -> dict[str, Any]:
    values = [point["value"] for point in points]
    days = {point["activityDate"] for point in points}
    activities = {point["activityId"] for point in points}
    by_day = {}
    for point in points:
        by_day.setdefault(point["activityDate"], []).append(point["value"])
    day_values = {day: float(median(values_)) for day, values_ in by_day.items()}
    return {
        "value": median_or_none(values),
        "observations": sum(point["observations"] for point in points),
        "activities": len(activities),
        "activityDays": len(days),
        "segments": len({point.get("segmentId") for point in points if point.get("segmentId")}),
        "mad": mad(values) if values else None,
        "interval": bootstrap_median_ci(day_values),
        "dayValues": day_values,
    }


def _change_payload(
    current_points: list[dict[str, Any]],
    reference_points: list[dict[str, Any]],
    *,
    unit: str,
    practical: float,
    higher_is_better: bool,
    method: str,
    value_kind: str,
) -> dict[str, Any]:
    current = _level(current_points)
    reference = _level(reference_points)
    balanced = _segment_balanced(current_points, reference_points, higher_is_better)
    context = _context(current_points, reference_points)
    raw_change = None
    if current["value"] is not None and reference["value"] is not None:
        raw_change = current["value"] - reference["value"]
    change = balanced["change"] if balanced["balanced"] else raw_change
    relative = None
    if change is not None and reference["value"]:
        relative = 100.0 * (change / reference["value"])
    days = min(current["activityDays"], reference["activityDays"])
    confidence = confidence_for(
        days,
        shared_segments=balanced["sharedSegments"],
        temperature_gap=context["temperatureGapC"],
        intensity_gap=None,
        mad_value=current["mad"],
        scale=abs(current["value"] or 0) or 1,
    )
    if "TEMPERATURE_GAP" in context["warnings"] or "LOW_GEOGRAPHIC_OVERLAP" in context["warnings"]:
        if confidence == "HIGH":
            confidence = "MODERATE"
    interval = None
    if current["interval"] and reference["interval"] and change is not None:
        interval = (
            current["interval"][0] - reference["interval"][1],
            current["interval"][1] - reference["interval"][0],
        )
    use_percent = unit in {"km/t", "m/slag", "s"} and relative is not None
    classification_change = relative if use_percent else change
    classification = classify_change(
        classification_change,
        None if interval is None or classification_change is None else (
            (interval[0] / reference["value"] * 100.0, interval[1] / reference["value"] * 100.0)
            if use_percent and reference["value"]
            else interval
        ),
        practical=practical,
        confidence=confidence,
        higher_is_better=higher_is_better,
    )
    reason = None
    if confidence == "INSUFFICIENT":
        reason = "INSUFFICIENT_COMPARABLE_ACTIVITIES"
    return {
        "current": current["value"],
        "reference": reference["value"],
        "change": change,
        "changePct": relative,
        "unit": unit,
        "method": method,
        "valueKind": value_kind,
        "modelVersion": MODEL_VERSION,
        "confidence": confidence,
        "classification": classification,
        "interval": None if interval is None else {"low": interval[0], "high": interval[1]},
        "currentBasis": {key: current[key] for key in ("observations", "activities", "activityDays", "segments", "mad")},
        "referenceBasis": {key: reference[key] for key in ("observations", "activities", "activityDays", "segments", "mad")},
        "segmentBalance": balanced,
        "context": context,
        "missingReason": reason,
        "insufficientText": INSUFFICIENT_TEXT if confidence == "INSUFFICIENT" else None,
    }


def _match_hr(observation: dict[str, Any], target_hr: float, config: PerformanceConfig) -> bool:
    hr = finite(observation.get("averageHr"))
    return hr is not None and abs(hr - target_hr) <= config.hr_tolerance_bpm


def _match_speed(observation: dict[str, Any], target_kmh: float, config: PerformanceConfig) -> bool:
    speed = finite(observation.get("speedKmh"))
    return speed is not None and abs(speed - target_kmh) <= config.speed_tolerance_kmh


def _interpolate(points: list[tuple[float, float]], target: float) -> Optional[float]:
    """Lokal interpolasjon innenfor observert område. Ingen ekstrapolering."""
    usable = sorted((x, y) for x, y in points if finite(x) is not None and finite(y) is not None)
    if len(usable) < 2:
        return None
    xs = [item[0] for item in usable]
    if target < min(xs) - 1e-9 or target > max(xs) + 1e-9:
        return None
    if max(xs) - min(xs) < 4:
        return None
    for (x0, y0), (x1, y1) in zip(usable, usable[1:]):
        if x0 <= target <= x1 and x1 != x0:
            share = (target - x0) / (x1 - x0)
            return y0 + share * (y1 - y0)
    return None


def modeled_activity_estimates(
    observations: list[dict[str, Any]],
    *,
    target: float,
    x_field: str,
    y_field: str,
) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for observation in observations:
        grouped[observation["activityId"]].append(observation)
    estimates = []
    for activity_id, rows in grouped.items():
        pairs = [(row.get(x_field), row.get(y_field)) for row in rows]
        value = _interpolate([(float(x), float(y)) for x, y in pairs if finite(x) is not None and finite(y) is not None], target)
        if value is None:
            continue
        sample = rows[0]
        estimates.append({
            "activityId": activity_id,
            "activityDate": sample["activityDate"],
            "segmentId": None,
            "value": value,
            "speedKmh": value if y_field == "speedKmh" else target if x_field == "speedKmh" else sample.get("speedKmh"),
            "averageHr": value if y_field == "averageHr" else target,
            "temperature": median_or_none(row.get("temperature") for row in rows),
            "observations": len(rows),
            "observationIds": [row["observationId"] for row in rows],
            "valueKind": "modeled",
        })
    return estimates


def fixed_metric(
    geographic: list[dict[str, Any]],
    steady: list[dict[str, Any]],
    periods: dict[str, date],
    *,
    mode: str,
    target: float,
    method: str,
    filters: dict[str, Any],
    config: PerformanceConfig = DEFAULT_CONFIG,
) -> dict[str, Any]:
    needs_hr = True
    prepared, excluded = _prepare(
        geographic,
        needs_hr=needs_hr,
        route_id=filters.get("routeId"),
        segment_id=filters.get("segmentId"),
        activity_type=filters.get("activityType"),
        direction=filters.get("direction"),
        config=config,
    )
    if mode == "hr":
        matched = [row for row in prepared if _match_hr(row, target, config)]
        field = "speedKmh"
        unit = "km/t"
        practical = config.speed_change_pct
        higher = True
    else:
        matched = [row for row in prepared if _match_speed(row, target, config)]
        field = "averageHr"
        unit = "bpm"
        practical = config.hr_change_bpm
        higher = False
    observed_points = _activity_points(matched, field)
    current_obs = _period_points(observed_points, periods["currentFrom"], periods["currentTo"])
    reference_obs = _period_points(observed_points, periods["referenceFrom"], periods["referenceTo"])
    observed = _change_payload(
        current_obs,
        reference_obs,
        unit=unit,
        practical=practical,
        higher_is_better=higher,
        method="direct",
        value_kind="observed",
    )
    steady_ready, steady_excluded = _prepare(
        steady,
        needs_hr=True,
        route_id=None,
        segment_id=None,
        activity_type=None,
        direction=None,
        config=config,
    )
    if mode == "hr":
        modeled_points = modeled_activity_estimates(steady_ready, target=target, x_field="averageHr", y_field="speedKmh")
    else:
        modeled_points = modeled_activity_estimates(steady_ready, target=target, x_field="speedKmh", y_field="averageHr")
    current_model = _period_points(modeled_points, periods["currentFrom"], periods["currentTo"])
    reference_model = _period_points(modeled_points, periods["referenceFrom"], periods["referenceTo"])
    modeled = _change_payload(
        current_model,
        reference_model,
        unit=unit,
        practical=practical,
        higher_is_better=higher,
        method="modeled",
        value_kind="modeled",
    )
    chosen = modeled if method == "modeled" else observed
    series_points = current_obs + reference_obs if method != "modeled" else modeled_points
    trend_source = [
        (date.fromisoformat(point["activityDate"]), point["value"])
        for point in sorted(series_points, key=lambda item: item["activityDate"])
    ]
    pace_change = None
    if mode == "hr" and chosen["current"] and chosen["reference"]:
        current_pace = pace_from_speed_kmh(chosen["current"])
        reference_pace = pace_from_speed_kmh(chosen["reference"])
        if current_pace is not None and reference_pace is not None:
            pace_change = current_pace - reference_pace
    return {
        "target": target,
        "mode": mode,
        "selectedMethod": "modeled" if method == "modeled" else "direct",
        "result": chosen,
        "observed": observed,
        "modeled": modeled,
        "paceChangeSecondsPerKm": pace_change,
        "trend": rolling_median(trend_source, 90, config.trend_gap_days),
        "points": [
            {
                "date": point["activityDate"],
                "value": point["value"],
                "activityId": point["activityId"],
                "segmentId": point.get("segmentId"),
                "valueKind": point.get("valueKind"),
            }
            for point in series_points
        ],
        "included": len(matched),
        "excluded": len(excluded) + len(steady_excluded),
        "exclusionCounts": _reason_counts(excluded + steady_excluded),
        "noExtrapolation": True,
    }


def _reason_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        for reason in row.get("exclusionReasons") or []:
            counts[reason] += 1
    return dict(counts)


def intensity_profile(
    steady: list[dict[str, Any]],
    periods: dict[str, date],
    config: PerformanceConfig = DEFAULT_CONFIG,
) -> dict[str, Any]:
    ready, excluded = _prepare(steady, needs_hr=True, route_id=None, segment_id=None, activity_type=None, direction=None, config=config)

    def curve(start: date, end: date) -> dict[str, Any]:
        rows = [row for row in ready if in_period(_day(row), start, end)]
        buckets: dict[float, list[float]] = defaultdict(list)
        for row in rows:
            speed = finite(row.get("speedKmh"))
            hr = finite(row.get("averageHr"))
            if speed is None or hr is None:
                continue
            bucket = round(speed * 2) / 2
            buckets[bucket].append(hr)
        points = []
        for speed in sorted(buckets):
            values = buckets[speed]
            points.append({
                "speedKmh": speed,
                "hr": float(median(values)),
                "observations": len(values),
                "low": min(values),
                "high": max(values),
            })
        speeds = [point["speedKmh"] for point in points]
        return {
            "from": start.isoformat(),
            "to": end.isoformat(),
            "points": points,
            "speedMin": min(speeds) if speeds else None,
            "speedMax": max(speeds) if speeds else None,
            "observations": len(rows),
            "activities": len({row["activityId"] for row in rows}),
        }

    current = curve(periods["currentFrom"], periods["currentTo"])
    reference = curve(periods["referenceFrom"], periods["referenceTo"])
    overlap_min = None
    overlap_max = None
    if current["speedMin"] is not None and reference["speedMin"] is not None:
        overlap_min = max(current["speedMin"], reference["speedMin"])
        overlap_max = min(current["speedMax"], reference["speedMax"])
    bands = []
    if overlap_min is not None and overlap_max is not None and overlap_max > overlap_min:
        span = overlap_max - overlap_min
        for name, low_share, high_share in (("low", 0.0, 0.33), ("moderate", 0.33, 0.66), ("high", 0.66, 1.0)):
            low = overlap_min + span * low_share
            high = overlap_min + span * high_share
            bands.append({
                "band": name,
                "speedFrom": low,
                "speedTo": high,
                "hrChange": _band_hr_change(current["points"], reference["points"], low, high),
            })
    return {
        "current": current,
        "reference": reference,
        "overlap": {"speedMin": overlap_min, "speedMax": overlap_max, "missing": overlap_min is None or overlap_max is None or overlap_max <= overlap_min},
        "bands": bands,
        "excluded": len(excluded),
        "zonesNote": "Historiske Garmin-pulssoner finnes ikke. Kurven bruker absolutt puls, ikke dagens soner.",
        "modelVersion": MODEL_VERSION,
    }


def _band_hr_change(current: list[dict[str, Any]], reference: list[dict[str, Any]], low: float, high: float) -> Optional[float]:
    current_hr = median_or_none(point["hr"] for point in current if low <= point["speedKmh"] <= high)
    reference_hr = median_or_none(point["hr"] for point in reference if low <= point["speedKmh"] <= high)
    if current_hr is None or reference_hr is None:
        return None
    return current_hr - reference_hr


def efficiency_history(
    geographic: list[dict[str, Any]],
    periods: dict[str, date],
    filters: dict[str, Any],
    config: PerformanceConfig = DEFAULT_CONFIG,
) -> dict[str, Any]:
    ready, excluded = _prepare(
        geographic,
        needs_hr=True,
        route_id=filters.get("routeId"),
        segment_id=filters.get("segmentId"),
        activity_type=filters.get("activityType"),
        direction=filters.get("direction"),
        config=config,
    )
    enriched = []
    for row in ready:
        speed = finite(row.get("speedMps"))
        hr = finite(row.get("averageHr"))
        if speed is None or hr is None or hr <= 0:
            continue
        # Samme forhold som analysis_service: fart_m/s / puls. Vist som meter per hjerteslag.
        item = dict(row)
        item["efficiency"] = (speed / hr) * 60.0
        enriched.append(item)
    points = _activity_points(enriched, "efficiency")
    current = _period_points(points, periods["currentFrom"], periods["currentTo"])
    reference = _period_points(points, periods["referenceFrom"], periods["referenceTo"])
    result = _change_payload(
        current,
        reference,
        unit="m/slag",
        practical=config.efficiency_change_pct,
        higher_is_better=True,
        method="direct",
        value_kind="observed",
    )
    return {
        "result": result,
        "unitNote": "Meter per hjerteslag. Samme forhold som fart i m/s delt på puls. Ikke laboratoriemålt løpsøkonomi.",
        "excluded": len(excluded),
        "points": [{"date": point["activityDate"], "value": point["value"], "activityId": point["activityId"], "segmentId": point.get("segmentId")} for point in points],
    }


def _band_label(value: Optional[float], bands: tuple) -> Optional[str]:
    if value is None:
        return None
    for low, high, label in bands:
        if value >= low and (high is None or value < high):
            return label
    return None


def durability(
    geographic: list[dict[str, Any]],
    periods: dict[str, date],
    *,
    target_hr: float,
    target_speed: float,
    grouping: str,
    filters: dict[str, Any],
    config: PerformanceConfig = DEFAULT_CONFIG,
) -> dict[str, Any]:
    ready, excluded = _prepare(
        geographic,
        needs_hr=True,
        route_id=filters.get("routeId"),
        segment_id=filters.get("segmentId"),
        activity_type=filters.get("activityType"),
        direction=filters.get("direction"),
        config=config,
    )
    bands = DISTANCE_BANDS if grouping == "distance" else TIME_BANDS
    field = "distanceBeforeM" if grouping == "distance" else "durationBeforeS"

    def summarize(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            label = _band_label(finite(row.get(field)), bands)
            if label:
                grouped[label].append(row)
        output = []
        for _low, _high, label in bands:
            members = grouped.get(label, [])
            hr_rows = [row for row in members if _match_speed(row, target_speed, config)]
            speed_rows = [row for row in members if _match_hr(row, target_hr, config)]
            ef_values = []
            for row in members:
                speed = finite(row.get("speedMps"))
                hr = finite(row.get("averageHr"))
                if speed and hr:
                    ef_values.append((speed / hr) * 60.0)
            output.append({
                "band": label,
                "observations": len(members),
                "activities": len({row["activityId"] for row in members}),
                "activityDays": len({row["activityDate"] for row in members}),
                "hrAtSpeed": median_or_none(row.get("averageHr") for row in hr_rows),
                "speedAtHr": median_or_none(row.get("speedKmh") for row in speed_rows),
                "efficiency": median_or_none(ef_values),
                "medianPriorIntensityHr": median_or_none(row.get("averageHr") for row in members),
            })
        return output

    current_rows = [row for row in ready if in_period(_day(row), periods["currentFrom"], periods["currentTo"])]
    reference_rows = [row for row in ready if in_period(_day(row), periods["referenceFrom"], periods["referenceTo"])]
    current_bands = summarize(current_rows)
    reference_bands = summarize(reference_rows)

    paired = _paired_durability(ready, target_speed, config)
    early = next((band for band in current_bands if band["band"] in {"3–6 km", "15–30 min"} and band["hrAtSpeed"] is not None), None)
    late = next((band for band in reversed(current_bands) if band["hrAtSpeed"] is not None and band["band"] not in {"0–3 km", "0–15 min"}), None)
    observed_gap = None
    if early and late and early["hrAtSpeed"] is not None and late["hrAtSpeed"] is not None:
        observed_gap = late["hrAtSpeed"] - early["hrAtSpeed"]
    history = None
    ref_early = next((band for band in reference_bands if band["band"] == (early or {}).get("band")), None)
    ref_late = next((band for band in reference_bands if band["band"] == (late or {}).get("band")), None)
    if early and late and ref_early and ref_late and None not in {early["hrAtSpeed"], late["hrAtSpeed"], ref_early["hrAtSpeed"], ref_late["hrAtSpeed"]}:
        current_gap = late["hrAtSpeed"] - early["hrAtSpeed"]
        reference_gap = ref_late["hrAtSpeed"] - ref_early["hrAtSpeed"]
        prior_drop = None
        if early.get("medianPriorIntensityHr") and ref_early.get("medianPriorIntensityHr"):
            prior_drop = early["medianPriorIntensityHr"] - ref_early["medianPriorIntensityHr"]
        history = {
            "currentGapBpm": current_gap,
            "referenceGapBpm": reference_gap,
            "changeBpm": current_gap - reference_gap,
            "priorIntensityChangeBpm": prior_drop,
            "explainedByLowerPriorIntensity": prior_drop is not None and prior_drop <= -3 and (current_gap - reference_gap) < 0,
        }
    days = len({row["activityDate"] for row in current_rows})
    confidence = confidence_for(days, shared_segments=len({row.get("segmentId") for row in current_rows}), temperature_gap=None, intensity_gap=None, mad_value=None, scale=1)
    return {
        "grouping": grouping,
        "targetHr": target_hr,
        "targetSpeedKmh": target_speed,
        "current": current_bands,
        "reference": reference_bands,
        "observedLateVsEarlyBpm": observed_gap,
        "withinActivity": paired,
        "historical": history,
        "cardiacDriftNote": "Cardiac drift er endring innenfor én aktivitet og er et annet måltall enn durability.",
        "confidence": confidence,
        "excluded": len(excluded),
        "warmupExcludedBeforeSeconds": config.warmup_seconds,
        "modelVersion": MODEL_VERSION,
        "insufficientText": INSUFFICIENT_TEXT if confidence == "INSUFFICIENT" else None,
    }


def _paired_durability(rows: list[dict[str, Any]], target_speed: float, config: PerformanceConfig) -> dict[str, Any]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row.get("segmentId") and _match_speed(row, target_speed, config):
            grouped[(row["activityId"], row["segmentId"])].append(row)
    deltas = []
    activity_deltas: dict[str, list[float]] = defaultdict(list)
    for (activity_id, _segment), members in grouped.items():
        qualified = []
        for row in members:
            before = row.get("durationBeforeS")
            if before is None:
                continue
            if before < config.warmup_seconds:
                continue
            if row.get("averageHr") is None:
                continue
            if row.get("direction") and row.get("segmentDirection") and row.get("direction") != row.get("segmentDirection"):
                continue
            qualified.append(row)
        if len(qualified) < 2:
            continue
        ordered = sorted(qualified, key=lambda item: item["durationBeforeS"])
        early = ordered[0]
        late = ordered[-1]
        if late["durationBeforeS"] - early["durationBeforeS"] < config.warmup_seconds:
            continue
        early_speed = early.get("speedKmh")
        late_speed = late.get("speedKmh")
        if early_speed is not None and late_speed is not None and abs(float(late_speed) - float(early_speed)) > max(0.6, 0.08 * float(target_speed or 0)):
            continue
        delta = late["averageHr"] - early["averageHr"]
        deltas.append(delta)
        activity_deltas[str(activity_id)].append(delta)
    activity_medians = [float(median(values)) for values in activity_deltas.values()]
    return {
        "pairs": len(deltas),
        "activities": len(activity_deltas),
        "medianHrChangeBpm": median_or_none(activity_medians or deltas),
        "note": "Sammenligning av tidlig og sen kvalifisert passering av samme segment i samme aktivitet. Én aktivitet teller én gang i medianen.",
    }


def hills(
    geographic: list[dict[str, Any]],
    periods: dict[str, date],
    filters: dict[str, Any],
    config: PerformanceConfig = DEFAULT_CONFIG,
) -> dict[str, Any]:
    climbs = []
    for row in geographic:
        gain = finite(row.get("elevationGainM"))
        grade = finite(row.get("averageGrade"))
        topography = row.get("topography")
        if topography in {"DOWNHILL", "FLAT"}:
            continue
        if gain is None or gain < config.min_hill_gain_m:
            continue
        if grade is not None and grade < 0.01:
            continue
        elapsed = finite(row.get("elapsedSeconds"))
        item = dict(row)
        item["vam"] = None if not elapsed or elapsed <= 0 else gain / (elapsed / 3600.0)
        climbs.append(item)
    ready, excluded = _prepare(
        climbs,
        needs_hr=False,
        route_id=filters.get("routeId"),
        segment_id=filters.get("segmentId"),
        activity_type=filters.get("activityType"),
        direction=filters.get("direction"),
        config=config,
    )
    points = _activity_points(ready, "elapsedSeconds")
    current = _period_points(points, periods["currentFrom"], periods["currentTo"])
    reference = _period_points(points, periods["referenceFrom"], periods["referenceTo"])
    result = _change_payload(
        current,
        reference,
        unit="s",
        practical=1.5,
        higher_is_better=False,
        method="direct",
        value_kind="observed",
    )
    vam_points = _activity_points([{**row, "vamValue": row.get("vam")} for row in ready if row.get("vam")], "vamValue")
    grade_groups = []
    for low, high, label in GRADE_BANDS:
        members = [
            row for row in ready
            if finite(row.get("averageGrade")) is not None and row["averageGrade"] >= low and (high is None or row["averageGrade"] < high)
        ]
        grade_groups.append({
            "band": label,
            "observations": len(members),
            "medianVam": median_or_none(row.get("vam") for row in members),
            "medianSeconds": median_or_none(row.get("elapsedSeconds") for row in members),
        })
    return {
        "result": result,
        "vamCurrent": median_or_none(point["value"] for point in _period_points(vam_points, periods["currentFrom"], periods["currentTo"])),
        "vamReference": median_or_none(point["value"] for point in _period_points(vam_points, periods["referenceFrom"], periods["referenceTo"])),
        "gradeBands": grade_groups,
        "excluded": len(excluded),
        "note": "VAM sammenlignes bare innenfor samme bakke eller samme stigningsklasse.",
        "modelVersion": MODEL_VERSION,
    }


def distances(
    geographic: list[dict[str, Any]],
    periods: dict[str, date],
    distance_m: float,
    filters: dict[str, Any],
    config: PerformanceConfig = DEFAULT_CONFIG,
) -> dict[str, Any]:
    matched = []
    for row in geographic:
        length = finite(row.get("segmentDistanceM")) or finite(row.get("distanceM"))
        if length is None or distance_m <= 0:
            continue
        if abs(length - distance_m) / distance_m > config.distance_match_ratio:
            continue
        item = dict(row)
        item["startType"] = "UNKNOWN"
        matched.append(item)
    ready, excluded = _prepare(
        matched,
        needs_hr=False,
        route_id=filters.get("routeId"),
        segment_id=filters.get("segmentId"),
        activity_type=filters.get("activityType"),
        direction=filters.get("direction"),
        config=config,
    )
    points = _activity_points(ready, "elapsedSeconds")
    current = _period_points(points, periods["currentFrom"], periods["currentTo"])
    reference = _period_points(points, periods["referenceFrom"], periods["referenceTo"])
    result = _change_payload(
        current,
        reference,
        unit="s",
        practical=1.0,
        higher_is_better=False,
        method="direct",
        value_kind="observed",
    )
    best = min((point["value"] for point in current), default=None)
    return {
        "distanceM": distance_m,
        "result": result,
        "bestCurrentSeconds": best,
        "startType": "UNKNOWN",
        "startTypeNote": "Starttype kan ikke fastslås fra segmentpasseringen. Flyvende og stillestående starter blandes ikke automatisk.",
        "source": "geographic_segment",
        "notDurationCurve": True,
        "excluded": len(excluded),
        "availableDistancesM": list(STANDARD_DISTANCES_M),
        "modelVersion": MODEL_VERSION,
    }


def historical_peaks(
    points: list[dict[str, Any]],
    *,
    window_days: int,
    higher_is_better: bool,
    as_of: date,
) -> dict[str, Any]:
    if not points:
        return {"peak": None, "confidence": "INSUFFICIENT", "insufficientText": INSUFFICIENT_TEXT}
    days = sorted({date.fromisoformat(point["activityDate"]) for point in points})
    candidates = []
    for end in days:
        if end > as_of:
            continue
        start = end - timedelta(days=window_days - 1)
        window = [point for point in points if start <= date.fromisoformat(point["activityDate"]) <= end]
        day_count = len({point["activityDate"] for point in window})
        if day_count < 4:
            continue
        value = median_or_none(point["value"] for point in window)
        if value is None:
            continue
        candidates.append({"start": start, "end": end, "value": value, "activityDays": day_count, "activities": len({point["activityId"] for point in window})})
    if not candidates:
        return {"peak": None, "confidence": "INSUFFICIENT", "insufficientText": INSUFFICIENT_TEXT}
    best = max(candidates, key=lambda item: item["value"] if higher_is_better else -item["value"])
    # Slå sammen overlappende vinduer som ligger innenfor 2 % av beste nivå.
    threshold = abs(best["value"]) * 0.02
    near = [
        item for item in candidates
        if abs(item["value"] - best["value"]) <= max(threshold, 1e-6)
    ]
    start = min(item["start"] for item in near)
    end = max(item["end"] for item in near)
    current_start = as_of - timedelta(days=window_days - 1)
    current_points = [point for point in points if current_start <= date.fromisoformat(point["activityDate"]) <= as_of]
    current_value = median_or_none(point["value"] for point in current_points)
    change = None if current_value is None else current_value - best["value"]
    return {
        "peak": {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "value": best["value"],
            "activityDays": best["activityDays"],
            "activities": best["activities"],
            "windowDays": window_days,
            "selectionNote": "Perioden er den sterkeste blant mange mulige vinduer og er ikke sikker fysiologisk toppform.",
        },
        "current": current_value,
        "change": change,
        "confidence": confidence_for(best["activityDays"], shared_segments=1, temperature_gap=None, intensity_gap=None, mad_value=None, scale=abs(best["value"]) or 1),
        "modelVersion": MODEL_VERSION,
    }


def norwegian_summary(fixed_hr: dict[str, Any], periods: dict[str, date]) -> str:
    result = fixed_hr["result"]
    target = fixed_hr["target"]
    current_label = f"{periods['currentFrom'].isoformat()}–{periods['currentTo'].isoformat()}"
    reference_label = f"{periods['referenceFrom'].isoformat()}–{periods['referenceTo'].isoformat()}"
    if result["confidence"] == "INSUFFICIENT" or result["changePct"] is None:
        return (
            f"Det finnes ikke tilstrekkelige observasjoner ved {target:.0f} bpm i begge periodene "
            f"({current_label} mot {reference_label})."
        )
    direction = "økt" if result["changePct"] > 0 else "falt"
    pace = fixed_hr.get("paceChangeSecondsPerKm")
    pace_text = ""
    if pace is not None:
        seconds = abs(round(pace))
        pace_text = f" Dette tilsvarer omtrent {seconds} sekunder {'raskere' if pace < 0 else 'saktere'} tempo per kilometer."
    activities = result["currentBasis"]["activities"]
    segments = result["segmentBalance"]["sharedSegments"]
    warning = ""
    if "TEMPERATURE_GAP" in result["context"]["warnings"]:
        warning = " Temperaturforskjellen mellom periodene gjør resultatet mer usikkert."
    kind = "observert" if result["valueKind"] == "observed" else "modellestimert"
    return (
        f"I perioden {current_label} har {kind} hastighet ved {target:.0f} bpm {direction} med "
        f"{abs(result['changePct']):.1f} % sammenlignet med {reference_label}."
        f"{pace_text} Analysen bygger på {activities} aktiviteter og {segments} sammenlignbare segmenter.{warning}"
    ).replace(".", ",", 1)


def data_quality(geographic: list[dict[str, Any]], steady: list[dict[str, Any]], excluded: list[dict[str, Any]]) -> dict[str, Any]:
    years: dict[str, int] = defaultdict(int)
    dates = [row["activityDate"] for row in geographic]
    for row in geographic:
        years[row["activityDate"][:4]] += 1
    return {
        "latestObservationDate": max(dates) if dates else None,
        "firstObservationDate": min(dates) if dates else None,
        "segmentObservations": len(geographic),
        "steadyObservations": len(steady),
        "approvedSegmentObservations": sum(1 for row in geographic if row.get("approved")),
        "withHeartRate": sum(1 for row in geographic if row.get("averageHr") is not None),
        "withGps": sum(1 for row in geographic if (row.get("gpsCoverage") or 0) >= 0.9),
        "activities": len({row["activityId"] for row in geographic}),
        "activityDays": len({row["activityDate"] for row in geographic}),
        "segments": len({row.get("segmentId") for row in geographic if row.get("segmentId")}),
        "byYear": dict(sorted(years.items())),
        "excluded": len(excluded),
        "exclusionCounts": _reason_counts(excluded),
        "modelVersion": MODEL_VERSION,
    }
