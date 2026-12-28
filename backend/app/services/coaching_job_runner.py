"""Begrenset single-flight-kjører for coaching- og analysejobber.

Produksjonsjobber kjører i isolert prosess slik at tidsavbrudd faktisk stopper
arbeidet. Tester kan fortsatt sende en lokal worker-callable.
"""

from __future__ import annotations

import logging
import multiprocessing
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from time import perf_counter, sleep
from typing import Any, Callable, Dict, Optional
from uuid import uuid4

logger = logging.getLogger(__name__)

MAX_JOB_SECONDS = 15 * 60
MAX_QUEUE = 8
MAX_AUTO_ATTEMPTS = 2
RETRY_BACKOFF_SECONDS = (2.0, 8.0)
TERMINAL_STATUSES = {"COMPLETE", "FAILED", "TIMEOUT", "CANCELLED"}
ACTIVE_STATUSES = {"PENDING", "RUNNING", "RETRYING"}
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="coaching-job")
_CTX = multiprocessing.get_context("spawn")


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class CoachingJob:
    job_id: str
    key: str
    status: str = "PENDING"
    created_at: datetime = field(default_factory=_now)
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    error_type: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    generation: int = 1
    attempts: int = 1
    family: Optional[str] = None
    spec: Optional[Dict[str, Any]] = None
    queue_wait_ms: Optional[float] = None
    compute_ms: Optional[float] = None
    next_retry_at: Optional[datetime] = None
    auto_retry: bool = True


class CoachingJobRunner:
    def __init__(self, *, max_job_seconds: float = MAX_JOB_SECONDS, max_queue: int = MAX_QUEUE) -> None:
        self._lock = threading.Lock()
        self._jobs: Dict[str, CoachingJob] = {}
        self._latest_generation: Dict[str, int] = {}
        self._processes: Dict[str, multiprocessing.Process] = {}
        self.max_job_seconds = max_job_seconds
        self.max_queue = max_queue

    def get(self, key: str) -> Optional[CoachingJob]:
        with self._lock:
            return self._jobs.get(key)

    def queued_count(self) -> int:
        with self._lock:
            return sum(1 for job in self._jobs.values() if job.status in ACTIVE_STATUSES)

    def submit(
        self,
        key: str,
        worker: Optional[Callable[[], Dict[str, Any]]] = None,
        *,
        spec: Optional[Dict[str, Any]] = None,
        family: Optional[str] = None,
        auto_retry: bool = True,
        force: bool = False,
    ) -> CoachingJob:
        if worker is None and spec is None:
            raise ValueError("jobben trenger worker eller spec")
        with self._lock:
            existing = self._jobs.get(key)
            if existing and existing.status in ACTIVE_STATUSES:
                if not (force and existing.status == "RETRYING"):
                    return existing
            if existing and existing.status in {"FAILED", "TIMEOUT"} and not force:
                return existing
            if family:
                self._cancel_stale_pending_locked(family, keep_key=key)
            active = sum(1 for job in self._jobs.values() if job.status in ACTIVE_STATUSES)
            if active >= self.max_queue and (existing is None or existing.status not in ACTIVE_STATUSES):
                rejected = CoachingJob(
                    job_id=uuid4().hex[:16],
                    key=key,
                    status="FAILED",
                    error_type="QueueFull",
                    finished_at=_now(),
                    family=family,
                    spec=spec,
                    auto_retry=False,
                )
                self._jobs[key] = rejected
                return rejected
            generation = self._latest_generation.get(key, 0) + 1
            self._latest_generation[key] = generation
            if existing is None or (force and existing.status in {"FAILED", "TIMEOUT", "CANCELLED", "COMPLETE"}):
                attempts = 1
            else:
                attempts = int(existing.attempts or 0) + 1
            job = CoachingJob(
                job_id=uuid4().hex[:16],
                key=key,
                generation=generation,
                attempts=attempts,
                family=family,
                spec=spec,
                auto_retry=auto_retry,
            )
            self._jobs[key] = job

        if spec is not None:
            thread = threading.Thread(
                target=self._run_process_job,
                args=(job, spec),
                name=f"job-watch-{job.job_id}",
                daemon=True,
            )
            thread.start()
        else:
            _EXECUTOR.submit(self._run_thread_job, job, worker)
        return job

    def retry(self, key: str) -> Optional[CoachingJob]:
        with self._lock:
            existing = self._jobs.get(key)
            if existing is None:
                return None
            spec = existing.spec
            family = existing.family
            worker_needed = spec is None
        if worker_needed:
            return existing
        return self.submit(key, spec=spec, family=family, force=True)

    def wait(self, job: CoachingJob, timeout: float = MAX_JOB_SECONDS) -> CoachingJob:
        deadline = perf_counter() + timeout
        current = job
        while perf_counter() < deadline:
            latest = self.get(job.key)
            if latest is not None:
                current = latest
            if current.job_id != job.job_id:
                return current
            if current.status in TERMINAL_STATUSES:
                return current
            sleep(0.05)
        return current

    def reset_for_tests(self) -> None:
        with self._lock:
            processes = list(self._processes.values())
            self._jobs.clear()
            self._latest_generation.clear()
            self._processes.clear()
        for proc in processes:
            if proc.is_alive():
                proc.kill()
                proc.join(2)

    def _cancel_stale_pending_locked(self, family: str, *, keep_key: str) -> None:
        for key, job in list(self._jobs.items()):
            if key == keep_key or job.family != family:
                continue
            if job.status == "PENDING":
                job.status = "CANCELLED"
                job.finished_at = _now()
                job.error_type = "Superseded"

    def _mark_running(self, job: CoachingJob) -> bool:
        with self._lock:
            current = self._jobs.get(job.key)
            if current is None or current.job_id != job.job_id:
                return False
            if current.status == "CANCELLED":
                return False
            current.status = "RUNNING"
            current.started_at = _now()
            current.queue_wait_ms = (current.started_at - current.created_at).total_seconds() * 1000
            return True

    def _finish(
        self,
        job: CoachingJob,
        *,
        status: str,
        result: Optional[Dict[str, Any]] = None,
        error_type: Optional[str] = None,
        compute_ms: Optional[float] = None,
    ) -> None:
        with self._lock:
            current = self._jobs.get(job.key)
            if current is None or current.job_id != job.job_id:
                return
            if current.generation != self._latest_generation.get(job.key):
                current.status = "CANCELLED"
                current.finished_at = _now()
                current.result = None
                return
            if current.status == "CANCELLED":
                current.result = None
                return
            should_retry = (
                status in {"FAILED", "TIMEOUT"}
                and current.auto_retry
                and current.attempts < MAX_AUTO_ATTEMPTS
                and current.spec is not None
            )
            delay = 0.0
            if should_retry:
                delay = RETRY_BACKOFF_SECONDS[min(current.attempts - 1, len(RETRY_BACKOFF_SECONDS) - 1)]
                current.status = "RETRYING"
                current.next_retry_at = _now() + timedelta(seconds=delay)
            else:
                current.status = status
            current.result = result if status == "COMPLETE" else None
            current.error_type = error_type
            current.finished_at = _now()
            current.compute_ms = compute_ms
        if should_retry:
            timer = threading.Timer(delay, self._auto_retry, args=(job.key, job.job_id))
            timer.daemon = True
            timer.start()

    def _auto_retry(self, key: str, previous_job_id: str) -> None:
        with self._lock:
            current = self._jobs.get(key)
            if current is None or current.job_id != previous_job_id:
                return
            if current.status != "RETRYING":
                return
            spec = current.spec
            family = current.family
        if spec is None:
            return
        self.submit(key, spec=spec, family=family, force=True)

    def _run_thread_job(self, job: CoachingJob, worker: Callable[[], Dict[str, Any]]) -> None:
        if not self._mark_running(job):
            return
        started = perf_counter()
        try:
            result = worker()
            elapsed = perf_counter() - started
            if elapsed > self.max_job_seconds:
                self._finish(job, status="TIMEOUT", error_type="JobTimeout", compute_ms=elapsed * 1000)
            else:
                self._finish(job, status="COMPLETE", result=result, compute_ms=elapsed * 1000)
        except Exception as exc:
            logger.exception("Bakgrunnsjobb feilet type=%s", type(exc).__name__)
            self._finish(
                job,
                status="FAILED",
                error_type=type(exc).__name__,
                compute_ms=(perf_counter() - started) * 1000,
            )

    def _run_process_job(self, job: CoachingJob, spec: Dict[str, Any]) -> None:
        from .background_job_worker import process_entry

        if not self._mark_running(job):
            return
        started = perf_counter()
        parent_conn, child_conn = _CTX.Pipe(duplex=False)
        proc = _CTX.Process(target=process_entry, args=(spec, child_conn), daemon=True)
        with self._lock:
            self._processes[job.job_id] = proc
        payload = None
        try:
            proc.start()
            child_conn.close()
            deadline = started + self.max_job_seconds
            while True:
                remaining = deadline - perf_counter()
                if remaining <= 0:
                    if proc.is_alive():
                        proc.kill()
                        proc.join(5)
                    self._finish(
                        job,
                        status="TIMEOUT",
                        error_type="JobTimeout",
                        compute_ms=(perf_counter() - started) * 1000,
                    )
                    return
                try:
                    if parent_conn.poll(0.1):
                        payload = parent_conn.recv()
                        break
                except (BrokenPipeError, EOFError, OSError):
                    payload = None
                    break
                if not proc.is_alive():
                    break
            if proc.is_alive():
                proc.join(2)
            if proc.is_alive():
                proc.kill()
                proc.join(5)
            if payload is None:
                try:
                    if parent_conn.poll(1):
                        payload = parent_conn.recv()
                except (BrokenPipeError, EOFError, OSError):
                    payload = None
            elapsed_ms = (perf_counter() - started) * 1000
            if proc.exitcode not in {0, None} and not payload:
                self._finish(job, status="FAILED", error_type="WorkerCrash", compute_ms=elapsed_ms)
                return
            if not isinstance(payload, dict) or not payload.get("ok"):
                self._finish(
                    job,
                    status="FAILED",
                    error_type=(payload or {}).get("error_type") or "WorkerFailed",
                    compute_ms=elapsed_ms,
                )
                return
            self._finish(job, status="COMPLETE", result=payload.get("result"), compute_ms=elapsed_ms)
        except Exception as exc:
            logger.exception("Isolert jobb feilet type=%s", type(exc).__name__)
            if proc.is_alive():
                proc.kill()
                proc.join(5)
            self._finish(
                job,
                status="FAILED",
                error_type=type(exc).__name__,
                compute_ms=(perf_counter() - started) * 1000,
            )
        finally:
            with self._lock:
                self._processes.pop(job.job_id, None)
            try:
                parent_conn.close()
            except Exception:
                pass
            try:
                proc.close()
            except Exception:
                pass


RUNNER = CoachingJobRunner()
