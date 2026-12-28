"""Tests for plan dashboard HTTP wrapper."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


class PlanDashboardApiTests(unittest.TestCase):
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

    def test_plan_composes_cockpit_payload(self):
        from app.main import app

        self._override(app)
        weekly = {
            "plan_id": 12,
            "version": 2,
            "week_start": "2026-08-18",
            "week_objective": "Build threshold",
            "sessions": [
                {"day_offset": 0, "type": "threshold", "duration_min": 58},
                {"day_offset": 1, "type": "easy_run", "duration_min": 50},
            ],
        }
        meso = {
            "start": "2026-08-18",
            "weeks": 5,
            "selected_candidate": "balanced",
            "mesocycle": [{"week": 1, "phase": "build", "target_volume": [220, 320]}],
            "source": "personalized",
            "evidence_strength": 0.62,
            "note": "Weekly targets only",
        }
        adaptation = {
            "plan_status": "keep",
            "changes": [],
            "reason": ["no_quality_conflict"],
            "confidence": 0.7,
            "signals": {"hrv_delta_pct": 2.1},
            "note": "Does not change permanent athlete preferences.",
        }
        with patch("app.services.plan_dashboard_service.TrainingPlanStore") as store_cls:
            store = store_cls.return_value
            store.get_plan_for_date.return_value = weekly
            store.list_versions.return_value = [
                {
                    "version": 2,
                    "created_at": "2026-08-20T10:00:00+00:00",
                    "changes": [],
                    "reason": ["no_quality_conflict"],
                    "week_objective": "Build threshold",
                    "session_count": 2,
                }
            ]
            with patch("app.services.plan_dashboard_service.PpapMetricsService"), \
                 patch("app.services.plan_dashboard_service.GoalContextService") as goal_cls:
                goal_cls.return_value.build.return_value = {"target_event": "half_marathon"}
                with patch("app.services.plan_dashboard_service.TrainingPhaseService") as phase_cls:
                    phase_cls.return_value.determine.return_value = {"phase": "build"}
                    with patch("app.services.plan_dashboard_service.PlanAdaptationService") as adapt_cls:
                        adapt_cls.return_value.assess.return_value = adaptation
                        with patch("app.services.plan_dashboard_service.MesocyclePlanner") as meso_cls:
                            meso_cls.return_value.plan.return_value = meso
                            with patch("app.services.plan_dashboard_service.PlanVsActualService") as pva_cls:
                                pva_cls.return_value.compare.return_value = {
                                    "week_start": "2026-08-18",
                                    "days": [],
                                    "summary": {"planned_count": 2, "completed_count": 1},
                                }
                                with patch("app.services.plan_dashboard_service.PlanStabilityService") as stab_cls:
                                    stab_cls.return_value.from_history.return_value = {"status": "stable"}
                                    with patch(
                                        "app.services.plan_dashboard_service.collect_versions",
                                        return_value={
                                            "data_version": "v1",
                                            "activity_version": "a",
                                            "health_version": "h",
                                            "goal_version": "g",
                                            "plan_version": "p",
                                            "model_version": "m",
                                            "algorithm_version": "alg",
                                        },
                                    ):
                                        from datetime import date
                                        from app.services.plan_dashboard_service import PlanDashboardService

                                        body = PlanDashboardService(MagicMock(), MagicMock()).compute_and_store(
                                            date(2026, 8, 18),
                                            mesocycle_weeks=5,
                                        )
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["source"], "stored")
        self.assertEqual(body["weekly_plan"]["sessions"][0]["type"], "threshold")
        self.assertEqual(body["mesocycle"]["selected_candidate"], "balanced")
        self.assertEqual(body["plan_adaptation"]["plan_status"], "keep")
        self.assertEqual(len(body["version_history"]), 1)
        self.assertIn("vs_actual", body)

    def test_plan_wait_uses_background_job(self):
        from app.main import app

        self._override(app)
        with patch("app.routers.dashboard.PlanDashboardService") as service_cls:
            service_cls.return_value.wait_for_result.return_value = {"status": "ok", "plan_status": "READY"}
            client = TestClient(app)
            res = client.get("/api/dashboard/plan", params={"wait": "true"})
        self.assertEqual(res.status_code, 200)
        service_cls.return_value.wait_for_result.assert_called_once()
        service_cls.return_value.compute_and_store.assert_not_called()

    def test_plan_open_does_not_build_or_activate_plan(self):
        from app.main import app

        self._override(app)
        weekly = {
            "plan_id": 12,
            "version": 2,
            "week_start": "2026-08-18",
            "week_objective": "Build threshold",
            "sessions": [{"day_offset": 0, "type": "easy_run", "duration_min": 40}],
        }
        with patch("app.services.plan_dashboard_service.TrainingPlanStore") as store_cls, \
             patch("app.services.plan_dashboard_service.MesocyclePlanner") as meso_cls, \
             patch("app.services.plan_dashboard_service.WeeklyPlanService", create=True) as weekly_cls, \
             patch("app.services.plan_dashboard_service.collect_versions", return_value={"data_version": "v1"}), \
             patch("app.services.plan_dashboard_service.PlanVsActualService") as pva_cls, \
             patch("app.services.plan_dashboard_service.RUNNER") as runner:
            store_cls.return_value.get_plan_for_date.return_value = weekly
            store_cls.return_value.list_versions.return_value = []
            pva_cls.return_value.compare.return_value = {"days": [], "summary": {}}
            runner.get.return_value = None
            runner.submit.return_value = MagicMock(job_id="plan-job", status="PENDING", queue_wait_ms=None)
            client = TestClient(app)
            res = client.get("/api/dashboard/plan")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["weekly_plan"]["sessions"][0]["type"], "easy_run")
        meso_cls.assert_not_called()
        weekly_cls.assert_not_called()
        runner.submit.assert_called()


if __name__ == "__main__":
    unittest.main()
