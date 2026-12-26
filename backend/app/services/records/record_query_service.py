"""Lesing av rekordoversikt, rangering, alder og volum."""

from __future__ import annotations

import time
from datetime import date, timedelta
from typing import Any, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ...database.models.activity import Activity
from ...database.models.records import (
    RecordAchievement,
    RecordAthleteProfile,
    RecordCandidate,
    RecordDefinition,
    RecordHistory,
    RecordMilestone,
    RecordOverride,
    RecordProcessingState,
)
from ...utils.activity_filters import is_running_activity
from ..activity_time import activity_local_date
from .record_definitions import DEFAULT_FAVORITE_DISTANCES_M, distance_label
from . import ALGORITHM_VERSION
from .record_index_service import ACCEPTED, ensure_definitions, job_status

AGE_GROUPS = [(40, 44), (45, 49), (50, 54), (55, 59), (60, 64), (65, 69)]
APPROVE_ACTIONS = {"approve", "document_test"}
REJECT_ACTIONS = {"reject", "exclude"}
_RESPONSE_CACHE: dict[str, tuple[float, Any]] = {}
_CACHE_TTL_S = 30.0


def _data_version(db: Session) -> str:
    latest = db.query(RecordProcessingState.updated_at).order_by(RecordProcessingState.updated_at.desc()).first()
    stamp = "" if latest is None or latest[0] is None else latest[0].isoformat()
    override = db.query(RecordOverride.created_at).order_by(RecordOverride.created_at.desc()).first()
    override_stamp = "" if override is None or override[0] is None else override[0].isoformat()
    override_count = db.query(RecordOverride).filter(RecordOverride.active.is_(True)).count()
    return f"{ALGORITHM_VERSION}:{db.query(RecordProcessingState).count()}:{stamp}:{override_count}:{override_stamp}"


def _cache_get(key: str) -> Any:
    item = _RESPONSE_CACHE.get(key)
    if item is None:
        return None
    stored_at, payload = item
    if time.time() - stored_at > _CACHE_TTL_S:
        _RESPONSE_CACHE.pop(key, None)
        return None
    return payload


def _cache_set(key: str, payload: Any) -> Any:
    _RESPONSE_CACHE[key] = (time.time(), payload)
    return payload


def invalidate_response_cache() -> None:
    _RESPONSE_CACHE.clear()


def age_on(birth: date, day: date) -> int:
    years = day.year - birth.year
    birthday = birth.replace(year=day.year) if not (birth.month == 2 and birth.day == 29 and not _leap(day.year)) else date(day.year, 2, 28)
    if (day.month, day.day) < (birthday.month, birthday.day):
        years -= 1
    return years


def _leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _profile(db: Session) -> RecordAthleteProfile:
    ensure_definitions(db)
    return db.get(RecordAthleteProfile, 1)


def _period_bounds(period: str, date_from: Optional[date], date_to: Optional[date], as_of: date) -> tuple[Optional[date], Optional[date]]:
    if period == "CUSTOM_PERIOD":
        return date_from, date_to
    if period == "CALENDAR_YEAR":
        return date(as_of.year, 1, 1), date(as_of.year, 12, 31)
    if period == "PREVIOUS_CALENDAR_YEAR":
        return date(as_of.year - 1, 1, 1), date(as_of.year - 1, 12, 31)
    windows = {
        "LAST_30_DAYS": 30,
        "LAST_90_DAYS": 90,
        "LAST_180_DAYS": 180,
        "LAST_365_DAYS": 365,
        "LAST_2_YEARS": 730,
        "LAST_5_YEARS": 1825,
    }
    if period in windows:
        return as_of - timedelta(days=windows[period] - 1), as_of
    return None, None


def override_map(db: Session) -> dict[str, str]:
    return _override_map(db)


def _override_map(db: Session) -> dict[str, str]:
    cached = db.info.get("record_overrides")
    if cached is not None:
        return cached
    rows = (
        db.query(RecordOverride)
        .filter(RecordOverride.active.is_(True))
        .order_by(RecordOverride.id.asc())
        .all()
    )
    mapped: dict[str, str] = {}
    for row in rows:
        mapped[row.candidate_id] = row.action
    db.info["record_overrides"] = mapped
    return mapped


def invalidate_query_cache(db: Session) -> None:
    db.info.pop("record_overrides", None)
    db.info.pop("record_definitions", None)
    invalidate_response_cache()
    from ..data_quality.quality_index_service import invalidate_quality_cache

    invalidate_quality_cache()


def effective_quality_status(candidate: RecordCandidate, overrides: dict[str, str]) -> str:
    return _status_with_overrides(candidate, overrides)


def _status_with_overrides(candidate: RecordCandidate, overrides: dict[str, str]) -> str:
    action = overrides.get(candidate.candidate_id)
    if action in REJECT_ACTIONS:
        return "REJECTED"
    if action in APPROVE_ACTIONS:
        return "VERIFIED"
    return candidate.quality_status


def _definition_map(db: Session) -> dict[str, RecordDefinition]:
    cached = db.info.get("record_definitions")
    if cached is not None:
        return cached
    mapped = {row.record_definition_id: row for row in db.query(RecordDefinition).all()}
    db.info["record_definitions"] = mapped
    return mapped


def _accepted_definition_ids(db: Session, definition_ids: set[str]) -> set[str]:
    overrides = _override_map(db)
    approved_ids = [candidate_id for candidate_id, action in overrides.items() if action in APPROVE_ACTIONS]
    rejected_ids = {candidate_id for candidate_id, action in overrides.items() if action in REJECT_ACTIONS}
    query = db.query(
        RecordCandidate.candidate_id,
        RecordCandidate.record_definition_id,
        RecordCandidate.quality_status,
    ).filter(RecordCandidate.metric_value.isnot(None))
    if definition_ids is not None:
        query = query.filter(RecordCandidate.record_definition_id.in_(definition_ids or ["__none__"]))
    status_filter = RecordCandidate.quality_status.in_(tuple(ACCEPTED))
    if approved_ids:
        query = query.filter(or_(status_filter, RecordCandidate.candidate_id.in_(approved_ids)))
    else:
        query = query.filter(status_filter)
    accepted: set[str] = set()
    for candidate_id, definition_id, quality_status in query.all():
        if candidate_id in rejected_ids:
            continue
        action = overrides.get(candidate_id)
        status = "REJECTED" if action in REJECT_ACTIONS else "VERIFIED" if action in APPROVE_ACTIONS else quality_status
        if status in ACCEPTED:
            accepted.add(definition_id)
    return accepted


def _accepted_candidates(
    db: Session,
    definition_id: Optional[str] = None,
    definition_ids: Optional[set[str]] = None,
) -> list[RecordCandidate]:
    overrides = _override_map(db)
    approved_ids = [candidate_id for candidate_id, action in overrides.items() if action in APPROVE_ACTIONS]
    rejected_ids = {candidate_id for candidate_id, action in overrides.items() if action in REJECT_ACTIONS}
    query = db.query(RecordCandidate).filter(RecordCandidate.metric_value.isnot(None))
    if definition_id:
        query = query.filter(RecordCandidate.record_definition_id == definition_id)
    elif definition_ids is not None:
        query = query.filter(RecordCandidate.record_definition_id.in_(definition_ids or ["__none__"]))
    status_filter = RecordCandidate.quality_status.in_(tuple(ACCEPTED))
    if approved_ids:
        query = query.filter(or_(status_filter, RecordCandidate.candidate_id.in_(approved_ids)))
    else:
        query = query.filter(status_filter)
    return [
        row for row in query.all()
        if row.candidate_id not in rejected_ids and _status_with_overrides(row, overrides) in ACCEPTED
    ]


def _best(rows: list[RecordCandidate], direction: str) -> Optional[RecordCandidate]:
    if not rows:
        return None
    if direction == "MINIMIZE":
        return min(rows, key=lambda row: (row.metric_value, row.activity_date.isoformat(), row.activity_id))
    return max(rows, key=lambda row: (row.metric_value, row.activity_date.isoformat()))


def _serialize_candidate(db: Session, row: RecordCandidate, definition: Optional[RecordDefinition] = None) -> dict[str, Any]:
    definition = definition or _definition_map(db).get(row.record_definition_id)
    return {
        "candidate_id": row.candidate_id,
        "record_definition_id": row.record_definition_id,
        "name": None if definition is None else definition.name,
        "category": None if definition is None else definition.category,
        "activity_id": row.activity_id,
        "date": row.activity_date.isoformat(),
        "elapsed_seconds": row.elapsed_seconds,
        "distance_m": row.distance_m,
        "metric_value": row.metric_value,
        "average_hr": row.average_hr,
        "maximum_hr": row.maximum_hr,
        "average_speed_mps": row.average_speed,
        "temperature": row.temperature,
        "elevation_gain": row.elevation_gain,
        "start_distance_m": row.start_distance_m,
        "end_distance_m": row.end_distance_m,
        "start_elapsed_s": row.start_elapsed_s,
        "end_elapsed_s": row.end_elapsed_s,
        "quality_status": _status_with_overrides(row, _override_map(db)),
        "quality_flags": row.quality_flags or [],
        "source_type": row.source_type,
        "time_basis": "elapsed",
        "algorithm_version": row.algorithm_version,
        "definition_version": row.definition_version,
        "prior_distance_m": row.prior_distance_m,
        "prior_elapsed_s": row.prior_elapsed_s,
        "adjustment_type": None if definition is None else definition.adjustment_type,
    }


def overview(db: Session, *, period: str = "ALL_TIME", as_of: Optional[date] = None) -> dict[str, Any]:
    ensure_definitions(db)
    as_of = as_of or date.today()
    cache_key = f"overview:{period}:{as_of.isoformat()}:{_data_version(db)}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    profile = _profile(db)
    favorites = profile.favorite_distances or DEFAULT_FAVORITE_DISTANCES_M
    year_start = date(as_of.year, 1, 1)
    year_end = date(as_of.year, 12, 31)
    year_count = (
        db.query(RecordHistory)
        .filter(
            RecordHistory.event_type == "NEW_ALL_TIME_RECORD",
            RecordHistory.achieved_date >= year_start,
            RecordHistory.achieved_date <= year_end,
        )
        .count()
    )
    recent_count = (
        db.query(RecordHistory)
        .filter(
            RecordHistory.event_type == "NEW_ALL_TIME_RECORD",
            RecordHistory.achieved_date >= as_of - timedelta(days=90),
        )
        .count()
    )
    last = (
        db.query(RecordHistory)
        .order_by(RecordHistory.achieved_date.desc(), RecordHistory.id.desc())
        .first()
    )
    overrides = _override_map(db)
    review_count = 0
    for candidate_id, status in (
        db.query(RecordCandidate.candidate_id, RecordCandidate.quality_status)
        .filter(RecordCandidate.quality_status == "REVIEW_REQUIRED")
        .all()
    ):
        action = overrides.get(candidate_id)
        if action in REJECT_ACTIONS or action in APPROVE_ACTIONS:
            continue
        if status == "REVIEW_REQUIRED":
            review_count += 1
    distance_ids = {
        row.record_definition_id
        for row in db.query(RecordDefinition.record_definition_id).filter(RecordDefinition.category == "distance").all()
    }
    accepted_ids = _accepted_definition_ids(db, distance_ids)
    current_records = len(accepted_ids)
    next_milestone = (
        db.query(RecordMilestone)
        .filter(RecordMilestone.first_date.is_(None))
        .order_by(RecordMilestone.distance_m.asc(), RecordMilestone.threshold_seconds.desc())
        .first()
    )
    payload = {
        "period": period,
        "as_of": as_of.isoformat(),
        "current_record_count": current_records,
        "new_records_this_year": year_count,
        "new_records_last_90_days": recent_count,
        "last_record": None if last is None else {
            "record_definition_id": last.record_definition_id,
            "date": last.achieved_date.isoformat(),
            "value": last.metric_value,
            "activity_id": last.activity_id,
        },
        "next_milestone": None if next_milestone is None else {
            "milestone_id": next_milestone.milestone_id,
            "distance_m": next_milestone.distance_m,
            "threshold_seconds": next_milestone.threshold_seconds,
            "comparison": next_milestone.comparison,
        },
        "review_count": review_count,
        "favorite_distances_m": favorites,
        "birth_date_available": profile.birth_date is not None,
        "adjusted_records": adjusted_status(),
        "index": job_status(db),
        "processed_activities": db.query(RecordProcessingState).count(),
        "method": {
            "time_basis": "elapsed",
            "distance_source": "FIT distance when available, otherwise speed integration",
            "quality_required": True,
        },
    }
    return _cache_set(cache_key, payload)


def distance_table(
    db: Session,
    *,
    period: str = "ALL_TIME",
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    as_of: Optional[date] = None,
    quality_status: Optional[str] = None,
) -> dict[str, Any]:
    ensure_definitions(db)
    as_of = as_of or date.today()
    cache_key = f"distances:{period}:{date_from}:{date_to}:{as_of.isoformat()}:{quality_status}:{_data_version(db)}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    start, end = _period_bounds(period, date_from, date_to, as_of)
    year_start, year_end = date(as_of.year, 1, 1), date(as_of.year, 12, 31)
    recent_start = as_of - timedelta(days=89)
    rows = []
    definitions = (
        db.query(RecordDefinition)
        .filter(RecordDefinition.category == "distance")
        .order_by(RecordDefinition.distance_m.asc())
        .all()
    )
    accepted_all = _accepted_candidates(db, definition_ids={row.record_definition_id for row in definitions})
    by_definition: dict[str, list[RecordCandidate]] = {}
    overrides = _override_map(db)
    for row in accepted_all:
        by_definition.setdefault(row.record_definition_id, []).append(row)
    for definition in definitions:
        accepted = by_definition.get(definition.record_definition_id, [])
        if quality_status:
            accepted = [row for row in accepted if _status_with_overrides(row, overrides) == quality_status]
        period_rows = [
            row for row in accepted
            if (start is None or row.activity_date >= start) and (end is None or row.activity_date <= end)
        ]
        pr = _best(accepted, definition.optimization_direction)
        period_best = _best(period_rows, definition.optimization_direction)
        year_best = _best([row for row in accepted if year_start <= row.activity_date <= year_end], definition.optimization_direction)
        recent_best = _best([row for row in accepted if recent_start <= row.activity_date <= as_of], definition.optimization_direction)
        gap = None
        if pr and period_best and pr.metric_value:
            gap = period_best.metric_value - pr.metric_value
        rows.append({
            "record_definition_id": definition.record_definition_id,
            "distance_m": definition.distance_m,
            "label": distance_label(definition.distance_m or 0),
            "personal_record": None if pr is None else _serialize_candidate(db, pr, definition),
            "period_best": None if period_best is None else _serialize_candidate(db, period_best, definition),
            "year_best": None if year_best is None else _serialize_candidate(db, year_best, definition),
            "best_90_days": None if recent_best is None else _serialize_candidate(db, recent_best, definition),
            "gap_to_record_seconds": gap,
            "qualified_count": len(accepted),
        })
    return _cache_set(cache_key, {"period": period, "rows": rows, "time_basis": "elapsed"})


def category_table(db: Session, category: str, **kwargs: Any) -> dict[str, Any]:
    ensure_definitions(db)
    as_of = kwargs.get("as_of") or date.today()
    start, end = _period_bounds(kwargs.get("period") or "ALL_TIME", kwargs.get("date_from"), kwargs.get("date_to"), as_of)
    definitions = db.query(RecordDefinition).filter(RecordDefinition.category == category).all()
    definition_ids = {row.record_definition_id for row in definitions}
    accepted_all = [
        row for row in _accepted_candidates(db, definition_ids=definition_ids)
        if (start is None or row.activity_date >= start)
        and (end is None or row.activity_date <= end)
    ]
    by_definition: dict[str, list[RecordCandidate]] = {}
    for row in accepted_all:
        by_definition.setdefault(row.record_definition_id, []).append(row)
    rows = []
    for definition in definitions:
        accepted = by_definition.get(definition.record_definition_id, [])
        best = _best(accepted, definition.optimization_direction)
        rows.append({
            "record_definition_id": definition.record_definition_id,
            "name": definition.name,
            "best": None if best is None else _serialize_candidate(db, best, definition),
            "count": len(accepted),
        })
    return {"category": category, "rows": rows, "time_basis": "elapsed"}


def ranking(
    db: Session,
    definition_id: str,
    *,
    limit: int = 25,
    mode: str = "BEST_PER_ACTIVITY",
    period: str = "ALL_TIME",
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    as_of: Optional[date] = None,
) -> dict[str, Any]:
    definition = db.get(RecordDefinition, definition_id)
    if definition is None:
        return {"rows": [], "error": "unknown_definition"}
    start, end = _period_bounds(period, date_from, date_to, as_of or date.today())
    rows = [
        row for row in _accepted_candidates(db, definition_id)
        if (start is None or row.activity_date >= start)
        and (end is None or row.activity_date <= end)
    ]
    if mode == "BEST_PER_DAY":
        grouped: dict[date, RecordCandidate] = {}
        for row in rows:
            current = grouped.get(row.activity_date)
            if current is None or _better_row(definition.optimization_direction, row, current):
                grouped[row.activity_date] = row
        rows = list(grouped.values())
    elif mode == "BEST_PER_ACTIVITY":
        grouped_a: dict[str, RecordCandidate] = {}
        for row in rows:
            current = grouped_a.get(row.activity_id)
            if current is None or _better_row(definition.optimization_direction, row, current):
                grouped_a[row.activity_id] = row
        rows = list(grouped_a.values())
    elif mode == "DISTINCT_EFFORTS":
        rows = _distinct_efforts(rows, definition.optimization_direction)
    reverse = definition.optimization_direction == "MAXIMIZE"
    rows.sort(key=lambda row: row.metric_value, reverse=reverse)
    ranked = []
    place = 0
    last_value = None
    for index, row in enumerate(rows[:limit], start=1):
        if last_value is None or abs(row.metric_value - last_value) > 1e-3:
            place = index
            last_value = row.metric_value
        payload = _serialize_candidate(db, row, definition)
        payload["rank"] = place
        ranked.append(payload)
    return {
        "record_definition_id": definition_id,
        "ranking_mode": mode,
        "tie_rule": "Like verdier innen 0.001 deler plass. Ingen tilfeldig tie-break.",
        "overlap_rule": "DISTINCT_EFFORTS hopper over kandidater i samme aktivitet med mer enn 50 prosent overlapp i elapsed-vindu.",
        "rows": ranked,
    }


def _distinct_efforts(rows: list[RecordCandidate], direction: str) -> list[RecordCandidate]:
    ordered = sorted(rows, key=lambda row: row.metric_value, reverse=(direction == "MAXIMIZE"))
    kept: list[RecordCandidate] = []
    for row in ordered:
        if any(_overlaps(row, other) for other in kept if other.activity_id == row.activity_id):
            continue
        kept.append(row)
    return kept


def _overlaps(left: RecordCandidate, right: RecordCandidate) -> bool:
    if left.start_elapsed_s is None or left.end_elapsed_s is None or right.start_elapsed_s is None or right.end_elapsed_s is None:
        return left.candidate_id != right.candidate_id and left.activity_id == right.activity_id
    start = max(left.start_elapsed_s, right.start_elapsed_s)
    end = min(left.end_elapsed_s, right.end_elapsed_s)
    overlap = max(0.0, end - start)
    span = min(left.end_elapsed_s - left.start_elapsed_s, right.end_elapsed_s - right.start_elapsed_s)
    return span > 0 and overlap / span > 0.5


def _better_row(direction: str, row: RecordCandidate, current: RecordCandidate) -> bool:
    if direction == "MINIMIZE":
        return row.metric_value < current.metric_value
    return row.metric_value > current.metric_value


def history(db: Session, definition_id: str) -> dict[str, Any]:
    definition = db.get(RecordDefinition, definition_id)
    points = _accepted_candidates(db, definition_id)
    points.sort(key=lambda row: (row.activity_date, row.activity_id))
    progression = (
        db.query(RecordHistory)
        .filter(RecordHistory.record_definition_id == definition_id)
        .order_by(RecordHistory.achieved_date.asc(), RecordHistory.id.asc())
        .all()
    )
    return {
        "record_definition_id": definition_id,
        "name": None if definition is None else definition.name,
        "points": [_serialize_candidate(db, row, definition) for row in points],
        "progression": [
            {
                "date": row.achieved_date.isoformat(),
                "value": row.metric_value,
                "previous_value": row.previous_value,
                "improvement": row.improvement,
                "improvement_pct": row.improvement_pct,
                "event_type": row.event_type,
                "activity_id": row.activity_id,
                "candidate_id": row.candidate_id,
            }
            for row in progression
        ],
    }


def matrix(db: Session, *, by: str = "year") -> dict[str, Any]:
    profile = _profile(db)
    distances = [400, 600, 1000, 3000, 5000, 10000, 21097.5]
    columns: list[Any] = []
    cells = []
    accepted_by_distance = {
        distance: _accepted_candidates(db, f"dist_{distance:g}")
        for distance in distances
    }
    if by == "age":
        if profile.birth_date is None:
            return {"available": False, "reason": "Fødselsdato mangler", "rows": []}
        ages = set()
        for distance in distances:
            for row in accepted_by_distance[distance]:
                ages.add(age_on(profile.birth_date, row.activity_date))
        columns = sorted(ages)
    else:
        years = set()
        for distance in distances:
            for row in accepted_by_distance[distance]:
                years.add(row.activity_date.year)
        columns = sorted(years)
    for distance in distances:
        accepted = accepted_by_distance[distance]
        pr = _best(accepted, "MINIMIZE")
        row_cells = []
        for column in columns:
            if by == "age":
                subset = [row for row in accepted if age_on(profile.birth_date, row.activity_date) == column]
            else:
                subset = [row for row in accepted if row.activity_date.year == column]
            best = _best(subset, "MINIMIZE")
            row_cells.append({
                "column": column,
                "value": None if best is None else best.metric_value,
                "count": len(subset),
                "pct_of_record": None if best is None or pr is None or not pr.metric_value else 100.0 * best.metric_value / pr.metric_value,
                "activity_id": None if best is None else best.activity_id,
            })
        cells.append({"distance_m": distance, "label": distance_label(distance), "cells": row_cells, "record": None if pr is None else pr.metric_value})
    return {"available": True, "by": by, "columns": columns, "rows": cells}


def age_records(db: Session) -> dict[str, Any]:
    profile = _profile(db)
    if profile.birth_date is None:
        return {
            "available": False,
            "reason": "Aldersbestemte rekorder krever fødselsdato. Oppgi den i rekordprofilen.",
            "age_grading": age_grading_contract(),
        }
    distances = [1000, 5000, 10000, 21097.5]
    accepted_by_distance = {distance: _accepted_candidates(db, f"dist_{distance:g}") for distance in distances}
    by_age = []
    for distance in distances:
        accepted = accepted_by_distance[distance]
        ages = sorted({age_on(profile.birth_date, row.activity_date) for row in accepted})
        for age in ages:
            best = _best([row for row in accepted if age_on(profile.birth_date, row.activity_date) == age], "MINIMIZE")
            if best:
                by_age.append({"distance_m": distance, "age": age, "best": _serialize_candidate(db, best)})
    after = []
    for threshold in (40, 45, 50, 55, 60):
        for distance in distances:
            accepted = [
                row for row in accepted_by_distance[distance]
                if age_on(profile.birth_date, row.activity_date) >= threshold
            ]
            best = _best(accepted, "MINIMIZE")
            if best:
                after.append({"distance_m": distance, "after_age": threshold, "best": _serialize_candidate(db, best)})
    groups = []
    for start, end in AGE_GROUPS:
        for distance in distances:
            accepted = [
                row for row in accepted_by_distance[distance]
                if start <= age_on(profile.birth_date, row.activity_date) <= end
            ]
            best = _best(accepted, "MINIMIZE")
            if best:
                groups.append({"distance_m": distance, "group": f"{start}-{end}", "best": _serialize_candidate(db, best)})
    return {
        "available": True,
        "birth_date": profile.birth_date.isoformat(),
        "calendar_rule": "Alder er fylte år på lokal aktivitetsdato. 29. februar markeres 28. februar i år som ikke er skuddår.",
        "by_age": by_age,
        "after_age": after,
        "groups": groups,
        "age_grading": age_grading_contract(),
    }


def age_grading_contract() -> dict[str, Any]:
    return {
        "available": False,
        "reason": "Ingen dokumentert og lisensiert Age Grading-tabell er tilgjengelig i applikasjonen.",
        "fields": ["graded_time", "percentage", "reference_distance", "reference_age", "table_version", "method"],
    }


def milestones(db: Session) -> dict[str, Any]:
    ensure_definitions(db)
    rows = db.query(RecordMilestone).order_by(RecordMilestone.distance_m.asc(), RecordMilestone.threshold_seconds.desc()).all()
    return {
        "rows": [
            {
                "milestone_id": row.milestone_id,
                "distance_m": row.distance_m,
                "threshold_seconds": row.threshold_seconds,
                "comparison": row.comparison,
                "achieved": row.first_date is not None,
                "date": None if row.first_date is None else row.first_date.isoformat(),
                "activity_id": row.first_activity_id,
                "uncertain": row.uncertain,
                "user_defined": row.user_defined,
            }
            for row in rows
        ]
    }


def review_queue(db: Session, limit: int = 200) -> dict[str, Any]:
    overrides = _override_map(db)
    visible = []
    query = (
        db.query(RecordCandidate)
        .filter(RecordCandidate.quality_status == "REVIEW_REQUIRED")
        .order_by(RecordCandidate.activity_date.desc(), RecordCandidate.candidate_id.asc())
    )
    for row in query.yield_per(400):
        action = overrides.get(row.candidate_id)
        if action in REJECT_ACTIONS or action in APPROVE_ACTIONS:
            continue
        visible.append(row)
        if len(visible) >= limit:
            break
    return {"rows": [_serialize_candidate(db, row) for row in visible], "limit": limit}


def activity_achievements(db: Session, activity_id: str) -> dict[str, Any]:
    rows = (
        db.query(RecordAchievement)
        .filter(RecordAchievement.activity_id == str(activity_id))
        .order_by(RecordAchievement.priority.asc())
        .all()
    )
    candidates = db.query(RecordCandidate).filter(RecordCandidate.activity_id == str(activity_id)).all()
    definition_ids = {candidate.record_definition_id for candidate in candidates}
    definitions = _definition_map(db)
    accepted = _accepted_candidates(db, definition_ids=definition_ids)
    best_ids = set()
    by_definition: dict[str, list[RecordCandidate]] = {}
    for row in accepted:
        by_definition.setdefault(row.record_definition_id, []).append(row)
    for candidate in candidates:
        definition = definitions.get(candidate.record_definition_id)
        if definition is None:
            continue
        best = _best(by_definition.get(candidate.record_definition_id, []), definition.optimization_direction)
        if best and best.candidate_id == candidate.candidate_id:
            best_ids.add(candidate.candidate_id)
    return {
        "activity_id": activity_id,
        "achievements": [
            {
                "event_type": row.event_type,
                "title": row.title,
                "detail": row.detail,
                "date": row.achieved_date.isoformat(),
                "candidate_id": row.candidate_id,
                "still_current": row.candidate_id in best_ids,
                "historical": row.historical,
                "badges": row.badges or [],
            }
            for row in rows
        ],
        "candidates": [
            _serialize_candidate(db, row)
            for row in candidates
            if row.record_definition_id.startswith("dist_")
        ],
    }


def recent_achievements(db: Session, limit: int = 5) -> dict[str, Any]:
    rows = (
        db.query(RecordAchievement)
        .filter(RecordAchievement.dashboard_visible.is_(True), RecordAchievement.historical.is_(False))
        .order_by(RecordAchievement.achieved_date.desc(), RecordAchievement.priority.asc())
        .limit(50)
        .all()
    )
    grouped = []
    seen = set()
    for row in rows:
        key = (row.activity_id, row.record_definition_id)
        if key in seen:
            continue
        seen.add(key)
        grouped.append({
            "title": row.title,
            "detail": row.detail,
            "date": row.achieved_date.isoformat(),
            "activity_id": row.activity_id,
            "event_type": row.event_type,
            "badges": row.badges or [],
        })
        if len(grouped) >= limit:
            break
    return {"rows": grouped, "more_href": "/rekorder"}


def volume_records(db: Session) -> dict[str, Any]:
    activities = db.query(Activity).all()
    runs = [activity for activity in activities if is_running_activity(activity, include_treadmill=True)]
    unique = []
    for activity in sorted(runs, key=lambda item: item.start_time or date.min):
        duplicate = False
        for kept in unique:
            if activity.start_time and kept.start_time and abs((activity.start_time - kept.start_time).total_seconds()) <= 120:
                if abs((activity.distance or 0) - (kept.distance or 0)) < 30:
                    duplicate = True
                    break
        if not duplicate:
            unique.append(activity)
    longest = max(unique, key=lambda item: item.distance or 0, default=None)
    longest_time = max(unique, key=lambda item: item.duration or 0, default=None)
    ascent = max(unique, key=lambda item: item.total_ascent or 0, default=None)
    return {
        "note": "Volumrekorder beskriver treningsmengde og er ikke en anbefaling om å øke belastningen.",
        "longest_run": None if longest is None else {"activity_id": longest.activity_id, "distance_m": longest.distance, "date": activity_local_date(longest).isoformat()},
        "longest_time": None if longest_time is None else {"activity_id": longest_time.activity_id, "duration_s": longest_time.duration, "date": activity_local_date(longest_time).isoformat()},
        "most_ascent": None if ascent is None or not ascent.total_ascent else {"activity_id": ascent.activity_id, "ascent_m": ascent.total_ascent, "date": activity_local_date(ascent).isoformat()},
        "activity_count": len(unique),
    }


def adjusted_status() -> dict[str, Any]:
    try:
        from ..adjustments.adjustment_registry import get_cached_overview
        snapshot = get_cached_overview() or {}
    except Exception:
        snapshot = {}
    status = snapshot.get("combined_status") or snapshot.get("status") or "UNAVAILABLE"
    validated = status in {"VALIDATED", "ACTIVE"}
    return {
        "available": validated,
        "status": status if snapshot else "UNAVAILABLE",
        "reason": None if validated else "Modelljusterte rekorder krever validert temperatur- og terrengmodell fra 7B.9. Observerte rekorder påvirkes ikke.",
    }


def candidate_detail(db: Session, candidate_id: str) -> Optional[dict[str, Any]]:
    row = db.get(RecordCandidate, candidate_id)
    if row is None:
        return None
    return _serialize_candidate(db, row)
