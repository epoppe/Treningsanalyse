"""Transparent muskel-/skjelett-readiness. Ikke skadeprediksjon eller diagnose."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, func
from sqlalchemy.orm import Session, joinedload

from ..database.models.activity import Activity
from ..database.models.coaching_v5 import AthleteFeedback
from ..storage import DataStorage
from ..utils.activity_filters import is_running_activity
from .coaching_clock import assessment_time, local_date_of
from .cross_training_load_service import CrossTrainingLoadService
from .daily_check_service import DailyCheckService
from .ppap_metrics_service import PpapMetricsService

PAIN_CAUTION = 3
PAIN_LOW = 5


class MusculoskeletalReadinessService:
    def __init__(
        self,
        db: Session,
        storage: Optional[DataStorage] = None,
        ppap: Optional[PpapMetricsService] = None,
    ):
        self.db = db
        self.storage = storage
        self._ppap = ppap or PpapMetricsService(db, storage)
        self._cross = CrossTrainingLoadService(db)
        self._checks = DailyCheckService(db)

    def assess(self, day: Optional[date] = None, *, assessed_at: Optional[datetime] = None) -> Dict[str, Any]:
        day = day or date.today()
        assessed = assessed_at or assessment_time(day)
        evidence: List[str] = []
        score = 80.0
        confidence = 0.4

        runs = self._runs(day, 7)
        prior = self._runs(day - timedelta(days=7), 7)
        vol7 = sum((a.duration or 0) for a in runs) / 60.0
        vol_prior = sum((a.duration or 0) for a in prior) / 60.0
        if vol_prior and vol7 > vol_prior * 1.4:
            score -= 15
            evidence.append("recent_running_volume_spike")
        hard = [a for a in runs if (a.total_training_effect or 0) >= 3.5]
        if len(hard) >= 3:
            score -= 15
            evidence.append("high_recent_intensity")
        long_runs = [a for a in runs if (a.duration or 0) >= 75 * 60]
        if long_runs:
            evidence.append("recent_long_run_load")
            if (day - long_runs[-1].start_time.date()).days <= 1:
                score -= 10

        cadences = [float(a.average_running_cadence) for a in runs if a.average_running_cadence]
        if len(cadences) >= 3:
            mean_c = sum(cadences) / len(cadences)
            latest = cadences[0]
            if mean_c and abs(latest - mean_c) / mean_c > 0.08:
                score -= 8
                evidence.append("cadence_form_change")
            confidence = max(confidence, 0.55)

        check = self._checks.for_day(day, assessed_at=assessed)
        feedback = self._same_day_feedback(day, assessed)
        feedback_status = "unknown"
        if check is not None:
            feedback_status = "today"
            confidence = max(confidence, 0.6)
            if check.pain is not None:
                if check.pain > PAIN_LOW:
                    score = min(score, 35)
                    evidence.append("pain_above_conservative_threshold")
                elif check.pain > PAIN_CAUTION:
                    score -= 20
                    evidence.append("pain_caution")
            if check.legs == "heavy":
                score -= 8
                evidence.append("heavy_legs")
            if check.illness is True:
                score = min(score, 35)
                evidence.append("illness_reported_today")
        elif feedback is not None:
            feedback_status = "today"
            confidence = max(confidence, 0.6)
            if feedback.rpe and feedback.rpe >= 8:
                score -= 8
                evidence.append("high_rpe")
            if feedback.pain is not None:
                if feedback.pain > PAIN_LOW:
                    score = min(score, 35)
                    evidence.append("pain_above_conservative_threshold")
                elif feedback.pain > PAIN_CAUTION:
                    score -= 20
                    evidence.append("pain_caution")
            if feedback.legs == "heavy":
                score -= 8
                evidence.append("heavy_legs")
        else:
            stale = self._latest_feedback(day, assessed)
            previous_check = self._checks.latest_before(day)
            if stale is not None or previous_check is not None:
                feedback_status = "stale_needs_reassessment"
                evidence.append("previous_feedback_needs_reassessment")

        strength = self._recent_strength(day)
        if strength:
            score -= 12
            evidence.append("recent_heavy_leg_strength")

        if not runs and not feedback:
            evidence.append("sparse_musculoskeletal_inputs")
            confidence = min(confidence, 0.3)

        if score >= 70:
            label = "good"
        elif score >= 50:
            label = "caution"
        else:
            label = "low"
        return {
            "musculoskeletal_readiness": label,
            "evidence": evidence,
            "confidence": round(confidence, 2),
            "guardrail": "conservative_easy_or_rest" if label == "low" else (
                "avoid_hard_if_pain" if label == "caution" else None
            ),
            "note": "Not a medical diagnosis or injury prediction.",
            "feedback_status": feedback_status,
        }

    def _runs(self, end: date, window: int) -> List[Activity]:
        start = end - timedelta(days=window - 1)
        rows = (
            self.db.query(Activity)
            .options(joinedload(Activity.activity_type))
            .filter(
                and_(
                    func.date(Activity.start_time) >= start,
                    func.date(Activity.start_time) <= end,
                )
            )
            .order_by(Activity.start_time.desc())
            .all()
        )
        return [a for a in rows if is_running_activity(a, include_treadmill=True)]

    def _recorded_local_date(self, recorded_at: Optional[datetime]) -> Optional[date]:
        if recorded_at is None:
            return None
        instant = recorded_at if recorded_at.tzinfo else recorded_at.replace(tzinfo=timezone.utc)
        return local_date_of(instant)

    def _same_day_feedback(self, day: date, assessed_at: datetime) -> Optional[AthleteFeedback]:
        rows = (
            self.db.query(AthleteFeedback)
            .order_by(AthleteFeedback.recorded_at.desc())
            .all()
        )
        cutoff = assessed_at if assessed_at.tzinfo else assessed_at.replace(tzinfo=timezone.utc)
        for row in rows:
            recorded = row.recorded_at
            if recorded is None:
                continue
            instant = recorded if recorded.tzinfo else recorded.replace(tzinfo=timezone.utc)
            if instant > cutoff.astimezone(timezone.utc):
                continue
            if self._recorded_local_date(instant) == day:
                return row
        return None

    def _latest_feedback(self, day: date, assessed_at: datetime) -> Optional[AthleteFeedback]:
        rows = (
            self.db.query(AthleteFeedback)
            .order_by(AthleteFeedback.recorded_at.desc())
            .all()
        )
        cutoff = assessed_at if assessed_at.tzinfo else assessed_at.replace(tzinfo=timezone.utc)
        for row in rows:
            recorded = row.recorded_at
            if recorded is None:
                continue
            instant = recorded if recorded.tzinfo else recorded.replace(tzinfo=timezone.utc)
            if instant > cutoff.astimezone(timezone.utc):
                continue
            recorded_day = self._recorded_local_date(instant)
            if recorded_day is not None and recorded_day < day:
                return row
        return None

    def _recent_strength(self, day: date) -> bool:
        start = day - timedelta(days=1)
        rows = (
            self.db.query(Activity)
            .options(joinedload(Activity.activity_type))
            .filter(
                and_(
                    func.date(Activity.start_time) >= start,
                    func.date(Activity.start_time) <= day,
                )
            )
            .all()
        )
        for activity in rows:
            analysis = self._cross.analyze(activity)
            if analysis.get("modality") == "strength" and analysis.get("musculoskeletal_load") == "high":
                return True
        return False
