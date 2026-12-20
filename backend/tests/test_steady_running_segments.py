"""Syntetiske regresjonstester for stabile løpssegmenter."""

from __future__ import annotations

import hashlib
import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from app.services.steady_running_segment_service import identify_steady_running_segments


START = datetime(2026, 6, 1, 8, 0, 0)


def series(
    duration_s: int,
    *,
    dt: float = 1.0,
    speed=3.0,
    heart_rate=145.0,
    altitude=40.0,
    cadence=82.0,
    temperature=10.0,
    start: datetime = START,
) -> pd.DataFrame:
    count = int(duration_s / dt) + 1
    rows = []
    distance = 0.0
    for index in range(count):
        elapsed = index * dt
        current_speed = speed(elapsed) if callable(speed) else speed
        current_hr = heart_rate(elapsed) if callable(heart_rate) else heart_rate
        current_alt = altitude(elapsed) if callable(altitude) else altitude
        rows.append(
            {
                "timestamp": start + timedelta(seconds=elapsed),
                "speed": current_speed,
                "heart_rate": current_hr,
                "distance": distance,
                "altitude": current_alt,
                "cadence": cadence,
                "temperature": temperature,
            }
        )
        if current_speed is not None and np.isfinite(current_speed):
            distance += float(current_speed) * dt
    return pd.DataFrame(rows)


def identify(frame: pd.DataFrame, activity_id: str = "run-1"):
    return identify_steady_running_segments(activity_id, frame, activity_type_key="running")


def assert_non_overlapping(test: unittest.TestCase, segments) -> None:
    ordered = sorted(segments, key=lambda row: row["start_offset_seconds"])
    for previous, current in zip(ordered, ordered[1:]):
        test.assertLessEqual(previous["end_offset_seconds"], current["start_offset_seconds"] + 1e-6)


class SteadyRunningSegmentTests(unittest.TestCase):
    def test_forty_minutes_flat_steady_running(self):
        result = identify(series(40 * 60))
        self.assertGreaterEqual(len(result["segments"]), 3)
        self.assertTrue(all(segment["start_offset_seconds"] >= 600 for segment in result["segments"]))
        self.assertTrue(all(180 <= segment["duration_seconds"] <= 600 for segment in result["segments"]))
        assert_non_overlapping(self, result["segments"])
        self.assertEqual(result["diagnostics"]["approved_segments"], len(result["segments"]))

    def test_rising_and_falling_heart_rate_do_not_change_selection(self):
        rising = identify(series(40 * 60, heart_rate=lambda elapsed: 140 + elapsed / 120.0))
        falling = identify(series(40 * 60, heart_rate=lambda elapsed: 165 - elapsed / 120.0))
        baseline = identify(series(40 * 60, heart_rate=150))
        keys = lambda result: [
            (row["start_offset_seconds"], row["end_offset_seconds"]) for row in result["segments"]
        ]
        self.assertEqual(keys(rising), keys(baseline))
        self.assertEqual(keys(falling), keys(baseline))
        self.assertGreater(rising["segments"][0]["heart_rate_drift_bpm"], 0)
        self.assertLess(falling["segments"][0]["heart_rate_drift_bpm"], 0)

    def test_warmup_then_steady_running(self):
        def speed(elapsed):
            return 2.4 if elapsed < 600 else 3.1

        result = identify(series(30 * 60, speed=speed))
        self.assertTrue(result["segments"])
        self.assertTrue(all(segment["start_offset_seconds"] >= 600 for segment in result["segments"]))

    def test_interval_session_is_rejected_as_unstable(self):
        def speed(elapsed):
            return 4.2 if int(elapsed // 60) % 2 == 0 else 2.4

        result = identify(series(30 * 60, speed=speed))
        self.assertEqual(result["segments"], [])
        self.assertGreater(result["diagnostics"]["rejections"]["SPEED_UNSTABLE"], 0)

    def test_uphill_then_downhill_is_not_flat(self):
        def altitude(elapsed):
            if elapsed < 1200:
                return 40.0
            if elapsed < 1500:
                return 40.0 + (elapsed - 1200) * 0.12
            if elapsed < 1800:
                return 76.0 - (elapsed - 1500) * 0.12
            return 40.0

        result = identify(series(40 * 60, altitude=altitude, speed=3.0))
        crossing = [
            segment
            for segment in result["segments"]
            if segment["start_offset_seconds"] < 1500 < segment["end_offset_seconds"]
            or segment["start_offset_seconds"] < 1800 and segment["end_offset_seconds"] > 1500
        ]
        self.assertEqual(crossing, [])
        reasons = result["diagnostics"]["rejections"]
        self.assertGreater(reasons["VARIABLE_TERRAIN"] + reasons["EXCESSIVE_GRADE"], 0)

    def test_long_steady_uphill_is_rejected(self):
        result = identify(series(30 * 60, altitude=lambda elapsed: 40.0 + elapsed * 0.08, speed=3.0))
        self.assertEqual(result["segments"], [])
        self.assertGreater(result["diagnostics"]["rejections"]["EXCESSIVE_GRADE"], 0)

    def test_short_traffic_stop_splits_segments(self):
        def speed(elapsed):
            return 0.2 if 1200 <= elapsed < 1212 else 3.0

        result = identify(series(40 * 60, speed=speed))
        for segment in result["segments"]:
            self.assertFalse(segment["start_offset_seconds"] < 1200 < segment["end_offset_seconds"])
        self.assertGreater(result["diagnostics"]["rejections"]["STOP_DETECTED"], 0)

    def test_long_pause_is_not_crossed(self):
        frame = series(40 * 60)
        pause = (frame["timestamp"] >= START + timedelta(seconds=1300)) & (
            frame["timestamp"] < START + timedelta(seconds=1400)
        )
        frame = frame.loc[~pause].reset_index(drop=True)
        result = identify(frame)
        for segment in result["segments"]:
            self.assertFalse(segment["start_offset_seconds"] < 1300 < segment["end_offset_seconds"])

    def test_gps_spike_does_not_destroy_steady_run(self):
        frame = series(40 * 60)
        frame.loc[900, "speed"] = 12.0
        result = identify(frame)
        self.assertTrue(result["segments"])
        self.assertTrue(all(segment["mean_speed_mps"] < 4.0 for segment in result["segments"]))

    def test_altitude_noise_still_allows_flat_segments(self):
        rng = np.random.default_rng(3)
        frame = series(30 * 60)
        frame["altitude"] = 40.0 + rng.normal(0.0, 0.4, size=len(frame))
        result = identify(frame)
        self.assertTrue(result["segments"])

    def test_missing_altitude_returns_grade_unknown(self):
        frame = series(30 * 60)
        frame["altitude"] = np.nan
        result = identify(frame)
        self.assertEqual(result["segments"], [])
        self.assertTrue(result["grade_unknown_segments"])
        self.assertIn("grade_unknown", result["grade_unknown_segments"][0]["quality_flags"])
        self.assertIsNone(result["grade_unknown_segments"][0]["mean_grade_pct"])

    def test_missing_heart_rate_rejects_segments(self):
        frame = series(30 * 60)
        frame["heart_rate"] = np.nan
        result = identify(frame)
        self.assertEqual(result["segments"], [])
        self.assertGreater(result["diagnostics"]["rejections"]["MISSING_HEART_RATE"], 0)

    def test_irregular_sampling_matches_one_second_selection(self):
        regular = identify(series(30 * 60, dt=1.0))
        irregular = identify(series(30 * 60, dt=1.7))
        self.assertTrue(regular["segments"])
        self.assertTrue(irregular["segments"])
        self.assertAlmostEqual(
            regular["segments"][0]["mean_speed_mps"],
            irregular["segments"][0]["mean_speed_mps"],
            places=2,
        )
        self.assertGreaterEqual(len(irregular["segments"]), 1)

    def test_duplicate_and_unsorted_records_are_deterministic(self):
        frame = series(30 * 60)
        messy = pd.concat([frame.iloc[::-1], frame.iloc[[10, 10]]], ignore_index=True)
        first = identify(messy)
        second = identify(messy)
        self.assertEqual(first["segments"], second["segments"])
        self.assertTrue(first["segments"])

    def test_short_and_empty_series(self):
        short = identify(series(120))
        empty = identify(pd.DataFrame(columns=["timestamp", "speed", "heart_rate"]))
        self.assertEqual(short["segments"], [])
        self.assertEqual(empty["segments"], [])
        self.assertGreaterEqual(short["diagnostics"]["rejections"]["TOO_SHORT"], 1)

    def test_repeated_runs_are_identical(self):
        frame = series(25 * 60)
        self.assertEqual(identify(frame), identify(frame))

    def test_runtime_scales_for_large_series(self):
        timings = {}
        approved = {}
        for size in (5000, 20000, 50000):
            frame = series(size - 1, dt=1.0)
            started = time.perf_counter()
            result = identify(frame)
            timings[size] = time.perf_counter() - started
            approved[size] = result["diagnostics"]["approved_duration_seconds"]
            self.assertGreaterEqual(result["diagnostics"]["candidates_evaluated"], 0)
        print(f"steady-segment runtime seconds: {timings}")
        print(f"steady-segment approved seconds: {approved}")
        self.assertLess(timings[50000], 20.0)
        self.assertLess(timings[50000] / max(timings[5000], 1e-6), 20.0)

    def test_stable_durations_cover_the_whole_grid_period(self):
        for stable in (179, 180, 600, 630, 720, 750, 1200, 1320, 1500, 3600):
            result = identify(series(600 + stable))
            approved = result["diagnostics"]["approved_duration_seconds"]
            if stable < 180:
                self.assertEqual(approved, 0.0)
                continue
            self.assertEqual(approved, float(stable))
            self.assertTrue(all(segment["start_offset_seconds"] >= 600 for segment in result["segments"]))
            assert_non_overlapping(self, result["segments"])

    def test_stable_period_before_stop_and_hill(self):
        def stop_speed(elapsed):
            return 0.2 if 1500 <= elapsed < 1520 else 3.0

        stopped = identify(series(40 * 60, speed=stop_speed))
        self.assertTrue(stopped["segments"])
        for segment in stopped["segments"]:
            self.assertFalse(segment["start_offset_seconds"] < 1500 < segment["end_offset_seconds"])
        before_stop = [
            segment for segment in stopped["segments"] if segment["end_offset_seconds"] <= 1500
        ]
        self.assertTrue(before_stop)
        self.assertGreaterEqual(sum(segment["duration_seconds"] for segment in before_stop), 600)

        def altitude(elapsed):
            return 40.0 if elapsed < 1500 else 40.0 + (elapsed - 1500) * 0.15

        hill = identify(series(40 * 60, altitude=altitude))
        for segment in hill["segments"]:
            self.assertLessEqual(segment["end_offset_seconds"], 1500)
        self.assertGreaterEqual(hill["diagnostics"]["approved_duration_seconds"], 600)

    def test_separated_stable_periods_and_reference_coverage(self):
        def speed(elapsed):
            if 900 <= elapsed < 1100 or 1500 <= elapsed < 1700:
                return 4.4 if int(elapsed) % 2 == 0 else 2.3
            return 3.0

        separated = identify(series(40 * 60, speed=speed))
        self.assertGreaterEqual(len(separated["segments"]), 2)
        assert_non_overlapping(self, separated["segments"] + separated["grade_unknown_segments"])

        references = {
            "flat": (series(40 * 60), 1800.0),
            "warmup": (series(30 * 60, speed=lambda elapsed: 2.4 if elapsed < 600 else 3.1), 1200.0),
            "irregular": (series(30 * 60, dt=1.7), 1170.0),
        }
        for name, (frame, baseline) in references.items():
            approved = identify(frame)["diagnostics"]["approved_duration_seconds"]
            self.assertGreaterEqual(approved, baseline, name)

    def test_missing_altitude_irregular_sampling_and_heart_rate_independence(self):
        missing = series(30 * 60)
        missing["altitude"] = np.nan
        unknown = identify(missing)
        self.assertEqual(unknown["segments"], [])
        self.assertTrue(unknown["grade_unknown_segments"])
        assert_non_overlapping(self, unknown["grade_unknown_segments"])

        irregular = identify(series(600 + 1320, dt=1.7))
        self.assertGreater(irregular["diagnostics"]["approved_duration_seconds"], 0)
        baseline = identify(series(40 * 60, heart_rate=150))
        changed = identify(series(40 * 60, heart_rate=lambda elapsed: 130 + (elapsed % 17)))
        keys = lambda result: [
            (row["start_offset_seconds"], row["end_offset_seconds"]) for row in result["segments"]
        ]
        self.assertEqual(keys(baseline), keys(changed))
        self.assertEqual(identify(series(25 * 60)), identify(series(25 * 60)))

    def test_smoothing_does_not_hide_missing_speed_or_altitude(self):
        frame = series(40 * 60)
        for index in range(600, len(frame)):
            if index % 30 < 6:
                frame.loc[index, "speed"] = np.nan
            if index % 30 < 10:
                frame.loc[index, "altitude"] = np.nan
        result = identify(frame)
        self.assertEqual(result["segments"], [])
        self.assertLess(result["diagnostics"]["speed_coverage_pct"], 95.0)
        self.assertLess(result["diagnostics"]["altitude_coverage_pct"], 90.0)
        self.assertGreater(result["diagnostics"]["rejections"]["MISSING_SPEED"], 0)
        self.assertEqual(result["diagnostics"]["rejections"]["STOP_DETECTED"], 0)

    def test_segment_boundaries_include_distance_and_end_time(self):
        result = identify(series(40 * 60, dt=5.0))
        segment = result["segments"][0]
        self.assertEqual(segment["start_offset_seconds"], 600.0)
        self.assertEqual(segment["duration_seconds"], 600.0)
        self.assertAlmostEqual(segment["distance_m"], 1800.0, places=1)
        self.assertTrue(segment["end_timestamp"].startswith("2026-06-01T08:20:00"))


REFERENCE_TIME = datetime(2026, 12, 20, 12, 0, 0)


def file_digest(path: Path) -> tuple[str, int]:
    data = path.read_bytes()
    return hashlib.sha256(data).hexdigest(), len(data)


def strip_timings(report: dict) -> dict:
    cleaned = json.loads(json.dumps(report))
    cleaned.pop("elapsed_seconds", None)
    cleaned.pop("performance", None)
    for row in cleaned.get("activities", []):
        row.pop("elapsed_seconds", None)
    return cleaned


class ValidateSteadyRunningSegmentsScriptTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.database = self.root / "treningsanalyse.db"
        self.parquet = self.root / "activity_details.parquet"

    def tearDown(self):
        self._tmp.cleanup()

    def write_database(self, activities):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        from app.database.models.activity import Activity, ActivityType

        engine = create_engine(f"sqlite:///{self.database}")
        ActivityType.__table__.create(engine)
        Activity.__table__.create(engine)
        session = sessionmaker(bind=engine)()
        session.add(ActivityType(id=1, type_key="running", type_name="Running"))
        for activity_id, start_time in activities:
            session.add(
                Activity(
                    activity_id=str(activity_id),
                    activity_name="Temp run",
                    start_time=start_time,
                    duration=2400,
                    activity_type_id=1,
                )
            )
        session.commit()
        session.close()
        engine.dispose()

    def write_parquet(self, frames):
        pd.concat(frames, ignore_index=True).to_parquet(self.parquet, index=False)

    def run_validation(self, *extra, reference_time=REFERENCE_TIME):
        from scripts.validate_steady_running_segments import main

        output_json = self.root / "report.json"
        args = [
            "--days",
            "180",
            "--limit",
            "10",
            "--database",
            str(self.database),
            "--data-dir",
            str(self.root),
            "--output-json",
            str(output_json),
            *extra,
        ]
        code = main(args, reference_time=reference_time)
        report = json.loads(output_json.read_text(encoding="utf-8")) if output_json.exists() else None
        return code, report

    def test_valid_sources_are_read_only_and_consistent(self):
        self.write_database([("101", datetime(2026, 12, 1, 8, 0, 0))])
        frame = series(40 * 60)
        frame.insert(0, "activity_id", 101)
        self.write_parquet([frame])
        before_db = file_digest(self.database)
        before_parquet = file_digest(self.parquet)
        before_names = set(os_listdir(self.root))

        code, report = self.run_validation("--output-csv", str(self.root / "report.csv"))
        self.assertEqual(code, 0)
        self.assertEqual(report["validation_status"], "SUCCESS")
        self.assertEqual(report["data_source_status"], "SUCCESS")
        self.assertEqual(report["examined_activities"], 1)
        self.assertEqual(report["successfully_analyzed_activities"], 1)
        self.assertEqual(report["missing_fit_activities"], 0)
        self.assertEqual(report["failed_activities"], 0)
        self.assertEqual(
            report["examined_activities"],
            report["successfully_analyzed_activities"]
            + report["missing_fit_activities"]
            + report["failed_activities"],
        )
        self.assertEqual(
            report["successfully_analyzed_activities"],
            report["activities_with_approved_segments"] + report["activities_without_approved_segments"],
        )
        self.assertEqual(report["consistency_errors"], [])
        self.assertGreater(report["approved_segment_seconds"], 0)
        for key in ("share_of_activity", "share_after_warmup", "share_of_analyzable"):
            self.assertIsNotNone(report[key])
            self.assertGreaterEqual(report[key], 0)
            self.assertLessEqual(report[key], 1)
        self.assertEqual(before_db, file_digest(self.database))
        self.assertEqual(before_parquet, file_digest(self.parquet))
        created = set(os_listdir(self.root)) - before_names
        self.assertEqual(created, {"report.json", "report.csv"})

        code_again, report_again = self.run_validation("--output-csv", str(self.root / "report.csv"))
        self.assertEqual(code_again, 0)
        self.assertEqual(strip_timings(report), strip_timings(report_again))

    def test_missing_corrupt_and_invalid_schema_are_not_missing_fit(self):
        self.write_database([("101", datetime(2026, 12, 1, 8, 0, 0))])
        code, report = self.run_validation()
        self.assertEqual(report["data_source_status"], "PARQUET_NOT_FOUND")
        self.assertEqual(report["validation_status"], "FAILED")
        self.assertEqual(report["missing_fit_activities"], 0)
        self.assertEqual(report["failed_activities"], 1)
        self.assertEqual(report["activities_without_fit"], 0)

        self.parquet.write_bytes(b"not a parquet file")
        _code, corrupt = self.run_validation()
        self.assertEqual(corrupt["data_source_status"], "PARQUET_READ_ERROR")
        self.assertEqual(corrupt["missing_fit_activities"], 0)
        self.assertEqual(corrupt["failed_activities"], 1)

        pd.DataFrame({"activity_id": [101], "speed": [3.0]}).to_parquet(self.parquet, index=False)
        _code, schema = self.run_validation()
        self.assertEqual(schema["data_source_status"], "INVALID_SCHEMA")
        self.assertEqual(schema["error_counts_by_type"]["INVALID_SCHEMA"], 1)
        self.assertEqual(schema["missing_fit_activities"], 0)

    def test_activity_level_missing_invalid_and_partial_success(self):
        self.write_database(
            [
                ("101", datetime(2026, 12, 1, 8, 0, 0)),
                ("102", datetime(2026, 12, 2, 8, 0, 0)),
                ("not-numeric", datetime(2026, 12, 3, 8, 0, 0)),
                ("103", datetime(2026, 12, 4, 8, 0, 0)),
            ]
        )
        valid = series(40 * 60)
        valid.insert(0, "activity_id", 101)
        valid["timestamp"] = valid["timestamp"].astype(str)
        broken = series(40 * 60)
        broken.insert(0, "activity_id", 103)
        broken["timestamp"] = "ugyldig"
        self.write_parquet([valid, broken])

        code, report = self.run_validation()
        self.assertEqual(code, 0)
        self.assertEqual(report["validation_status"], "PARTIAL_SUCCESS")
        self.assertEqual(report["successfully_analyzed_activities"], 1)
        self.assertEqual(report["missing_fit_activities"], 1)
        self.assertEqual(report["failed_activities"], 2)
        statuses = {row["activity_id"]: row["status"] for row in report["activities"]}
        self.assertEqual(statuses["101"], "SUCCESS")
        self.assertEqual(statuses["102"], "NO_FIT_DATA")
        self.assertEqual(statuses["not-numeric"], "INVALID_ACTIVITY_ID")
        self.assertEqual(statuses["103"], "INVALID_TIMESERIES")
        self.assertEqual(report["consistency_errors"], [])

    def test_reference_time_excludes_later_activities(self):
        self.write_database(
            [
                ("101", datetime(2026, 12, 1, 8, 0, 0)),
                ("202", datetime(2027, 1, 15, 8, 0, 0)),
            ]
        )
        frame = series(40 * 60)
        frame.insert(0, "activity_id", 101)
        later = series(40 * 60)
        later.insert(0, "activity_id", 202)
        self.write_parquet([frame, later])
        code, report = self.run_validation("--limit", "1")
        self.assertEqual(code, 0)
        self.assertEqual(report["examined_activities"], 1)
        self.assertEqual(report["activities"][0]["activity_id"], "101")

    def test_empty_period_and_protected_output_paths(self):
        self.write_database([("101", datetime(2026, 1, 1, 8, 0, 0))])
        frame = series(40 * 60)
        frame.insert(0, "activity_id", 101)
        self.write_parquet([frame])
        code, report = self.run_validation()
        self.assertEqual(code, 0)
        self.assertEqual(report["validation_status"], "NO_DATA")
        self.assertEqual(report["examined_activities"], 0)

        from scripts.validate_steady_running_segments import main

        before_db = file_digest(self.database)
        before_parquet = file_digest(self.parquet)
        self.assertEqual(
            main(
                [
                    "--database",
                    str(self.database),
                    "--data-dir",
                    str(self.root),
                    "--output-json",
                    str(self.database),
                ],
                reference_time=REFERENCE_TIME,
            ),
            2,
        )
        self.assertEqual(
            main(
                [
                    "--database",
                    str(self.database),
                    "--data-dir",
                    str(self.root),
                    "--output-csv",
                    str(self.parquet),
                ],
                reference_time=REFERENCE_TIME,
            ),
            2,
        )
        same = self.root / "same-report.out"
        self.assertEqual(
            main(
                [
                    "--database",
                    str(self.database),
                    "--data-dir",
                    str(self.root),
                    "--output-json",
                    str(same),
                    "--output-csv",
                    str(same),
                ],
                reference_time=REFERENCE_TIME,
            ),
            2,
        )
        hardlink = self.root / "report-hardlink.json"
        os_link = getattr(__import__("os"), "link")
        os_link(self.parquet, hardlink)
        self.assertEqual(
            main(
                [
                    "--database",
                    str(self.database),
                    "--data-dir",
                    str(self.root),
                    "--output-json",
                    str(hardlink),
                ],
                reference_time=REFERENCE_TIME,
            ),
            2,
        )
        link = self.root / "report-link.json"
        link.symlink_to(self.parquet)
        self.assertEqual(
            main(
                [
                    "--database",
                    str(self.database),
                    "--data-dir",
                    str(self.root),
                    "--output-json",
                    str(link),
                ],
                reference_time=REFERENCE_TIME,
            ),
            2,
        )
        self.assertEqual(before_db, file_digest(self.database))
        self.assertEqual(before_parquet, file_digest(self.parquet))
        self.assertFalse(same.exists())

    def test_single_parquet_read_and_unchanged_segment_results(self):
        self.write_database([("101", datetime(2026, 12, 1, 8, 0, 0))])
        frame = series(40 * 60)
        frame.insert(0, "activity_id", 101)
        frame["latitude"] = 59.9
        frame["longitude"] = 10.7
        self.write_parquet([frame])
        before_db = file_digest(self.database)
        before_parquet = file_digest(self.parquet)

        from scripts.validate_steady_running_segments import ReadOnlyFitStorage

        reads = {"details": 0, "legacy": 0}
        original_read = ReadOnlyFitStorage.read_activity_details
        original_get = ReadOnlyFitStorage.get_activity_details

        def counted_read(storage, activity_id):
            reads["details"] += 1
            return original_read(storage, activity_id)

        def counted_get(storage, activity_id):
            reads["legacy"] += 1
            return original_get(storage, activity_id)

        ReadOnlyFitStorage.read_activity_details = counted_read
        ReadOnlyFitStorage.get_activity_details = counted_get
        try:
            code, report = self.run_validation()
        finally:
            ReadOnlyFitStorage.read_activity_details = original_read
            ReadOnlyFitStorage.get_activity_details = original_get

        self.assertEqual(code, 0)
        self.assertEqual(reads["details"], 1)
        self.assertEqual(reads["legacy"], 0)
        self.assertEqual(report["performance"]["parquet_read_count"], 1)
        self.assertEqual(report["total_segments"], 3)
        self.assertEqual(report["approved_segment_seconds"], 1800.0)
        self.assertEqual(report["median_speed_kmh"], 10.8)
        self.assertEqual(report["median_heart_rate"], 145.0)
        self.assertEqual(report["activities"][0]["approved_segments"], 3)
        self.assertEqual(report["activities"][0]["approved_duration_seconds"], 1800.0)
        self.assertEqual(before_db, file_digest(self.database))
        self.assertEqual(before_parquet, file_digest(self.parquet))
        for key in (
            "database_query_seconds",
            "parquet_read_seconds",
            "segment_analysis_seconds",
            "report_aggregation_seconds",
            "total_elapsed_seconds",
            "parquet_read_count",
            "database_query_count",
            "activities_per_second",
            "median_activity_seconds",
            "p95_activity_seconds",
        ):
            self.assertIn(key, report["performance"])

    def test_missing_fit_is_read_once_and_optional_columns_are_allowed(self):
        self.write_database(
            [
                ("101", datetime(2026, 12, 1, 8, 0, 0)),
                ("102", datetime(2026, 12, 2, 8, 0, 0)),
            ]
        )
        frame = series(40 * 60)
        frame.insert(0, "activity_id", 101)
        frame = frame.drop(columns=["cadence", "temperature"])
        self.write_parquet([frame])

        code, report = self.run_validation()
        self.assertEqual(code, 0)
        self.assertEqual(report["data_source_status"], "SUCCESS")
        self.assertEqual(report["validation_status"], "SUCCESS")
        statuses = {row["activity_id"]: row["status"] for row in report["activities"]}
        self.assertEqual(statuses["101"], "SUCCESS")
        self.assertEqual(statuses["102"], "NO_FIT_DATA")
        self.assertEqual(report["performance"]["parquet_read_count"], 2)
        self.assertEqual(report["total_segments"], 3)
        self.assertEqual(report["approved_segment_seconds"], 1800.0)
        self.assertEqual(report["missing_fit_activities"], 1)
        self.assertEqual(report["failed_activities"], 0)

    def test_database_query_omits_detailed_metrics_without_n_plus_one(self):
        from sqlalchemy import event

        from scripts import validate_steady_running_segments as module

        def capture(activity_count):
            if self.database.exists():
                self.database.unlink()
            if self.parquet.exists():
                self.parquet.unlink()
            self.write_database(
                [
                    (str(101 + index), datetime(2026, 12, 1, 8, 0, 0) + timedelta(hours=index))
                    for index in range(activity_count)
                ]
            )
            frames = []
            for index in range(activity_count):
                frame = series(40 * 60)
                frame.insert(0, "activity_id", 101 + index)
                frames.append(frame)
            self.write_parquet(frames)
            statements = []
            original = module._readonly_session

            def wrapped(database_path):
                session, engine = original(database_path)

                def before_cursor(conn, cursor, statement, parameters, context, executemany):
                    statements.append(statement)

                event.listen(engine, "before_cursor_execute", before_cursor)
                return session, engine

            module._readonly_session = wrapped
            try:
                code, report = self.run_validation("--limit", str(activity_count))
            finally:
                module._readonly_session = original
            self.assertEqual(code, 0)
            self.assertEqual(report["successfully_analyzed_activities"], activity_count)
            return statements, report["performance"]["database_query_count"]

        one_statements, one_count = capture(1)
        four_statements, four_count = capture(4)
        self.assertEqual(one_count, four_count)
        self.assertGreaterEqual(one_count, 1)
        for statement in one_statements + four_statements:
            self.assertNotIn("detailed_metrics", statement.lower())
            self.assertNotIn("activities.laps", statement.lower())


def os_listdir(path: Path):
    return [item.name for item in path.iterdir()]
