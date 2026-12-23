"""Regresjonstester for 6A: helsetidsserier, Training Effect og EPOC."""

from __future__ import annotations

import math
import unittest
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.orm import sessionmaker

from app.database.models import Activity, ActivityType, Base, GarminDailyWellness, GarminHealthTimeseries
from app.services.garmin_client import GarminClient
from app.services.garmin_coverage_report import build_garmin_coverage_report
from app.services.garmin_health_normalizers import (
    extract_daily_steps,
    extract_intensity_minutes,
    normalize_heart_rate_day,
    normalize_hrv_night,
    normalize_respiration_day,
    normalize_sleep_timeline,
    normalize_spo2_day,
    normalize_steps_intervals,
)
from app.services.garmin_health_store import upsert_daily_wellness, upsert_timeseries
from app.services.training_effect_backfill import apply_recovered_activity_metrics, build_training_effect_coverage
from app.services.training_effect_values import (
    extract_aerobic_training_effect,
    extract_explicit_epoc,
    parse_fit_training_effect,
    parse_training_effect,
)
from tests.sqlite_test_utils import dispose_engine, make_memory_engine


class TrainingEffectValueTests(unittest.TestCase):
    def test_zero_is_valid(self):
        self.assertEqual(parse_training_effect(0), 0.0)
        self.assertEqual(parse_training_effect(0.0), 0.0)
        self.assertEqual(parse_training_effect(0.5), 0.5)
        self.assertEqual(parse_training_effect(5.0), 5.0)

    def test_missing_and_invalid(self):
        self.assertIsNone(parse_training_effect(None))
        self.assertIsNone(parse_training_effect(5.1))
        self.assertIsNone(parse_training_effect(float("nan")))
        self.assertIsNone(parse_training_effect(float("inf")))

    def test_generic_training_effect_is_not_used_as_aerobic(self):
        self.assertIsNone(extract_aerobic_training_effect({"trainingEffect": 3.2}))
        self.assertEqual(extract_aerobic_training_effect({"aerobicTrainingEffect": 0.0}), 0.0)
        self.assertEqual(
            extract_aerobic_training_effect(
                {"trainingEffect": 3.2, "anaerobicTrainingEffect": 0.0},
                allow_summary_training_effect=True,
            ),
            3.2,
        )

    def test_fit_scale_once(self):
        self.assertEqual(parse_fit_training_effect(3.2), 3.2)
        self.assertEqual(parse_fit_training_effect(32), 3.2)
        self.assertEqual(parse_fit_training_effect(0), 0.0)

    def test_epoc_requires_explicit_field(self):
        self.assertIsNone(extract_explicit_epoc({"activityTrainingLoad": 80, "aerobicTrainingEffect": 3.1}))
        self.assertEqual(extract_explicit_epoc({"epoc": 42.0}), 42.0)


class HealthNormalizerTests(unittest.TestCase):
    def test_heart_rate_keeps_zero_and_skips_nan(self):
        payload = {
            "heartRateValues": [
                [1_700_000_000_000, 60],
                [1_700_000_060_000, 0],
                [1_700_000_120_000, float("nan")],
                [1_700_000_180_000, 62],
            ],
            "restingHeartRate": None,
        }
        series = normalize_heart_rate_day("2023-11-14", payload)
        self.assertIsNotNone(series)
        self.assertEqual(series["valid_sample_count"], 2)
        self.assertGreaterEqual(series["invalid_sample_count"], 1)

    def test_hrv_readings_are_not_midnight_aggregates(self):
        series = normalize_hrv_night(
            "2024-01-02",
            {
                "hrvReadings": [
                    {"readingTimeGMT": "2024-01-02T01:10:00.0", "hrvValue": 48},
                    {"readingTimeGMT": "2024-01-02T01:15:00.0", "hrvValue": 51},
                ]
            },
        )
        self.assertEqual(series["valid_sample_count"], 2)
        self.assertTrue(series["quality_flags"]["not_rr_intervals"])
        self.assertNotEqual(series["samples"][0][0] % 86_400_000, 0)

    def test_negative_stress_like_status_is_preserved_in_hr_series(self):
        series = normalize_heart_rate_day(
            "2024-03-31",
            {"heartRateValues": [[1_711_843_200_000, -1], [1_711_843_260_000, 55]]},
        )
        self.assertEqual(series["quality_flags"]["negative_status_count"], 1)
        self.assertEqual(series["samples"][0][1], -1)

    def test_steps_keep_zero_and_interval_kind(self):
        series = normalize_steps_intervals(
            "2022-12-31",
            [
                {"startGMT": "2022-12-31T00:00:00.0", "endGMT": "2022-12-31T00:15:00.0", "steps": 0},
                {"startGMT": "2022-12-31T00:15:00.0", "endGMT": "2022-12-31T00:30:00.0", "steps": 12},
            ],
        )
        self.assertEqual(series["samples"][0]["steps"], 0)
        self.assertEqual(series["quality_flags"]["value_kind"], "interval")
        daily = extract_daily_steps({"totalSteps": 0, "dailyStepGoal": 8000})
        self.assertEqual(daily["steps"], 0)

    def test_sleep_timeline_across_midnight(self):
        series = normalize_sleep_timeline(
            "2024-10-27",
            {
                "sleepLevels": [
                    {"startGMT": "2024-10-26T22:10:00.0", "endGMT": "2024-10-26T23:00:00.0", "activityLevel": 1},
                    {"startGMT": "2024-10-26T23:00:00.0", "endGMT": "2024-10-27T01:00:00.0", "activityLevel": 0},
                    {"startGMT": "2024-10-27T01:00:00.0", "endGMT": "2024-10-27T02:00:00.0", "activityLevel": 2},
                ]
            },
        )
        self.assertEqual([row["stage"] for row in series["samples"]], ["LIGHT", "DEEP", "REM"])
        self.assertTrue(series["quality_flags"]["crosses_midnight"])

    def test_respiration_and_spo2(self):
        respiration = normalize_respiration_day(
            "2024-02-01",
            {"respirationValuesArray": [[1_706_745_600_000, 14.0], [1_706_745_660_000, None]]},
        )
        spo2 = normalize_spo2_day(
            "2024-02-01",
            {"spO2HourlyAverages": [[1_706_745_600_000, 97], [1_706_745_660_000, 120]]},
        )
        sleep_spo2 = normalize_spo2_day(
            "2024-02-01",
            {"wellnessEpochSPO2DataDTOList": [{"epochTimestamp": 1_706_745_600_000, "spo2Reading": 96, "readingConfidence": 80}]},
            context="sleep",
        )
        self.assertEqual(sleep_spo2["valid_sample_count"], 1)
        self.assertEqual(respiration["valid_sample_count"], 1)
        self.assertEqual(spo2["valid_sample_count"], 1)
        self.assertEqual(spo2["invalid_sample_count"], 1)

    def test_intensity_minutes_are_not_double_counted_fields(self):
        values = extract_intensity_minutes(
            {
                "moderateIntensityMinutes": 20,
                "vigorousIntensityMinutes": 10,
                "intensityMinutes": 40,
                "intensityMinutesGoal": 150,
            }
        )
        self.assertEqual(values["moderate_minutes"], 20)
        self.assertEqual(values["vigorous_minutes"], 10)
        self.assertEqual(values["weighted_minutes"], 40)
        self.assertEqual(values["weekly_goal"], 150)

    def test_dst_timestamps_remain_distinct(self):
        series = normalize_heart_rate_day(
            "2024-03-31",
            {
                "heartRateValues": [
                    ["2024-03-31T00:30:00+01:00", 58],
                    ["2024-03-31T03:30:00+02:00", 61],
                ]
            },
        )
        self.assertEqual(series["valid_sample_count"], 2)
        self.assertLess(series["samples"][0][0], series["samples"][1][0])


class StorageAndCoverageTests(unittest.TestCase):
    def setUp(self):
        self.engine = make_memory_engine()
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()

    def tearDown(self):
        self.db.close()
        dispose_engine(self.engine)

    def test_does_not_overwrite_complete_series_with_partial(self):
        complete = normalize_heart_rate_day(
            "2024-01-01",
            {"heartRateValues": [[1_704_067_200_000, 60], [1_704_067_260_000, 61], [1_704_067_320_000, 62]]},
        )
        partial = normalize_heart_rate_day(
            "2024-01-01",
            {"heartRateValues": [[1_704_067_200_000, 60]]},
        )
        self.assertTrue(upsert_timeseries(self.db, complete))
        self.db.commit()
        self.assertFalse(upsert_timeseries(self.db, partial))
        row = self.db.query(GarminHealthTimeseries).one()
        self.assertEqual(row.valid_sample_count, 3)

    def test_zero_steps_are_stored(self):
        self.assertTrue(upsert_daily_wellness(self.db, date(2022, 1, 1), steps=0, step_goal=7000))
        self.db.commit()
        row = self.db.query(GarminDailyWellness).one()
        self.assertEqual(row.steps, 0)

    def test_steps_and_intensity_share_one_daily_row_without_autoflush(self):
        self.db.close()
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()
        day = date(2026, 11, 23)
        self.assertTrue(upsert_daily_wellness(self.db, day, steps=1200, step_goal=8000, steps_source="GARMIN_USER_SUMMARY"))
        self.assertTrue(
            upsert_daily_wellness(
                self.db,
                day,
                intensity_moderate_minutes=20,
                intensity_vigorous_minutes=10,
                intensity_source="GARMIN_USER_SUMMARY",
            )
        )
        self.db.commit()
        rows = self.db.query(GarminDailyWellness).all()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].steps, 1200)
        self.assertEqual(rows[0].intensity_moderate_minutes, 20)
        self.assertEqual(rows[0].intensity_vigorous_minutes, 10)

    def test_training_effect_coverage_counts_zero(self):
        activity_type = ActivityType(type_key="running")
        self.db.add(activity_type)
        self.db.flush()
        self.db.add_all([
            Activity(
                activity_id="1",
                start_time=datetime(2024, 6, 1),
                activity_type_id=activity_type.id,
                total_training_effect=0.0,
                total_anaerobic_training_effect=0.0,
                garmin_training_load=40,
            ),
            Activity(
                activity_id="2",
                start_time=datetime(2014, 6, 1),
                activity_type_id=activity_type.id,
            ),
        ])
        self.db.commit()
        coverage = build_training_effect_coverage(self.db)
        self.assertEqual(coverage["aerobic_te_present_count"], 1)
        self.assertEqual(coverage["aerobic_te_zero_count"], 1)
        self.assertEqual(coverage["anaerobic_te_zero_count"], 1)
        self.assertEqual(coverage["missing_aerobic_te_count"], 1)
        self.assertEqual(coverage["explicit_epoc_count"], 0)
        self.assertEqual(coverage["missing_epoc_with_garmin_training_load_count"], 1)

    def test_does_not_copy_training_load_to_epoc(self):
        activity = Activity(activity_id="9", start_time=datetime(2024, 1, 1), garmin_training_load=88, legacy_epoc=88)
        changed = apply_recovered_activity_metrics(
            activity,
            aerobic=2.1,
            anaerobic=0.0,
            epoc=None,
            training_load=None,
        )
        self.assertTrue(changed["aerobic"])
        self.assertTrue(changed["anaerobic"])
        self.assertIsNone(activity.epoc)
        self.assertEqual(activity.garmin_training_load, 88)
        self.assertEqual(activity.legacy_epoc, 88)

    def test_local_coverage_report_has_separate_activity_rows(self):
        report = build_garmin_coverage_report(self.db)
        keys = [row["key"] for row in report["activity"]]
        self.assertEqual(
            keys,
            ["aerobic_te", "anaerobic_te", "garmin_training_load", "explicit_epoc", "legacy_epoc"],
        )
        self.assertEqual(report["garmin_calls"], 0)
        self.assertTrue(report["generated_locally"])


class GarminClientTrainingEffectTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = GarminClient("user@example.com", "secret", ".")
        self.client.auth = SimpleNamespace(is_authenticated=True, display_name="user")

    async def test_summary_keeps_zero_and_does_not_use_generic_te(self):
        data = {
            "summaryDTO": {
                "trainingEffect": 3.4,
                "anaerobicTrainingEffect": 0.0,
                "activityTrainingLoad": 55,
            }
        }
        metrics = self.client._extract_activity_summary_metrics(data)
        self.assertEqual(metrics["aerobic_training_effect"], 3.4)
        self.assertEqual(metrics["anaerobic_training_effect"], 0.0)
        self.assertIsNone(metrics["epoc"])
        self.assertEqual(metrics["training_load"], 55)
        self.assertEqual(metrics["generic_training_effect"], 3.4)


class PerformanceSyncReportingTests(unittest.IsolatedAsyncioTestCase):
    async def test_body_battery_alone_is_not_counted_as_te_update(self):
        from app.services.sync_modules.performance_sync_service import PerformanceSyncService

        activity = SimpleNamespace(
            activity_id="11",
            start_time=datetime(2024, 1, 1, tzinfo=timezone.utc),
            total_training_effect=None,
            total_anaerobic_training_effect=None,
            epoc=None,
            garmin_training_load=None,
        )
        db = MagicMock()
        query = MagicMock()
        db.query.return_value = query
        query.order_by.return_value.all.return_value = [activity]
        query.filter.return_value.order_by.return_value.all.return_value = [activity]
        garmin = MagicMock()
        garmin.initialize = AsyncMock(return_value=True)
        garmin.get_activity_summary_metrics = AsyncMock(return_value={"average_heart_rate": 140})
        sync = SimpleNamespace(db=db, garmin_client=garmin, storage=None, analysis_service=MagicMock())
        service = PerformanceSyncService(sync)
        service._apply_activity_summary_metrics = MagicMock(return_value=True)

        async def fake_bb(_activity):
            return True

        with patch(
            "app.services.sync_modules.performance_sync_service.BodyBatteryService"
        ) as bb_cls:
            bb_cls.return_value.enrich_activity_body_battery_from_wellness = fake_bb
            result = await service.sync_training_effect_for_missing(force=True)
        self.assertEqual(result["aerobic_te_updated"], 0)
        self.assertEqual(result["anaerobic_te_updated"], 0)
        self.assertEqual(result["updated_count"], 0)
        self.assertEqual(result["body_battery_updated"], 1)


class DuplicateAndInvalidTimestampTests(unittest.TestCase):
    def test_duplicate_timestamps_keep_last_valid(self):
        series = normalize_heart_rate_day(
            "2024-01-01",
            {"heartRateValues": [[1_704_067_200_000, 60], [1_704_067_200_000, 70]]},
        )
        self.assertEqual(series["valid_sample_count"], 1)
        self.assertEqual(series["samples"][0][1], 70)
        self.assertEqual(series["quality_flags"]["duplicate_conflict_count"], 1)

    def test_invalid_timestamp_is_counted(self):
        series = normalize_spo2_day(
            "2024-01-01",
            {"spO2ValuesArray": [["not-a-time", 97], [1_704_067_200_000, 96]]},
        )
        self.assertEqual(series["valid_sample_count"], 1)
        self.assertGreaterEqual(series["invalid_sample_count"], 1)

    def test_infinity_is_rejected(self):
        self.assertIsNone(parse_training_effect(math.inf))


class BackfillWindowAndEstimateTests(unittest.TestCase):
    def setUp(self):
        self.engine = make_memory_engine()
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()

    def tearDown(self):
        self.db.close()
        dispose_engine(self.engine)

    def test_estimate_uses_thirty_day_default_and_counts_missing_te(self):
        from app.services.garmin_health_sync import GarminHealthSyncService, resolve_backfill_window

        activity_type = ActivityType(type_key="running")
        self.db.add(activity_type)
        self.db.flush()
        today = date.today()
        self.db.add(
            Activity(
                activity_id="missing-te",
                start_time=datetime.combine(today, datetime.min.time()),
                activity_type_id=activity_type.id,
            )
        )
        self.db.commit()
        start, end = resolve_backfill_window(None, None, False)
        self.assertEqual((end - start).days, 30)
        dummy = SimpleNamespace(db=self.db, garmin_client=None)
        service = GarminHealthSyncService(dummy)
        estimated = service.estimate_garmin_calls(
            ["steps_interval", "aerobic_te"],
            start,
            end,
            True,
        )
        self.assertGreaterEqual(estimated, 1)
        self.assertEqual(
            service.estimate_garmin_calls(["explicit_epoc"], start, end, True),
            0,
        )

    def test_valid_training_effect_is_not_overwritten(self):
        from app.services.sync_modules.performance_sync_service import PerformanceSyncService

        activity = Activity(
            activity_id="keep",
            start_time=datetime(2024, 1, 1),
            total_training_effect=3.2,
            total_anaerobic_training_effect=0.0,
        )
        sync = SimpleNamespace(db=self.db, storage=None, analysis_service=MagicMock())
        service = PerformanceSyncService(sync)
        service._fill_grade_adjusted_speed_from_fit = MagicMock(return_value=False)
        service._apply_activity_summary_metrics(
            activity,
            {"aerobic_training_effect": 4.1, "anaerobic_training_effect": 1.0},
        )
        self.assertEqual(activity.total_training_effect, 3.2)
        self.assertEqual(activity.total_anaerobic_training_effect, 0.0)


class HistoryBackfillControlTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = make_memory_engine()
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()

    def tearDown(self):
        self.db.close()
        dispose_engine(self.engine)

    async def test_epoc_only_backfill_does_not_mass_download(self):
        from app.services.garmin_health_sync import GarminHealthSyncService

        garmin = MagicMock()
        garmin.get_activity_summary_metrics = AsyncMock()
        sync = SimpleNamespace(db=self.db, garmin_client=garmin)
        service = GarminHealthSyncService(sync)
        result = await service.backfill(
            metric_types=["explicit_epoc"],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 1),
            missing_only=True,
        )
        garmin.get_activity_summary_metrics.assert_not_called()
        self.assertTrue(result["training_effect_garmin"]["skipped"])
        self.assertEqual(result["garmin_calls"], 0)

    async def test_rate_limit_stops_health_backfill(self):
        from app.services.garmin_auth import GarminRateLimitError
        from app.services.garmin_health_sync import GarminHealthSyncService

        garmin = MagicMock()
        garmin.get_daily_heart_rate_raw = AsyncMock(side_effect=GarminRateLimitError("429"))
        sync = SimpleNamespace(db=self.db, garmin_client=garmin)
        service = GarminHealthSyncService(sync)
        result = await service.backfill(
            metric_types=["heart_rate_day"],
            start_date=date(2022, 1, 1),
            end_date=date(2022, 1, 2),
            missing_only=True,
        )
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["stopped_reason"], "RATE_LIMITED")

    async def test_steps_and_intensity_backfill_do_not_duplicate_daily_rows(self):
        from app.services.garmin_health_sync import GarminHealthSyncService

        self.db.close()
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()
        garmin = MagicMock()
        garmin.initialize = AsyncMock(return_value=True)
        garmin.get_user_summary_raw = AsyncMock(
            return_value={
                "totalSteps": 4321,
                "dailyStepGoal": 8000,
                "moderateIntensityMinutes": 12,
                "vigorousIntensityMinutes": 4,
                "intensityMinutes": 20,
            }
        )
        garmin.get_steps_chart_raw = AsyncMock(
            return_value=[{"startGMT": "2026-11-23T00:00:00.0", "endGMT": "2026-11-23T00:15:00.0", "steps": 10}]
        )
        garmin.get_intensity_minutes_raw = AsyncMock(return_value={})
        sync = SimpleNamespace(db=self.db, garmin_client=garmin)
        service = GarminHealthSyncService(sync)
        result = await service.backfill(
            metric_types=["steps", "intensity_minutes"],
            start_date=date(2026, 11, 23),
            end_date=date(2026, 11, 24),
            missing_only=True,
        )
        self.assertEqual(result["status"], "completed")
        rows = self.db.query(GarminDailyWellness).order_by(GarminDailyWellness.calendar_date).all()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].steps, 4321)
        self.assertEqual(rows[0].intensity_moderate_minutes, 12)

    async def test_auth_error_stops_health_backfill(self):
        from app.services.garmin_auth import GarminReauthRequiredError
        from app.services.garmin_health_sync import GarminHealthSyncService

        garmin = MagicMock()
        garmin.get_hrv_raw = AsyncMock(side_effect=GarminReauthRequiredError("reauth"))
        sync = SimpleNamespace(db=self.db, garmin_client=garmin)
        service = GarminHealthSyncService(sync)
        result = await service.backfill(
            metric_types=["hrv_night"],
            start_date=date(2022, 6, 1),
            end_date=date(2022, 6, 1),
            missing_only=True,
        )
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["stopped_reason"], "AUTHENTICATION_ERROR")


if __name__ == "__main__":
    unittest.main()
