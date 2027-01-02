"""Publisering, kø, planregel og dataversjon for oppfølgingen."""

from __future__ import annotations

import sqlite3
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.database.models.activity import Activity
from app.database.models.analysis_result_snapshot import AnalysisResultSnapshot
from app.database.models.body_battery import BodyBattery
from app.database.models.coaching_v5 import TrainingPlan, TrainingPlanVersion
from app.database.models.dashboard_snapshot import DashboardSnapshot
from app.database.models.session_type_review import SessionTypeReview
from app.database.models.sleep import HRV, Sleep
from app.database.models.stress import Stress
from app.services.analysis_result_service import AnalysisResultService
from app.services.coaching_job_runner import CoachingJobRunner
from app.services.dashboard_data_version import ALGORITHM_VERSION, collect_versions
from app.services.dashboard_snapshot_service import DashboardSnapshotService
from app.services.plan_dashboard_service import PlanDashboardService
from app.services.plan_vs_actual_service import PlanVsActualService
from app.services.result_publish import ResultPublishError, StaleResultError
from app.services.training_plan_store import TrainingPlanStore


VERSIONS = {
    "data_version": "v1",
    "activity_version": "a1",
    "health_version": "h1",
    "goal_version": "g1",
    "plan_version": "p1",
    "model_version": "coaching-standard-1",
    "algorithm_version": "dashboard-snapshot-1",
}


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_store_failure_is_not_ready(self):
        service = AnalysisResultService(self.db, MagicMock())
        spec = {
            "result_kind": "development",
            "cache_key": "development|period:90d",
            "period": "90d",
            "end_date": date.today().isoformat(),
            "versions": VERSIONS,
        }
        with patch("app.services.analysis_result_service.compute_development_payload", return_value={"domains": [1]}), \
             patch("app.services.analysis_result_service.collect_versions", return_value=VERSIONS), \
             patch.object(self.db, "commit", side_effect=RuntimeError("disk")):
            with self.assertRaises(Exception):
                service.compute_and_store(spec)
        self.assertEqual(self.db.query(AnalysisResultSnapshot).count(), 0)

    def test_cleanup_failure_keeps_published_result(self):
        service = AnalysisResultService(self.db, MagicMock())
        spec = {
            "result_kind": "highlights",
            "cache_key": "highlights|1y",
            "period": "1y",
            "end_date": date.today().isoformat(),
            "versions": VERSIONS,
        }
        with patch("app.services.analysis_result_service.compute_highlights_payload", return_value={"highlights": [1]}), \
             patch("app.services.analysis_result_service.collect_versions", return_value=VERSIONS), \
             patch.object(service, "_trim", side_effect=RuntimeError("trim")):
            stored = service.compute_and_store(spec)
        self.assertEqual(stored["analysis_status"], "READY")
        row = service.matching("highlights", "highlights|1y", "v1")
        self.assertIsNotNone(row)
        self.assertEqual(row.payload["highlights"], [1])

    def test_complete_without_snapshot_does_not_poll_forever(self):
        service = AnalysisResultService(self.db, MagicMock())
        job = MagicMock(job_id="done", status="COMPLETE", error_type=None)
        with patch("app.services.analysis_result_service.collect_versions", return_value=VERSIONS), \
             patch("app.services.analysis_result_service.RUNNER") as runner:
            runner.get.return_value = job
            first = service.read_or_schedule(kind="development", cache_key="k", spec={"period": "90d"})
            second = service.read_or_schedule(kind="development", cache_key="k", spec={"period": "90d"})
        runner.submit.assert_not_called()
        self.assertEqual(first["analysis_status"], "FAILED")
        self.assertEqual(second["analysis_status"], "FAILED")
        self.assertEqual(first["error"]["code"], "RESULT_NOT_PUBLISHED")

    def test_stale_compute_does_not_publish(self):
        service = DashboardSnapshotService(self.db, MagicMock())
        with patch.object(service, "compute_today_payload", return_value={"recommendation": {"workout_type": "easy_run"}}), \
             patch("app.services.dashboard_snapshot_service.collect_versions", return_value={**VERSIONS, "data_version": "v2"}):
            with self.assertRaises(StaleResultError):
                service.compute_and_store(date.today(), persist=False, versions=VERSIONS)
        self.assertEqual(self.db.query(DashboardSnapshot).count(), 0)

    def test_dashboard_store_failure_raises(self):
        service = DashboardSnapshotService(self.db, MagicMock())
        with patch.object(service, "compute_today_payload", return_value={"as_of": date.today().isoformat()}), \
             patch("app.services.dashboard_snapshot_service.collect_versions", return_value=VERSIONS), \
             patch.object(self.db, "commit", side_effect=RuntimeError("commit")):
            with self.assertRaises(Exception):
                service.compute_and_store(date.today(), persist=False, versions=VERSIONS)
        self.assertIsNone(service.matching(date.today(), "preview", "v1"))

    def test_reader_sees_snapshot_even_if_job_still_running(self):
        self.db.add(
            DashboardSnapshot(
                snapshot_id="saved",
                profile_id="local",
                as_of_date=date.today(),
                calculated_at=datetime.now(timezone.utc),
                data_version="v1",
                calculation_mode="preview",
                payload={"as_of": date.today().isoformat(), "recommendation": {"workout_type": "easy_run"}},
                status="READY",
                generation=1,
            )
        )
        self.db.commit()
        service = DashboardSnapshotService(self.db, MagicMock())
        with patch("app.services.dashboard_snapshot_service.collect_versions", return_value=VERSIONS), \
             patch.object(service, "schedule") as schedule:
            result = service.read_or_schedule(date.today())
        schedule.assert_not_called()
        self.assertEqual(result["coaching_status"], "READY")
        self.assertEqual(result["recommendation"]["workout_type"], "easy_run")

    def test_retry_does_not_duplicate_snapshot(self):
        service = DashboardSnapshotService(self.db, MagicMock())
        with patch.object(service, "compute_today_payload", return_value={"as_of": date.today().isoformat(), "n": 1}), \
             patch("app.services.dashboard_snapshot_service.collect_versions", return_value=VERSIONS):
            service.compute_and_store(date.today(), persist=False, versions=VERSIONS)
            service.compute_and_store(date.today(), persist=False, versions=VERSIONS)
        self.assertEqual(self.db.query(DashboardSnapshot).count(), 1)

    def test_analysis_stale_compute_does_not_publish(self):
        service = AnalysisResultService(self.db, MagicMock())
        spec = {
            "result_kind": "development",
            "cache_key": "development|period:90d",
            "period": "90d",
            "end_date": date.today().isoformat(),
            "versions": VERSIONS,
        }
        with patch("app.services.analysis_result_service.compute_development_payload", return_value={"domains": [1]}), \
             patch("app.services.analysis_result_service.collect_versions", return_value={**VERSIONS, "data_version": "v2"}):
            with self.assertRaises(StaleResultError):
                service.compute_and_store(spec)
        self.assertEqual(self.db.query(AnalysisResultSnapshot).count(), 0)

    def test_wait_reads_published_snapshot_instead_of_computing_inline(self):
        service = AnalysisResultService(self.db, MagicMock())
        job = MagicMock(job_id="wait-1", status="RUNNING")
        stored = AnalysisResultSnapshot(
            snapshot_id="pub",
            kind="development",
            cache_key="k",
            calculated_at=datetime.now(timezone.utc),
            data_version="v1",
            payload={"domains": ["lagret"]},
            status="READY",
            generation=1,
        )

        def _publish_during_wait(_job, timeout=None):
            self.db.add(stored)
            self.db.commit()
            job.status = "COMPLETE"
            return job

        with patch("app.services.analysis_result_service.collect_versions", return_value=VERSIONS), \
             patch("app.services.analysis_result_service.RUNNER") as runner, \
             patch.object(service, "compute_and_store") as compute:
            runner.get.side_effect = [None, job]
            runner.submit.return_value = job
            runner.wait.side_effect = _publish_during_wait
            result = service.read_or_schedule(kind="development", cache_key="k", spec={"period": "90d"}, wait=True)
        compute.assert_not_called()
        self.assertEqual(result["analysis_status"], "READY")
        self.assertEqual(result["domains"], ["lagret"])

    def test_repeated_failed_get_does_not_resubmit(self):
        service = DashboardSnapshotService(self.db, MagicMock())
        job = MagicMock(job_id="fail-1", status="FAILED", error_type="RuntimeError", next_retry_at=None, attempts=2)
        with patch("app.services.dashboard_snapshot_service.collect_versions", return_value=VERSIONS), \
             patch("app.services.dashboard_snapshot_service.RUNNER") as runner, \
             patch.object(service, "schedule") as schedule, \
             patch.object(service, "light_week", return_value={"status": "MISSING", "sessions": []}), \
             patch("app.services.dashboard_snapshot_service.dashboard_data_quality", return_value=None):
            runner.get.return_value = job
            first = service.read_or_schedule(date.today())
            second = service.read_or_schedule(date.today())
        schedule.assert_not_called()
        self.assertEqual(first["coaching_status"], "FAILED")
        self.assertEqual(second["coaching_status"], "FAILED")

    def test_historical_read_schedules_without_inline_compute(self):
        service = DashboardSnapshotService(self.db, MagicMock())
        historical = date.today() - timedelta(days=1)
        job = MagicMock(job_id="hist-1", status="PENDING", queue_wait_ms=1)
        with patch("app.services.dashboard_snapshot_service.collect_versions", return_value=VERSIONS), \
             patch.object(service, "schedule", return_value=job) as schedule, \
             patch.object(service, "compute_today_payload") as compute, \
             patch.object(service, "light_week", return_value={"status": "MISSING", "sessions": []}), \
             patch("app.services.dashboard_snapshot_service.dashboard_data_quality", return_value=None):
            result = service.read_or_schedule(historical)
        compute.assert_not_called()
        schedule.assert_called_once()
        self.assertEqual(schedule.call_args.args[0], historical)
        self.assertIn(result["coaching_status"], {"REFRESHING", "QUEUED"})
        self.assertEqual(result["as_of"], historical.isoformat())

    def test_plan_store_failure_is_not_ready(self):
        service = PlanDashboardService(self.db, MagicMock())
        with patch.object(service, "stored_weekly", return_value=None), \
             patch("app.services.plan_dashboard_service.collect_versions", return_value=VERSIONS), \
             patch("app.services.plan_dashboard_service.PpapMetricsService"), \
             patch("app.services.plan_dashboard_service.GoalContextService") as goal_cls, \
             patch("app.services.plan_dashboard_service.TrainingPhaseService") as phase_cls, \
             patch("app.services.plan_dashboard_service.PlanAdaptationService") as adapt_cls, \
             patch("app.services.plan_dashboard_service.MesocyclePlanner") as meso_cls, \
             patch("app.services.plan_dashboard_service.PlanVsActualService") as pva, \
             patch("app.services.plan_dashboard_service.PlanStabilityService") as stability, \
             patch.object(self.db, "commit", side_effect=RuntimeError("commit")):
            goal_cls.return_value.build.return_value = {}
            phase_cls.return_value.determine.return_value = {}
            adapt_cls.return_value.assess.return_value = {}
            meso_cls.return_value.plan.return_value = {"mesocycle": []}
            pva.return_value.compare.return_value = {"days": [], "summary": None}
            stability.return_value.from_history.return_value = {"status": None}
            with self.assertRaises(Exception):
                service.compute_and_store(date.today(), mesocycle_weeks=5, versions=VERSIONS)
        self.assertEqual(self.db.query(AnalysisResultSnapshot).count(), 0)


class QueueTests(unittest.TestCase):
    def tearDown(self):
        CoachingJobRunner().reset_for_tests()

    def test_waiting_jobs_do_not_start_extra_processes(self):
        runner = CoachingJobRunner(max_job_seconds=8, max_running=1, max_pending=4)
        runner.submit("a", spec={"kind": "hang_test", "seconds": 4}, auto_retry=False)
        runner.submit("b", spec={"kind": "hang_test", "seconds": 4}, auto_retry=False)
        runner.submit("c", spec={"kind": "ok_test", "value": 3}, auto_retry=False)
        deadline = time.time() + 6
        seen = 0
        while time.time() < deadline:
            seen = max(seen, runner.running_process_count())
            if seen >= 1:
                break
            time.sleep(0.05)
        time.sleep(0.3)
        self.assertLessEqual(runner.running_process_count(), 1)
        self.assertEqual(runner.get("b").status, "PENDING")
        self.assertEqual(runner.get("c").status, "PENDING")
        self.assertGreaterEqual(seen, 1)
        runner.reset_for_tests()

    def test_queue_order_starts_oldest_waiting_job(self):
        runner = CoachingJobRunner(max_job_seconds=8, max_running=1, max_pending=4)
        first = runner.submit("first", spec={"kind": "hang_test", "seconds": 1.2}, auto_retry=False)
        second = runner.submit("second", spec={"kind": "ok_test", "value": 2}, auto_retry=False)
        third = runner.submit("third", spec={"kind": "ok_test", "value": 3}, auto_retry=False)
        runner.wait(first, timeout=6)
        done_second = runner.wait(second, timeout=6)
        done_third = runner.wait(third, timeout=6)
        self.assertEqual(done_second.status, "COMPLETE")
        self.assertEqual(done_third.status, "COMPLETE")
        self.assertLessEqual(done_second.started_at, done_third.started_at)
        runner.reset_for_tests()

    def test_full_waiting_queue_rejects_new_job(self):
        runner = CoachingJobRunner(max_job_seconds=6, max_running=1, max_pending=1)
        runner.submit("run", spec={"kind": "hang_test", "seconds": 3}, auto_retry=False)
        waiting = runner.submit("wait", spec={"kind": "hang_test", "seconds": 3}, auto_retry=False)
        rejected = runner.submit("late", spec={"kind": "ok_test"}, auto_retry=False)
        self.assertEqual(waiting.status, "PENDING")
        self.assertEqual(rejected.error_type, "QueueFull")
        runner.reset_for_tests()

    def test_superseded_retry_timer_does_not_revive_job(self):
        runner = CoachingJobRunner(max_job_seconds=6, max_running=1, max_pending=4)
        failed = runner.submit("fam|v1", spec={"kind": "fail_test"}, family="fam", auto_retry=True)
        deadline = time.time() + 6
        while time.time() < deadline and runner.get("fam|v1").status != "RETRYING":
            time.sleep(0.05)
        self.assertEqual(runner.get("fam|v1").status, "RETRYING")
        runner.submit("fam|v2", spec={"kind": "ok_test", "value": 4}, family="fam", auto_retry=False)
        time.sleep(2.4)
        stale = runner.get("fam|v1")
        self.assertEqual(stale.status, "CANCELLED")
        self.assertNotEqual(stale.job_id, runner.get("fam|v2").job_id)
        runner.wait(runner.get("fam|v2"), timeout=6)
        runner.reset_for_tests()

    def test_timeout_does_not_write_database_row(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = str(Path(folder) / "publish.db")
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE published (token TEXT, payload TEXT)")
            conn.commit()
            conn.close()
            runner = CoachingJobRunner(max_job_seconds=1.0, max_running=1, max_pending=2)
            job = runner.submit(
                "db-timeout",
                spec={"kind": "publish_db_test", "seconds": 6, "token": "late", "db_path": db_path, "payload": "ufullstendig"},
                auto_retry=False,
            )
            finished = runner.wait(job, timeout=6)
            self.assertEqual(finished.status, "TIMEOUT")
            conn = sqlite3.connect(db_path)
            count = conn.execute("SELECT COUNT(*) FROM published").fetchone()[0]
            conn.close()
            self.assertEqual(count, 0)
            runner.reset_for_tests()

    def test_shutdown_stops_running_process(self):
        runner = CoachingJobRunner(max_job_seconds=8, max_running=1, max_pending=2)
        runner.submit("stop", spec={"kind": "hang_test", "seconds": 6}, auto_retry=False)
        deadline = time.time() + 3
        while time.time() < deadline and runner.running_process_count() < 1:
            time.sleep(0.05)
        self.assertGreaterEqual(runner.running_process_count(), 1)
        runner.shutdown()
        self.assertEqual(runner.running_process_count(), 0)
        runner.reset_for_tests()


class PlanDateTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.store = TrainingPlanStore(self.db)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def _plan(self, week_start: date, objective: str) -> dict:
        return self.store.persist_new_plan(
            week_start=week_start,
            payload={
                "week_objective": objective,
                "sessions": [{"day_offset": 0, "type": "easy_run", "duration_min": 40}],
            },
        )

    def test_monday_plan_is_shared(self):
        monday = date(2026, 12, 21)
        created = self._plan(monday, "Mandagsuke")
        wednesday = date(2026, 12, 23)
        today = DashboardSnapshotService(self.db, None).light_week(wednesday)
        plan = PlanDashboardService(self.db, None).stored_weekly(wednesday)
        self.assertEqual(today["plan_id"], created["plan_id"])
        self.assertEqual(plan["plan_id"], created["plan_id"])
        self.assertEqual(today["week_start"], "2026-12-21")
        self.assertEqual(today["sessions"][0]["type"], plan["sessions"][0]["type"])

    def test_midweek_plan_is_visible_from_its_start(self):
        created = self._plan(date(2026, 12, 23), "Onsdagsstart")
        self.assertIsNone(self.store.get_plan_for_date(date(2026, 12, 22)))
        found = DashboardSnapshotService(self.db, None).light_week(date(2026, 12, 24))
        plan = PlanDashboardService(self.db, None).stored_weekly(date(2026, 12, 24))
        self.assertEqual(found["plan_id"], created["plan_id"])
        self.assertEqual(plan["plan_id"], created["plan_id"])
        self.assertEqual(found["week_start"], "2026-12-23")

    def test_midweek_plan_keeps_only_days_through_sunday(self):
        created = self._plan(date(2026, 12, 25), "Fredagsstart")
        self.store.persist_new_plan(
            week_start=date(2026, 12, 25),
            payload={
                "week_objective": "Fredagsstart",
                "sessions": [
                    {"day_offset": 0, "type": "easy_run", "duration_min": 40},
                    {"day_offset": 1, "type": "easy_run", "duration_min": 35},
                    {"day_offset": 2, "type": "rest", "duration_min": 0},
                    {"day_offset": 3, "type": "long_run", "duration_min": 70},
                ],
            },
            previous_plan_id=created["plan_id"],
        )
        week = DashboardSnapshotService(self.db, None).light_week(date(2026, 12, 26))
        plan = PlanDashboardService(self.db, None).stored_weekly(date(2026, 12, 26))
        self.assertEqual([session["date"] for session in week["sessions"]], [
            "2026-12-25", "2026-12-26", "2026-12-27",
        ])
        self.assertEqual([session["weekday"] for session in week["sessions"]], [4, 5, 6])
        self.assertEqual([session["date"] for session in plan["sessions"]], [
            "2026-12-25", "2026-12-26", "2026-12-27",
        ])
        compared = PlanVsActualService(self.db).compare(plan, week_start=date(2026, 12, 25))
        self.assertEqual([day["date"] for day in compared["days"]], [
            "2026-12-25", "2026-12-26", "2026-12-27",
        ])

    def test_other_weeks_are_not_used(self):
        self._plan(date(2026, 12, 14), "Forrige")
        self._plan(date(2026, 12, 28), "Neste")
        self.assertIsNone(self.store.get_plan_for_date(date(2026, 12, 23)))
        missing = DashboardSnapshotService(self.db, None).light_week(date(2026, 12, 23))
        self.assertEqual(missing["status"], "MISSING")
        self.assertEqual(missing["sessions"], [])


class VersionTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_health_and_activity_gaps_change_version(self):
        sleep = Sleep(sleep_date=date(2024, 1, 1), sleep_score=70, updated_at=datetime(2024, 1, 2))
        hrv = HRV(measurement_date=date(2024, 1, 1), updated_at=datetime(2024, 1, 2))
        stress = Stress(stress_date=date(2024, 2, 1), stress_level=20, updated_at=datetime(2024, 2, 2))
        battery = BodyBattery(date=date(2024, 2, 1), max_body_battery=80, updated_at=datetime(2024, 2, 2))
        activity = Activity(
            activity_id="a",
            start_time=datetime(2024, 3, 1, 7, 0, 0),
            duration=1800,
            distance=5000,
            average_heart_rate=140,
            training_effect_label="AEROBIC_BASE",
        )
        self.db.add_all([sleep, hrv, stress, battery, activity])
        self.db.commit()
        before = collect_versions(self.db)
        sleep.sleep_score = 72
        sleep.updated_at = datetime(2026, 12, 28, 9, 0, 0)
        hrv.updated_at = datetime(2026, 12, 28, 9, 0, 0)
        stress.stress_level = 40
        stress.updated_at = datetime(2026, 12, 28, 9, 0, 0)
        battery.max_body_battery = 70
        battery.updated_at = datetime(2026, 12, 28, 9, 0, 0)
        activity.average_heart_rate = 155
        activity.training_effect_label="TEMPO"
        self.db.add(
            SessionTypeReview(
                activity_id="a",
                manual_session_type="easy",
                review_status="confirmed",
            )
        )
        self.db.commit()
        after = collect_versions(self.db)
        self.assertNotEqual(before["health_version"], after["health_version"])
        self.assertNotEqual(before["activity_version"], after["activity_version"])
        self.assertNotEqual(before["data_version"], after["data_version"])

    def test_algorithm_version_is_part_of_data_version(self):
        before = collect_versions(self.db)
        with patch("app.services.dashboard_data_version.ALGORITHM_VERSION", "dashboard-snapshot-changed"):
            after = collect_versions(self.db)
        self.assertNotEqual(before["data_version"], after["data_version"])
        self.assertEqual(before["algorithm_version"], ALGORITHM_VERSION)

    def test_goal_and_plan_change_version(self):
        before = collect_versions(self.db)
        plan = TrainingPlan(week_start=date(2026, 12, 21), is_active=True, current_version_id=None)
        self.db.add(plan)
        self.db.flush()
        version = TrainingPlanVersion(
            plan_id=plan.id,
            version=1,
            created_at=datetime.now(timezone.utc),
            sessions_json=[],
            week_objective="Test",
        )
        self.db.add(version)
        self.db.flush()
        plan.current_version_id = version.id
        self.db.commit()
        after_plan = collect_versions(self.db)
        self.assertNotEqual(before["plan_version"], after_plan["plan_version"])
        with patch("app.services.dashboard_data_version.settings") as settings:
            settings.ATHLETE_GOAL_TYPE = "race"
            settings.ATHLETE_GOAL_EVENT = "10k"
            settings.ATHLETE_GOAL_TARGET_DATE = "2027-05-01"
            settings.ATHLETE_GOAL_TARGET_TIME_SEC = 2400
            settings.ATHLETE_GOAL_PRIORITY = "A"
            after_goal = collect_versions(self.db)
        self.assertNotEqual(after_plan["goal_version"], after_goal["goal_version"])
