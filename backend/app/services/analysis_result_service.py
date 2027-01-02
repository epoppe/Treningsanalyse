"""Lesing og lagring av kostbare analyseresultater."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, Optional
from uuid import uuid4

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from ..database.models.analysis_result_snapshot import AnalysisResultSnapshot
from ..storage import DataStorage
from .analysis_compute import (
    ANALYSIS_ALGORITHM_VERSION,
    compute_development_payload,
    compute_highlights_payload,
    development_cache_key,
    highlights_cache_key,
    resolve_range,
)
from .coaching_job_runner import RUNNER
from .dashboard_data_version import MODEL_VERSION, collect_versions
from .result_publish import ResultPublishError, StaleResultError, publish_missing_error

MAX_STORED_PER_KIND = 40


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(stamp: Optional[datetime]) -> Optional[str]:
    if stamp is None:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.isoformat()


class AnalysisResultService:
    def __init__(self, db: Session, storage: Optional[DataStorage] = None):
        self.db = db
        self.storage = storage

    def matching(self, kind: str, cache_key: str, data_version: str) -> Optional[AnalysisResultSnapshot]:
        return (
            self.db.query(AnalysisResultSnapshot)
            .filter(
                AnalysisResultSnapshot.kind == kind,
                AnalysisResultSnapshot.cache_key == cache_key,
                AnalysisResultSnapshot.data_version == data_version,
                AnalysisResultSnapshot.status == "READY",
            )
            .order_by(AnalysisResultSnapshot.calculated_at.desc())
            .first()
        )

    def latest(self, kind: str, cache_key: str) -> Optional[AnalysisResultSnapshot]:
        return (
            self.db.query(AnalysisResultSnapshot)
            .filter(
                AnalysisResultSnapshot.kind == kind,
                AnalysisResultSnapshot.cache_key == cache_key,
            )
            .order_by(AnalysisResultSnapshot.calculated_at.desc(), AnalysisResultSnapshot.generation.desc())
            .first()
        )

    def read_or_schedule(
        self,
        *,
        kind: str,
        cache_key: str,
        spec: Dict[str, Any],
        wait: bool = False,
        retry: bool = False,
    ) -> Dict[str, Any]:
        versions = collect_versions(self.db)
        ready = self.matching(kind, cache_key, versions["data_version"])
        if ready and isinstance(ready.payload, dict):
            payload = dict(ready.payload)
            payload["analysis_status"] = "READY"
            payload["cache_status"] = "hit"
            payload["data_version"] = versions["data_version"]
            payload["last_successful_at"] = _iso(ready.calculated_at)
            payload["job_id"] = ready.job_id
            return payload

        previous = self.latest(kind, cache_key)
        job_key = f"{kind}|{cache_key}|{versions['data_version']}"
        family = f"{kind}|{cache_key}"
        job = RUNNER.get(job_key)
        if retry:
            job = RUNNER.submit(
                job_key,
                spec={**spec, "kind": "analysis", "versions": versions, "cache_key": cache_key, "result_kind": kind},
                family=family,
                force=True,
            )
        elif job is None or job.status in {"CANCELLED"}:
            job = RUNNER.submit(
                job_key,
                spec={**spec, "kind": "analysis", "versions": versions, "cache_key": cache_key, "result_kind": kind},
                family=family,
            )
        elif job.status in {"FAILED", "TIMEOUT"}:
            pass
        elif job.status not in {"PENDING", "RUNNING", "RETRYING", "COMPLETE"}:
            job = RUNNER.submit(
                job_key,
                spec={**spec, "kind": "analysis", "versions": versions, "cache_key": cache_key, "result_kind": kind},
                family=family,
            )

        if wait and job.status in {"PENDING", "RUNNING", "RETRYING"}:
            RUNNER.wait(job)
            job = RUNNER.get(job_key) or job
            ready = self.matching(kind, cache_key, versions["data_version"])
            if ready and isinstance(ready.payload, dict):
                payload = dict(ready.payload)
                payload["analysis_status"] = "READY"
                payload["cache_status"] = "computed"
                payload["data_version"] = versions["data_version"]
                payload["last_successful_at"] = _iso(ready.calculated_at)
                payload["job_id"] = ready.job_id or job.job_id
                return payload

        if job.status == "COMPLETE":
            ready = self.matching(kind, cache_key, versions["data_version"])
            if ready and ready.payload:
                payload = dict(ready.payload)
                payload["analysis_status"] = "READY"
                payload["cache_status"] = "hit"
                payload["last_successful_at"] = _iso(ready.calculated_at)
                payload["job_id"] = job.job_id
                return payload
            job.error_type = job.error_type or "ResultNotPublished"

        status = {
            "PENDING": "QUEUED",
            "RUNNING": "REFRESHING",
            "RETRYING": "REFRESHING",
            "FAILED": "FAILED",
            "TIMEOUT": "TIMEOUT",
            "CANCELLED": "MISSING",
            "COMPLETE": "FAILED",
        }.get(job.status, "REFRESHING")
        if previous and previous.payload and status in {"QUEUED", "REFRESHING", "FAILED", "TIMEOUT"}:
            stale = dict(previous.payload)
            stale.update(
                {
                    "analysis_status": "STALE" if status in {"QUEUED", "REFRESHING"} else status,
                    "cache_status": "stale",
                    "job_id": job.job_id,
                    "last_successful_at": _iso(previous.calculated_at),
                    "data_version": versions["data_version"],
                    "error": self._error_payload(job) if status in {"FAILED", "TIMEOUT"} else None,
                    "result_data_version": previous.data_version,
                }
            )
            return stale
        return {
            "status": "pending" if status in {"QUEUED", "REFRESHING", "MISSING"} else status.lower(),
            "analysis_status": status if previous is None else ("STALE" if status in {"QUEUED", "REFRESHING"} else status),
            "cache_status": "miss" if previous is None else "stale",
            "job_id": job.job_id,
            "data_version": versions["data_version"],
            "last_successful_at": _iso(previous.calculated_at) if previous and previous.payload else None,
            "domains": [],
            "highlights": [],
            "error": self._error_payload(job) if status in {"FAILED", "TIMEOUT"} else None,
            "period": spec.get("period"),
            "date": spec.get("end_date") or date.today().isoformat(),
        }

    def status_only(self, *, kind: str, cache_key: str) -> Dict[str, Any]:
        versions = collect_versions(self.db)
        ready = self.matching(kind, cache_key, versions["data_version"])
        if ready and ready.payload:
            return {
                "analysis_status": "READY",
                "cache_status": "hit",
                "job_id": ready.job_id,
                "last_successful_at": _iso(ready.calculated_at),
                "data_version": versions["data_version"],
            }
        job = RUNNER.get(f"{kind}|{cache_key}|{versions['data_version']}")
        previous = self.latest(kind, cache_key)
        if job is not None and job.status == "COMPLETE":
            ready = self.matching(kind, cache_key, versions["data_version"])
            if ready and ready.payload:
                return {
                    "analysis_status": "READY",
                    "cache_status": "hit",
                    "job_id": ready.job_id,
                    "last_successful_at": _iso(ready.calculated_at),
                    "data_version": versions["data_version"],
                }
            return {
                "analysis_status": "FAILED",
                "cache_status": "stale" if previous else "miss",
                "job_id": job.job_id,
                "last_successful_at": _iso(previous.calculated_at) if previous else None,
                "data_version": versions["data_version"],
                "error_type": "ResultNotPublished",
                "error": publish_missing_error(),
            }
        if job is None:
            return {
                "analysis_status": "MISSING" if previous is None else "STALE",
                "cache_status": "miss" if previous is None else "stale",
                "job_id": None,
                "last_successful_at": _iso(previous.calculated_at) if previous else None,
                "data_version": versions["data_version"],
            }
        return {
            "analysis_status": job.status,
            "cache_status": "stale" if previous else "miss",
            "job_id": job.job_id,
            "last_successful_at": _iso(previous.calculated_at) if previous else None,
            "data_version": versions["data_version"],
            "error_type": job.error_type,
            "next_retry_at": _iso(job.next_retry_at),
        }

    def compute_and_store(self, spec: Dict[str, Any]) -> Dict[str, Any]:
        versions = spec.get("versions") or collect_versions(self.db)
        kind = spec.get("result_kind") or spec.get("analysis_kind")
        cache_key = spec["cache_key"]
        existing = self.matching(kind, cache_key, versions["data_version"])
        if existing and isinstance(getattr(existing, "payload", None), dict):
            return dict(existing.payload)
        if kind == "development":
            payload = compute_development_payload(
                self.db,
                self.storage,
                period=spec.get("period") or "90d",
                end_date=date.fromisoformat(spec["end_date"]) if spec.get("end_date") else None,
                start_date=date.fromisoformat(spec["start_date"]) if spec.get("start_date") else None,
                multi_horizon=bool(spec.get("multi_horizon")),
            )
        elif kind == "highlights":
            payload = compute_highlights_payload(
                self.db,
                self.storage,
                period=spec.get("period") or "1y",
                end_date=date.fromisoformat(spec["end_date"]) if spec.get("end_date") else None,
            )
        else:
            raise ValueError(f"ukjent analyse: {kind}")
        current = collect_versions(self.db)
        if current["data_version"] != versions["data_version"]:
            raise StaleResultError("datagrunnlaget endret seg før publisering")
        latest = self.latest(kind, cache_key)
        previous_snapshot = latest
        generation = 1 if latest is None else int(getattr(latest, "generation", 0) or 0) + 1
        if latest is not None and getattr(latest, "status", None) == "READY":
            latest.status = "STALE"
        start, end, _days = resolve_range(
            spec.get("period") or "90d",
            end_date=date.fromisoformat(spec["end_date"]) if spec.get("end_date") else None,
            start_date=date.fromisoformat(spec["start_date"]) if spec.get("start_date") else None,
        )
        row = AnalysisResultSnapshot(
            snapshot_id=uuid4().hex[:16],
            kind=kind,
            cache_key=cache_key,
            period=spec.get("period"),
            start_date=start,
            end_date=end,
            params={
                "multi_horizon": spec.get("multi_horizon"),
                "explicit_range": bool(spec.get("start_date")),
            },
            calculated_at=_now(),
            data_version=versions["data_version"],
            algorithm_version=ANALYSIS_ALGORITHM_VERSION,
            model_version=MODEL_VERSION,
            payload=payload,
            status="READY",
            generation=generation,
        )
        try:
            self.db.add(row)
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            stored_row = self.matching(kind, cache_key, versions["data_version"])
            if stored_row and isinstance(stored_row.payload, dict):
                stored = dict(stored_row.payload)
                stored["analysis_status"] = "READY"
                stored["cache_status"] = "hit"
                stored["last_successful_at"] = _iso(stored_row.calculated_at)
                return stored
            raise ResultPublishError("kunne ikke lagre analyseresultatet")
        except SQLAlchemyError as exc:
            self.db.rollback()
            raise ResultPublishError("kunne ikke lagre analyseresultatet") from exc
        except Exception as exc:
            self.db.rollback()
            raise ResultPublishError("kunne ikke lagre analyseresultatet") from exc
        try:
            self._trim(kind)
        except Exception:
            self.db.rollback()
        if kind == "development" and previous_snapshot is not None and isinstance(previous_snapshot.payload, dict):
            try:
                from .change_explanation_service import development_headline, publish_change

                before = development_headline(previous_snapshot.payload)
                after = development_headline(payload)
                publish_change(
                    self.db,
                    result_type="form_development",
                    result_id=cache_key,
                    idempotency_key=f"development:{cache_key}:{previous_snapshot.snapshot_id}:{row.snapshot_id}",
                    previous_version=previous_snapshot.data_version,
                    new_version=row.data_version,
                    previous_value=before.get("value"),
                    new_value=after.get("value"),
                    previous_text=before.get("label"),
                    new_text=after.get("label"),
                    unit=after.get("unit") or before.get("unit"),
                    period=spec.get("period"),
                    previous_period=previous_snapshot.period,
                    analysis_start=start,
                    analysis_end=end,
                    as_of=end,
                    calculated_at=row.calculated_at,
                    previous_calculated_at=previous_snapshot.calculated_at,
                    previous_algorithm=previous_snapshot.algorithm_version,
                    new_algorithm=row.algorithm_version,
                    previous_model=previous_snapshot.model_version,
                    new_model=row.model_version,
                    generation=generation,
                    latest_generation=int(getattr(self.latest(kind, cache_key), "generation", generation) or generation),
                    commit=True,
                )
            except Exception:
                self.db.rollback()
        stored = dict(payload)
        stored["analysis_status"] = "READY"
        stored["cache_status"] = "computed"
        stored["last_successful_at"] = _iso(row.calculated_at)
        stored["job_id"] = row.job_id
        return stored

    def _trim(self, kind: str) -> None:
        rows = (
            self.db.query(AnalysisResultSnapshot)
            .filter(AnalysisResultSnapshot.kind == kind)
            .order_by(AnalysisResultSnapshot.calculated_at.desc())
            .all()
        )
        for row in rows[MAX_STORED_PER_KIND:]:
            self.db.delete(row)
        if len(rows) > MAX_STORED_PER_KIND:
            self.db.commit()

    @staticmethod
    def _error_payload(job) -> Dict[str, Any]:
        if job.error_type == "ResultNotPublished" or job.status == "COMPLETE":
            return publish_missing_error()
        timeout = job.status == "TIMEOUT" or job.error_type == "JobTimeout"
        return {
            "code": "ANALYSIS_TIMEOUT" if timeout else "ANALYSIS_CALCULATION_FAILED",
            "message": (
                "Analysen ble avbrutt etter tidsavbrudd. Øvrige data er fortsatt tilgjengelige."
                if timeout
                else "Kunne ikke oppdatere analysen. Øvrige data er fortsatt tilgjengelige."
            ),
            "retryable": True,
        }


def development_request_spec(
    *,
    period: str,
    end_date: Optional[date],
    start_date: Optional[date],
    multi_horizon: bool,
) -> Dict[str, Any]:
    start, end, _days = resolve_range(period, end_date=end_date, start_date=start_date)
    explicit = start_date is not None
    cache_key = development_cache_key(
        period=period,
        start=start,
        end=end,
        multi_horizon=multi_horizon,
        explicit_range=explicit,
    )
    return {
        "cache_key": cache_key,
        "period": period,
        "end_date": end.isoformat(),
        "start_date": start.isoformat() if explicit else None,
        "multi_horizon": multi_horizon,
        "result_kind": "development",
    }


def highlights_request_spec(*, period: str, end_date: Optional[date]) -> Dict[str, Any]:
    end = end_date or date.today()
    cache_key = highlights_cache_key(period=period, end=end)
    return {
        "cache_key": cache_key,
        "period": period,
        "end_date": end.isoformat(),
        "result_kind": "highlights",
    }
