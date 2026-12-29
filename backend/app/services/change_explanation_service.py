"""Deterministiske forklaringer av resultatendringer.

Årsak knyttes bare til registrerte data- eller konfigurasjonshendelser.
Nærhet i tid alene er ikke en årsak, og endret dataversjon betyr ikke ny trening.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database.models.change_explanation import DataChangeCause, ResultChangeEvent

# Visningsverdige numeriske endringer. Mindre avvik lagres ikke som varsel,
# og identisk omberegning lager ingen hendelse.
DISPLAY_THRESHOLDS = {
    "relative": 0.02,
    "absolute_default": 0.05,
    "pace_seconds": 2.0,
    "heart_rate": 1.0,
    "record_seconds": 0.05,
}

CAUSE_LABELS = {
    "new_training": "Ny trening",
    "new_health": "Nye helsemålinger",
    "historical_backfill": "Etterfylte historiske data",
    "data_correction": "Korrigerte data",
    "classification": "Endret klassifisering eller manuell vurdering",
    "algorithm_change": "Ny beregningsmetode eller modellversjon",
    "settings_change": "Endrede mål, pulssoner eller innstillinger",
    "period_change": "Endret analyseperiode",
    "combination": "Flere årsaker",
    "unknown": "Ukjent årsak",
}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _as_date(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value)[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def values_compatible(
    *,
    previous_period: Optional[str],
    new_period: Optional[str],
    previous_unit: Optional[str],
    new_unit: Optional[str],
    previous_algorithm: Optional[str],
    new_algorithm: Optional[str],
    previous_definition: Optional[str] = None,
    new_definition: Optional[str] = None,
) -> bool:
    if previous_period and new_period and previous_period != new_period:
        return False
    if previous_unit and new_unit and previous_unit != new_unit:
        return False
    if previous_algorithm and new_algorithm and previous_algorithm != new_algorithm:
        return False
    if previous_definition and new_definition and previous_definition != new_definition:
        return False
    return True


def display_changed(previous: Optional[float], current: Optional[float], *, unit: Optional[str] = None) -> bool:
    if previous is None and current is None:
        return False
    if previous is None or current is None:
        return True
    delta = abs(float(current) - float(previous))
    if unit in {"s", "seconds", "sekund"} and delta < DISPLAY_THRESHOLDS["record_seconds"]:
        return False
    if unit in {"bpm"} and delta < DISPLAY_THRESHOLDS["heart_rate"]:
        return False
    if unit in {"s/km", "sec/km"} and delta < DISPLAY_THRESHOLDS["pace_seconds"]:
        return False
    baseline = max(abs(float(previous)), 1e-9)
    if delta < DISPLAY_THRESHOLDS["absolute_default"] and (delta / baseline) < DISPLAY_THRESHOLDS["relative"]:
        return False
    return True


def record_cause(
    db: Session,
    *,
    category: str,
    idempotency_key: str,
    source_kind: str,
    source_ref: Optional[str] = None,
    occurred_at: Optional[datetime] = None,
    affected_start: Optional[date] = None,
    affected_end: Optional[date] = None,
    subject_type: Optional[str] = None,
    subject_count: Optional[int] = None,
    detail: Optional[Dict[str, Any]] = None,
    commit: bool = False,
) -> Optional[DataChangeCause]:
    existing = db.query(DataChangeCause).filter_by(idempotency_key=idempotency_key).first()
    if existing is not None:
        return existing
    row = DataChangeCause(
        cause_id=uuid4().hex[:16],
        idempotency_key=idempotency_key[:180],
        category=category,
        occurred_at=occurred_at or _now(),
        recorded_at=_now(),
        source_kind=source_kind,
        source_ref=source_ref,
        affected_start=affected_start,
        affected_end=affected_end,
        subject_type=subject_type,
        subject_count=subject_count,
        detail=detail or {},
    )
    db.add(row)
    try:
        if commit:
            db.commit()
        else:
            db.flush()
    except IntegrityError:
        db.rollback()
        return db.query(DataChangeCause).filter_by(idempotency_key=idempotency_key).first()
    return row


def _overlaps(cause: DataChangeCause, start: Optional[date], end: Optional[date]) -> bool:
    if start is None or end is None or cause.affected_start is None or cause.affected_end is None:
        return True
    return not (cause.affected_end < start or cause.affected_start > end)


def _naive(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def causes_for_window(
    db: Session,
    *,
    since: Optional[datetime],
    until: Optional[datetime],
    start: Optional[date],
    end: Optional[date],
) -> List[DataChangeCause]:
    since_n = _naive(since)
    until_n = _naive(until)
    rows = db.query(DataChangeCause).order_by(DataChangeCause.recorded_at.asc()).all()
    matched = []
    for row in rows:
        recorded = _naive(row.recorded_at)
        if since_n is not None and recorded is not None and recorded < since_n:
            continue
        if until_n is not None and recorded is not None and recorded > until_n:
            continue
        if _overlaps(row, start, end):
            matched.append(row)
    return matched


def _explanation(categories: Sequence[str], details: Sequence[Dict[str, Any]], *, comparable: bool, record: bool = False) -> str:
    if not comparable and "algorithm_change" in categories:
        return "Verdien er beregnet med en ny metode og kan ikke sammenlignes direkte med forrige versjon."
    if record and "historical_backfill" in categories:
        return "Rekorden ble oppnådd tidligere og oppdaget ved historisk etterfylling."
    if len(categories) > 1:
        labels = [CAUSE_LABELS.get(item, item) for item in categories]
        return "Endringen har flere dokumenterte årsaker: " + ", ".join(labels) + "."
    if not categories or categories == ["unknown"]:
        return "Årsaken til endringen er ikke dokumentert."
    category = categories[0]
    detail = details[0] if details else {}
    count = detail.get("subject_count")
    if category == "historical_backfill" and detail.get("subject_type") == "activity_hr" and count:
        noun = "økt" if count == 1 else "økter"
        return f"Resultatet er oppdatert etter at pulsdata ble hentet for {count} eldre {noun}."
    if category == "new_training":
        return "Resultatet er oppdatert etter ny trening."
    if category == "new_health":
        return "Resultatet er oppdatert etter nye helsemålinger."
    if category == "historical_backfill":
        return "Resultatet er oppdatert etter historisk etterfylling. Dette er ikke en ny prestasjon i dag."
    if category == "data_correction":
        return "Resultatet er oppdatert etter korrigerte data. Dette er ikke fysisk fremgang."
    if category == "classification":
        return "Resultatet er oppdatert etter endret klassifisering eller manuell vurdering."
    if category == "settings_change":
        return "Resultatet er oppdatert etter endring av mål, pulssoner eller innstillinger."
    if category == "algorithm_change":
        return "Verdien er beregnet med en ny metode og kan ikke sammenlignes direkte med forrige versjon."
    if category == "period_change":
        return "Analyseperioden er endret. Dette er ikke en endring i fysisk form."
    return CAUSE_LABELS.get(category, "Årsaken til endringen er ikke dokumentert.")


def publish_change(
    db: Session,
    *,
    result_type: str,
    result_id: str,
    idempotency_key: str,
    previous_version: Optional[str],
    new_version: Optional[str],
    previous_value: Optional[float] = None,
    new_value: Optional[float] = None,
    previous_text: Optional[str] = None,
    new_text: Optional[str] = None,
    unit: Optional[str] = None,
    period: Optional[str] = None,
    previous_period: Optional[str] = None,
    analysis_start: Optional[date] = None,
    analysis_end: Optional[date] = None,
    as_of: Optional[date] = None,
    calculated_at: Optional[datetime] = None,
    previous_calculated_at: Optional[datetime] = None,
    previous_algorithm: Optional[str] = None,
    new_algorithm: Optional[str] = None,
    previous_model: Optional[str] = None,
    new_model: Optional[str] = None,
    previous_unit: Optional[str] = None,
    generation: Optional[int] = None,
    latest_generation: Optional[int] = None,
    achieved_at: Optional[date] = None,
    detected_at: Optional[datetime] = None,
    historical_record: bool = False,
    force_category: Optional[str] = None,
    commit: bool = False,
) -> Optional[Dict[str, Any]]:
    """Publiser en endring bare når sammenligningen er reell og beregningen ikke er foreldet."""
    if latest_generation is not None and generation is not None and generation < latest_generation:
        return None
    if previous_version and new_version and previous_version == new_version and previous_text == new_text:
        if previous_value is None or new_value is None or not display_changed(previous_value, new_value, unit=unit):
            return None
    if previous_value is not None and new_value is not None and previous_text == new_text:
        if not display_changed(previous_value, new_value, unit=unit) and previous_algorithm == new_algorithm:
            return None
    if (
        previous_version
        and new_version
        and previous_version == new_version
        and previous_text is not None
        and new_text is not None
        and previous_text == new_text
        and previous_value == new_value
        and previous_algorithm == new_algorithm
        and previous_model == new_model
    ):
        return None

    existing = db.query(ResultChangeEvent).filter_by(idempotency_key=idempotency_key).first()
    if existing is not None:
        return serialize_event(existing)

    comparable = values_compatible(
        previous_period=previous_period or period,
        new_period=period,
        previous_unit=previous_unit or unit,
        new_unit=unit,
        previous_algorithm=previous_algorithm,
        new_algorithm=new_algorithm,
    )
    matched = causes_for_window(
        db,
        since=previous_calculated_at,
        until=calculated_at or _now(),
        start=analysis_start,
        end=analysis_end,
    )
    categories: List[str] = []
    details: List[Dict[str, Any]] = []
    cause_refs: List[Dict[str, Any]] = []
    if force_category:
        categories.append(force_category)
    if previous_algorithm and new_algorithm and previous_algorithm != new_algorithm:
        categories.append("algorithm_change")
    if previous_model and new_model and previous_model != new_model and "algorithm_change" not in categories:
        categories.append("algorithm_change")
    for cause in matched:
        if cause.category not in categories:
            categories.append(cause.category)
        details.append({
            "category": cause.category,
            "subject_type": cause.subject_type,
            "subject_count": cause.subject_count,
            "source_kind": cause.source_kind,
            "source_ref": cause.source_ref,
        })
        cause_refs.append({
            "cause_id": cause.cause_id,
            "category": cause.category,
            "source_kind": cause.source_kind,
            "source_ref": cause.source_ref,
            "affected_start": cause.affected_start.isoformat() if cause.affected_start else None,
            "affected_end": cause.affected_end.isoformat() if cause.affected_end else None,
        })
    if historical_record and "historical_backfill" not in categories:
        categories.append("historical_backfill")
    if not categories:
        categories = ["unknown"]
        status = "unknown"
    elif categories == ["unknown"] or (len(categories) == 1 and not cause_refs and categories[0] != "algorithm_change"):
        status = "unknown" if categories == ["unknown"] else "partial"
    elif cause_refs and all(item in {cause.category for cause in matched} or item == "algorithm_change" for item in categories):
        status = "confirmed" if "unknown" not in categories else "partial"
    else:
        status = "partial"
    if "algorithm_change" in categories:
        comparable = False
    primary = categories[0] if len(categories) == 1 else "combination"
    notify = bool(comparable or "algorithm_change" in categories or historical_record)
    if historical_record:
        # Historisk rekord skal forklares, men ikke varsles som rekord oppnådd i dag.
        notify = False
    explanation = _explanation(categories if primary != "combination" else categories, details, comparable=comparable, record=result_type == "record")
    row = ResultChangeEvent(
        event_id=uuid4().hex[:16],
        idempotency_key=idempotency_key[:220],
        result_type=result_type,
        result_id=result_id,
        period=period,
        analysis_start=analysis_start,
        analysis_end=analysis_end,
        as_of=as_of,
        previous_version=previous_version,
        new_version=new_version,
        previous_value=previous_value,
        new_value=new_value,
        previous_text=previous_text,
        new_text=new_text,
        unit=unit,
        calculated_at=calculated_at or _now(),
        previous_algorithm=previous_algorithm,
        new_algorithm=new_algorithm,
        previous_model=previous_model,
        new_model=new_model,
        cause_category=primary,
        cause_status=status,
        causes=cause_refs,
        explanation=explanation,
        comparable=comparable,
        notify=notify,
        generation=generation,
        achieved_at=achieved_at,
        detected_at=detected_at,
        created_at=_now(),
    )
    db.add(row)
    try:
        if commit:
            db.commit()
        else:
            db.flush()
    except IntegrityError:
        db.rollback()
        stored = db.query(ResultChangeEvent).filter_by(idempotency_key=idempotency_key).first()
        return serialize_event(stored) if stored else None
    return serialize_event(row)


def serialize_event(row: ResultChangeEvent) -> Dict[str, Any]:
    return {
        "event_id": row.event_id,
        "result_type": row.result_type,
        "result_id": row.result_id,
        "period": row.period,
        "analysis_start": row.analysis_start.isoformat() if row.analysis_start else None,
        "analysis_end": row.analysis_end.isoformat() if row.analysis_end else None,
        "as_of": row.as_of.isoformat() if row.as_of else None,
        "previous_version": row.previous_version,
        "new_version": row.new_version,
        "previous_value": row.previous_value,
        "new_value": row.new_value,
        "previous_text": row.previous_text,
        "new_text": row.new_text,
        "unit": row.unit,
        "calculated_at": row.calculated_at.isoformat() if row.calculated_at else None,
        "previous_algorithm": row.previous_algorithm,
        "new_algorithm": row.new_algorithm,
        "previous_model": row.previous_model,
        "new_model": row.new_model,
        "cause_category": row.cause_category,
        "cause_status": row.cause_status,
        "causes": row.causes or [],
        "explanation": row.explanation,
        "comparable": row.comparable,
        "notify": row.notify,
        "achieved_at": row.achieved_at.isoformat() if row.achieved_at else None,
        "detected_at": row.detected_at.isoformat() if row.detected_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def explain_stored_history(db: Session) -> int:
    """Lag forklaringer fra allerede lagrede snapshots. Rekalkulerer ikke analysen."""
    from ..database.models.analysis_result_snapshot import AnalysisResultSnapshot
    from ..database.models.coaching_v5 import RecommendationRecord
    from ..database.models.records import RecordHistory

    published = 0

    def _publish_new(**kwargs) -> None:
        nonlocal published
        key = kwargs["idempotency_key"]
        existed = db.query(ResultChangeEvent).filter_by(idempotency_key=key).first() is not None
        event = publish_change(db, **kwargs)
        if event and not existed:
            published += 1

    snapshots = (
        db.query(AnalysisResultSnapshot)
        .filter(AnalysisResultSnapshot.kind == "development")
        .order_by(AnalysisResultSnapshot.cache_key.asc(), AnalysisResultSnapshot.calculated_at.asc())
        .all()
    )
    previous_by_key: Dict[str, Any] = {}
    for row in snapshots:
        previous = previous_by_key.get(row.cache_key)
        previous_by_key[row.cache_key] = row
        if previous is None or not isinstance(previous.payload, dict) or not isinstance(row.payload, dict):
            continue
        before = development_headline(previous.payload)
        after = development_headline(row.payload)
        _publish_new(
            result_type="form_development",
            result_id=row.cache_key,
            idempotency_key=f"development:{row.cache_key}:{previous.snapshot_id}:{row.snapshot_id}",
            previous_version=previous.data_version,
            new_version=row.data_version,
            previous_value=before.get("value"),
            new_value=after.get("value"),
            previous_text=before.get("label"),
            new_text=after.get("label"),
            unit=after.get("unit") or before.get("unit"),
            period=row.period,
            previous_period=previous.period,
            analysis_start=row.start_date,
            analysis_end=row.end_date,
            as_of=row.end_date,
            calculated_at=row.calculated_at,
            previous_calculated_at=previous.calculated_at,
            previous_algorithm=previous.algorithm_version,
            new_algorithm=row.algorithm_version,
            previous_model=previous.model_version,
            new_model=row.model_version,
            generation=row.generation,
            latest_generation=row.generation,
        )

    recommendations = (
        db.query(RecommendationRecord)
        .filter(RecommendationRecord.is_shadow.is_(False))
        .order_by(RecommendationRecord.as_of_date.asc(), RecommendationRecord.id.asc())
        .all()
    )
    previous_rec = None
    for row in recommendations:
        if previous_rec is not None and previous_rec.as_of_date == row.as_of_date and (
            previous_rec.recommended_workout_type != row.recommended_workout_type
            or previous_rec.decision_status != row.decision_status
            or previous_rec.config_hash != row.config_hash
            or previous_rec.model_version != row.model_version
        ):
            _publish_new(
                result_type="recommendation",
                result_id=row.as_of_date.isoformat() if row.as_of_date else str(row.id),
                idempotency_key=f"recommendation:{previous_rec.id}:{row.id}",
                previous_version=str(previous_rec.id),
                new_version=str(row.id),
                previous_text=previous_rec.recommended_workout_type,
                new_text=row.recommended_workout_type,
                period=row.as_of_date.isoformat() if row.as_of_date else None,
                as_of=row.as_of_date,
                previous_calculated_at=previous_rec.generated_at,
                calculated_at=row.generated_at,
                previous_algorithm=previous_rec.model_version,
                new_algorithm=row.model_version,
                force_category="settings_change" if previous_rec.config_hash != row.config_hash else None,
            )
        previous_rec = row

    history_rows = (
        db.query(RecordHistory)
        .filter(RecordHistory.previous_value.isnot(None))
        .order_by(RecordHistory.id.desc())
        .limit(8)
        .all()
    )
    today = date.today()
    for history in history_rows:
        achieved = history.achieved_date
        detected = history.created_at
        historical = bool(achieved and (achieved < today or (detected is not None and achieved < detected.date())))
        _publish_new(
            result_type="record",
            result_id=history.record_definition_id,
            idempotency_key=f"record:{history.record_definition_id}:{history.previous_value}:{history.metric_value}:{achieved}",
            previous_version=str(history.previous_value),
            new_version=str(history.metric_value),
            previous_value=history.previous_value,
            new_value=history.metric_value,
            unit=None,
            achieved_at=achieved,
            detected_at=detected,
            historical_record=historical,
            calculated_at=detected,
        )
    if published:
        db.commit()
    return published


def latest_changes(db: Session, *, result_type: Optional[str] = None, result_id: Optional[str] = None, limit: int = 8) -> List[Dict[str, Any]]:
    query = db.query(ResultChangeEvent)
    if result_type:
        query = query.filter(ResultChangeEvent.result_type == result_type)
    if result_id:
        query = query.filter(ResultChangeEvent.result_id == result_id)
    rows = query.order_by(ResultChangeEvent.created_at.desc()).limit(limit).all()
    return [serialize_event(row) for row in rows]


def development_headline(payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    domains = (payload or {}).get("domains") or []
    for domain in domains:
        current = domain.get("current")
        if current is None:
            continue
        try:
            value = float(current)
        except (TypeError, ValueError):
            continue
        return {
            "value": value,
            "unit": domain.get("unit"),
            "label": domain.get("label") or domain.get("metric"),
            "metric": domain.get("metric"),
        }
    return {"value": None, "unit": None, "label": None, "metric": None}
