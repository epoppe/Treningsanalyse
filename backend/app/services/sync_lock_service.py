"""Database-basert synk-lås — umulig å kjøre to synker samtidig."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from ..database.models.sync_lock import SyncLock

logger = logging.getLogger(__name__)

# Én global lås for alle Garmin-synker
GLOBAL_SYNC_LOCK = "garmin_sync"
DEFAULT_LOCK_TTL_SECONDS = 3600


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def try_acquire_lock(
    db: Session,
    lock_name: str,
    owner: str,
    *,
    ttl_seconds: int = DEFAULT_LOCK_TTL_SECONDS,
    commit: bool = True,
) -> bool:
    """Forsøk å ta lås. Returnerer True ved suksess.

    Utløpte låser overtas. Samme owner kan fornye egen lås.
    """
    now = _utcnow()
    expires = now + timedelta(seconds=ttl_seconds)
    # Én betinget skriving: to prosesser kan begge ha lest «ledig» eller «utløpt».
    values = dict(owner=owner, heartbeat=now, expires=expires)
    statement = insert(SyncLock).values(lock_name=lock_name, **values).on_conflict_do_update(
        index_elements=[SyncLock.lock_name],
        set_=values,
        where=or_(SyncLock.owner == owner, SyncLock.expires <= now),
    )
    acquired = db.execute(statement).rowcount == 1
    if commit:
        db.commit()
    return acquired


def heartbeat_lock(
    db: Session,
    lock_name: str,
    owner: str,
    *,
    ttl_seconds: int = DEFAULT_LOCK_TTL_SECONDS,
) -> bool:
    """Forny heartbeat hvis caller eier låsen."""
    now = _utcnow()
    updated = db.query(SyncLock).filter_by(lock_name=lock_name, owner=owner).update(
        {"heartbeat": now, "expires": now + timedelta(seconds=ttl_seconds)}
    )
    db.commit()
    return bool(updated)


def release_lock(db: Session, lock_name: str, owner: str) -> bool:
    """Frigi lås hvis eid av owner. Returnerer True hvis frigitt."""
    deleted = db.query(SyncLock).filter_by(lock_name=lock_name, owner=owner).delete()
    db.commit()
    return bool(deleted)


def get_lock(db: Session, lock_name: str = GLOBAL_SYNC_LOCK) -> Optional[SyncLock]:
    return db.query(SyncLock).filter_by(lock_name=lock_name).first()


def is_locked(db: Session, lock_name: str = GLOBAL_SYNC_LOCK) -> bool:
    row = get_lock(db, lock_name)
    if row is None:
        return False
    expires = _as_aware(row.expires)
    return expires is not None and expires > _utcnow()


def cleanup_stale_sync_lock(db: Session, lock_name: str = GLOBAL_SYNC_LOCK) -> bool:
    """Frigir utløpt lås eller lås uten aktiv jobb-eier. Returnerer True hvis lås ble fjernet."""
    row = get_lock(db, lock_name)
    if row is None:
        return False

    from ..database.models.sync_job import SyncJob
    from .sync_job_store import ACTIVE_JOB_STATUSES

    active = db.query(SyncJob.job_id).filter(
        SyncJob.job_id == row.owner, SyncJob.status.in_(ACTIVE_JOB_STATUSES)
    ).exists()
    deleted = db.query(SyncLock).filter_by(lock_name=lock_name, owner=row.owner).filter(
        or_(SyncLock.expires <= _utcnow(), ~active)
    ).delete(synchronize_session=False)
    db.commit()
    return bool(deleted)
