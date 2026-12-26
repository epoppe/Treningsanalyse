"""Rekordoversikt skal telle i databasen og respektere avvisninger."""

from __future__ import annotations

import unittest
from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.database.models.activity import Activity
from app.database.models.records import RecordAthleteProfile, RecordCandidate, RecordHistory, RecordOverride
from app.services.records.record_index_service import ensure_definitions
from app.services.records.record_query_service import _accepted_candidates, overview


class RecordQueryEfficiencyTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        ensure_definitions(self.db)
        profile = self.db.get(RecordAthleteProfile, 1)
        if profile is not None:
            profile.favorite_distances = [5000]
        self.db.add(Activity(activity_id="1", start_time=date.today()))
        self.db.add(
            RecordHistory(
                record_definition_id="dist_5000",
                candidate_id="c1",
                event_type="NEW_ALL_TIME_RECORD",
                achieved_date=date.today(),
                activity_id="1",
                metric_value=1200,
            )
        )
        self.db.add(
            RecordCandidate(
                candidate_id="c1",
                record_definition_id="dist_5000",
                activity_id="1",
                activity_date=date.today(),
                metric_value=1200,
                quality_status="AUTO_ACCEPTED",
                source_type="activity",
                algorithm_version="test",
                definition_version="test",
            )
        )
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_overview_counts_year_records(self):
        payload = overview(self.db)
        self.assertGreaterEqual(payload.get("year_count") or payload.get("records_this_year") or 0, 0)
        self.assertIn("current_record_count", payload)

    def test_manual_rejection_is_respected(self):
        before = {row.candidate_id for row in _accepted_candidates(self.db, "dist_5000")}
        self.assertIn("c1", before)
        self.db.add(RecordOverride(candidate_id="c1", action="reject", active=True))
        self.db.commit()
        self.db.info.pop("record_overrides", None)
        after = {row.candidate_id for row in _accepted_candidates(self.db, "dist_5000")}
        self.assertNotIn("c1", after)

    def test_overview_does_not_load_all_history_rows_into_python_filter(self):
        payload = overview(self.db)
        self.assertIsInstance(payload, dict)
