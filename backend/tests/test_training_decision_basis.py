"""Skrivebeskyttet verifisering av beslutningsgrunnlaget."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.services.activity_coverage import record_coverage
from app.services.load_speed_response_service import analysis_blocks, history_window, load_speed_response
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from app.services.training_decision_basis_service import (
    GATE_COVERAGE,
    GATE_READY,
    GATE_SOURCE,
    build_decision_basis_report,
    evidence_gate,
)
from app.services.training_response_evidence_service import assemble_training_response_evidence
from scripts.validate_training_decision_basis import (
    inspect_schema,
    main,
    open_readonly_session,
    resolve_desktop_data_dir,
    sqlite_readonly_uri,
)
from tests.sqlite_test_utils import dispose_engine, file_sqlite_url, make_file_engine

AS_OF = date(2026, 12, 22)


class TrainingDecisionBasisTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.database = self.root / "treningsanalyse.db"
        self.engine = make_file_engine(file_sqlite_url(self.database))
        self.addCleanup(dispose_engine, self.engine)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.addCleanup(self.db.close)
        self.running = ActivityType(type_key="running", type_name="Running")
        self.db.add(self.running)
        self.db.commit()
        self.hash = parameter_hash()

    def add_run(self, activity_id, day, *, tss=40.0, duration=3600):
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=str(activity_id),
                start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_start_date=day,
                activity_type=self.running,
                duration=duration,
                distance=10000,
                original_tss=tss,
            )
        )
        self.db.commit()

    def add_segments(self, activity_id, *, hr, speed=3.3):
        self.db.add(
            SteadyRunningSegmentState(
                activity_id=str(activity_id),
                algorithm_version=ALGORITHM_VERSION,
                source_hash="source",
                parameter_hash=self.hash,
                status="CALCULATED",
                segment_count=1,
            )
        )
        self.db.add(
            SteadyRunningSegmentRecord(
                activity_id=str(activity_id),
                segment_index=0,
                start_timestamp="t0",
                end_timestamp="t1",
                start_offset_seconds=120,
                end_offset_seconds=420,
                duration_seconds=300,
                distance_m=1000,
                mean_speed_mps=speed,
                mean_heart_rate=hr,
                mean_grade_pct=0.0,
                median_grade_pct=0.0,
                grade_variability=0.2,
                elevation_gain_m=2.0,
                elevation_loss_m=2.0,
                heart_rate_coverage_pct=98,
                speed_coverage_pct=99,
                grade_unknown=False,
                mean_temperature=8.0,
                heart_rate_drift_bpm=1.0,
                algorithm_version=ALGORITHM_VERSION,
            )
        )
        self.db.commit()

    def report(self, origin="SYNTHETIC"):
        return build_decision_basis_report(
            self.db,
            as_of=AS_OF,
            months=3,
            target_hr_bpm=150,
            data_origin=origin,
        )

    def test_missing_database_is_not_created(self):
        missing = self.root / "mangler.db"
        code = main(["--database", str(missing), "--as-of-date", AS_OF.isoformat()])
        self.assertEqual(code, 2)
        self.assertFalse(missing.exists())

    def test_empty_database_is_not_user_confirmed(self):
        report = self.report("DEVELOPMENT")
        self.assertEqual(report["data_origin"], "DEVELOPMENT")
        self.assertNotEqual(report["data_origin"], "USER_CONFIRMED")
        self.assertTrue(all(row["gate_status"] != GATE_READY for row in report["evidence"]["analyses"]))

    def test_confirmed_rest_day_differs_from_unknown_day(self):
        window = history_window(AS_OF, 3)
        record_coverage(self.db, window["start"], window["start"])
        self.db.commit()
        report = self.report()
        self.assertGreaterEqual(report["tss_coverage"]["period_status_counts"]["rest"], 1)
        self.assertGreaterEqual(report["tss_coverage"]["period_status_counts"]["unknown"], 1)

    def test_missing_tss_on_activity_day_is_incomplete(self):
        window = history_window(AS_OF, 3)
        self.add_run("missing-tss", window["end"], tss=None, duration=None)
        report = self.report()
        self.assertGreaterEqual(report["tss_coverage"]["period_status_counts"]["incomplete"], 1)
        self.assertIn("missing:unavailable:missing", report["tss_coverage"]["tss_source_counts"])

    def test_missing_tss_uses_timestamp_when_local_date_is_unset(self):
        window = history_window(AS_OF, 3)
        self.db.add(
            Activity(
                activity_id="null-local-date",
                activity_name="null-local-date",
                start_time=datetime.combine(window["end"], datetime.min.time()).replace(hour=12),
                local_start_date=None,
                activity_type=self.running,
                duration=None,
                distance=10000,
                original_tss=None,
            )
        )
        self.db.commit()
        report = self.report()
        self.assertGreaterEqual(report["tss_coverage"]["period_status_counts"]["incomplete"], 1)
        self.assertIn("missing:unavailable:missing", report["tss_coverage"]["tss_source_counts"])

    def test_uncovered_day_makes_load_block_incomplete(self):
        window = history_window(AS_OF, 3)
        blocks = analysis_blocks(window["start"], window["end"])
        self.assertTrue(blocks)
        block = blocks[-1]
        record_coverage(self.db, window["start"], window["end"])
        self.db.commit()
        complete = self.report()
        target = next(row for row in complete["tss_coverage"]["blocks"] if row["load_start"] == block["load_start"].isoformat())
        self.assertTrue(target["load_complete"])

        from app.database.models.sync_state import SyncState

        state = self.db.query(SyncState).filter_by(key="activity_coverage_v1").one()
        gap = block["load_start"]
        state.meta = {
            "intervals": [
                [window["start"].isoformat(), (gap - timedelta(days=1)).isoformat()],
                [(gap + timedelta(days=1)).isoformat(), window["end"].isoformat()],
            ]
        }
        self.db.commit()
        broken = self.report()
        target = next(row for row in broken["tss_coverage"]["blocks"] if row["load_start"] == block["load_start"].isoformat())
        self.assertFalse(target["load_complete"])
        self.assertGreaterEqual(target["status_counts"]["unknown"], 1)

    def test_missing_segments_differ_from_missing_target_observations(self):
        window = history_window(AS_OF, 3)
        self.add_run("no-segments", window["end"])
        missing = self.report()
        self.assertEqual(missing["segments"]["running_activity_count"], 1)
        self.assertEqual(missing["segments"]["stored_segment_activity_count"], 0)
        self.assertTrue(missing["segments"]["missing_stored_segments"])

        self.add_run("wrong-hr", window["end"] - timedelta(days=1))
        self.add_segments("wrong-hr", hr=120.0)
        observed = self.report()
        self.assertGreaterEqual(observed["segments"]["stored_segment_activity_count"], 1)
        self.assertGreaterEqual(observed["segments"]["valid_segment_activity_count"], 1)
        self.assertEqual(observed["segments"]["observable_speed_at_target_count"], 0)
        self.assertTrue(observed["segments"]["missing_stored_segments"])
        self.assertGreaterEqual(observed["segments"]["missing_stored_segment_activity_count"], 1)

    def test_incomplete_historical_classification(self):
        window = history_window(AS_OF, 3)
        self.add_run("run-1", window["end"])
        report = self.report()
        self.assertEqual(report["classification"]["historical_threshold_activity_count"], 0)
        self.assertGreaterEqual(report["classification"]["unknown_activity_count"], 1)
        self.assertFalse(report["classification"]["classification_basis"]["use_fit_interval_fallback"])

    def test_zero_correlation_is_not_missing_data(self):
        def with_zero_correlation(*args, **kwargs):
            payload = load_speed_response(*args, **kwargs)
            payload["correlation"] = dict(payload.get("correlation") or {})
            payload["correlation"]["spearman_rho"] = 0.0
            return payload

        with patch(
            "app.services.training_decision_basis_service.load_speed_response",
            side_effect=with_zero_correlation,
        ):
            report = self.report()
        self.assertEqual(report["correlations"]["load_spearman_rho"], 0.0)
        self.assertFalse(report["correlation_missing"]["load_spearman_rho"])
        self.assertTrue(report["correlation_zero_is_computed"])

    def test_unknown_provenance_is_not_zero_overlap(self):
        result = assemble_training_response_evidence(
            {
                "as_of_date": "2026-12-22",
                "target_hr_bpm": 150.0,
                "months": 36,
                "start_date": "2023-12-22",
                "end_date": "2026-12-21",
                "individual_load_ranges": {
                    "status": "VALID",
                    "qualified_range_count": 1,
                    "groups": [{"group_id": "MIDDLE_LOAD", "status": "REPEATED_POSITIVE_HISTORY", "block_count": 4}],
                    "quality_reasons": [],
                    "quality_flags": [],
                },
            },
            None,
            None,
            analysis_context={
                "as_of_date": "2026-12-22",
                "target_hr_bpm": 150.0,
                "months": 36,
                "start_date": "2023-12-22",
                "end_date": "2026-12-21",
            },
        )
        self.assertFalse(result["evidence_overlap"]["known"])
        self.assertIsNone(result["evidence_overlap"]["unique_block_count"])

    def test_missing_data_does_not_open_evidence_gate(self):
        analysis = {
            "status": "INSUFFICIENT_DATA",
            "provenance_complete": True,
            "valid_block_count": 0,
            "qualified_group_count": 0,
        }
        gate = evidence_gate(data_origin="USER_CONFIRMED", evidence={"status": "NO_EVIDENCE"}, analysis=analysis)
        self.assertEqual(gate, GATE_COVERAGE)
        unverified = evidence_gate(data_origin="DEVELOPMENT", evidence={"status": "NO_EVIDENCE"}, analysis=analysis)
        self.assertEqual(unverified, GATE_SOURCE)

    def test_qualified_area_is_historical_review_not_recommendation(self):
        analysis = {
            "status": "REPEATED_POSITIVE_HISTORY",
            "provenance_complete": True,
            "valid_block_count": 8,
            "qualified_group_count": 1,
        }
        gate = evidence_gate(data_origin="USER_CONFIRMED", evidence={"status": "COMPLETE"}, analysis=analysis)
        self.assertEqual(gate, GATE_READY)
        report = self.report("USER_CONFIRMED")
        self.assertIn("ikke en treningsanbefaling", report["limitation"])

    def test_readonly_connection_blocks_writes(self):
        session, engine = open_readonly_session(self.database)
        self.addCleanup(engine.dispose)
        self.addCleanup(session.close)
        with self.assertRaises(Exception):
            session.execute(__import__("sqlalchemy").text("INSERT INTO activity_types (type_key, type_name) VALUES ('x', 'x')"))
            session.commit()
        session.rollback()
        with self.assertRaises(Exception):
            session.execute(__import__("sqlalchemy").text("CREATE TABLE forbidden (id INTEGER)"))
            session.commit()

    def test_cli_does_not_change_source_or_call_garmin(self):
        before = hashlib.sha256(self.database.read_bytes()).hexdigest()
        data_dir = self.root / "data"
        data_dir.mkdir()
        output = self.root / "report.json"
        code = main(
            [
                "--database",
                str(self.database),
                "--data-dir",
                str(data_dir),
                "--as-of-date",
                AS_OF.isoformat(),
                "--months",
                "3",
                "--data-origin",
                "SYNTHETIC",
                "--output-json",
                str(output),
            ]
        )
        self.assertEqual(code, 0)
        self.assertEqual(hashlib.sha256(self.database.read_bytes()).hexdigest(), before)
        text = output.read_text(encoding="utf-8")
        self.assertNotIn(str(self.database), text)
        self.assertIn('"garmin_call_count": 0', text)
        source = Path(__file__).resolve().parents[1] / "scripts" / "validate_training_decision_basis.py"
        source_text = source.read_text(encoding="utf-8").lower()
        self.assertNotIn("garmin_client", source_text)
        self.assertNotIn("garminconnect", source_text)

    def test_report_cannot_overwrite_database(self):
        wal = Path(str(self.database) + "-wal")
        wal.write_bytes(b"wal")
        parquet = self.root / "data" / "activity_details.parquet"
        parquet.parent.mkdir()
        parquet.write_bytes(b"parquet")
        for target in (self.database, wal, parquet):
            code = main(
                [
                    "--database",
                    str(self.database),
                    "--data-dir",
                    str(parquet.parent),
                    "--as-of-date",
                    AS_OF.isoformat(),
                    "--output-json",
                    str(target),
                ]
            )
            self.assertEqual(code, 2)
        self.assertEqual(wal.read_bytes(), b"wal")
        self.assertEqual(parquet.read_bytes(), b"parquet")

    def test_desktop_data_uses_existing_roaming_database(self):
        roaming = self.root / "roaming"
        local = self.root / "local"
        data_dir = roaming / "treningsanalyse-desktop" / "data"
        data_dir.mkdir(parents=True)
        desktop_db = data_dir / "treningsanalyse.db"
        desktop_db.write_bytes(self.database.read_bytes())
        with patch.dict(
            "os.environ",
            {
                "TRAININGSANALYSE_DATA_DIR": "",
                "LOCALAPPDATA": str(local),
                "APPDATA": str(roaming),
            },
            clear=False,
        ):
            os_environ_override = __import__("os").environ
            os_environ_override.pop("TRAININGSANALYSE_DATA_DIR", None)
            resolved = resolve_desktop_data_dir()
        self.assertEqual(resolved, data_dir)
        self.assertFalse((local / "Treningsanalyse").exists())

    def test_old_schema_is_reported_without_migration(self):
        import sqlite3

        old = self.root / "old.db"
        connection = sqlite3.connect(old)
        connection.execute("CREATE TABLE activities (activity_id TEXT, duration REAL)")
        connection.execute("CREATE TABLE alembic_version (version_num TEXT)")
        connection.execute("INSERT INTO alembic_version VALUES ('a71c2e8f0b03')")
        connection.commit()
        connection.close()
        before = hashlib.sha256(old.read_bytes()).hexdigest()
        output = self.root / "schema-report.json"
        code = main(["--database", str(old), "--output-json", str(output), "--data-origin", "SYNTHETIC"])
        self.assertEqual(code, 3)
        self.assertEqual(hashlib.sha256(old.read_bytes()).hexdigest(), before)
        schema = inspect_schema(old)
        self.assertFalse(schema["compatible"])
        self.assertIn("steady_running_segment_state", schema["missing"])
        report = output.read_text(encoding="utf-8")
        self.assertIn("TECHNICAL_ERROR", report)
        self.assertNotIn(str(old), report)

    def test_windows_cli_accepts_backslash_database_path(self):
        uri = sqlite_readonly_uri(self.database)
        self.assertIn("mode=ro", uri)
        self.assertNotIn("\\", uri)
        windows_like = str(self.database).replace("/", "\\")
        code = main(["--database", windows_like, "--as-of-date", AS_OF.isoformat(), "--months", "3"])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
