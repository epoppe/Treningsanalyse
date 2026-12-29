"""Tester for dokumenterte endringsforklaringer."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta

from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.database.models.change_explanation import DataChangeCause, ResultChangeEvent
from app.database.models.analysis_result_snapshot import AnalysisResultSnapshot
from app.database.models.records import RecordHistory
from app.services.change_explanation_service import (
    display_changed,
    explain_stored_history,
    latest_changes,
    publish_change,
    record_cause,
    values_compatible,
)
from tests.sqlite_test_utils import dispose_engine, make_memory_engine


class ChangeExplanationTests(unittest.TestCase):
    def setUp(self):
        self.engine = make_memory_engine()
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        dispose_engine(self.engine)

    def _stamp_causes(self, when: datetime) -> None:
        for row in self.db.query(DataChangeCause).all():
            row.recorded_at = when
        self.db.commit()

    def _publish(self, **overrides):
        payload = dict(
            result_type="form_development",
            result_id="dev-90d",
            idempotency_key=overrides.pop("idempotency_key", "dev-1"),
            previous_version="v1",
            new_version="v2",
            previous_value=3.40,
            new_value=3.55,
            unit="m/s",
            period="90d",
            previous_period="90d",
            analysis_start=date(2026, 9, 1),
            analysis_end=date(2026, 12, 1),
            calculated_at=datetime(2026, 12, 2, 8, 0, 0),
            previous_calculated_at=datetime(2026, 12, 1, 8, 0, 0),
            previous_algorithm="analysis-workspace-1",
            new_algorithm="analysis-workspace-1",
            commit=True,
        )
        payload.update(overrides)
        return publish_change(self.db, **payload)

    def test_new_session_and_historical_backfill_are_distinct(self):
        record_cause(
            self.db,
            category="new_training",
            idempotency_key="cause-new",
            source_kind="sync",
            source_ref="sync-1",
            affected_start=date(2026, 12, 1),
            affected_end=date(2026, 12, 1),
            subject_type="activity",
            subject_count=1,
            commit=True,
        )
        self._stamp_causes(datetime(2026, 12, 1, 12, 0, 0))
        new_event = self._publish(idempotency_key="event-new")
        self.assertEqual(new_event["cause_category"], "new_training")
        self.assertIn("ny trening", new_event["explanation"])

        record_cause(
            self.db,
            category="historical_backfill",
            idempotency_key="cause-hr",
            source_kind="sync",
            source_ref="fit-1",
            affected_start=date(2026, 9, 10),
            affected_end=date(2026, 9, 12),
            subject_type="activity_hr",
            subject_count=3,
            detail={"subject_count": 3},
            commit=True,
        )
        self._stamp_causes(datetime(2026, 12, 2, 8, 30, 0))
        backfill = self._publish(
            idempotency_key="event-backfill",
            previous_version="v2",
            new_version="v3",
            previous_value=3.55,
            new_value=3.70,
            previous_calculated_at=datetime(2026, 12, 2, 8, 0, 0),
            calculated_at=datetime(2026, 12, 2, 9, 0, 0),
        )
        self.assertIn(backfill["cause_category"], {"historical_backfill", "combination"})
        self.assertIn("flere dokumenterte årsaker", backfill["explanation"])
        self.assertNotIn("ny prestasjon i dag", backfill["explanation"])

    def test_corrected_older_measurement_is_not_progress(self):
        record_cause(
            self.db,
            category="data_correction",
            idempotency_key="cause-fix",
            source_kind="repair",
            source_ref="repair-1",
            affected_start=date(2026, 10, 1),
            affected_end=date(2026, 10, 1),
            commit=True,
        )
        self._stamp_causes(datetime(2026, 12, 1, 12, 0, 0))
        event = self._publish(idempotency_key="event-fix")
        self.assertEqual(event["cause_category"], "data_correction")
        self.assertIn("ikke fysisk fremgang", event["explanation"])

    def test_algorithm_change_is_not_comparable(self):
        event = self._publish(
            idempotency_key="event-algo",
            previous_algorithm="analysis-workspace-1",
            new_algorithm="analysis-workspace-2",
        )
        self.assertFalse(event["comparable"])
        self.assertIn("ny metode", event["explanation"])
        self.assertNotIn("fremgang", event["explanation"])

    def test_settings_change(self):
        record_cause(
            self.db,
            category="settings_change",
            idempotency_key="cause-goal",
            source_kind="settings",
            source_ref="goal",
            commit=True,
        )
        self._stamp_causes(datetime(2026, 12, 1, 12, 0, 0))
        event = self._publish(
            result_type="recommendation",
            result_id="2026-12-02",
            idempotency_key="event-goal",
            previous_text="easy_run",
            new_text="rest",
            previous_value=None,
            new_value=None,
            force_category="settings_change",
        )
        self.assertIn("innstillinger", event["explanation"])

    def test_unknown_cause(self):
        event = self._publish(idempotency_key="event-unknown")
        self.assertEqual(event["cause_status"], "unknown")
        self.assertIn("ikke dokumentert", event["explanation"])

    def test_identical_recalculation_creates_no_event(self):
        event = self._publish(
            idempotency_key="event-same",
            previous_version="same",
            new_version="same",
            previous_value=3.40,
            new_value=3.40,
            previous_text="Fart",
            new_text="Fart",
        )
        self.assertIsNone(event)
        self.assertEqual(self.db.query(ResultChangeEvent).count(), 0)

    def test_filter_or_period_change_is_incompatible(self):
        self.assertFalse(values_compatible(
            previous_period="90d",
            new_period="28d",
            previous_unit="m/s",
            new_unit="m/s",
            previous_algorithm="a",
            new_algorithm="a",
        ))
        self.assertFalse(values_compatible(
            previous_period="90d",
            new_period="90d",
            previous_unit="m/s",
            new_unit="bpm",
            previous_algorithm="a",
            new_algorithm="a",
        ))

    def test_small_rounding_is_not_display_worthy(self):
        self.assertFalse(display_changed(100.0, 100.01, unit="score"))

    def test_historical_record_has_no_today_alert(self):
        event = self._publish(
            result_type="record",
            result_id="dist_5000",
            idempotency_key="record-hist",
            previous_value=1300,
            new_value=1280,
            unit="s",
            historical_record=True,
            achieved_at=date(2024, 5, 1),
            detected_at=datetime(2026, 12, 2, 10, 0, 0),
        )
        self.assertFalse(event["notify"])
        self.assertEqual(event["achieved_at"], "2024-05-01")
        self.assertIn("oppnådd tidligere", event["explanation"])

    def test_retry_does_not_duplicate(self):
        first = self._publish(idempotency_key="event-retry")
        second = self._publish(idempotency_key="event-retry", new_value=3.90)
        self.assertEqual(first["event_id"], second["event_id"])
        self.assertEqual(self.db.query(ResultChangeEvent).count(), 1)

    def test_stale_generation_cannot_publish(self):
        event = self._publish(idempotency_key="event-stale", generation=2, latest_generation=4)
        self.assertIsNone(event)
        self.assertEqual(latest_changes(self.db), [])

    def test_cause_outside_window_is_not_used(self):
        record_cause(
            self.db,
            category="new_training",
            idempotency_key="cause-old",
            source_kind="sync",
            affected_start=date(2026, 12, 1),
            affected_end=date(2026, 12, 1),
            commit=True,
        )
        self._stamp_causes(datetime(2026, 12, 1, 12, 0, 0))
        # Årsaken ligger etter beregningsvinduet og skal derfor ikke brukes.
        event = self._publish(
            idempotency_key="event-window",
            previous_calculated_at=datetime(2020, 1, 1),
            calculated_at=datetime(2020, 1, 2),
        )
        self.assertEqual(event["cause_status"], "unknown")

    def test_stored_snapshots_explain_without_recalculation(self):
        self.db.add(AnalysisResultSnapshot(
            snapshot_id="old",
            kind="development",
            cache_key="development|period:90d:2026-12-01|mh=1",
            period="90d",
            start_date=date(2026, 9, 1),
            end_date=date(2026, 12, 1),
            calculated_at=datetime(2026, 12, 1, 8, 0, 0),
            data_version="v1",
            algorithm_version="analysis-workspace-1",
            model_version="coaching-standard-1",
            payload={"domains": [{"metric": "ctl", "label": "Form (CTL)", "current": 40.0}]},
            status="STALE",
            generation=1,
        ))
        self.db.add(AnalysisResultSnapshot(
            snapshot_id="new",
            kind="development",
            cache_key="development|period:90d:2026-12-01|mh=1",
            period="90d",
            start_date=date(2026, 9, 1),
            end_date=date(2026, 12, 1),
            calculated_at=datetime(2026, 12, 2, 8, 0, 0),
            data_version="v2",
            algorithm_version="analysis-workspace-1",
            model_version="coaching-standard-1",
            payload={"domains": [{"metric": "ctl", "label": "Form (CTL)", "current": 42.0}]},
            status="READY",
            generation=2,
        ))
        self.db.commit()
        published = explain_stored_history(self.db)
        self.assertGreaterEqual(published, 1)
        rows = latest_changes(self.db, result_type="form_development")
        self.assertTrue(rows)
        self.assertEqual(rows[0]["cause_status"], "unknown")
        self.assertEqual(explain_stored_history(self.db), 0)

    def test_identical_stored_snapshots_create_no_event(self):
        payload = {"domains": [{"metric": "ctl", "label": "Form (CTL)", "current": 40.0}]}
        for snapshot_id, version, generation in (("a", "v1", 1), ("b", "v2", 2)):
            self.db.add(AnalysisResultSnapshot(
                snapshot_id=snapshot_id,
                kind="development",
                cache_key="same",
                period="90d",
                calculated_at=datetime(2026, 12, generation, 8, 0, 0),
                data_version=version,
                algorithm_version="analysis-workspace-1",
                payload=payload,
                status="READY",
                generation=generation,
            ))
        self.db.commit()
        self.assertEqual(explain_stored_history(self.db), 0)
        self.assertEqual(self.db.query(ResultChangeEvent).count(), 0)

    def test_stored_historical_record_is_not_a_today_alert(self):
        self.db.add(RecordHistory(
            record_definition_id="dist_5000",
            candidate_id="c1",
            activity_id="a1",
            achieved_date=date(2024, 5, 1),
            metric_value=1200,
            previous_value=1210,
            event_type="NEW_ALL_TIME_RECORD",
            created_at=datetime(2026, 12, 2, 10, 0, 0),
        ))
        self.db.commit()
        explain_stored_history(self.db)
        rows = latest_changes(self.db, result_type="record")
        self.assertTrue(rows)
        self.assertFalse(rows[0]["notify"])
        self.assertIn("oppnådd tidligere", rows[0]["explanation"])
