#!/usr/bin/env python3
"""Skrivebeskyttet validering av stabile løpssegmenter.

Leser lokal database og normaliserte FIT-serier. Skriver bare rapportfiler
som er eksplisitt bestilt med --output-json eller --output-csv.
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import joinedload, sessionmaker

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.database.models.activity import Activity  # noqa: E402
from app.layers.normalized import load_fit_series  # noqa: E402
from app.services.steady_running_segment_service import (  # noqa: E402
    ALGORITHM_VERSION,
    identify_steady_running_segments,
)
from app.utils.activity_filters import apply_running_activity_filter  # noqa: E402

SPEED_BUCKETS = (
    ("under_9", None, 9.0),
    ("9_10", 9.0, 10.0),
    ("10_11", 10.0, 11.0),
    ("11_12", 11.0, 12.0),
    ("12_13", 12.0, 13.0),
    ("13_14", 13.0, 14.0),
    ("14_15", 14.0, 15.0),
    ("15_16", 15.0, 16.0),
    ("16_plus", 16.0, None),
)

LONG_RUN_SECONDS = 30 * 60
LOW_COVERAGE_SHARE = 0.25
GPS_SPIKE_FLAG = 5
DATA_GAP_FLAG = 3
MISSING_COVERAGE_PCT = 90.0


class ReadOnlyFitStorage:
    """Leser activity_details.parquet uten å opprette eller oppdatere filer."""

    def __init__(self, data_dir: Path):
        self.activity_details_file = Path(data_dir) / "activity_details.parquet"

    def get_activity_details(self, activity_id: int) -> Optional[pd.DataFrame]:
        if not self.activity_details_file.exists():
            return None
        try:
            import pyarrow.parquet as pq

            table = pq.read_table(
                self.activity_details_file,
                filters=[("activity_id", "==", int(activity_id))],
            )
            if table.num_rows == 0:
                return None
            frame = table.to_pandas()
            if "timestamp" not in frame.columns and frame.index.name == "timestamp":
                frame = frame.reset_index()
            if "timestamp" in frame.columns:
                frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True).dt.tz_convert(None)
            return frame.reset_index(drop=True)
        except Exception:
            return None


def _readonly_session(database_path: Path):
    def creator():
        return sqlite3.connect(f"file:{database_path}?mode=ro", uri=True)

    engine = create_engine("sqlite://", creator=creator)
    return sessionmaker(bind=engine)(), engine


def _bucket_for_speed(speed_kmh: Optional[float]) -> Optional[str]:
    if speed_kmh is None:
        return None
    for name, low, high in SPEED_BUCKETS:
        if low is not None and speed_kmh < low:
            continue
        if high is not None and speed_kmh >= high:
            continue
        return name
    return None


def _median(values: List[float]) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[middle])
    return float((ordered[middle - 1] + ordered[middle]) / 2.0)


def _share(numerator: float, denominator: float) -> Optional[float]:
    if denominator <= 0:
        return None
    return round(numerator / denominator, 4)


def _quality_notes(activity_id: str, duration: float, result: Dict[str, Any]) -> List[Dict[str, Any]]:
    diagnostics = result["diagnostics"]
    notes: List[Dict[str, Any]] = []
    approved = diagnostics.get("approved_segments", 0)
    unknown = diagnostics.get("grade_unknown_segments", 0)
    post = float(diagnostics.get("post_warmup_duration_seconds") or 0.0)
    approved_duration = float(diagnostics.get("approved_duration_seconds") or 0.0)
    coverage = None if post <= 0 else approved_duration / post
    missing_altitude = (diagnostics.get("altitude_coverage_pct") or 0.0) < MISSING_COVERAGE_PCT
    missing_hr = (diagnostics.get("heart_rate_coverage_pct") or 0.0) < MISSING_COVERAGE_PCT
    missing_speed = (diagnostics.get("speed_coverage_pct") or 0.0) < 95.0
    gaps = int(diagnostics.get("data_gap_count") or 0)
    spikes = int(diagnostics.get("gps_spike_count") or 0)
    rejections = diagnostics.get("rejections") or {}
    variation = (
        rejections.get("SPEED_UNSTABLE", 0)
        + rejections.get("VARIABLE_TERRAIN", 0)
        + rejections.get("EXCESSIVE_GRADE", 0)
        + rejections.get("STOP_DETECTED", 0)
    )

    if duration >= LONG_RUN_SECONDS and approved == 0:
        notes.append(
            {
                "activity_id": activity_id,
                "kind": "observation",
                "code": "LONG_RUN_WITHOUT_APPROVED_SEGMENTS",
                "detail": "Lang løpetur uten godkjente segmenter med kjent høyde.",
            }
        )
    if coverage is not None and coverage < LOW_COVERAGE_SHARE:
        notes.append(
            {
                "activity_id": activity_id,
                "kind": "observation",
                "code": "LOW_SEGMENT_COVERAGE",
                "detail": "Lav segmentdekning er et observasjonspunkt, ikke i seg selv en feil.",
            }
        )
    if gaps >= DATA_GAP_FLAG or spikes >= GPS_SPIKE_FLAG:
        notes.append(
            {
                "activity_id": activity_id,
                "kind": "data_quality",
                "code": "GPS_OR_DATA_GAPS",
                "detail": f"Datagap={gaps}, GPS-spikes={spikes}.",
            }
        )
    if missing_altitude:
        notes.append(
            {
                "activity_id": activity_id,
                "kind": "missing_data",
                "code": "MISSING_ALTITUDE",
                "detail": "Høydedekningen er under 90 %.",
            }
        )
    if missing_hr or missing_speed:
        notes.append(
            {
                "activity_id": activity_id,
                "kind": "missing_data",
                "code": "MISSING_HEART_RATE_OR_SPEED",
                "detail": "Puls- eller hastighetsgrunnlaget er mangelfullt.",
            }
        )
    if (
        approved == 0
        and not missing_altitude
        and not missing_hr
        and not missing_speed
        and variation > 0
    ):
        notes.append(
            {
                "activity_id": activity_id,
                "kind": "variation",
                "code": "LEGITIMATE_VARIATION",
                "detail": "Manglende segmenter kan skyldes fart, terreng eller stopp, ikke nødvendigvis datamangel.",
            }
        )
    return notes


def build_report(
    *,
    database_path: Path,
    data_dir: Path,
    days: int,
    limit: int,
    activity_id: Optional[str],
) -> Dict[str, Any]:
    started = time.perf_counter()
    session, engine = _readonly_session(database_path)
    storage = ReadOnlyFitStorage(data_dir)
    activities_out: List[Dict[str, Any]] = []
    quality: List[Dict[str, Any]] = []
    rejections: Dict[str, int] = {}
    buckets = {
        name: {"segments": 0, "activities": set(), "approved_seconds": 0.0}
        for name, _low, _high in SPEED_BUCKETS
    }
    durations: List[float] = []
    speeds: List[float] = []
    heart_rates: List[float] = []
    examined = 0
    with_fit = 0
    without_fit = 0
    with_segments = 0
    without_segments = 0
    total_segments = 0
    unknown_segments = 0
    analyzed_seconds = 0.0
    approved_seconds = 0.0
    approved_distance = 0.0
    post_warmup_seconds = 0.0
    analyzable_seconds = 0.0
    errors = 0

    try:
        query = session.query(Activity).options(joinedload(Activity.activity_type))
        query = apply_running_activity_filter(query, include_treadmill=False)
        if activity_id:
            query = query.filter(Activity.activity_id == str(activity_id))
        else:
            cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
            query = query.filter(Activity.start_time >= cutoff)
        rows = query.order_by(Activity.start_time.desc()).limit(limit).all()

        for activity in rows:
            examined += 1
            activity_started = time.perf_counter()
            type_key = activity.activity_type.type_key if activity.activity_type else ""
            row: Dict[str, Any] = {
                "activity_id": str(activity.activity_id),
                "start_time": activity.start_time.isoformat() if activity.start_time else None,
                "activity_type_key": type_key,
                "has_fit_series": False,
                "error": None,
            }
            try:
                try:
                    numeric_id = int(activity.activity_id)
                except (TypeError, ValueError):
                    without_fit += 1
                    row["error"] = "activity_id er ikke numerisk og kan ikke slås opp i FIT-serien"
                    row["elapsed_seconds"] = round(time.perf_counter() - activity_started, 4)
                    activities_out.append(row)
                    continue
                frame = load_fit_series(
                    numeric_id,
                    storage,
                    activity=None,
                    allow_raw_materialize=False,
                )
                if frame is None or frame.empty:
                    without_fit += 1
                    row["elapsed_seconds"] = round(time.perf_counter() - activity_started, 4)
                    activities_out.append(row)
                    continue
                with_fit += 1
                row["has_fit_series"] = True
                result = identify_steady_running_segments(
                    activity.activity_id,
                    frame,
                    activity_type_key=type_key or "running",
                )
                diagnostics = result["diagnostics"]
                segments = result["segments"]
                unknown = result["grade_unknown_segments"]
                duration = float(diagnostics.get("activity_duration_seconds") or 0.0)
                analyzed_seconds += duration
                post_warmup_seconds += float(diagnostics.get("post_warmup_duration_seconds") or 0.0)
                analyzable_seconds += float(diagnostics.get("analyzable_duration_seconds") or 0.0)
                approved_seconds += float(diagnostics.get("approved_duration_seconds") or 0.0)
                approved_distance += float(diagnostics.get("approved_distance_m") or 0.0)
                total_segments += len(segments)
                unknown_segments += len(unknown)
                if segments:
                    with_segments += 1
                else:
                    without_segments += 1
                for reason, count in (diagnostics.get("rejections") or {}).items():
                    rejections[reason] = rejections.get(reason, 0) + int(count)
                for segment in segments:
                    durations.append(float(segment["duration_seconds"]))
                    if segment.get("mean_speed_kmh") is not None:
                        speeds.append(float(segment["mean_speed_kmh"]))
                    if segment.get("mean_heart_rate") is not None:
                        heart_rates.append(float(segment["mean_heart_rate"]))
                    bucket = _bucket_for_speed(segment.get("mean_speed_kmh"))
                    if bucket:
                        buckets[bucket]["segments"] += 1
                        buckets[bucket]["activities"].add(str(activity.activity_id))
                        buckets[bucket]["approved_seconds"] += float(segment["duration_seconds"])
                quality.extend(_quality_notes(str(activity.activity_id), duration, result))
                row.update(
                    {
                        "activity_duration_seconds": duration,
                        "approved_segments": len(segments),
                        "grade_unknown_segments": len(unknown),
                        "approved_duration_seconds": diagnostics.get("approved_duration_seconds"),
                        "approved_distance_m": diagnostics.get("approved_distance_m"),
                        "share_of_activity": _share(
                            float(diagnostics.get("approved_duration_seconds") or 0.0),
                            duration,
                        ),
                        "share_after_warmup": _share(
                            float(diagnostics.get("approved_duration_seconds") or 0.0),
                            float(diagnostics.get("post_warmup_duration_seconds") or 0.0),
                        ),
                        "share_of_analyzable": _share(
                            float(diagnostics.get("approved_duration_seconds") or 0.0),
                            float(diagnostics.get("analyzable_duration_seconds") or 0.0),
                        ),
                        "rejections": diagnostics.get("rejections"),
                    }
                )
            except Exception as exc:  # Én aktivitet skal ikke stoppe valideringen.
                errors += 1
                row["error"] = str(exc)
            row["elapsed_seconds"] = round(time.perf_counter() - activity_started, 4)
            activities_out.append(row)
    finally:
        session.close()
        engine.dispose()

    bucket_report = {
        name: {
            "segments": payload["segments"],
            "activities": len(payload["activities"]),
            "approved_seconds": round(payload["approved_seconds"], 3),
        }
        for name, payload in buckets.items()
    }
    elapsed = time.perf_counter() - started
    return {
        "algorithm_version": ALGORITHM_VERSION,
        "read_only": True,
        "days": days,
        "limit": limit,
        "activity_id": activity_id,
        "examined_activities": examined,
        "activities_with_fit": with_fit,
        "activities_without_fit": without_fit,
        "activities_with_approved_segments": with_segments,
        "activities_without_approved_segments": without_segments,
        "activity_errors": errors,
        "total_segments": total_segments,
        "grade_unknown_segments": unknown_segments,
        "analyzed_running_seconds": round(analyzed_seconds, 3),
        "approved_segment_seconds": round(approved_seconds, 3),
        "approved_distance_m": round(approved_distance, 2),
        "median_segment_duration_seconds": _median(durations),
        "median_speed_kmh": _median(speeds),
        "median_heart_rate": _median(heart_rates),
        "rejections": rejections,
        "share_of_activity": _share(approved_seconds, analyzed_seconds),
        "share_after_warmup": _share(approved_seconds, post_warmup_seconds),
        "share_of_analyzable": _share(approved_seconds, analyzable_seconds),
        "denominators": {
            "share_of_activity": "Godkjent tid med kjent høyde delt på analysert FIT-varighet.",
            "share_after_warmup": "Samme teller delt på tid etter 600 sekunders oppvarming.",
            "share_of_analyzable": (
                "Samme teller delt på tid etter oppvarming, minus dokumenterte stopp, "
                "stabilisering og datagap over 5 sekunder."
            ),
        },
        "speed_buckets_kmh": bucket_report,
        "quality_notes": quality,
        "elapsed_seconds": round(elapsed, 4),
        "activities": activities_out,
    }


def _print_report(report: Dict[str, Any]) -> None:
    print("=== Validering av stabile løpssegmenter ===")
    print(f"Algoritme: {report['algorithm_version']}")
    print(f"Undersøkte aktiviteter: {report['examined_activities']}")
    print(f"Med FIT-data: {report['activities_with_fit']}")
    print(f"Uten FIT-data: {report['activities_without_fit']}")
    print(f"Aktiviteter med feil: {report['activity_errors']}")
    print(f"Med godkjente segmenter: {report['activities_with_approved_segments']}")
    print(f"Uten godkjente segmenter: {report['activities_without_approved_segments']}")
    print(f"Segmenter: {report['total_segments']}")
    print(f"Segmenter med ukjent høyde: {report['grade_unknown_segments']}")
    print(f"Analysert løpetid (s): {report['analyzed_running_seconds']}")
    print(f"Godkjent segmenttid (s): {report['approved_segment_seconds']}")
    print(f"Godkjent distanse (m): {report['approved_distance_m']}")
    print(f"Andel av aktiviteten: {report['share_of_activity']}")
    print(f"Andel etter oppvarming: {report['share_after_warmup']}")
    print(f"Andel av analyserbar tid: {report['share_of_analyzable']}")
    print(f"Beregningstid (s): {report['elapsed_seconds']}")
    print("Hastighetsintervaller:")
    for name, payload in report["speed_buckets_kmh"].items():
        print(
            f"  {name}: segmenter={payload['segments']} "
            f"aktiviteter={payload['activities']} tid={payload['approved_seconds']}"
        )


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Skrivebeskyttet validering av stabile løpssegmenter")
    parser.add_argument("--days", type=int, default=180)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--activity-id", default=None)
    parser.add_argument("--output-json", default=None)
    parser.add_argument("--output-csv", default=None)
    parser.add_argument("--database", default=None, help="Valgfri sti til SQLite-database")
    parser.add_argument("--data-dir", default=None, help="Valgfri katalog med activity_details.parquet")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    if args.database and args.data_dir:
        database_path = Path(args.database)
        data_dir = Path(args.data_dir)
    else:
        from app.config import get_settings

        settings = get_settings()
        database_path = Path(args.database) if args.database else Path(settings.sqlite_db_path)
        data_dir = Path(args.data_dir) if args.data_dir else Path(settings.DATA_DIR)
    report = build_report(
        database_path=database_path,
        data_dir=data_dir,
        days=args.days,
        limit=args.limit,
        activity_id=args.activity_id,
    )
    _print_report(report)
    if args.output_json:
        Path(args.output_json).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    if args.output_csv:
        fieldnames = [
            "activity_id",
            "start_time",
            "activity_type_key",
            "has_fit_series",
            "approved_segments",
            "grade_unknown_segments",
            "approved_duration_seconds",
            "approved_distance_m",
            "share_of_activity",
            "share_after_warmup",
            "share_of_analyzable",
            "elapsed_seconds",
            "error",
        ]
        with Path(args.output_csv).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            for row in report["activities"]:
                writer.writerow(row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
