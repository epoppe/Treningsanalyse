#!/usr/bin/env python3
"""Skrivebeskyttet validering av stabile løpssegmenter.

Leser lokal database og normaliserte FIT-serier. Skriver bare rapportfiler
som er eksplisitt bestilt med --output-json eller --output-csv.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pandas as pd
from sqlalchemy import create_engine, event
from sqlalchemy.orm import contains_eager, load_only, sessionmaker

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.database.models.activity import Activity, ActivityType  # noqa: E402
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

REQUIRED_PARQUET_COLUMNS = (
    "activity_id",
    "timestamp",
    "speed",
    "heart_rate",
    "distance",
    "altitude",
)
FIT_SERIES_COLUMNS = (
    "timestamp",
    "speed",
    "heart_rate",
    "distance",
    "altitude",
    "cadence",
    "temperature",
)
ACTIVITY_STATUSES = (
    "SUCCESS",
    "NO_FIT_DATA",
    "PARQUET_NOT_FOUND",
    "PARQUET_READ_ERROR",
    "INVALID_SCHEMA",
    "INVALID_ACTIVITY_ID",
    "INVALID_TIMESERIES",
    "ANALYSIS_ERROR",
)
TIME_TOLERANCE_SECONDS = 0.01
LONG_RUN_SECONDS = 30 * 60
LOW_COVERAGE_SHARE = 0.25
GPS_SPIKE_FLAG = 5
DATA_GAP_FLAG = 3
MISSING_COVERAGE_PCT = 90.0


class ReadOnlyFitStorage:
    """Leser activity_details.parquet uten å opprette eller oppdatere filer."""

    def __init__(self, data_dir: Path):
        self.activity_details_file = Path(data_dir) / "activity_details.parquet"
        self.source_status = "SUCCESS"
        self.source_error: Optional[str] = None
        self.parquet_read_count = 0
        self._dataset = None
        self._schema_names: set[str] = set()
        self._open_source()

    def _open_source(self) -> None:
        path = self.activity_details_file
        if not path.exists():
            self.source_status = "PARQUET_NOT_FOUND"
            self.source_error = f"Fant ikke Parquet-filen {path}"
            return
        try:
            import pyarrow.dataset as ds

            self._dataset = ds.dataset(path, format="parquet")
            self._schema_names = set(self._dataset.schema.names)
            missing = [name for name in REQUIRED_PARQUET_COLUMNS if name not in self._schema_names]
            if missing:
                self.source_status = "INVALID_SCHEMA"
                self.source_error = "Parquet mangler obligatoriske kolonner: " + ", ".join(missing)
                self._dataset = None
        except Exception as exc:
            self.source_status = "PARQUET_READ_ERROR"
            self.source_error = f"Kunne ikke lese Parquet-filen: {exc}"
            self._dataset = None

    def get_activity_details(self, activity_id: int) -> Optional[pd.DataFrame]:
        frame, status, _message = self.read_activity_details(activity_id)
        if status != "SUCCESS":
            return None
        return frame

    def read_activity_details(self, activity_id: Any) -> Tuple[Optional[pd.DataFrame], str, Optional[str]]:
        if self.source_status != "SUCCESS":
            return None, self.source_status, self.source_error
        if self._dataset is None:
            return None, "PARQUET_READ_ERROR", "Parquet-datasettet er ikke åpent"
        try:
            numeric_id = int(activity_id)
        except (TypeError, ValueError):
            return None, "INVALID_ACTIVITY_ID", "activity_id er ikke numerisk"
        try:
            import pyarrow.dataset as ds

            columns = [name for name in FIT_SERIES_COLUMNS if name in self._schema_names]
            self.parquet_read_count += 1
            table = self._dataset.to_table(
                columns=columns,
                filter=ds.field("activity_id") == numeric_id,
            )
        except Exception as exc:
            return None, "PARQUET_READ_ERROR", f"Kunne ikke lese aktivitet {numeric_id}: {exc}"
        if table.num_rows == 0:
            return None, "NO_FIT_DATA", None
        frame = table.to_pandas()
        if "timestamp" not in frame.columns and frame.index.name == "timestamp":
            frame = frame.reset_index()
        if "timestamp" not in frame.columns:
            return None, "INVALID_TIMESERIES", "FIT-serien mangler timestamp"
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True)
        if frame["timestamp"].notna().sum() == 0:
            return None, "INVALID_TIMESERIES", "FIT-serien har ingen gyldige tidsstempler"
        frame["timestamp"] = frame["timestamp"].dt.tz_convert(None)
        return frame.reset_index(drop=True), "SUCCESS", None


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


def _percentile(values: List[float], percentile: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (len(ordered) - 1) * percentile
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return float(ordered[low])
    weight = rank - low
    return float(ordered[low] * (1.0 - weight) + ordered[high] * weight)


def _share(numerator: float, denominator: float) -> Optional[float]:
    if denominator <= 0:
        return None
    return round(numerator / denominator, 4)


def _quality_notes(activity_id: str, duration: float, result: Dict[str, Any]) -> List[Dict[str, Any]]:
    diagnostics = result["diagnostics"]
    notes: List[Dict[str, Any]] = []
    approved = diagnostics.get("approved_segments", 0)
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
    if approved == 0 and not missing_altitude and not missing_hr and not missing_speed and variation > 0:
        notes.append(
            {
                "activity_id": activity_id,
                "kind": "variation",
                "code": "LEGITIMATE_VARIATION",
                "detail": "Manglende segmenter kan skyldes fart, terreng eller stopp, ikke nødvendigvis datamangel.",
            }
        )
    return notes


def _reference_time(reference_time: Optional[datetime]) -> datetime:
    if reference_time is None:
        return datetime.now(timezone.utc).replace(tzinfo=None)
    if reference_time.tzinfo is not None:
        return reference_time.astimezone(timezone.utc).replace(tzinfo=None)
    return reference_time


def check_report_consistency(report: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    examined = int(report.get("examined_activities") or 0)
    analyzed = int(report.get("successfully_analyzed_activities") or 0)
    missing = int(report.get("missing_fit_activities") or 0)
    failed = int(report.get("failed_activities") or 0)
    if examined != analyzed + missing + failed:
        errors.append(
            "examined_activities stemmer ikke med successfully_analyzed_activities + "
            "missing_fit_activities + failed_activities"
        )
    with_segments = int(report.get("activities_with_approved_segments") or 0)
    without_segments = int(report.get("activities_without_approved_segments") or 0)
    if analyzed != with_segments + without_segments:
        errors.append(
            "successfully_analyzed_activities stemmer ikke med aktiviteter med og uten godkjente segmenter"
        )

    approved = float(report.get("approved_segment_seconds") or 0.0)
    analyzable = 0.0
    for row in report.get("activities") or []:
        if row.get("status") == "SUCCESS":
            analyzable += float(row.get("analyzable_duration_seconds") or 0.0)
    if approved > analyzable + TIME_TOLERANCE_SECONDS:
        errors.append(
            f"approved_segment_seconds {approved} overstiger analyserbar tid {analyzable}"
        )

    for key in ("share_of_activity", "share_after_warmup", "share_of_analyzable"):
        value = report.get(key)
        if value is None:
            continue
        if not isinstance(value, (int, float)) or value < 0 or value > 1:
            errors.append(f"{key} er utenfor 0–1: {value}")
    for row in report.get("activities") or []:
        for key in ("share_of_activity", "share_after_warmup", "share_of_analyzable"):
            if key not in row:
                continue
            value = row.get(key)
            if value is None:
                continue
            if not isinstance(value, (int, float)) or value < 0 or value > 1:
                errors.append(f"aktivitet {row.get('activity_id')} har {key} utenfor 0–1: {value}")
    return errors


def _validation_status(examined: int, analyzed: int, missing: int, failed: int, source_status: str) -> str:
    if source_status != "SUCCESS":
        return "FAILED"
    if examined == 0:
        return "NO_DATA"
    if failed == 0:
        return "SUCCESS"
    if analyzed == 0 and missing == 0:
        return "FAILED"
    return "PARTIAL_SUCCESS"


def build_report(
    *,
    database_path: Path,
    data_dir: Path,
    days: int,
    limit: int,
    activity_id: Optional[str],
    reference_time: Optional[datetime] = None,
) -> Dict[str, Any]:
    started = time.perf_counter()
    storage = ReadOnlyFitStorage(data_dir)
    activities_out: List[Dict[str, Any]] = []
    quality: List[Dict[str, Any]] = []
    rejections: Dict[str, int] = {}
    error_counts = {status: 0 for status in ACTIVITY_STATUSES if status != "SUCCESS"}
    buckets = {
        name: {"segments": 0, "activities": set(), "approved_seconds": 0.0}
        for name, _low, _high in SPEED_BUCKETS
    }
    durations: List[float] = []
    speeds: List[float] = []
    heart_rates: List[float] = []
    examined = 0
    analyzed = 0
    missing_fit = 0
    failed = 0
    with_segments = 0
    without_segments = 0
    total_segments = 0
    unknown_segments = 0
    analyzed_seconds = 0.0
    approved_seconds = 0.0
    approved_distance = 0.0
    post_warmup_seconds = 0.0
    analyzable_seconds = 0.0
    source_status = storage.source_status
    source_error = storage.source_error
    database_query_seconds = 0.0
    parquet_read_seconds = 0.0
    segment_analysis_seconds = 0.0
    database_query_count = 0
    activity_seconds: List[float] = []

    session = None
    engine = None
    query_started = time.perf_counter()
    try:
        session, engine = _readonly_session(database_path)

        def _count_query(conn, cursor, statement, parameters, context, executemany):
            nonlocal database_query_count
            database_query_count += 1

        event.listen(engine, "before_cursor_execute", _count_query)
        query = session.query(Activity)
        query = apply_running_activity_filter(query, include_treadmill=False)
        query = query.options(
            load_only(Activity.activity_id, Activity.start_time, Activity.activity_type_id),
            contains_eager(Activity.activity_type).load_only(ActivityType.id, ActivityType.type_key),
        )
        if activity_id:
            query = query.filter(Activity.activity_id == str(activity_id))
        else:
            reference = _reference_time(reference_time)
            cutoff = reference - timedelta(days=days)
            query = query.filter(Activity.start_time >= cutoff, Activity.start_time <= reference)
        rows = query.order_by(Activity.start_time.desc()).limit(limit).all()
    except Exception as exc:
        source_status = "DATABASE_READ_ERROR" if source_status == "SUCCESS" else source_status
        source_error = f"Kunne ikke lese databasen: {exc}"
        rows = []
        if session is not None:
            session.close()
        if engine is not None:
            engine.dispose()
        session = None
        engine = None
    database_query_seconds = time.perf_counter() - query_started

    try:
        for activity in rows:
            examined += 1
            activity_started = time.perf_counter()
            type_key = activity.activity_type.type_key if activity.activity_type else ""
            row: Dict[str, Any] = {
                "activity_id": str(activity.activity_id),
                "start_time": activity.start_time.isoformat() if activity.start_time else None,
                "activity_type_key": type_key,
                "has_fit_series": False,
                "status": None,
                "error": None,
            }
            try:
                read_started = time.perf_counter()
                frame, status, message = storage.read_activity_details(activity.activity_id)
                parquet_read_seconds += time.perf_counter() - read_started
                if status != "SUCCESS" or frame is None:
                    row["status"] = status
                    row["error"] = message
                    error_counts[status] = error_counts.get(status, 0) + 1
                    if status == "NO_FIT_DATA":
                        missing_fit += 1
                    else:
                        failed += 1
                    elapsed = time.perf_counter() - activity_started
                    row["elapsed_seconds"] = round(elapsed, 4)
                    activity_seconds.append(elapsed)
                    activities_out.append(row)
                    continue

                analysis_started = time.perf_counter()
                loaded = load_fit_series(
                    int(activity.activity_id),
                    storage,
                    activity=None,
                    allow_raw_materialize=False,
                    fit_series=frame,
                )
                if loaded is None or loaded.empty:
                    segment_analysis_seconds += time.perf_counter() - analysis_started
                    row["status"] = "INVALID_TIMESERIES"
                    row["error"] = "FIT-serien kunne ikke lastes som tidsserie"
                    error_counts["INVALID_TIMESERIES"] += 1
                    failed += 1
                    elapsed = time.perf_counter() - activity_started
                    row["elapsed_seconds"] = round(elapsed, 4)
                    activity_seconds.append(elapsed)
                    activities_out.append(row)
                    continue

                row["has_fit_series"] = True
                result = identify_steady_running_segments(
                    activity.activity_id,
                    loaded,
                    activity_type_key=type_key or "running",
                )
                segment_analysis_seconds += time.perf_counter() - analysis_started
                diagnostics = result["diagnostics"]
                segments = result["segments"]
                unknown = result["grade_unknown_segments"]
                duration = float(diagnostics.get("activity_duration_seconds") or 0.0)
                analyzable = float(diagnostics.get("analyzable_duration_seconds") or 0.0)
                analyzed_seconds += duration
                post_warmup_seconds += float(diagnostics.get("post_warmup_duration_seconds") or 0.0)
                analyzable_seconds += analyzable
                approved_seconds += float(diagnostics.get("approved_duration_seconds") or 0.0)
                approved_distance += float(diagnostics.get("approved_distance_m") or 0.0)
                total_segments += len(segments)
                unknown_segments += len(unknown)
                analyzed += 1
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
                        "status": "SUCCESS",
                        "activity_duration_seconds": duration,
                        "analyzable_duration_seconds": analyzable,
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
                            analyzable,
                        ),
                        "rejections": diagnostics.get("rejections"),
                    }
                )
            except Exception as exc:
                failed += 1
                error_counts["ANALYSIS_ERROR"] = error_counts.get("ANALYSIS_ERROR", 0) + 1
                row["status"] = "ANALYSIS_ERROR"
                row["error"] = str(exc)
            elapsed = time.perf_counter() - activity_started
            row["elapsed_seconds"] = round(elapsed, 4)
            activity_seconds.append(elapsed)
            activities_out.append(row)
    finally:
        if session is not None:
            session.close()
        if engine is not None:
            engine.dispose()

    aggregation_started = time.perf_counter()
    bucket_report = {
        name: {
            "segments": payload["segments"],
            "activities": len(payload["activities"]),
            "approved_seconds": round(payload["approved_seconds"], 3),
        }
        for name, payload in buckets.items()
    }
    report = {
        "algorithm_version": ALGORITHM_VERSION,
        "read_only": True,
        "days": days,
        "limit": limit,
        "activity_id": activity_id,
        "reference_time": _reference_time(reference_time).isoformat(),
        "validation_status": _validation_status(examined, analyzed, missing_fit, failed, source_status),
        "data_source_status": source_status,
        "data_source_error": source_error,
        "examined_activities": examined,
        "successfully_analyzed_activities": analyzed,
        "missing_fit_activities": missing_fit,
        "failed_activities": failed,
        "error_counts_by_type": error_counts,
        "activities_with_fit": analyzed,
        "activities_without_fit": missing_fit,
        "activities_with_approved_segments": with_segments,
        "activities_without_approved_segments": without_segments,
        "activity_errors": failed,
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
        "elapsed_seconds": 0.0,
        "activities": activities_out,
        "time_tolerance_seconds": TIME_TOLERANCE_SECONDS,
    }
    report["consistency_errors"] = check_report_consistency(report)
    if report["consistency_errors"] and report["validation_status"] == "SUCCESS":
        report["validation_status"] = "PARTIAL_SUCCESS"
    report_aggregation_seconds = time.perf_counter() - aggregation_started
    total_elapsed_seconds = time.perf_counter() - started
    activities_per_second = (
        None if total_elapsed_seconds <= 0 else round(examined / total_elapsed_seconds, 4)
    )
    report["elapsed_seconds"] = round(total_elapsed_seconds, 4)
    report["performance"] = {
        "database_query_seconds": round(database_query_seconds, 4),
        "parquet_read_seconds": round(parquet_read_seconds, 4),
        "segment_analysis_seconds": round(segment_analysis_seconds, 4),
        "report_aggregation_seconds": round(report_aggregation_seconds, 4),
        "total_elapsed_seconds": round(total_elapsed_seconds, 4),
        "parquet_read_count": storage.parquet_read_count,
        "database_query_count": database_query_count,
        "activities_per_second": activities_per_second,
        "median_activity_seconds": None if not activity_seconds else round(_median(activity_seconds), 4),
        "p95_activity_seconds": None if not activity_seconds else round(_percentile(activity_seconds, 0.95), 4),
    }
    return report


def _print_report(report: Dict[str, Any]) -> None:
    print("=== Validering av stabile løpssegmenter ===")
    print(f"Algoritme: {report['algorithm_version']}")
    print(f"Valideringsstatus: {report['validation_status']}")
    print(f"Datakilde: {report['data_source_status']}")
    print(f"Undersøkte aktiviteter: {report['examined_activities']}")
    print(f"Vellykket analysert: {report['successfully_analyzed_activities']}")
    print(f"Mangler FIT-data: {report['missing_fit_activities']}")
    print(f"Feilede aktiviteter: {report['failed_activities']}")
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
    if report["consistency_errors"]:
        print("Konsistensavvik:")
        for item in report["consistency_errors"]:
            print(f"  {item}")
    print(f"Beregningstid (s): {report['elapsed_seconds']}")
    performance = report.get("performance") or {}
    print("Ytelse:")
    print(f"  database_query_seconds: {performance.get('database_query_seconds')}")
    print(f"  parquet_read_seconds: {performance.get('parquet_read_seconds')}")
    print(f"  segment_analysis_seconds: {performance.get('segment_analysis_seconds')}")
    print(f"  report_aggregation_seconds: {performance.get('report_aggregation_seconds')}")
    print(f"  total_elapsed_seconds: {performance.get('total_elapsed_seconds')}")
    print(f"  parquet_read_count: {performance.get('parquet_read_count')}")
    print(f"  database_query_count: {performance.get('database_query_count')}")
    print(f"  activities_per_second: {performance.get('activities_per_second')}")
    print(f"  median_activity_seconds: {performance.get('median_activity_seconds')}")
    print(f"  p95_activity_seconds: {performance.get('p95_activity_seconds')}")
    print("Hastighetsintervaller:")
    for name, payload in report["speed_buckets_kmh"].items():
        print(
            f"  {name}: segmenter={payload['segments']} "
            f"aktiviteter={payload['activities']} tid={payload['approved_seconds']}"
        )


def _resolved(path: Path) -> Path:
    return path.expanduser().resolve()


def _same_file(left: Path, right: Path) -> bool:
    left_resolved = _resolved(left)
    right_resolved = _resolved(right)
    if os.path.normcase(str(left_resolved)) == os.path.normcase(str(right_resolved)):
        return True
    try:
        if left_resolved.exists() and right_resolved.exists() and os.path.samefile(left_resolved, right_resolved):
            return True
    except OSError:
        return False
    return False


def protected_source_paths(database_path: Path, data_dir: Path) -> List[Path]:
    database = Path(database_path)
    return [
        database,
        Path(str(database) + "-wal"),
        Path(str(database) + "-shm"),
        Path(data_dir) / "activity_details.parquet",
    ]


def validate_output_paths(
    *,
    output_json: Optional[str],
    output_csv: Optional[str],
    database_path: Path,
    data_dir: Path,
) -> None:
    outputs = [Path(value) for value in (output_json, output_csv) if value]
    if output_json and output_csv and _same_file(Path(output_json), Path(output_csv)):
        raise ValueError("JSON- og CSV-rapporten kan ikke skrives til samme fil.")
    protected = protected_source_paths(database_path, data_dir)
    for output in outputs:
        for source in protected:
            if _same_file(output, source):
                raise ValueError(f"Rapportstien {output} ville overskrevet kildefilen {source}.")


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _csv_text(rows: Sequence[Dict[str, Any]]) -> str:
    fieldnames = [
        "activity_id",
        "start_time",
        "activity_type_key",
        "status",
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
    from io import StringIO

    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buffer.getvalue()


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Skrivebeskyttet validering av stabile løpssegmenter")
    parser.add_argument("--days", type=int, default=180)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--activity-id", default=None)
    parser.add_argument("--output-json", default=None)
    parser.add_argument("--output-csv", default=None)
    parser.add_argument("--database", default=None, help="Valgfri sti til SQLite-database")
    parser.add_argument("--data-dir", default=None, help="Valgfri katalog med activity_details.parquet")
    parser.add_argument("--reference-time", default=None, help="Kontrollert referansetid, ISO-8601")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None, reference_time: Optional[datetime] = None) -> int:
    args = parse_args(argv)
    if args.database and args.data_dir:
        database_path = Path(args.database)
        data_dir = Path(args.data_dir)
    else:
        from app.config import get_settings

        settings = get_settings()
        database_path = Path(args.database) if args.database else Path(settings.sqlite_db_path)
        data_dir = Path(args.data_dir) if args.data_dir else Path(settings.DATA_DIR)
    try:
        validate_output_paths(
            output_json=args.output_json,
            output_csv=args.output_csv,
            database_path=database_path,
            data_dir=data_dir,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    chosen_reference = reference_time
    if chosen_reference is None and args.reference_time:
        chosen_reference = datetime.fromisoformat(args.reference_time)
    report = build_report(
        database_path=database_path,
        data_dir=data_dir,
        days=args.days,
        limit=args.limit,
        activity_id=args.activity_id,
        reference_time=chosen_reference,
    )
    _print_report(report)
    if args.output_json:
        _atomic_write_text(Path(args.output_json), json.dumps(report, indent=2, ensure_ascii=False))
    if args.output_csv:
        _atomic_write_text(Path(args.output_csv), _csv_text(report["activities"]))
    if report["validation_status"] == "FAILED" or report["consistency_errors"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
