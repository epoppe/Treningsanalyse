"""Små, prosesslokale og avgrensede tidsserier uten aktivitets- eller persondata."""

import json
import logging
from collections import defaultdict, deque
from contextlib import contextmanager
from math import ceil
from statistics import median
from threading import Lock
from time import perf_counter

from .request_observability import current_request_id

logger = logging.getLogger(__name__)
_samples: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=256))
_lock = Lock()


@contextmanager
def measure_phase(name: str):
    start = perf_counter()
    try:
        yield
    finally:
        elapsed = (perf_counter() - start) * 1000
        with _lock:
            samples = _samples[name]
            samples.append(elapsed)
            values = sorted(samples)
        n = len(values)
        record = {
            "phase": name,
            "ms": round(elapsed, 2),
            "n": n,
            "max_ms": round(values[-1], 2),
            "unit": "ms",
            "request_id": current_request_id(),
        }
        if n >= 20:
            record.update(p50_ms=round(median(values), 2), p95_ms=round(values[ceil(n * .95) - 1], 2))
        logger.info("timing %s", json.dumps(record))
