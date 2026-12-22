"""Skrivebeskyttet diagnostikk av beslutningsgrunnlaget.

Gjenbruker eksisterende TSS-, segment-, klassifiserings- og evidensanalyser.
Skriver ikke, migrerer ikke og kaller ikke Garmin.
"""

from __future__ import annotations

import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pandas as pd
from sqlalchemy.orm import Session

from ..database.models.activity import Activity
from ..database.models.sync_state import SyncState
from .activity_coverage import covered_dates
from .activity_time import activity_local_date
from .classified_session_basis import (
    classify_running_activities,
    load_running_activities,
    load_session_type_reviews,
)
from .load_speed_response_service import history_window, load_speed_response
from .recovery_analysis_coverage_service import recovery_analysis_coverage
from .segment_speed_at_hr_service import load_speed_observations
from .threshold_speed_response_service import threshold_speed_response
from .training_response_evidence_service import training_response_evidence
from .training_stress_service import TrainingStressService, activity_date_bounds, activity_load
from .vo2_speed_response_service import vo2_speed_response

SCHEMA_VERSION = "training_decision_basis_v1"
DATA_ORIGINS = ("SYNTHETIC", "DEVELOPMENT", "USER_CONFIRMED", "UNKNOWN")

GATE_SOURCE = "SOURCE_NOT_VERIFIED"
GATE_TECHNICAL = "TECHNICAL_ERROR"
GATE_INCOMPATIBLE = "INCOMPATIBLE_EVIDENCE"
GATE_COVERAGE = "DATA_COVERAGE_INSUFFICIENT"
GATE_NO_HISTORY = "NO_REPEATED_POSITIVE_HISTORY"
GATE_READY = "READY_FOR_HISTORICAL_REVIEW"

LIMITATION = (
    "READY_FOR_HISTORICAL_REVIEW betyr bare at området kan vurderes som historisk evidens. "
    "Det er ikke en treningsanbefaling og ikke dokumentasjon på fremtidig treningsrespons."
)


class ReadOnlyActivityStorage:
    """Leser eksisterende activity_details.parquet uten å opprette filer."""

    def __init__(self, data_dir: Optional[Path]):
        self.data_dir = Path(data_dir) if data_dir else None
        self.activity_details_file = None if self.data_dir is None else self.data_dir / "activity_details.parquet"

    def get_activity_details_map(self, activity_ids: list[Any]) -> tuple[dict[str, Any], dict[str, str]]:
        found: dict[str, Any] = {}
        status: dict[str, str] = {}
        path = self.activity_details_file
        if path is None or not path.is_file():
            for activity_id in activity_ids:
                if activity_id is not None:
                    status[str(activity_id)] = "unavailable"
            return found, status
        frame = pd.read_parquet(path)
        if "activity_id" not in frame.columns:
            for activity_id in activity_ids:
                if activity_id is not None:
                    status[str(activity_id)] = "unavailable"
            return found, status
        frame = frame.copy()
        frame["activity_id"] = frame["activity_id"].astype(str)
        for activity_id in activity_ids:
            if activity_id is None:
                continue
            key = str(activity_id)
            rows = frame[frame["activity_id"] == key]
            if rows.empty:
                status[key] = "unavailable"
            else:
                found[key] = rows
                status[key] = "ok"
        return found, status


def resolve_data_origin(*, confirm_user_data: bool, data_origin: str) -> str:
    if confirm_user_data:
        return "USER_CONFIRMED"
    if data_origin not in DATA_ORIGINS or data_origin == "USER_CONFIRMED":
        return "UNKNOWN"
    return data_origin


def _coverage_intervals(db: Session) -> list[dict[str, str]]:
    state = db.query(SyncState).filter_by(key="activity_coverage_v1").one_or_none()
    intervals = []
    for left, right in ((state.meta or {}).get("intervals", []) if state else []):
        intervals.append({"start": str(left), "end": str(right)})
    return intervals


def correlation_missing(value: Any) -> bool:
    """Korrelasjon 0 er et beregnet resultat. Bare None betyr manglende korrelasjon."""
    return value is None


def _longest_uncovered(days: list[dict[str, Any]], covered: set[date]) -> int:
    longest = current = 0
    for row in days:
        day = date.fromisoformat(row["date"])
        if day not in covered:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


def _status_counts(days: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"activity": 0, "rest": 0, "unknown": 0, "incomplete": 0}
    for row in days:
        status = row.get("coverage_status")
        if status in counts:
            counts[status] += 1
    return counts


def _missing_tss_reasons(db: Session, start: date, end: date) -> dict[str, int]:
    reasons: dict[str, int] = {}
    rows = db.query(Activity).filter(activity_date_bounds(start, end)).all()
    for activity in rows:
        local_day = activity_local_date(activity)
        if local_day < start or local_day > end:
            continue
        load = activity_load(activity)
        if load.get("tss") is not None:
            key = f"{load['calculation_method']}:{load['quality_status']}"
        else:
            key = f"missing:{load['calculation_method']}:{load['quality_status']}"
        reasons[key] = reasons.get(key, 0) + 1
    return dict(sorted(reasons.items()))


def diagnose_tss(db: Session, start: date, end: date, blocks: list[dict[str, Any]]) -> dict[str, Any]:
    daily = TrainingStressService(db).daily_load(start, end)
    by_date = {row["date"]: row for row in daily}
    covered = covered_dates(db, start, end)
    block_rows = []
    for block in blocks:
        load_days = []
        cursor = date.fromisoformat(block["load_start"])
        load_end = date.fromisoformat(block["load_end"])
        while cursor <= load_end:
            load_days.append(by_date[cursor.isoformat()])
            cursor = date.fromordinal(cursor.toordinal() + 1)
        counts = _status_counts(load_days)
        complete = counts["unknown"] == 0 and counts["incomplete"] == 0 and len(load_days) == 28
        block_start = date.fromisoformat(block["load_start"])
        block_end = date.fromisoformat(block["load_end"])
        block_rows.append(
            {
                "load_start": block["load_start"],
                "load_end": block["load_end"],
                "status_counts": counts,
                "load_complete": complete,
                "missing_tss_reasons": _missing_tss_reasons(db, block_start, block_end),
                "longest_uncovered_days": _longest_uncovered(load_days, covered),
            }
        )
    period_counts = _status_counts(daily)
    return {
        "period_status_counts": period_counts,
        "confirmed_coverage_day_count": len(covered),
        "coverage_intervals": _coverage_intervals(db),
        "longest_uncovered_days": _longest_uncovered(daily, covered),
        "tss_source_counts": _missing_tss_reasons(db, start, end),
        "blocks": block_rows,
        "complete_load_block_count": sum(1 for row in block_rows if row["load_complete"]),
        "note": "Ukjente dager er ikke hviledager. Siste synkronisering beviser ikke historisk dekning.",
    }


def diagnose_segments(db: Session, as_of: date, start: date, end: date, target_hr: float, blocks: list[dict[str, Any]]) -> dict[str, Any]:
    loaded = load_speed_observations(db, as_of, start, end)
    relevant = loaded.get("local_day_by_activity") or {}
    current_ids = loaded.get("current_ids") or set()
    usable_ids = loaded.get("usable_ids") or set()
    missing_ids = loaded.get("missing_ids") or set()
    stale_ids = loaded.get("stale_ids") or set()
    observations = [
        row for row in loaded.get("observations") or []
        if row.get("target_hr_bpm") == target_hr
    ]
    observed_ids = {str(row.get("activity_id")) for row in observations}
    block_rows = []
    for block in blocks:
        block_rows.append(
            {
                "start_date": block["start_date"],
                "end_date": block["end_date"],
                "reference_activity_count": block.get("reference_activity_count"),
                "follow_up_activity_count": block.get("follow_up_activity_count"),
                "exclusion_reasons": block.get("exclusion_reasons") or [],
            }
        )
    return {
        "running_activity_count": len(relevant),
        "stored_segment_activity_count": len(current_ids),
        "valid_segment_activity_count": len(usable_ids),
        "observable_speed_at_target_count": len(observed_ids),
        "missing_stored_segment_activity_count": len(set(relevant) - set(current_ids)),
        "missing_segment_state_count": len(missing_ids),
        "stale_segment_activity_count": len(stale_ids),
        "missing_stored_segments": len(relevant) > len(current_ids),
        "blocks": block_rows,
        "later_action": (
            "Manglende lagrede segmenter kan senere verifiseres eller fylles med eksisterende segmentbackfill. "
            "Denne kjøringen bygger ikke segmenter og normaliserer ikke FIT."
        ),
    }


def diagnose_classification(
    db: Session,
    storage: Optional[ReadOnlyActivityStorage],
    as_of: date,
    start: date,
    end: date,
    threshold_payload: Optional[dict[str, Any]],
    vo2_payload: Optional[dict[str, Any]],
) -> dict[str, Any]:
    activities = load_running_activities(db, start, end)
    classifications = classify_running_activities(
        db,
        storage,
        activities,
        use_fit_interval_fallback=False,
        use_manual_session_reviews=False,
        as_of_date=as_of,
    )
    reviews = load_session_type_reviews(db, [str(activity.activity_id) for activity in activities])
    documented = sum(1 for row in classifications.values() if row.get("historical_thresholds_documented"))
    classified = sum(1 for row in classifications.values() if row.get("classified"))
    unknown = sum(1 for row in classifications.values() if not row.get("classified"))

    def block_coverage(payload: Optional[dict[str, Any]], valid_key: str) -> dict[str, int]:
        full = partial = none = 0
        for block in (payload or {}).get("blocks") or []:
            coverage = block.get("classification_coverage_pct")
            if coverage == 100:
                full += 1
            elif coverage:
                partial += 1
            else:
                none += 1
        return {"full": full, "partial": partial, "none": none, "valid_block_count": (payload or {}).get("valid_block_count")}

    return {
        "running_activity_count": len(activities),
        "historical_threshold_activity_count": documented,
        "classified_activity_count": classified,
        "unknown_activity_count": unknown,
        "classification_basis": {
            "use_fit_interval_fallback": False,
            "use_manual_session_reviews": False,
        },
        "stored_manual_review_count": len(reviews),
        "manual_reviews_applied": False,
        "threshold_blocks": block_coverage(threshold_payload, "threshold_valid"),
        "vo2_blocks": block_coverage(vo2_payload, "vo2_valid"),
        "threshold_exclusion_counts": (threshold_payload or {}).get("exclusion_counts") or {},
        "vo2_exclusion_counts": (vo2_payload or {}).get("exclusion_counts") or {},
    }


def evidence_gate(
    *,
    data_origin: str,
    evidence: dict[str, Any],
    analysis: dict[str, Any],
) -> str:
    if analysis.get("status") == "ERROR" or evidence.get("status") == "ERROR":
        return GATE_TECHNICAL
    if evidence.get("status") == "INCOMPATIBLE" or not analysis.get("provenance_complete"):
        return GATE_INCOMPATIBLE
    if data_origin != "USER_CONFIRMED":
        return GATE_SOURCE
    if analysis.get("status") in {"INSUFFICIENT_DATA", "UNAVAILABLE"} or not analysis.get("valid_block_count"):
        return GATE_COVERAGE
    if int(analysis.get("qualified_group_count") or 0) > 0 and analysis.get("status") == "REPEATED_POSITIVE_HISTORY":
        return GATE_READY
    return GATE_NO_HISTORY


def recovery_gate(*, data_origin: str, analysis: dict[str, Any]) -> str:
    if analysis.get("status") == "ERROR":
        return GATE_TECHNICAL
    if data_origin != "USER_CONFIRMED":
        return GATE_SOURCE
    if analysis.get("status") in {"INSUFFICIENT_DATA", "UNAVAILABLE"} or not analysis.get("valid_observation_count"):
        return GATE_COVERAGE
    return GATE_NO_HISTORY


def _actions(report: dict[str, Any]) -> list[str]:
    actions = []
    tss = report["tss_coverage"]
    if tss["period_status_counts"]["unknown"]:
        actions.append("Bekreft historisk aktivitetsdekning for ukjente dager. Ikke sett ukjent TSS til 0.")
    if tss["period_status_counts"]["incomplete"]:
        actions.append("Undersøk aktiviteter med manglende TSS før belastningsblokkene kan bli komplette.")
    segments = report["segments"]
    if segments["missing_stored_segments"]:
        actions.append(
            "Lagrede løpssegmenter mangler for "
            f"{segments['missing_stored_segment_activity_count']} løpeturer. "
            "Senere tiltak er eksisterende segmentverifikasjon eller backfill, ikke ny analyse her."
        )
    if segments["running_activity_count"] and segments["observable_speed_at_target_count"] == 0:
        actions.append("Det finnes løpeturer, men ingen observerbar fart ved valgt målpuls.")
    elif (
        segments["stored_segment_activity_count"]
        and segments["observable_speed_at_target_count"] < segments["valid_segment_activity_count"]
    ):
        actions.append("Noen gyldige segmenter gir ikke observerbar fart ved valgt målpuls.")
    classification = report["classification"]
    if classification["running_activity_count"] and classification["historical_threshold_activity_count"] < classification["running_activity_count"]:
        actions.append("Historisk klassifiseringsgrunnlag mangler for deler av løpshistorikken.")
    if report.get("diagnostic_errors"):
        actions.append("En teknisk feil stoppet deler av diagnostikken. Gyldige delresultater er beholdt.")
    evidence = report["evidence"]
    if evidence.get("status") in {"NO_EVIDENCE", "PARTIAL", "INCOMPATIBLE", "ERROR"}:
        actions.append("Eksisterende evidens er ikke klar for historisk vurdering i alle områder.")
    if not actions:
        actions.append("Ingen teknisk flaskehals ble funnet utover det rapporten allerede viser.")
    return actions


def build_decision_basis_report(
    db: Session,
    *,
    as_of: date,
    months: int,
    target_hr_bpm: float,
    data_origin: str,
    storage: Optional[ReadOnlyActivityStorage] = None,
    query_count: Optional[list[int]] = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    window = history_window(as_of, months)
    load_payload = load_speed_response(db, as_of, months, target_hr_bpm)
    evidence = training_response_evidence(db, as_of, months, target_hr_bpm, storage, False, False)
    recovery = recovery_analysis_coverage(db, as_of, target_hr_bpm, storage, False, False)
    threshold_payload = None
    vo2_payload = None
    diagnostic_errors: list[str] = []
    try:
        threshold_payload = threshold_speed_response(db, as_of, months, target_hr_bpm, storage, False, False, base=load_payload)
    except Exception:
        db.rollback()
        diagnostic_errors.append("THRESHOLD_DIAGNOSTIC_FAILED")
    try:
        vo2_payload = vo2_speed_response(db, as_of, months, target_hr_bpm, storage, False, False, base=load_payload)
    except Exception:
        db.rollback()
        diagnostic_errors.append("VO2_DIAGNOSTIC_FAILED")

    tss = diagnose_tss(db, window["start"], window["end"], load_payload.get("blocks") or [])
    segments = diagnose_segments(db, as_of, window["start"], window["end"], float(target_hr_bpm), load_payload.get("blocks") or [])
    try:
        classification = diagnose_classification(
            db, storage, as_of, window["start"], window["end"], threshold_payload, vo2_payload
        )
    except Exception:
        db.rollback()
        diagnostic_errors.append("CLASSIFICATION_DIAGNOSTIC_FAILED")
        classification = {
            "running_activity_count": 0,
            "historical_threshold_activity_count": 0,
            "classified_activity_count": 0,
            "unknown_activity_count": 0,
            "classification_basis": {"use_fit_interval_fallback": False, "use_manual_session_reviews": False},
            "stored_manual_review_count": 0,
            "manual_reviews_applied": False,
            "threshold_blocks": {},
            "vo2_blocks": {},
            "threshold_exclusion_counts": {},
            "vo2_exclusion_counts": {},
            "status": "ERROR",
        }
    gates = {
        row["analysis_id"]: evidence_gate(data_origin=data_origin, evidence=evidence, analysis=row)
        for row in evidence.get("analyses") or []
    }
    correlations = {
        "load_spearman_rho": (load_payload.get("correlation") or {}).get("spearman_rho"),
        "threshold_spearman_rho": None if threshold_payload is None else (threshold_payload.get("correlation") or {}).get("spearman_rho"),
        "vo2_spearman_rho": None if vo2_payload is None else (vo2_payload.get("correlation") or {}).get("spearman_rho"),
    }
    for row in recovery.get("analyses") or []:
        correlations[f"{row.get('analysis_id')}_spearman_rho"] = row.get("spearman_rho")
    report = {
        "schema_version": SCHEMA_VERSION,
        "calculated_at": datetime.now(timezone.utc).isoformat(),
        "data_origin": data_origin,
        "parameters": {
            "as_of_date": as_of.isoformat(),
            "months": months,
            "target_hr_bpm": float(target_hr_bpm),
            "start_date": window["start"].isoformat(),
            "end_date": window["end"].isoformat(),
            "fit_fallback": False,
        },
        "tss_coverage": tss,
        "segments": segments,
        "classification": classification,
        "evidence": {
            "status": evidence.get("status"),
            "analyses": [
                {
                    "analysis_id": row.get("analysis_id"),
                    "status": row.get("status"),
                    "qualified_group_count": row.get("qualified_group_count"),
                    "provenance_complete": row.get("provenance_complete"),
                    "gate_status": gates.get(row.get("analysis_id")),
                }
                for row in evidence.get("analyses") or []
            ],
            "overlap": evidence.get("evidence_overlap"),
            "quality_reasons": evidence.get("quality_reasons"),
        },
        "correlations": correlations,
        "correlation_zero_is_computed": any(value == 0 for value in correlations.values()),
        "correlation_missing": {key: correlation_missing(value) for key, value in correlations.items()},
        "diagnostic_errors": diagnostic_errors,
        "recovery": {
            "status": recovery.get("status"),
            "analyses": [
                {
                    "analysis_id": row.get("analysis_id"),
                    "status": row.get("status"),
                    "observation_unit": row.get("observation_unit"),
                    "months": (row.get("analysis_period") or {}).get("months"),
                    "valid_observation_count": row.get("valid_observation_count"),
                    "spearman_rho": row.get("spearman_rho"),
                    "exclusion_counts": row.get("exclusion_counts") or {},
                    "gate_status": recovery_gate(data_origin=data_origin, analysis=row),
                }
                for row in recovery.get("analyses") or []
            ],
            "note": "Manglende eller utilstrekkelig restitusjonsdata er ikke dokumentasjon på dårlig restitusjon.",
        },
        "load_summary": {
            "possible_block_count": load_payload.get("possible_block_count"),
            "valid_block_count": load_payload.get("valid_block_count"),
            "exclusion_counts": load_payload.get("exclusion_counts"),
        },
        "limitation": LIMITATION,
        "garmin_call_count": 0,
    }
    report["technical_actions"] = _actions(report)
    report["calculation_seconds"] = round(time.perf_counter() - started, 4)
    report["database_query_count"] = None if query_count is None else query_count[0]
    return report


def render_terminal_report(report: dict[str, Any]) -> str:
    lines = [
        f"Schema: {report['schema_version']}",
        f"Dataopprinnelse: {report['data_origin']}",
        f"Periode: {report['parameters']['start_date']}–{report['parameters']['end_date']}",
        f"Målpuls: {report['parameters']['target_hr_bpm']}",
        (
            "TSS-dager: "
            + ", ".join(f"{key} {value}" for key, value in report["tss_coverage"]["period_status_counts"].items())
        ),
        f"Komplette belastningsblokker: {report['tss_coverage']['complete_load_block_count']}",
        f"Bekreftede dekningsintervaller: {len(report['tss_coverage']['coverage_intervals'])}",
        f"Lengste udekkede periode: {report['tss_coverage']['longest_uncovered_days']} dager",
        (
            "Segmenter: "
            f"løpeturer {report['segments']['running_activity_count']}, "
            f"lagrede {report['segments']['stored_segment_activity_count']}, "
            f"gyldige {report['segments']['valid_segment_activity_count']}, "
            f"fart ved målpuls {report['segments']['observable_speed_at_target_count']}, "
            f"uten lagrede segmenter {report['segments']['missing_stored_segment_activity_count']}"
        ),
        (
            "Klassifisering: "
            f"terskeldata {report['classification']['historical_threshold_activity_count']}, "
            f"klassifisert {report['classification']['classified_activity_count']}, "
            f"ukjent {report['classification']['unknown_activity_count']}, "
            f"lagrede manuelle vurderinger {report['classification']['stored_manual_review_count']}"
        ),
        f"Evidensstatus: {report['evidence']['status']}",
        "Belastningseksklusjoner: "
        + ", ".join(
            f"{key} {value}"
            for key, value in sorted((report["load_summary"].get("exclusion_counts") or {}).items())
        ),
    ]
    for row in report["evidence"]["analyses"]:
        lines.append(f"{row['analysis_id']}: {row['status']} / {row['gate_status']}")
    lines.append(f"Restitusjon: {report['recovery']['status']}")
    for row in report["recovery"]["analyses"]:
        lines.append(
            f"{row['analysis_id']}: {row['status']} / {row['gate_status']} "
            f"({row['observation_unit']}, {row['months']} mnd)"
        )
    lines.append("Tiltak:")
    lines.extend(f"- {item}" for item in report["technical_actions"])
    lines.append(report["limitation"])
    lines.append(f"Tid: {report['calculation_seconds']} s, databaseoppslag: {report['database_query_count']}")
    return "\n".join(lines)
