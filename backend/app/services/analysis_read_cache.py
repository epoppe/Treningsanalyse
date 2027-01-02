"""Del dyre analyseberegninger mellom samtidige sidekall.

Treningsrespons-siden starter flere analyser samtidig. Uten deling gjør hver
forespørsel den samme klassifiseringen, og Next-proxyen rekker å tidsavbryte.
"""

from __future__ import annotations

import copy
import threading
from collections import OrderedDict
from typing import Any, Callable, Hashable

_MAX_ENTRIES = 24
_lock = threading.Lock()
_cache: OrderedDict[Hashable, Any] = OrderedDict()
_inflight: dict[Hashable, threading.Event] = {}


def clear_analysis_read_cache() -> None:
    with _lock:
        _cache.clear()
        _inflight.clear()


def cached_analysis(key: Hashable, factory: Callable[[], Any]) -> Any:
    """Returner en kopi av et ferdig resultat, eller beregn det én gang."""
    while True:
        with _lock:
            if key in _cache:
                _cache.move_to_end(key)
                return copy.deepcopy(_cache[key])
            waiter = _inflight.get(key)
            if waiter is None:
                waiter = threading.Event()
                _inflight[key] = waiter
                owner = True
            else:
                owner = False
        if owner:
            break
        waiter.wait()

    try:
        value = factory()
        stored = copy.deepcopy(value)
        with _lock:
            _cache[key] = stored
            _cache.move_to_end(key)
            while len(_cache) > _MAX_ENTRIES:
                _cache.popitem(last=False)
        return copy.deepcopy(stored)
    finally:
        waiter.set()
        with _lock:
            if _inflight.get(key) is waiter:
                _inflight.pop(key, None)


def database_cache_token(db) -> tuple[str, int]:
    bind = db.get_bind()
    return (str(getattr(bind, "url", "")), id(bind))
