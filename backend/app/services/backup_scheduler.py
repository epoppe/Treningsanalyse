"""Daglig backup når appen kjører og data er endret. Henter inn uteblitt backup ved oppstart."""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from ..config import path_from_sqlite_url, settings
from .app_backup_service import BackupError, create_backup, list_backups

logger = logging.getLogger(__name__)


def backup_schedule_enabled() -> bool:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    return os.environ.get("APP_BACKUP_ENABLED", "true").lower() not in {"0", "false", "no"}


def _data_changed_since(stamp: datetime | None) -> bool:
    if stamp is None:
        return True
    paths = []
    db_path = path_from_sqlite_url(settings.DATABASE_URL)
    if db_path is not None:
        paths.append(db_path)
        paths.append(Path(str(db_path) + "-wal"))
    data_dir = Path(settings.DATA_DIR)
    if data_dir.is_dir():
        paths.extend(data_dir.glob("*.parquet"))
    newest = stamp.timestamp()
    for path in paths:
        try:
            if path.exists() and path.stat().st_mtime > newest:
                return True
        except OSError:
            continue
    return False


def run_due_backup(*, catch_up: bool = False) -> dict:
    if not backup_schedule_enabled():
        return {"started": False, "reason": "disabled"}
    backups = list_backups()
    latest = backups[0] if backups else None
    created = None
    if latest and latest.get("created_at"):
        try:
            created = datetime.fromisoformat(latest["created_at"])
        except ValueError:
            created = None
    now = datetime.now(timezone.utc)
    due = created is None or (now - created).total_seconds() >= 24 * 3600 or (catch_up and created.date() < now.date())
    if not due:
        return {"started": False, "reason": "not_due"}
    if not _data_changed_since(created):
        return {"started": False, "reason": "unchanged"}
    try:
        manifest = create_backup(label="scheduled" if not catch_up else "startup")
    except BackupError as exc:
        logger.warning("Planlagt backup feilet: %s", exc)
        return {"started": False, "reason": exc.code, "error": str(exc)}
    return {"started": True, "backup_id": manifest["backup_id"]}


async def backup_loop(app) -> None:
    await asyncio.sleep(5)
    try:
        await asyncio.to_thread(run_due_backup, catch_up=True)
    except Exception:
        logger.exception("Oppstartsbackup feilet")
    while True:
        await asyncio.sleep(3600)
        try:
            await asyncio.to_thread(run_due_backup, catch_up=False)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Planlagt backup feilet")
