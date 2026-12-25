"""Vurderer om hver analyse har tilstrekkelig datagrunnlag."""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

from sqlalchemy.orm import Session, load_only

from ...database.models.activity import Activity
from ...database.models.records import RecordCandidate
from ...database.models.sleep import HRV, Sleep
from ...database.models.steady_running_segment import SteadyRunningSegmentRecord
from ...utils.activity_filters import apply_running_activity_filter
from ..records.record_index_service import ACCEPTED
from ..records.record_query_service import effective_quality_status, override_map
from ..temperature_quality import SOURCE_EXTERNAL_WEATHER, assess_temperature
from .quality_rules import ratio_pct

READY = "READY"
LIMITED = "LIMITED"
INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
UNAVAILABLE = "UNAVAILABLE"
NOT_VALIDATED = "NOT_VALIDATED"


def _status(available: int, qualified: int, *, minimum: int, model_status: str, data_present: bool) -> str:
    if not data_present:
        return UNAVAILABLE
    if qualified < minimum:
        return INSUFFICIENT_DATA
    if model_status in {NOT_VALIDATED, "DIAGNOSTIC", "DIAGNOSTIC_ONLY"}:
        return NOT_VALIDATED
    if qualified < minimum * 2:
        return LIMITED
    return READY


def _record_readiness(db: Session, definition_id: str, label: str) -> dict[str, Any]:
    overrides = override_map(db)
    rows = db.query(RecordCandidate).filter(RecordCandidate.record_definition_id == definition_id).all()
    qualified = [
        row for row in rows
        if effective_quality_status(row, overrides) in ACCEPTED
    ]
    review = [
        row for row in rows
        if effective_quality_status(row, overrides) == "REVIEW_REQUIRED"
    ]
    activities = {row.activity_id for row in qualified}
    days = {row.activity_date for row in qualified}
    dates = [row.activity_date for row in qualified]
    model_status = "VALIDATED" if qualified else "NOT_VALIDATED"
    status = _status(len(rows), len(qualified), minimum=1, model_status="VALIDATED" if qualified else NOT_VALIDATED, data_present=bool(rows) or bool(qualified))
    if not rows:
        status = UNAVAILABLE
    elif not qualified and review:
        status = LIMITED
    return {
        "analysis_id": definition_id,
        "label": label,
        "required_data": ["FIT-serie", "distanse", "tid"],
        "available_count": len(rows),
        "qualified_count": len(qualified),
        "independent_activities": len(activities),
        "independent_days": len(days),
        "period_start": min(dates).isoformat() if dates else None,
        "period_end": max(dates).isoformat() if dates else None,
        "model_status": model_status,
        "validation_status": "EFFECTIVE_QUALITY_STATUS",
        "status": status,
        "limitations": ["REVIEW_REQUIRED gjenstår"] if review else [],
        "improvements": ["Kontroller usikre kandidater manuelt"] if review else [],
        "uncertain_count": len(review),
    }


def build_analysis_readiness(db: Session) -> dict[str, Any]:
    from .activity_quality_service import ACTIVITY_LOAD_COLUMNS, series_activity_ids
    series_ids = series_activity_ids()
    runs = apply_running_activity_filter(
        db.query(Activity).options(load_only(*ACTIVITY_LOAD_COLUMNS)),
        include_treadmill=True,
    ).all()
    outdoor = apply_running_activity_filter(
        db.query(Activity).options(load_only(*ACTIVITY_LOAD_COLUMNS)),
        include_treadmill=False,
    ).all()
    hr_speed = [row for row in runs if row.average_heart_rate is not None and row.average_speed]
    weather = []
    elevation = [row for row in outdoor if row.total_ascent is not None]
    for row in outdoor:
        assessed = assess_temperature(
            activity_temperature=row.temperature,
            weather_condition=row.weather_condition,
            weather_source=row.weather_source,
        )
        if assessed.get("temperature_source") == SOURCE_EXTERNAL_WEATHER or assessed.get("activity_temperature_source") == SOURCE_EXTERNAL_WEATHER:
            weather.append(row)
    sleep_nights = db.query(Sleep).count()
    hrv_nights = db.query(HRV).count()
    segments = db.query(SteadyRunningSegmentRecord).count()
    days = {row.local_start_date or (row.start_time.date() if row.start_time else None) for row in runs}
    days.discard(None)

    analyses = [
        _record_readiness(db, "dist_600", "Personlige rekorder 600 m"),
        _record_readiness(db, "dist_1000", "Personlige rekorder 1000 m"),
        _record_readiness(db, "dist_5000", "Personlige rekorder 5 km"),
        _record_readiness(db, "dist_10000", "Personlige rekorder 10 km"),
        _record_readiness(db, "dist_21097.5", "Halvmaratonprestasjoner"),
    ]

    def add(analysis_id: str, label: str, required: list[str], available: int, qualified: int, activities: int, day_count: int, minimum: int, model_status: str, limitations: list[str], improvements: list[str], data_present: bool, start: Optional[date] = None, end: Optional[date] = None):
        analyses.append({
            "analysis_id": analysis_id,
            "label": label,
            "required_data": required,
            "available_count": available,
            "qualified_count": qualified,
            "independent_activities": activities,
            "independent_days": day_count,
            "period_start": start.isoformat() if start else None,
            "period_end": end.isoformat() if end else None,
            "model_status": model_status,
            "validation_status": model_status,
            "status": _status(available, qualified, minimum=minimum, model_status=model_status, data_present=data_present),
            "limitations": limitations,
            "improvements": improvements,
        })

    run_dates = [row.local_start_date or row.start_time.date() for row in runs if row.local_start_date or row.start_time]
    start = min(run_dates) if run_dates else None
    end = max(run_dates) if run_dates else None
    add("hr_at_speed", "Puls ved fast hastighet", ["puls", "hastighet", "stabile segmenter"], len(runs), len(hr_speed), len(hr_speed), len(days), 20, "DIAGNOSTIC" if segments else NOT_VALIDATED, ["Krever stabile segmenter"], ["Synkroniser detaljerte serier lokalt"], bool(runs), start, end)
    add("speed_at_hr", "Hastighet ved fast puls", ["puls", "hastighet"], len(runs), len(hr_speed), len(hr_speed), len(days), 20, "DIAGNOSTIC" if segments else NOT_VALIDATED, [], ["Øk antall stabile økter"], bool(runs), start, end)
    add("aerobic_efficiency", "Aerob effektivitet", ["puls", "hastighet"], len(runs), len(hr_speed), len(hr_speed), len(days), 15, "DIAGNOSTIC", [], [], bool(runs), start, end)
    add("cardiac_drift", "Cardiac drift", ["pulsserie", "varighet"], len(runs), sum(1 for row in runs if row.hr_drift_pct is not None), sum(1 for row in runs if row.hr_drift_pct is not None), len(days), 10, "DIAGNOSTIC", [], [], bool(runs), start, end)
    add("durability", "Durability", ["lange løp", "puls", "hastighet"], len(runs), sum(1 for row in runs if (row.distance or 0) >= 15000), sum(1 for row in runs if (row.distance or 0) >= 15000), len(days), 8, "DIAGNOSTIC", [], [], bool(runs), start, end)
    add("uphill", "Motbakkeprestasjon", ["høyde", "GPS", "hastighet"], len(outdoor), len(elevation), len(elevation), len(days), 10, "DIAGNOSTIC", ["Høydekvalitet påvirker VAM"], [], bool(outdoor), start, end)
    add("temperature_adjustment", "Temperaturjustering", ["dokumentert lufttemperatur", "puls", "hastighet"], len(outdoor), len(weather), len(weather), len({row.local_start_date for row in weather if row.local_start_date}), 30, NOT_VALIDATED, ["Klokketemperatur er ikke dokumentert lufttemperatur"], ["Lagre værkilde lokalt"], bool(outdoor), start, end)
    add("grade_adjustment", "Stigningsjustering", ["høyde", "segmenter"], len(outdoor), len(elevation), len(elevation), len(days), 30, NOT_VALIDATED, [], [], bool(outdoor), start, end)
    add("combined_adjustment", "Kombinert miljøjustering", ["temperatur", "stigning"], len(outdoor), min(len(weather), len(elevation)), min(len(weather), len(elevation)), len(days), 60, NOT_VALIDATED, [], [], bool(outdoor), start, end)
    add("sleep_performance", "Søvn og prestasjon", ["søvn", "påfølgende treningsdag"], sleep_nights, min(sleep_nights, len(days)), min(sleep_nights, len(runs)), sleep_nights, 20, NOT_VALIDATED, ["Kobles til påfølgende treningsdag"], [], sleep_nights > 0)
    add("hrv_performance", "HRV og prestasjon", ["nattlig HRV", "prestasjon"], hrv_nights, min(hrv_nights, len(days)), min(hrv_nights, len(runs)), hrv_nights, 20, NOT_VALIDATED, ["HRV forventes ikke før dokumentert kildestøtte"], [], hrv_nights > 0)
    add("load_performance", "Belastning og prestasjon", ["Training Load eller TSS", "prestasjon"], len(runs), sum(1 for row in runs if row.garmin_training_load is not None or row.training_stress_score is not None), len(runs), len(days), 20, "DIAGNOSTIC", ["TSS og Garmin Training Load er ulike skalaer"], [], bool(runs), start, end)
    add("stress_recovery", "Stress og restitusjon", ["stress", "Body Battery eller søvn"], db.query(Sleep).count(), sleep_nights, sleep_nights, sleep_nights, 20, NOT_VALIDATED, [], [], sleep_nights > 0)
    add("form_history", "Historisk formutvikling", ["stabile segmenter", "puls", "hastighet"], segments, segments, len(runs), len(days), 20, "DIAGNOSTIC" if segments else UNAVAILABLE, [], [], segments > 0 or bool(runs), start, end)
    add("route_recognition", "Rutegjenkjenning", ["GPS"], len(outdoor), sum(1 for row in outdoor if str(row.activity_id) in series_ids or row.has_detailed_data), len(outdoor), len(days), 10, "DIAGNOSTIC", [], [], bool(outdoor), start, end)
    add("segment_recognition", "Segmentgjenkjenning", ["GPS", "tidsserie"], len(outdoor), segments, len(outdoor), len(days), 10, "DIAGNOSTIC" if segments else INSUFFICIENT_DATA, [], [], bool(outdoor), start, end)

    counts = {
        "ready": sum(1 for item in analyses if item["status"] == READY),
        "limited": sum(1 for item in analyses if item["status"] in {LIMITED, NOT_VALIDATED}),
        "insufficient": sum(1 for item in analyses if item["status"] == INSUFFICIENT_DATA),
        "unavailable": sum(1 for item in analyses if item["status"] == UNAVAILABLE),
    }
    return {
        "analyses": analyses,
        "counts": counts,
        "observation_ratio_note": ratio_pct(counts["ready"], len(analyses)),
    }
