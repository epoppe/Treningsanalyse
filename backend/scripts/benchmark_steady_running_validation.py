#!/usr/bin/env python3
"""Reproduserbar ytelsesmåling av valideringen. Ikke en CI-test."""
from __future__ import annotations

import argparse
import json
import resource
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.database.models.activity import Activity, ActivityType  # noqa: E402
from scripts.validate_steady_running_segments import build_report  # noqa: E402

REFERENCE_TIME = datetime(2026, 12, 20, 12, 0, 0)


def write_dataset(folder: Path, count: int) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    database = folder / "treningsanalyse.db"
    parquet = folder / "activity_details.parquet"
    if database.exists():
        database.unlink()
    engine = create_engine(f"sqlite:///{database}")
    ActivityType.__table__.create(engine)
    Activity.__table__.create(engine)
    session = sessionmaker(bind=engine)()
    session.add(ActivityType(id=1, type_key="running", type_name="Running"))
    frames = []
    start_base = datetime(2026, 12, 1, 8, 0, 0)
    for index in range(count):
        activity_id = 1000 + index
        duration = 30 * 60 + (index % 31) * 60
        session.add(
            Activity(
                activity_id=str(activity_id),
                activity_name="Bench run",
                start_time=start_base + timedelta(hours=index),
                duration=float(duration),
                activity_type_id=1,
                detailed_metrics={"blob": "x" * 4000},
            )
        )
        rows = duration + 1
        frames.append(
            pd.DataFrame(
                {
                    "activity_id": activity_id,
                    "timestamp": [start_base + timedelta(seconds=offset) for offset in range(rows)],
                    "speed": 3.0,
                    "heart_rate": 145.0,
                    "distance": [3.0 * offset for offset in range(rows)],
                    "altitude": 40.0,
                    "cadence": 82.0,
                    "temperature": 10.0,
                    "latitude": 59.9,
                    "longitude": 10.7,
                }
            )
        )
    session.commit()
    session.close()
    engine.dispose()
    pd.concat(frames, ignore_index=True).to_parquet(parquet, index=False)


def measure(folder: Path) -> dict:
    started = time.perf_counter()
    report = build_report(
        database_path=folder / "treningsanalyse.db",
        data_dir=folder,
        days=180,
        limit=1000,
        activity_id=None,
        reference_time=REFERENCE_TIME,
    )
    elapsed = time.perf_counter() - started
    performance = report.get("performance") or {}
    return {
        "examined_activities": report["examined_activities"],
        "total_segments": report["total_segments"],
        "approved_segment_seconds": report["approved_segment_seconds"],
        "median_speed_kmh": report["median_speed_kmh"],
        "median_heart_rate": report["median_heart_rate"],
        "elapsed_seconds": round(elapsed, 4),
        "parquet_read_seconds": performance.get("parquet_read_seconds"),
        "parquet_read_count": performance.get("parquet_read_count"),
        "database_query_count": performance.get("database_query_count"),
        "maxrss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark for validering av løpssegmenter")
    parser.add_argument("--data-root", default="/tmp/steady-bench")
    parser.add_argument("--sizes", default="10,50,100")
    parser.add_argument("--reuse", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.data_root)
    results = {}
    for raw_size in args.sizes.split(","):
        size = int(raw_size)
        folder = root / f"n{size}"
        if not args.reuse or not (folder / "activity_details.parquet").exists():
            write_dataset(folder, size)
        results[str(size)] = measure(folder)
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
