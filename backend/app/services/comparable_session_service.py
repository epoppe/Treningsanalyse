"""Finn historisk sammenlignbare økter og percentile vs personlig baseline."""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session, defer, joinedload

from ..database.models import BodyBattery, HRV, RestingHeartRate, Sleep
from ..database.models.activity import Activity, ActivityRouteFingerprint
from ..storage import DataStorage
from ..utils.activity_filters import TREADMILL_TYPE_KEYS, is_running_activity
from .activity_time import activity_local_date
from .training_stress_service import activity_date_bounds
from .session_classifier_service import SessionClassifierService
from .session_quality_service import SessionQualityService

DISTANCE_TOLERANCE_PCT = 0.15
DURATION_TOLERANCE_PCT = 0.20
TEMP_TOLERANCE_C = 8.0
ELEVATION_TOLERANCE_M = 80.0
HR_TOLERANCE_BPM = 12.0
WIND_TOLERANCE_MPS = 3.0
MIN_COMPARABLE = 3
BASELINE_WINDOWS = (7, 28, 42, 90)
STANDARDIZED_SPEED_MPS = (2.6, 3.2)


class ComparableSessionService:
    """Matcher økter på rute, distanse, varighet, type, vær og intensitet."""

    def __init__(
        self,
        db: Session,
        storage: Optional[DataStorage] = None,
    ):
        self.db = db
        self.storage = storage
        self._classifier = SessionClassifierService(db, storage)
        self._quality = SessionQualityService(db, storage)

    def find_comparable_sessions(
        self,
        activity_id: str,
        *,
        limit: int = 10,
        include_treadmill: bool = False,
    ) -> Dict[str, Any]:
        activity = (
            self.db.query(Activity)
            .options(joinedload(Activity.activity_type), defer(Activity.detailed_metrics))
            .filter_by(activity_id=str(activity_id))
            .first()
        )
        if activity is None or not is_running_activity(activity, include_treadmill=include_treadmill):
            return {"status": "not_found", "activity_id": activity_id, "matches": []}

        classification = self._classifier.classify_activity(
            activity,
            include_treadmill=include_treadmill,
        )
        session_type = classification.get("session_type", "unknown")
        fingerprint = (
            self.db.query(ActivityRouteFingerprint)
            .filter_by(activity_id=str(activity.activity_id))
            .first()
        )

        candidates = (
            self.db.query(Activity)
            .options(joinedload(Activity.activity_type), defer(Activity.detailed_metrics))
            .filter(Activity.activity_id != str(activity.activity_id))
            .order_by(Activity.start_time.desc())
            .limit(500)
            .all()
        )

        scored: List[Tuple[float, Activity, Dict[str, Any]]] = []
        reference_indoor = _is_treadmill(activity)
        for candidate in candidates:
            if not is_running_activity(candidate, include_treadmill=include_treadmill):
                continue
            if _is_treadmill(candidate) != reference_indoor:
                continue
            match = self._score_similarity(activity, candidate, session_type, fingerprint)
            if match["similarity"] >= 0.45:
                scored.append((match["similarity"], candidate, match))

        scored.sort(key=lambda item: item[0], reverse=True)
        matches = []
        for similarity, candidate, details in scored[:limit]:
            quality = self._quality.evaluate(candidate, include_treadmill=include_treadmill)
            matches.append(
                {
                    "activity_id": candidate.activity_id,
                    "activity_name": candidate.activity_name,
                    "date": activity_local_date(candidate).isoformat() if candidate.start_time else None,
                    "similarity": round(similarity, 3),
                    "match_reasons": details.get("reasons", []),
                    "distance_m": candidate.distance,
                    "duration_s": candidate.duration,
                    "average_heart_rate": candidate.average_heart_rate,
                    "average_speed": candidate.average_speed,
                    "temperature": candidate.temperature,
                    "wind_speed": candidate.wind_speed,
                    "surface": "treadmill" if _is_treadmill(candidate) else "outdoor",
                    "running_economy": candidate.running_economy,
                    "hr_drift_pct": candidate.hr_drift_pct,
                    "decoupling_percent": candidate.decoupling_percent,
                    "recovery_time_h": _recovery_hours(candidate.recovery_time),
                    "quality_score": quality.get("quality_score"),
                    "session_type": quality.get("session_type"),
                }
            )

        return {
            "status": "ok",
            "activity_id": str(activity.activity_id),
            "session_type": session_type,
            "matches": matches,
            "count": len(matches),
            "surface": "treadmill" if _is_treadmill(activity) else "outdoor",
            "uncertainty": _uncertainty(len(matches)),
        }

    def compare_to_personal_baseline(
        self,
        activity_id: str,
        *,
        include_treadmill: bool = False,
    ) -> Dict[str, Any]:
        comparable = self.find_comparable_sessions(
            activity_id,
            limit=25,
            include_treadmill=include_treadmill,
        )
        if comparable.get("status") != "ok":
            return comparable

        activity = (
            self.db.query(Activity)
            .options(joinedload(Activity.activity_type))
            .filter_by(activity_id=str(activity_id))
            .first()
        )
        current_quality = self._quality.evaluate(activity, include_treadmill=include_treadmill)
        current_score = current_quality.get("quality_score")

        peer_scores = [
            m["quality_score"]
            for m in comparable.get("matches", [])
            if m.get("quality_score") is not None
        ]

        percentile = None
        rank = None
        if current_score is not None and peer_scores:
            better = sum(1 for s in peer_scores if s < current_score)
            percentile = round(better / len(peer_scores) * 100.0, 1)
            rank = len(peer_scores) - better + 1

        return {
            "status": "ok",
            "activity_id": str(activity_id),
            "current_quality": current_quality,
            "comparable_count": len(peer_scores),
            "percentile_vs_comparable": percentile,
            "rank": rank,
            "baseline_median_quality": (
                round(sorted(peer_scores)[len(peer_scores) // 2], 1) if peer_scores else None
            ),
            "matches": comparable.get("matches", [])[:10],
            "limitations": (
                []
                if len(peer_scores) >= MIN_COMPARABLE
                else ["few_comparable_sessions — percentile uncertain"]
            ),
            "uncertainty": _uncertainty(len(peer_scores)),
            "surface": comparable.get("surface"),
        }

    def _score_similarity(
        self,
        reference: Activity,
        candidate: Activity,
        session_type: str,
        fingerprint: Optional[ActivityRouteFingerprint],
    ) -> Dict[str, Any]:
        score = 0.0
        weight = 0.0
        reasons: List[str] = []

        cand_class = self._classifier.classify_activity(candidate)
        if cand_class.get("session_type") == session_type:
            score += 0.25
            reasons.append("same_session_type")
        weight += 0.25

        if fingerprint and fingerprint.route_group_key:
            cand_fp = (
                self.db.query(ActivityRouteFingerprint)
                .filter_by(activity_id=str(candidate.activity_id))
                .first()
            )
            if cand_fp and cand_fp.route_group_key == fingerprint.route_group_key:
                score += 0.30
                reasons.append("same_route")
            weight += 0.30

        if reference.distance and candidate.distance and reference.distance > 0:
            ratio = abs(float(candidate.distance) - float(reference.distance)) / float(reference.distance)
            if ratio <= DISTANCE_TOLERANCE_PCT:
                score += 0.15 * (1 - ratio / DISTANCE_TOLERANCE_PCT)
                reasons.append("similar_distance")
            weight += 0.15

        if reference.duration and candidate.duration and reference.duration > 0:
            ratio = abs(float(candidate.duration) - float(reference.duration)) / float(reference.duration)
            if ratio <= DURATION_TOLERANCE_PCT:
                score += 0.10 * (1 - ratio / DURATION_TOLERANCE_PCT)
                reasons.append("similar_duration")
            weight += 0.10

        if reference.temperature is not None and candidate.temperature is not None:
            delta = abs(float(candidate.temperature) - float(reference.temperature))
            if delta <= TEMP_TOLERANCE_C:
                score += 0.08 * (1 - delta / TEMP_TOLERANCE_C)
                reasons.append("similar_temperature")
            weight += 0.08

        if reference.total_ascent is not None and candidate.total_ascent is not None:
            delta = abs(float(candidate.total_ascent) - float(reference.total_ascent))
            if delta <= ELEVATION_TOLERANCE_M:
                score += 0.07 * (1 - delta / ELEVATION_TOLERANCE_M)
                reasons.append("similar_elevation")
            weight += 0.07

        if reference.average_heart_rate and candidate.average_heart_rate:
            delta = abs(float(candidate.average_heart_rate) - float(reference.average_heart_rate))
            if delta <= HR_TOLERANCE_BPM:
                score += 0.05 * (1 - delta / HR_TOLERANCE_BPM)
                reasons.append("similar_hr_intensity")
            weight += 0.05

        if reference.average_speed and candidate.average_speed and reference.average_speed > 0:
            ratio = abs(float(candidate.average_speed) - float(reference.average_speed)) / float(reference.average_speed)
            if ratio <= 0.08:
                score += 0.06 * (1 - ratio / 0.08)
                reasons.append("similar_speed")
            weight += 0.06

        if reference.wind_speed is not None and candidate.wind_speed is not None:
            delta = abs(float(candidate.wind_speed) - float(reference.wind_speed))
            if delta <= WIND_TOLERANCE_MPS:
                score += 0.04 * (1 - delta / WIND_TOLERANCE_MPS)
                reasons.append("similar_wind")
            weight += 0.04

        similarity = score / weight if weight > 0 else 0.0
        return {"similarity": similarity, "reasons": reasons}


def _is_treadmill(activity: Activity) -> bool:
    type_key = activity.activity_type.type_key if activity.activity_type is not None else ""
    return (type_key or "").lower() in TREADMILL_TYPE_KEYS


def _recovery_hours(minutes: Optional[float]) -> Optional[float]:
    """Garmin recoveryTime lagres i minutter. Vis timer i personlig analyse."""
    if minutes is None:
        return None
    return round(float(minutes) / 60.0, 2)


def _uncertainty(count: int) -> str:
    if count < MIN_COMPARABLE:
        return "high"
    if count < 8:
        return "medium"
    return "low"


def _robust(values: Sequence[float]) -> Optional[Dict[str, Any]]:
    clean = sorted(float(value) for value in values if value is not None)
    if not clean:
        return None
    center = float(median(clean))
    mad = float(median([abs(value - center) for value in clean]))
    return {
        "n": len(clean),
        "median": round(center, 2),
        "mad": round(mad, 2),
        "p25": round(clean[max(0, (len(clean) - 1) // 4)], 2),
        "p75": round(clean[min(len(clean) - 1, (3 * (len(clean) - 1)) // 4)], 2),
    }


def personal_baselines(db: Session, day: date) -> Dict[str, Any]:
    """Robuste personlige normalverdier. Vinduet slutter dagen før `day`."""
    windows: Dict[str, Dict[str, Any]] = {}
    window_start = day - timedelta(days=max(BASELINE_WINDOWS))
    window_end = day - timedelta(days=1)
    activities = (
        db.query(Activity)
        .options(joinedload(Activity.activity_type), defer(Activity.detailed_metrics))
        .filter(activity_date_bounds(window_start, window_end))
        .all()
    )
    for window in BASELINE_WINDOWS:
        start = day - timedelta(days=window)
        end = day - timedelta(days=1)
        hrv = [
            float(row.rmssd)
            for row in db.query(HRV.rmssd).filter(
                HRV.measurement_date >= start,
                HRV.measurement_date <= end,
                HRV.rmssd.isnot(None),
            )
        ]
        rhr = [
            float(row.resting_heart_rate)
            for row in db.query(RestingHeartRate.resting_heart_rate).filter(
                RestingHeartRate.measurement_date >= start,
                RestingHeartRate.measurement_date <= end,
                RestingHeartRate.resting_heart_rate.isnot(None),
            )
        ]
        sleep = [
            float(row.total_sleep_time) / 3600.0
            for row in db.query(Sleep.total_sleep_time).filter(
                Sleep.sleep_date >= start,
                Sleep.sleep_date <= end,
                Sleep.total_sleep_time.isnot(None),
            )
        ]
        battery = [
            float(row.max_body_battery)
            for row in db.query(BodyBattery.max_body_battery).filter(
                BodyBattery.date >= start,
                BodyBattery.date <= end,
                BodyBattery.max_body_battery.isnot(None),
            )
        ]
        hr_speed: List[float] = []
        economy: List[float] = []
        decoupling: List[float] = []
        recovery: List[float] = []
        for activity in activities:
            local_day = activity_local_date(activity)
            if local_day < start or local_day > end:
                continue
            if not is_running_activity(activity, include_treadmill=False):
                continue
            speed = activity.average_speed
            if (
                speed is not None
                and STANDARDIZED_SPEED_MPS[0] <= float(speed) <= STANDARDIZED_SPEED_MPS[1]
                and activity.average_heart_rate is not None
            ):
                hr_speed.append(float(activity.average_heart_rate))
            if activity.running_economy is not None:
                economy.append(float(activity.running_economy))
            if activity.decoupling_percent is not None:
                decoupling.append(float(activity.decoupling_percent))
            if (
                activity.total_training_effect is not None
                and float(activity.total_training_effect) >= 3.5
                and activity.recovery_time is not None
            ):
                hours = _recovery_hours(activity.recovery_time)
                if hours is not None:
                    recovery.append(hours)
        windows[str(window)] = {
            "hrv_rmssd": _robust(hrv),
            "resting_heart_rate": _robust(rhr),
            "sleep_hours": _robust(sleep),
            "body_battery_max": _robust(battery),
            "hr_at_standardized_speed": _robust(hr_speed),
            "running_economy": _robust(economy),
            "aerobic_decoupling": _robust(decoupling),
            "recovery_after_hard_h": _robust(recovery),
        }
    return {
        "as_of": day.isoformat(),
        "baseline_ends": (day - timedelta(days=1)).isoformat(),
        "windows_days": list(BASELINE_WINDOWS),
        "primary_window_days": 28,
        "metrics": windows["28"],
        "by_window": windows,
        "method": "median_mad_percentiles",
        "limitations": [
            "baseline_excludes_as_of_day",
            "treadmill_excluded_from_running_baselines",
            "missing_values_are_omitted_not_imputed",
        ],
    }
