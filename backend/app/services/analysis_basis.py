"""Lokal status for datagrunnlaget i én analyse.

Lesingen bruker lagrede rader og teller observasjoner. Den kaller ikke Garmin,
skanner ikke FIT-filer og starter ikke reparasjon.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session, load_only

from ..database.models.activity import Activity, ActivityType
from ..database.models.body_battery import BodyBattery
from ..database.models.data_repair import DataRepairAttempt
from ..database.models.garmin_health import GarminHealthTimeseries
from ..database.models.health_data_missing import HealthDataMissing
from ..database.models.sleep import HRV, Sleep
from ..database.models.steady_running_segment import SteadyRunningSegmentRecord
from ..database.models.stress import Stress
from ..database.models.training_load import DailyTrainingLoad
from ..utils.activity_filters import RUNNING_TYPE_KEYS, TREADMILL_TYPE_KEYS
from .activity_time import activity_local_date
from .data_quality.value_status import local_today
from .data_repair.repair_repository import active_job

# Felles kontrakt. Eldre tjenester bruker andre navn for samme betydning.
STATUS_MAP = {
    "AVAILABLE": "available",
    "DATA_AVAILABLE": "available",
    "available": "available",
    "PARTIAL": "partial",
    "PARTIAL_DATA": "partial",
    "partial": "partial",
    "not_synced": "not_synced",
    "MISSING": "not_synced",
    "MISSING_EXPECTED": "not_synced",
    "NO_DATA": "reported_empty",
    "reported_empty": "reported_empty",
    "garmin_reported_none": "reported_empty",
    "NOT_VERIFIED": "unknown",
    "UNKNOWN_AVAILABILITY": "unknown",
    "unknown": "unknown",
    "UNSUPPORTED": "not_supported",
    "NOT_SUPPORTED": "not_supported",
    "not_stored": "not_supported",
    "calculation_missing": "calculation_missing",
    "OUTDATED": "outdated",
    "outdated": "outdated",
    "in_progress": "in_progress",
    "CALCULATION_FAILED": "failed",
    "TEMPORARY_ERROR": "failed",
    "RATE_LIMITED": "failed",
    "failed": "failed",
    "INVALID": "rejected_quality",
    "rejected_quality": "rejected_quality",
    "INSUFFICIENT_DATA": "insufficient_sample",
    "INSUFFICIENT_INPUT": "insufficient_sample",
    "insufficient_sample": "insufficient_sample",
}

RUNNING = RUNNING_TYPE_KEYS | TREADMILL_TYPE_KEYS
FORM_MINIMUM = 20  # Samme terskel som puls ved fast hastighet i analysegrunnlaget.

NIGHT_TRACKS = (
    ("sleep_stages", "Søvnforløp", "sleep_timeline", "sleep", True),
    ("heart_rate", "Puls", "heart_rate_day", None, True),
    ("hrv", "Nattlig HRV", "hrv_night", "hrv", True),
    ("respiration", "Respirasjon", "respiration_day", None, False),
    ("spo2", "SpO₂", "spo2_day", None, False),
)
DAY_TRACKS = (
    ("heart_rate", "Puls", "heart_rate_day", None, True),
    ("stress", "Stress", None, "stress", True),
    ("body_battery", "Body Battery", None, None, True),
    ("steps", "Skritt", "steps_interval", None, False),
    ("respiration", "Respirasjon", "respiration_day", None, False),
    ("spo2", "SpO₂", "spo2_day", None, False),
)


class AnalysisBasisError(ValueError):
    """Ugyldig analyse eller periode."""


def map_status(value: Optional[str]) -> str:
    if not value:
        return "unknown"
    return STATUS_MAP.get(value, "unknown")


def _parse_day(value: Optional[str | date]) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _period(start: Optional[str], end: Optional[str], day: Optional[str]) -> tuple[date, date]:
    today = local_today()
    if day:
        chosen = _parse_day(day)
        if chosen is None:
            raise AnalysisBasisError("Ugyldig dato.")
        return chosen, chosen
    end_day = _parse_day(end) or today
    start_day = _parse_day(start) or (end_day - timedelta(days=29))
    if start_day > end_day:
        start_day, end_day = end_day, start_day
    if (end_day - start_day).days > 8000:
        raise AnalysisBasisError("Perioden er lengre enn 8000 dager.")
    return start_day, end_day


def _complete_end(end: date, *, include_today: bool) -> date:
    today = local_today()
    if end < today:
        return end
    if include_today:
        return min(end, today)
    return min(end, today - timedelta(days=1))


def _dates(start: date, end: date) -> list[date]:
    if end < start:
        return []
    days = []
    cursor = start
    while cursor <= end:
        days.append(cursor)
        cursor += timedelta(days=1)
    return days


def _missing_dates(db: Session, data_type: str, start: date, end: date) -> set[date]:
    rows = (
        db.query(HealthDataMissing.missing_date)
        .filter(
            HealthDataMissing.data_type == data_type,
            HealthDataMissing.missing_date >= start,
            HealthDataMissing.missing_date <= end,
        )
        .all()
    )
    return {row[0] for row in rows}


def _series_dates(db: Session, metric_type: str, start: date, end: date) -> dict[date, GarminHealthTimeseries]:
    rows = (
        db.query(GarminHealthTimeseries)
        .filter(
            GarminHealthTimeseries.metric_type == metric_type,
            GarminHealthTimeseries.calendar_date >= start - timedelta(days=1),
            GarminHealthTimeseries.calendar_date <= end + timedelta(days=1),
        )
        .all()
    )
    return {row.calendar_date: row for row in rows}


FAILURE_METRICS = {
    "sleep": ("health.sleep",),
    "hrv": ("health.hrv_night",),
    "night": ("health.sleep", "health.hrv_night", "health.heart_rate_day", "health.respiration", "health.spo2"),
    "day": ("health.heart_rate_day", "health.stress", "health.steps", "health.respiration", "health.spo2"),
    "form": (),
    "load": ("activity.aerobic_te", "activity.garmin_training_load", "daily.ctl"),
    "today": ("health.sleep", "health.hrv_night", "activity.aerobic_te", "daily.ctl"),
    "plan": ("health.sleep", "health.hrv_night", "activity.aerobic_te", "daily.ctl"),
}


def _target_overlaps(target_key: str, start: date, end: date) -> bool:
    dates = []
    for token in str(target_key).replace("/", "-").split(":"):
        try:
            dates.append(date.fromisoformat(token[:10]))
        except ValueError:
            continue
    if not dates:
        return True
    return min(dates) <= end and max(dates) >= start


def _attempt_failure(db: Session, metric_ids: tuple[str, ...], start: date, end: date) -> Optional[str]:
    if not metric_ids:
        return None
    rows = (
        db.query(DataRepairAttempt)
        .filter(
            DataRepairAttempt.metric_id.in_(metric_ids),
            DataRepairAttempt.last_outcome.in_(("AUTH_REQUIRED", "RATE_LIMITED", "FAILED")),
        )
        .order_by(DataRepairAttempt.last_attempt_at.desc())
        .all()
    )
    for row in rows:
        if _target_overlaps(row.target_key, start, end):
            return row.last_outcome
    return None


def _expected_nights(start: date, end: date, observed: set[date]) -> list[date]:
    today = local_today()
    days = _dates(start, min(end, today))
    if start <= today <= end and today not in observed:
        return [day for day in days if day != today]
    return days


def _job_in_progress(db: Session) -> Optional[str]:
    job = active_job(db)
    return None if job is None else job.job_id


def _item(
    item_id: str,
    label: str,
    status: str,
    *,
    available: Optional[int] = None,
    expected: Optional[int] = None,
    detail: str,
    optional: bool = False,
    denominator_rule: str,
) -> dict[str, Any]:
    return {
        "id": item_id,
        "label": label,
        "status": status,
        "available": available,
        "expected": expected,
        "optional": optional,
        "detail": detail,
        "denominator_rule": denominator_rule,
    }


def _coverage_status(available: int, expected: int, confirmed_empty: int, unknown: int) -> str:
    if expected <= 0:
        return "unknown"
    if available >= expected:
        return "available"
    if available > 0:
        return "partial"
    if confirmed_empty >= expected:
        return "reported_empty"
    if confirmed_empty > 0 and available == 0:
        return "partial"
    return "not_synced"


def _night_or_day(db: Session, analysis: str, day: date) -> dict[str, Any]:
    tracks = NIGHT_TRACKS if analysis == "night" else DAY_TRACKS
    items = []
    missing_required = []
    for track_id, label, metric_type, missing_type, required in tracks:
        if track_id == "body_battery":
            daily = db.query(BodyBattery).filter(BodyBattery.date == day).first()
            items.append(_item(
                track_id,
                label,
                "not_supported",
                available=1 if daily is not None else 0,
                expected=None,
                optional=False,
                denominator_rule="Body Battery intradag lagres ikke. Daglig aggregat telles ikke som tidsserie.",
                detail=(
                    "Body Battery gjennom dagen er ikke lagret. "
                    + ("Daglig opplading og tapping finnes." if daily is not None else "Daglig aggregat mangler også.")
                ),
            ))
            continue
        if track_id == "stress":
            row = db.query(Stress).filter(Stress.stress_date == day).first()
            confirmed = day in _missing_dates(db, "stress", day, day)
            if row is not None and row.detailed_stress_data:
                status = "available"
                detail = "Detaljert stress er lagret for dagen."
            elif confirmed:
                status = "reported_empty"
                detail = "Garmin returnerte ingen stressmålinger for denne dagen."
            elif row is not None:
                status = "partial"
                detail = "Daglig stress finnes, men detaljerte målinger mangler."
            else:
                status = "not_synced"
                detail = "Stress er ikke hentet lokalt for denne dagen."
            items.append(_item(track_id, label, status, available=1 if status == "available" else 0, expected=1, detail=detail, denominator_rule="Ett døgn.", optional=not required))
            if required and status in {"not_synced", "partial"}:
                missing_required.append(track_id)
            continue
        rows = _series_dates(db, metric_type, day, day)
        row = rows.get(day)
        confirmed = bool(missing_type and day in _missing_dates(db, missing_type, day, day))
        if row is None and analysis == "night" and metric_type in {"heart_rate_day", "respiration_day", "spo2_day"}:
            row = rows.get(day - timedelta(days=1)) or rows.get(day)
        valid = int(row.valid_sample_count or 0) if row is not None else 0
        invalid = int(row.invalid_sample_count or 0) if row is not None else 0
        if row is not None and valid > 0:
            status = "partial" if row.coverage_status == "partial" else "available"
            detail = f"{valid} gyldige målinger er lagret."
            if analysis == "night" and metric_type in {"heart_rate_day", "respiration_day", "spo2_day"} and (day - timedelta(days=1)) not in rows:
                status = "partial"
                detail = f"{valid} gyldige målinger er lagret. Forrige døgn mangler, så natten er bare delvis dekket."
        elif row is not None and invalid > 0 and valid == 0:
            status = "rejected_quality"
            detail = "Målinger finnes, men ingen oppfyller kvalitetskravet."
        elif row is not None:
            status = "reported_empty"
            detail = f"Kilden er undersøkt og har ingen {label.lower()} for denne datoen."
        elif confirmed:
            status = "reported_empty"
            detail = f"Garmin returnerte ingen {label.lower()} for denne datoen."
        else:
            status = "not_synced"
            detail = f"{label} er ikke hentet lokalt for denne datoen."
        items.append(_item(
            track_id,
            label,
            status,
            available=valid,
            expected=None,
            optional=not required,
            detail=detail,
            denominator_rule="Gyldige lagrede målinger for valgt natt eller døgn. Punktantall er ikke tidsdekning.",
        ))
        if required and status in {"not_synced", "partial"}:
            missing_required.append(track_id)
    return _finish(
        db,
        analysis,
        day,
        day,
        items,
        source_status=_rollup(items, required_only=True),
        calculation_status="available",
        evidence_status="available" if any(item["status"] in {"available", "partial"} for item in items if not item["optional"]) else "unknown",
        denominator_rule="Valgt natt følger oppvåkningsdato. Valgt døgn er lokal kalenderdato. Valgfrie spor blokkerer ikke visningen.",
        repair_metrics=_metrics_for_tracks(missing_required, analysis),
        meaning="Tilgjengelige spor vises selv om andre mangler.",
    )


def _metrics_for_tracks(track_ids: list[str], analysis: str) -> list[str]:
    mapping = {
        "sleep_stages": "health.sleep",
        "heart_rate": "health.heart_rate_day",
        "hrv": "health.hrv_night",
        "stress": "health.stress",
        "steps": "health.steps",
        "respiration": "health.respiration",
        "spo2": "health.spo2",
    }
    metrics = [mapping[item] for item in track_ids if item in mapping]
    if analysis == "night" and "health.sleep" not in metrics and not metrics:
        return []
    return metrics


def _sleep(db: Session, start: date, end: date) -> dict[str, Any]:
    aggregates = {
        row[0]
        for row in db.query(Sleep.sleep_date).filter(Sleep.sleep_date >= start, Sleep.sleep_date <= end).all()
    }
    details = {
        row[0]
        for row in db.query(GarminHealthTimeseries.calendar_date)
        .filter(
            GarminHealthTimeseries.metric_type == "sleep_timeline",
            GarminHealthTimeseries.calendar_date >= start,
            GarminHealthTimeseries.calendar_date <= end,
            GarminHealthTimeseries.valid_sample_count > 0,
        )
        .all()
    }
    confirmed = _missing_dates(db, "sleep", start, min(end, local_today()))
    expected_days = _expected_nights(start, end, aggregates | details | confirmed)
    available = len([day for day in expected_days if day in aggregates or day in details])
    detail_count = len([day for day in expected_days if day in details])
    confirmed_empty = len([day for day in expected_days if day in confirmed and day not in aggregates and day not in details])
    unknown = len(expected_days) - available - confirmed_empty
    aggregate_count = len([day for day in expected_days if day in aggregates])
    source = _coverage_status(aggregate_count, len(expected_days), confirmed_empty, max(unknown, 0))
    if aggregate_count == 0 and available:
        source = "partial"
    items = [
        _item(
            "sleep_aggregate",
            "Søvnaggregat",
            _coverage_status(len([day for day in expected_days if day in aggregates]), len(expected_days), confirmed_empty, max(unknown, 0)),
            available=len([day for day in expected_days if day in aggregates]),
            expected=len(expected_days),
            detail=f"Søvnaggregat finnes for {len([day for day in expected_days if day in aggregates])} av {len(expected_days)} netter.",
            denominator_rule="Netter datert etter oppvåkningsdato. Dagens natt telles med når oppvåkningen er registrert.",
        ),
        _item(
            "sleep_detail",
            "Søvnforløp",
            "available" if detail_count == len(expected_days) and expected_days else ("partial" if detail_count else ("reported_empty" if confirmed_empty and not detail_count and available == 0 else "not_synced" if available else "partial")),
            available=detail_count,
            expected=len(expected_days),
            detail=(
                f"Søvnforløp finnes for {detail_count} av {len(expected_days)} netter. "
                "Lagret søvnaggregat betyr ikke at søvnfasene finnes."
            ),
            denominator_rule="Samme nattedato som nattvisningen.",
        ),
    ]
    if confirmed_empty:
        items.append(_item(
            "sleep_confirmed_empty",
            "Bekreftet uten søvn",
            "reported_empty",
            available=0,
            expected=confirmed_empty,
            detail=f"Garmin returnerte ingen søvnmålinger for {confirmed_empty} netter.",
            denominator_rule="Bare datoer som er registrert som undersøkt uten data.",
            optional=True,
        ))
    if aggregate_count == len(expected_days) and expected_days:
        calculation = "available"
    elif detail_count and aggregate_count < detail_count:
        calculation = "calculation_missing"
    elif aggregate_count:
        calculation = "available"
    else:
        calculation = "unknown"
    if aggregate_count >= 7:
        evidence = "available"
    elif aggregate_count > 0:
        evidence = "insufficient_sample"
    elif available:
        evidence = "partial"
    else:
        evidence = source
    repair = ["health.sleep"] if source in {"not_synced", "partial"} or detail_count < available or aggregate_count < detail_count else []
    meaning = "Søvnvisningen kan bruke aggregatet. Nattforløpet krever søvnfaser."
    if detail_count and aggregate_count < detail_count:
        meaning = "Søvnforløpet er lagret, men søvnaggregatet mangler. Grafen bruker aggregatet."
    elif available and detail_count < available:
        meaning = "Søvndata er lagret som aggregat, men søvnforløpet mangler for noen netter."
    return _finish(db, "sleep", start, end, items, source, calculation, evidence, items[0]["denominator_rule"], repair, meaning)


def _hrv(db: Session, start: date, end: date) -> dict[str, Any]:
    aggregates = {
        row[0]
        for row in db.query(HRV.measurement_date).filter(HRV.measurement_date >= start, HRV.measurement_date <= end).all()
    }
    details = {
        row[0]
        for row in db.query(GarminHealthTimeseries.calendar_date)
        .filter(
            GarminHealthTimeseries.metric_type == "hrv_night",
            GarminHealthTimeseries.calendar_date >= start,
            GarminHealthTimeseries.calendar_date <= end,
            GarminHealthTimeseries.valid_sample_count > 0,
        )
        .all()
    }
    confirmed = _missing_dates(db, "hrv", start, min(end, local_today()))
    expected_days = _expected_nights(start, end, aggregates | details | confirmed)
    available_days = [day for day in expected_days if day in aggregates or day in details]
    detail_count = len([day for day in expected_days if day in details])
    confirmed_empty = len([day for day in expected_days if day in confirmed and day not in aggregates and day not in details])
    unknown = len(expected_days) - len(available_days) - confirmed_empty
    source = _coverage_status(len([day for day in expected_days if day in aggregates]), len(expected_days), confirmed_empty, max(unknown, 0))
    if not any(day in aggregates for day in expected_days) and available_days:
        source = "partial"
    items = [
        _item(
            "hrv_aggregate",
            "Daglig HRV",
            _coverage_status(len([day for day in expected_days if day in aggregates]), len(expected_days), confirmed_empty, max(unknown, 0)),
            available=len([day for day in expected_days if day in aggregates]),
            expected=len(expected_days),
            detail=f"Daglig HRV finnes for {len([day for day in expected_days if day in aggregates])} av {len(expected_days)} netter.",
            denominator_rule="Netter i valgt periode, datert etter oppvåkning. Første kjente måling avgrenser ikke nevneren automatisk.",
        ),
        _item(
            "hrv_detail",
            "Nattlige HRV-målinger",
            "available" if expected_days and detail_count == len(expected_days) else ("partial" if detail_count or available_days else "not_synced"),
            available=detail_count,
            expected=len(expected_days),
            detail=f"Detaljerte nattmålinger finnes for {detail_count} av {len(expected_days)} netter. Dette er ikke rå RR-intervaller.",
            denominator_rule="Samme nattedato som nattvisningen.",
        ),
    ]
    if confirmed_empty:
        items.append(_item(
            "hrv_confirmed_empty",
            "Bekreftet uten HRV",
            "reported_empty",
            available=0,
            expected=confirmed_empty,
            detail=f"Garmin returnerte ingen HRV-målinger for {confirmed_empty} netter.",
            denominator_rule="Bare datoer registrert som undersøkt uten data.",
            optional=True,
        ))
    aggregate_count = len([day for day in expected_days if day in aggregates])
    if aggregate_count == len(expected_days) and expected_days:
        calculation = "available"
    elif detail_count and aggregate_count < detail_count:
        calculation = "calculation_missing"
    elif aggregate_count:
        calculation = "available"
    else:
        calculation = "unknown"
    if aggregate_count >= 7:
        evidence = "available"
    elif aggregate_count > 0:
        evidence = "insufficient_sample"
    elif available_days:
        evidence = "partial"
    else:
        evidence = source
    repair = ["health.hrv_night"] if source in {"not_synced", "partial"} or detail_count < len(available_days) or aggregate_count < len(available_days) else []
    meaning = "HRV-grafen bruker daglige verdier. Nattvisningen bruker de detaljerte målingene."
    if detail_count and aggregate_count < detail_count:
        meaning = "Nattlige HRV-målinger er lagret, men daglig HRV mangler. Grafen bruker de daglige verdiene."
    return _finish(db, "hrv", start, end, items, source, calculation, evidence, items[0]["denominator_rule"], repair, meaning)


def _running_activities(db: Session, start: date, end: date) -> list[Activity]:
    types = {row.id: row.type_key or "" for row in db.query(ActivityType.id, ActivityType.type_key).all()}
    rows = (
        db.query(Activity)
        .options(load_only(
            Activity.activity_id,
            Activity.start_time,
            Activity.local_start_date,
            Activity.duration,
            Activity.average_heart_rate,
            Activity.average_speed,
            Activity.has_detailed_data,
            Activity.training_stress_score,
            Activity.garmin_training_load,
            Activity.activity_type_id,
        ))
        .filter(
            Activity.start_time >= datetime.combine(start, datetime.min.time()) - timedelta(days=1),
            Activity.start_time <= datetime.combine(end, datetime.max.time()) + timedelta(days=1),
        )
        .all()
    )
    selected = []
    for row in rows:
        day = activity_local_date(row)
        if day < start or day > end:
            continue
        if types.get(row.activity_type_id, "") in RUNNING:
            selected.append(row)
    return selected


def _form(db: Session, start: date, end: date) -> dict[str, Any]:
    runs = _running_activities(db, start, end)
    stored_activities = db.query(func.count(Activity.activity_id)).scalar() or 0
    with_hr = [row for row in runs if row.average_heart_rate is not None]
    missing_hr = [row for row in runs if row.average_heart_rate is None]
    missing_fit = [row for row in runs if not row.has_detailed_data]
    segment_ids = {
        row[0]
        for row in db.query(SteadyRunningSegmentRecord.activity_id)
        .filter(SteadyRunningSegmentRecord.activity_id.in_([row.activity_id for row in runs] or ["__none__"]))
        .distinct()
        .all()
    }
    comparable = [
        row for row in runs
        if row.average_heart_rate is not None and row.average_speed is not None and row.activity_id in segment_ids
    ]
    items = [
        _item(
            "runs",
            "Løpeøkter",
            "available" if runs else ("not_synced" if stored_activities == 0 else "available"),
            available=len(runs),
            expected=len(runs),
            detail=(
                f"{len(runs)} løpeøkter er vurdert i perioden."
                if runs
                else (
                    "Ingen aktiviteter er lagret lokalt. Om Garmin har økter er ikke undersøkt i denne lesingen."
                    if stored_activities == 0
                    else "Ingen løpeøkter er lagret i den valgte sammenligningsperioden."
                )
            ),
            denominator_rule="Nevneren er relevante løpeøkter, ikke kalenderdager.",
        ),
        _item(
            "heart_rate",
            "Puls på øktene",
            "available" if runs and not missing_hr else ("partial" if with_hr else ("not_synced" if runs else "unknown")),
            available=len(with_hr),
            expected=len(runs),
            detail=f"Pulsdata mangler for {len(missing_hr)} av {len(runs)} løpeøkter." if runs else "Ingen løpeøkter i perioden.",
            denominator_rule="Løpeøkter i perioden.",
        ),
        _item(
            "comparable",
            "Sammenlignbare økter",
            "insufficient_sample" if len(comparable) < FORM_MINIMUM else "available",
            available=len(comparable),
            expected=len(runs),
            detail=(
                f"{len(comparable)} økter har puls, fart og stabile segmenter. "
                f"Formsammenligningen krever {FORM_MINIMUM}. "
                f"{len(missing_fit)} økter mangler detaljert serie."
            ),
            denominator_rule="Økter som er vurdert, og separat antall som oppfyller kravet til sammenlignbar fart og puls.",
        ),
    ]
    if not runs and stored_activities == 0:
        source = "not_synced"
    elif missing_hr or missing_fit:
        source = "partial" if with_hr or any(row.has_detailed_data for row in runs) else "not_synced"
    else:
        source = "available"
    calculation = "available" if segment_ids or not runs else "calculation_missing"
    if runs and len(segment_ids) < len([row for row in runs if row.has_detailed_data]):
        calculation = "calculation_missing"
    evidence = "insufficient_sample" if len(comparable) < FORM_MINIMUM else "available"
    # Eksisterende reparasjon henter ikke pulsserier eller FIT. Ikke tilby den handlingen for de hullene.
    repair: list[str] = []
    meaning = "Manglende puls eller FIT-serie er ikke det samme som økter som ikke er sammenlignbare."
    if not runs and stored_activities == 0:
        meaning = "Formsammenligningen trenger lagrede løpeøkter. Tom lokal database betyr ikke at klokken mangler støtte."
    elif missing_hr or missing_fit:
        meaning = "Puls eller detaljert serie mangler. Den eksisterende reparasjonen henter ikke disse aktivitetsseriene."
    elif evidence == "insufficient_sample":
        meaning = "Datadekningen kan være god, men for få økter oppfyller kravene til sammenlignbar fart og puls."
    basis = _finish(db, "form", start, end, items, source, calculation, evidence, items[0]["denominator_rule"], repair, meaning)
    if (not runs or missing_hr or missing_fit or evidence == "insufficient_sample") and basis.get("action") is None:
        basis["action"] = {"kind": "explain", "label": "Se hvorfor data ikke kan brukes", "repair": None}
    elif calculation == "calculation_missing" and not missing_fit:
        basis["action"] = {
            "kind": "recalculate",
            "label": "Beregn på nytt",
            "repair": _repair_payload(start, end, [], local_only=True),
        }
    return basis


def _load(db: Session, start: date, end: date) -> dict[str, Any]:
    types = {row.id: row.type_key or "" for row in db.query(ActivityType.id, ActivityType.type_key).all()}
    rows = (
        db.query(Activity)
        .options(load_only(
            Activity.activity_id,
            Activity.start_time,
            Activity.local_start_date,
            Activity.duration,
            Activity.average_heart_rate,
            Activity.training_stress_score,
            Activity.garmin_training_load,
            Activity.activity_type_id,
        ))
        .filter(
            Activity.start_time >= datetime.combine(start, datetime.min.time()) - timedelta(days=1),
            Activity.start_time <= datetime.combine(end, datetime.max.time()) + timedelta(days=1),
        )
        .all()
    )
    activities = []
    for row in rows:
        day = activity_local_date(row)
        if start <= day <= end:
            activities.append(row)
    tss_present = [row for row in activities if row.training_stress_score is not None]
    tss_missing = [row for row in activities if row.training_stress_score is None and row.duration]
    source_missing = [row for row in activities if row.duration is None]
    garmin_load = [row for row in activities if row.garmin_training_load is not None]
    load_days = db.query(func.count(DailyTrainingLoad.day)).filter(DailyTrainingLoad.day >= start, DailyTrainingLoad.day <= end).scalar() or 0
    stored_activities = db.query(func.count(Activity.activity_id)).scalar() or 0
    if not activities and stored_activities == 0:
        empty_detail = "Ingen aktiviteter er lagret lokalt for perioden. Om Garmin har økter er ikke undersøkt i denne lesingen."
        empty_status = "not_synced"
    elif not activities:
        empty_detail = "Ingen aktiviteter er lagret i den valgte perioden."
        empty_status = "available"
    else:
        empty_detail = f"TSS finnes for {len(tss_present)} av {len(activities)} økter. Gyldig 0 telles som beregnet."
        empty_status = "available" if not tss_missing and not source_missing else ("calculation_missing" if tss_missing else "not_synced")
    items = [
        _item(
            "tss",
            "Appberegnet TSS",
            empty_status,
            available=len(tss_present),
            expected=len(activities),
            detail=empty_detail,
            denominator_rule="Aktiviteter i perioden, ikke kalenderdager.",
        ),
        _item(
            "garmin_training_load",
            "Garmin Training Load",
            "available" if activities and len(garmin_load) == len(activities) else ("partial" if garmin_load else ("not_synced" if activities else "unknown")),
            available=len(garmin_load),
            expected=len(activities),
            detail=f"Garmin Training Load finnes for {len(garmin_load)} av {len(activities)} økter. Skalaen er ikke den samme som TSS.",
            denominator_rule="Aktiviteter i perioden.",
            optional=True,
        ),
        _item(
            "daily_load",
            "Daglig belastning",
            "available" if load_days else ("calculation_missing" if activities else "unknown"),
            available=int(load_days),
            expected=None,
            detail="Daglig CTL og ATL er beregnet." if load_days else "Daglig belastning er ikke beregnet for perioden.",
            denominator_rule="Lagrede belastningsdager. Dette er ikke det samme som antall økter.",
        ),
    ]
    if source_missing:
        source = "not_synced"
    elif activities or stored_activities:
        source = "available"
    else:
        source = "not_synced"
    if tss_missing or (activities and not load_days):
        calculation = "calculation_missing"
    elif activities or stored_activities:
        calculation = "available"
    else:
        calculation = "unknown"
    repair_metrics = []
    local_only = False
    recalculate = False
    if tss_missing or (activities and not load_days):
        recalculate = True
        local_only = not source_missing
    if source_missing:
        repair_metrics = ["activity.aerobic_te"]
    meaning = "Manglende kildedata og manglende belastningsberegning vises hver for seg."
    if not activities:
        meaning = "Belastningsanalysen bruker lagrede aktiviteter. Garmin Training Load og appberegnet TSS holdes adskilt."
    basis = _finish(db, "load", start, end, items, source, calculation, "available" if tss_present else calculation, items[0]["denominator_rule"], repair_metrics, meaning)
    if not activities and basis.get("action") is None:
        basis["action"] = {"kind": "explain", "label": "Se hvorfor data ikke kan brukes", "repair": None}
    if basis["action"] and recalculate:
        basis["action"]["repair"]["recalculate"] = True
        basis["action"]["repair"]["local_only"] = local_only and not repair_metrics
        basis["action"]["repair"]["allow_garmin"] = bool(repair_metrics)
        if calculation == "calculation_missing" and source != "not_synced":
            basis["action"]["kind"] = "recalculate"
            basis["action"]["label"] = "Beregn på nytt"
    return basis


def _today_or_plan(db: Session, analysis: str, end: date) -> dict[str, Any]:
    start = end - timedelta(days=6)
    sleep = _sleep(db, start, end)
    hrv = _hrv(db, start, end)
    load = _load(db, start, end)
    blockers = []
    for part, label in ((sleep, "søvn"), (hrv, "HRV"), (load, "belastning")):
        if part["source_status"] in {"not_synced", "partial", "failed"} or part["calculation_status"] in {"calculation_missing", "outdated"}:
            blockers.append(label)
    items = [{
        "id": "summary",
        "label": "Påvirkning",
        "status": "partial" if blockers else "available",
        "available": None,
        "expected": None,
        "optional": False,
        "detail": (
            "Anbefaling eller plan kan være påvirket av manglende " + ", ".join(blockers) + "."
            if blockers else
            "Ingen mangel i søvn, HRV eller belastning de siste sju dagene som blokkerer visningen."
        ),
        "denominator_rule": "Siste sju dager. Forsiden gjentar ikke alle detaljspor.",
    }]
    source = "partial" if blockers else "available"
    repair = []
    for part in (sleep, hrv, load):
        action = part.get("action") or {}
        repair.extend((action.get("repair") or {}).get("metric_ids") or [])
    calculation = "available"
    for part in (sleep, hrv, load):
        if part["calculation_status"] == "calculation_missing":
            calculation = "calculation_missing"
            break
        if part["calculation_status"] not in {"available", "unknown"}:
            calculation = part["calculation_status"]
    meaning = "Bare mangler som kan påvirke anbefaling eller plan vises her."
    if "belastning" in blockers and not ((load.get("action") or {}).get("repair")):
        meaning = "Søvn og HRV kan etterfylles her. Belastning krever lagrede aktiviteter, og den mangelen hentes ikke av helsereparasjonen."
    evidence = "partial" if blockers else "available"
    basis = _finish(db, analysis, start, end, items, source, calculation, evidence, items[0]["denominator_rule"], list(dict.fromkeys(repair)), meaning)
    if blockers and not repair and basis.get("action") is None:
        basis["action"] = {"kind": "explain", "label": "Se hvorfor data ikke kan brukes", "repair": None}
    basis["links"] = [
        {"label": "Søvn", "href": "/analyse/restitusjon?visning=sovn"},
        {"label": "HRV", "href": "/analyse/restitusjon?visning=hrv"},
        {"label": "Belastning", "href": "/analyse/belastning?visning=training-stress"},
    ]
    return basis


def _rollup(items: list[dict[str, Any]], *, required_only: bool) -> str:
    relevant = [item for item in items if not item["optional"]] if required_only else items
    statuses = [item["status"] for item in relevant if item["status"] != "not_supported"]
    if not statuses:
        return "unknown"
    if all(status == "available" for status in statuses):
        return "available"
    if any(status == "failed" for status in statuses):
        return "failed"
    if any(status in {"available", "partial"} for status in statuses):
        return "partial"
    if all(status == "reported_empty" for status in statuses):
        return "reported_empty"
    if any(status == "not_synced" for status in statuses):
        return "not_synced"
    return statuses[0]


def _headline(source: str, calculation: str, evidence: str, items: list[dict[str, Any]]) -> str:
    for item in items:
        if item["status"] in {"not_synced", "partial", "calculation_missing", "outdated", "insufficient_sample", "reported_empty", "rejected_quality", "failed", "unknown"}:
            if item.get("available") is not None and item.get("expected"):
                missing = item["expected"] - item["available"]
                if item["status"] == "insufficient_sample":
                    return item["detail"]
                if missing > 0 and item["id"] in {"heart_rate", "sleep_aggregate", "hrv_aggregate", "tss"}:
                    return item["detail"]
            if item["status"] != "available":
                return item["detail"]
    if evidence == "insufficient_sample":
        return "Datagrunnlaget er lagret, men det statistiske grunnlaget er for tynt for en konklusjon."
    if calculation == "calculation_missing":
        return "Data er lagret, men beregningen mangler."
    if source == "available" and calculation == "available":
        return "Datagrunnlaget for denne analysen er tilgjengelig."
    return "Datagrunnlaget er bare delvis kjent."


def _action(source: str, calculation: str, evidence: str, repair_metrics: list[str], start: date, end: date, failure: Optional[str]) -> Optional[dict[str, Any]]:
    if evidence == "insufficient_sample" and source in {"available", "partial"} and calculation in {"available", "partial"} and not repair_metrics:
        return {
            "kind": "explain",
            "label": "Se hvorfor data ikke kan brukes",
            "repair": None,
        }
    if source == "failed" or (failure in {"AUTH_REQUIRED", "RATE_LIMITED", "FAILED"} and source in {"not_synced", "partial", "unknown", "failed"}):
        return {
            "kind": "retry",
            "label": "Prøv feilede elementer på nytt",
            "repair": _repair_payload(start, end, repair_metrics, local_only=False),
        }
    if source in {"not_synced", "partial"} and repair_metrics:
        return {
            "kind": "fetch",
            "label": "Hent manglende data",
            "repair": _repair_payload(start, end, repair_metrics, local_only=False),
        }
    if calculation in {"calculation_missing", "outdated"} and source != "not_synced":
        return {
            "kind": "recalculate",
            "label": "Beregn på nytt",
            "repair": _repair_payload(start, end, repair_metrics, local_only=True),
        }
    if source == "reported_empty":
        return {"kind": "explain", "label": "Se hvorfor data ikke kan brukes", "repair": None}
    return None


def _repair_payload(start: date, end: date, metric_ids: list[str], *, local_only: bool) -> dict[str, Any]:
    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "metric_ids": metric_ids,
        "missing_only": True,
        "local_only": local_only,
        "allow_garmin": not local_only,
        "recalculate": True,
        "max_garmin_calls": 40,
    }


def _finish(
    db: Session,
    analysis: str,
    start: date,
    end: date,
    items: list[dict[str, Any]],
    source_status: str,
    calculation_status: str,
    evidence_status: str,
    denominator_rule: str,
    repair_metrics: list[str],
    meaning: str,
) -> dict[str, Any]:
    failure = _attempt_failure(db, FAILURE_METRICS.get(analysis, ()), start, end)
    if failure and source_status in {"not_synced", "unknown", "partial"}:
        source_status = "failed"
    job_id = _job_in_progress(db)
    if job_id:
        calculation_status = "in_progress" if calculation_status != "available" else calculation_status
    checked = datetime.now().astimezone().replace(microsecond=0).isoformat()
    action = None if job_id else _action(source_status, calculation_status, evidence_status, repair_metrics, start, end, failure)
    return {
        "analysis": analysis,
        "read_only": True,
        "garmin_calls": 0,
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "denominator_rule": denominator_rule,
        "source_status": source_status,
        "calculation_status": calculation_status,
        "evidence_status": evidence_status,
        "headline": _headline(source_status, calculation_status, evidence_status, items),
        "meaning": meaning,
        "checked_at": checked,
        "active_job_id": job_id,
        "items": items,
        "action": action,
        "details_href": f"/data/kvalitet?start_date={start.isoformat()}&end_date={end.isoformat()}",
        "limitations": [
            "Tom serie betyr ikke at klokken mangler støtte.",
            "Fullført synk betyr ikke at datagrunnlaget er komplett.",
        ],
    }


def build_analysis_basis(
    db: Session,
    analysis: str,
    *,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    day: Optional[str] = None,
) -> dict[str, Any]:
    if analysis not in {"night", "day", "sleep", "hrv", "form", "load", "today", "plan"}:
        raise AnalysisBasisError("Ukjent analyse.")
    start, end = _period(start_date, end_date, day if analysis in {"night", "day"} else None)
    if analysis in {"night", "day"}:
        if not day and not end_date:
            raise AnalysisBasisError("Natt og døgn krever dato.")
        return _night_or_day(db, analysis, end)
    if analysis == "sleep":
        return _sleep(db, start, end)
    if analysis == "hrv":
        return _hrv(db, start, end)
    if analysis == "form":
        return _form(db, start, end)
    if analysis == "load":
        return _load(db, start, end)
    return _today_or_plan(db, analysis, end)
