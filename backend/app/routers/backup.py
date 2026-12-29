"""Backupstatus, manuell backup og isolert gjenopprettingskontroll."""

from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..services.app_backup_service import (
    BackupError,
    activate_restore,
    backup_status,
    create_backup,
    preview_restore,
    restore_to_isolated,
)

router = APIRouter()


class RestoreBody(BaseModel):
    backup_id: str
    confirm: bool = False


def _raise(exc: BackupError) -> None:
    raise HTTPException(status_code=409 if exc.code in {"backup_in_progress", "confirmation_required"} else 400, detail=str(exc)) from exc


@router.get("/backup/status")
def get_backup_status() -> dict:
    return backup_status()


@router.post("/backup/run")
def run_backup() -> dict:
    try:
        manifest = create_backup(label="manual")
    except BackupError as exc:
        _raise(exc)
    return {"status": "created", "manifest": manifest, "backup": backup_status()}


@router.post("/backup/verify")
def verify_backup(body: RestoreBody) -> dict:
    destination = Path(tempfile.mkdtemp(prefix="ta-restore-verify-"))
    try:
        report = restore_to_isolated(body.backup_id, destination)
    except BackupError as exc:
        _raise(exc)
    finally:
        # Den isolerte kontrollroten slettes etter rapporten. Produksjonsdata berøres ikke.
        import shutil
        shutil.rmtree(destination, ignore_errors=True)
    return {"status": "restore_tested" if report.get("ok") else "restore_failed", "report": report, "backup": backup_status()}


@router.post("/backup/restore/preview")
def restore_preview(body: RestoreBody) -> dict:
    try:
        return preview_restore(body.backup_id)
    except BackupError as exc:
        _raise(exc)
        raise


@router.post("/backup/restore")
def restore_backup(body: RestoreBody) -> dict:
    try:
        return activate_restore(body.backup_id, confirm=body.confirm)
    except BackupError as exc:
        _raise(exc)
        raise
