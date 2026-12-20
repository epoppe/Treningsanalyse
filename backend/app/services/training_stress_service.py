"""One TSS policy for activity, sync, daily load and historical recomputation."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from math import isfinite
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database.models import Activity, DailyTrainingLoad
from ..metrics.dependency_graph import METRIC_DEPENDENCIES
from .activity_coverage import covered_dates
from .metric_provenance_service import (
    ALGORITHM_VERSIONS,
    compute_source_hash,
    upsert_metric_provenance,
)

TSS_VERSION = ALGORITHM_VERSIONS["training_stress_score"]
LOAD_VERSION = f"ema-42-7-v1:{TSS_VERSION}"
TSS_INPUTS = sorted(METRIC_DEPENDENCIES["training_stress_score"])
DAY = timedelta(days=1)


def _number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and isfinite(value) and value >= 0:
        return float(value)
    return None


def _score(inputs: dict) -> tuple[float | None, str, str]:
    """Prefer explicit TSS, then duration × IF². No synthetic default intensity."""
    if inputs["original_tss"] is not None:
        return inputs["original_tss"], "original_tss", "original"
    duration = inputs["duration"]
    if duration:
        factor = inputs["intensity_factor"]
        method = "intensity_factor"
        if not factor and inputs["average_heart_rate"] and inputs["lactate_threshold_heart_rate"]:
            factor = inputs["average_heart_rate"] / inputs["lactate_threshold_heart_rate"]
            method = "heart_rate_ratio"
        if factor:
            score = _number(duration / 36 * factor * factor)
            if score is not None:
                return round(score, 1), method, "estimated"
    return None, "unavailable", "missing"


def _inputs(activity: Activity) -> dict:
    return {name: _number(getattr(activity, name, None)) for name in TSS_INPUTS}


def activity_tss(activity: Activity) -> float | None:
    """Return only comparable TSS, never legacy scores or Garmin training load."""
    return _score(_inputs(activity))[0]


def activity_load(activity: Activity) -> dict:
    inputs = _inputs(activity)
    tss, method, quality = _score(inputs)
    return {
        "tss": tss,
        "epoc": _number(activity.epoc),
        "original_tss": inputs["original_tss"],
        "calculation_method": method,
        "algorithm_version": TSS_VERSION,
        "quality_status": quality,
        "source_hash": compute_source_hash(inputs),
    }


def _is_current(activity: Activity, load: dict) -> bool:
    return (
        activity.tss_algorithm_version == TSS_VERSION
        and activity.tss_source_hash == load["source_hash"]
        and activity.tss_method == load["calculation_method"]
        and activity.tss_quality_status == load["quality_status"]
        and activity.training_stress_score == load["tss"]
        and activity.tss_calculated_at is not None
    )


def tss_needs_refresh(activity: Activity) -> bool:
    return not _is_current(activity, activity_load(activity))


def persist_activity_load(db: Session, activity: Activity) -> bool:
    """Stage score and provenance together. Transaction belongs to the caller."""
    load = activity_load(activity)
    if _is_current(activity, load):
        return False
    now = datetime.now(timezone.utc)
    upsert_metric_provenance(
        db,
        entity_type="activity",
        entity_id=str(activity.activity_id),
        metric_key="training_stress_score",
        algorithm_version=TSS_VERSION,
        source_hash=load["source_hash"],
        quality_status=load["quality_status"],
        calculated_at=now,
    )
    if activity.tss_algorithm_version is None and activity.legacy_training_stress_score is None:
        activity.legacy_training_stress_score = activity.training_stress_score
    activity.training_stress_score = load["tss"]
    activity.tss_method = load["calculation_method"]
    activity.tss_quality_status = load["quality_status"]
    activity.tss_source_hash = load["source_hash"]
    activity.tss_algorithm_version = TSS_VERSION
    activity.tss_calculated_at = now
    return True


def _day_inputs(activities: list, covered: bool) -> tuple[float | None, str]:
    if not activities:
        return (0.0, "rest") if covered else (None, "unknown")
    scores = [activity_tss(row) for row in activities]
    if None in scores:
        return None, "incomplete"
    return sum(scores), "activity"


def _daily_row(day: date, tss: float | None, status: str, ctl: float, atl: float) -> dict:
    form = round(ctl - atl, 1) if tss is not None else None
    return {
        "date": day.isoformat(),
        "tss": tss,
        "coverage_status": status,
        "ctl": round(ctl, 1) if tss is not None else None,
        "atl": round(atl, 1) if tss is not None else None,
        "form": form,
        "tsb": form,
        "algorithm_version": LOAD_VERSION,
    }


class TrainingStressService:
    def __init__(self, db: Session):
        self.db = db

    calculate_tss_for_activity = staticmethod(activity_tss)

    def daily_load(self, start_date: date, end_date: date) -> list[dict]:
        """Read-only view. Changing the requested start never changes the EMA seed."""
        return self._series(start_date, end_date, persist=False)[0]

    def refresh_daily_load(self, end_date: date) -> int:
        """Stage only the changed suffix, including already stored subsequent days."""
        self.db.flush()
        last_saved = self.db.query(func.max(DailyTrainingLoad.day)).scalar()
        through = max(end_date, last_saved or end_date)
        return self._series(through, through, persist=True)[1]

    def _series(self, start: date, end: date, *, persist: bool) -> tuple[list[dict], int]:
        if end < start:
            raise ValueError("Sluttdato må være på eller etter startdato")
        # Validate the input chain even for out-of-order imports, deletions and
        # retroactive coverage changes. Never load FIT/JSON or lazy relationships.
        rows = (
            self.db.query(Activity.activity_id, Activity.start_time,
                          *(getattr(Activity, name) for name in TSS_INPUTS))
            .filter(Activity.start_time <= datetime.combine(end, time.max))
            .order_by(Activity.start_time, Activity.activity_id)
        )
        by_day = defaultdict(list)
        for row in rows:
            by_day[row.start_time.date()].append(row)
        saved = {
            row.day: row for row in self.db.query(DailyTrainingLoad)
            .filter(DailyTrainingLoad.day <= end).all()
        }
        first = min(min(by_day, default=start), min(saved, default=start), start)
        covered = covered_dates(self.db, first, end)
        result = []
        changed = 0
        ctl = atl = 0.0
        now = datetime.now(timezone.utc)
        previous = None
        for offset in range((end - first).days + 1):
            day = first + timedelta(days=offset)
            activities = by_day.get(day, [])
            # Start the chain at the first activity, not at the first day shown.
            if previous is None and not activities:
                tss, status = _day_inputs([], day in covered)
                if day >= start:
                    result.append(_daily_row(day, tss, status, ctl, atl))
                if persist and day in saved:
                    self.db.delete(saved[day])
                    changed += 1
                continue
            digest = compute_source_hash({
                "previous": previous, "day": day, "covered": day in covered,
                "activities": [tuple(a) for a in activities],
            })
            previous = digest
            point = saved.get(day)
            if point and point.algorithm_version == LOAD_VERSION and point.source_hash == digest:
                ctl, atl = point.ctl_state, point.atl_state
                tss, status = point.tss, point.coverage_status
            else:
                tss, status = _day_inputs(activities, day in covered)
                # Unknown days do not supply evidence for detraining or recovery.
                if tss is not None:
                    ctl += (tss - ctl) / 42
                    atl += (tss - atl) / 7
                if persist:
                    if point is None:
                        point = DailyTrainingLoad(day=day)
                        self.db.add(point)
                    point.tss, point.coverage_status = tss, status
                    point.ctl_state, point.atl_state = ctl, atl
                    point.source_hash = digest
                    point.algorithm_version = LOAD_VERSION
                    point.calculated_at = now
                    changed += 1
            if day >= start:
                result.append(_daily_row(day, tss, status, ctl, atl))
        return result, changed

    def calculate_training_load_metrics(self, start_date: date, end_date: date) -> dict:
        daily = self.daily_load(start_date, end_date)
        observed = [row["tss"] for row in daily if row["tss"] is not None]
        latest = daily[-1]
        summary = {
            "current_ctl": latest["ctl"],
            "current_atl": latest["atl"],
            "current_form": latest["form"],
            "total_tss_period": round(sum(observed), 1) if observed else None,
            "avg_daily_tss": round(sum(observed) / len(observed), 1) if observed else None,
            "max_daily_tss": max(observed, default=None),
            "days_with_activity": sum(r["coverage_status"] in ("activity", "incomplete") for r in daily),
            "total_days": len(daily),
            "known_days": len(observed),
            "unknown_days": sum(r["coverage_status"] == "unknown" for r in daily),
            "incomplete_days": sum(r["coverage_status"] == "incomplete" for r in daily),
            "coverage_ratio": len(observed) / len(daily),
            "algorithm_version": LOAD_VERSION,
        }
        activities = (
            self.db.query(Activity.activity_id, Activity.activity_name, Activity.start_time,
                          Activity.distance, Activity.epoc, *(getattr(Activity, k) for k in TSS_INPUTS))
            .filter(Activity.start_time.between(
                datetime.combine(start_date, time.min), datetime.combine(end_date, time.max)
            ))
            .order_by(Activity.start_time, Activity.activity_id)
        )
        return {
            "message": "Treningsbelastning beregnet",
            "data": {
                "daily_data": daily,
                "summary": summary,
                "activities": [{
                    "date": row.start_time.date().isoformat(),
                    "activity_id": row.activity_id,
                    "activity_name": row.activity_name,
                    "duration": row.duration,
                    "distance": row.distance,
                    **activity_load(row),
                } for row in activities],
            },
        }

    calculate_training_load_metrics_simple = calculate_training_load_metrics

    def get_training_load_summary(self, days: int = 30) -> dict:
        end = date.today()
        return self.calculate_training_load_metrics(end - (days - 1) * DAY, end)
