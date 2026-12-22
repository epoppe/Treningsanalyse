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
    parser.add_argument("--database", required=True, help="Sti til eksisterende SQLite-database")
    parser.add_argument("--data-dir", default=None, help="Katalog med lokale datafiler")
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
    database_path = resolve_database_path(args.database)
    data_dir = Path(args.data_dir) if args.data_dir else None
    print(f"Database: {database_path}")
    if not database_path.is_file():
        print("Databasen finnes ikke. Ingen ny database ble opprettet.", file=sys.stderr)
        return 2
    try:
        validate_output_path(args.output_json, database_path, data_dir)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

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
