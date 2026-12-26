"""Begrenset single-flight-kjører for coachingberegninger."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Lock
from time import perf_counter, sleep
from typing import Any, Callable, Dict, Optional
from uuid import uuid4

logger = logging.getLogger(__name__)

MAX_JOB_SECONDS = 15 * 60
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="coaching-job")


@dataclass
class CoachingJob:
    job_id: str
    key: str
    status: str = "PENDING"
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    error_type: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    generation: int = 1


class CoachingJobRunner:
    def __init__(self) -> None:
        self._lock = Lock()
        self._jobs: Dict[str, CoachingJob] = {}
        self._latest_generation: Dict[str, int] = {}

    def get(self, key: str) -> Optional[CoachingJob]:
        with self._lock:
            return self._jobs.get(key)

    def submit(self, key: str, worker: Callable[[], Dict[str, Any]]) -> CoachingJob:
        with self._lock:
            existing = self._jobs.get(key)
            if existing and existing.status in {"PENDING", "RUNNING"}:
                return existing
            generation = self._latest_generation.get(key, 0) + 1
            self._latest_generation[key] = generation
            job = CoachingJob(job_id=uuid4().hex[:16], key=key, generation=generation)
            self._jobs[key] = job

        def _run() -> None:
            started = perf_counter()
            with self._lock:
                current = self._jobs.get(key)
                if current is None or current.job_id != job.job_id:
                    return
                current.status = "RUNNING"
                current.started_at = datetime.now(timezone.utc)
            try:
                result = worker()
                elapsed = perf_counter() - started
                with self._lock:
                    current = self._jobs.get(key)
                    if current is None or current.job_id != job.job_id:
                        return
                    if current.generation != self._latest_generation.get(key):
                        current.status = "CANCELLED"
                        current.finished_at = datetime.now(timezone.utc)
                        return
                    if elapsed > MAX_JOB_SECONDS:
                        current.status = "FAILED"
                        current.error_type = "JobTimeout"
                    else:
                        current.status = "COMPLETE"
                        current.result = result
                    current.finished_at = datetime.now(timezone.utc)
            except Exception as exc:
                logger.exception("Coaching-jobb feilet type=%s", type(exc).__name__)
                with self._lock:
                    current = self._jobs.get(key)
                    if current is None or current.job_id != job.job_id:
                        return
                    current.status = "FAILED"
                    current.error_type = type(exc).__name__
                    current.finished_at = datetime.now(timezone.utc)

        _EXECUTOR.submit(_run)
        return job

    def wait(self, job: CoachingJob, timeout: float = MAX_JOB_SECONDS) -> CoachingJob:
        deadline = perf_counter() + timeout
        current = job
        while perf_counter() < deadline:
            latest = self.get(job.key)
            if latest is not None:
                current = latest
            if current.job_id != job.job_id:
                return current
            if current.status in {"COMPLETE", "FAILED", "CANCELLED"}:
                return current
            sleep(0.05)
        return current


RUNNER = CoachingJobRunner()
