"""Request-scoped coaching cache — keyed by as_of_date / treadmill / goal.

Historical as-of calls must never reuse a cache from a different as_of_date.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from typing import Any, Dict, Iterator, Optional

from .payload_hash import payload_hash

_cache_var: ContextVar[Optional[Dict[str, Any]]] = ContextVar("coaching_request_cache", default=None)


def cache_key(*, as_of_date: date, include_treadmill: bool = False, goal: Optional[Dict[str, Any]] = None) -> str:
    return f"{as_of_date.isoformat()}|tm={int(bool(include_treadmill))}|g={payload_hash(goal or {})}"


@contextmanager
def coaching_request_cache() -> Iterator[Dict[str, Any]]:
    store: Dict[str, Any] = {}
    token = _cache_var.set(store)
    try:
        yield store
    finally:
        _cache_var.reset(token)


def get_cache() -> Optional[Dict[str, Any]]:
    return _cache_var.get()


def cached_get(namespace: str, key: str) -> Any:
    store = get_cache()
    if store is None:
        return None
    return store.get(f"{namespace}:{key}")


def cached_set(namespace: str, key: str, value: Any) -> Any:
    store = get_cache()
    if store is not None:
        store[f"{namespace}:{key}"] = value
    return value


def get_or_set(namespace: str, key: str, factory):
    existing = cached_get(namespace, key)
    if existing is not None:
        return existing
    return cached_set(namespace, key, factory())


def cached_activity_details(storage: Any, activity_id: Any) -> Any:
    """Read one activity's FIT rows at most once per coaching request."""
    if storage is None or activity_id is None:
        return None
    store = get_cache()
    cache_id = f"activity_details:{activity_id}"
    if store is not None and cache_id in store:
        return store[cache_id]
    try:
        frame = storage.get_activity_details(int(activity_id))
    except Exception:
        frame = None
    if store is not None:
        store[cache_id] = frame
    return frame


def prefetch_activity_details(storage: Any, activity_ids: Any) -> None:
    """Load many FIT frames with one parquet read and keep them for this request."""
    store = get_cache()
    if store is None or storage is None:
        return
    missing = []
    seen = set()
    for activity_id in activity_ids:
        if activity_id is None or activity_id in seen:
            continue
        seen.add(activity_id)
        if f"activity_details:{activity_id}" not in store:
            missing.append(activity_id)
    if not missing:
        return
    getter = getattr(storage, "get_activity_details_map", None)
    if getter is None:
        return
    try:
        result = getter(missing)
    except Exception:
        return
    if not isinstance(result, tuple) or len(result) != 2:
        return
    found, status = result
    if not isinstance(found, dict) or not isinstance(status, dict):
        return
    absent = {"activity_not_found", "empty_timeseries", "file_missing", "missing_columns"}
    for activity_id in missing:
        key = str(activity_id)
        cache_id = f"activity_details:{activity_id}"
        if key in found:
            store[cache_id] = found[key]
        elif status.get(key) in absent:
            store[cache_id] = None
