"""Versjonert modellstatus i minnet. Siste fungerende snapshot beholdes ved feil."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Optional

_LOCK = Lock()
_ACTIVE: Optional[dict[str, Any]] = None
_PREVIOUS: Optional[dict[str, Any]] = None
_OVERVIEW: Optional[dict[str, Any]] = None
_JOB: dict[str, Any] = {"status": "IDLE", "error": None}


def cache_key(*parts: Any) -> str:
    return "|".join(str(part) for part in parts)


def get_active() -> Optional[dict[str, Any]]:
    return deepcopy(_ACTIVE)


def get_cached_overview() -> Optional[dict[str, Any]]:
    return deepcopy(_OVERVIEW or _ACTIVE)


def remember_overview(snapshot: dict[str, Any]) -> None:
    global _OVERVIEW
    with _LOCK:
        _OVERVIEW = deepcopy(snapshot)


def job_status() -> dict[str, Any]:
    return dict(_JOB)


def begin_job() -> bool:
    with _LOCK:
        if _JOB["status"] == "RUNNING":
            return False
        _JOB["status"] = "RUNNING"
        _JOB["error"] = None
        return True


def finish_job(snapshot: Optional[dict[str, Any]], error: Optional[str] = None) -> None:
    global _ACTIVE, _PREVIOUS, _OVERVIEW
    with _LOCK:
        if error or snapshot is None:
            _JOB["status"] = "FAILED"
            _JOB["error"] = error or "Modelltreningen feilet."
            return
        if snapshot.get("combined_status") == "REJECTED" and _ACTIVE is not None:
            _JOB["status"] = "FAILED"
            _JOB["error"] = "Ny modell ble avvist. Siste fungerende modell er beholdt."
            return
        if _ACTIVE is not None:
            _PREVIOUS = _ACTIVE
        snapshot = dict(snapshot)
        snapshot["activated_at"] = datetime.now(timezone.utc).isoformat()
        snapshot["auto_activated"] = False
        _ACTIVE = snapshot
        _OVERVIEW = deepcopy(snapshot)
        _JOB["status"] = "IDLE"
        _JOB["error"] = None


def rollback() -> bool:
    global _ACTIVE, _PREVIOUS, _OVERVIEW
    with _LOCK:
        if _PREVIOUS is None:
            return False
        _ACTIVE, _PREVIOUS = _PREVIOUS, _ACTIVE
        _OVERVIEW = deepcopy(_ACTIVE)
        return True


def clear_registry() -> None:
    global _ACTIVE, _PREVIOUS, _OVERVIEW
    with _LOCK:
        _ACTIVE = None
        _PREVIOUS = None
        _OVERVIEW = None
        _JOB["status"] = "IDLE"
        _JOB["error"] = None
