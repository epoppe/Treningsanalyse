"""Neste beste økt — evidensbasert anbefaling med kalibrerte terskler og ranking."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, func
from sqlalchemy.orm import Session, joinedload

from ..database.models.activity import Activity
from ..storage import DataStorage
from ..utils.activity_filters import is_running_activity
from .activity_time import activity_local_date
from .adaptive_threshold_service import AdaptiveThresholdService
from .athlete_calibration_service import AthleteCalibrationService
from .coaching_clock import activity_end_utc, assessment_time, as_utc, hours_since
from .coaching_constants import (
    HARD_DAYS_7D_MAX,
    READINESS_REST_FLOOR,
    TSB_RECOVERY_FLOOR,
)
from .daily_check_service import DailyCheckService
from .coaching_decision_metrics_service import CoachingDecisionMetricsService
from .coaching_session_types import HARD_SESSION_TYPES, HARD_WORKOUT_TYPES
from .goal_context_service import GoalContextService
from .intensity_prescription_service import IntensityPrescriptionService
from .load_variability_service import LoadVariabilityService
from .metric_evidence import confidence_from_sample_count
from .musculoskeletal_readiness_service import MusculoskeletalReadinessService
from .ppap_metrics_service import PpapMetricsService
from .prospective_outcome_lookup import ProspectiveOutcomeLookup
from .race_capability_service import RaceCapabilityService
from .session_classifier_service import SessionClassifierService
from .session_quality_service import EASY_TYPES
from .training_phase_service import TrainingPhaseService
from .trend_analysis_service import TrendAnalysisService
from .workout_candidate_ranker import WorkoutCandidateRanker
from .workout_prescription_service import WorkoutPrescriptionService

# Re-eksport for bakoverkompatibilitet (backtest, tester, etc.)
__all__ = ["HARD_SESSION_TYPES", "HARD_WORKOUT_TYPES", "NextBestWorkoutService"]

MIN_RECOVERY_HOURS_AFTER_HARD = 36


class NextBestWorkoutService:
    """Utvider coaching-beslutninger med personlig kalibrering, fase og ranking."""

    def __init__(
        self,
        db: Session,
        storage: Optional[DataStorage] = None,
        ppap: Optional[PpapMetricsService] = None,
        goal: Optional[Dict[str, Any]] = None,
    ):
        self.db = db
        self.storage = storage
        self._goal_override = goal
        self._ppap = ppap or PpapMetricsService(db, storage)
        self._decision = CoachingDecisionMetricsService(self.db, self._ppap)
        self._classifier = SessionClassifierService(self.db, storage)
        self._trends = TrendAnalysisService(self.db, storage)
        self._thresholds = AdaptiveThresholdService(self.db, storage)
        self._load_var = LoadVariabilityService(self.db, storage, self._ppap)
        self._calibration = AthleteCalibrationService(self.db, storage, self._ppap)
        self._intensity = IntensityPrescriptionService(self.db, storage, self._ppap)
        self._goals = GoalContextService(self.db, storage, self._ppap, goal=goal)
        self._phase = TrainingPhaseService(self.db, storage, self._ppap, goal=goal)
        self._race = RaceCapabilityService(self.db, storage, self._ppap, goal=goal)
        self._ranker = WorkoutCandidateRanker()
        self._prescription = WorkoutPrescriptionService(self.db, storage, self._ppap)
        self._ms = MusculoskeletalReadinessService(self.db, storage, self._ppap)
        self._prospective = ProspectiveOutcomeLookup(self.db)
        self._checks = DailyCheckService(self.db)
        self._cal_cache: Dict[date, Dict[str, Dict[str, Any]]] = {}

    def recommend(
        self,
        day: Optional[date] = None,
        *,
        include_treadmill: bool = False,
        engine: str = "auto",
        goal: Optional[Dict[str, Any]] = None,
        model_health: Optional[str] = None,
        assessed_at: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        day = day or date.today()
        context = self._build_context(
            day,
            include_treadmill=include_treadmill,
            goal=goal,
            assessed_at=assessed_at,
        )
        workout_type, rationale, contraindications, decision_trace = self._decide(context)
        evidence_strength = self._evidence_strength(context, contraindications)
        context["evidence_strength"] = evidence_strength

        prospective = self._prospective.historical_by_type(as_of=day)
        ranking = self._ranker.rank(context, prospective_outcomes=prospective)
        used_engine = "cascade"
        rec_conf = evidence_strength
        if engine in {"auto", "ranked"} and not ranking.get("use_rule_fallback"):
            selected = ranking.get("selected")
            if selected:
                workout_type = selected
                used_engine = "ranked"
                rec_conf = float(ranking.get("recommendation_confidence") or evidence_strength)
                rationale = list(rationale) + [f"ranked among eligible: {ranking.get('ranked_eligible')}"]
                decision_trace.append(
                    {
                        "factor": "candidate_ranking",
                        "value": selected,
                        "effect": "selected_eligible_workout",
                        "close_race": ranking.get("close_race"),
                    }
                )
        elif ranking.get("use_rule_fallback"):
            rationale = list(rationale) + ["ranking evidence insufficient — rule cascade fallback"]

        if ranking.get("close_race"):
            rec_conf = min(rec_conf, rec_conf * 0.85)

        decision_status, safe_alts, workout_type, rec_conf = self._decision_status(
            context,
            ranking,
            workout_type,
            rec_conf,
            evidence_strength,
            model_health,
        )

        phase_name = (context.get("training_phase") or {}).get("phase")
        prescription = self._prescription.prescribe(
            workout_type,
            day=day,
            phase=phase_name,
            include_treadmill=include_treadmill,
        )
        duration_min, target_hr, target_pace = self._targets(workout_type, context, prescription)
        duration_min, prescription = self._apply_day_limits(workout_type, duration_min, prescription, context)
        alternative = self._conditional_alternative(context, workout_type, safe_alts)
        ms = context.get("musculoskeletal") or {}
        signals = self._signals(context, decision_trace)

        return {
            "workout_type": workout_type,
            "duration_min": duration_min,
            "target_hr": target_hr,
            "target_pace": target_pace,
            "priority": context.get("priority", "aerobic_volume"),
            "confidence": round(rec_conf, 2),
            "evidence_strength": round(evidence_strength, 2),
            "recommendation_confidence": round(rec_conf, 2),
            "decision_status": decision_status,
            "safe_alternatives": safe_alts,
            "rationale": rationale,
            "contraindications": contraindications,
            "decision_trace": decision_trace,
            "decision": workout_type,
            "alternative": alternative,
            "load_variability": context.get("load_variability"),
            "workout_prescription": prescription,
            "candidate_workouts": ranking.get("candidates"),
            "decision_engine": used_engine,
            "goal": context.get("goal"),
            "training_phase": context.get("training_phase"),
            "race_capability": {
                "event": (context.get("race_capability") or {}).get("event"),
                "primary_gap": (context.get("race_capability") or {}).get("primary_gap"),
            },
            "musculoskeletal_readiness": ms,
            "context_summary": {
                "readiness": context.get("readiness"),
                "tsb": context.get("tsb"),
                "hard_days_7d": context.get("hard_days_7d"),
                "training_block": context.get("training_block"),
                "top_limiter": context.get("top_limiter"),
                "acwr_diagnostic": context.get("acwr"),
                "hrv_delta_pct": context.get("hrv_delta_pct"),
                "as_of_date": day.isoformat(),
                "lookahead_bound": day.isoformat(),
                "assessment_at": context.get("assessment_at"),
                "advice_timing": context.get("advice_timing"),
                "trained_today": context.get("trained_today"),
            },
            "assessment_at": context.get("assessment_at"),
            "advice_timing": context.get("advice_timing"),
            "trained_today": context.get("trained_today"),
            "day_check": context.get("day_check"),
            "signals": signals,
            "conditional_alternative": alternative,
        }

    @staticmethod
    def _decision_status(
        context: Dict[str, Any],
        ranking: Dict[str, Any],
        workout_type: str,
        rec_conf: float,
        evidence_strength: float,
        model_health: Optional[str],
    ) -> Tuple[str, List[Dict[str, str]], str, float]:
        missing_hrv = context.get("hrv_delta_pct") is None
        missing_critical = missing_hrv and context.get("readiness") is None
        close = bool(ranking.get("close_race"))
        health_degraded = model_health in {"degraded", "insufficient_data"}
        ms = context.get("musculoskeletal") or {}
        ms_low = ms.get("musculoskeletal_readiness") == "low"
        eligible = [
            name for name in (ranking.get("ranked_eligible") or [])
            if NextBestWorkoutService._workout_allowed(name, context)
        ]
        hard = {"threshold", "vo2_intervals", "race_pace"}
        mixed = len(eligible) >= 2 and (eligible[0] in hard) != (eligible[1] in hard)
        # Manglende HRV alene er ikke grunn til å avstå eller hvile.
        abstain = (
            missing_critical
            or health_degraded
            or evidence_strength < 0.35
            or (close and mixed)
            or (close and evidence_strength < 0.55)
            or ms_low
        )
        weak = close or evidence_strength < 0.5 or (context.get("readiness") is None) or missing_hrv
        if not NextBestWorkoutService._workout_allowed(workout_type, context):
            workout_type = "rest" if context.get("rest_required") or context.get("trained_today_hard") else "easy_run"
            if not NextBestWorkoutService._workout_allowed(workout_type, context):
                workout_type = "rest"
        if abstain:
            status = "abstain"
            rec_conf = min(rec_conf, 0.35)
            if workout_type in hard:
                workout_type = "easy_run" if NextBestWorkoutService._workout_allowed("easy_run", context) else "rest"
            # Avståelse fra en hard økt skal ikke gjøre den samme økten til et trygt alternativ.
            eligible = [name for name in eligible if name not in hard]
        elif weak:
            status = "weak_preference"
        else:
            status = "recommend"
        safe_alts = NextBestWorkoutService._safe_alternatives(context, workout_type, eligible)
        if missing_hrv:
            rec_conf = min(rec_conf, rec_conf * 0.9)
        return status, safe_alts, workout_type, rec_conf

    @staticmethod
    def _workout_allowed(workout: str, context: Dict[str, Any]) -> bool:
        allowed, _reason = WorkoutCandidateRanker._eligible(workout, context)
        return bool(allowed)

    @staticmethod
    def _safe_alternatives(
        context: Dict[str, Any],
        workout_type: str,
        eligible: List[str],
    ) -> List[Dict[str, str]]:
        options = []
        for name in eligible:
            if name == workout_type:
                continue
            if not NextBestWorkoutService._workout_allowed(name, context):
                continue
            options.append({
                "workout_type": name,
                "condition": NextBestWorkoutService._alternative_condition(name, context),
            })
            if len(options) == 1:
                break
        return options

    @staticmethod
    def _alternative_condition(workout: str, context: Dict[str, Any]) -> str:
        if workout == "rest":
            return "Velg hvile hvis oppvarmingen kjennes tung, eller hvis smerte eller sykdom kommer til."
        if context.get("day_check", {}) and context["day_check"].get("available_minutes") is not None:
            return "Passer hvis du har mindre tid eller kjenner deg tyngre enn ventet."
        if workout in {"easy_run", "recovery_run"}:
            return "Passer hvis du vil bevege deg, men ikke ta den planlagte belastningen."
        return "Passer bare hvis de samme begrensningene fortsatt er oppfylt."

    def _params(self, day: date) -> Dict[str, Dict[str, Any]]:
        if day not in self._cal_cache:
            calibration = self._calibration.calibrate_all(end_date=day, lookback_days=90)
            self._cal_cache[day] = self._calibration.resolve_parameters(
                end_date=day,
                calibration=calibration,
            )
        return self._cal_cache[day]

    def _build_context(
        self,
        day: date,
        *,
        include_treadmill: bool,
        goal: Optional[Dict[str, Any]] = None,
        assessed_at: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        assessed = assessment_time(day, now=assessed_at)
        readiness = self._ppap.get_readiness_component(day, "readiness.total_score")
        tsb = self._ppap.get_decision_tsb(day)
        ctl = self._ppap.get_ctl(day)
        atl = self._ppap.get_atl(day)
        hrv_delta = self._ppap.get_hrv_delta_pct(day)
        rhr_delta = self._ppap.get_rhr_delta_bpm(day)
        sleep_debt = self._ppap.get_sleep_debt_hours(day, 7)
        block = self._decision.get_training_block(day)
        limiters = self._decision.get_limiting_factors(day)
        top_limiter = max(limiters, key=limiters.get) if limiters else None
        # Mølle og annen trening teller i belastning, også når fart utelater mølle.
        hard_days_7d, hard_days_14d = self._hard_day_counts(day, assessed_at=assessed)
        last_hard = self._last_hard_session(day, assessed_at=assessed)
        lt1 = self._thresholds.estimate_lt1(end_date=day, include_treadmill=include_treadmill)
        ctl_trend = self._trends.analyze_metric("ctl", end_date=day, window_days=28)
        load_variability = self._load_var.analyze(day)
        params = self._params(day)
        goal_ctx = self._goals.build(day, goal=goal or self._goal_override)
        phase = self._phase.determine(day, goal=goal or self._goal_override)
        race = self._race.assess(day, goal=goal or self._goal_override)

        acwr = self._ppap.get_acwr(day)
        load_ratio = acwr
        rapid_ratio = load_variability.get("rapid_load_ratio_vs_prior_window")

        hours_since = last_hard.get("hours_since") if last_hard else None
        spacing = params["hard_session_spacing_hours"]
        hrv_warn = params["hrv_drop_warning_pct"]
        rhr_warn = params["rhr_rise_warning_bpm"]
        tsb_range = params["tsb_hard_session_range"]
        tsb_lo, tsb_hi = self._range_values(tsb_range)
        load_inc = params["load_increase_ratio_caution"]

        rest_required = readiness is not None and readiness < READINESS_REST_FLOOR
        recovery_required = tsb is not None and tsb < TSB_RECOVERY_FLOOR
        hard_blocked = False
        if hours_since is not None and hours_since < float(spacing["value"]):
            hard_blocked = True
        if hrv_delta is not None and hrv_delta < float(hrv_warn["value"]):
            hard_blocked = True
        if rhr_delta is not None and rhr_delta > float(rhr_warn["value"]):
            hard_blocked = True
        if hard_days_7d >= HARD_DAYS_7D_MAX:
            hard_blocked = True
        flags = load_variability.get("flags") or []
        if "high_hard_session_density" in flags or "inadequate_recovery_spacing" in flags:
            hard_blocked = True
        if rapid_ratio is not None and float(rapid_ratio) >= float(load_inc["value"]):
            hard_blocked = True
        ms = self._ms.assess(day, assessed_at=assessed)
        if ms.get("musculoskeletal_readiness") == "low":
            hard_blocked = True
            recovery_required = True
        day_check = DailyCheckService.to_dict(self._checks.for_day(day, assessed_at=assessed))
        trained = self._trained_today(day, assessed)
        illness_today = bool(day_check and day_check.get("illness") is True)
        if day_check and day_check.get("pain") is not None and day_check["pain"] > 5:
            hard_blocked = True
            recovery_required = True
        if illness_today:
            hard_blocked = True
            rest_required = True
        if day_check and day_check.get("surplus") is not None and day_check["surplus"] <= 2:
            hard_blocked = True
        if trained.get("hard"):
            rest_required = True
            hard_blocked = True
        elif trained.get("any"):
            hard_blocked = True

        return {
            "day": day,
            "assessment_at": assessed.isoformat(),
            "advice_timing": "after_training" if trained.get("any") else "before_training",
            "trained_today": trained,
            "trained_today_hard": bool(trained.get("hard")),
            "day_check": day_check,
            "illness_today": illness_today,
            "readiness": float(readiness) if readiness is not None else None,
            "tsb": float(tsb) if tsb is not None else None,
            "ctl": float(ctl) if ctl is not None else None,
            "atl": float(atl) if atl is not None else None,
            "acwr": acwr,
            "load_ratio": load_ratio,
            "hrv_delta_pct": float(hrv_delta) if hrv_delta is not None else None,
            "rhr_delta_bpm": float(rhr_delta) if rhr_delta is not None else None,
            "sleep_debt_hours": float(sleep_debt) if sleep_debt is not None else None,
            "training_block": block,
            "limiters": limiters,
            "top_limiter": top_limiter,
            "hard_days_7d": hard_days_7d,
            "hard_days_14d": hard_days_14d,
            "last_hard_session": last_hard,
            "lt1_confidence": lt1.get("confidence", 0),
            "lt1_hr": lt1.get("lt1_hr"),
            "ctl_trend_direction": ctl_trend.get("direction"),
            "load_variability": load_variability,
            "include_treadmill": include_treadmill,
            "params": params,
            "goal": goal_ctx,
            "training_phase": phase,
            "race_capability": race,
            "hard_blocked": hard_blocked,
            "rest_required": rest_required,
            "recovery_required": recovery_required,
            "tsb_lo": tsb_lo,
            "tsb_hi": tsb_hi,
            "easy_volume_7d": self._easy_volume_minutes(day, 7, include_treadmill=True),
            "musculoskeletal": ms,
        }

    def _decide(self, ctx: Dict[str, Any]) -> Tuple[str, List[str], List[str], List[Dict[str, Any]]]:
        rationale: List[str] = []
        contraindications: List[str] = []
        trace: List[Dict[str, Any]] = []
        params = ctx.get("params") or {}

        readiness = ctx.get("readiness")
        tsb = ctx.get("tsb")
        block = ctx.get("training_block")
        phase = (ctx.get("training_phase") or {}).get("phase") or block
        load_flags = (ctx.get("load_variability") or {}).get("flags", [])
        tsb_lo = ctx.get("tsb_lo", -8.0)
        tsb_hi = ctx.get("tsb_hi", 12.0)
        spacing = params.get("hard_session_spacing_hours") or {}
        hrv_warn = params.get("hrv_drop_warning_pct") or {}
        rhr_warn = params.get("rhr_rise_warning_bpm") or {}
        easy_target = params.get("easy_volume_min_min_per_week") or {}
        density = params.get("threshold_density_max_pct") or {}
        load_inc = params.get("load_increase_ratio_caution") or {}

        if readiness is not None:
            effect = "supports_training" if readiness >= 55 else "limits_intensity"
            if readiness < READINESS_REST_FLOOR:
                effect = "requires_rest"
            trace.append({"factor": "readiness", "value": readiness, "effect": effect})

        if tsb is not None:
            effect = "supports_quality" if tsb_lo <= tsb <= tsb_hi else "limits_hard_work"
            if tsb < TSB_RECOVERY_FLOOR:
                effect = "requires_recovery"
            tsb_param = params.get("tsb_hard_session_range") or {}
            trace.append(self._trace("tsb", tsb, tsb_param, effect))

        if ctx.get("hard_days_7d") is not None:
            effect = "blocks_hard_session" if ctx["hard_days_7d"] >= 2 else "allows_quality"
            trace.append(
                {
                    "factor": "hard_sessions_last_7d",
                    "value": ctx["hard_days_7d"],
                    "effect": effect,
                }
            )

        for flag in load_flags:
            trace.append({"factor": "load_variability", "value": flag, "effect": "favors_easy_or_recovery"})

        rapid = (ctx.get("load_variability") or {}).get("rapid_load_ratio_vs_prior_window")
        if rapid is not None and load_inc:
            effect = "limits_hard_work" if rapid >= float(load_inc.get("value") or 1.5) else "allows_quality"
            trace.append(self._trace("rapid_load_change", rapid, load_inc, effect))

        # ACWR beholdes kun diagnostisk — ikke primær guardrail.
        if ctx.get("acwr") is not None:
            trace.append(
                {
                    "factor": "acwr_diagnostic",
                    "value": round(ctx["acwr"], 2),
                    "effect": "diagnostic_only_not_primary_guardrail",
                    "threshold_source": "not_used_for_decision",
                }
            )

        hrv_blocks = False
        if ctx.get("hrv_delta_pct") is not None and hrv_warn:
            effect = (
                "blocks_hard_session"
                if ctx["hrv_delta_pct"] < float(hrv_warn.get("value") or -12)
                else "allows_quality"
            )
            trace.append(self._trace("hrv_delta_pct", ctx["hrv_delta_pct"], hrv_warn, effect))
            hrv_blocks = effect == "blocks_hard_session"
            if hrv_blocks:
                contraindications.append("HRV significantly below personalized/default warning")
                rationale.append("HRV drop suggests incomplete recovery")

        rhr_blocks = False
        if ctx.get("rhr_delta_bpm") is not None and rhr_warn:
            effect = (
                "blocks_hard_session"
                if ctx["rhr_delta_bpm"] > float(rhr_warn.get("value") or 4)
                else "allows_quality"
            )
            trace.append(self._trace("rhr_delta_bpm", ctx["rhr_delta_bpm"], rhr_warn, effect))
            rhr_blocks = effect == "blocks_hard_session"
            if rhr_blocks:
                contraindications.append("RHR elevated vs baseline")

        last_hard = ctx.get("last_hard_session")
        if last_hard and last_hard.get("hours_since") is not None:
            hours_since_hard = float(last_hard["hours_since"])
            threshold_h = float(spacing.get("value") or MIN_RECOVERY_HOURS_AFTER_HARD)
            effect = "blocks_hard_session" if hours_since_hard < threshold_h else "allows_quality"
            trace.append(self._trace("hard_session_spacing", round(hours_since_hard, 1), spacing, effect))

        ms = ctx.get("musculoskeletal") or {}
        if ms.get("musculoskeletal_readiness"):
            ms_effect = "requires_recovery" if ms.get("musculoskeletal_readiness") == "low" else "background"
            trace.append({
                "factor": "musculoskeletal",
                "value": ms.get("musculoskeletal_readiness"),
                "effect": ms_effect,
                "evidence": ms.get("evidence") or [],
                "feedback_status": ms.get("feedback_status"),
            })

        if ctx.get("hrv_delta_pct") is None:
            trace.append({"factor": "hrv_delta_pct", "value": None, "effect": "missing_not_rest"})

        if ctx.get("trained_today", {}).get("any"):
            trace.append({
                "factor": "trained_today",
                "value": ctx["trained_today"],
                "effect": "blocks_new_full_session",
            })

        day_check = ctx.get("day_check")
        if day_check:
            trace.append({"factor": "day_check", "value": day_check, "effect": "self_report"})
        else:
            trace.append({"factor": "day_check", "value": None, "effect": "unknown"})

        if ctx.get("rest_required"):
            if ctx.get("illness_today"):
                rationale.append("illness reported today")
            elif ctx.get("trained_today_hard"):
                rationale.append("hard session already completed today")
            elif readiness is not None:
                rationale.append(f"readiness={readiness:.0f} indicates very low recovery")
            else:
                rationale.append("rest required by assessed constraints")
            return "rest", rationale, contraindications, trace

        if ctx.get("recovery_required"):
            if ms.get("musculoskeletal_readiness") == "low":
                rationale.append("musculoskeletal readiness is low")
            elif day_check and day_check.get("pain") is not None and day_check["pain"] > 5:
                rationale.append(f"pain={day_check['pain']} reported today")
            elif tsb is not None:
                rationale.append(f"TSB={tsb:.0f} suggests high accumulated fatigue")
            else:
                rationale.append("recovery required, training balance unknown")
            chosen = "rest" if not self._workout_allowed("recovery_run", ctx) else "recovery_run"
            return chosen, rationale, contraindications, trace

        if hrv_blocks:
            return "easy_run", rationale, contraindications, trace

        if rhr_blocks:
            return "easy_run", rationale, contraindications, trace

        if ctx.get("sleep_debt_hours") is not None and ctx["sleep_debt_hours"] > 8:
            rationale.append(f"sleep debt={ctx['sleep_debt_hours']:.1f}h")
            return "easy_run", rationale, contraindications, trace

        if "rapid_load_change" in load_flags or "monotonous_loading" in load_flags:
            rationale.append(f"load variability flags: {', '.join(load_flags)}")
            contraindications.append("avoid_compensatory_hard_session")
            return "easy_run", rationale, contraindications, trace

        if "high_hard_session_density" in load_flags:
            rationale.append("high hard-session density — quality deferred")
            contraindications.append("high_hard_session_density")
            return "easy_run", rationale, contraindications, trace

        if phase == "recovery" or block == "recovery":
            rationale.append(f"training phase/block={phase or block}")
            return "recovery_run", rationale, contraindications, trace

        if block == "overload":
            rationale.append("training block=overload — prioritize absorption")
            return "easy_run", rationale, contraindications, trace

        if last_hard and ctx.get("hard_days_7d", 0) >= 1:
            hours_since_hard = float(last_hard.get("hours_since") or 999)
            threshold_h = float(spacing.get("value") or MIN_RECOVERY_HOURS_AFTER_HARD)
            if hours_since_hard < threshold_h:
                contraindications.append("hard_session_within_spacing")
                rationale.append(
                    f"last hard session ({last_hard.get('session_type')}) "
                    f"{hours_since_hard:.0f}h ago — spacing {threshold_h:.0f}h "
                    f"({spacing.get('threshold_source')})"
                )
                fallback = "easy_run" if self._workout_allowed("easy_run", ctx) else "rest"
                return fallback, rationale, contraindications, trace

        if ctx.get("hard_days_7d", 0) >= HARD_DAYS_7D_MAX:
            rationale.append(f"{ctx['hard_days_7d']} hard days in last 7 — consolidate")
            return "easy_run", rationale, contraindications, trace

        easy_vol = ctx.get("easy_volume_7d")
        if easy_vol is not None and easy_target.get("value") is not None:
            weekly_target = float(easy_target["value"])
            # 7d volume vs weekly target (scaled)
            effect = "supports_easy_volume" if easy_vol < weekly_target * 0.6 else "volume_on_track"
            trace.append(self._trace("easy_volume_7d", easy_vol, easy_target, effect))

        ctx["priority"] = self._priority(ctx)
        trace.append(
            {
                "factor": "easy_volume_priority",
                "value": ctx["priority"],
                "effect": "supports_easy_volume" if ctx["priority"] == "aerobic_volume" else "supports_quality",
            }
        )

        gap = (ctx.get("race_capability") or {}).get("primary_gap")
        if (
            readiness is not None
            and readiness >= 75
            and tsb is not None
            and tsb_lo <= tsb <= tsb_hi
            and ctx.get("hard_days_7d", 0) <= 1
            and not ctx.get("hard_blocked")
        ):
            rationale.append("good readiness and form window for quality")
            if ctx.get("top_limiter") == "vo2" or gap == "vo2":
                return "vo2_intervals", rationale, contraindications, trace
            if phase == "taper":
                return "race_pace", rationale, contraindications, trace
            return "threshold", rationale, contraindications, trace

        if (
            readiness is not None
            and readiness >= 65
            and tsb is not None
            and tsb_lo <= tsb <= min(tsb_hi, 5)
            and not ctx.get("hard_blocked")
        ):
            rationale.append("moderate readiness supports controlled quality")
            return "threshold", rationale, contraindications, trace

        consistency = self._decision.get_consistency_score(ctx["day"])
        if consistency is not None and consistency < 55:
            rationale.append(f"consistency={consistency:.0f}% — rebuild habit with easy volume")
            return "easy_run", rationale, contraindications, trace

        if ctx.get("ctl_trend_direction") == "declining" and (phase or block) in {"base", "build"}:
            rationale.append("CTL trend declining — easy aerobic volume priority")
            return "easy_run", rationale, contraindications, trace

        if density.get("value") is not None:
            trace.append(self._trace("threshold_density_ceiling", density.get("value"), density, "informational"))

        rationale.append("default aerobic maintenance")
        return "easy_run", rationale, contraindications, trace

    @staticmethod
    def _trace(factor: str, value: Any, param: Dict[str, Any], effect: str) -> Dict[str, Any]:
        return {
            "factor": factor,
            "value": value,
            "threshold": param.get("value"),
            "threshold_source": param.get("threshold_source", "default"),
            "confidence": param.get("confidence"),
            "effect": effect,
        }

    @staticmethod
    def _range_values(param: Dict[str, Any]) -> Tuple[float, float]:
        value = param.get("value") or param.get("default_value") or [-8.0, 12.0]
        if isinstance(value, (list, tuple)) and len(value) >= 2:
            return float(value[0]), float(value[1])
        return -8.0, 12.0

    def _priority(self, ctx: Dict[str, Any]) -> str:
        limiter = ctx.get("top_limiter")
        gap = (ctx.get("race_capability") or {}).get("primary_gap")
        mapping = {
            "aerobic": "aerobic_volume",
            "threshold": "threshold_development",
            "vo2": "vo2_development",
            "fatigue": "recovery",
            "sleep": "recovery",
            "consistency": "consistency",
            "durability": "durability",
            "race_specific_endurance": "long_run",
        }
        return mapping.get(gap or "", mapping.get(limiter or "", "aerobic_volume"))

    def _evidence_strength(self, ctx: Dict[str, Any], contraindications: List[str]) -> float:
        # Readiness overlapper søvn, HRV og TSB. Tell uavhengige grupper, ikke hvert felt.
        recovery_group = ctx.get("readiness") is not None or ctx.get("hrv_delta_pct") is not None
        load_group = ctx.get("tsb") is not None
        intensity_group = ctx.get("lt1_confidence", 0) >= 0.5
        groups = [recovery_group, load_group, intensity_group]
        base = confidence_from_sample_count(sum(1 for s in groups if s), min_samples=2, target_samples=3)
        if contraindications:
            base *= 0.9
        if ctx.get("readiness") is None:
            base *= 0.7
        if ctx.get("hrv_delta_pct") is None:
            base *= 0.9
        # Heuristisk støtte, ikke en validert sannsynlighet. Flere felt gir ikke sterk evidens alene.
        return min(0.7, base)

    def _targets(
        self,
        workout_type: str,
        ctx: Dict[str, Any],
        prescription: Optional[Dict[str, Any]] = None,
    ) -> Tuple[List[int], Optional[List[int]], Optional[List[int]]]:
        intensity = self._intensity.prescribe(
            workout_type,
            end_date=ctx["day"],
            include_treadmill=ctx.get("include_treadmill", False),
        )
        main = (prescription or {}).get("main_set") or {}
        total = (prescription or {}).get("total_duration_min")
        if isinstance(total, (int, float)) and total > 0:
            duration = [max(20, int(total) - 10), int(total) + 10]
        elif workout_type == "rest":
            duration = [0, 0]
        else:
            duration = [45, 60]
        target_hr = intensity.get("hr_bpm") or main.get("target_hr")
        target_pace = intensity.get("pace_sec_km") or main.get("target_pace_sec_km")
        return duration, target_hr, target_pace

    def _alternative(self, ctx: Dict[str, Any]) -> Dict[str, Any]:
        hrv = (ctx.get("params") or {}).get("hrv_drop_warning_pct") or {}
        rhr = (ctx.get("params") or {}).get("rhr_rise_warning_bpm") or {}
        hrv_v = hrv.get("value", -12)
        rhr_v = rhr.get("value", 4)
        return {
            "workout_type": "rest",
            "trigger": (
                f"HRV falls >{abs(float(hrv_v)):.0f}% or resting HR rises >{float(rhr_v):.0f} bpm vs baseline "
                f"({hrv.get('threshold_source', 'default')} thresholds)"
            ),
        }

    def _activities_between(self, start: date, end: date) -> List[Activity]:
        cache = getattr(self, "_activity_window_cache", None)
        if cache is None:
            self._activity_window_cache = {}
            cache = self._activity_window_cache
        key = (start, end)
        cached = cache.get(key)
        if cached is not None:
            return cached
        # UTC-dato kan ligge én dag unna lokal startdato. Utvid vinduet og filtrer lokalt.
        activities = (
            self.db.query(Activity)
            .options(joinedload(Activity.activity_type))
            .filter(
                and_(
                    func.date(Activity.start_time) >= start - timedelta(days=1),
                    func.date(Activity.start_time) <= end + timedelta(days=1),
                )
            )
            .all()
        )
        filtered = [
            activity
            for activity in activities
            if self._activity_day(activity) is not None and start <= self._activity_day(activity) <= end
        ]
        cache[key] = filtered
        return filtered

    def _activity_day(self, activity: Activity) -> Optional[date]:
        if activity.start_time is None and activity.local_start_date is None:
            return None
        return activity_local_date(activity)

    def _visible_before(self, activity: Activity, assessed_at: Optional[datetime]) -> bool:
        if assessed_at is None:
            return True
        end = activity_end_utc(activity)
        if end is None:
            return False
        return end <= as_utc(assessed_at)

    def _is_hard_load(self, activity: Activity, day: date) -> Optional[str]:
        if is_running_activity(activity, include_treadmill=True):
            classification = self._classifier.classify_activity(
                activity,
                end_date=day,
                include_treadmill=True,
            )
            session_type = classification.get("session_type")
            if session_type in HARD_SESSION_TYPES:
                return session_type
            return None
        aerobic = activity.total_training_effect or 0
        anaerobic = activity.total_anaerobic_training_effect or 0
        if aerobic >= 3.5 or anaerobic >= 3.0:
            return "other_hard"
        return None

    def _easy_volume_minutes(self, day: date, window: int, *, include_treadmill: bool) -> Optional[float]:
        start = day - timedelta(days=window - 1)
        total = 0.0
        found = False
        for activity in self._activities_between(start, day):
            if not activity.duration:
                continue
            if is_running_activity(activity, include_treadmill=True):
                st = self._classifier.classify_activity(
                    activity,
                    end_date=day,
                    include_treadmill=True,
                ).get("session_type")
                if st in EASY_TYPES:
                    total += float(activity.duration) / 60.0
                    found = True
            elif include_treadmill or not is_running_activity(activity, include_treadmill=False):
                if self._is_hard_load(activity, day) is None:
                    total += float(activity.duration) / 60.0
                    found = True
        return round(total, 1) if found else None

    def _hard_day_counts(
        self,
        day: date,
        *,
        include_treadmill: bool = True,
        assessed_at: Optional[datetime] = None,
    ) -> Tuple[int, int]:
        hard_7 = 0
        hard_14 = 0
        start = day - timedelta(days=13)
        by_day: Dict[date, List[Activity]] = {}
        for activity in self._activities_between(start, day):
            if not self._visible_before(activity, assessed_at):
                continue
            activity_day = self._activity_day(activity)
            if activity_day is None:
                continue
            by_day.setdefault(activity_day, []).append(activity)
        for offset in range(14):
            check_day = day - timedelta(days=offset)
            if self._day_has_hard_session(
                check_day,
                include_treadmill=True,
                activities=by_day.get(check_day) or [],
            ):
                hard_14 += 1
                if offset < 7:
                    hard_7 += 1
        return hard_7, hard_14

    def _day_has_hard_session(
        self,
        day: date,
        *,
        include_treadmill: bool = True,
        activities: Optional[List[Activity]] = None,
    ) -> bool:
        rows = activities
        if rows is None:
            rows = [
                activity
                for activity in self._activities_between(day, day)
                if self._activity_day(activity) == day
            ]
        for activity in rows:
            if self._is_hard_load(activity, day):
                return True
        return False

    def _last_hard_session(
        self,
        day: date,
        *,
        include_treadmill: bool = True,
        assessed_at: Optional[datetime] = None,
    ) -> Optional[Dict[str, Any]]:
        assessed = assessed_at or assessment_time(day)
        start = day - timedelta(days=7)
        activities = sorted(
            self._activities_between(start, day),
            key=lambda activity: activity_end_utc(activity) or datetime.min.replace(tzinfo=timezone.utc),
            reverse=True,
        )
        for activity in activities:
            if not self._visible_before(activity, assessed):
                continue
            session_type = self._is_hard_load(activity, day)
            if not session_type:
                continue
            end = activity_end_utc(activity)
            if end is None:
                continue
            hours = hours_since(end, assessed)
            if hours < 0:
                continue
            return {
                "session_type": session_type,
                "activity_id": activity.activity_id,
                "hours_since": hours,
                "ended_at": end.isoformat(),
                "assessment_at": assessed.isoformat(),
            }
        return None

    def _trained_today(self, day: date, assessed_at: datetime) -> Dict[str, Any]:
        sessions = []
        hard = False
        for activity in self._activities_between(day, day):
            if not self._visible_before(activity, assessed_at):
                continue
            session_type = self._is_hard_load(activity, day)
            hard = hard or bool(session_type)
            sessions.append({
                "activity_id": activity.activity_id,
                "duration_min": round(float(activity.duration or 0) / 60.0, 1),
                "hard": bool(session_type),
            })
        return {"any": bool(sessions), "hard": hard, "sessions": sessions}

    def _apply_day_limits(
        self,
        workout_type: str,
        duration_min: List[int],
        prescription: Optional[Dict[str, Any]],
        context: Dict[str, Any],
    ) -> Tuple[List[int], Optional[Dict[str, Any]]]:
        check = context.get("day_check") or {}
        available = check.get("available_minutes")
        if workout_type == "rest" or available is None:
            return duration_min, prescription
        capped = [min(duration_min[0], int(available)), min(duration_min[-1], int(available))]
        if prescription and prescription.get("total_duration_min"):
            prescription = {**prescription, "total_duration_min": min(int(prescription["total_duration_min"]), int(available))}
        return capped, prescription

    def _conditional_alternative(
        self,
        context: Dict[str, Any],
        workout_type: str,
        safe_alts: List[Dict[str, str]],
    ) -> Dict[str, Any]:
        if safe_alts:
            option = safe_alts[0]
            return {
                "workout_type": option.get("workout_type"),
                "condition": option.get("condition"),
            }
        if workout_type != "rest" and self._workout_allowed("rest", context):
            return {
                "workout_type": "rest",
                "condition": self._alternative_condition("rest", context),
            }
        return {"workout_type": None, "condition": "Ingen annen økt er trygg under de samme begrensningene."}

    def _signals(self, context: Dict[str, Any], trace: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        decisive = {
            item.get("factor")
            for item in trace
            if item.get("effect") in {
                "requires_rest",
                "requires_recovery",
                "blocks_hard_session",
                "blocks_new_full_session",
            }
        }
        signals = []
        readiness = context.get("readiness")
        signals.append({
            "factor": "readiness",
            "label": "Appens vurdering av dagsform",
            "value": readiness,
            "unit": "0–100",
            "source": "appberegning",
            "role": "decisive" if "readiness" in decisive else "supporting",
            "note": "Vektet 70 % form/TSB, 15 % søvn og 15 % HRV. Ikke Garmin Training Readiness.",
        })
        if context.get("tsb") is not None:
            signals.append({
                "factor": "tsb",
                "label": "Belastningsbalanse",
                "value": context.get("tsb"),
                "unit": "TSB",
                "source": "appberegning",
                "role": "decisive" if "tsb" in decisive else "supporting",
            })
        signals.append({
            "factor": "hrv_delta_pct",
            "label": "HRV mot vanlig nivå",
            "value": context.get("hrv_delta_pct"),
            "unit": "%",
            "source": "Garmin",
            "role": "missing" if context.get("hrv_delta_pct") is None else (
                "decisive" if "hrv_delta_pct" in decisive else "supporting"
            ),
        })
        last_hard = context.get("last_hard_session") or {}
        if last_hard:
            signals.append({
                "factor": "hard_session_spacing",
                "label": "Tid siden siste harde økt",
                "value": round(float(last_hard.get("hours_since") or 0), 1),
                "unit": "timer",
                "source": "aktivitet",
                "measured_at": last_hard.get("ended_at"),
                "assessment_at": context.get("assessment_at"),
                "role": "decisive" if "hard_session_spacing" in decisive else "supporting",
            })
        return signals
