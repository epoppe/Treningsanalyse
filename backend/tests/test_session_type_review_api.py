import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from app.database.migrations import get_alembic_config, run_migrations
from app.database.models import Base
from app.database.models.activity import Activity, ActivityType
from app.database.models.coaching_v5 import AthleteFeedback
from app.database.models.lactate_threshold_history import LactateThresholdHistory
from app.database.models.session_type_review import SessionTypeReview
from app.services.athlete_feedback_service import AthleteFeedbackService
from app.services.classified_session_basis import classify_running_activities
from app.services.perceived_load_service import PerceivedLoadService
from app.services.session_type_review_service import SESSION_CLASSIFIER_VERSION
from app.services.training_readiness_service import TrainingReadinessService
from app.storage import DataStorage
from tests.sqlite_test_utils import dispose_engine, make_memory_engine


class SessionTypeReviewApiTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'review.db'}")
        Base.metadata.create_all(engine)
        self.engine = engine
        self.db = sessionmaker(bind=engine)()
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))
        running = ActivityType(type_key="running", type_name="Running")
        cycling = ActivityType(type_key="cycling", type_name="Cycling")
        self.db.add_all([running, cycling])
        self.db.flush()
        self.running_id = running.id
        self.cycling_id = cycling.id
        self.db.add(
            LactateThresholdHistory(
                observed_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
                source="garmin",
                lactate_threshold_heart_rate=170,
                lactate_threshold_speed=3.5,
            )
        )
        self._add_run("1001", hr=162, te=4.0)
        self._add_run("1002", hr=115, te=1.5, duration_s=2400, name="Recovery")
        self.db.add(
            Activity(
                activity_id="2001",
                activity_name="Ride",
                start_time=datetime(2026, 5, 20, 8, tzinfo=timezone.utc),
                duration=3600,
                activity_type_id=self.cycling_id,
            )
        )
        self.db.commit()

        from app.dependencies import get_data_storage, get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_data_storage] = lambda: self.storage
        self.client = TestClient(app)

    def tearDown(self):
        from app.main import app

        app.dependency_overrides.clear()
        self.db.close()
        self.engine.dispose()
        self.tmpdir.cleanup()

    def _add_run(
        self,
        activity_id: str,
        *,
        hr: int,
        te: float,
        duration_s: int = 3600,
        name: str = "Run",
    ) -> None:
        start = datetime(2026, 5, 20, 8, tzinfo=timezone.utc)
        self.db.add(
            Activity(
                activity_id=activity_id,
                activity_name=name,
                start_time=start,
                local_start_date=date(2026, 5, 20),
                duration=duration_s,
                distance=duration_s * 3.0,
                average_heart_rate=hr,
                average_speed=3.0,
                total_training_effect=te,
                activity_type_id=self.running_id,
            )
        )
        records = []
        for second in range(0, duration_s + 1, 30):
            records.append(
                {
                    "activity_id": int(activity_id),
                    "timestamp": start + timedelta(seconds=second),
                    "distance": 3.0 * second,
                    "speed": 3.0,
                    "heart_rate": hr,
                    "cadence": 170,
                }
            )
        self.storage.save_activity_details(records)

    def _get(self, activity_id: str = "1001"):
        return self.client.get(f"/api/activities/{activity_id}/classification")

    def _expected(self, payload: dict) -> dict:
        return {
            "expected_automatic_session_type": payload["automatic_session_type"],
            "expected_classifier_version": payload["classifier_version"],
        }

    def test_unreviewed_run_returns_automatic_classification(self):
        response = self._get()
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["activity_id"], "1001")
        self.assertEqual(body["automatic_session_type"], "threshold")
        self.assertIsNotNone(body["automatic_confidence"])
        self.assertEqual(body["review_status"], "UNREVIEWED")
        self.assertIsNone(body["manual_session_type"])
        self.assertEqual(body["effective_session_type"], "threshold")
        self.assertEqual(body["classifier_version"], SESSION_CLASSIFIER_VERSION)
        self.assertTrue(body["historical_thresholds_available"])
        self.assertIn(body["interval_structure_source"], {"ACTIVITY_LAPS", "NONE"})
        self.assertNotIn("unknown", body["session_types"])

    def test_confirm_stores_snapshot_and_is_idempotent(self):
        shown = self._get().json()
        first = self.client.put(
            "/api/activities/1001/classification",
            json={"decision": "confirm", **self._expected(shown)},
        )
        self.assertEqual(first.status_code, 200)
        saved = first.json()
        self.assertEqual(saved["review_status"], "CONFIRMED")
        self.assertEqual(saved["manual_session_type"], "threshold")
        self.assertEqual(saved["predicted_session_type_at_review"], "threshold")
        self.assertEqual(saved["classifier_version_at_review"], SESSION_CLASSIFIER_VERSION)
        reviewed_at = saved["reviewed_at"]
        second = self.client.put(
            "/api/activities/1001/classification",
            json={"decision": "confirm", **self._expected(shown)},
        )
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["reviewed_at"], reviewed_at)
        self.assertEqual(self.db.query(SessionTypeReview).count(), 1)

    def test_correct_and_change_previous_review(self):
        shown = self._get().json()
        corrected = self.client.put(
            "/api/activities/1001/classification",
            json={"decision": "correct", "session_type": "vo2_intervals", **self._expected(shown)},
        )
        self.assertEqual(corrected.status_code, 200)
        self.assertEqual(corrected.json()["review_status"], "CORRECTED")
        self.assertEqual(corrected.json()["manual_session_type"], "vo2_intervals")
        self.assertEqual(corrected.json()["effective_session_type"], "vo2_intervals")
        self.assertEqual(corrected.json()["automatic_session_type"], "threshold")
        changed = self.client.put(
            "/api/activities/1001/classification",
            json={"decision": "correct", "session_type": "tempo", **self._expected(shown)},
        )
        self.assertEqual(changed.json()["manual_session_type"], "tempo")
        self.assertEqual(self.db.query(SessionTypeReview).count(), 1)

    def test_manual_classification_of_unknown_and_reset(self):
        self.db.query(LactateThresholdHistory).delete()
        self.db.commit()
        shown = self._get("1002").json()
        self.assertEqual(shown["automatic_session_type"], "unknown")
        self.assertIsNone(shown["automatic_confidence"])
        self.assertFalse(shown["historical_thresholds_available"])
        denied = self.client.put(
            "/api/activities/1002/classification",
            json={"decision": "confirm", **self._expected(shown)},
        )
        self.assertEqual(denied.status_code, 422)
        saved = self.client.put(
            "/api/activities/1002/classification",
            json={"decision": "correct", "session_type": "easy_aerobic", **self._expected(shown)},
        )
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["review_status"], "CORRECTED")
        self.assertEqual(saved.json()["predicted_session_type_at_review"], "unknown")
        reset = self.client.delete("/api/activities/1002/classification")
        self.assertEqual(reset.status_code, 200)
        self.assertEqual(reset.json()["review_status"], "UNREVIEWED")
        self.assertIsNone(reset.json()["manual_session_type"])
        self.assertEqual(self.db.query(SessionTypeReview).count(), 0)

    def test_invalid_type_unknown_activity_and_non_run(self):
        shown = self._get().json()
        invalid = self.client.put(
            "/api/activities/1001/classification",
            json={"decision": "correct", "session_type": "unknown", **self._expected(shown)},
        )
        self.assertEqual(invalid.status_code, 422)
        missing = self.client.get("/api/activities/missing/classification")
        self.assertEqual(missing.status_code, 404)
        ride = self.client.get("/api/activities/2001/classification")
        self.assertEqual(ride.status_code, 422)

    def test_changed_classification_before_save_is_rejected(self):
        shown = self._get().json()
        with patch(
            "app.services.session_type_review_service.SessionTypeReviewService._automatic",
            return_value={
                **shown,
                "automatic_session_type": "tempo",
            },
        ):
            response = self.client.put(
                "/api/activities/1001/classification",
                json={"decision": "confirm", **self._expected(shown)},
            )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.db.query(SessionTypeReview).count(), 0)

    def test_later_algorithm_change_does_not_overwrite_review(self):
        shown = self._get().json()
        self.client.put(
            "/api/activities/1001/classification",
            json={"decision": "confirm", **self._expected(shown)},
        )
        changed = {
            **shown,
            "automatic_session_type": "tempo",
            "automatic_confidence": 0.71,
            "classifier_version": "session-type-v2",
        }
        with patch(
            "app.services.session_type_review_service.SessionTypeReviewService._automatic",
            return_value=changed,
        ):
            body = self._get().json()
        self.assertEqual(body["automatic_session_type"], "tempo")
        self.assertEqual(body["predicted_session_type_at_review"], "threshold")
        self.assertEqual(body["manual_session_type"], "threshold")
        self.assertEqual(body["review_status"], "CONFIRMED")
        self.assertEqual(body["classifier_version_at_review"], SESSION_CLASSIFIER_VERSION)

    def test_feedback_and_review_do_not_overwrite_each_other(self):
        feedback = self.client.put(
            "/api/activities/1001/feedback",
            json={"rpe": 6, "pain": 1, "motivation": 3, "session_feel": "hard", "legs": "heavy", "notes": "ok"},
        )
        self.assertEqual(feedback.status_code, 200)
        recorded_at = feedback.json()["feedback"]["recorded_at"]
        shown = self._get().json()
        reviewed = self.client.put(
            "/api/activities/1001/classification",
            json={"decision": "correct", "session_type": "tempo", **self._expected(shown)},
        )
        self.assertEqual(reviewed.status_code, 200)
        kept = self.client.get("/api/activities/1001/feedback").json()["feedback"]
        self.assertEqual(kept["rpe"], 6)
        self.assertEqual(kept["notes"], "ok")
        self.assertEqual(kept["recorded_at"], recorded_at)
        updated = self.client.put(
            "/api/activities/1001/feedback",
            json={"rpe": 7, "pain": 1, "motivation": 3, "session_feel": "hard", "legs": "heavy", "notes": "ny"},
        )
        self.assertEqual(updated.json()["feedback"]["recorded_at"], recorded_at)
        self.assertEqual(updated.json()["feedback"]["rpe"], 7)
        review = self._get().json()
        self.assertEqual(review["manual_session_type"], "tempo")
        self.assertEqual(review["review_status"], "CORRECTED")

    def test_review_without_feedback_does_not_create_feedback(self):
        shown = self._get().json()
        self.client.put(
            "/api/activities/1001/classification",
            json={"decision": "confirm", **self._expected(shown)},
        )
        self.assertEqual(self.db.query(AthleteFeedback).count(), 0)
        self.assertIsNone(AthleteFeedbackService(self.db).get_for_activity("1001"))

    def test_garmin_like_activity_update_keeps_review(self):
        shown = self._get().json()
        self.client.put(
            "/api/activities/1001/classification",
            json={"decision": "confirm", **self._expected(shown)},
        )
        activity = self.db.query(Activity).filter(Activity.activity_id == "1001").one()
        activity.activity_name = "Run resynced"
        activity.duration = 3610
        self.db.commit()
        body = self._get().json()
        self.assertEqual(body["review_status"], "CONFIRMED")
        self.assertEqual(body["manual_session_type"], "threshold")

    def test_review_does_not_change_classification_readiness_or_perceived_load(self):
        activity = self.db.query(Activity).filter(Activity.activity_id == "1001").one()
        before_class = classify_running_activities(self.db, self.storage, [activity])
        before_ready = TrainingReadinessService(self.db).calculate_training_readiness(date(2026, 5, 21))
        before_load = PerceivedLoadService(self.db).analyze(activity, today=date(2026, 5, 21))
        shown = self._get().json()
        self.client.put(
            "/api/activities/1001/classification",
            json={"decision": "correct", "session_type": "race", **self._expected(shown)},
        )
        self.db.expire_all()
        activity = self.db.query(Activity).filter(Activity.activity_id == "1001").one()
        after_class = classify_running_activities(self.db, self.storage, [activity])
        after_ready = TrainingReadinessService(self.db).calculate_training_readiness(date(2026, 5, 21))
        after_load = PerceivedLoadService(self.db).analyze(activity, today=date(2026, 5, 21))
        self.assertEqual(before_class["1001"]["session_type"], after_class["1001"]["session_type"])
        self.assertEqual(before_ready.get("total_score"), after_ready.get("total_score"))
        self.assertEqual(before_ready.get("readiness_status"), after_ready.get("readiness_status"))
        self.assertEqual(before_load, after_load)


class SessionTypeReviewMigrationTests(unittest.TestCase):
    def test_upgrade_preserves_feedback_and_adds_review_table(self):
        with make_memory_engine().connect() as conn:
            engine = conn.engine
            self.addCleanup(engine.dispose)
            cfg = get_alembic_config()
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "f3a91c0e7b44")
            conn.execute(
                text(
                    "INSERT INTO activities(activity_id, activity_name) VALUES ('1001', 'Run')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO athlete_feedback(activity_id, rpe, notes) VALUES ('1001', 5, 'behold')"
                )
            )
            conn.commit()
            command.upgrade(cfg, "a4c8e2b91f70")
            tables = set(inspect(conn).get_table_names())
            self.assertIn("session_type_reviews", tables)
            row = conn.execute(text("SELECT rpe, notes FROM athlete_feedback WHERE activity_id = '1001'")).one()
            self.assertEqual(row[0], 5)
            self.assertEqual(row[1], "behold")
            count = conn.execute(text("SELECT COUNT(*) FROM session_type_reviews")).scalar()
            self.assertEqual(count, 0)

    def test_fresh_database_reaches_review_head(self):
        engine = make_memory_engine()
        try:
            run_migrations(engine, "sqlite:///:memory:")
            self.assertIn("session_type_reviews", inspect(engine).get_table_names())
        finally:
            dispose_engine(engine)
