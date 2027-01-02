"""Begrenset single-flight-kjører for coaching- og analysejobber.

Produksjonsjobber kjører i isolert prosess slik at tidsavbrudd faktisk stopper
arbeidet. Ventende jobber starter ikke prosess før det er ledig kapasitet.
Tester kan fortsatt sende en lokal worker-callable.
"""

from __future__ import annotations

import logging
import multiprocessing
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from time import perf_counter, sleep
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4

logger = logging.getLogger(__name__)

MAX_JOB_SECONDS = 15 * 60
MAX_RUNNING = 1
MAX_PENDING = 8
MAX_QUEUE = MAX_PENDING
MAX_AUTO_ATTEMPTS = 2
RETRY_BACKOFF_SECONDS = (2.0, 8.0)
TERMINAL_STATUSES = {"COMPLETE", "FAILED", "TIMEOUT", "CANCELLED"}
ACTIVE_STATUSES = {"PENDING", "RUNNING", "RETRYING"}
FAILURE_HOLD_SECONDS = 15 * 60
TERMINAL_KEEP = 24
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="coaching-job")
_CTX = multiprocessing.get_context("spawn")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _configured_limits() -> tuple[int, int]:
    try:
        from ..config import settings

        return int(settings.COACHING_MAX_RUNNING), int(settings.COACHING_MAX_PENDING)
    except Exception:
        return MAX_RUNNING, MAX_PENDING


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
    def __init__(
        self,
        *,
        max_job_seconds: float = MAX_JOB_SECONDS,
        max_queue: Optional[int] = None,
        max_running: Optional[int] = None,
        max_pending: Optional[int] = None,
    ) -> None:
        configured_running, configured_pending = _configured_limits()
        self._lock = threading.Lock()
        self._jobs: Dict[str, CoachingJob] = {}
        self._latest_generation: Dict[str, int] = {}
        self._processes: Dict[str, multiprocessing.Process] = {}
        self._workers: Dict[str, Callable[[], Dict[str, Any]]] = {}
        self._watchers: Dict[str, threading.Thread] = {}
        self._retry_timers: Dict[str, threading.Timer] = {}
        self.max_job_seconds = max_job_seconds
        self.max_running = max_running if max_running is not None else configured_running
        pending_limit = max_pending if max_pending is not None else (max_queue if max_queue is not None else configured_pending)
        self.max_pending = pending_limit
        self.max_queue = pending_limit
        self._stopping = False

    def get(self, key: str) -> Optional[CoachingJob]:
        with self._lock:
            self._prune_locked()
            return self._jobs.get(key)

    def queued_count(self) -> int:
        with self._lock:
            return sum(1 for job in self._jobs.values() if job.status in ACTIVE_STATUSES)

    def pending_count(self) -> int:
        with self._lock:
            return sum(1 for job in self._jobs.values() if job.status == "PENDING")

    def running_count(self) -> int:
        with self._lock:
            return sum(1 for job in self._jobs.values() if job.status == "RUNNING")

    def running_process_count(self) -> int:
        with self._lock:
            return sum(1 for proc in self._processes.values() if proc.is_alive())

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
            if self._stopping:
                rejected = CoachingJob(
                    job_id=uuid4().hex[:16],
                    key=key,
                    status="FAILED",
                    error_type="RunnerStopped",
                    finished_at=_now(),
                    family=family,
                    spec=spec,
                    auto_retry=False,
                )
                self._jobs[key] = rejected
                return rejected
            self._prune_locked()
            existing = self._jobs.get(key)
            if existing and existing.status in ACTIVE_STATUSES:
                if not (force and existing.status == "RETRYING"):
                    return existing
            if existing and existing.status in {"FAILED", "TIMEOUT"} and not force:
                return existing
            if family:
                self._cancel_stale_waiting_locked(family, keep_key=key)
            waiting = sum(1 for job in self._jobs.values() if job.status == "PENDING")
            running = sum(1 for job in self._jobs.values() if job.status == "RUNNING")
            replacing_active = existing is not None and existing.status in ACTIVE_STATUSES
            if (
                not replacing_active
                and running >= self.max_running
                and waiting >= self.max_pending
            ):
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
            if worker is not None:
                self._workers[job.job_id] = worker
            self._start_ready_locked()
            return job

    def retry(self, key: str) -> Optional[CoachingJob]:
        with self._lock:
            existing = self._jobs.get(key)
            if existing is None:
                return None
            spec = existing.spec
            family = existing.family
            worker = self._workers.get(existing.job_id)
            worker_needed = spec is None
        if worker_needed:
            if worker is None:
                return existing
            return self.submit(key, worker, family=family, force=True)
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
        self.shutdown()
        with self._lock:
            self._jobs.clear()
            self._latest_generation.clear()
            self._processes.clear()
            self._workers.clear()
            self._watchers.clear()
            self._retry_timers.clear()
            self._stopping = False

    def shutdown(self) -> None:
        with self._lock:
            self._stopping = True
            timers = list(self._retry_timers.values())
            self._retry_timers.clear()
            processes = list(self._processes.values())
            watchers = list(self._watchers.values())
            for job in self._jobs.values():
                if job.status in ACTIVE_STATUSES:
                    job.status = "CANCELLED"
                    job.finished_at = _now()
                    job.error_type = "RunnerStopped"
                    job.result = None
        for timer in timers:
            timer.cancel()
        for proc in processes:
            if proc.is_alive():
                proc.kill()
                proc.join(2)
        for thread in watchers:
            if thread.is_alive() and thread is not threading.current_thread():
                thread.join(2)

    def _cancel_stale_waiting_locked(self, family: str, *, keep_key: str) -> None:
        for key, job in list(self._jobs.items()):
            if key == keep_key or job.family != family:
                continue
            if job.status in {"PENDING", "RETRYING"}:
                job.status = "CANCELLED"
                job.finished_at = _now()
                job.error_type = "Superseded"
                job.result = None
                timer = self._retry_timers.pop(job.job_id, None)
                if timer is not None:
                    timer.cancel()

    def _start_ready_locked(self) -> None:
        if self._stopping:
            return
        running = sum(1 for job in self._jobs.values() if job.status == "RUNNING")
        pending = sorted(
            (job for job in self._jobs.values() if job.status == "PENDING"),
            key=lambda item: item.created_at,
        )
        for job in pending:
            if running >= self.max_running:
                break
            job.status = "RUNNING"
            job.started_at = _now()
            job.queue_wait_ms = (job.started_at - job.created_at).total_seconds() * 1000
            running += 1
            if job.spec is not None:
                thread = threading.Thread(
                    target=self._run_process_job,
                    args=(job, job.spec),
                    name=f"job-watch-{job.job_id}",
                    daemon=True,
                )
                self._watchers[job.job_id] = thread
                thread.start()
            else:
                worker = self._workers.get(job.job_id)
                if worker is None:
                    job.status = "FAILED"
                    job.error_type = "MissingWorker"
                    job.finished_at = _now()
                    running -= 1
                    continue
                _EXECUTOR.submit(self._run_thread_job, job, worker)

    def _mark_running(self, job: CoachingJob) -> bool:
        with self._lock:
            current = self._jobs.get(job.key)
            if current is None or current.job_id != job.job_id:
                return False
            if current.status == "CANCELLED" or self._stopping:
                return False
            return current.status == "RUNNING"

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
                self._start_ready_locked()
                return
            if current.generation != self._latest_generation.get(job.key):
                current.status = "CANCELLED"
                current.finished_at = _now()
                current.result = None
                self._start_ready_locked()
                return
            if current.status == "CANCELLED":
                current.result = None
                self._start_ready_locked()
                return
            should_retry = (
                status in {"FAILED", "TIMEOUT"}
                and current.auto_retry
                and current.attempts < MAX_AUTO_ATTEMPTS
                and current.spec is not None
                and not self._stopping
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
            self._watchers.pop(job.job_id, None)
            self._workers.pop(job.job_id, None)
            if should_retry:
                timer = threading.Timer(delay, self._auto_retry, args=(job.key, job.job_id, current.generation))
                timer.daemon = True
                self._retry_timers[job.job_id] = timer
                timer.start()
            self._prune_locked()
            self._start_ready_locked()

    def _auto_retry(self, key: str, previous_job_id: str, generation: int) -> None:
        with self._lock:
            self._retry_timers.pop(previous_job_id, None)
            current = self._jobs.get(key)
            if current is None or current.job_id != previous_job_id:
                return
            if current.generation != generation:
                return
            if current.status != "RETRYING" or self._stopping:
                return
            spec = current.spec
            family = current.family
        if spec is None:
            return
        self.submit(key, spec=spec, family=family, force=True)

    def _prune_locked(self) -> None:
        now = _now()
        terminal: List[CoachingJob] = [
            job for job in self._jobs.values() if job.status in TERMINAL_STATUSES
        ]
        terminal.sort(key=lambda item: item.finished_at or item.created_at)
        protected = []
        removable = []
        for job in terminal:
            held = (
                job.status in {"FAILED", "TIMEOUT"}
                and job.finished_at is not None
                and (now - job.finished_at).total_seconds() < FAILURE_HOLD_SECONDS
            )
            if held:
                protected.append(job)
            else:
                removable.append(job)
        overflow = max(0, (len(protected) + len(removable)) - TERMINAL_KEEP)
        drop = removable[:overflow] if overflow else []
        # COMPLETE/CANCELLED can be dropped when over the cap even if failures are held.
        if overflow and len(drop) < overflow:
            drop = removable
        for job in drop:
            current = self._jobs.get(job.key)
            if current is not None and current.job_id == job.job_id:
                self._jobs.pop(job.key, None)
                if self._latest_generation.get(job.key) == job.generation:
                    self._latest_generation.pop(job.key, None)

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
            with self._lock:
                self._start_ready_locked()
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
