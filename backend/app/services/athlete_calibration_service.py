"""Individuelle beslutningsterskler med streng evidensgate."""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median, pstdev
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from ..database.models import HRV, RestingHeartRate
from ..database.models.activity import Activity
from ..storage import DataStorage
from ..utils.activity_filters import is_running_activity
from .activity_query import activity_summary_query
from .load_windows import complete_sum
from .metric_evidence import confidence_from_sample_count
from .coaching_session_types import HARD_SESSION_TYPES
from .ppap_metrics_service import PpapMetricsService
from .session_classifier_service import SessionClassifierService
from .session_quality_service import SessionQualityService

MIN_SAMPLES_PERSONALIZE = 12
MAX_CV_FOR_PERSONALIZE = 0.45

DEFAULTS: Dict[str, float] = {
    "hrv_drop_warning_pct": -12.0,
    "rhr_rise_warning_bpm": 4.0,
    "tsb_hard_session_min": -8.0,
    "tsb_hard_session_max": 12.0,
    "hard_session_spacing_hours": 36.0,
    "acwr_caution": 1.4,
    "load_increase_ratio_caution": 1.5,
    "easy_volume_min_min_per_week": 150.0,
    "threshold_density_max_pct": 15.0,
}

PARAMETER_ALIASES: Dict[str, str] = {
    "hrv_warning_threshold": "hrv_drop_warning_pct",
    "rhr_warning_threshold": "rhr_rise_warning_bpm",
    "hard_session_spacing": "hard_session_spacing_hours",
    "load_increase_tolerance": "load_increase_ratio_caution",
    "threshold_density_ceiling": "threshold_density_max_pct",
    "easy_volume_target": "easy_volume_min_min_per_week",
}


class AthleteCalibrationService:
    """Erstatter generelle terskler kun når evidensen er sterk nok."""

    def __init__(
        self,
        db: Session,
        storage: Optional[DataStorage] = None,
        ppap: Optional[PpapMetricsService] = None,
    ):
        self.db = db
        self.storage = storage
        self._ppap = ppap or PpapMetricsService(db, storage)
        self._classifier = SessionClassifierService(db, storage)
        self._quality = SessionQualityService(db, storage, self._ppap)
        self._window_start: Optional[date] = None
        self._window_end: Optional[date] = None
        self._window_by_day: Optional[Dict[date, List[Activity]]] = None

    def calibrate_all(
        self,
        *,
        end_date: Optional[date] = None,
        lookback_days: int = 365,
        training_context=None,
    ) -> Dict[str, Any]:
        from .as_of_training_context import resolve_history_end

        end = resolve_history_end(end_date, training_context=training_context)
        start = end - timedelta(days=lookback_days)
        if training_context is not None and hasattr(training_context, "train_start"):
            start = max(start, training_context.train_start)
        elif training_context is not None and hasattr(training_context, "history_start"):
            start = max(start, training_context.history_start)
        self._ppap.prime_load_series(start, end)
        self._prime_activity_window(start, end + timedelta(days=1))
        parameters = [
            self.calibrate_hrv_drop(start, end),
            self.calibrate_rhr_rise(start, end),
            self.calibrate_tsb_for_hard(start, end),
            self.calibrate_hard_spacing(start, end),
            self.calibrate_acwr_tolerance(start, end),
            self.calibrate_load_increase(start, end),
            self.calibrate_threshold_density(start, end),
            self.calibrate_easy_volume(start, end),
        ]
        return {
            "end_date": end.isoformat(),
            "lookback_days": lookback_days,
            "parameters": parameters,
            "personalized_count": sum(1 for p in parameters if p.get("use_personalized")),
            "training_context_applied": training_context is not None,
        }

    def calibrate_hrv_drop(self, start: date, end: date) -> Dict[str, Any]:
        """HRV-drop som korrelerer med dårlig session quality dagen etter."""
        default = DEFAULTS["hrv_drop_warning_pct"]
        drops: List[float] = []
        current = start + timedelta(days=14)
        while current <= end:
            baseline = self._ppap.get_hrv_baseline(current)
            delta = self._ppap.get_hrv_delta_pct(current)
            if baseline is None or delta is None:
                current += timedelta(days=1)
                continue
            next_day = current + timedelta(days=1)
            quality = self._hard_or_any_quality(next_day)
            if quality is not None and quality < 55 and float(delta) < 0:
                drops.append(float(delta))
            current += timedelta(days=1)

        return self._parameter_result(
            "hrv_drop_warning_pct",
            default,
            median(drops) if drops else None,
            len(drops),
            "median_hrv_delta_before_poor_session",
            drops,
        )

    def calibrate_rhr_rise(self, start: date, end: date) -> Dict[str, Any]:
        default = DEFAULTS["rhr_rise_warning_bpm"]
        rises: List[float] = []
        rows = (
            self.db.query(RestingHeartRate)
            .filter(
                and_(
                    RestingHeartRate.measurement_date >= start,
                    RestingHeartRate.measurement_date <= end,
                    RestingHeartRate.resting_heart_rate.isnot(None),
                )
            )
            .order_by(RestingHeartRate.measurement_date)
            .all()
        )
        if len(rows) < 20:
            return self._parameter_result(
                "rhr_rise_warning_bpm",
                default,
                None,
                len(rows),
                "insufficient_rhr_series",
                [],
            )
        values = [float(r.resting_heart_rate) for r in rows]
        baseline = sum(values[:14]) / 14
        for value in values[14:]:
            delta = value - baseline
            if delta > 0:
                rises.append(delta)
            baseline = baseline * 0.9 + value * 0.1
        personalized = median(rises) * 1.2 if rises else None
        return self._parameter_result(
            "rhr_rise_warning_bpm",
            default,
            personalized,
            len(rises),
            "rolling_baseline_positive_deltas",
            rises,
        )

    def calibrate_tsb_for_hard(self, start: date, end: date) -> Dict[str, Any]:
        default_min = DEFAULTS["tsb_hard_session_min"]
        default_max = DEFAULTS["tsb_hard_session_max"]
        good_tsb: List[float] = []
        activities = self._activities_between(start, end)
        for activity in activities:
            if not is_running_activity(activity) or not activity.start_time:
                continue
            classification = self._classifier.classify_activity(activity)
            if classification.get("session_type") not in HARD_SESSION_TYPES:
                continue
            day = activity.start_time.date()
            tsb = self._ppap.get_tsb(day)
            quality = self._quality.evaluate(activity).get("quality_score")
            if tsb is not None and quality is not None and quality >= 70:
                good_tsb.append(float(tsb))

        if len(good_tsb) < MIN_SAMPLES_PERSONALIZE:
            return {
                "parameter": "tsb_hard_session_range",
                "default_value": [default_min, default_max],
                "personalized_value": None,
                "confidence": 0.0,
                "sample_count": len(good_tsb),
                "method": "insufficient_good_hard_sessions",
                "use_personalized": False,
            }

        lo = max(default_min - 5, min(good_tsb))
        hi = min(default_max + 5, max(good_tsb))
        # Use 20th–80th percentile approx via sorted slice
        ordered = sorted(good_tsb)
        lo = ordered[max(0, len(ordered) // 5)]
        hi = ordered[min(len(ordered) - 1, (4 * len(ordered)) // 5)]
        confidence = confidence_from_sample_count(len(good_tsb), min_samples=MIN_SAMPLES_PERSONALIZE)
        use = confidence >= 0.6 and self._stable(good_tsb)
        return {
            "parameter": "tsb_hard_session_range",
            "default_value": [default_min, default_max],
            "personalized_value": [round(lo, 1), round(hi, 1)] if use else None,
            "confidence": round(confidence, 2),
            "sample_count": len(good_tsb),
            "method": "percentile_tsb_on_good_hard_sessions",
            "use_personalized": use,
        }

    def calibrate_hard_spacing(self, start: date, end: date) -> Dict[str, Any]:
        default = DEFAULTS["hard_session_spacing_hours"]
        gaps: List[float] = []
        hard_days: List[date] = []
        current = start
        while current <= end:
            if self._day_has_hard(current):
                hard_days.append(current)
            current += timedelta(days=1)
        for i in range(1, len(hard_days)):
            hours = (hard_days[i] - hard_days[i - 1]).total_seconds() / 3600.0
            if 12 <= hours <= 120:
                gaps.append(hours)
        personalized = median(gaps) if gaps else None
        return self._parameter_result(
            "hard_session_spacing_hours",
            default,
            personalized,
            len(gaps),
            "median_gap_between_hard_days",
            gaps,
        )

    def calibrate_acwr_tolerance(self, start: date, end: date) -> Dict[str, Any]:
        default = DEFAULTS["acwr_caution"]
        good_acwr: List[float] = []
        current = start + timedelta(days=42)
        while current <= end:
            acwr = self._ppap.get_acwr(current)
            if acwr is not None:
                quality = self._hard_or_any_quality(current)
                if quality is not None and quality >= 70 and acwr > 0.8:
                    good_acwr.append(acwr)
            current += timedelta(days=3)
        personalized = (sorted(good_acwr)[int(len(good_acwr) * 0.9)] if len(good_acwr) >= 5 else None)
        return self._parameter_result(
            "acwr_caution",
            default,
            personalized,
            len(good_acwr),
            "p90_acwr_on_good_quality_days",
            good_acwr,
        )

    def calibrate_threshold_density(self, start: date, end: date) -> Dict[str, Any]:
        default = DEFAULTS["threshold_density_max_pct"]
        from .coaching_analysis_service import CoachingAnalysisService

        analysis = CoachingAnalysisService(self.db, self.storage).build_coaching_analysis(
            days=min(90, (end - start).days + 1),
            end_date=end,
        )
        zone2 = analysis.get("polarized_training", {}).get("percentages", {}).get("threshold")
        personalized = float(zone2) if zone2 is not None else None
        # Only personalize if athlete historically thrives with different density — keep conservative
        use = False
        return {
            "parameter": "threshold_density_max_pct",
            "default_value": default,
            "personalized_value": personalized if use else None,
            "confidence": 0.2 if personalized is not None else 0.0,
            "sample_count": analysis.get("polarized_training", {}).get("method_counts", {}).get("detailed_hr", 0),
            "method": "observed_zone2_pct_conservative_no_auto_personalize",
            "use_personalized": False,
            "observed_value": personalized,
        }

    def calibrate_easy_volume(self, start: date, end: date) -> Dict[str, Any]:
        default = DEFAULTS["easy_volume_min_min_per_week"]
        weeks: List[float] = []
        current = start + timedelta(days=7)
        while current <= end:
            minutes = self._easy_minutes(current - timedelta(days=6), current)
            if minutes is not None and minutes >= 60:
                weeks.append(minutes)
            current += timedelta(days=7)
        personalized = median(weeks) * 0.85 if weeks else None
        return self._parameter_result(
            "easy_volume_min_min_per_week",
            default,
            personalized,
            len(weeks),
            "median_weekly_easy_minutes_lower_bound",
            weeks,
        )

    def calibrate_load_increase(self, start: date, end: date) -> Dict[str, Any]:
        """Ukentlig lastøkning som historisk samsvarte med ok kvalitet — ikke skadeprediktor."""
        default = DEFAULTS["load_increase_ratio_caution"]
        ratios: List[float] = []
        current = start + timedelta(days=14)
        while current <= end:
            this = self._tss_sum(current - timedelta(days=6), current)
            prior = self._tss_sum(current - timedelta(days=13), current - timedelta(days=7))
            if this and prior and prior > 0:
                quality = self._hard_or_any_quality(current)
                if quality is not None and quality >= 70:
                    ratios.append(this / prior)
            current += timedelta(days=7)
        personalized = (
            sorted(ratios)[int(len(ratios) * 0.9)] if len(ratios) >= 5 else None
        )
        return self._parameter_result(
            "load_increase_ratio_caution",
            default,
            personalized,
            len(ratios),
            "p90_weekly_load_ratio_on_good_quality_weeks",
            ratios,
        )

    def get_parameter(
        self,
        parameter: str,
        *,
        end_date: Optional[date] = None,
        calibration: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Returnér én kalibrert parameter med evidensgate og resolved value.

        Bruk `value` i beslutninger. `use_personalized` er False når evidensen
        er for svak — da er `value` lik `default_value`.
        """
        name = PARAMETER_ALIASES.get(parameter, parameter)
        if calibration is None:
            calibration = self.calibrate_all(end_date=end_date)
        for item in calibration.get("parameters", []):
            if item.get("parameter") == name:
                return self._with_resolved_value(item)
        default = DEFAULTS.get(name)
        if name == "tsb_hard_session_range":
            default = [DEFAULTS["tsb_hard_session_min"], DEFAULTS["tsb_hard_session_max"]]
        return self._with_resolved_value(
            {
                "parameter": name,
                "default_value": default,
                "personalized_value": None,
                "confidence": 0.0,
                "sample_count": 0,
                "method": "missing_parameter_fallback",
                "use_personalized": False,
            }
        )

    def resolve_parameters(
        self,
        *,
        end_date: Optional[date] = None,
        calibration: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        calibration = calibration or self.calibrate_all(end_date=end_date)
        names = [
            "hrv_drop_warning_pct",
            "rhr_rise_warning_bpm",
            "tsb_hard_session_range",
            "hard_session_spacing_hours",
            "load_increase_ratio_caution",
            "threshold_density_max_pct",
            "easy_volume_min_min_per_week",
            "acwr_caution",
        ]
        return {name: self.get_parameter(name, end_date=end_date, calibration=calibration) for name in names}

    @staticmethod
    def _with_resolved_value(item: Dict[str, Any]) -> Dict[str, Any]:
        use = bool(item.get("use_personalized")) and item.get("personalized_value") is not None
        value = item.get("personalized_value") if use else item.get("default_value")
        return {
            **item,
            "value": value,
            "threshold_source": "personalized" if use else "default",
        }

    def get_effective_value(self, parameter: str, calibration: Optional[Dict[str, Any]] = None) -> float:
        if calibration is None:
            calibration = self.calibrate_all()
        for item in calibration.get("parameters", []):
            if item.get("parameter") == parameter:
                if item.get("use_personalized") and item.get("personalized_value") is not None:
                    value = item["personalized_value"]
                    if isinstance(value, list):
                        return float(value[0])
                    return float(value)
                default = item.get("default_value", DEFAULTS.get(parameter))
                if isinstance(default, list):
                    return float(default[0])
                return float(default)
        return float(DEFAULTS.get(parameter, 0.0))

    def _parameter_result(
        self,
        name: str,
        default: float,
        personalized: Optional[float],
        sample_count: int,
        method: str,
        samples: List[float],
    ) -> Dict[str, Any]:
        confidence = confidence_from_sample_count(
            sample_count,
            min_samples=MIN_SAMPLES_PERSONALIZE // 2,
            target_samples=MIN_SAMPLES_PERSONALIZE * 2,
        )
        use = (
            personalized is not None
            and sample_count >= MIN_SAMPLES_PERSONALIZE
            and confidence >= 0.55
            and self._stable(samples)
        )
        return {
            "parameter": name,
            "default_value": default,
            "personalized_value": round(personalized, 2) if personalized is not None and use else None,
            "confidence": round(confidence, 2),
            "sample_count": sample_count,
            "method": method,
            "use_personalized": use,
        }

    @staticmethod
    def _stable(samples: List[float]) -> bool:
        if len(samples) < 5:
            return False
        mean_v = sum(samples) / len(samples)
        if abs(mean_v) < 1e-6:
            return pstdev(samples) < 1.0
        cv = pstdev(samples) / abs(mean_v)
        return cv <= MAX_CV_FOR_PERSONALIZE

    def _prime_activity_window(self, start: date, end: date) -> None:
        rows = (
            activity_summary_query(self.db)
            .filter(
                and_(
                    func.date(Activity.start_time) >= start,
                    func.date(Activity.start_time) <= end,
                )
            )
            .all()
        )
        by_day: Dict[date, List[Activity]] = {}
        for activity in rows:
            if activity.start_time is None:
                continue
            by_day.setdefault(activity.start_time.date(), []).append(activity)
        self._window_start = start
        self._window_end = end
        self._window_by_day = by_day

    def _activities_on(self, day: date) -> List[Activity]:
        if (
            self._window_by_day is not None
            and self._window_start is not None
            and self._window_end is not None
            and self._window_start <= day <= self._window_end
        ):
            return list(self._window_by_day.get(day, []))
        return (
            activity_summary_query(self.db)
            .filter(func.date(Activity.start_time) == day)
            .all()
        )

    def _activities_between(self, start: date, end: date) -> List[Activity]:
        if (
            self._window_by_day is not None
            and self._window_start is not None
            and self._window_end is not None
            and self._window_start <= start
            and end <= self._window_end
        ):
            rows: List[Activity] = []
            current = start
            while current <= end:
                rows.extend(self._window_by_day.get(current, []))
                current += timedelta(days=1)
            return rows
        return (
            activity_summary_query(self.db)
            .filter(
                and_(
                    func.date(Activity.start_time) >= start,
                    func.date(Activity.start_time) <= end,
                )
            )
            .all()
        )

    def _day_has_hard(self, day: date) -> bool:
        activities = self._activities_on(day)
        for activity in activities:
            if not is_running_activity(activity):
                continue
            if self._classifier.classify_activity(activity, end_date=day).get("session_type") in HARD_SESSION_TYPES:
                return True
        return False

    def _hard_or_any_quality(self, day: date) -> Optional[float]:
        activities = self._activities_on(day)
        scores = []
        for activity in activities:
            if not is_running_activity(activity):
                continue
            q = self._quality.evaluate(activity).get("quality_score")
            if q is not None:
                scores.append(float(q))
        return sum(scores) / len(scores) if scores else None

    def _easy_minutes(self, start: date, end: date) -> Optional[float]:
        from .session_quality_service import EASY_TYPES

        total = 0.0
        found = False
        activities = self._activities_between(start, end)
        for activity in activities:
            if not is_running_activity(activity) or not activity.duration:
                continue
            st = self._classifier.classify_activity(activity, end_date=end).get("session_type")
            if st in EASY_TYPES:
                total += float(activity.duration) / 60.0
                found = True
        return round(total, 1) if found else None

    def _tss_sum(self, start: date, end: date) -> Optional[float]:
        return complete_sum(self._ppap.daily_tss(end, (end - start).days + 1))
