"""Analyserer historisk sammenheng mellom treningsbelastning og senere utfall — uten kausalitet."""

from __future__ import annotations

import copy
import math
import threading
import time
from datetime import date, datetime, timedelta
from datetime import time as dt_time
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, func
from sqlalchemy.orm import Session, defer, joinedload

from ..database.models.activity import Activity
from .load_windows import complete_sum
from ..storage import DataStorage
from ..utils.activity_filters import apply_running_activity_filter, is_running_activity
from .adaptive_threshold_service import AdaptiveThresholdService
from .coaching_analysis_service import CoachingAnalysisService
from .mcp_derived_metrics_service import McpDerivedMetricsService
from .ppap_metrics_service import PpapMetricsService
from .statistical_uncertainty import bootstrap_ci, evidence_band
from .temporal_metric_contract import (
    aggregation_window_days,
    contract_for,
    resolve_stimulus,
    sample_overlap,
    stimulus_bounds,
    stimulus_producer_family,
)

DEFAULT_LAG_WINDOWS = (7, 14, 21, 28)
_ANALYSIS_CACHE_TTL_S = 90.0
_CS_SERIES_TTL_S = 600.0
_analysis_guard = threading.Lock()
_analysis_locks: Dict[Tuple[Any, ...], threading.Lock] = {}
_analysis_cache: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}
_cs_series_lock = threading.Lock()
_cs_series_cache: Dict[Tuple[str, ...], Tuple[float, List[Tuple[date, Optional[float], Optional[float]]]]] = {}


def clear_training_response_cache() -> None:
    with _analysis_guard:
        _analysis_cache.clear()
        _analysis_locks.clear()
    with _cs_series_lock:
        _cs_series_cache.clear()


def _analysis_lock_for(cache_key: Tuple[Any, ...]) -> threading.Lock:
    with _analysis_guard:
        lock = _analysis_locks.get(cache_key)
        if lock is None:
            lock = threading.Lock()
            _analysis_locks[cache_key] = lock
        return lock


def _cached_analysis(cache_key: Tuple[Any, ...]) -> Optional[Dict[str, Any]]:
    hit = _analysis_cache.get(cache_key)
    if hit is None:
        return None
    stored_at, payload = hit
    if time.monotonic() - stored_at > _ANALYSIS_CACHE_TTL_S:
        _analysis_cache.pop(cache_key, None)
        return None
    return copy.deepcopy(payload)


# Aggregation length is owned by metric metadata (STIMULUS_AGGREGATION_DAYS).
# Lag is a separate offset: the stimulus window ends `lag` days before the outcome.
MIN_EFFECT_FOR_RANKING = 0.25
MIN_N_FOR_RANKING = 12

STIMULUS_METRICS = (
    "easy_volume",
    "threshold_volume",
    "high_intensity_volume",
    "weekly_tss",
)

def _stimulus_kind(stimulus: str) -> str:
    contract = resolve_stimulus(stimulus)
    if contract is not None and contract.dependencies:
        return str(contract.dependencies[0])
    return stimulus


def residualize_outcomes(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Residual of outcome after time, season, and baseline CTL.

    Descriptive adjustment so dose buckets are not raw means along a time trend.
    Not a causal training effect.
    """
    import numpy as np

    outcomes = [float(row["outcome"]) for row in rows]
    empty = {
        "residuals": outcomes,
        "covariates": [],
        "controls_time": False,
        "controls_season": False,
        "controls_baseline_fitness": False,
        "fully_controlled": False,
    }
    n = len(rows)
    if n < 8:
        return empty
    ctl_present = [row.get("ctl") for row in rows if row.get("ctl") is not None]
    use_ctl = len(ctl_present) / n >= 0.7
    use_season = n >= 16
    ctl_fill = float(sorted(ctl_present)[len(ctl_present) // 2]) if ctl_present else 0.0
    origin = min(row["date"] for row in rows)
    columns: List[List[float]] = []
    names: List[str] = ["intercept", "time_index"]
    for row in rows:
        time_index = float((row["date"] - origin).days)
        cols = [1.0, time_index]
        if use_ctl:
            ctl = row.get("ctl")
            cols.append(float(ctl) if ctl is not None else ctl_fill)
        if use_season:
            angle = 2.0 * math.pi * (row["date"].timetuple().tm_yday / 365.25)
            cols.extend([math.sin(angle), math.cos(angle)])
        columns.append(cols)
    if use_ctl:
        names.append("baseline_ctl")
    if use_season:
        names.extend(["season_sin", "season_cos"])
    design = np.asarray(columns, dtype=float)
    target = np.asarray(outcomes, dtype=float)
    try:
        coef, _, rank, _ = np.linalg.lstsq(design, target, rcond=None)
    except np.linalg.LinAlgError:
        return empty
    if int(rank) < design.shape[1]:
        return empty
    fitted = design @ coef
    residuals = (target - fitted).tolist()
    return {
        "residuals": [float(value) for value in residuals],
        "covariates": names,
        "controls_time": True,
        "controls_season": use_season,
        "controls_baseline_fitness": use_ctl,
        "fully_controlled": use_ctl and use_season,
    }


OUTCOME_CONTRACT_KEYS = {
    "easy_efficiency": "fitness.ef_30d",
    "critical_speed": "running.critical_speed",
    "threshold_pace": "performance.threshold_pace",
    "vo2max": "performance.vo2max",
    "hrv": "cardio.hrv_7d",
    "resting_hr": "cardio.rhr_7d",
    "durability": "running.durability_score",
}


OUTCOME_METRICS = {
    "easy_efficiency": "fitness.ef_30d",
    "critical_speed": "running.critical_speed",
    "threshold_pace": "__threshold_pace__",
    "threshold_speed": "__threshold_speed__",
    "vo2max": "__vo2max__",
    "hrv": "cardio.hrv_7d",
    "resting_hr": "cardio.rhr_7d",
    "durability": "__durability__",
}


class TrainingResponseService:
    """Konservativ analyse av load→response med LT1/LT2-soner og eksplisitte begrensninger."""

    def __init__(
        self,
        db: Session,
        storage: Optional[DataStorage] = None,
        ppap: Optional[PpapMetricsService] = None,
    ):
        self.db = db
        self.storage = storage
        self._ppap = ppap or PpapMetricsService(db, storage)
        self._derived = McpDerivedMetricsService(db, storage)
        # Outcome metrics must reuse the same critical-speed cache as the prefill.
        self._derived._ppap = self._ppap
        self._coaching = CoachingAnalysisService(db, storage)
        self._thresholds = AdaptiveThresholdService(db, storage)
        self._threshold_cache: Dict[date, Tuple[Optional[float], Optional[float]]] = {}
        self._zone_cache: Dict[Tuple[date, date, float, float], Dict[str, float]] = {}
        self._stimulus_cache: Dict[Tuple[str, date, date], Optional[float]] = {}
        self._outcome_cache: Dict[Tuple[str, date], Optional[float]] = {}
        self._durability = None

    def analyze_responses(
        self,
        *,
        end_date: Optional[date] = None,
        lookback_days: int = 365,
        lag_windows: Tuple[int, ...] = DEFAULT_LAG_WINDOWS,
        training_context=None,
    ) -> Dict[str, Any]:
        from .as_of_training_context import resolve_history_end
        from .coaching_request_cache import coaching_request_cache

        end = resolve_history_end(end_date, training_context=training_context)
        cache_key = None
        if training_context is None:
            cache_key = self._analysis_cache_key(end, lookback_days, lag_windows)

        lock = _analysis_lock_for(cache_key) if cache_key is not None else threading.Lock()
        with lock:
            if cache_key is not None:
                cached = _cached_analysis(cache_key)
                if cached is not None:
                    start = end - timedelta(days=lookback_days)
                    if training_context is not None and hasattr(training_context, "train_start"):
                        start = max(start, training_context.train_start)
                    self._ppap.prime_load_series(start, end)
                    self._prefill_critical_speed(self._response_sample_dates(start, end, lag_windows))
                    self._prime_durability(start, end)
                    return cached
            with coaching_request_cache():
                result = self._analyze_responses_uncached(
                    end=end,
                    lookback_days=lookback_days,
                    lag_windows=lag_windows,
                    training_context=training_context,
                )
            if cache_key is not None:
                with _analysis_guard:
                    _analysis_cache[cache_key] = (time.monotonic(), copy.deepcopy(result))
            return copy.deepcopy(result)

    def _analysis_cache_key(
        self,
        end: date,
        lookback_days: int,
        lag_windows: Tuple[int, ...],
    ) -> Tuple[Any, ...]:
        bind = self.db.get_bind()
        return (str(bind.url), end.isoformat(), int(lookback_days), tuple(lag_windows))

    def _analyze_responses_uncached(
        self,
        *,
        end: date,
        lookback_days: int,
        lag_windows: Tuple[int, ...],
        training_context,
    ) -> Dict[str, Any]:
        start = end - timedelta(days=lookback_days)
        if training_context is not None and hasattr(training_context, "train_start"):
            start = max(start, training_context.train_start)
        self._ppap.prime_load_series(start, end)
        self._prefill_critical_speed(self._response_sample_dates(start, end, lag_windows))
        self._prime_durability(start, end)
        self._prime_zone_windows(start, end, lag_windows)
        # Conservative family size for stimulus × outcome × lag search.
        family_size = max(1, len(STIMULUS_METRICS) * len(OUTCOME_METRICS) * len(lag_windows))
        relationships: List[Dict[str, Any]] = []

        for stimulus_key in STIMULUS_METRICS:
            for outcome_key in OUTCOME_METRICS:
                best = self._best_lag_relationship(
                    stimulus_key,
                    outcome_key,
                    start,
                    end,
                    lag_windows,
                    family_size=family_size,
                )
                if best is not None:
                    relationships.append(best)

        # Only moderate/strong statistical support may influence ranking.
        ranking_eligible = [
            r for r in relationships if r.get("statistical_support") in {"moderate", "strong"}
        ]
        return {
            "end_date": end.isoformat(),
            "lookback_days": lookback_days,
            "relationships": relationships,
            "ranking_eligible_relationships": ranking_eligible,
            "multiple_testing": {
                "family_size": family_size,
                "method": "bonferroni_effect_threshold",
                "min_effect_for_ranking": MIN_EFFECT_FOR_RANKING,
                "min_n_for_ranking": MIN_N_FOR_RANKING,
            },
            "training_context_applied": training_context is not None,
            "disclaimer": "Correlations describe historical co-movement — not causal training effects.",
        }

    def _response_sample_dates(
        self,
        start: date,
        end: date,
        lag_windows: Tuple[int, ...],
    ) -> List[date]:
        days: List[date] = []
        seen = set()
        schedules = [
            (aggregation_window_days(stimulus_key), lag_windows)
            for stimulus_key in STIMULUS_METRICS
        ]
        # Matrix also correlates 28-day TSS on these lags.
        schedules.append((aggregation_window_days("tss_28d"), (14, 21, 28)))
        for window_days, lags in schedules:
            for lag in lags:
                current = start + timedelta(days=lag + window_days - 1)
                while current <= end:
                    if current not in seen:
                        seen.add(current)
                        days.append(current)
                    current += timedelta(days=7)
        return days

    def _prime_zone_windows(
        self,
        start: date,
        end: date,
        lag_windows: Tuple[int, ...],
    ) -> None:
        windows: List[Tuple[date, date]] = []
        seen = set()
        for stimulus_key in STIMULUS_METRICS:
            if stimulus_producer_family(stimulus_key) not in {"zone_low", "zone_threshold", "zone_high"}:
                continue
            window_days = aggregation_window_days(stimulus_key)
            for lag in lag_windows:
                current = start + timedelta(days=lag + window_days - 1)
                while current <= end:
                    bounds = stimulus_bounds(current, lag, aggregation_days=window_days)
                    key = (bounds["stimulus_start"], bounds["stimulus_end"])
                    if key not in seen:
                        seen.add(key)
                        windows.append(key)
                    current += timedelta(days=7)
        if not windows:
            return

        self._thresholds.estimate_lt1_many(
            [window_end for _window_start, window_end in windows]
        )
        span_start = min(window_start for window_start, _window_end in windows)
        span_end = max(window_end for _window_start, window_end in windows)
        activities = (
            apply_running_activity_filter(
                self.db.query(Activity)
                .options(joinedload(Activity.activity_type), defer(Activity.detailed_metrics))
                .filter(
                    and_(
                        Activity.start_time >= datetime.combine(span_start, dt_time.min),
                        Activity.start_time <= datetime.combine(span_end, dt_time.max),
                    )
                )
            )
            .all()
        )
        dated = []
        for activity in activities:
            if not is_running_activity(activity) or activity.start_time is None:
                continue
            dated.append((activity.start_time.date(), activity))

        from .coaching_request_cache import prefetch_activity_details

        prefetch_activity_details(self.storage, [activity.activity_id for _day, activity in dated])

        bucket_cache: Dict[Tuple[Any, float, float], Dict[str, float]] = {}
        missing_threshold_windows: List[Tuple[date, date]] = []
        for window_start, window_end in windows:
            lt1, lt2 = self._threshold_hr_bounds(window_end)
            if lt1 is None or lt2 is None:
                missing_threshold_windows.append((window_start, window_end))
                continue
            cache_key = (window_start, window_end, float(lt1), float(lt2))
            if cache_key in self._zone_cache:
                continue
            totals = {"low": 0.0, "threshold": 0.0, "high": 0.0}
            for activity_day, activity in dated:
                if activity_day < window_start or activity_day > window_end:
                    continue
                bucket_key = (activity.activity_id, float(lt1), float(lt2))
                buckets = bucket_cache.get(bucket_key)
                if buckets is None:
                    buckets, _method = self._coaching.get_activity_intensity_buckets(activity, lt1, lt2)
                    bucket_cache[bucket_key] = buckets
                for zone_key in totals:
                    totals[zone_key] += float(buckets.get(zone_key, 0.0))
            self._zone_cache[cache_key] = totals
        pending_fallback = [
            window
            for window in missing_threshold_windows
            if ("easy_volume", window[0], window[1]) not in self._stimulus_cache
        ]
        if pending_fallback:
            self._prime_fallback_stimuli(pending_fallback, dated)

    def _prime_durability(self, start: date, end: date) -> None:
        from .coaching_decision_metrics_service import CoachingDecisionMetricsService

        if self._durability is None:
            self._durability = CoachingDecisionMetricsService(self.db, self._ppap)
        self._durability.prime_long_runs(start - timedelta(days=90), end)

    def _prime_fallback_stimuli(
        self,
        windows: List[Tuple[date, date]],
        dated: List[Tuple[date, Activity]],
    ) -> None:
        from .session_classifier_service import SessionClassifierService

        proxy_map = {
            "easy_volume": {"recovery_run", "easy_aerobic", "long_aerobic"},
            "threshold_volume": {"steady", "tempo", "threshold"},
            "high_intensity_volume": {"vo2_intervals", "anaerobic", "race"},
        }
        classifier = SessionClassifierService(self.db, self.storage, self._coaching)
        resolved = self._coaching.resolve_lt_heart_rates_many(
            [window_end for _window_start, window_end in windows]
        )
        for window_start, window_end in windows:
            lt1_hr, lt2_hr = resolved.get(window_end, (None, None))
            totals = {stimulus: 0.0 for stimulus in proxy_map}
            for activity_day, activity in dated:
                if activity_day < window_start or activity_day > window_end:
                    continue
                if not activity.duration:
                    continue
                classification = classifier.classify_activity(
                    activity,
                    end_date=window_end,
                    lt1_hr=lt1_hr,
                    lt2_hr=lt2_hr,
                )
                session_type = classification.get("session_type")
                for stimulus, allowed in proxy_map.items():
                    if session_type in allowed:
                        totals[stimulus] += float(activity.duration) / 60.0
            for stimulus, total_min in totals.items():
                self._stimulus_cache[(stimulus, window_start, window_end)] = (
                    round(total_min, 1) if total_min > 0 else None
                )

    def _prefill_critical_speed(self, days: List[date]) -> None:
        if not days or self.storage is None:
            return
        start = min(days)
        end = max(days)
        series = self._critical_speed_series(start, end, days)
        for day, cs, w_prime in series:
            if day in self._ppap._critical_speed_cache:
                continue
            self._ppap._critical_speed_cache[day] = (
                (None, None) if cs is None else (cs, w_prime)
            )

    def _critical_speed_series(
        self,
        start: date,
        end: date,
        days: List[date],
    ) -> List[Tuple[date, Optional[float], Optional[float]]]:
        bind = self.db.get_bind()
        day_key = ",".join(day.isoformat() for day in sorted(days))
        cache_key = (str(bind.url), start.isoformat(), end.isoformat(), day_key)
        with _cs_series_lock:
            hit = _cs_series_cache.get(cache_key)
            if hit is not None and time.monotonic() - hit[0] <= _CS_SERIES_TTL_S:
                return list(hit[1])
        series = self._ppap._perf_service().critical_speed_series(start, end, on_days=days)
        with _cs_series_lock:
            _cs_series_cache[cache_key] = (time.monotonic(), list(series))
        return series

    def analyze_dose_response(
        self,
        *,
        stimulus: str = "threshold_volume",
        outcome: str = "threshold_pace",
        end_date: Optional[date] = None,
        lookback_days: int = 365,
        lag_days: int = 21,
    ) -> Dict[str, Any]:
        """Observational dose buckets. Ikke kalt optimal dose."""
        end = end_date or date.today()
        start = end - timedelta(days=lookback_days)
        rows: List[Dict[str, Any]] = []
        window_days = aggregation_window_days(stimulus)
        self._ppap.prime_load_series(start, end)
        current = start + timedelta(days=lag_days + window_days - 1)
        while current <= end:
            bounds = stimulus_bounds(current, lag_days, aggregation_days=window_days)
            stim = self._stimulus_value(stimulus, bounds["stimulus_start"], bounds["stimulus_end"])
            out = self._outcome_value(outcome, current)
            if stim is not None and out is not None:
                ctl = self._ppap.get_ctl(bounds["stimulus_end"])
                rows.append(
                    {
                        "stimulus": float(stim),
                        "outcome": float(out),
                        "date": current,
                        "ctl": None if ctl is None else float(ctl),
                    }
                )
            current += timedelta(days=7)

        adjustment = residualize_outcomes(rows)
        if len(rows) < 6:
            return {
                "stimulus": stimulus,
                "response": outcome,
                "dose_response": [],
                "best_supported_historical_range": None,
                "confidence": 0.0,
                "sample_count": len(rows),
                "adjustment": adjustment,
                "disclaimer": "observational_association_not_causal_not_optimal",
            }

        xs = sorted(row["stimulus"] for row in rows)
        t1 = xs[len(xs) // 3]
        t2 = xs[(2 * len(xs)) // 3]
        buckets = [
            {"range": [0, round(t1, 1)], "residuals": [], "raw": []},
            {"range": [round(t1, 1), round(t2, 1)], "residuals": [], "raw": []},
            {"range": [round(t2, 1), round(xs[-1], 1)], "residuals": [], "raw": []},
        ]
        outcome_contract = contract_for(OUTCOME_CONTRACT_KEYS.get(outcome, ""))
        invert = bool(outcome_contract and outcome_contract.direction == "lower_is_better")
        for row, residual in zip(rows, adjustment["residuals"]):
            stim = row["stimulus"]
            if stim <= t1:
                slot = buckets[0]
            elif stim <= t2:
                slot = buckets[1]
            else:
                slot = buckets[2]
            slot["residuals"].append(float(residual))
            slot["raw"].append(row["outcome"])

        dose_response = []
        best_idx = None
        best_score = None
        for idx, bucket in enumerate(buckets):
            vals = bucket["residuals"]
            raw_vals = bucket["raw"]
            mean_v = sum(vals) / len(vals) if vals else None
            raw_mean = sum(raw_vals) / len(raw_vals) if raw_vals else None
            score = (-mean_v if invert else mean_v) if mean_v is not None else None
            dose_response.append(
                {
                    "range": bucket["range"],
                    "effect": round(mean_v, 3) if mean_v is not None else None,
                    "raw_effect": round(raw_mean, 3) if raw_mean is not None else None,
                    "sample_count": len(vals),
                    "label": ("low", "moderate", "high")[idx],
                }
            )
            if (
                adjustment["fully_controlled"]
                and score is not None
                and (best_score is None or score > best_score)
                and len(vals) >= 3
            ):
                best_score = score
                best_idx = idx

        best_range = dose_response[best_idx]["range"] if best_idx is not None else None
        conf = min(0.75, 0.2 + 0.02 * len(rows))
        if best_range is None:
            conf = min(conf, 0.3)
        effects = [b["effect"] for b in dose_response if b.get("effect") is not None]
        unc = bootstrap_ci(effects) if effects else {"estimate": None, "ci95": None, "sample_count": 0}
        support = evidence_band(sample_count=len(rows), effect_size=0.2 if best_range else 0.0)
        return {
            "stimulus": stimulus,
            "canonical_stimulus": resolve_stimulus(stimulus).key if resolve_stimulus(stimulus) else None,
            "response": outcome,
            "lag_days": lag_days,
            "dose_response": dose_response,
            "best_supported_historical_range": best_range,
            "confidence": round(conf, 2),
            "evidence_strength": round(conf, 2),
            "statistical_support": support,
            "uncertainty": unc,
            "sample_count": len(rows),
            "adjustment": {
                "method": "ols_residual" if adjustment["controls_time"] else "raw_mean",
                "covariates": [name for name in adjustment["covariates"] if name != "intercept"],
                "controls_time": adjustment["controls_time"],
                "controls_season": adjustment["controls_season"],
                "controls_baseline_fitness": adjustment["controls_baseline_fitness"],
                "fully_controlled": adjustment["fully_controlled"],
                "note": (
                    "Bucket effect is the mean residual after the listed covariates. "
                    "A historical range is reported only when time, season, and baseline CTL are all controlled."
                ),
            },
            "disclaimer": "observational_association_not_causal — not an optimal_range",
        }

    def _best_lag_relationship(
        self,
        stimulus: str,
        outcome: str,
        start: date,
        end: date,
        lag_windows: Tuple[int, ...],
        *,
        family_size: int = 1,
        aggregation_days: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        candidates: List[Dict[str, Any]] = []
        for lag in lag_windows:
            result = self._correlate(
                stimulus,
                outcome,
                start,
                end,
                lag,
                family_size=family_size,
                aggregation_days=aggregation_days,
            )
            if result is not None:
                candidates.append(result)
        if not candidates:
            return None
        # Stability across lags: same sign and |effect| above ranking floor.
        stable_folds = 0
        signs = [1 if c["effect_size"] > 0 else -1 for c in candidates if abs(c["effect_size"]) >= 0.15]
        if signs and all(s == signs[0] for s in signs):
            stable_folds = sum(
                1 for c in candidates if abs(c["effect_size"]) >= MIN_EFFECT_FOR_RANKING
            )
        best = max(candidates, key=lambda c: c["evidence_strength"])
        best["stable_folds"] = stable_folds
        best["statistical_support"] = evidence_band(
            sample_count=best["sample_count"],
            effect_size=best["effect_size"],
            min_n=MIN_N_FOR_RANKING,
            min_effect=MIN_EFFECT_FOR_RANKING,
            stable_folds=stable_folds,
        )
        best["ranking_eligible"] = best["statistical_support"] in {"moderate", "strong"}
        return best

    def _correlate(
        self,
        stimulus: str,
        outcome: str,
        start: date,
        end: date,
        lag_days: int,
        *,
        family_size: int = 1,
        aggregation_days: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        window_days = aggregation_window_days(stimulus, aggregation_days)
        pairs: List[Tuple[float, float]] = []
        pair_dates: List[date] = []
        current = start + timedelta(days=lag_days + window_days - 1)
        while current <= end:
            bounds = stimulus_bounds(current, lag_days, aggregation_days=window_days)
            stimulus_val = self._stimulus_value(
                stimulus,
                bounds["stimulus_start"],
                bounds["stimulus_end"],
            )
            outcome_val = self._outcome_value(outcome, current)
            if stimulus_val is not None and outcome_val is not None:
                pairs.append((stimulus_val, outcome_val))
                pair_dates.append(current)
            current += timedelta(days=7)

        if len(pairs) < 5:
            return None

        xs = [p[0] for p in pairs]
        ys = [p[1] for p in pairs]
        r = _pearson(xs, ys)
        if r is None or math.isnan(r):
            return None
        detrended = _first_difference_correlation(xs, ys)
        overlap = sample_overlap(len(pairs), aggregation_days=window_days, step_days=7)
        sign_conflict = (
            detrended is not None
            and abs(r) >= 0.2
            and abs(detrended) >= 0.15
            and (r > 0) != (detrended > 0)
        )

        effect_size = round(r, 3)
        if abs(r) < 0.15:
            relationship = "uncertain"
        elif r > 0:
            relationship = "positive"
        else:
            relationship = "negative"

        # Bonferroni-style: raise effective |r| bar with family size.
        adjusted_min = MIN_EFFECT_FOR_RANKING * (1.0 + math.log10(max(1, family_size)) * 0.15)
        raw_conf = min(0.9, abs(r) * confidence_from_samples(len(pairs)))
        if abs(r) < adjusted_min:
            raw_conf = min(raw_conf, 0.35)
        evidence_strength = round(raw_conf, 2)
        support = evidence_band(
            sample_count=int(overlap["effective_pairs"]),
            effect_size=effect_size,
            min_n=MIN_N_FOR_RANKING,
            min_effect=adjusted_min,
        )
        limitations = [
            "observational_correlation_not_causation",
            "confounding_by_other_training_not_controlled",
            "multiple_testing_across_stimulus_outcome_lag",
            "overlapping_windows_effective_n_is_conservative",
        ]
        if sign_conflict:
            support = "weak"
            relationship = "uncertain"
            limitations.append("raw_and_detrended_sign_conflict")
        example = stimulus_bounds(
            pair_dates[-1] if pair_dates else end,
            lag_days,
            aggregation_days=window_days,
        )

        return {
            "stimulus": stimulus,
            "outcome": outcome,
            "lag_days": lag_days,
            "aggregation_days": window_days,
            "stimulus_start": example["stimulus_start"].isoformat(),
            "stimulus_end": example["stimulus_end"].isoformat(),
            "outcome_date": example["outcome_date"],
            "relationship": relationship,
            "effect_size": effect_size,
            "raw_correlation": effect_size,
            "detrended_correlation": round(detrended, 3) if detrended is not None else None,
            "confidence": evidence_strength,  # compatibility alias
            "evidence_strength": evidence_strength,
            "decision_confidence": None,
            "statistical_support": support,
            "ranking_eligible": support in {"moderate", "strong"} and not sign_conflict,
            "multiple_testing_adjusted_min_effect": round(adjusted_min, 3),
            "sample_count": len(pairs),
            "raw_pairs": overlap["raw_pairs"],
            "effective_pairs": overlap["effective_pairs"],
            "sample_overlap": overlap["sample_overlap"],
            "causal": False,
            "limitations": limitations,
        }

    def _stimulus_value(self, stimulus: str, start: date, end: date) -> Optional[float]:
        cache_key = (stimulus, start, end)
        if cache_key in self._stimulus_cache:
            return self._stimulus_cache[cache_key]
        value = self._stimulus_value_uncached(stimulus, start, end)
        self._stimulus_cache[cache_key] = value
        return value

    def _stimulus_value_uncached(self, stimulus: str, start: date, end: date) -> Optional[float]:
        family = stimulus_producer_family(stimulus)
        kind = _stimulus_kind(stimulus)
        if family == "tss_sum":
            return self._weekly_tss_sum(start, end)
        if family == "long_aerobic":
            return self._session_type_minutes(start, end, {"long_aerobic"})
        if family == "vo2_intervals":
            return self._session_type_minutes(start, end, {"vo2_intervals"})

        zone_key = {
            "zone_low": "low",
            "zone_threshold": "threshold",
            "zone_high": "high",
        }.get(family)
        if zone_key is None:
            return None

        lt1, lt2 = self._threshold_hr_bounds(end)
        if lt1 is None or lt2 is None:
            return self._fallback_stimulus_minutes(kind, start, end)

        zone_seconds = self._zone_seconds_in_window(start, end, lt1, lt2)
        seconds = zone_seconds.get(zone_key, 0.0)
        return round(seconds / 60.0, 1) if seconds > 0 else None

    def _threshold_hr_bounds(self, end: date) -> Tuple[Optional[float], Optional[float]]:
        cached = self._threshold_cache.get(end)
        if cached is not None:
            return cached
        adaptive = self._thresholds.estimate_lt1(end_date=end)
        history = self._coaching._latest_threshold_history(end)
        lt2 = history.lactate_threshold_heart_rate if history else None
        lt1 = adaptive.get("lt1_hr")
        bounds = (float(lt1) if lt1 else None, float(lt2) if lt2 else None)
        self._threshold_cache[end] = bounds
        return bounds

    def _zone_seconds_in_window(
        self,
        start: date,
        end: date,
        lt1: float,
        lt2: float,
    ) -> Dict[str, float]:
        cache_key = (start, end, float(lt1), float(lt2))
        cached = self._zone_cache.get(cache_key)
        if cached is not None:
            return dict(cached)
        totals = {"low": 0.0, "threshold": 0.0, "high": 0.0}
        activities = (
            self.db.query(Activity)
            .options(joinedload(Activity.activity_type), defer(Activity.detailed_metrics))
            .filter(
                and_(
                    func.date(Activity.start_time) >= start,
                    func.date(Activity.start_time) <= end,
                )
            )
            .all()
        )
        for activity in activities:
            if not is_running_activity(activity):
                continue
            buckets, _method = self._coaching.get_activity_intensity_buckets(activity, lt1, lt2)
            for key in totals:
                totals[key] += float(buckets.get(key, 0.0))
        self._zone_cache[cache_key] = totals
        return dict(totals)

    def _weekly_tss_sum(self, start: date, end: date) -> Optional[float]:
        total = complete_sum(self._ppap.daily_tss(end, (end - start).days + 1))
        return round(total, 1) if total is not None else None

    def _session_type_minutes(
        self,
        start: date,
        end: date,
        session_types: set,
    ) -> Optional[float]:
        """Minutes of canonical session types with activity date in [start, end]."""
        from .session_classifier_service import SessionClassifierService

        classifier = SessionClassifierService(self.db, self.storage, self._coaching)
        lt1, lt2 = self._threshold_hr_bounds(end)
        total_min = 0.0
        activities = (
            self.db.query(Activity)
            .options(joinedload(Activity.activity_type), defer(Activity.detailed_metrics))
            .filter(
                and_(
                    func.date(Activity.start_time) >= start,
                    func.date(Activity.start_time) <= end,
                )
            )
            .all()
        )
        for activity in activities:
            if not is_running_activity(activity) or not activity.duration or activity.start_time is None:
                continue
            if activity.start_time.date() > end:
                continue
            classification = classifier.classify_activity(
                activity,
                end_date=end,
                lt1_hr=lt1,
                lt2_hr=lt2,
            )
            if classification.get("session_type") in session_types:
                total_min += float(activity.duration) / 60.0
        return round(total_min, 1) if total_min > 0 else None

    def _fallback_stimulus_minutes(self, stimulus: str, start: date, end: date) -> Optional[float]:
        """Fallback når LT1/LT2 mangler — bruk session classifier som grov proxy."""
        from .session_classifier_service import SessionClassifierService

        classifier = SessionClassifierService(self.db, self.storage, self._coaching)
        total_min = 0.0
        activities = (
            self.db.query(Activity)
            .options(joinedload(Activity.activity_type), defer(Activity.detailed_metrics))
            .filter(
                and_(
                    func.date(Activity.start_time) >= start,
                    func.date(Activity.start_time) <= end,
                )
            )
            .all()
        )
        proxy_map = {
            "easy_volume": {"recovery_run", "easy_aerobic", "long_aerobic"},
            "threshold_volume": {"steady", "tempo", "threshold"},
            "high_intensity_volume": {"vo2_intervals", "anaerobic", "race"},
        }
        allowed = proxy_map.get(stimulus, set())
        for activity in activities:
            if not is_running_activity(activity) or not activity.duration:
                continue
            classification = classifier.classify_activity(activity, end_date=end)
            if classification.get("session_type") in allowed:
                total_min += float(activity.duration) / 60.0
        return round(total_min, 1) if total_min > 0 else None

    def _outcome_value(self, outcome: str, day: date) -> Optional[float]:
        cache_key = (outcome, day)
        if cache_key in self._outcome_cache:
            return self._outcome_cache[cache_key]
        value = self._outcome_value_uncached(outcome, day)
        self._outcome_cache[cache_key] = value
        return value

    def _outcome_value_uncached(self, outcome: str, day: date) -> Optional[float]:
        if outcome == "durability":
            from .coaching_decision_metrics_service import CoachingDecisionMetricsService

            if self._durability is None:
                self._durability = CoachingDecisionMetricsService(self.db, self._ppap)
            return self._durability.get_durability_score(day)
        if outcome == "vo2max":
            from ..database.models.activity import GarminPerformanceMetric

            row = (
                self.db.query(GarminPerformanceMetric.vo2_max_precise)
                .filter(func.date(GarminPerformanceMetric.date) <= day)
                .order_by(GarminPerformanceMetric.date.desc())
                .first()
            )
            return float(row[0]) if row and row[0] is not None else None
        if outcome in {"threshold_pace", "threshold_speed"}:
            history = self._coaching._latest_threshold_history(day)
            if history and history.lactate_threshold_speed and history.lactate_threshold_speed > 0:
                speed_mps = float(history.lactate_threshold_speed)
                if outcome == "threshold_speed":
                    return round(speed_mps * 3.6, 3)
                return 1000.0 / speed_mps
            return None

        metric_key = OUTCOME_METRICS.get(outcome)
        if not metric_key or metric_key.startswith("__"):
            return None
        value = self._derived._daily_metric_value(metric_key, day)
        return float(value) if value is not None else None


def _first_difference_correlation(xs: List[float], ys: List[float]) -> Optional[float]:
    """Correlation of successive changes. Reduces shared-trend spurious association."""
    if len(xs) < 4 or len(xs) != len(ys):
        return None
    dx = [xs[i] - xs[i - 1] for i in range(1, len(xs))]
    dy = [ys[i] - ys[i - 1] for i in range(1, len(ys))]
    return _pearson(dx, dy)


def _pearson(xs: List[float], ys: List[float]) -> Optional[float]:
    if len(xs) != len(ys) or len(xs) < 2:
        return None
    n = len(xs)
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    den_x = math.sqrt(sum((x - mean_x) ** 2 for x in xs))
    den_y = math.sqrt(sum((y - mean_y) ** 2 for y in ys))
    if den_x == 0 or den_y == 0:
        return None
    return num / (den_x * den_y)


def confidence_from_samples(n: int) -> float:
    if n < 5:
        return 0.3
    if n < 10:
        return 0.5
    if n < 20:
        return 0.7
    return 0.85
