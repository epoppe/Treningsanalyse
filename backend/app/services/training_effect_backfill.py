"""Lokal og begrenset etterfylling av Training Effect og EPOC-kartlegging."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session, defer, joinedload

from ..database.models.activity import Activity, ActivityType
from .training_effect_values import (
    extract_aerobic_training_effect,
    extract_anaerobic_training_effect,
    extract_explicit_epoc,
    extract_garmin_training_load,
    parse_fit_training_effect,
    parse_training_effect,
)

FIT_SESSION_FIELDS = (
    "total_training_effect",
    "total_anaerobic_training_effect",
    "training_effect",
)


def _activity_year(activity: Activity) -> int:
    stamp = activity.local_start_date or (activity.start_time.date() if activity.start_time else None)
    return stamp.year if stamp else 0


def _type_key(activity: Activity) -> str:
    if activity.activity_type is not None:
        return activity.activity_type.type_key or "unknown"
    return "unknown"


def inspect_local_activity_sources(activity: Activity) -> dict[str, Any]:
    details = activity.detailed_metrics if isinstance(activity.detailed_metrics, dict) else {}
    summary = details.get("summaryDTO") if isinstance(details.get("summaryDTO"), dict) else details
    aerobic = extract_aerobic_training_effect(summary) if isinstance(summary, dict) else None
    anaerobic = extract_anaerobic_training_effect(summary) if isinstance(summary, dict) else None
    epoc = extract_explicit_epoc(summary) if isinstance(summary, dict) else None
    load = extract_garmin_training_load(summary) if isinstance(summary, dict) else None
    return {
        "aerobic": aerobic,
        "anaerobic": anaerobic,
        "epoc": epoc,
        "training_load": load,
        "source": "local_detailed_metrics" if any(value is not None for value in (aerobic, anaerobic, epoc, load)) else None,
    }


def inspect_fit_session(fit_path: Path) -> dict[str, Any]:
    result = {"aerobic": None, "anaerobic": None, "epoc": None, "training_load": None, "fields": []}
    try:
        from fitparse import FitFile
    except ImportError:
        return result
    if not fit_path.exists():
        return result
    fitfile = FitFile(str(fit_path))
    for message in fitfile.get_messages("session"):
        for field in message.fields:
            name = str(field.name or "")
            result["fields"].append(name)
            lowered = name.lower()
            if lowered == "epoc" and field.value is not None:
                result["epoc"] = extract_explicit_epoc({"epoc": field.value})
            if name == "total_training_effect":
                result["aerobic"] = parse_fit_training_effect(field.value)
            elif name == "total_anaerobic_training_effect":
                result["anaerobic"] = parse_fit_training_effect(field.value)
            elif "training_load" in lowered and field.value is not None:
                result["training_load"] = extract_garmin_training_load({"training_load": field.value})
    return result


def apply_recovered_activity_metrics(
    activity: Activity,
    *,
    aerobic: Optional[float],
    anaerobic: Optional[float],
    epoc: Optional[float],
    training_load: Optional[float],
) -> dict[str, bool]:
    changed = {
        "aerobic": False,
        "anaerobic": False,
        "epoc": False,
        "training_load": False,
    }
    if aerobic is not None and activity.total_training_effect is None:
        activity.total_training_effect = aerobic
        changed["aerobic"] = True
    if anaerobic is not None and activity.total_anaerobic_training_effect is None:
        activity.total_anaerobic_training_effect = anaerobic
        changed["anaerobic"] = True
    if epoc is not None and activity.epoc is None:
        activity.epoc = epoc
        changed["epoc"] = True
    if training_load is not None and activity.garmin_training_load is None:
        activity.garmin_training_load = training_load
        changed["training_load"] = True
    return changed


def local_fit_candidates(activity_id: str, data_dir: Optional[Path]) -> list[Path]:
    if data_dir is None:
        return []
    names = [f"{activity_id}.fit", f"{activity_id}.FIT"]
    roots = [data_dir / "fit", data_dir / "fits", data_dir]
    found = []
    for root in roots:
        for name in names:
            path = root / name
            if path.exists():
                found.append(path)
    return found


def build_training_effect_coverage(db: Session) -> dict[str, Any]:
    activities = (
        db.query(
            Activity.start_time,
            Activity.local_start_date,
            Activity.total_training_effect,
            Activity.total_anaerobic_training_effect,
            Activity.epoc,
            Activity.legacy_epoc,
            Activity.garmin_training_load,
            Activity.device_name,
            ActivityType.type_key,
        )
        .outerjoin(ActivityType, Activity.activity_type_id == ActivityType.id)
        .all()
    )
    by_year: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    by_type: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    by_device: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    counts = {
        "total_activity_count": 0,
        "aerobic_te_present_count": 0,
        "anaerobic_te_present_count": 0,
        "both_te_present_count": 0,
        "aerobic_te_zero_count": 0,
        "anaerobic_te_zero_count": 0,
        "missing_aerobic_te_count": 0,
        "missing_anaerobic_te_count": 0,
        "explicit_epoc_count": 0,
        "legacy_epoc_count": 0,
        "garmin_training_load_count": 0,
        "missing_epoc_with_garmin_training_load_count": 0,
        "recovered_from_local_data_count": 0,
        "recovered_from_fit_count": 0,
        "recovered_from_garmin_count": 0,
        "unavailable_at_source_count": 0,
        "unknown_source_count": 0,
        "failed_count": 0,
        "aerobic_te_invalid_count": 0,
        "anaerobic_te_invalid_count": 0,
    }
    for (
        start_time,
        local_start_date,
        total_training_effect,
        total_anaerobic_training_effect,
        epoc,
        legacy_epoc,
        garmin_training_load,
        device_name,
        type_key,
    ) in activities:
        counts["total_activity_count"] += 1
        aerobic = parse_training_effect(total_training_effect)
        anaerobic = parse_training_effect(total_anaerobic_training_effect)
        if total_training_effect is not None and aerobic is None:
            counts["aerobic_te_invalid_count"] += 1
        if total_anaerobic_training_effect is not None and anaerobic is None:
            counts["anaerobic_te_invalid_count"] += 1
        stamp = local_start_date or (start_time.date() if start_time else None)
        year = stamp.year if stamp else 0
        type_key = type_key or "unknown"
        device = device_name or "unknown"
        for bucket in (by_year[year], by_type[type_key], by_device[device]):
            bucket["total"] += 1
            if aerobic is not None:
                bucket["aerobic"] += 1
            if anaerobic is not None:
                bucket["anaerobic"] += 1
            if epoc is not None:
                bucket["epoc"] += 1
            if garmin_training_load is not None:
                bucket["garmin_training_load"] += 1
        if aerobic is not None:
            counts["aerobic_te_present_count"] += 1
            if aerobic == 0:
                counts["aerobic_te_zero_count"] += 1
        else:
            counts["missing_aerobic_te_count"] += 1
        if anaerobic is not None:
            counts["anaerobic_te_present_count"] += 1
            if anaerobic == 0:
                counts["anaerobic_te_zero_count"] += 1
        else:
            counts["missing_anaerobic_te_count"] += 1
        if aerobic is not None and anaerobic is not None:
            counts["both_te_present_count"] += 1
        if epoc is not None:
            counts["explicit_epoc_count"] += 1
        if legacy_epoc is not None:
            counts["legacy_epoc_count"] += 1
        if garmin_training_load is not None:
            counts["garmin_training_load_count"] += 1
            if epoc is None:
                counts["missing_epoc_with_garmin_training_load_count"] += 1
        if aerobic is None and anaerobic is None:
            counts["unknown_source_count"] += 1
    return {
        **counts,
        "by_year": {str(year): dict(values) for year, values in sorted(by_year.items())},
        "by_activity_type": {key: dict(values) for key, values in sorted(by_type.items())},
        "by_device": {key: dict(values) for key, values in sorted(by_device.items())},
        "epoc_status": {
            "explicit_epoc_available": counts["explicit_epoc_count"] > 0,
            "reason": (
                "Ingen aktiviteter har eksplisitt EPOC lagret."
                if counts["explicit_epoc_count"] == 0
                else "Eksplisitt EPOC finnes på noen aktiviteter."
            ),
            "garmin_training_load_available_without_epoc": counts["missing_epoc_with_garmin_training_load_count"],
            "legacy_epoc_unknown_origin": counts["legacy_epoc_count"],
        },
        "generated_locally": True,
        "as_of": date.today().isoformat(),
    }


def recover_training_effect_from_local_sources(
    db: Session,
    *,
    data_dir: Optional[Path] = None,
    limit: Optional[int] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    activity_ids: Optional[list[str]] = None,
    selected_metrics: Optional[list[str]] = None,
    missing_only: bool = True,
    batch_size: int = 100,
    dry_run: bool = False,
) -> dict[str, Any]:
    from datetime import datetime, timedelta

    selected = set(selected_metrics or ["aerobic_te", "anaerobic_te", "garmin_training_load", "explicit_epoc"])
    query = (
        db.query(Activity)
        .options(joinedload(Activity.activity_type), defer(Activity.detailed_metrics))
        .order_by(Activity.start_time.asc())
    )
    if activity_ids:
        query = query.filter(Activity.activity_id.in_(list(activity_ids)))
    if start_date is not None:
        query = query.filter(Activity.start_time >= datetime.combine(start_date, datetime.min.time()) - timedelta(days=1))
    if end_date is not None:
        query = query.filter(Activity.start_time <= datetime.combine(end_date, datetime.max.time()) + timedelta(days=1))
    examined = 0
    recovered_local = 0
    recovered_fit = 0
    preview_recoverable = 0
    loaded_detailed = 0
    loaded_fit = 0
    for activity in query.yield_per(max(1, batch_size)):
        day = activity.local_start_date or (activity.start_time.date() if activity.start_time else None)
        if start_date is not None and day is not None and day < start_date:
            continue
        if end_date is not None and day is not None and day > end_date:
            continue
        needs = False
        if "aerobic_te" in selected and parse_training_effect(activity.total_training_effect) is None:
            needs = True
        if "anaerobic_te" in selected and parse_training_effect(activity.total_anaerobic_training_effect) is None:
            needs = True
        if "garmin_training_load" in selected and activity.garmin_training_load is None:
            needs = True
        if "explicit_epoc" in selected and activity.epoc is None:
            needs = True
        if missing_only and not needs:
            continue
        examined += 1
        loaded_detailed += 1
        local = inspect_local_activity_sources(activity)
        if dry_run:
            if any(local.get(key) is not None for key in ("aerobic", "anaerobic", "epoc", "training_load")):
                preview_recoverable += 1
            if limit is not None and examined >= limit:
                break
            continue
        changed = apply_recovered_activity_metrics(
            activity,
            aerobic=local["aerobic"] if "aerobic_te" in selected else None,
            anaerobic=local["anaerobic"] if "anaerobic_te" in selected else None,
            epoc=local["epoc"] if "explicit_epoc" in selected else None,
            training_load=local["training_load"] if "garmin_training_load" in selected else None,
        )
        if any(changed.values()):
            recovered_local += 1
        elif data_dir is not None:
            for fit_path in local_fit_candidates(str(activity.activity_id), data_dir):
                loaded_fit += 1
                fit = inspect_fit_session(fit_path)
                changed = apply_recovered_activity_metrics(
                    activity,
                    aerobic=fit["aerobic"] if "aerobic_te" in selected else None,
                    anaerobic=fit["anaerobic"] if "anaerobic_te" in selected else None,
                    epoc=fit["epoc"] if "explicit_epoc" in selected else None,
                    training_load=fit["training_load"] if "garmin_training_load" in selected else None,
                )
                if any(changed.values()):
                    recovered_fit += 1
                    break
        if limit is not None and examined >= limit:
            break
        if examined % max(1, batch_size) == 0:
            db.flush()
    if not dry_run:
        db.commit()
    bounded = start_date is not None or end_date is not None or bool(activity_ids)
    coverage = {"total_activity_count": examined, "bounded": True} if bounded else build_training_effect_coverage(db)
    coverage["recovered_from_local_data_count"] = recovered_local
    coverage["recovered_from_fit_count"] = recovered_fit
    coverage["examined_missing_count"] = examined
    coverage["preview_recoverable_count"] = preview_recoverable
    coverage["loaded_detailed_metrics_count"] = loaded_detailed
    coverage["loaded_fit_count"] = loaded_fit
    coverage["dry_run"] = dry_run
    coverage["garmin_calls"] = 0
    return coverage
