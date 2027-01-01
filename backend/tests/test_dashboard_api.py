"""Tests for Today dashboard HTTP wrapper."""

from __future__ import annotations

import unittest
from datetime import date
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


class DashboardApiTests(unittest.TestCase):
    def tearDown(self):
        from app.main import app

        app.dependency_overrides.clear()

    def _override(self, app):
        from app.dependencies import get_db, get_data_storage

        def _db():
            yield MagicMock()

        def _storage():
            return MagicMock()

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_data_storage] = _storage

    def test_today_composes_cockpit_payload(self):
        from app.main import app

        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool

        from app.database.models import Base
        from app.dependencies import get_db
        from app.services.coaching_job_runner import CoachingJob
        from app.services.dashboard_snapshot_service import DashboardSnapshotService

        self._override(app)
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        self.addCleanup(engine.dispose)
        self.addCleanup(db.close)
        app.dependency_overrides[get_db] = lambda: db

        def _run_job(key, spec, **_kwargs):
            DashboardSnapshotService(db, MagicMock()).compute_and_store(
                date.fromisoformat(spec["day"]), persist=spec["persist"], versions=spec["versions"],
            )
            return CoachingJob(job_id="job-1", key=key, status="COMPLETE")

        brief = {
            "status": "ok",
            "date": "2026-08-22",
            "persisted": False,
            "athlete_state_summary": {
                "fitness": {"value": 42, "trend": "improving"},
                "recovery": {"value": 72, "trend": "stable"},
                "fatigue": {"value": 48, "trend": "stable"},
            },
            "recommendation": {
                "workout_type": "threshold",
                "decision_status": "recommend",
                "duration_min": 58,
                "target_hr": [158, 164],
                "target_pace": [335, 345],
                "decision_confidence": 0.74,
                "evidence_strength": 0.68,
                "data_quality": 0.82,
            },
            "workout_prescription": {
                "title": "3 x 10 min controlled threshold",
                "total_duration_min": 58,
                "main_set": {
                    "repetitions": 3,
                    "work_duration_min": 10,
                    "recovery_duration_min": 2,
                },
            },
            "decision_explanation": {
                "decision": "threshold",
                "top_reasons": [{"code": "QUALITY_SESSION_DUE", "doc": "Spacing supports quality"}],
                "evidence_strength": 0.68,
                "decision_confidence": 0.74,
            },
            "plan": {
                "week_objective": "Build threshold",
                "sessions": [
                    {"day_offset": 0, "type": "threshold", "duration_min": 58},
                    {"day_offset": 1, "type": "easy_run", "duration_min": 50},
                ],
            },
            "goal": {"target_event": "half_marathon"},
            "training_phase": {"phase": "build"},
            "warnings": [],
            "system_health": "healthy",
            "data_freshness": {"lt2": {"status": "aging", "age_days": 46}},
            "decision_trace": [{"factor": "readiness", "effect": "supports_training", "value": 80}],
            "evidence": {"confidence_reduced": True, "quality_factors": ["aging_lt2"]},
        }
        with (
            patch("app.services.dashboard_snapshot_service.CoachingOrchestrator") as orch,
            patch("app.services.dashboard_snapshot_service.RecommendationLedgerService") as ledger,
            patch("app.services.dashboard_snapshot_service.dashboard_data_quality", return_value={
                "window_days": 28, "derived": {"status": "fresh"}, "activity": {"unverified_dates": []},
            }),
            patch("app.services.dashboard_snapshot_service.RUNNER") as runner,
        ):
            runner.get.return_value = None
            runner.submit.side_effect = _run_job
            orch.return_value.training_decision_brief.return_value = brief
            ledger.return_value.get_latest_active_recommendation.return_value = {
                "recommended_workout_type": "easy_run",
                "decision_status": "recommend",
                "decision_trace": {"items": [{"factor": "readiness", "effect": "limits_intensity"}]},
            }
            client = TestClient(app)
            res = client.get("/api/dashboard/today?target_date=2026-08-22")
        self.assertEqual(runner.submit.call_args.kwargs["spec"]["day"], "2026-08-22")
        ledger.return_value.get_latest_active_recommendation.assert_called_once_with(as_of_date=date(2026, 8, 21))
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["as_of"], "2026-08-22")
        self.assertEqual(body["recommendation"]["workout_type"], "threshold")
        self.assertEqual(body["recommendation"]["prescription"]["total_duration_min"], 58)
        self.assertTrue(body["athlete_state"]["dimensions"])
        self.assertEqual(body["weekly_plan"]["sessions"][0]["type"], "threshold")
        self.assertIn("decision_explanation", body)
        self.assertEqual(body["data_quality_overview"]["window_days"], 28)
        advice = body["decision_explanation"]["advice"]
        self.assertEqual(advice["supporting"], ["Appens vurdering av dagsform ligger høyt nok til vanlig trening."])
        self.assertEqual(
            advice["limitations"],
            [
                "Terskelmålingen er noe eldre (46 dager).",
                "Mangler for valgt dag: søvn, HRV, Body Battery.",
            ],
        )
        self.assertTrue(advice["since_yesterday"]["changed"])
        self.assertEqual(
            advice["since_yesterday"]["changes"],
            ["Appens vurdering av dagsform ligger høyt nok til vanlig trening."],
        )
        self.assertTrue(advice["confidence_reduced"])
        self.assertEqual(body["recommendation"]["confidence"], 0.74)

    def test_what_changed_wraps_delta_service(self):
        from app.main import app

        self._override(app)
        before = {"id": 1, "recommended_workout_type": "easy_run", "input_context": {}}
        after = {"id": 2, "recommended_workout_type": "threshold", "input_context": {}}
        with patch("app.routers.dashboard.RecommendationLedgerService") as ledger_cls:
            ledger = ledger_cls.return_value
            ledger.get_latest_active_recommendation.side_effect = [before, after]
            with patch(
                "app.services.dashboard_snapshot_service.DashboardSnapshotService.wait_for_result",
                return_value={},
            ):
                client = TestClient(app)
                res = client.get("/api/dashboard/what-changed", params={"refresh": "true"})
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["status"], "ok")
        self.assertTrue(body["recommendation_changed"])


if __name__ == "__main__":
    unittest.main()
