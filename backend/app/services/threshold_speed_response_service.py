"""Eksplorativ sammenheng mellom antall terskeløkter og fart ved samme puls.

Gjenbruker analyseblokkene og prestasjonsendringen fra load_speed_response.
Klassifiserer løpeøkter med SessionClassifierService og historiske terskler.
Skriver ingenting og kaller ikke Garmin.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session, joinedload, selectinload

from ..database.models.activity import Activity
from ..database.models.lactate_threshold_history import LactateThresholdHistory
from ..storage import DataStorage
from ..utils.activity_filters import is_running_activity
from .activity_time import activity_local_date, local_date_from_utc
from .load_speed_response_service import (
    DEFAULT_MONTHS,
    DEFAULT_TARGET_HR_BPM,
    LOAD_DAYS,
    MIN_BLOCKS_FOR_CORRELATION,
    _correlation,
    load_speed_response,
    spearman_rho,
)
from .session_classifier_service import SessionClassifierService

MIN_CLASSIFICATION_COVERAGE_PCT = 80.0
MIN_RUNNING_ACTIVITIES = 1
MIN_THRESHOLD_LEVELS = 3
HIGH_LOAD_CONFOUNDING_ABS_RHO = 0.7
LOAD_WEEKS = LOAD_DAYS / 7
THRESHOLD_SESSION_TYPE = "threshold"

METHOD = (
    "Analyseblokkene er de samme 70-dagersblokkene som load-speed-response: "
    "21 dagers referanse, 28 dagers belastning og 21 dagers oppfølging. "
    "Prestasjonsendringen er den samme observerte prosentvise endringen i løpsfart ved målpulsen. "
    "I belastningsperioden telles løpeaktiviteter klassifisert som threshold av SessionClassifierService. "
    "Terskler hentes for aktivitetsdatoen etter lokal observasjonsdato, og senere terskelverdier brukes ikke. "
    "En aktivitet telles høyst én gang, uavhengig av antall intervaller. "
    "Hele øktens varighet rapporteres som løpstid, ikke som tid ved terskelintensitet. "
    "En blokk må allerede være godkjent av load-speed-response, ha minst én relevant løpeaktivitet "
    "og minst 80 prosent klassifiseringsdekning. "
    "Spearman-rangkorrelasjon krever minst 8 gyldige blokker, minst 3 ulike antall terskeløkter "
    "og variasjon i fartsendringen. Like verdier får gjennomsnittlig rang."
)
LIMITATIONS = (
    "Analysen er eksplorativ og beskriver historisk samvariasjon, ikke en dokumentert effekt av terskeltrening. "
    "Perioder med flere terskeløkter kan også ha høyere samlet treningsbelastning. "
    "HIGH_LOAD_CONFOUNDING_RISK er en diagnostisk heuristikk når absolutt Spearman-korrelasjon "
    "mellom antall terskeløkter og gjennomsnittlig ukentlig TSS er minst 0,7. "
    "En svak korrelasjon med TSS dokumenterer ikke en uavhengig terskeleffekt. "
    "Manglende klassifisering er ikke det samme som dokumentert fravær av terskeltrening. "
    "Tempo, VO2-intervaller, anaerobe økter, blandede økter og konkurranser telles ikke som terskeløkter. "
    "Det gjøres ingen multivariat regresjon, ingen temperaturkorreksjon og ingen beregning av optimal øktfrekvens. "
    "Analysen gir ingen treningsanbefaling."
)


def _daterange_contains(day: date, start: date, end: date) -> bool:
    return start <= day <= end


def _load_running_activities(db: Session, start: date, end: date) -> list[Activity]:
    window_start = start - timedelta(days=1)
    window_end = end + timedelta(days=1)
    rows = (
        db.query(Activity)
        .options(
            joinedload(Activity.activity_type),
            selectinload(Activity.laps),
        )
        .filter(
            Activity.start_time >= datetime.combine(window_start, time.min),
            Activity.start_time < datetime.combine(window_end + timedelta(days=1), time.min),
        )
        .all()
    )
    selected = []
    seen: set[str] = set()
    for activity in rows:
        activity_id = str(activity.activity_id)
        if activity_id in seen or not is_running_activity(activity, include_treadmill=False):
            continue
        local_day = activity_local_date(activity)
        if not _daterange_contains(local_day, start, end):
            continue
        seen.add(activity_id)
        selected.append(activity)
    return selected


def _threshold_history_rows(db: Session) -> list[LactateThresholdHistory]:
    return (
        db.query(LactateThresholdHistory)
        .order_by(LactateThresholdHistory.observed_at.asc(), LactateThresholdHistory.id.asc())
        .all()
    )


def _thresholds_on_local_day(
    rows: list[LactateThresholdHistory],
    local_day: date,
) -> tuple[Optional[float], Optional[float]]:
    """Siste terskel hvis lokale observasjonsdato er på eller før aktivitetsdatoen.

    ``observed_at`` lagres i UTC. Sammenligning mot aktivitetens lokale dato
    hindrer at en observasjon etter midnatt i Europe/Oslo brukes dagen før.
    """
    chosen = None
    for row in rows:
        if row.observed_at is None or row.lactate_threshold_heart_rate is None:
            continue
        if local_date_from_utc(row.observed_at) <= local_day:
            chosen = row
    if chosen is None:
        return None, None
    lt2 = float(chosen.lactate_threshold_heart_rate)
    return round(lt2 * 0.85, 0), round(lt2, 0)


def _classify_running_activities(
    db: Session,
    storage: Optional[DataStorage],
    activities: list[Activity],
) -> dict[str, dict[str, Any]]:
    classifier = SessionClassifierService(db, storage)
    history = _threshold_history_rows(db)
    classified: dict[str, dict[str, Any]] = {}
    for activity in activities:
        activity_id = str(activity.activity_id)
        local_day = activity_local_date(activity)
        lt1_hr, lt2_hr = _thresholds_on_local_day(history, local_day)
        documented = lt1_hr is not None and lt2_hr is not None
        if not documented:
            classified[activity_id] = {
                "activity_id": activity_id,
                "local_day": local_day,
                "session_type": "unknown",
                "classified": False,
                "historical_thresholds_documented": False,
                "lt1_hr": None,
                "lt2_hr": None,
                "threshold_session": False,
                "duration_minutes": None if activity.duration is None else float(activity.duration) / 60.0,
            }
            continue
        result = classifier.classify_activity(
            activity,
            end_date=local_day,
            lt1_hr=lt1_hr,
            lt2_hr=lt2_hr,
            include_treadmill=False,
        )
        session_type = result["session_type"]
        is_classified = session_type != "unknown"
        classified[activity_id] = {
            "activity_id": activity_id,
            "local_day": local_day,
            "session_type": session_type,
            "classified": is_classified,
            "historical_thresholds_documented": documented,
            "lt1_hr": lt1_hr,
            "lt2_hr": lt2_hr,
            "threshold_session": is_classified and session_type == THRESHOLD_SESSION_TYPE,
            "duration_minutes": None if activity.duration is None else float(activity.duration) / 60.0,
        }
    return classified


def _block_training(
    block: dict[str, Any],
    activities: list[Activity],
    classifications: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    load_start = date.fromisoformat(block["load_start"])
    load_end = date.fromisoformat(block["load_end"])
    rows = []
    seen: set[str] = set()
    for activity in activities:
        activity_id = str(activity.activity_id)
        if activity_id in seen:
            continue
        local_day = activity_local_date(activity)
        if not _daterange_contains(local_day, load_start, load_end):
            continue
        seen.add(activity_id)
        rows.append(classifications[activity_id])

    running_count = len(rows)
    classified_count = sum(1 for row in rows if row["classified"])
    unknown_count = running_count - classified_count
    coverage = None if running_count == 0 else 100.0 * classified_count / running_count
    threshold_count = sum(1 for row in rows if row["threshold_session"])
    duration = sum(row["duration_minutes"] or 0.0 for row in rows)
    documented = running_count > 0 and all(row["historical_thresholds_documented"] for row in rows)
    reasons: list[str] = []
    if not block["valid"]:
        reasons.extend(block["exclusion_reasons"] or ["LOAD_SPEED_BLOCK_EXCLUDED"])
    if running_count < MIN_RUNNING_ACTIVITIES:
        reasons.append("NO_RUNNING_ACTIVITIES")
    elif classified_count == 0:
        reasons.append("MISSING_CLASSIFICATION")
    if running_count >= MIN_RUNNING_ACTIVITIES and (coverage is None or coverage < MIN_CLASSIFICATION_COVERAGE_PCT):
        reasons.append("INSUFFICIENT_CLASSIFICATION_COVERAGE")
    if running_count >= MIN_RUNNING_ACTIVITIES and not documented:
        reasons.append("HISTORICAL_CLASSIFICATION_UNDOCUMENTED")
    valid = (
        bool(block["valid"])
        and running_count >= MIN_RUNNING_ACTIVITIES
        and coverage is not None
        and coverage >= MIN_CLASSIFICATION_COVERAGE_PCT
        and documented
        and block["speed_change_pct"] is not None
        and block["average_weekly_tss"] is not None
    )
    return {
        **block,
        "running_activity_count": running_count,
        "classified_running_activity_count": classified_count,
        "unknown_running_activity_count": unknown_count,
        "classification_coverage_pct": coverage,
        "threshold_session_count": threshold_count,
        "threshold_sessions_per_week": threshold_count / LOAD_WEEKS,
        "total_running_duration_minutes": duration,
        "historical_classification_documented": documented and running_count >= MIN_RUNNING_ACTIVITIES,
        "threshold_valid": valid,
        "threshold_exclusion_reasons": reasons,
    }


def _confounding(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    if len(blocks) < 2:
        return {
            "status": "INSUFFICIENT_DATA",
            "spearman_rho": None,
            "quality_reasons": ["INSUFFICIENT_BLOCKS"],
            "high_load_confounding_risk": False,
            "heuristic_threshold": HIGH_LOAD_CONFOUNDING_ABS_RHO,
        }
    xs = [float(block["threshold_session_count"]) for block in blocks]
    ys = [float(block["average_weekly_tss"]) for block in blocks]
    rho = spearman_rho(xs, ys)
    reasons = [] if rho is not None else ["INSUFFICIENT_DATA"]
    risk = rho is not None and abs(rho) >= HIGH_LOAD_CONFOUNDING_ABS_RHO
    return {
        "status": "VALID" if rho is not None else "INSUFFICIENT_DATA",
        "spearman_rho": rho,
        "quality_reasons": reasons,
        "high_load_confounding_risk": risk,
        "heuristic_threshold": HIGH_LOAD_CONFOUNDING_ABS_RHO,
        "note": (
            "Diagnostisk heuristikk. Perioder med flere terskeløkter kan også ha høyere samlet treningsbelastning. "
            "En svak korrelasjon med TSS er ikke dokumentasjon på en uavhengig terskeleffekt."
        ),
    }


def threshold_speed_response(
    db: Session,
    as_of: date,
    months: int = DEFAULT_MONTHS,
    target_hr_bpm: float = DEFAULT_TARGET_HR_BPM,
    storage: Optional[DataStorage] = None,
) -> dict[str, Any]:
    base = load_speed_response(db, as_of, months, target_hr_bpm)
    start = date.fromisoformat(base["start_date"])
    end = date.fromisoformat(base["end_date"])
    activities = _load_running_activities(db, start, end) if base["blocks"] else []
    classifications = _classify_running_activities(db, storage, activities)
    blocks = [_block_training(block, activities, classifications) for block in base["blocks"]]
    valid_blocks = [block for block in blocks if block["threshold_valid"]]
    exclusion_counts: dict[str, int] = {}
    for block in blocks:
        for reason in block["threshold_exclusion_reasons"]:
            exclusion_counts[reason] = exclusion_counts.get(reason, 0) + 1

    correlation = _correlation(
        valid_blocks,
        exposure_key="threshold_session_count",
        min_levels=MIN_THRESHOLD_LEVELS,
        insufficient_levels_reason="INSUFFICIENT_THRESHOLD_LEVELS",
        minimum_levels_key="minimum_threshold_levels",
    )
    correlation["valid_block_count"] = len(valid_blocks)
    correlation["excluded_block_count"] = len(blocks) - len(valid_blocks)
    confounding = _confounding(valid_blocks)
    quality_reasons = list(correlation["quality_reasons"])
    if confounding["high_load_confounding_risk"]:
        quality_reasons.append("HIGH_LOAD_CONFOUNDING_RISK")
    if any("HISTORICAL_CLASSIFICATION_UNDOCUMENTED" in block["threshold_exclusion_reasons"] for block in blocks):
        quality_reasons.append("HISTORICAL_CLASSIFICATION_UNCERTAIN")

    running_total = sum(block["running_activity_count"] for block in blocks)
    classified_total = sum(block["classified_running_activity_count"] for block in blocks)
    threshold_total = sum(block["threshold_session_count"] for block in blocks)
    return {
        "as_of_date": base["as_of_date"],
        "target_hr_bpm": base["target_hr_bpm"],
        "months": base["months"],
        "start_date": base["start_date"],
        "end_date": base["end_date"],
        "reference_days": base["reference_days"],
        "load_days": base["load_days"],
        "follow_up_days": base["follow_up_days"],
        "block_days": base["block_days"],
        "possible_block_count": len(blocks),
        "valid_block_count": len(valid_blocks),
        "excluded_block_count": len(blocks) - len(valid_blocks),
        "exclusion_counts": dict(sorted(exclusion_counts.items())),
        "classification_coverage_pct": None if running_total == 0 else 100.0 * classified_total / running_total,
        "running_activity_count": running_total,
        "classified_running_activity_count": classified_total,
        "threshold_session_count": threshold_total,
        "quality": "VALID" if correlation["status"] == "VALID" else "INSUFFICIENT_DATA",
        "quality_reasons": quality_reasons,
        "status": correlation["status"],
        "correlation": correlation,
        "load_confounding": confounding,
        "blocks": blocks,
        "method": METHOD,
        "limitations": LIMITATIONS,
        "parameters": {
            "min_classification_coverage_pct": MIN_CLASSIFICATION_COVERAGE_PCT,
            "min_running_activities": MIN_RUNNING_ACTIVITIES,
            "min_blocks_for_correlation": MIN_BLOCKS_FOR_CORRELATION,
            "min_threshold_levels": MIN_THRESHOLD_LEVELS,
            "high_load_confounding_abs_rho": HIGH_LOAD_CONFOUNDING_ABS_RHO,
            "threshold_session_type": THRESHOLD_SESSION_TYPE,
            "observed_speed_only": True,
        },
    }
