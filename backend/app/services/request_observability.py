"""Forespørselslokal observasjon uten helseverdier, koordinater eller tokens."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from time import perf_counter
from typing import Optional
from uuid import uuid4


@dataclass
class RequestStats:
    request_id: str
    endpoint: str = ""
    started_at: float = field(default_factory=perf_counter)
    database_query_count: int = 0
    database_time_ms: float = 0.0
    fit_read_count: int = 0
    fit_read_time_ms: float = 0.0
    cache_status: str = "none"
    background_job_id: Optional[str] = None
    error_type: Optional[str] = None
    queue_wait_ms: Optional[float] = None


_stats: ContextVar[Optional[RequestStats]] = ContextVar("request_stats", default=None)


def new_request_id() -> str:
    return uuid4().hex


def start_request(endpoint: str, request_id: Optional[str] = None) -> RequestStats:
    stats = RequestStats(request_id=request_id or new_request_id(), endpoint=endpoint)
    _stats.set(stats)
    return stats


def current_stats() -> Optional[RequestStats]:
    return _stats.get()


def current_request_id() -> Optional[str]:
    stats = current_stats()
    return None if stats is None else stats.request_id


def add_db_query(elapsed_ms: float) -> None:
    stats = current_stats()
    if stats is None:
        return
    stats.database_query_count += 1
    stats.database_time_ms += elapsed_ms


def add_fit_read(elapsed_ms: float) -> None:
    stats = current_stats()
    if stats is None:
        return
    stats.fit_read_count += 1
    stats.fit_read_time_ms += elapsed_ms


def mark_cache(status: str) -> None:
    stats = current_stats()
    if stats is not None:
        stats.cache_status = status


def mark_job(job_id: Optional[str]) -> None:
    stats = current_stats()
    if stats is not None:
        stats.background_job_id = job_id


def mark_error(error_type: str) -> None:
    stats = current_stats()
    if stats is not None:
        stats.error_type = error_type
