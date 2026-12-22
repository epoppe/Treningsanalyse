#!/usr/bin/env python3
"""Skrivebeskyttet verifisering av beslutningsgrunnlaget.

Åpner en eksisterende SQLite-database med mode=ro og query_only.
Oppretter ikke database, migrerer ikke og kaller ikke Garmin.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
from datetime import date
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.services.training_decision_basis_service import (  # noqa: E402
    ReadOnlyActivityStorage,
    build_decision_basis_report,
    render_terminal_report,
    resolve_data_origin,
)


def resolve_database_path(value: str) -> Path:
    """Godta både POSIX- og Windows-stier. Oppretter aldri en manglende fil."""
    given = Path(value).expanduser()
    if given.is_file():
        return given
    if "\\" in value:
        converted = Path(value.replace("\\", os.sep)).expanduser()
        if converted.is_file():
            return converted
    return given


REQUIRED_TABLES = (
    "activities",
    "sync_state",
    "steady_running_segment_state",
    "steady_running_segments",
    "lactate_threshold_history",
    "session_type_reviews",
)
REQUIRED_ACTIVITY_COLUMNS = ("local_start_date", "original_tss", "duration")


def desktop_data_dir_candidates() -> list[Path]:
    """Finn eksisterende desktop-datamapper. Oppretter ingen kataloger."""
    override = os.environ.get("TRAININGSANALYSE_DATA_DIR")
    if override:
        return [Path(override).expanduser() / "data"]
    candidates: list[Path] = []
    local = os.environ.get("LOCALAPPDATA")
    roaming = os.environ.get("APPDATA")
    if local:
        candidates.append(Path(local) / "Treningsanalyse" / "data")
        candidates.append(Path(local) / "treningsanalyse-desktop" / "data")
    if roaming:
        candidates.append(Path(roaming) / "treningsanalyse-desktop" / "data")
        candidates.append(Path(roaming) / "Treningsanalyse" / "data")
    return candidates


def resolve_desktop_data_dir() -> Path | None:
    for data_dir in desktop_data_dir_candidates():
        if (data_dir / "treningsanalyse.db").is_file():
            return data_dir
    return None


def inspect_schema(database_path: Path) -> dict[str, object]:
    connection = sqlite3.connect(sqlite_readonly_uri(database_path), uri=True)
    try:
        connection.execute("PRAGMA query_only=ON")
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        missing = [name for name in REQUIRED_TABLES if name not in tables]
        if "activities" in tables:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(activities)")}
            missing.extend(
                f"activities.{column}"
                for column in REQUIRED_ACTIVITY_COLUMNS
                if column not in columns
            )
        alembic = None
        if "alembic_version" in tables:
            row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
            alembic = None if row is None else str(row[0])
        return {"alembic_version": alembic, "missing": missing, "compatible": not missing}
    finally:
        connection.close()


def sqlite_readonly_uri(database_path: Path) -> str:
    return database_path.expanduser().resolve().as_uri() + "?mode=ro"


def open_readonly_session(database_path: Path):
    if not database_path.is_file():
        raise FileNotFoundError("Databasen finnes ikke. Ingen ny database ble opprettet.")

    def creator():
        connection = sqlite3.connect(sqlite_readonly_uri(database_path), uri=True)
        connection.execute("PRAGMA query_only=ON")
        return connection

    engine = create_engine("sqlite://", creator=creator)
    return sessionmaker(bind=engine)(), engine


def _resolved(path: Path) -> Path:
    return path.expanduser().resolve()


def _same_file(left: Path, right: Path) -> bool:
    left_resolved = _resolved(left)
    right_resolved = _resolved(right)
    if os.path.normcase(str(left_resolved)) == os.path.normcase(str(right_resolved)):
        return True
    try:
        return left_resolved.exists() and right_resolved.exists() and os.path.samefile(left_resolved, right_resolved)
    except OSError:
        return False


def protected_source_paths(database_path: Path, data_dir: Path | None) -> list[Path]:
    database = Path(database_path)
    protected = [
        database,
        Path(str(database) + "-wal"),
        Path(str(database) + "-shm"),
    ]
    if data_dir is not None:
        root = Path(data_dir)
        protected.extend(
            [
                root / "activity_details.parquet",
                root / "activities.parquet",
                root / "heart_rate.parquet",
                root / "hrv.parquet",
                root / "resting_heart_rate.parquet",
            ]
        )
        fit_dir = root.parent / "fit" if root.name == "data" else root / "fit"
        protected.append(fit_dir)
        cache_dir = root.parent / "cache" if root.name == "data" else root / "cache"
        protected.append(cache_dir)
    return protected


def validate_output_path(output_json: str | None, database_path: Path, data_dir: Path | None) -> None:
    if not output_json:
        return
    output = Path(output_json)
    for source in protected_source_paths(database_path, data_dir):
        if _same_file(output, source):
            raise ValueError("Rapportstien ville overskrevet en kildefil.")
        protected_dirs = []
        if source.exists() and source.is_dir():
            protected_dirs.append(source)
        if data_dir is not None:
            protected_dirs.append(Path(data_dir))
        for directory in protected_dirs:
            try:
                if _resolved(output).is_relative_to(_resolved(directory)):
                    raise ValueError("Rapportstien ligger inne i en beskyttet datamappe.")
            except AttributeError:
                resolved_output = str(_resolved(output))
                resolved_directory = str(_resolved(directory))
                if resolved_output.startswith(resolved_directory + os.sep):
                    raise ValueError("Rapportstien ligger inne i en beskyttet datamappe.")


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Skrivebeskyttet verifisering av beslutningsgrunnlaget")
    parser.add_argument("--database", default=None, help="Sti til eksisterende SQLite-database")
    parser.add_argument("--data-dir", default=None, help="Katalog med lokale datafiler")
    parser.add_argument(
        "--desktop-data",
        action="store_true",
        help="Bruk eksisterende desktop-database fra TRAININGSANALYSE_DATA_DIR, LOCALAPPDATA eller APPDATA",
    )
    parser.add_argument("--as-of-date", default=None, help="Referansedato, YYYY-MM-DD")
    parser.add_argument("--months", type=int, default=36)
    parser.add_argument("--target-hr-bpm", type=float, default=150)
    parser.add_argument("--output-json", default=None)
    parser.add_argument("--confirm-user-data", action="store_true")
    parser.add_argument(
        "--data-origin",
        default="UNKNOWN",
        choices=("SYNTHETIC", "DEVELOPMENT", "UNKNOWN"),
        help="Brukes bare når --confirm-user-data ikke er satt",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.desktop_data:
        data_dir = resolve_desktop_data_dir()
        if data_dir is None:
            print("Fant ingen eksisterende desktop-database. Ingen ny database ble opprettet.", file=sys.stderr)
            return 2
        database_path = data_dir / "treningsanalyse.db"
        if args.data_dir:
            data_dir = Path(args.data_dir)
    elif args.database:
        database_path = resolve_database_path(args.database)
        data_dir = Path(args.data_dir) if args.data_dir else None
    else:
        print("Oppgi --database eller --desktop-data.", file=sys.stderr)
        return 2
    print(f"Database: {database_path}")
    if data_dir is not None:
        print(f"Datakatalog: {data_dir}")
    if not database_path.is_file():
        print("Databasen finnes ikke. Ingen ny database ble opprettet.", file=sys.stderr)
        return 2
    try:
        validate_output_path(args.output_json, database_path, data_dir)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    schema = inspect_schema(database_path)
    if not schema["compatible"]:
        print(
            "Databaseskjemaet er eldre enn analysen. Valideringen migrerer ikke databasen.",
            file=sys.stderr,
        )
        print("Mangler: " + ", ".join(str(item) for item in schema["missing"]), file=sys.stderr)
        if args.output_json:
            origin = resolve_data_origin(confirm_user_data=args.confirm_user_data, data_origin=args.data_origin)
            report = {
                "schema_version": "training_decision_basis_v1",
                "data_origin": origin,
                "status": "TECHNICAL_ERROR",
                "schema": schema,
                "limitation": "Manglende skjema er en teknisk hindring. Rapporten er ikke en treningsanbefaling.",
            }
            atomic_write_text(Path(args.output_json), json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        return 3

    as_of = date.fromisoformat(args.as_of_date) if args.as_of_date else date.today()
    origin = resolve_data_origin(confirm_user_data=args.confirm_user_data, data_origin=args.data_origin)
    session = None
    engine = None
    query_count = [0]
    try:
        session, engine = open_readonly_session(database_path)

        def count_query(conn, cursor, statement, parameters, context, executemany):
            query_count[0] += 1

        event.listen(engine, "before_cursor_execute", count_query)
        storage = ReadOnlyActivityStorage(data_dir) if data_dir else None
        report = build_decision_basis_report(
            session,
            as_of=as_of,
            months=args.months,
            target_hr_bpm=args.target_hr_bpm,
            data_origin=origin,
            storage=storage,
            query_count=query_count,
        )
    except Exception:
        print("Valideringen feilet. Ingen rå teknisk detalj skrives til rapporten.", file=sys.stderr)
        return 1
    finally:
        if session is not None:
            session.close()
        if engine is not None:
            engine.dispose()

    print(render_terminal_report(report))
    if args.output_json:
        atomic_write_text(Path(args.output_json), json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
