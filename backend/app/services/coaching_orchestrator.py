"""Canonical coaching workflow. Owns transactions; no physiological logic here."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..schemas.coaching import DetailLevel, coerce_enum
from ..storage import DataStorage
from .athlete_state_service import AthleteStateService
from .calibration_snapshot_service import CalibrationSnapshotService
from .coaching_model_health_service import CoachingModelHealthService
from .coaching_model_registry import CoachingModelRegistry
from .coaching_request_cache import cache_key, coaching_request_cache, get_or_set
from .coaching_tx import coaching_transaction
from .context_adjusted_trend_service import ContextAdjustedTrendService
from .load_variability_service import LoadVariabilityService
from .next_best_workout_service import NextBestWorkoutService
from .personalization_stability_service import PersonalizationStabilityService
from .plan_adaptation_service import PlanAdaptationService
from .ppap_metrics_service import PpapMetricsService
from .projected_athlete_state_service import ProjectedAthleteStateService
from .recommendation_ledger_service import RecommendationLedgerService
from .shadow_recommendation_service import ShadowRecommendationService
from .training_availability_service import TrainingAvailabilityService
from .weekly_plan_service import WeeklyPlanService
from .decision_explanation_service import DecisionExplanationService
from .coaching_health_service import CoachingHealthService
from .plan_stability import PlanRobustnessService, PlanStabilityService
from .personalization_evidence_policy import PersonalizationEvidencePolicy
from .evidence_quality_propagation import apply_data_quality_to_evidence
from .phase_timing import measure_phase


def latest_execution_on_or_before(db: Session, day: date):
    """Latest execution whose link date is on or before `day`."""
    from ..database.models.coaching_v5 import RecommendationExecution

    return (
        db.query(RecommendationExecution)
        .filter(func.date(RecommendationExecution.linked_at) <= day.isoformat())
        .order_by(RecommendationExecution.linked_at.desc(), RecommendationExecution.id.desc())
        .first()
    )


class CoachingOrchestrator:
    def __init__(
        self,
        db: Session,
        storage: Optional[DataStorage] = None,
        goal: Optional[Dict[str, Any]] = None,
    ):
        self.db = db
        self.storage = storage
        self.goal = goal
        self._ppap = PpapMetricsService(db, storage)

    def preview_decision(
        self,
        day: Optional[date] = None,
        *,
        include_treadmill: bool = False,
        goal: Optional[Dict[str, Any]] = None,
        detail: str = "concise",
    ) -> Dict[str, Any]:
        """Never persist recommendation/plan/calibration."""
        with coaching_request_cache():
            return self._build(
                day or date.today(),
                include_treadmill=include_treadmill,
                goal=goal or self.goal,
                persist=False,
                detail=detail,
            )

    def generate_live_decision(
        self,
        day: Optional[date] = None,
        *,
        include_treadmill: bool = False,
        goal: Optional[Dict[str, Any]] = None,
        detail: str = "concise",
        update_calibration: bool = False,
        run_shadow: bool = True,
    ) -> Dict[str, Any]:
        """Atomic live decision: recommendation + plan (+ optional calibration)."""
        day = day or date.today()
        with coaching_request_cache():
            with coaching_transaction(self.db):
                return self._build(
                    day,
                    include_treadmill=include_treadmill,
                    goal=goal or self.goal,
                    persist=True,
                    detail=detail,
                    update_calibration=update_calibration,
                    run_shadow=run_shadow,
                    commit=False,
                )

    def recommend_next_session(
        self,
        day: Optional[date] = None,
        *,
        include_treadmill: bool = False,
        persist: Optional[bool] = None,
        goal: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        day = day or date.today()
        should_persist = persist if persist is not None else day >= date.today()
        if should_persist:
            brief = self.generate_live_decision(
                day,
                include_treadmill=include_treadmill,
                goal=goal,
                detail="concise",
                run_shadow=False,
            )
        else:
            brief = self.preview_decision(
                day,
                include_treadmill=include_treadmill,
                goal=goal,
                detail="standard",
            )
        rec = brief.get("recommendation") or {}
        return {
            "status": "ok",
            "date": day.isoformat(),
            "current_recommendation_id": brief.get("current_recommendation_id"),
            "persisted": bool(brief.get("persisted")),
            **rec,
        }

    def training_decision_brief(
        self,
        day: Optional[date] = None,
        *,
        persist: Optional[bool] = None,
        detail: str = "concise",
        goal: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        day = day or date.today()
        should_persist = persist if persist is not None else day >= date.today()
        if should_persist:
            return self.generate_live_decision(day, goal=goal, detail=detail)
        return self.preview_decision(day, goal=goal, detail=detail)

    def _build(
        self,
        day: date,
        *,
        include_treadmill: bool,
        goal: Optional[Dict[str, Any]],
        persist: bool,
        detail: str,
        update_calibration: bool = False,
        run_shadow: bool = False,
        commit: bool = True,
    ) -> Dict[str, Any]:
        detail_level = coerce_enum(DetailLevel, detail, DetailLevel.CONCISE)
        key = cache_key(as_of_date=day, include_treadmill=include_treadmill, goal=goal)

        with measure_phase("CoachingModelHealthService.assess"):
            health = get_or_set(
                "model_health",
                key,
                lambda: CoachingModelHealthService(self.db, self.storage).assess(day),
            )
        with measure_phase("AthleteStateService.build_state"):
            state = get_or_set(
                "athlete_state",
                key,
                lambda: AthleteStateService(self.db, self.storage, self._ppap).build_state(day),
            )
        next_svc = NextBestWorkoutService(self.db, self.storage, self._ppap, goal=goal)
        with measure_phase("NextBestWorkoutService.recommend"):
            recommendation = next_svc.recommend(
                day,
                include_treadmill=include_treadmill,
                goal=goal,
                model_health=health.get("status"),
            )
        # Separate uncertainty semantics
        data_quality = self._data_quality(state, health, recommendation)
        evidence_strength = float(recommendation.get("evidence_strength") or 0.0)
        decision_confidence = float(
            recommendation.get("decision_confidence")
            or recommendation.get("recommendation_confidence")
            or recommendation.get("confidence")
            or 0.0
        )
        with measure_phase("CoachingHealthService.report"):
            system_health = get_or_set(
                "system_health",
                key,
                lambda: CoachingHealthService(self.db, self._ppap).report(day),
            )
        freshness = (system_health.get("checks") or {}).get("data_freshness") or {}
        quality_adj = apply_data_quality_to_evidence(
            evidence_strength,
            decision_confidence,
            freshness,
            data_quality_score=data_quality if isinstance(data_quality, (int, float)) else None,
        )
        evidence_strength = quality_adj["evidence_strength"]
        decision_confidence = quality_adj["decision_confidence"]
        recommendation = {
            **recommendation,
            "data_quality": data_quality,
            "evidence_strength": evidence_strength,
            "decision_confidence": decision_confidence,
            # compatibility aliases
            "recommendation_confidence": decision_confidence,
            "confidence": decision_confidence,
            "quality_propagation": {
                "decision_changed": quality_adj["decision_changed"],
                "confidence_reduced": quality_adj["confidence_reduced"],
                "quality_factors": quality_adj["quality_factors"],
            },
        }

        if persist and update_calibration:
            CalibrationSnapshotService(self.db).update_from_calibration(as_of_date=day, commit=commit)

        with measure_phase("WeeklyPlanService.build"):
            weekly = WeeklyPlanService(self.db, self.storage, self._ppap, goal=goal).build(
                day,
                goal=goal,
                include_treadmill=include_treadmill,
                persist=persist,
                next_rec=recommendation,
                commit=commit,
            )
        with measure_phase("PlanAdaptationService.assess"):
            adaptation = PlanAdaptationService(self.db, self.storage, self._ppap, goal=goal).assess(
                day,
                plan=weekly,
                persist=persist,
                commit=commit,
            )

        ledger = RecommendationLedgerService(self.db)
        recorded = None
        if persist:
            latest = ledger.get_latest_active_recommendation(as_of_date=day)
            if latest:
                recorded = ledger.supersede_recommendation(
                    latest["id"],
                    recommendation,
                    as_of_date=day,
                    athlete_state=state,
                    weekly_plan=weekly,
                    model_health=health.get("status"),
                    commit=commit,
                )["current"]
            else:
                recorded = ledger.record_recommendation(
                    recommendation,
                    as_of_date=day,
                    persist=True,
                    athlete_state=state,
                    weekly_plan=weekly,
                    model_health=health.get("status"),
                    data_quality={"score": data_quality},
                    commit=commit,
                )
        else:
            recorded = ledger.record_recommendation(
                recommendation,
                as_of_date=day,
                persist=False,
                athlete_state=state,
                weekly_plan=weekly,
                model_health=health.get("status"),
                data_quality={"score": data_quality},
                commit=False,
            )

        shadow = None
        if persist and run_shadow:
            shadow = ShadowRecommendationService(self.db, self.storage).record_shadow(
                day=day,
                production=recommendation,
                production_recommendation_id=recorded.get("id") if recorded else None,
                commit=commit,
            )

        availability = TrainingAvailabilityService(self.db).constraints_for_week(day)
        projected = ProjectedAthleteStateService(self.db, self.storage, self._ppap).project(
            day, day + timedelta(days=6), planned_sessions=weekly.get("sessions") or []
        )
        with measure_phase("PersonalizationStabilityService.assess"):
            stability = PersonalizationStabilityService(self.db).assess(as_of_date=day)
        registry = CoachingModelRegistry(self.db).get_active("ranker")
        with measure_phase("DecisionExplanationService.build"):
            explanation = DecisionExplanationService().build(
                recommendation,
                context={
                    "tsb": (recommendation.get("context_summary") or {}).get("tsb"),
                    "readiness": (recommendation.get("context_summary") or {}).get("readiness"),
                    "hrv_delta_pct": (recommendation.get("context_summary") or {}).get("hrv_delta_pct"),
                    "as_of_date": day,
                    "metric_ages": {},
                    "data_freshness": freshness,
                    "data_quality": data_quality,
                    "evidence_strength": evidence_strength,
                    "decision_confidence": decision_confidence,
                },
                as_of=day.isoformat(),
            )
        robustness = PlanRobustnessService().score(weekly.get("sessions") or [])
        plan_stability = PlanStabilityService().from_history(self.db, as_of=day)

        load_var = None
        trends = None
        if detail_level in {DetailLevel.STANDARD, DetailLevel.DIAGNOSTIC}:
            with measure_phase("LoadVariabilityService.analyze"):
                load_var = LoadVariabilityService(self.db, self.storage, self._ppap).analyze(day)
            with measure_phase("ContextAdjustedTrendService.analyze_performance_bundle"):
                trends = ContextAdjustedTrendService(self.db, self.storage).analyze_performance_bundle(
                    end_date=day
                )

        from ..database.models.coaching_v5 import RecommendationExecution, RecommendationRecord
        from .athlete_feedback_service import AthleteFeedbackService

        rec_count = self.db.query(RecommendationRecord).count()
        exec_count = self.db.query(RecommendationExecution).count()
        personalization_level = PersonalizationEvidencePolicy().assess(
            sample_count=rec_count,
            evidence_strength=evidence_strength,
            prospective=True,
            as_of=day,
        )
        recent_exec = latest_execution_on_or_before(self.db, day)
        recent_feedback = AthleteFeedbackService(self.db).on_or_before(day, limit=1)

        brief = {
            "status": "ok",
            "date": day.isoformat(),
            "persisted": bool(recorded and recorded.get("persisted")),
            "current_recommendation_id": recorded.get("id") if recorded else None,
            "athlete_state_summary": self._state_summary(state),
            "goal": recommendation.get("goal"),
            "training_phase": recommendation.get("training_phase"),
            "recommendation": {
                "workout_type": recommendation.get("workout_type"),
                "duration_min": recommendation.get("duration_min"),
                "target_hr": recommendation.get("target_hr"),
                "target_pace": recommendation.get("target_pace"),
                "rationale": recommendation.get("rationale"),
                "decision_status": recommendation.get("decision_status"),
                "safe_alternatives": recommendation.get("safe_alternatives"),
                "data_quality": data_quality,
                "evidence_strength": evidence_strength,
                "decision_confidence": decision_confidence,
                "recommendation_confidence": decision_confidence,
                "assessment_at": recommendation.get("assessment_at"),
                "advice_timing": recommendation.get("advice_timing"),
                "trained_today": recommendation.get("trained_today"),
                "day_check": recommendation.get("day_check"),
                "signals": recommendation.get("signals"),
                "conditional_alternative": recommendation.get("conditional_alternative"),
                "context_summary": recommendation.get("context_summary"),
            },
            "why": explanation.get("top_reasons"),
            "guardrails": explanation.get("guardrails_triggered"),
            "decision_explanation": explanation,
            "workout_prescription": recommendation.get("workout_prescription"),
            "plan": {
                "plan_id": weekly.get("plan_id"),
                "version": weekly.get("version"),
                "week_objective": weekly.get("week_objective"),
                "sessions": [
                    {
                        "day_offset": s.get("day_offset"),
                        "type": s.get("type"),
                        "duration_min": s.get("duration_min"),
                    }
                    for s in weekly.get("sessions") or []
                ],
            },
            "plan_stability": plan_stability.get("status"),
            "plan_stability_detail": plan_stability,
            "plan_robustness": robustness.get("robustness_score"),
            "system_health": system_health.get("status"),
            "key_evidence": (recommendation.get("decision_trace") or [])[:5],
            "warnings": list(health.get("warnings") or []) + list(system_health.get("issues") or []),
            "model_provenance": (recorded or {}).get("provenance"),
            "active_model": registry,
            "model_health": health.get("status"),
            "data_freshness": explanation.get("data_freshness") or freshness,
            "personalization_stability": stability.get("status"),
            "evidence": {
                "data_quality": data_quality,
                "personalization_level": personalization_level.get("level"),
                "decision_confidence": decision_confidence,
                "evidence_strength": evidence_strength,
                "confidence_reduced": quality_adj["confidence_reduced"],
                "quality_factors": quality_adj["quality_factors"],
            },
            "availability_constraints": [
                {
                    "date": c.get("date"),
                    "available": c.get("available"),
                    "max_duration_min": c.get("max_duration_min"),
                    "avoid_hard": c.get("avoid_hard"),
                }
                for c in availability
                if not c.get("available") or c.get("max_duration_min") or c.get("avoid_hard")
            ][:7],
            "projected_week": {
                "state_type": projected.get("state_type"),
                "uncertainty": projected.get("uncertainty"),
                "simulation": weekly.get("simulation"),
            },
            "plan_adaptation": {
                "plan_status": adaptation.get("plan_status"),
                "changes": adaptation.get("changes"),
                "reason": adaptation.get("reason"),
            },
            "prospective_learning": {
                "recorded_recommendations": rec_count,
                "evaluated_outcomes": exec_count,
            },
            "shadow": shadow,
            "detail": detail_level.value,
        }

        if detail_level != DetailLevel.CONCISE:
            brief["athlete_state"] = state
            brief["candidate_workouts"] = recommendation.get("candidate_workouts")
            brief["decision_trace"] = recommendation.get("decision_trace")
            brief["recent_execution"] = (
                {
                    "execution_status": recent_exec.execution_status,
                    "planned_type": recent_exec.planned_type,
                    "actual_type": recent_exec.actual_type,
                    "overall_adherence": recent_exec.overall_adherence,
                }
                if recent_exec
                else None
            )
            brief["recent_feedback"] = recent_feedback[0] if recent_feedback else None
            brief["load_variability"] = load_var
            brief["context_adjusted_trends"] = trends
        if detail_level == DetailLevel.DIAGNOSTIC:
            brief["weekly_plan_full"] = weekly
            brief["adaptation_full"] = adaptation
            brief["health_checks"] = health.get("checks")
        return brief

    @staticmethod
    def _state_summary(state: Dict[str, Any]) -> Dict[str, Any]:
        out = {}
        for key in ("fitness", "recovery", "fatigue"):
            dim = state.get(key) or {}
            out[key] = {"value": dim.get("value"), "trend": dim.get("trend")}
        return out

    @staticmethod
    def _data_quality(state: Dict[str, Any], health: Dict[str, Any], recommendation: Dict[str, Any]) -> float:
        signals = [
            (state.get("recovery") or {}).get("value") is not None,
            recommendation.get("context_summary", {}).get("tsb") is not None
            or (recommendation.get("context_summary") or {}).get("readiness") is not None,
            health.get("checks", {}).get("hrv_delta_present"),
            health.get("checks", {}).get("ctl_present"),
        ]
        present = sum(1 for s in signals if s)
        score = present / max(len(signals), 1)
        if health.get("status") == "insufficient_data":
            score = min(score, 0.35)
        elif health.get("status") == "degraded":
            score = min(score, 0.65)
        return round(score, 2)
