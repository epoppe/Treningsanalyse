"""Tester for konsistent backup, retensjon og isolert gjenoppretting."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import sqlite_url_for_path
from app.services.app_backup_service import (
    BackupError,
    activate_restore,
    create_backup,
    list_backups,
    preview_restore,
    restore_to_isolated,
)


class AppBackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        self.backups = self.root / "backups"
        self.db = self.data / "treningsanalyse.db"
        self._make_db(self.db)
        (self.data / "activity_details.parquet").write_bytes(b"parquet-bytes")
        (self.data / "tokens").mkdir()
        (self.root / "tokens").mkdir()
        (self.root / "tokens" / "garmin_tokens.json").write_text('{"secret":"token-value"}', encoding="utf-8")
        (self.data / ".env").write_text("GARMIN_PASSWORD=hemmelig\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _make_db(self, path: Path) -> None:
        conn = sqlite3.connect(str(path))
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE activities (activity_id TEXT PRIMARY KEY, name TEXT)")
        conn.execute("CREATE TABLE sleep (id INTEGER PRIMARY KEY, day TEXT)")
        conn.execute("CREATE TABLE training_plans (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("CREATE TABLE session_type_reviews (activity_id TEXT PRIMARY KEY)")
        conn.execute("CREATE TABLE recommendation_records (id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE alembic_version (version_num TEXT)")
        conn.execute("INSERT INTO alembic_version VALUES ('d6e2a91c4b70')")
        conn.execute("INSERT INTO activities VALUES ('1', 'morgen')")
        conn.execute("INSERT INTO sleep VALUES (1, '2026-12-01')")
        conn.execute("INSERT INTO training_plans VALUES (1, 'uke')")
        conn.execute("INSERT INTO session_type_reviews VALUES ('1')")
        conn.execute("INSERT INTO recommendation_records VALUES (1)")
        conn.commit()
        conn.close()

    def _create(self, **kwargs):
        return create_backup(
            backup_dir=self.backups,
            data_dir=self.data,
            database_url=sqlite_url_for_path(self.db),
            fit_dir=self.data / "fit",
            **kwargs,
        )

    def test_backup_with_wal_readers_and_external_files(self):
        reader = sqlite3.connect(str(self.db))
        reader.execute("SELECT name FROM activities").fetchall()
        manifest = self._create()
        reader.close()
        self.assertEqual(manifest["verification_status"], "integrity_checked")
        paths = {item["path"] for item in manifest["files"]}
        self.assertIn("treningsanalyse.db", paths)
        self.assertIn("data/activity_details.parquet", paths)
        blob = json.dumps(manifest)
        self.assertNotIn("hemmelig", blob)
        self.assertNotIn("token-value", blob)
        backup_db = self.backups / manifest["backup_id"] / "treningsanalyse.db"
        conn = sqlite3.connect(str(backup_db))
        self.assertEqual(conn.execute("SELECT count(*) FROM activities").fetchone()[0], 1)
        conn.close()

    def test_concurrent_write_during_backup(self):
        stop = threading.Event()

        def writer():
            conn = sqlite3.connect(str(self.db), timeout=5)
            index = 0
            while not stop.is_set():
                index += 1
                conn.execute("INSERT OR REPLACE INTO sleep VALUES (?, ?)", (index + 10, "2026-12-02"))
                conn.commit()
                time.sleep(0.01)
            conn.close()

        thread = threading.Thread(target=writer)
        thread.start()
        try:
            manifest = self._create()
        finally:
            stop.set()
            thread.join(2)
        self.assertEqual(manifest["verification_status"], "integrity_checked")
        report = restore_to_isolated(manifest["backup_id"], self.root / "restored", backup_dir=self.backups)
        self.assertTrue(report["ok"])
        self.assertGreaterEqual(report["reads"]["activities"], 1)

    def test_interrupted_backup_is_not_published(self):
        with self.assertRaises(BackupError):
            self._create(fail_after_copy=True)
        self.assertEqual(list_backups(self.backups), [])
        leftovers = [path.name for path in self.backups.iterdir()] if self.backups.exists() else []
        self.assertFalse(any(name.startswith("ta-backup-") for name in leftovers))

    def test_full_disk_is_reported_before_copy(self):
        usage = type("Usage", (), {"free": 1000, "total": 2000, "used": 1000})()
        with patch("app.services.app_backup_service.shutil.disk_usage", return_value=usage):
            with self.assertRaises(BackupError) as raised:
                self._create()
        self.assertEqual(raised.exception.code, "disk_full")
        self.assertEqual(list_backups(self.backups), [])

    def test_unavailable_backup_dir(self):
        blocked = self.root / "not-a-dir"
        blocked.write_text("nope", encoding="utf-8")
        with self.assertRaises(BackupError):
            create_backup(
                backup_dir=blocked,
                data_dir=self.data,
                database_url=sqlite_url_for_path(self.db),
            )

    def test_corrupt_file_and_invalid_manifest(self):
        manifest = self._create()
        target = self.backups / manifest["backup_id"] / "data" / "activity_details.parquet"
        target.write_bytes(b"corrupt")
        with self.assertRaises(BackupError):
            restore_to_isolated(manifest["backup_id"], self.root / "bad", backup_dir=self.backups)
        (self.backups / manifest["backup_id"] / "manifest.json").write_text("{", encoding="utf-8")
        with self.assertRaises(BackupError):
            restore_to_isolated(manifest["backup_id"], self.root / "bad2", backup_dir=self.backups)

    def test_schema_compatibility(self):
        manifest = self._create()
        ok = restore_to_isolated(
            manifest["backup_id"],
            self.root / "compat",
            backup_dir=self.backups,
            expected_schema="d6e2a91c4b70",
        )
        self.assertTrue(ok["schema_compatible"])
        bad = restore_to_isolated(
            manifest["backup_id"],
            self.root / "incompat",
            backup_dir=self.backups,
            expected_schema="other-revision",
        )
        self.assertFalse(bad["ok"])
        self.assertFalse(bad["schema_compatible"])

    def test_retention_keeps_verified_and_unknown_files(self):
        first = self._create()
        restore_to_isolated(first["backup_id"], self.root / "verify-first", backup_dir=self.backups)
        unknown = self.backups / "not-ours.txt"
        unknown.write_text("keep", encoding="utf-8")
        for _ in range(3):
            time.sleep(1.05)
            self._create(keep=1)
        remaining = {item["backup_id"] for item in list_backups(self.backups)}
        self.assertIn(first["backup_id"], remaining)
        self.assertTrue(unknown.exists())

    def test_isolated_restore_reads_real_rows_without_side_effects(self):
        manifest = self._create()
        before = self.db.read_bytes()
        with patch("app.services.garmin_client.GarminClient", side_effect=AssertionError("garmin")):
            report = restore_to_isolated(manifest["backup_id"], self.root / "isolated", backup_dir=self.backups)
        self.assertTrue(report["ok"])
        self.assertEqual(report["reads"]["activities"], 1)
        self.assertEqual(report["reads"]["sleep"], 1)
        self.assertEqual(report["reads"]["training_plans"], 1)
        self.assertEqual(report["reads"]["session_type_reviews"], 1)
        self.assertTrue(report["parquet_present"])
        self.assertFalse(report["garmin_called"])
        self.assertFalse(report["production_written"])
        self.assertEqual(self.db.read_bytes(), before)
        restored = sqlite3.connect(str(self.root / "isolated" / "data" / "treningsanalyse.db"))
        self.assertEqual(restored.execute("SELECT name FROM activities").fetchone()[0], "morgen")
        restored.close()

    def test_failed_activation_keeps_rollback(self):
        manifest = self._create()
        conn = sqlite3.connect(str(self.db))
        conn.execute("INSERT INTO activities VALUES ('2', 'kveld')")
        conn.commit()
        conn.close()
        with patch("app.services.app_backup_service._replace_path", side_effect=OSError("replace failed")):
            with self.assertRaises(BackupError):
                activate_restore(
                    manifest["backup_id"],
                    confirm=True,
                    backup_dir=self.backups,
                    data_dir=self.data,
                    database_url=sqlite_url_for_path(self.db),
                )
        conn = sqlite3.connect(str(self.db))
        names = {row[0] for row in conn.execute("SELECT name FROM activities")}
        conn.close()
        self.assertIn("kveld", names)

    def test_secrets_are_not_copied(self):
        manifest = self._create()
        backup_root = self.backups / manifest["backup_id"]
        copied = " ".join(path.name for path in backup_root.rglob("*") if path.is_file())
        self.assertNotIn("garmin_tokens.json", copied)
        self.assertNotIn(".env", copied)
        for path in backup_root.rglob("*"):
            if path.is_file():
                text = path.read_bytes()
                self.assertNotIn(b"hemmelig", text)
                self.assertNotIn(b"token-value", text)

    def test_foreign_database_does_not_use_production_backup_dir(self):
        foreign = self.root / "other" / "treningsanalyse.db"
        foreign.parent.mkdir()
        self._make_db(foreign)
        production_backups = self.root / "production-backups"
        production_backups.mkdir()
        with patch("app.services.app_backup_service.settings.DATABASE_URL", sqlite_url_for_path(self.db)), patch(
            "app.services.app_backup_service.settings.BACKUP_DIR", str(production_backups)
        ), patch("app.services.app_backup_service.settings.DATA_DIR", str(self.data)):
            manifest = create_backup(database_url=sqlite_url_for_path(foreign), label="pre-migrate")
        self.assertTrue((foreign.parent / "backups" / manifest["backup_id"]).is_dir())
        self.assertEqual(list(production_backups.iterdir()), [])

    def test_preview_reports_newer_rows(self):
        manifest = self._create()
        conn = sqlite3.connect(str(self.db))
        conn.execute("INSERT INTO activities VALUES ('2', 'ny')")
        conn.commit()
        conn.close()
        preview = preview_restore(
            manifest["backup_id"],
            backup_dir=self.backups,
            database_url=sqlite_url_for_path(self.db),
        )
        self.assertTrue(preview["newer_data_at_risk"])
        self.assertTrue(preview["requires_confirmation"])
        with self.assertRaises(BackupError):
            activate_restore(manifest["backup_id"], confirm=False, backup_dir=self.backups, data_dir=self.data, database_url=sqlite_url_for_path(self.db))
