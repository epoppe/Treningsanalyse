"""One TSS policy for activity, sync, daily load and historical recomputation."""

from __future__ import annotations

from collections import defaultdict, deque
from datetime import date, datetime, time, timedelta, timezone
from math import isfinite
from typing import Any, Literal

from sqlalchemy import func
from sqlalchemy.orm import Session, defer

from ..database.models import Activity, ActivityLoadEstimate, DailyTrainingLoad, LactateThresholdHistory
from ..metrics.dependency_graph import METRIC_DEPENDENCIES
from .activity_coverage import covered_dates, earliest_covered_day
from .activity_time import activity_local_date, local_date_from_utc
from .phase_timing import measure_phase
from .metric_provenance_service import (
    ALGORITHM_VERSIONS,
    compute_source_hash,
    upsert_metric_provenance,
)

TSS_VERSION = ALGORITHM_VERSIONS["training_stress_score"]
LOAD_VERSION = f"ema-42-7-v1:{TSS_VERSION}"
LEGACY_LOAD_VERSION = f"legacy-span-42-7-v1:{TSS_VERSION}"
Smoothing = Literal["tau-v1", "legacy-span-v1"]
TSS_INPUTS = sorted(METRIC_DEPENDENCIES["training_stress_score"])
DAY = timedelta(days=1)
CONFIDENCE = {"original_tss": 1.0, "intensity_factor": 0.8, "heart_rate_ratio": 0.5, "unavailable": 0.0}
# Operative heuristikker, ikke kalibrerte sannsynligheter.
ATL_WINDOW_DAYS = 7
CTL_WINDOW_DAYS = 42
ATL_GOOD_KNOWN_DAYS = 7
ATL_MODERATE_KNOWN_DAYS = 5
CTL_GOOD_COVERAGE = 0.95
CTL_MODERATE_COVERAGE = 0.80
CTL_GAP_DOWNGRADE_DAYS = 7
KNOWN_LOAD = frozenset({"activity", "rest"})
QUALITY_RANK = {"INSUFFICIENT_HISTORY": 0, "LOW": 1, "MODERATE": 2, "GOOD": 3}
QUALITY_FIELDS = (
    "coverage_last_7_days", "coverage_last_42_days", "missing_days_last_7_days",
    "missing_days_last_42_days", "longest_gap_last_42_days", "consecutive_known_days",
    "atl_quality", "ctl_quality", "form_quality", "quality_reasons",
)
FORM_QUALITY_TEXT = {
    "GOOD": "godt datagrunnlag",
    "MODERATE": "noe usikkert datagrunnlag",
    "LOW": "svakt datagrunnlag",
    "INSUFFICIENT_HISTORY": "for kort historikk",
}
TREND_COMPARE_DAYS = 7
RELIABLE_TREND_QUALITIES = frozenset({"GOOD"})


def activity_date_bounds(start: date | None, end: date):
    """Sargable UTC superset. Apply the exact watch-local filter after reading."""
    stop = datetime.combine(end, time.max)
    if end < date.max:
        stop += DAY
    if not start:
        return Activity.start_time <= stop
    begin = datetime.combine(start, time.min)
    return Activity.start_time.between(begin - DAY if start > date.min else begin, stop)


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


def threshold_history_rows(db: Session) -> list[LactateThresholdHistory]:
    return (
        db.query(LactateThresholdHistory)
        .order_by(LactateThresholdHistory.observed_at.asc(), LactateThresholdHistory.id.asc())
        .all()
    )


def threshold_hr_on_or_before(rows: list[LactateThresholdHistory], local_day: date) -> float | None:
    """Siste terskelpuls observert på eller før aktivitetsdagen. Senere målinger brukes ikke."""
    chosen = None
    for row in rows:
        value = _number(row.lactate_threshold_heart_rate)
        if row.observed_at is None or value is None or value <= 0:
            continue
        if local_date_from_utc(row.observed_at) <= local_day:
            chosen = value
    return chosen


def _inputs(activity: Activity, threshold_hr: float | None = None) -> dict:
    inputs = {name: _number(getattr(activity, name, None)) for name in TSS_INPUTS}
    if inputs["lactate_threshold_heart_rate"] is None:
        inputs["lactate_threshold_heart_rate"] = _number(threshold_hr)
    return inputs


def activity_tss(activity: Activity, threshold_hr: float | None = None) -> float | None:
    """Return only comparable TSS, never legacy scores or Garmin training load."""
    return _score(_inputs(activity, threshold_hr))[0]


def activity_load(activity: Activity, threshold_hr: float | None = None) -> dict:
    inputs = _inputs(activity, threshold_hr)
    tss, method, quality = _score(inputs)
    fingerprint = compute_source_hash(inputs)
    load = {
        "tss": tss,
        "type": "estimated_tss" if quality == "estimated" else "tss",
        "source": "activity.original_tss" if quality == "original" else "normalized_activity",
        "unit": "TSS",
        "epoc": _number(getattr(activity, "epoc", None)),
        "garmin_training_load": _number(getattr(activity, "garmin_training_load", None)),
        "original_tss": inputs["original_tss"],
        "calculation_method": method,
        "algorithm_version": TSS_VERSION,
        "quality_status": quality,
        "source_hash": fingerprint,
        "input_fingerprint": fingerprint,
        "confidence": CONFIDENCE[method],
    }
    stamp = activity.tss_calculated_at if _is_current(activity, load) else datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    load["calculated_at"] = stamp.isoformat()
    return load


def _is_current(activity: Activity, load: dict) -> bool:
    return (
        getattr(activity, "tss_algorithm_version", None) == TSS_VERSION
        and activity.tss_source_hash == load["source_hash"]
        and activity.tss_method == load["calculation_method"]
        and activity.tss_quality_status == load["quality_status"]
        and activity.training_stress_score == load["tss"]
        and activity.tss_calculated_at is not None
    )


def _history_threshold(db: Session, activity: Activity, history: list[LactateThresholdHistory] | None = None) -> float | None:
    if _number(getattr(activity, "lactate_threshold_heart_rate", None)):
        return None
    rows = history if history is not None else threshold_history_rows(db)
    return threshold_hr_on_or_before(rows, activity_local_date(activity))


def tss_needs_refresh(activity: Activity, db: Session | None = None) -> bool:
    threshold = _history_threshold(db, activity) if db is not None else None
    return not _is_current(activity, activity_load(activity, threshold))


def persist_activity_load(db: Session, activity: Activity) -> bool:
    """Stage score and provenance together. Transaction belongs to the caller."""
    threshold = _history_threshold(db, activity)
    if threshold is not None:
        # Bare manglende felt fylles, og bare med terskelen som gjaldt på øktdagen.
        activity.lactate_threshold_heart_rate = threshold
    load = activity_load(activity)
    if _is_current(activity, load):
        return False
    now = datetime.fromisoformat(load["calculated_at"])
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
    db.add(ActivityLoadEstimate(
        activity_id=str(activity.activity_id),
        value=load["tss"],
        metric_type=load["type"],
        source=load["source"],
        calculation_method=load["calculation_method"],
        algorithm_version=TSS_VERSION,
        input_fingerprint=load["input_fingerprint"],
        inputs=_inputs(activity),
        quality_status=load["quality_status"],
        confidence=load["confidence"],
        calculated_at=now,
        unit=load["unit"],
    ))
    activity.training_stress_score = load["tss"]
    activity.tss_method = load["calculation_method"]
    activity.tss_quality_status = load["quality_status"]
    activity.tss_source_hash = load["source_hash"]
    activity.tss_algorithm_version = TSS_VERSION
    activity.tss_calculated_at = now
    return True


def _resolved_inputs(activity: Activity, history: list[LactateThresholdHistory]) -> dict:
    inputs = _inputs(activity)
    if inputs["lactate_threshold_heart_rate"] is None:
        inputs["lactate_threshold_heart_rate"] = threshold_hr_on_or_before(
            history, activity_local_date(activity)
        )
    return inputs


def _day_inputs(activities: list, covered: bool, history: list[LactateThresholdHistory] | None = None) -> tuple[float | None, str]:
    if not activities:
        return (0.0, "rest") if covered else (None, "unknown")
    history = history or []
    scores = [_score(_resolved_inputs(row, history))[0] for row in activities]
    if None in scores:
        return None, "incomplete"
    return sum(scores), "activity"


def _coverage_ratio(known: int, length: int) -> float | None:
    if length <= 0:
        return None
    return round(known / length, 4)


def _longest_gap(flags: list[bool]) -> int:
    longest = current = 0
    for known in flags:
        current = 0 if known else current + 1
        longest = max(longest, current)
    return longest


def _downgrade(quality: str) -> str:
    if quality == "GOOD":
        return "MODERATE"
    if quality == "MODERATE":
        return "LOW"
    return quality


def _atl_quality(history_days: int, known_days: int) -> str:
    if history_days < ATL_WINDOW_DAYS:
        return "INSUFFICIENT_HISTORY"
    if known_days >= ATL_GOOD_KNOWN_DAYS:
        return "GOOD"
    if known_days >= ATL_MODERATE_KNOWN_DAYS:
        return "MODERATE"
    return "LOW"


def _ctl_quality(history_days: int, coverage: float | None, longest_gap: int) -> str:
    if history_days < CTL_WINDOW_DAYS or coverage is None:
        return "INSUFFICIENT_HISTORY"
    if coverage >= CTL_GOOD_COVERAGE:
        quality = "GOOD"
    elif coverage >= CTL_MODERATE_COVERAGE:
        quality = "MODERATE"
    else:
        quality = "LOW"
    if longest_gap >= CTL_GAP_DOWNGRADE_DAYS:
        return _downgrade(quality)
    return quality


def _quality_reasons(
    history_days: int,
    missing_7: int,
    missing_42: int,
    longest_gap: int,
    atl_quality: str,
    ctl_quality: str,
) -> list[str]:
    reasons = []
    if history_days < ATL_WINDOW_DAYS:
        reasons.append(f"Historikken er {history_days} dager, kortere enn ATL-vinduet på 7 dager.")
    elif atl_quality != "GOOD" and missing_7:
        reasons.append(
            f"Kortsiktig belastning er usikker fordi {missing_7} av de siste 7 dagene mangler belastningsdata."
        )
    if history_days < CTL_WINDOW_DAYS:
        reasons.append(f"Historikken er {history_days} dager, kortere enn CTL-vinduet på 42 dager.")
    elif ctl_quality != "GOOD" and missing_42:
        reasons.append(
            f"Langsiktig belastning er usikker fordi {missing_42} av de siste 42 dagene mangler belastningsdata."
        )
    if history_days >= CTL_WINDOW_DAYS and longest_gap >= CTL_GAP_DOWNGRADE_DAYS:
        reasons.append(
            f"CTL-kvaliteten er redusert fordi et sammenhengende hull på {longest_gap} dager finnes i de siste 42 dagene."
        )
    if atl_quality != "GOOD" or ctl_quality != "GOOD":
        reasons.append("Form følger den laveste kvaliteten av CTL og ATL.")
    return reasons


def limiting_metric(atl_quality: str, ctl_quality: str) -> str:
    """Hvilken metrikk som setter Form-kvaliteten. Gjenbruker QUALITY_RANK."""
    form_rank = min(QUALITY_RANK[atl_quality], QUALITY_RANK[ctl_quality])
    if form_rank == QUALITY_RANK["GOOD"]:
        return "NONE"
    atl_limits = QUALITY_RANK[atl_quality] == form_rank
    ctl_limits = QUALITY_RANK[ctl_quality] == form_rank
    if atl_limits and ctl_limits:
        return "BOTH"
    return "ATL" if atl_limits else "CTL"


def _join_clauses(parts: list[str]) -> str:
    if len(parts) == 1:
        return parts[0]
    return f"{', '.join(parts[:-1])} og {parts[-1]}"


def _atl_limit_clause(history_days: int, missing_7: int, atl_quality: str) -> str | None:
    if atl_quality == "GOOD":
        return None
    if atl_quality == "INSUFFICIENT_HISTORY" or history_days < ATL_WINDOW_DAYS:
        return f"historikken er {history_days} dager, kortere enn ATL-vinduet på 7 dager"
    if missing_7:
        return f"{missing_7} av de siste 7 dagene mangler belastningsdata"
    return None


def _ctl_limit_clause(
    history_days: int, missing_42: int, longest_gap: int, ctl_quality: str,
) -> str | None:
    if ctl_quality == "GOOD":
        return None
    if ctl_quality == "INSUFFICIENT_HISTORY" or history_days < CTL_WINDOW_DAYS:
        return f"historikken er {history_days} dager, kortere enn CTL-vinduet på 42 dager"
    parts = []
    if missing_42:
        parts.append(f"{missing_42} av de siste 42 dagene mangler belastningsdata")
    if longest_gap >= CTL_GAP_DOWNGRADE_DAYS:
        parts.append(
            f"et sammenhengende hull på {longest_gap} dager finnes i de siste 42 dagene"
        )
    return _join_clauses(parts) if parts else None


def form_quality_explanation(
    history_days: int,
    missing_7: int,
    missing_42: int,
    longest_gap: int,
    atl_quality: str,
    ctl_quality: str,
    form_quality: str,
) -> tuple[str, str | None, list[str]]:
    """Prioriter Form-forklaringen etter den svakeste kvalitetsfaktoren."""
    reasons = _quality_reasons(
        history_days, missing_7, missing_42, longest_gap, atl_quality, ctl_quality,
    )
    limited = limiting_metric(atl_quality, ctl_quality)
    if limited == "NONE" or form_quality == "GOOD":
        return "NONE", None, reasons
    atl_clause = _atl_limit_clause(history_days, missing_7, atl_quality)
    ctl_clause = _ctl_limit_clause(history_days, missing_42, longest_gap, ctl_quality)
    lead = f"Treningsformen har {FORM_QUALITY_TEXT[form_quality]}"
    if limited == "ATL" and atl_clause:
        extra = (
            ""
            if form_quality == "INSUFFICIENT_HISTORY"
            else " Dette gjør den kortsiktige belastningen usikker."
        )
        primary = f"{lead} fordi {atl_clause}.{extra}"
    elif limited == "CTL" and ctl_clause:
        extra = (
            ""
            if form_quality == "INSUFFICIENT_HISTORY"
            else " Dette gjør den langsiktige belastningen usikker."
        )
        primary = f"{lead} fordi {ctl_clause}.{extra}"
    else:
        clauses = [clause for clause in (atl_clause, ctl_clause) if clause]
        cause = _join_clauses(clauses) if clauses else "datagrunnlaget er redusert"
        extra = (
            ""
            if form_quality == "INSUFFICIENT_HISTORY"
            else " Dette gjør både kortsiktig og langsiktig belastning usikker."
        )
        primary = f"{lead} fordi {cause}.{extra}"
    ordered = [primary, *[reason for reason in reasons if reason not in primary]]
    return limited, primary, ordered


def _metric_delta(current: float | None, previous: float | None) -> float | None:
    if current is None or previous is None:
        return None
    return round(current - previous, 1)


def _nb_points(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def trend_summary_text(
    ctl_change: float | None, atl_change: float | None, form_change: float | None,
) -> str | None:
    if None in (ctl_change, atl_change, form_change):
        return None
    form_abs = _nb_points(abs(form_change))
    if atl_change == ctl_change:
        relation = "Kortsiktig og langsiktig belastning har endret seg like mye siste uke"
    elif atl_change > ctl_change:
        if atl_change > 0:
            relation = (
                "Den kortsiktige belastningen har økt raskere enn den langsiktige "
                "belastningen siste uke"
            )
        else:
            relation = (
                "Den kortsiktige belastningen har sunket saktere enn den langsiktige "
                "belastningen siste uke"
            )
    elif ctl_change > 0:
        relation = (
            "Den langsiktige belastningen har økt mer enn den kortsiktige "
            "belastningen siste uke"
        )
    else:
        relation = (
            "Den langsiktige belastningen har sunket mindre enn den kortsiktige "
            "belastningen siste uke"
        )
    if form_change < 0:
        balance = f"Belastningsbalansen har derfor falt med {form_abs} poeng."
    elif form_change > 0:
        balance = f"Belastningsbalansen har derfor steget med {form_abs} poeng."
    else:
        balance = "Belastningsbalansen er derfor uendret."
    return f"{relation}. {balance}"


def trend_comparison(
    latest: dict, comparison: dict | None, between: list[dict],
) -> dict:
    """Skill beregnbar sju-dagersendring fra pålitelig sammenligning."""
    ctl_change = _metric_delta(latest.get("ctl"), None if comparison is None else comparison.get("ctl"))
    atl_change = _metric_delta(latest.get("atl"), None if comparison is None else comparison.get("atl"))
    form_change = _metric_delta(latest.get("form"), None if comparison is None else comparison.get("form"))
    calculable = None not in (ctl_change, atl_change, form_change)
    missing_between = any(row.get("tss") is None for row in between)
    latest_ok = latest.get("form_quality") in RELIABLE_TREND_QUALITIES
    previous_ok = bool(comparison) and comparison.get("form_quality") in RELIABLE_TREND_QUALITIES
    reliable = calculable and latest_ok and previous_ok and not missing_between
    if not calculable:
        if latest.get("ctl") is None or latest.get("atl") is None or latest.get("form") is None:
            reason = (
                "Endringen siste 7 dager kan ikke beregnes fordi sluttdatoen mangler "
                "belastningsverdier."
            )
        else:
            reason = (
                "Endringen siste 7 dager kan ikke beregnes fordi sammenligningsdatoen "
                "sju dager tidligere mangler belastningsverdier."
            )
    elif missing_between or not latest_ok or not previous_ok:
        reason = (
            "Endringen siste 7 dager er beregnet, men datagrunnlaget i "
            "sammenligningsperioden er svakt eller utilstrekkelig."
        )
        if missing_between:
            reason = (
                "Endringen siste 7 dager er beregnet, men det mangler belastningsdata "
                "mellom sammenligningsdatoen og sluttdatoen."
            )
    else:
        reason = None
    return {
        "ctl_change_7d": ctl_change,
        "atl_change_7d": atl_change,
        "form_change_7d": form_change,
        "trend_comparison_available": reliable,
        "trend_comparison_reason": reason,
        "trend_summary": trend_summary_text(ctl_change, atl_change, form_change) if reliable else None,
    }


class _LoadQuality:
    """Rullerende dekning frem til aktuell dag. Leser aldri senere dager."""

    def __init__(self):
        self.history_days = 0
        self.recent: deque[bool] = deque(maxlen=CTL_WINDOW_DAYS)
        self.consecutive_known_days = 0

    def observe(self, status: str) -> dict:
        known = status in KNOWN_LOAD
        if self.history_days == 0 and status == "unknown":
            return self.snapshot()
        self.history_days += 1
        self.recent.append(known)
        self.consecutive_known_days = self.consecutive_known_days + 1 if known else 0
        return self.snapshot()

    def snapshot(self) -> dict:
        flags = list(self.recent)
        window_7 = flags[-ATL_WINDOW_DAYS:]
        window_42 = flags[-CTL_WINDOW_DAYS:]
        known_7 = sum(window_7)
        known_42 = sum(window_42)
        coverage_7 = _coverage_ratio(known_7, len(window_7))
        coverage_42 = _coverage_ratio(known_42, len(window_42))
        missing_7 = len(window_7) - known_7
        missing_42 = len(window_42) - known_42
        longest_gap = _longest_gap(window_42)
        atl_quality = _atl_quality(self.history_days, known_7)
        ctl_quality = _ctl_quality(self.history_days, coverage_42, longest_gap)
        form_quality = min((atl_quality, ctl_quality), key=QUALITY_RANK.get)
        return {
            "coverage_last_7_days": coverage_7,
            "coverage_last_42_days": coverage_42,
            "missing_days_last_7_days": missing_7,
            "missing_days_last_42_days": missing_42,
            "longest_gap_last_42_days": longest_gap,
            "consecutive_known_days": self.consecutive_known_days,
            "atl_quality": atl_quality,
            "ctl_quality": ctl_quality,
            "form_quality": form_quality,
            "history_days": self.history_days,
            "quality_reasons": _quality_reasons(
                self.history_days, missing_7, missing_42, longest_gap, atl_quality, ctl_quality,
            ),
        }


def _daily_row(day: date, tss: float | None, status: str, ctl: float, atl: float, version: str) -> dict:
    form = round(ctl - atl, 1) if tss is not None else None
    return {
        "date": day.isoformat(),
        "tss": tss,
        "coverage_status": status,
        "ctl": round(ctl, 1) if tss is not None else None,
        "atl": round(atl, 1) if tss is not None else None,
        "form": form,
        "tsb": form,
        "algorithm_version": version,
    }


class TrainingStressService:
    def __init__(self, db: Session, *, smoothing: Smoothing = "tau-v1"):
        self.db = db
        self.legacy = smoothing == "legacy-span-v1"
        self.version = LEGACY_LOAD_VERSION if self.legacy else LOAD_VERSION
        # Discrete time constant: alpha = 1/tau. EMA span instead uses
        # 2/(span+1), a faster decay retained only for comparison.
        self.alpha_ctl, self.alpha_atl = (2 / 43, 2 / 8) if self.legacy else (1 / 42, 1 / 7)

    calculate_tss_for_activity = staticmethod(activity_tss)

    def daily_load(
        self,
        start_date: date,
        end_date: date,
        history: list[LactateThresholdHistory] | None = None,
    ) -> list[dict]:
        """Read-only view. Changing the requested start never changes the EMA seed."""
        return self._series(start_date, end_date, persist=False, history=history)[0]

    def refresh_daily_load(self, end_date: date) -> int:
        """Stage only the changed suffix, including already stored subsequent days."""
        if self.legacy:
            raise ValueError("Historisk utjevning er kun for sammenligning")
        self.db.flush()
        last_saved = self.db.query(func.max(DailyTrainingLoad.day)).scalar()
        through = max(end_date, last_saved or end_date)
        with measure_phase("training_load.incremental"):
            return self._series(through, through, persist=True)[1]

    def _series(
        self,
        start: date,
        end: date,
        *,
        persist: bool,
        history: list[LactateThresholdHistory] | None = None,
    ) -> tuple[list[dict], int]:
        if end < start:
            raise ValueError("Sluttdato må være på eller etter startdato")
        # Validate the input chain even for out-of-order imports, deletions and
        # retroactive coverage changes. Never load FIT/JSON or lazy relationships.
        rows = (
            self.db.query(Activity.activity_id, Activity.start_time, Activity.local_start_date,
                          *(getattr(Activity, name) for name in TSS_INPUTS))
            .filter(activity_date_bounds(None, end))
            .order_by(Activity.start_time, Activity.activity_id)
        )
        if history is None:
            history = threshold_history_rows(self.db)
        by_day = defaultdict(list)
        for row in rows:
            local_day = activity_local_date(row)
            if local_day <= end:
                by_day[local_day].append(row)
        saved = {
            row.day: row for row in self.db.query(DailyTrainingLoad)
            .filter(DailyTrainingLoad.day <= end).all()
        }
        # Quality history includes confirmed rest before the first activity,
        # even when the requested display period starts later.
        anchors = [start, min(by_day, default=start), min(saved, default=start)]
        covered_from = earliest_covered_day(self.db, end)
        if covered_from is not None:
            anchors.append(covered_from)
        first = min(anchors)
        covered = covered_dates(self.db, first, end)
        result = []
        changed = 0
        ctl = atl = 0.0
        now = datetime.now(timezone.utc)
        previous = None
        quality = _LoadQuality()
        for offset in range((end - first).days + 1):
            day = first + timedelta(days=offset)
            activities = by_day.get(day, [])
            # Start the chain at the first activity, not at the first day shown.
            if previous is None and not activities:
                tss, status = _day_inputs([], day in covered, history)
                day_quality = quality.observe(status)
                if day >= start:
                    result.append({**_daily_row(day, tss, status, ctl, atl, self.version), **day_quality})
                if persist and day in saved:
                    self.db.delete(saved[day])
                    changed += 1
                continue
            digest = compute_source_hash({
                "previous": previous, "day": day, "covered": day in covered,
                "activities": [
                    (
                        row.activity_id,
                        row.start_time,
                        row.local_start_date,
                        *(_resolved_inputs(row, history)[name] for name in TSS_INPUTS),
                    )
                    for row in activities
                ],
            })
            previous = digest
            point = saved.get(day)
            if point and point.algorithm_version == self.version and point.source_hash == digest:
                ctl, atl = point.ctl_state, point.atl_state
                tss, status = point.tss, point.coverage_status
            else:
                tss, status = _day_inputs(activities, day in covered, history)
                # Unknown days do not supply evidence for detraining or recovery.
                if tss is not None:
                    if self.legacy and ctl == 0:
                        ctl = atl = tss
                    else:
                        ctl += self.alpha_ctl * (tss - ctl)
                        atl += self.alpha_atl * (tss - atl)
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
            day_quality = quality.observe(status)
            if day >= start:
                result.append({**_daily_row(day, tss, status, ctl, atl, self.version), **day_quality})
        return result, changed

    def calculate_training_load_metrics(self, start_date: date, end_date: date) -> dict:
        comparison_day = end_date - TREND_COMPARE_DAYS * DAY
        # Én serie dekker både visningsperioden og sammenligningsdatoen sju dager tidligere.
        series = self.daily_load(min(start_date, comparison_day), end_date)
        daily = [row for row in series if row["date"] >= start_date.isoformat()]
        observed = [row["tss"] for row in daily if row["tss"] is not None]
        active = [row["tss"] for row in daily if row["coverage_status"] == "activity"]
        avg_daily = round(sum(observed) / len(observed), 2) if observed else None
        latest = daily[-1]
        by_date = {row["date"]: row for row in series}
        comparison = by_date.get(comparison_day.isoformat())
        between = [
            row for row in series
            if comparison_day.isoformat() < row["date"] <= end_date.isoformat()
        ]
        limited, primary, ordered_reasons = form_quality_explanation(
            latest.get("history_days", 0),
            latest["missing_days_last_7_days"],
            latest["missing_days_last_42_days"],
            latest["longest_gap_last_42_days"],
            latest["atl_quality"],
            latest["ctl_quality"],
            latest["form_quality"],
        )
        summary = {
            "current_ctl": latest["ctl"],
            "current_atl": latest["atl"],
            "current_form": latest["form"],
            "total_tss_period": round(sum(observed), 1) if observed else None,
            "avg_daily_tss": avg_daily,
            "avg_daily_load": avg_daily,
            "avg_active_day_load": round(sum(active) / len(active), 2) if active else None,
            "max_daily_tss": max(observed, default=None),
            "days_with_activity": sum(r["coverage_status"] in ("activity", "incomplete") for r in daily),
            "total_days": len(daily),
            "total_calendar_days": len(daily),
            "rest_days": sum(r["coverage_status"] == "rest" for r in daily),
            "missing_days": len(daily) - len(observed),
            "data_coverage_pct": round(100 * len(observed) / len(daily), 2),
            "known_days": len(observed),
            "unknown_days": sum(r["coverage_status"] == "unknown" for r in daily),
            "incomplete_days": sum(r["coverage_status"] == "incomplete" for r in daily),
            "coverage_ratio": len(observed) / len(daily),
            "algorithm_version": self.version,
            "ctl_alpha": self.alpha_ctl,
            "atl_alpha": self.alpha_atl,
            **{field: latest[field] for field in QUALITY_FIELDS},
            "quality_reasons": ordered_reasons,
            "primary_quality_reason": primary,
            "limiting_metric": limited,
            **trend_comparison(latest, comparison, between),
        }
        activities = (
            self.db.query(Activity).options(defer(Activity.detailed_metrics))
            .filter(activity_date_bounds(start_date, end_date))
            .order_by(Activity.start_time, Activity.activity_id)
        )
        history = threshold_history_rows(self.db)
        return {
            "message": "Treningsbelastning beregnet",
            "data": {
                "daily_data": daily,
                "summary": summary,
                "activities": [{
                    "date": activity_local_date(row).isoformat(),
                    "activity_id": row.activity_id,
                    "activity_name": row.activity_name,
                    "duration": row.duration,
                    "distance": row.distance,
                    **activity_load(row, _history_threshold(self.db, row, history)),
                } for row in activities if start_date <= activity_local_date(row) <= end_date],
            },
        }

    calculate_training_load_metrics_simple = calculate_training_load_metrics

    def get_training_load_summary(self, days: int = 30) -> dict:
        end = local_date_from_utc(datetime.now(timezone.utc))
        return self.calculate_training_load_metrics(end - (days - 1) * DAY, end)
