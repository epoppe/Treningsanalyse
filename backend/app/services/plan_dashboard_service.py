"""Rask planlesing fra lagret ukeplan, med tunge deler i bakgrunnen."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from ..config import settings
from ..database.models.analysis_result_snapshot import AnalysisResultSnapshot
from ..storage import DataStorage
from .coaching_job_runner import RUNNER
from .dashboard_data_version import collect_versions
from .goal_context_service import GoalContextService
from .mesocycle_planner import MesocyclePlanner
from .plan_adaptation_service import PlanAdaptationService
from .plan_stability import PlanStabilityService
from .plan_vs_actual_service import PlanVsActualService
from .ppap_metrics_service import PpapMetricsService
from .training_phase_service import TrainingPhaseService
from .result_publish import ResultPublishError, StaleResultError, publish_missing_error
from .training_plan_store import TrainingPlanStore, sessions_in_plan_window

PLAN_KIND = "plan_dashboard"
PLAN_ALGORITHM_VERSION = "plan-dashboard-1"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(stamp: Optional[datetime]) -> Optional[str]:
    if stamp is None:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.isoformat()


def _week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _format_plan_sessions(sessions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    formatted: List[Dict[str, Any]] = []
    for session in sessions or []:
        formatted.append(
            {
                "day_offset": session.get("day_offset"),
                "date": session.get("date"),
                "weekday": session.get("weekday"),
                "type": session.get("type"),
                "duration_min": session.get("duration_min"),
                "purpose": session.get("purpose"),
                "prescription": session.get("prescription"),
            }
        )
    return formatted


def compose_plan_payload(
    *,
    day: date,
    weekly: Dict[str, Any],
    mesocycle: Dict[str, Any],
    adaptation: Dict[str, Any],
    goal: Dict[str, Any],
    phase: Dict[str, Any],
    version_history: List[Dict[str, Any]],
    vs_actual: Dict[str, Any],
    plan_stability: Dict[str, Any],
    source: str,
) -> Dict[str, Any]:
    return {
        "status": "ok",
        "as_of": day.isoformat(),
        "week_start": weekly.get("week_start") or day.isoformat(),
        "source": source,
        "goal": goal,
        "training_phase": phase,
        "weekly_plan": {
            "plan_id": weekly.get("plan_id"),
            "version": weekly.get("version"),
            "week_objective": weekly.get("week_objective"),
            "sessions": _format_plan_sessions(weekly.get("sessions") or []),
            "target_volume_min": weekly.get("target_volume_min"),
            "hard_sessions": weekly.get("hard_sessions"),
            "scores": weekly.get("scores"),
        },
        "mesocycle": {
            "start": mesocycle.get("start"),
            "weeks": mesocycle.get("weeks"),
            "selected_candidate": mesocycle.get("selected_candidate"),
            "mesocycle": mesocycle.get("mesocycle") or [],
            "goal": mesocycle.get("goal"),
            "source": mesocycle.get("source"),
            "evidence_strength": mesocycle.get("evidence_strength"),
            "note": mesocycle.get("note"),
        },
        "plan_adaptation": {
            "plan_status": adaptation.get("plan_status"),
            "changes": adaptation.get("changes") or [],
            "reason": adaptation.get("reason") or [],
            "confidence": adaptation.get("confidence"),
            "signals": adaptation.get("signals"),
            "note": adaptation.get("note"),
        },
        "plan_stability": plan_stability.get("status") if isinstance(plan_stability, dict) else plan_stability,
        "plan_stability_detail": plan_stability,
        "version_history": version_history,
        "vs_actual": vs_actual,
    }


class PlanDashboardService:
    def __init__(self, db: Session, storage: Optional[DataStorage] = None):
        self.db = db
        self.storage = storage

    def cache_key(self, day: date, mesocycle_weeks: int) -> str:
        return f"{day.isoformat()}|weeks={mesocycle_weeks}"

    def stored_weekly(self, day: date) -> Optional[Dict[str, Any]]:
        stored = TrainingPlanStore(self.db).get_plan_for_date(day)
        if not stored:
            return None
        stored_start = date.fromisoformat(str(stored.get("week_start") or _week_start(day).isoformat()))
        stored["week_start"] = stored_start.isoformat()
        stored["sessions"] = sessions_in_plan_window(stored_start, stored.get("sessions") or [])
        return stored

    def matching(self, cache_key: str, data_version: str) -> Optional[AnalysisResultSnapshot]:
        return (
            self.db.query(AnalysisResultSnapshot)
            .filter(
                AnalysisResultSnapshot.kind == PLAN_KIND,
                AnalysisResultSnapshot.cache_key == cache_key,
                AnalysisResultSnapshot.data_version == data_version,
                AnalysisResultSnapshot.status == "READY",
            )
            .order_by(AnalysisResultSnapshot.calculated_at.desc())
            .first()
        )

    def latest(self, cache_key: str) -> Optional[AnalysisResultSnapshot]:
        return (
            self.db.query(AnalysisResultSnapshot)
            .filter(
                AnalysisResultSnapshot.kind == PLAN_KIND,
                AnalysisResultSnapshot.cache_key == cache_key,
            )
            .order_by(AnalysisResultSnapshot.calculated_at.desc())
            .first()
        )

    def read_fast(self, day: date, *, mesocycle_weeks: int = 5, retry: bool = False) -> Dict[str, Any]:
        versions = collect_versions(self.db)
        key = self.cache_key(day, mesocycle_weeks)
        ready = self.matching(key, versions["data_version"])
        stored = self.stored_weekly(day)
        store = TrainingPlanStore(self.db)
        version_history: List[Dict[str, Any]] = []
        if stored and stored.get("plan_id"):
            version_history = store.list_versions(stored.get("plan_id"), limit=8)

        if ready and isinstance(getattr(ready, "payload", None), dict):
            payload = dict(ready.payload)
            payload["plan_status"] = "READY"
            payload["cache_status"] = "hit"
            payload["last_successful_at"] = _iso(ready.calculated_at)
            payload["source"] = payload.get("source") or ("stored" if stored else "snapshot")
            if stored:
                payload["weekly_plan"] = {
                    "plan_id": stored.get("plan_id") or stored.get("id"),
                    "version": stored.get("version"),
                    "week_objective": stored.get("week_objective"),
                    "sessions": _format_plan_sessions(stored.get("sessions") or []),
                    "target_volume_min": stored.get("target_volume_min"),
                    "hard_sessions": stored.get("hard_sessions"),
                    "scores": stored.get("scores"),
                }
                payload["version_history"] = version_history or payload.get("version_history") or []
                try:
                    week_start = date.fromisoformat(str(stored.get("week_start") or _week_start(day).isoformat()))
                    payload["vs_actual"] = PlanVsActualService(self.db, self.storage).compare(stored, week_start=week_start)
                except Exception:
                    payload["vs_actual"] = {"days": [], "summary": None, "status": "unavailable"}
            else:
                payload["vs_actual"] = {"days": [], "summary": None}
            return payload

        weekly = stored or {
            "plan_id": None,
            "version": None,
            "week_start": _week_start(day).isoformat(),
            "week_objective": None,
            "sessions": [],
        }
        if stored:
            weekly.setdefault("week_start", stored.get("week_start") or _week_start(day).isoformat())

        job_key = f"plan|{key}|{versions['data_version']}"
        family = f"plan|{key}"
        spec = {
            "kind": "plan",
            "day": day.isoformat(),
            "mesocycle_weeks": mesocycle_weeks,
            "versions": versions,
        }
        job = RUNNER.get(job_key)
        if retry:
            job = RUNNER.submit(job_key, spec=spec, family=family, force=True)
        elif job is None or job.status == "CANCELLED":
            job = RUNNER.submit(job_key, spec=spec, family=family)
        elif job.status in {"FAILED", "TIMEOUT"}:
            pass
        elif job.status not in {"PENDING", "RUNNING", "RETRYING", "COMPLETE"}:
            job = RUNNER.submit(job_key, spec=spec, family=family)

        if job.status == "COMPLETE":
            ready = self.matching(key, versions["data_version"])
            if ready and isinstance(ready.payload, dict):
                payload = dict(ready.payload)
                payload["plan_status"] = "READY"
                payload["cache_status"] = "hit"
                if stored:
                    payload["weekly_plan"] = {
                        "plan_id": stored.get("plan_id") or stored.get("id"),
                        "version": stored.get("version"),
                        "week_objective": stored.get("week_objective"),
                        "sessions": _format_plan_sessions(stored.get("sessions") or []),
                        "target_volume_min": stored.get("target_volume_min"),
                        "hard_sessions": stored.get("hard_sessions"),
                        "scores": stored.get("scores"),
                    }
                    try:
                        week_start = date.fromisoformat(str(stored.get("week_start") or _week_start(day).isoformat()))
                        payload["vs_actual"] = PlanVsActualService(self.db, self.storage).compare(stored, week_start=week_start)
                    except Exception:
                        payload["vs_actual"] = {"days": [], "summary": None, "status": "unavailable"}
                else:
                    payload["vs_actual"] = {"days": [], "summary": None}
                return payload
            job.error_type = job.error_type or "ResultNotPublished"

        previous = self.latest(key)
        pending_status = {
            "PENDING": "QUEUED",
            "RUNNING": "REFRESHING",
            "RETRYING": "REFRESHING",
            "FAILED": "FAILED",
            "TIMEOUT": "TIMEOUT",
            "COMPLETE": "FAILED",
        }.get(job.status, "REFRESHING")

        vs_actual = {"days": [], "summary": None}
        if stored:
            try:
                week_start = date.fromisoformat(str(weekly.get("week_start") or _week_start(day).isoformat()))
                vs_actual = PlanVsActualService(self.db, self.storage).compare(weekly, week_start=week_start)
            except Exception:
                vs_actual = {"days": [], "summary": None, "status": "unavailable"}

        goal = {
            "goal_type": settings.ATHLETE_GOAL_TYPE,
            "target_event": settings.ATHLETE_GOAL_EVENT,
            "event": settings.ATHLETE_GOAL_EVENT,
            "target_date": settings.ATHLETE_GOAL_TARGET_DATE,
        }
        payload = compose_plan_payload(
            day=day,
            weekly=weekly,
            mesocycle=(previous.payload or {}).get("mesocycle") if previous and previous.payload else {
                "mesocycle": [],
                "note": "Mesosyklus oppdateres i bakgrunnen.",
                "status": pending_status,
            },
            adaptation=(previous.payload or {}).get("plan_adaptation") if previous and previous.payload else {
                "plan_status": None,
                "reason": [],
                "note": "Planjustering oppdateres i bakgrunnen.",
            },
            goal=(previous.payload or {}).get("goal") if previous and previous.payload else goal,
            phase=(previous.payload or {}).get("training_phase") if previous and previous.payload else {},
            version_history=version_history,
            vs_actual=vs_actual if stored else (
                ((previous.payload or {}).get("vs_actual") if previous and previous.payload else None) or vs_actual
            ),
            plan_stability=(previous.payload or {}).get("plan_stability_detail") if previous and previous.payload else {"status": None},
            source="stored" if stored else "missing",
        )
        payload["status"] = "ok"
        payload["plan_status"] = "STALE" if previous and previous.payload and pending_status in {"QUEUED", "REFRESHING"} else pending_status
        payload["cache_status"] = "stale" if previous and previous.payload else "miss"
        payload["job_id"] = job.job_id
        payload["last_successful_at"] = _iso(previous.calculated_at) if previous else None
        payload["data_version"] = versions["data_version"]
        if pending_status in {"FAILED", "TIMEOUT"}:
            payload["error"] = (
                publish_missing_error()
                if job.error_type == "ResultNotPublished" or job.status == "COMPLETE"
                else {
                    "code": "PLAN_UPDATE_FAILED",
                    "message": "Kunne ikke oppdatere plandetaljene. Lagret ukeplan er fortsatt tilgjengelig.",
                    "retryable": True,
                }
            )
            payload["result_data_version"] = previous.data_version if previous else None
        return payload

    def wait_for_result(self, day: date, *, mesocycle_weeks: int = 5) -> Dict[str, Any]:
        versions = collect_versions(self.db)
        key = self.cache_key(day, mesocycle_weeks)
        ready = self.matching(key, versions["data_version"])
        if ready and isinstance(getattr(ready, "payload", None), dict):
            payload = dict(ready.payload)
            payload["plan_status"] = "READY"
            payload["cache_status"] = "hit"
            payload["last_successful_at"] = _iso(ready.calculated_at)
            return payload
        job_key = f"plan|{key}|{versions['data_version']}"
        family = f"plan|{key}"
        job = RUNNER.submit(
            job_key,
            spec={
                "kind": "plan",
                "day": day.isoformat(),
                "mesocycle_weeks": mesocycle_weeks,
                "versions": versions,
            },
            family=family,
        )
        RUNNER.wait(job)
        ready = self.matching(key, versions["data_version"])
        if ready and isinstance(getattr(ready, "payload", None), dict):
            payload = dict(ready.payload)
            payload["plan_status"] = "READY"
            payload["cache_status"] = "computed"
            payload["last_successful_at"] = _iso(ready.calculated_at)
            payload["job_id"] = ready.job_id or job.job_id
            return payload
        return self.read_fast(day, mesocycle_weeks=mesocycle_weeks)

    def compute_and_store(
        self,
        day: date,
        *,
        mesocycle_weeks: int,
        versions: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        versions = versions or collect_versions(self.db)
        key = self.cache_key(day, mesocycle_weeks)
        existing = self.matching(key, versions["data_version"])
        if existing and isinstance(getattr(existing, "payload", None), dict):
            return dict(existing.payload)

        ppap = PpapMetricsService(self.db, self.storage)
        goal_svc = GoalContextService(self.db, self.storage, ppap)
        goal = goal_svc.build(day)
        phase = TrainingPhaseService(self.db, self.storage, ppap, goal=goal).determine(day, goal=goal)
        store = TrainingPlanStore(self.db)
        stored = self.stored_weekly(day)
        weekly = stored or {
            "plan_id": None,
            "week_start": _week_start(day).isoformat(),
            "sessions": [],
        }
        if stored:
            weekly.setdefault("week_start", stored.get("week_start") or _week_start(day).isoformat())
        adaptation = PlanAdaptationService(self.db, self.storage, ppap, goal=goal).assess(
            day,
            plan=weekly,
            goal=goal,
            persist=False,
            commit=False,
        )
        mesocycle = MesocyclePlanner(self.db, self.storage, ppap, goal=goal).plan(
            day,
            weeks=mesocycle_weeks,
            goal=goal,
            compare_candidates=False,
        )
        version_history: List[Dict[str, Any]] = []
        plan_id = weekly.get("plan_id")
        if plan_id:
            version_history = store.list_versions(plan_id, limit=8)
        week_start = date.fromisoformat(str(weekly.get("week_start") or _week_start(day).isoformat()))
        vs_actual = PlanVsActualService(self.db, self.storage).compare(weekly, week_start=week_start)
        plan_stability = PlanStabilityService().from_history(self.db, as_of=day)
        payload = compose_plan_payload(
            day=day,
            weekly=weekly,
            mesocycle=mesocycle,
            adaptation=adaptation,
            goal=goal,
            phase=phase,
            version_history=version_history,
            vs_actual=vs_actual,
            plan_stability=plan_stability,
            source="stored" if stored else "missing",
        )
        current = collect_versions(self.db)
        if current["data_version"] != versions["data_version"]:
            raise StaleResultError("datagrunnlaget endret seg før publisering")
        latest = self.latest(key)
        generation = 1 if latest is None else int(latest.generation or 0) + 1
        if latest is not None and latest.status == "READY":
            latest.status = "STALE"
        row = AnalysisResultSnapshot(
            snapshot_id=uuid4().hex[:16],
            kind=PLAN_KIND,
            cache_key=key,
            period=str(mesocycle_weeks),
            start_date=week_start,
            end_date=day,
            params={"mesocycle_weeks": mesocycle_weeks},
            calculated_at=_now(),
            data_version=versions["data_version"],
            algorithm_version=PLAN_ALGORITHM_VERSION,
            payload=payload,
            status="READY",
            generation=generation,
        )
        try:
            self.db.add(row)
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            stored_row = self.matching(key, versions["data_version"])
            if stored_row and isinstance(stored_row.payload, dict):
                stored_payload = dict(stored_row.payload)
                stored_payload["plan_status"] = "READY"
                stored_payload["cache_status"] = "hit"
                stored_payload["last_successful_at"] = _iso(stored_row.calculated_at)
                return stored_payload
            raise ResultPublishError("kunne ikke lagre planresultatet")
        except SQLAlchemyError as exc:
            self.db.rollback()
            raise ResultPublishError("kunne ikke lagre planresultatet") from exc
        except Exception as exc:
            self.db.rollback()
            raise ResultPublishError("kunne ikke lagre planresultatet") from exc
        payload = dict(payload)
        payload["plan_status"] = "READY"
        payload["cache_status"] = "computed"
        payload["last_successful_at"] = _iso(row.calculated_at)
        return payload
