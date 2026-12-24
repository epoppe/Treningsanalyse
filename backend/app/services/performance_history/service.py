"""Innlasting, cache og API-svar for historisk formutvikling."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ...database.models.activity import Activity
from ...database.models.segment import SegmentEffort
from .analysis import (
    data_quality,
    distances,
    durability,
    efficiency_history,
    fixed_metric,
    hills,
    historical_peaks,
    intensity_profile,
    norwegian_summary,
)
from .config import DEFAULT_CONFIG, HR_TARGETS, MODEL_VERSION, PACE_TARGETS, SPEED_TARGETS_KMH, STANDARD_DISTANCES_M
from .observations import exclusion_reasons, load_segment_efforts, load_steady_observations
from .stats import local_today, period_bounds, speed_kmh_from_pace

_CACHE: dict[str, tuple[float, Any]] = {}
_LOCK = threading.Lock()
_CACHE_TTL_S = 300


def invalidate_performance_cache() -> None:
    with _LOCK:
        _CACHE.clear()


class PerformanceHistoryService:
    def __init__(self, db: Session):
        self.db = db

    def fingerprint(self) -> str:
        effort_count = self.db.query(func.count(SegmentEffort.effort_id)).scalar() or 0
        effort_max = self.db.query(func.max(SegmentEffort.effort_id)).scalar() or ""
        activity_count = self.db.query(func.count(Activity.activity_id)).scalar() or 0
        raw = f"{MODEL_VERSION}|{effort_count}|{effort_max}|{activity_count}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def _cached(self, key: str, builder):
        now = time.time()
        with _LOCK:
            hit = _CACHE.get(key)
            if hit and now - hit[0] < _CACHE_TTL_S:
                return hit[1]
        value = builder()
        with _LOCK:
            _CACHE[key] = (now, value)
        return value

    def _periods(self, params: dict[str, Any]) -> dict[str, Any]:
        as_of = params.get("asOf") or local_today()
        return period_bounds(
            params.get("preset") or "90",
            as_of,
            params.get("dateFrom"),
            params.get("dateTo"),
            params.get("referenceFrom"),
            params.get("referenceTo"),
        )

    def _load(self, periods: dict[str, Any]) -> dict[str, Any]:
        start = min(periods["currentFrom"], periods["referenceFrom"])
        end = max(periods["currentTo"], periods["referenceTo"])
        geographic = load_segment_efforts(self.db)
        steady = load_steady_observations(self.db, end, start, end)
        return {"geographic": geographic, "steady": steady}

    def _filters(self, params: dict[str, Any]) -> dict[str, Any]:
        return {
            "routeId": params.get("routeId"),
            "segmentId": params.get("segmentId"),
            "activityType": params.get("activityType"),
            "direction": params.get("direction"),
        }

    def _meta(self, periods: dict[str, Any], started: float) -> dict[str, Any]:
        return {
            "modelVersion": MODEL_VERSION,
            "calculatedAt": datetime.now(timezone.utc).isoformat(),
            "elapsedMs": round((time.time() - started) * 1000, 1),
            "periods": {
                "preset": periods["preset"],
                "currentFrom": periods["currentFrom"].isoformat(),
                "currentTo": periods["currentTo"].isoformat(),
                "referenceFrom": periods["referenceFrom"].isoformat(),
                "referenceTo": periods["referenceTo"].isoformat(),
            },
            "targets": {
                "heartRates": list(HR_TARGETS),
                "speedsKmh": list(SPEED_TARGETS_KMH),
                "paces": list(PACE_TARGETS),
                "distancesM": list(STANDARD_DISTANCES_M),
            },
            "config": {
                "hrToleranceBpm": DEFAULT_CONFIG.hr_tolerance_bpm,
                "speedToleranceKmh": DEFAULT_CONFIG.speed_tolerance_kmh,
            },
        }

    def overview(self, params: dict[str, Any]) -> dict[str, Any]:
        started = time.time()
        periods = self._periods(params)
        key = self._key("overview", params, periods)

        def build():
            loaded = self._load(periods)
            filters = self._filters(params)
            target_hr = float(params.get("targetHr") or 145)
            target_speed = float(params.get("targetSpeed") or 12)
            method = params.get("method") or "direct"
            fixed_hr = fixed_metric(loaded["geographic"], loaded["steady"], periods, mode="hr", target=target_hr, method=method, filters=filters)
            fixed_speed = fixed_metric(loaded["geographic"], loaded["steady"], periods, mode="speed", target=target_speed, method=method, filters=filters)
            efficiency = efficiency_history(loaded["geographic"], periods, filters)
            hill = hills(loaded["geographic"], periods, filters)
            dura = durability(loaded["geographic"], periods, target_hr=target_hr, target_speed=target_speed, grouping="time", filters=filters)
            short = distances(loaded["geographic"], periods, 600, filters)
            peak_points = [
                {"activityDate": point["date"], "activityId": point["activityId"], "value": point["value"]}
                for point in fixed_hr["points"]
            ]
            peak = historical_peaks(peak_points, window_days=90, higher_is_better=True, as_of=periods["currentTo"])
            dimensions = [
                _dimension("aerobic", "Aerob prestasjon", fixed_hr["result"]),
                _dimension("moderate", "Prestasjon ved moderat intensitet", fixed_speed["result"]),
                _dimension("hills", "Motbakkeprestasjon", hill["result"]),
                _dimension("durability", "Utholdenhet etter belastning", {
                    "current": None if not dura["historical"] else dura["historical"]["currentGapBpm"],
                    "reference": None if not dura["historical"] else dura["historical"]["referenceGapBpm"],
                    "change": None if not dura["historical"] else dura["historical"]["changeBpm"],
                    "changePct": None,
                    "classification": "UNCERTAIN" if dura["confidence"] != "INSUFFICIENT" else "INSUFFICIENT_DATA",
                    "confidence": dura["confidence"],
                    "currentBasis": {"activities": dura["current"][0]["activities"] if dura["current"] else 0},
                }),
                _dimension("short", "Korte distanser", short["result"]),
            ]
            return {
                **self._meta(periods, started),
                "summary": norwegian_summary(fixed_hr, periods),
                "dimensions": dimensions,
                "fixedHr": fixed_hr["result"],
                "fixedSpeed": fixed_speed["result"],
                "efficiency": efficiency["result"],
                "historicalPeak": peak,
                "sharedDataNote": "Aerob prestasjon og moderat intensitet kan bygge på de samme segmentpasseringene og er ikke uavhengig dokumentasjon.",
                "dataQuality": data_quality(loaded["geographic"], loaded["steady"], []),
            }

        return self._cached(key, build)

    def fixed_hr(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._fixed(params, "hr")

    def fixed_speed(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._fixed(params, "speed")

    def _fixed(self, params: dict[str, Any], mode: str) -> dict[str, Any]:
        started = time.time()
        periods = self._periods(params)
        key = self._key(mode, params, periods)

        def build():
            loaded = self._load(periods)
            if mode == "hr":
                target = float(params.get("targetHr") or 145)
            else:
                target = params.get("targetSpeed")
                if target is None and params.get("targetPace"):
                    target = speed_kmh_from_pace(str(params["targetPace"]))
                target = float(target or 12)
            payload = fixed_metric(
                loaded["geographic"],
                loaded["steady"],
                periods,
                mode=mode,
                target=target,
                method=params.get("method") or "direct",
                filters=self._filters(params),
            )
            return {**self._meta(periods, started), **payload, "summary": norwegian_summary(payload, periods) if mode == "hr" else None}

        return self._cached(key, build)

    def intensity(self, params: dict[str, Any]) -> dict[str, Any]:
        started = time.time()
        periods = self._periods(params)
        key = self._key("intensity", params, periods)

        def build():
            loaded = self._load(periods)
            return {**self._meta(periods, started), **intensity_profile(loaded["steady"], periods)}

        return self._cached(key, build)

    def durability_view(self, params: dict[str, Any]) -> dict[str, Any]:
        started = time.time()
        periods = self._periods(params)
        key = self._key("durability", params, periods)

        def build():
            loaded = self._load(periods)
            payload = durability(
                loaded["geographic"],
                periods,
                target_hr=float(params.get("targetHr") or 145),
                target_speed=float(params.get("targetSpeed") or 12),
                grouping=params.get("grouping") or "distance",
                filters=self._filters(params),
            )
            return {**self._meta(periods, started), **payload}

        return self._cached(key, build)

    def hills_view(self, params: dict[str, Any]) -> dict[str, Any]:
        started = time.time()
        periods = self._periods(params)
        key = self._key("hills", params, periods)

        def build():
            loaded = self._load(periods)
            return {**self._meta(periods, started), **hills(loaded["geographic"], periods, self._filters(params))}

        return self._cached(key, build)

    def distances_view(self, params: dict[str, Any]) -> dict[str, Any]:
        started = time.time()
        periods = self._periods(params)
        key = self._key("distances", params, periods)

        def build():
            loaded = self._load(periods)
            distance = float(params.get("distanceM") or 600)
            return {**self._meta(periods, started), **distances(loaded["geographic"], periods, distance, self._filters(params))}

        return self._cached(key, build)

    def peaks_view(self, params: dict[str, Any]) -> dict[str, Any]:
        started = time.time()
        periods = self._periods(params)
        key = self._key("peaks", params, periods)

        def build():
            loaded = self._load(periods)
            payload = fixed_metric(
                loaded["geographic"],
                loaded["steady"],
                periods,
                mode="hr",
                target=float(params.get("targetHr") or 145),
                method="direct",
                filters=self._filters(params),
            )
            points = [
                {"activityDate": point["date"], "activityId": point["activityId"], "value": point["value"]}
                for point in payload["points"]
            ]
            peak = historical_peaks(
                points,
                window_days=int(params.get("windowDays") or 90),
                higher_is_better=True,
                as_of=periods["currentTo"],
            )
            return {**self._meta(periods, started), **peak}

        return self._cached(key, build)

    def observations_view(self, params: dict[str, Any]) -> dict[str, Any]:
        started = time.time()
        periods = self._periods(params)
        loaded = self._load(periods)
        filters = self._filters(params)
        rows = []
        for observation in loaded["geographic"]:
            if filters["segmentId"] and observation.get("segmentId") != filters["segmentId"]:
                continue
            if filters["routeId"] and observation.get("routeId") != filters["routeId"]:
                continue
            day = date.fromisoformat(observation["activityDate"])
            in_current = periods["currentFrom"] <= day <= periods["currentTo"]
            in_reference = periods["referenceFrom"] <= day <= periods["referenceTo"]
            if not in_current and not in_reference:
                continue
            reasons = exclusion_reasons(observation, needs_hr=params.get("needsHr", True))
            rows.append({
                **{key: observation.get(key) for key in (
                    "observationId", "activityId", "activityDate", "segmentId", "segmentName", "routeId",
                    "speedKmh", "averageHr", "temperature", "distanceBeforeM", "durationBeforeS",
                    "quality", "direction", "elapsedSeconds", "valueKind",
                )},
                "period": "current" if in_current else "reference",
                "exclusionReasons": reasons,
                "included": not reasons,
            })
        rows.sort(key=lambda item: item["activityDate"], reverse=True)
        offset = int(params.get("offset") or 0)
        limit = min(int(params.get("limit") or 50), 100)
        return {
            **self._meta(periods, started),
            "total": len(rows),
            "offset": offset,
            "limit": limit,
            "observations": rows[offset: offset + limit],
        }

    def quality_view(self, params: dict[str, Any]) -> dict[str, Any]:
        started = time.time()
        periods = self._periods(params)
        loaded = self._load(periods)
        excluded = []
        for observation in loaded["geographic"]:
            reasons = exclusion_reasons(observation, needs_hr=True)
            if reasons:
                excluded.append({**observation, "exclusionReasons": reasons})
        return {**self._meta(periods, started), **data_quality(loaded["geographic"], loaded["steady"], excluded)}

    def _key(self, name: str, params: dict[str, Any], periods: dict[str, Any]) -> str:
        payload = {
            "name": name,
            "fingerprint": self.fingerprint(),
            "model": MODEL_VERSION,
            "params": {key: str(value) for key, value in sorted(params.items()) if value is not None},
            "periods": {key: str(value) for key, value in periods.items()},
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _dimension(key: str, label: str, result: dict[str, Any]) -> dict[str, Any]:
    basis = result.get("currentBasis") or {}
    return {
        "id": key,
        "label": label,
        "current": result.get("current"),
        "reference": result.get("reference"),
        "change": result.get("change"),
        "changePct": result.get("changePct"),
        "classification": result.get("classification"),
        "confidence": result.get("confidence"),
        "activities": basis.get("activities"),
    }
