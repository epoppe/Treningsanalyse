"""Lesing og publisering av dashboardsnapshots uten å blokkere lette kall."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Optional
from uuid import uuid4

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from ..database.models.dashboard_snapshot import DashboardSnapshot
from ..storage import DataStorage
from .coaching_job_runner import MAX_JOB_SECONDS, RUNNER
from .coaching_orchestrator import CoachingOrchestrator
from .dashboard_advice import explain_advice
from .dashboard_data_quality import dashboard_data_quality
from .dashboard_data_version import collect_versions
from .phase_timing import measure_phase
from .recommendation_ledger_service import RecommendationLedgerService
from .request_observability import mark_cache, mark_job
from .result_publish import ResultPublishError, StaleResultError, publish_missing_error
from .training_plan_store import TrainingPlanStore, sessions_in_plan_window


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(stamp: Optional[datetime]) -> Optional[str]:
    if stamp is None:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.isoformat()


class DashboardSnapshotService:
    def __init__(self, db: Session, storage: Optional[DataStorage] = None):
        self.db = db
        self.storage = storage

    def latest(self, day: date, mode: str = "preview") -> Optional[DashboardSnapshot]:
        return (
            self.db.query(DashboardSnapshot)
            .filter(
                DashboardSnapshot.as_of_date == day,
                DashboardSnapshot.calculation_mode == mode,
            )
            .order_by(DashboardSnapshot.calculated_at.desc(), DashboardSnapshot.generation.desc())
            .first()
        )

    def matching(self, day: date, mode: str, data_version: str) -> Optional[DashboardSnapshot]:
        return (
            self.db.query(DashboardSnapshot)
            .filter(
                DashboardSnapshot.as_of_date == day,
                DashboardSnapshot.calculation_mode == mode,
                DashboardSnapshot.data_version == data_version,
                DashboardSnapshot.status == "READY",
            )
            .order_by(DashboardSnapshot.calculated_at.desc())
            .first()
        )

    def matching_any_mode(self, day: date, data_version: str) -> Optional[DashboardSnapshot]:
        persist = self.matching(day, "persist", data_version)
        if persist is not None:
            return persist
        return self.matching(day, "preview", data_version)

    def light_week(self, day: date) -> Dict[str, Any]:
        week_start = day - timedelta(days=day.weekday())
        stored = TrainingPlanStore(self.db).get_plan_for_date(day)
        if not stored:
            return {
                "status": "MISSING",
                "week_start": week_start.isoformat(),
                "plan_id": None,
                "week_objective": None,
                "sessions": [],
            }
        stored_start = date.fromisoformat(str(stored.get("week_start") or week_start.isoformat()))
        return {
            "status": "READY",
            "plan_id": stored.get("plan_id") or stored.get("id"),
            "version": stored.get("version"),
            "week_start": stored_start.isoformat(),
            "week_objective": stored.get("week_objective"),
            "sessions": sessions_in_plan_window(stored_start, stored.get("sessions") or []),
        }

    def pending_payload(
        self,
        day: date,
        *,
        status: str,
        versions: Dict[str, str],
        previous: Optional[DashboardSnapshot] = None,
        job_id: Optional[str] = None,
        error_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        week = self.light_week(day)
        quality = None
        try:
            quality = dashboard_data_quality(self.db, day)
        except Exception:
            quality = None
        payload: Dict[str, Any] = {
            "as_of": day.isoformat(),
            "generated_at": None,
            "status": "pending" if status in {"MISSING", "REFRESHING", "QUEUED"} else status.lower(),
            "coaching_status": status,
            "cache_status": "miss" if previous is None else "stale",
            "data_version": versions["data_version"],
            "job_id": job_id,
            "weekly_plan": {
                "plan_id": week.get("plan_id"),
                "version": week.get("version"),
                "week_objective": week.get("week_objective"),
                "sessions": week.get("sessions") or [],
                "status": week.get("status"),
            },
            "data_quality_overview": quality,
            "last_successful_at": _iso(previous.calculated_at) if previous and previous.payload else None,
            "error": None,
        }
        if previous and previous.payload and status == "STALE":
            stale = dict(previous.payload)
            stale.update(
                {
                    "coaching_status": "STALE",
                    "cache_status": "stale",
                    "job_id": job_id,
                    "last_successful_at": _iso(previous.calculated_at),
                    "data_quality_overview": quality or stale.get("data_quality_overview"),
                    "weekly_plan": payload["weekly_plan"],
                }
            )
            return stale
        if previous and previous.payload and status in {"FAILED", "TIMEOUT"}:
            kept = dict(previous.payload)
            kept.update(
                {
                    "coaching_status": status,
                    "cache_status": "stale",
                    "job_id": job_id,
                    "last_successful_at": _iso(previous.calculated_at),
                    "data_quality_overview": quality or previous.payload.get("data_quality_overview"),
                    "weekly_plan": payload["weekly_plan"],
                    "result_as_of": (previous.payload or {}).get("as_of") or previous.as_of_date.isoformat(),
                    "result_data_version": previous.data_version,
                    "error": {
                        "code": "COACHING_TIMEOUT" if status == "TIMEOUT" else "COACHING_CALCULATION_FAILED",
                        "message": (
                            "Anbefalingen ble avbrutt etter tidsavbrudd. De øvrige treningsdataene er tilgjengelige."
                            if status == "TIMEOUT"
                            else "Kunne ikke oppdatere treningsanbefalingen. De øvrige treningsdataene er tilgjengelige."
                        ),
                        "retryable": True,
                        "last_successful_at": _iso(previous.calculated_at),
                    },
                }
            )
            return kept
        if error_type == "ResultNotPublished":
            payload["error"] = publish_missing_error()
            payload["coaching_status"] = status
            payload["status"] = "error"
        elif error_type:
            payload["error"] = {
                "code": "COACHING_TIMEOUT" if status == "TIMEOUT" else "COACHING_CALCULATION_FAILED",
                "message": (
                    "Anbefalingen ble avbrutt etter tidsavbrudd. De øvrige treningsdataene er tilgjengelige."
                    if status == "TIMEOUT"
                    else "Kunne ikke oppdatere treningsanbefalingen. De øvrige treningsdataene er tilgjengelige."
                ),
                "retryable": True,
                "last_successful_at": payload["last_successful_at"],
            }
            payload["coaching_status"] = status
            payload["status"] = "error"
        return payload

    def read_or_schedule(self, day: date, *, persist: bool = False) -> Dict[str, Any]:
        mode = "persist" if persist else "preview"
        versions = collect_versions(self.db)
        ready = self.matching_any_mode(day, versions["data_version"])
        if ready and ready.payload:
            mark_cache("hit")
            payload = dict(ready.payload)
            payload["coaching_status"] = "READY"
            payload["cache_status"] = "hit"
            payload["data_version"] = versions["data_version"]
            payload["last_successful_at"] = _iso(ready.calculated_at)
            payload["job_id"] = ready.job_id
            return payload

        previous = self.latest(day, "persist") or self.latest(day, mode)
        persist_key = self._job_key(day, persist=True, data_version=versions["data_version"])
        preview_key = self._job_key(day, persist=False, data_version=versions["data_version"])
        running_persist = RUNNER.get(persist_key)
        existing = running_persist if persist else (running_persist or RUNNER.get(preview_key))
        if existing and existing.status in {"PENDING", "RUNNING", "RETRYING"}:
            job = existing
        elif existing and existing.status in {"FAILED", "TIMEOUT"}:
            job = existing
        elif existing and existing.status == "COMPLETE":
            job = existing
        else:
            job = self.schedule(day, persist=persist, versions=versions)
        mark_job(job.job_id)
        unpublished = job.status == "COMPLETE"
        if unpublished:
            ready = self.matching_any_mode(day, versions["data_version"])
            if ready and ready.payload:
                mark_cache("hit")
                payload = dict(ready.payload)
                payload["coaching_status"] = "READY"
                payload["cache_status"] = "hit"
                payload["data_version"] = versions["data_version"]
                payload["last_successful_at"] = _iso(ready.calculated_at)
                payload["job_id"] = ready.job_id
                return payload
        if unpublished or job.status in {"FAILED", "TIMEOUT"}:
            mark_cache("failed")
            failed = self.pending_payload(
                day,
                status="FAILED" if unpublished or job.status == "FAILED" else "TIMEOUT",
                versions=versions,
                previous=previous,
                job_id=job.job_id,
                error_type="ResultNotPublished" if unpublished else job.error_type,
            )
            failed["next_retry_at"] = _iso(job.next_retry_at)
            failed["attempts"] = job.attempts
            return failed
        if previous and previous.status == "READY" and previous.payload:
            mark_cache("stale")
            stale = self.pending_payload(
                day,
                status="STALE",
                versions=versions,
                previous=previous,
                job_id=job.job_id,
            )
            stale["queue_wait_ms"] = job.queue_wait_ms
            return stale
        mark_cache("miss")
        pending = self.pending_payload(
            day,
            status="QUEUED" if job.status == "PENDING" else "REFRESHING",
            versions=versions,
            previous=previous,
            job_id=job.job_id,
        )
        pending["queue_wait_ms"] = job.queue_wait_ms
        return pending

    def status_only(self, day: date, *, persist: bool = False) -> Dict[str, Any]:
        versions = collect_versions(self.db)
        ready = self.matching_any_mode(day, versions["data_version"])
        if ready and ready.payload:
            return {
                "as_of": day.isoformat(),
                "coaching_status": "READY",
                "cache_status": "hit",
                "job_id": ready.job_id,
                "last_successful_at": _iso(ready.calculated_at),
                "data_version": versions["data_version"],
            }
        persist_key = self._job_key(day, persist=True, data_version=versions["data_version"])
        preview_key = self._job_key(day, persist=persist, data_version=versions["data_version"])
        job = RUNNER.get(persist_key) or RUNNER.get(preview_key)
        previous = self.latest(day, "persist") or self.latest(day, "preview")
        if job is None:
            return {
                "as_of": day.isoformat(),
                "coaching_status": "MISSING" if previous is None else "STALE",
                "cache_status": "miss" if previous is None else "stale",
                "job_id": None,
                "last_successful_at": _iso(previous.calculated_at) if previous else None,
                "data_version": versions["data_version"],
            }
        if job is not None and job.status == "COMPLETE":
            ready = self.matching_any_mode(day, versions["data_version"])
            if ready and ready.payload:
                return {
                    "as_of": day.isoformat(),
                    "coaching_status": "READY",
                    "cache_status": "hit",
                    "job_id": ready.job_id,
                    "last_successful_at": _iso(ready.calculated_at),
                    "data_version": versions["data_version"],
                }
            return {
                "as_of": day.isoformat(),
                "coaching_status": "FAILED",
                "cache_status": "stale" if previous and previous.payload else "miss",
                "job_id": job.job_id,
                "last_successful_at": _iso(previous.calculated_at) if previous and previous.payload else None,
                "data_version": versions["data_version"],
                "error_type": "ResultNotPublished",
                "error": publish_missing_error(),
            }
        status_map = {
            "PENDING": "QUEUED",
            "RUNNING": "REFRESHING",
            "RETRYING": "REFRESHING",
            "FAILED": "FAILED",
            "TIMEOUT": "TIMEOUT",
            "COMPLETE": "FAILED",
            "CANCELLED": "MISSING",
        }
        return {
            "as_of": day.isoformat(),
            "coaching_status": status_map.get(job.status, job.status),
            "cache_status": "stale" if previous and previous.payload else "miss",
            "job_id": job.job_id,
            "last_successful_at": _iso(previous.calculated_at) if previous and previous.payload else None,
            "data_version": versions["data_version"],
            "error_type": job.error_type,
            "attempts": job.attempts,
            "next_retry_at": _iso(job.next_retry_at),
            "queue_wait_ms": job.queue_wait_ms,
            "compute_ms": job.compute_ms,
        }

    def retry(self, day: date, *, persist: bool = False) -> Dict[str, Any]:
        versions = collect_versions(self.db)
        key = self._job_key(day, persist=persist, data_version=versions["data_version"])
        job = RUNNER.retry(key)
        if job is None:
            job = self.schedule(day, persist=persist, versions=versions, force=True)
        return self.status_only(day, persist=persist)

    def wait_for_result(self, day: date, *, persist: bool) -> Dict[str, Any]:
        versions = collect_versions(self.db)
        ready = self.matching_any_mode(day, versions["data_version"]) if not persist else self.matching(day, "persist", versions["data_version"])
        if ready and ready.payload:
            mark_cache("hit")
            payload = dict(ready.payload)
            payload["coaching_status"] = "READY"
            payload["cache_status"] = "hit"
            payload["data_version"] = versions["data_version"]
            payload["last_successful_at"] = _iso(ready.calculated_at)
            payload["job_id"] = ready.job_id
            return payload
        job = self.schedule(day, persist=persist, versions=versions)
        mark_job(job.job_id)
        finished = RUNNER.wait(job, timeout=MAX_JOB_SECONDS)
        if finished.status == "COMPLETE":
            stored = self.matching(day, "persist" if persist else "preview", versions["data_version"])
            if stored is None and not persist:
                stored = self.matching_any_mode(day, versions["data_version"])
            if stored and stored.payload:
                payload = dict(stored.payload)
                payload["coaching_status"] = "READY"
                payload["cache_status"] = "computed"
                payload["job_id"] = finished.job_id
                payload["last_successful_at"] = _iso(stored.calculated_at)
                return payload
            raise RuntimeError("ResultNotPublished")
        if finished.status in {"FAILED", "TIMEOUT"}:
            raise RuntimeError(finished.error_type or "CoachingJobFailed")
        return self.read_or_schedule(day, persist=persist)

    def _job_key(self, day: date, *, persist: bool, data_version: str) -> str:
        mode = "persist" if persist else "preview"
        return f"{day.isoformat()}|{mode}|{data_version}"

    def schedule(
        self,
        day: date,
        *,
        persist: bool,
        versions: Optional[Dict[str, str]] = None,
        force: bool = False,
    ):
        versions = versions or collect_versions(self.db)
        persist_ready = self.matching(day, "persist", versions["data_version"])
        if not persist and persist_ready and persist_ready.payload:
            key = self._job_key(day, persist=True, data_version=versions["data_version"])
            existing = RUNNER.get(key)
            if existing:
                return existing
        mode = "persist" if persist else "preview"
        key = self._job_key(day, persist=persist, data_version=versions["data_version"])
        family = f"{day.isoformat()}|{mode}"
        spec = {
            "kind": "coaching",
            "day": day.isoformat(),
            "persist": persist,
            "versions": versions,
        }
        return RUNNER.submit(key, spec=spec, family=family, force=force)

    def compute_today_payload(self, day: date, *, persist: bool) -> Dict[str, Any]:
        with measure_phase("coaching"):
            brief = CoachingOrchestrator(self.db, self.storage).training_decision_brief(
                day, persist=persist, detail="standard",
            )
        from .today_payload import compose_today_payload

        with measure_phase("compose_today_payload"):
            payload = compose_today_payload(brief)
        with measure_phase("dashboard_data_quality"):
            quality = dashboard_data_quality(self.db, day)
        from .dashboard_health_basis import morning_health_basis

        basis = morning_health_basis(self.db, day)
        quality = {**quality, "health_basis": basis}
        payload["data_quality_overview"] = quality
        payload["health_basis"] = basis
        if brief.get("status") == "ok":
            previous = RecommendationLedgerService(self.db).get_latest_active_recommendation(
                as_of_date=day - timedelta(days=1),
            )
            with measure_phase("explain_advice"):
                payload["decision_explanation"] = {
                    **(brief.get("decision_explanation") or {}),
                    "advice": explain_advice(brief, quality, previous),
                }
        return payload

    def compute_and_store(
        self,
        day: date,
        *,
        persist: bool,
        versions: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        versions = versions or collect_versions(self.db)
        mode = "persist" if persist else "preview"
        existing = self.matching(day, mode, versions["data_version"])
        if existing and existing.payload:
            return dict(existing.payload)
        payload = self.compute_today_payload(day, persist=persist)
        current_versions = collect_versions(self.db)
        if current_versions["data_version"] != versions["data_version"]:
            raise StaleResultError("datagrunnlaget endret seg før publisering")
        latest = self.latest(day, mode)
        generation = 1 if latest is None else int(latest.generation or 0) + 1
        newer = (
            self.db.query(DashboardSnapshot)
            .filter(
                DashboardSnapshot.as_of_date == day,
                DashboardSnapshot.calculation_mode == mode,
                DashboardSnapshot.status == "READY",
                DashboardSnapshot.data_version != versions["data_version"],
                DashboardSnapshot.calculated_at >= _now() - timedelta(minutes=20),
            )
            .order_by(DashboardSnapshot.generation.desc())
            .first()
        )
        if newer is not None and int(newer.generation or 0) >= generation and newer.data_version == current_versions["data_version"]:
            return dict(newer.payload or payload)
        if latest is not None and latest.status == "READY":
            latest.status = "STALE"
        row = DashboardSnapshot(
            snapshot_id=uuid4().hex[:16],
            profile_id="local",
            as_of_date=day,
            calculated_at=_now(),
            data_version=versions["data_version"],
            activity_version=versions["activity_version"],
            health_version=versions["health_version"],
            goal_version=versions["goal_version"],
            plan_version=versions["plan_version"],
            model_version=versions["model_version"],
            algorithm_version=versions["algorithm_version"],
            calculation_mode=mode,
            quality_status=((payload.get("data_quality_overview") or {}).get("derived") or {}).get("status"),
            payload=payload,
            status="READY",
            generation=generation,
        )
        try:
            self.db.add(row)
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            stored = self.matching(day, mode, versions["data_version"])
            if stored and stored.payload:
                payload = dict(stored.payload)
                payload["coaching_status"] = "READY"
                payload["cache_status"] = "hit"
                payload["last_successful_at"] = _iso(stored.calculated_at)
                return payload
            raise ResultPublishError("kunne ikke lagre dashboardsnapshot")
        except SQLAlchemyError as exc:
            self.db.rollback()
            raise ResultPublishError("kunne ikke lagre dashboardsnapshot") from exc
        except Exception as exc:
            self.db.rollback()
            raise ResultPublishError("kunne ikke lagre dashboardsnapshot") from exc
        payload = dict(payload)
        payload["coaching_status"] = "READY"
        payload["cache_status"] = "computed"
        payload["last_successful_at"] = _iso(row.calculated_at)
        return payload
