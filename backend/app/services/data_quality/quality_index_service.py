"""Lett cache for datakvalitet. Dashboard skal ikke kalle denne ved lasting."""

from __future__ import annotations

import time
from typing import Any, Optional

from pathlib import Path

from sqlalchemy import func
from sqlalchemy.orm import Session

from ...config import settings
from ...database.models.activity import Activity
from ...database.models.garmin_health import GarminHealthTimeseries
from ...database.models.records import RecordCandidate, RecordOverride, RecordProcessingState
from . import QUALITY_ALGORITHM_VERSION

_CACHE: dict[str, tuple[float, str, Any]] = {}
_TTL_S = 120.0


def data_fingerprint(db: Session) -> str:
    activity_count = db.query(func.count(Activity.activity_id)).scalar() or 0
    latest = db.query(func.max(Activity.start_time)).scalar()
    series = db.query(func.count(GarminHealthTimeseries.id)).scalar() or 0
    overrides = db.query(func.count(RecordOverride.id)).scalar() or 0
    processed = db.query(func.count(RecordProcessingState.activity_id)).scalar() or 0
    candidates = db.query(func.count(RecordCandidate.candidate_id)).scalar() or 0
    parquet = Path(settings.DATA_DIR) / "activity_details.parquet"
    series_mtime = int(parquet.stat().st_mtime) if parquet.exists() else 0
    stamp = latest.isoformat() if latest is not None else ""
    return (
        f"{QUALITY_ALGORITHM_VERSION}:{activity_count}:{stamp}:{series}:"
        f"{overrides}:{processed}:{candidates}:{series_mtime}"
    )


def cache_get(key: str, fingerprint: str) -> Optional[Any]:
    item = _CACHE.get(key)
    if item is None:
        return None
    stored_at, stored_fp, payload = item
    if stored_fp != fingerprint or time.time() - stored_at > _TTL_S:
        _CACHE.pop(key, None)
        return None
    return payload


def cache_set(key: str, fingerprint: str, payload: Any) -> Any:
    _CACHE[key] = (time.time(), fingerprint, payload)
    return payload


def invalidate_quality_cache() -> None:
    _CACHE.clear()
