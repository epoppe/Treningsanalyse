"""Prosess-cache for FIT-rader og øktklassifisering.

Nye tjenesteinstanser skal ikke lese samme parquet eller klassifisere samme økt på nytt.
Cachen tømmes når activity_details.parquet endrer mtime.
"""

from __future__ import annotations

import os
import threading
from typing import Any, Dict, Optional, Tuple

_MISSING = object()
_lock = threading.Lock()
_details_mtime: Optional[float] = None
_details_path: Optional[str] = None
_details: Dict[str, Any] = {}
_classifications: Dict[str, Any] = {}
_computed: Dict[str, Any] = {}


def _mtime(path: Optional[str]) -> float:
    if not path:
        return 0.0
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def _sync_generation(path: Optional[str]) -> None:
    """None betyr at kalleren ikke kjenner filstien. Det skal ikke tømme cachen."""
    global _details_mtime, _details_path
    if path:
        _details_path = path
    current = _mtime(_details_path)
    if _details_mtime is None:
        _details_mtime = current
        return
    if current != _details_mtime:
        _details.clear()
        _classifications.clear()
        _computed.clear()
        _details_mtime = current


def clear_process_cache() -> None:
    global _details_mtime, _details_path
    with _lock:
        _details.clear()
        _classifications.clear()
        _computed.clear()
        _details_mtime = None
        _details_path = None


def get_cached_details(activity_id: Any, details_path: Optional[str]) -> Tuple[bool, Any]:
    key = str(activity_id)
    with _lock:
        _sync_generation(details_path)
        if key in _details:
            return True, _details[key]
    return False, None


def set_cached_details(activity_id: Any, details_path: Optional[str], frame: Any) -> Any:
    key = str(activity_id)
    with _lock:
        _sync_generation(details_path)
        _details[key] = frame
    return frame


def get_cached_classification(key: str, details_path: Optional[str]) -> Any:
    with _lock:
        _sync_generation(details_path)
        return _classifications.get(key, _MISSING)


def set_cached_classification(key: str, details_path: Optional[str], value: Any) -> Any:
    with _lock:
        _sync_generation(details_path)
        _classifications[key] = value
    return value


def classification_missing(value: Any) -> bool:
    return value is _MISSING


def get_computed(key: str, details_path: Optional[str] = None) -> Any:
    with _lock:
        _sync_generation(details_path)
        return _computed.get(key, _MISSING)


def set_computed(key: str, value: Any, details_path: Optional[str] = None) -> Any:
    with _lock:
        _sync_generation(details_path)
        _computed[key] = value
    return value
