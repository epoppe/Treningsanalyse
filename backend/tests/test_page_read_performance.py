"""Regresjon for lokal sidevisning, jobbgrenser og varige analyseresultater."""

from __future__ import annotations

import time
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.models import Base, Sleep
from app.database.models.activity import Activity
from app.database.models.analysis_result_snapshot import AnalysisResultSnapshot
from app.database.models.dashboard_snapshot import DashboardSnapshot
from app.database.models.sync_job import SyncJob
from app.services.analysis_result_service import AnalysisResultService
from app.services.coaching_job_runner import CoachingJobRunner
from app.services.dashboard_data_version import collect_versions
from app.services.dashboard_snapshot_service import DashboardSnapshotService
from app.services.result_publish import StaleResultError
from app.services.next_best_workout_service import NextBestWorkoutService
from app.services.plan_dashboard_service import PlanDashboardService
from app.services.sleep_range_read import read_sleep_range


VERSIONS = {
    "data_version": "v1",
    "activity_version": "a1",
    "health_version": "h1",
    "goal_version": "g1",
    "plan_version": "p1",
    "model_version": "m1",
    "algorithm_version": "alg1",
}


class SleepReadTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.writes = {"n": 0}

        @event.listens_for(self.db, "after_flush")
        def _count_flush(session, flush_context):
            self.writes["n"] += 1

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_range_read_returns_available_days_and_keeps_zero(self):
        self.db.add(
            Sleep(
                sleep_date=date(2026, 12, 20),
                total_sleep_time=0,
                awake_time=0,
                overall_score=None,
                sleep_score=80,
            )
        )
        self.db.add(
            Sleep(
                sleep_date=date(2026, 12, 22),
                total_sleep_time=3600,
                awake_time=0,
                overall_score=77,
            )
        )
        self.db.commit()
        self.writes["n"] = 0
        rows = read_sleep_range(self.db, date(2026, 12, 20), date(2026, 12, 22))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["awake_time"], 0)
        self.assertEqual(rows[0]["sleep_time"], 0)
        self.assertIsNone(rows[0]["overall_score"])
        self.assertEqual(self.writes["n"], 0)

    def test_http_sleep_range_does_not_call_garmin_or_write(self):
        from app.main import app
        from app.dependencies import get_db, get_garmin_client

        self.db.add(Sleep(sleep_date=date(2026, 12, 21), total_sleep_time=4200, overall_score=None, awake_time=0))
        self.db.commit()
        self.writes["n"] = 0

        def _db():
            yield self.db

        garmin = MagicMock()
        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_garmin_client] = lambda: garmin
        try:
            client = TestClient(app)
            res = client.get(
                "/api/health/sleep/range",
                params={"start_date": "2026-12-20", "end_date": "2026-12-22"},
            )
        finally:
            app.dependency_overrides.clear()
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(len(body), 1)
        self.assertEqual(body[0]["awake_time"], 0)
        self.assertIsNone(body[0]["overall_score"])
        garmin.get_sleep_data.assert_not_called()
        stored = self.db.query(Sleep).count()
        self.assertEqual(stored, 1)
        self.assertEqual(self.writes["n"], 0)


class JobRunnerTests(unittest.TestCase):
    def tearDown(self):
        CoachingJobRunner().reset_for_tests()

    def test_concurrent_specs_share_one_job(self):
        runner = CoachingJobRunner(max_job_seconds=5)
        jobs = [
            runner.submit("same-spec", spec={"kind": "ok_test", "value": 1}, auto_retry=False)
            for _ in range(5)
        ]
        self.assertEqual(len({job.job_id for job in jobs}), 1)
        finished = runner.wait(jobs[0], timeout=8)
        self.assertEqual(finished.status, "COMPLETE")
        runner.reset_for_tests()

    def test_failed_get_does_not_resubmit(self):
        runner = CoachingJobRunner(max_job_seconds=5)
        first = runner.submit("fail-key", spec={"kind": "fail_test"}, auto_retry=False)
        finished = runner.wait(first, timeout=8)
        self.assertEqual(finished.status, "FAILED")
        second = runner.submit("fail-key", spec={"kind": "fail_test"}, auto_retry=False)
        self.assertEqual(second.job_id, first.job_id)
        self.assertEqual(second.status, "FAILED")
        retried = runner.retry("fail-key")
        self.assertNotEqual(retried.job_id, first.job_id)
        runner.wait(retried, timeout=8)
        runner.reset_for_tests()

    def test_timeout_stops_work_and_later_job_runs(self):
        runner = CoachingJobRunner(max_job_seconds=2.0)
        hung = runner.submit("hang", spec={"kind": "hang_test", "seconds": 20}, auto_retry=False)
        finished = runner.wait(hung, timeout=10)
        self.assertEqual(finished.status, "TIMEOUT")
        self.assertIsNone(finished.result)
        later = runner.submit("after-hang", spec={"kind": "ok_test", "value": 2}, auto_retry=False)
        done = runner.wait(later, timeout=8)
        self.assertEqual(done.status, "COMPLETE")
        self.assertEqual(done.result["value"], 2)
        runner.reset_for_tests()

    def test_queue_is_bounded(self):
        runner = CoachingJobRunner(max_job_seconds=5, max_running=1, max_pending=1)
        runner.submit("q1", spec={"kind": "hang_test", "seconds": 3}, auto_retry=False)
        runner.submit("q2", spec={"kind": "hang_test", "seconds": 3}, auto_retry=False)
        third = runner.submit("q3", spec={"kind": "ok_test"}, auto_retry=False)
        self.assertEqual(third.status, "FAILED")
        self.assertEqual(third.error_type, "QueueFull")
        runner.reset_for_tests()

    def test_newer_family_cancels_pending(self):
        runner = CoachingJobRunner(max_job_seconds=5, max_queue=4)
        first = runner.submit("fam|v1", spec={"kind": "hang_test", "seconds": 4}, family="fam", auto_retry=False)
        time.sleep(0.05)
        second = runner.submit("fam|v2", spec={"kind": "ok_test", "value": 9}, family="fam", auto_retry=False)
        latest_first = runner.get("fam|v1")
        self.assertIn(latest_first.status, {"CANCELLED", "RUNNING", "COMPLETE", "TIMEOUT"})
        if latest_first.status == "PENDING":
            self.fail("foreldet ventende jobb ble ikke erstattet")
        runner.wait(second, timeout=8)
        runner.reset_for_tests()

    def test_auto_retry_is_bounded_and_get_does_not_restart(self):
        runner = CoachingJobRunner(max_job_seconds=5)
        first = runner.submit("retry-bound", spec={"kind": "fail_test"}, auto_retry=True)
        deadline = time.time() + 25
        current = first
        while time.time() < deadline:
            current = runner.get("retry-bound") or current
            if current.status == "FAILED" and current.attempts >= 2:
                break
            time.sleep(0.1)
        self.assertEqual(current.status, "FAILED")
        self.assertEqual(current.attempts, 2)
        again = runner.submit("retry-bound", spec={"kind": "fail_test"}, auto_retry=True)
        self.assertEqual(again.job_id, current.job_id)
        self.assertEqual(again.status, "FAILED")
        runner.reset_for_tests()

    def test_timeout_does_not_publish_result(self):
        runner = CoachingJobRunner(max_job_seconds=1.0)
        hung = runner.submit(
            "publish-guard",
            spec={"kind": "publish_guard_test", "seconds": 8, "token": "late"},
            auto_retry=False,
        )
        finished = runner.wait(hung, timeout=8)
        self.assertEqual(finished.status, "TIMEOUT")
        self.assertIsNone(finished.result)
        runner.reset_for_tests()


class DataVersionTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_old_sleep_correction_changes_health_version(self):
        row = Sleep(sleep_date=date(2024, 1, 1), sleep_score=70, updated_at=datetime(2024, 1, 2))
        self.db.add(row)
        self.db.add(Sleep(sleep_date=date(2026, 12, 1), sleep_score=80, updated_at=datetime(2026, 12, 2)))
        self.db.commit()
        before = collect_versions(self.db)
        row.sleep_score = 71
        row.updated_at = datetime(2026, 12, 28, 8, 0, 0)
        self.db.commit()
        after = collect_versions(self.db)
        self.assertNotEqual(before["health_version"], after["health_version"])
        self.assertNotEqual(before["data_version"], after["data_version"])

    def test_old_activity_correction_changes_activity_version(self):
        row = Activity(activity_id="old", start_time=datetime(2024, 3, 1, 7, 0, 0), duration=1800, distance=5000)
        self.db.add(row)
        self.db.add(Activity(activity_id="new", start_time=datetime(2026, 12, 1, 7, 0, 0), duration=2400, distance=8000))
        self.db.commit()
        before = collect_versions(self.db)
        row.duration = 1900
        self.db.commit()
        after = collect_versions(self.db)
        self.assertNotEqual(before["activity_version"], after["activity_version"])
        self.assertNotEqual(before["data_version"], after["data_version"])

    def test_activity_version_uses_covering_index_and_detects_heart_rate_change(self):
        self.db.add(
            Activity(
                activity_id="fat",
                start_time=datetime(2026, 12, 20, 7, 0, 0),
                duration=1800,
                distance=5000,
                average_heart_rate=140,
                training_effect_label="AEROBIC_BASE",
                activity_type_id=1,
                training_stress_score=40,
                detailed_metrics={"blob": "x" * 20000},
            )
        )
        self.db.commit()
        plan = self.db.execute(
            text(
                "EXPLAIN QUERY PLAN SELECT COUNT(activity_id), MAX(start_time), SUM(duration), "
                "SUM(distance), SUM(average_heart_rate), MAX(training_effect_label), "
                "SUM(activity_type_id), SUM(training_stress_score) FROM activities"
            )
        ).fetchall()
        plan_text = " ".join(str(part) for row in plan for part in row)
        self.assertIn("idx_activities_data_version", plan_text)
        before = collect_versions(self.db)
        row = self.db.query(Activity).filter(Activity.activity_id == "fat").one()
        row.average_heart_rate = 151
        self.db.commit()
        after = collect_versions(self.db)
        self.assertNotEqual(before["activity_version"], after["activity_version"])
        self.assertNotEqual(before["data_version"], after["data_version"])

    def test_sync_job_progress_does_not_change_data_version(self):
        self.db.add(Activity(activity_id="1", start_time=datetime(2026, 12, 1, 8, 0, 0)))
        job = SyncJob(job_id="sync-1", job_type="full", status="running", progress={"pct": 10})
        self.db.add(job)
        self.db.commit()
        before = collect_versions(self.db)
        job.progress = {"pct": 55}
        job.updated_at = datetime.now(timezone.utc)
        self.db.commit()
        after = collect_versions(self.db)
        self.assertEqual(before["data_version"], after["data_version"])

    def test_stale_job_does_not_overwrite_newer_snapshot(self):
        service = DashboardSnapshotService(self.db, MagicMock())
        newer = DashboardSnapshot(
            snapshot_id="new",
            profile_id="local",
            as_of_date=date.today(),
            calculated_at=datetime.now(timezone.utc),
            data_version="v2",
            calculation_mode="preview",
            payload={"as_of": date.today().isoformat(), "marker": "new"},
            status="READY",
            generation=2,
        )
        self.db.add(newer)
        self.db.commit()
        with patch.object(service, "compute_today_payload", return_value={"marker": "old"}), \
             patch("app.services.dashboard_snapshot_service.collect_versions", return_value={**VERSIONS, "data_version": "v2"}):
            with self.assertRaises(StaleResultError):
                service.compute_and_store(date.today(), persist=False, versions={**VERSIONS, "data_version": "v1"})
        stored = service.matching(date.today(), "preview", "v1")
        self.assertIsNone(stored)
        kept = service.matching(date.today(), "preview", "v2")
        self.assertEqual(kept.payload["marker"], "new")


class DurableAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_stored_result_survives_new_service_instance(self):
        payload = {"domains": [{"domain": "fitness", "direction": "improving"}], "period": "90d"}
        self.db.add(
            AnalysisResultSnapshot(
                snapshot_id="snap1",
                kind="development",
                cache_key="development|period:90d:2026-12-28|mh=1",
                period="90d",
                data_version="v1",
                payload=payload,
                status="READY",
                generation=1,
                calculated_at=datetime.now(timezone.utc),
            )
        )
        self.db.commit()
        self.db.close()
        db2 = self.Session()
        service = AnalysisResultService(db2, MagicMock())
        with patch("app.services.analysis_result_service.collect_versions", return_value=VERSIONS), \
             patch("app.services.analysis_result_service.RUNNER") as runner:
            result = service.read_or_schedule(
                kind="development",
                cache_key="development|period:90d:2026-12-28|mh=1",
                spec={"period": "90d"},
            )
        runner.submit.assert_not_called()
        self.assertEqual(result["analysis_status"], "READY")
        self.assertEqual(result["domains"][0]["direction"], "improving")
        db2.close()

    def test_different_periods_are_not_mixed(self):
        self.db.add(
            AnalysisResultSnapshot(
                snapshot_id="a",
                kind="development",
                cache_key="development|period:90d:2026-12-28|mh=0",
                payload={"period": "90d", "domains": [1]},
                status="READY",
                data_version="v1",
                generation=1,
                calculated_at=datetime.now(timezone.utc),
            )
        )
        self.db.add(
            AnalysisResultSnapshot(
                snapshot_id="b",
                kind="development",
                cache_key="development|2026-01-01:2026-02-14|mh=0",
                payload={"period": "custom", "domains": [2]},
                status="READY",
                data_version="v1",
                generation=1,
                calculated_at=datetime.now(timezone.utc),
            )
        )
        self.db.commit()
        service = AnalysisResultService(self.db, MagicMock())
        first = service.matching("development", "development|period:90d:2026-12-28|mh=0", "v1")
        second = service.matching("development", "development|2026-01-01:2026-02-14|mh=0", "v1")
        self.assertEqual(first.payload["period"], "90d")
        self.assertEqual(second.payload["period"], "custom")

    def test_status_only_does_not_start_job(self):
        service = AnalysisResultService(self.db, MagicMock())
        with patch("app.services.analysis_result_service.collect_versions", return_value=VERSIONS), \
             patch("app.services.analysis_result_service.RUNNER") as runner:
            runner.get.return_value = None
            status = service.status_only(kind="development", cache_key="development|period:90d:2026-12-28|mh=1")
        runner.submit.assert_not_called()
        self.assertEqual(status["analysis_status"], "MISSING")


class PlanReadTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_stored_plan_read_does_not_compute_mesocycle(self):
        service = PlanDashboardService(self.db, MagicMock())
        weekly = {
            "plan_id": 3,
            "version": 1,
            "week_start": date.today().isoformat(),
            "week_objective": "Rolig",
            "sessions": [{"day_offset": 0, "type": "easy_run", "duration_min": 40}],
        }
        with patch.object(service, "stored_weekly", return_value=weekly), \
             patch("app.services.plan_dashboard_service.TrainingPlanStore") as store_cls, \
             patch("app.services.plan_dashboard_service.MesocyclePlanner") as meso, \
             patch("app.services.plan_dashboard_service.PlanVsActualService") as pva, \
             patch("app.services.plan_dashboard_service.collect_versions", return_value=VERSIONS), \
             patch("app.services.plan_dashboard_service.RUNNER") as runner:
            store_cls.return_value.list_versions.return_value = []
            pva.return_value.compare.return_value = {"days": [], "summary": {}}
            runner.get.return_value = None
            runner.submit.return_value = MagicMock(job_id="p1", status="PENDING")
            payload = service.read_fast(date.today())
        meso.assert_not_called()
        self.assertEqual(payload["weekly_plan"]["sessions"][0]["type"], "easy_run")
        self.assertEqual(payload["source"], "stored")
        runner.submit.assert_called()

    def test_empty_plan_read_returns_pending_without_previous_snapshot(self):
        service = PlanDashboardService(self.db, MagicMock())
        with patch.object(service, "stored_weekly", return_value=None), \
             patch("app.services.plan_dashboard_service.TrainingPlanStore") as store_cls, \
             patch("app.services.plan_dashboard_service.collect_versions", return_value=VERSIONS), \
             patch("app.services.plan_dashboard_service.RUNNER") as runner:
            store_cls.return_value.list_versions.return_value = []
            runner.get.return_value = None
            runner.submit.return_value = MagicMock(job_id="p-empty", status="PENDING")
            payload = service.read_fast(date.today())
        self.assertEqual(payload["source"], "missing")
        self.assertEqual(payload["plan_status"], "QUEUED")
        self.assertEqual(payload["weekly_plan"]["sessions"], [])
        self.assertEqual(payload["vs_actual"]["days"], [])
        runner.submit.assert_called()


class CoachingBatchEqualityTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_hard_day_helper_uses_supplied_activities(self):
        service = NextBestWorkoutService(MagicMock(), MagicMock())
        service._classifier = MagicMock()
        service._classifier.classify_activity.return_value = {"session_type": "threshold"}
        activity = MagicMock()
        activity.activity_type = None
        with patch("app.services.next_best_workout_service.is_running_activity", return_value=True):
            hard = service._day_has_hard_session(date(2026, 12, 1), include_treadmill=False, activities=[activity])
        self.assertTrue(hard)
        service.db.query.assert_not_called()

    def test_batched_hard_days_match_per_day_classification(self):
        from app.database.models.activity import ActivityType

        running = ActivityType(id=1, type_key="running")
        self.db.add(running)
        self.db.add(Activity(activity_id="a1", activity_type_id=1, start_time=datetime(2026, 12, 20, 7, 0, 0), duration=3600))
        self.db.add(Activity(activity_id="a2", activity_type_id=1, start_time=datetime(2026, 12, 22, 7, 0, 0), duration=2400))
        self.db.add(Activity(activity_id="a3", activity_type_id=1, start_time=datetime(2026, 12, 27, 7, 0, 0), duration=3000))
        self.db.commit()

        service = NextBestWorkoutService(self.db, MagicMock())
        service._classifier = MagicMock()

        def classify(activity, end_date=None, include_treadmill=False):
            mapping = {"a1": "easy_aerobic", "a2": "threshold", "a3": "vo2_intervals"}
            return {"session_type": mapping.get(activity.activity_id, "easy")}

        service._classifier.classify_activity.side_effect = classify
        day = date(2026, 12, 28)
        batched = service._hard_day_counts(day, include_treadmill=False)
        hard_7 = 0
        hard_14 = 0
        for offset in range(14):
            check_day = day - timedelta(days=offset)
            rows = [
                activity
                for activity in service._activities_between(check_day, check_day)
                if service._activity_day(activity) == check_day
            ]
            if service._day_has_hard_session(check_day, include_treadmill=False, activities=rows):
                hard_14 += 1
                if offset < 7:
                    hard_7 += 1
        self.assertEqual(batched, (hard_7, hard_14))
        self.assertEqual(batched, (2, 2))
        last_hard = service._last_hard_session(day, include_treadmill=False)
        self.assertEqual(last_hard["activity_id"], "a3")
        easy = service._easy_volume_minutes(day, 14, include_treadmill=False)
        self.assertEqual(easy, 60.0)


class DurationCurveReuseTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_today_reuses_fresh_snapshot_and_history_does_not(self):
        from app.database.models.activity import AnalyticsSnapshot
        from app.services.ppap_metrics_service import PpapMetricsService

        curve = {
            "curves": {
                "speed": [{"duration_seconds": 60, "speed_mps": 4.0}],
                "power": [{"duration_seconds": 60, "power_watts": 300.0}],
            }
        }
        self.db.add(Activity(activity_id="1", start_time=datetime(2026, 12, 20, 7, 0, 0)))
        self.db.add(
            AnalyticsSnapshot(
                metric_key="duration_curve",
                payload={"all_time": curve},
                calculated_at=datetime(2026, 12, 28, 8, 0, 0),
            )
        )
        self.db.commit()
        storage = MagicMock()
        ppap = PpapMetricsService(self.db, storage)
        rebuilt = {"curves": {"speed": [{"duration_seconds": 60, "speed_mps": 3.5}], "power": []}}
        with patch.object(ppap, "_perf_service") as perf_factory:
            perf = MagicMock()
            perf.get_snapshot_payload.return_value = {
                "all_time": curve,
                "calculated_at": "2026-12-28T08:00:00",
            }
            perf._max_plausible_avg_power.return_value = 1200
            perf.build_duration_curve.return_value = rebuilt
            perf_factory.return_value = perf
            today_curve = ppap._asof_duration_curve(date.today())
            historic = ppap._asof_duration_curve(date(2026, 12, 1))
        self.assertEqual(today_curve["curves"]["power"][0]["power_watts"], 300.0)
        self.assertEqual(historic["curves"]["speed"][0]["speed_mps"], 3.5)
        perf.build_duration_curve.assert_called_once()
