"""Dekningsrapporten skal beholde definisjonene og unngå unødvendige spørringer."""

from __future__ import annotations

import unittest
from datetime import date, datetime

from sqlalchemy import event
from sqlalchemy.orm import sessionmaker

from app.database.models import Activity, Base, GarminDailyWellness, GarminHealthTimeseries, Stress
from app.services.garmin_coverage_report import build_garmin_coverage_report
from tests.sqlite_test_utils import dispose_engine, make_memory_engine


class GarminCoverageReportTests(unittest.TestCase):
    def setUp(self):
        self.engine = make_memory_engine()
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.selects: list[str] = []

        @event.listens_for(self.engine, "before_cursor_execute")
        def _count(conn, cursor, statement, parameters, context, executemany):
            sql = " ".join(str(statement).split())
            if sql.upper().startswith("SELECT"):
                self.selects.append(sql)

    def tearDown(self):
        self.db.close()
        dispose_engine(self.engine)

    def test_zero_steps_count_as_present_and_missing_stays_missing(self):
        self.db.add(GarminDailyWellness(calendar_date=date(2024, 1, 1), steps=0, step_goal=8000))
        self.db.add(GarminDailyWellness(calendar_date=date(2024, 1, 2), steps=None, step_goal=8000))
        self.db.commit()
        report = build_garmin_coverage_report(self.db)
        steps = next(row for row in report["daily"] if row["key"] == "steps_interval")
        self.assertEqual(steps["days_with_data"], 1)
        self.assertEqual(steps["days_partial"], 1)
        self.assertEqual(steps["missing_count"], 1)
        self.assertEqual(steps["valid_sample_count"], 1)

    def test_complete_stress_metadata_does_not_load_sample_arrays(self):
        self.db.add(Stress(
            stress_date=date(2024, 1, 1),
            detailed_stress_data={
                "samples": [[1, 20], [2, 21]],
                "coverage_status": "complete",
                "valid_sample_count": 2,
                "negative_status_count": 0,
            },
        ))
        self.db.commit()
        self.selects.clear()
        report = build_garmin_coverage_report(self.db)
        stress = next(row for row in report["daily"] if row["key"] == "stress_detail")
        self.assertEqual(stress["days_with_data"], 1)
        self.assertEqual(stress["valid_sample_count"], 2)
        self.assertLessEqual(len(self.selects), 8)
        self.assertFalse(any("detailed_stress_data AS" in sql and "json_extract" not in sql for sql in self.selects))

    def test_legacy_stress_payload_without_status_keeps_existing_classification(self):
        self.db.add(Stress(
            stress_date=date(2024, 1, 1),
            detailed_stress_data={"samples": [[1_704_067_200_000, 12], [1_704_067_260_000, 14]]},
        ))
        self.db.commit()
        report = build_garmin_coverage_report(self.db)
        stress = next(row for row in report["daily"] if row["key"] == "stress_detail")
        self.assertEqual(stress["first_date"], "2024-01-01")
        self.assertGreaterEqual(stress["days_with_data"] + stress["days_partial"], 1)

    def test_activity_rows_keep_zero_separate_from_missing(self):
        self.db.add(Activity(
            activity_id="1",
            start_time=datetime(2024, 6, 1),
            total_training_effect=0.0,
            total_anaerobic_training_effect=None,
        ))
        self.db.commit()
        report = build_garmin_coverage_report(self.db)
        aerobic = next(row for row in report["activity"] if row["key"] == "aerobic_te")
        anaerobic = next(row for row in report["activity"] if row["key"] == "anaerobic_te")
        self.assertEqual(aerobic["present_count"], 1)
        self.assertEqual(aerobic["zero_count"], 1)
        self.assertEqual(anaerobic["missing_count"], 1)
        self.assertEqual(anaerobic["present_count"], 0)
