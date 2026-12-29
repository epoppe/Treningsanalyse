"""Konsistent lokal backup, isolert gjenopprettingskontroll og kontrollert restore."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from uuid import uuid4

from ..config import path_from_sqlite_url, settings

logger = logging.getLogger(__name__)

FORMAT_VERSION = 1
BACKUP_PREFIX = "ta-backup-"
MANIFEST_NAME = "manifest.json"
LOCK_NAME = ".backup.lock"
DEFAULT_KEEP = 7
SECRET_NAMES = {
    ".env",
    "garmin_tokens.json",
    "oauth1_token.json",
    "oauth2_token.json",
    "garmin_personal_token.json",
}
EXCLUDED_DIR_NAMES = {"cache", "logs", "backups", "tokens", "__pycache__", "exports"}
DATA_FILE_SUFFIXES = {".parquet", ".json", ".fit"}


class BackupError(RuntimeError):
    def __init__(self, message: str, code: str = "backup_failed"):
        super().__init__(message)
        self.code = code


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _replace_path(source: Path, destination: Path) -> None:
    os.replace(source, destination)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _backup_root(backup_dir: Optional[str | Path] = None) -> Path:
    return Path(backup_dir or settings.BACKUP_DIR or (Path(settings.DATA_DIR) / "backups"))


def _same_storage(left: Path, right: Path) -> Optional[bool]:
    try:
        left_drive = os.path.splitdrive(str(left.resolve()))[0].lower()
        right_drive = os.path.splitdrive(str(right.resolve()))[0].lower()
        if left_drive or right_drive:
            return left_drive == right_drive
        return left.resolve().stat().st_dev == right.resolve().stat().st_dev
    except OSError:
        return None


def _commit_hint() -> Optional[str]:
    head = Path(__file__).resolve().parents[3] / ".git" / "HEAD"
    try:
        text = head.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if text.startswith("ref:"):
        ref = Path(__file__).resolve().parents[3] / ".git" / text.split(" ", 1)[1]
        try:
            return ref.read_text(encoding="utf-8").strip()[:40]
        except OSError:
            return None
    return text[:40] or None


def _schema_revision(db_path: Path) -> Optional[str]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        return None if row is None else str(row[0])
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _sqlite_backup(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        dst = sqlite3.connect(str(destination))
        try:
            src.backup(dst)
            dst.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            dst.close()
    finally:
        src.close()


def _iter_data_files(data_dir: Path, fit_dir: Optional[Path]) -> Iterable[tuple[Path, str]]:
    if data_dir.is_dir():
        for path in sorted(data_dir.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(data_dir)
            if any(part in EXCLUDED_DIR_NAMES for part in relative.parts):
                continue
            if path.name in SECRET_NAMES or path.suffix.lower() in {".db", ".db-wal", ".db-shm"}:
                continue
            if path.suffix.lower() not in DATA_FILE_SUFFIXES and path.name != "config_public.json":
                continue
            yield path, f"data/{relative.as_posix()}"
    if fit_dir and fit_dir.is_dir() and fit_dir.resolve() != data_dir.resolve():
        for path in sorted(fit_dir.rglob("*")):
            if path.is_file() and path.suffix.lower() == ".fit":
                yield path, f"fit/{path.relative_to(fit_dir).as_posix()}"


def _public_config() -> Dict[str, Any]:
    return {
        "environment": settings.ENVIRONMENT,
        "desktop_mode": bool(settings.DESKTOP_MODE),
        "activity_timezone": settings.ACTIVITY_TIMEZONE,
        "garmin_sync_provider": settings.GARMIN_SYNC_PROVIDER,
        "redis_enabled": bool(settings.REDIS_ENABLED),
        "requires_relogin": [
            "GARMIN_EMAIL",
            "GARMIN_PASSWORD",
            "Garmin-tokenfiler",
            "GARMIN_PERSONAL_API_KEY",
            "TELEGRAM_BOT_TOKEN",
        ],
    }


class BackupLock:
    def __init__(self, root: Path):
        self.path = root / LOCK_NAME
        self.fd: Optional[int] = None

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(self.fd, str(os.getpid()).encode("ascii"))
        except FileExistsError as exc:
            raise BackupError("En backup kjører allerede.", "backup_in_progress") from exc

    def release(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            logger.warning("Kunne ikke fjerne backup-lås")


def list_backups(backup_dir: Optional[str | Path] = None) -> List[Dict[str, Any]]:
    root = _backup_root(backup_dir)
    if not root.is_dir():
        return []
    found = []
    for path in sorted(root.iterdir(), key=lambda item: item.name, reverse=True):
        if not path.is_dir() or not path.name.startswith(BACKUP_PREFIX):
            continue
        manifest_path = path / MANIFEST_NAME
        if not manifest_path.is_file():
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if manifest.get("created_by") != "treningsanalyse-backup":
            continue
        found.append(manifest)
    return found


def latest_verified(backup_dir: Optional[str | Path] = None) -> Optional[Dict[str, Any]]:
    for item in list_backups(backup_dir):
        if item.get("verification_status") == "restore_tested":
            return item
    return None


def _retention_keep(keep: Optional[int] = None) -> int:
    if keep is not None:
        return max(1, int(keep))
    raw = os.environ.get("APP_BACKUP_KEEP", str(DEFAULT_KEEP))
    try:
        return max(1, int(raw))
    except ValueError:
        return DEFAULT_KEEP


def create_backup(
    *,
    label: str = "manual",
    backup_dir: Optional[str | Path] = None,
    data_dir: Optional[str | Path] = None,
    database_url: Optional[str] = None,
    fit_dir: Optional[str | Path] = None,
    keep: Optional[int] = None,
    fail_after_copy: bool = False,
) -> Dict[str, Any]:
    db_path = path_from_sqlite_url(database_url or settings.DATABASE_URL)
    if db_path is None or not db_path.exists():
        raise BackupError("Fant ingen lokal SQLite-database å sikkerhetskopiere.", "database_missing")
    configured_db = path_from_sqlite_url(settings.DATABASE_URL)
    foreign_database = bool(
        configured_db is not None
        and db_path.resolve() != configured_db.resolve()
    )
    if foreign_database:
        # Test- og migreringsdatabaser skal ikke kopiere eller overskrive produksjonsbackup.
        backup_dir = backup_dir or (db_path.parent / "backups")
        data_dir = data_dir or db_path.parent
        fit_dir = fit_dir or (db_path.parent / "fit")
    root = _backup_root(backup_dir)
    data_root = Path(data_dir or settings.DATA_DIR)
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BackupError("Backupmappen er utilgjengelig.", "backup_dir_unavailable") from exc

    lock = BackupLock(root)
    lock.acquire()
    backup_id = f"{BACKUP_PREFIX}{_now().strftime('%Y%m%dT%H%M%S')}-{uuid4().hex[:8]}"
    staging = root / f".partial-{backup_id}"
    published = root / backup_id
    try:
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir(parents=True)
        files: List[Dict[str, Any]] = []
        fit_root = Path(fit_dir or settings.FIT_DATA_DIR or (data_root / "fit"))
        estimated = db_path.stat().st_size
        wal_path = Path(str(db_path) + "-wal")
        if wal_path.exists():
            estimated += wal_path.stat().st_size
        for source, _relative in _iter_data_files(data_root, fit_root):
            estimated += source.stat().st_size
        usage = shutil.disk_usage(root)
        if usage.free < estimated + 10_000_000:
            raise BackupError(
                f"Ikke nok ledig plass til backup. Trenger omtrent {estimated} byte.",
                "disk_full",
            )

        db_dest = staging / "treningsanalyse.db"
        _sqlite_backup(db_path, db_dest)
        files.append({"path": "treningsanalyse.db", "size": db_dest.stat().st_size, "sha256": _sha256(db_dest), "role": "database"})

        config_path = staging / "config_public.json"
        config_path.write_text(json.dumps(_public_config(), ensure_ascii=False, indent=2), encoding="utf-8")
        files.append({"path": "config_public.json", "size": config_path.stat().st_size, "sha256": _sha256(config_path), "role": "config"})

        for source, relative in _iter_data_files(data_root, fit_root):
            target = staging / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            files.append({"path": relative, "size": target.stat().st_size, "sha256": _sha256(target), "role": "source_file"})

        if fail_after_copy:
            raise BackupError("Backup ble avbrutt før publisering.", "interrupted")

        for item in files:
            copied = staging / item["path"]
            if _sha256(copied) != item["sha256"]:
                raise BackupError("Filintegriteten stemte ikke etter kopiering.", "integrity_failed")

        manifest = {
            "format_version": FORMAT_VERSION,
            "created_by": "treningsanalyse-backup",
            "backup_id": backup_id,
            "label": label,
            "created_at": _now().isoformat(),
            "consistent_at": _now().isoformat(),
            "app_commit": _commit_hint(),
            "schema_revision": _schema_revision(db_dest),
            "files": files,
            "excluded": [
                "Garmin-passord og API-nøkler",
                "Tokenfiler",
                "Cache og logger",
                "Midlertidige filer",
                "Avledet cache som kan beregnes på nytt",
            ],
            "verification_status": "integrity_checked",
            "same_storage_as_data": _same_storage(data_root, root),
            "backup_dir": str(root),
            "total_bytes": sum(item["size"] for item in files),
        }
        (staging / MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(staging, published)
        _enforce_retention(root, keep=_retention_keep(keep))
        return manifest
    except Exception:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        lock.release()


def _enforce_retention(root: Path, *, keep: int) -> None:
    verified = latest_verified(root)
    verified_id = None if verified is None else verified.get("backup_id")
    backups = [item for item in list_backups(root) if item.get("verification_status") in {"integrity_checked", "restore_tested"}]
    backups.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    for item in backups[keep:]:
        backup_id = item.get("backup_id")
        if not backup_id or backup_id == verified_id or not str(backup_id).startswith(BACKUP_PREFIX):
            continue
        target = root / str(backup_id)
        if target.is_dir() and (target / MANIFEST_NAME).is_file():
            shutil.rmtree(target, ignore_errors=True)


def load_manifest(backup_id: str, backup_dir: Optional[str | Path] = None) -> Dict[str, Any]:
    if not backup_id.startswith(BACKUP_PREFIX) or "/" in backup_id or "\\" in backup_id:
        raise BackupError("Ugyldig backup-ID.", "invalid_backup")
    path = _backup_root(backup_dir) / backup_id / MANIFEST_NAME
    if not path.is_file():
        raise BackupError("Backupmanifest mangler.", "manifest_missing")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BackupError("Backupmanifestet er ugyldig.", "invalid_manifest") from exc
    if manifest.get("created_by") != "treningsanalyse-backup" or manifest.get("format_version") != FORMAT_VERSION:
        raise BackupError("Backupmanifestet er ugyldig.", "invalid_manifest")
    return manifest


def verify_files(backup_id: str, backup_dir: Optional[str | Path] = None) -> Dict[str, Any]:
    manifest = load_manifest(backup_id, backup_dir)
    root = _backup_root(backup_dir) / backup_id
    problems = []
    for item in manifest.get("files") or []:
        path = root / item["path"]
        if not path.is_file():
            problems.append(f"mangler {item['path']}")
            continue
        if _sha256(path) != item.get("sha256"):
            problems.append(f"avvik i {item['path']}")
    return {"ok": not problems, "problems": problems, "manifest": manifest}


def _table_count(conn: sqlite3.Connection, table: str) -> Optional[int]:
    try:
        row = conn.execute(f"SELECT count(*) FROM {table}").fetchone()
        return int(row[0]) if row else 0
    except sqlite3.Error:
        return None


def restore_to_isolated(
    backup_id: str,
    destination: str | Path,
    *,
    backup_dir: Optional[str | Path] = None,
    expected_schema: Optional[str] = None,
) -> Dict[str, Any]:
    """Gjenopprett til separat datarot. Skriver ikke til produksjon og kontakter ikke Garmin."""
    checked = verify_files(backup_id, backup_dir)
    if not checked["ok"]:
        raise BackupError("Backupen besto ikke filkontrollen: " + "; ".join(checked["problems"]), "integrity_failed")
    manifest = checked["manifest"]
    source = _backup_root(backup_dir) / backup_id
    dest = Path(destination)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    data_dest = dest / "data"
    data_dest.mkdir()
    shutil.copy2(source / "treningsanalyse.db", data_dest / "treningsanalyse.db")
    restored_files = ["data/treningsanalyse.db"]
    missing_links = []
    for item in manifest.get("files") or []:
        relative = item["path"]
        if relative in {"treningsanalyse.db", "config_public.json"}:
            continue
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        src = source / relative
        if not src.is_file():
            missing_links.append(relative)
            continue
        shutil.copy2(src, target)
        restored_files.append(relative)
    if (source / "config_public.json").is_file():
        shutil.copy2(source / "config_public.json", dest / "config_public.json")

    db_path = data_dest / "treningsanalyse.db"
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()
        schema = None
        try:
            row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
            schema = None if row is None else str(row[0])
        except sqlite3.Error:
            schema = None
        reads = {
            "activities": _table_count(conn, "activities"),
            "sleep": _table_count(conn, "sleep"),
            "training_plans": _table_count(conn, "training_plans"),
            "session_type_reviews": _table_count(conn, "session_type_reviews"),
            "recommendation_records": _table_count(conn, "recommendation_records"),
        }
        try:
            foreign_key_issues = len(conn.execute("PRAGMA foreign_key_check").fetchall())
        except sqlite3.Error:
            foreign_key_issues = None
        sample_activity = None
        try:
            sample = conn.execute("SELECT activity_id FROM activities LIMIT 1").fetchone()
            sample_activity = None if sample is None else "present"
        except sqlite3.Error:
            sample_activity = None
    finally:
        conn.close()

    schema_ok = True
    schema_note = None
    wanted = expected_schema or manifest.get("schema_revision")
    if wanted and schema and schema != wanted:
        schema_ok = False
        schema_note = f"Skjema {schema} er ikke kompatibelt med forventet {wanted}."
    parquet = data_dest / "activity_details.parquet"
    report = {
        "ok": integrity and integrity[0] == "ok" and schema_ok and not missing_links and foreign_key_issues in {0, None},
        "backup_id": backup_id,
        "destination": str(dest),
        "integrity": None if integrity is None else integrity[0],
        "schema_revision": schema,
        "schema_compatible": schema_ok,
        "schema_note": schema_note,
        "reads": reads,
        "sample_activity": sample_activity,
        "restored_files": restored_files,
        "missing_links": missing_links,
        "parquet_present": parquet.is_file(),
        "foreign_key_issues": foreign_key_issues,
        "garmin_called": False,
        "notifications_sent": False,
        "production_written": False,
        "requires_relogin": _public_config()["requires_relogin"],
    }
    if report["ok"]:
        manifest_path = source / MANIFEST_NAME
        manifest["verification_status"] = "restore_tested"
        manifest["restore_tested_at"] = _now().isoformat()
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def preview_restore(backup_id: str, *, backup_dir: Optional[str | Path] = None, database_url: Optional[str] = None) -> Dict[str, Any]:
    manifest = load_manifest(backup_id, backup_dir)
    db_path = path_from_sqlite_url(database_url or settings.DATABASE_URL)
    current_schema = _schema_revision(db_path) if db_path and db_path.exists() else None
    newer = []
    if db_path and db_path.exists():
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            current_activities = _table_count(conn, "activities") or 0
        finally:
            conn.close()
        backup_db = _backup_root(backup_dir) / backup_id / "treningsanalyse.db"
        backup_conn = sqlite3.connect(f"file:{backup_db}?mode=ro", uri=True)
        try:
            backup_activities = _table_count(backup_conn, "activities") or 0
        finally:
            backup_conn.close()
        if current_activities > backup_activities:
            newer.append(f"{current_activities - backup_activities} nyere aktiviteter kan gå tapt.")
    compatible = current_schema is None or manifest.get("schema_revision") in {None, current_schema}
    return {
        "backup_id": backup_id,
        "created_at": manifest.get("created_at"),
        "schema_revision": manifest.get("schema_revision"),
        "current_schema": current_schema,
        "replaces": ["database", "lokale kildefiler i datamappen", "FIT-filer"],
        "newer_data_at_risk": newer,
        "compatible": compatible,
        "verification_status": manifest.get("verification_status"),
        "requires_confirmation": True,
    }


def activate_restore(
    backup_id: str,
    *,
    confirm: bool,
    backup_dir: Optional[str | Path] = None,
    data_dir: Optional[str | Path] = None,
    database_url: Optional[str] = None,
) -> Dict[str, Any]:
    if not confirm:
        raise BackupError("Gjenoppretting krever eksplisitt bekreftelse.", "confirmation_required")
    preview = preview_restore(backup_id, backup_dir=backup_dir, database_url=database_url)
    if not preview["compatible"]:
        raise BackupError("Backupens skjema er ikke kompatibelt med gjeldende database.", "schema_incompatible")
    isolated = Path(tempfile.mkdtemp(prefix="ta-restore-check-"))
    try:
        report = restore_to_isolated(backup_id, isolated, backup_dir=backup_dir, expected_schema=preview.get("schema_revision"))
        if not report["ok"]:
            raise BackupError("Restore-kandidaten besto ikke kontrollen.", "restore_invalid")
    finally:
        shutil.rmtree(isolated, ignore_errors=True)

    safety = create_backup(label="pre-restore", backup_dir=backup_dir, data_dir=data_dir, database_url=database_url)
    data_root = Path(data_dir or settings.DATA_DIR)
    db_path = path_from_sqlite_url(database_url or settings.DATABASE_URL)
    if db_path is None:
        raise BackupError("Kan ikke gjenopprette uten lokal databasefil.", "database_missing")
    staging = data_root / f".restore-{uuid4().hex[:8]}"
    rollback = data_root / f".rollback-{uuid4().hex[:8]}"
    source = _backup_root(backup_dir) / backup_id
    try:
        staging.mkdir(parents=True)
        rollback.mkdir(parents=True)
        shutil.copy2(source / "treningsanalyse.db", staging / "treningsanalyse.db")
        for item in load_manifest(backup_id, backup_dir).get("files") or []:
            relative = item["path"]
            if not relative.startswith("data/"):
                continue
            target = staging / relative[len("data/"):]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / relative, target)
        # Bevar nåværende filer før utskifting.
        if db_path.exists():
            shutil.copy2(db_path, rollback / "treningsanalyse.db")
        for source_file, relative in _iter_data_files(data_root, Path(settings.FIT_DATA_DIR or data_root / "fit")):
            target = rollback / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_file, target)
        _replace_path(staging / "treningsanalyse.db", db_path)
        for wal_name in (f"{db_path.name}-wal", f"{db_path.name}-shm"):
            wal = db_path.with_name(wal_name)
            if wal.exists():
                wal.unlink()
        fit_root = Path(settings.FIT_DATA_DIR or data_root / "fit")
        for item in load_manifest(backup_id, backup_dir).get("files") or []:
            relative = item["path"]
            if not relative.startswith("fit/"):
                continue
            source_fit = source / relative
            destination = fit_root / relative[len("fit/"):]
            destination.parent.mkdir(parents=True, exist_ok=True)
            staging_fit = staging / relative
            staging_fit.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_fit, staging_fit)
            _replace_path(staging_fit, destination)
        for restored in staging.rglob("*"):
            if not restored.is_file() or restored.name == "treningsanalyse.db":
                continue
            relative = restored.relative_to(staging)
            if relative.parts and relative.parts[0] == "fit":
                continue
            destination = data_root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            _replace_path(restored, destination)
        return {"ok": True, "backup_id": backup_id, "safety_backup_id": safety["backup_id"], "preview": preview}
    except Exception as exc:
        if (rollback / "treningsanalyse.db").exists():
            shutil.copy2(rollback / "treningsanalyse.db", db_path)
        for saved in rollback.rglob("*"):
            if saved.is_file() and saved.name != "treningsanalyse.db":
                relative = saved.relative_to(rollback)
                destination = data_root / relative if not str(relative).startswith("data") else data_root / Path(*relative.parts[1:])
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(saved, destination)
        raise BackupError("Aktivering feilet. Forrige tilstand er tilbakeført.", "activation_failed") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(rollback, ignore_errors=True)


def backup_status(backup_dir: Optional[str | Path] = None) -> Dict[str, Any]:
    root = _backup_root(backup_dir)
    backups = list_backups(root)
    latest = backups[0] if backups else None
    verified = latest_verified(root)
    stale = True
    if latest and latest.get("created_at"):
        try:
            created = datetime.fromisoformat(latest["created_at"])
            stale = (_now() - created).total_seconds() > 36 * 3600
        except ValueError:
            stale = True
    same = None if latest is None else latest.get("same_storage_as_data")
    return {
        "backup_dir": str(root),
        "same_storage_as_data": same,
        "same_disk_warning": (
            "Backup på samme disk beskytter ikke mot diskhavari."
            if same else None
        ),
        "latest": latest,
        "latest_verified_restore": verified,
        "stale": stale if latest else True,
        "retention": _retention_keep(),
        "created": latest is not None,
        "integrity_checked": bool(latest and latest.get("verification_status") in {"integrity_checked", "restore_tested"}),
        "restore_tested": bool(verified),
        "status_label": (
            "Gjenoppretting testet" if verified and latest and verified.get("backup_id") == latest.get("backup_id")
            else "Filintegritet kontrollert" if latest
            else "Ingen backup"
        ),
    }
