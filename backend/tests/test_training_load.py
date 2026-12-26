"""Synthetic training load contract: no network, user data or real database."""

import unittest
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import (
    Activity, ActivityLoadEstimate, Base, DailyTrainingLoad, LactateThresholdHistory, MetricProvenance,
)
from app.database.session import get_db
from app.routers.training_stress import router
from app.services.activity_coverage import record_coverage
from app.services.cache_calculation_service import CacheCalculationService
from app.services.training_stress_service import (
    TSS_VERSION, TrainingStressService, activity_load, activity_tss, persist_activity_load,
    form_quality_explanation, limiting_metric, tss_needs_refresh,
)
from scripts.rebuild_training_load import rebuild
from tests.sqlite_test_utils import make_memory_engine

START = date(2025, 3, 24)
DAY = timedelta(days=1)
END = START + 6 * DAY


class TrainingLoadTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine, autoflush=False)
        self.addCleanup(self.db.close)
        self.service = TrainingStressService(self.db)

    def activity(self, key, day, **kwargs):
        row = Activity(activity_id=str(key), start_time=datetime.combine(day, datetime.min.time()), **kwargs)
        self.db.add(row)
        self.db.flush()
        return row

    def test_missing_threshold_uses_history_from_activity_day_only(self):
        day = START + DAY
        row = self.activity("hist", day, duration=3600, average_heart_rate=150)
        self.assertIsNone(activity_tss(row))
        self.db.add(LactateThresholdHistory(
            observed_at=datetime.combine(START, datetime.min.time()),
            source="garmin_connect",
            lactate_threshold_heart_rate=180,
        ))
        self.db.add(LactateThresholdHistory(
            observed_at=datetime.combine(day + DAY, datetime.min.time()),
            source="garmin_connect",
            lactate_threshold_heart_rate=200,
        ))
        self.db.flush()
        self.assertTrue(tss_needs_refresh(row, self.db))
        self.assertTrue(persist_activity_load(self.db, row))
        self.assertEqual(row.lactate_threshold_heart_rate, 180)
        self.assertEqual(activity_tss(row), 69.4)
        series = self.service.daily_load(day, day)
        self.assertEqual(series[0]["coverage_status"], "activity")
        self.assertIsNotNone(series[0]["tss"])
        self.assertIsNotNone(series[0]["ctl"])
        self.assertIsNotNone(series[0]["atl"])

    def test_separate_inputs_missing_value_and_old_cache(self):
        row = self.activity("1", START, epoc=157, garmin_training_load=123,
                            training_stress_score=157, duration=3600)
        with patch("app.cache.cache_manager.get_cache_manager") as cache:
            cache.return_value.get_tss.return_value = 157.0
            self.assertIsNone(activity_tss(row))
            row.average_heart_rate = 150
            row.lactate_threshold_heart_rate = 180
            self.assertEqual(activity_tss(row), 69.4)
            row.intensity_factor = 0.8
            self.assertTrue(persist_activity_load(self.db, row))
            cache.assert_not_called()
        self.db.commit()
        load = activity_load(row)
        self.assertEqual((load["epoc"], load["garmin_training_load"], load["tss"]), (157, 123, 64))
        self.assertEqual(row.legacy_training_stress_score, 157)
        self.assertEqual(load["type"], "estimated_tss")
        self.assertEqual(load["quality_status"], "estimated")
        self.assertEqual(load["unit"], "TSS")
        self.assertFalse(persist_activity_load(self.db, row))
        snapshot = self.db.query(ActivityLoadEstimate).one()
        for field in ("source", "calculation_method", "algorithm_version", "input_fingerprint",
                      "quality_status", "confidence", "unit"):
            self.assertEqual(getattr(snapshot, field), load[field])
        self.assertIsNotNone(snapshot.calculated_at)
        self.assertEqual(snapshot.input_fingerprint, self.db.query(MetricProvenance).one().source_hash)
        row.tss_algorithm_version = "tss-epoc-v1"
        self.assertTrue(persist_activity_load(self.db, row))
        self.db.commit()
        self.assertEqual(row.tss_algorithm_version, TSS_VERSION)
        row.original_tss = 0
        self.assertTrue(persist_activity_load(self.db, row))
        self.db.commit()
        self.assertEqual(activity_tss(row), 0)
        self.assertEqual(snapshot.value, 64)
        self.assertEqual(self.db.query(ActivityLoadEstimate).count(), 3)

    def test_cache_rebuild_uses_versioned_score_writer(self):
        self.activity(1, START, epoc=180, training_stress_score=180, original_tss=25)
        self.db.commit()
        cache = CacheCalculationService(self.db, MagicMock())
        first = cache.calculate_and_cache_activity("1")["calculations"]["tss"]
        self.assertEqual(first["value"], 25)
        self.assertEqual(first["status"], "calculated")
        second = cache.calculate_and_cache_activity("1")["calculations"]["tss"]
        self.assertEqual(second["status"], "cached")
        self.assertEqual(self.db.query(ActivityLoadEstimate).one().value, 25)

    def test_covered_week_uses_calendar_days_not_training_days(self):
        record_coverage(self.db, START, END)
        for i in (0, 2, 6):
            self.activity(i, START + DAY * i, original_tss=70)
        result = self.service.calculate_training_load_metrics_simple(START, END)["data"]
        self.assertEqual(len(result["daily_data"]), 7)
        summary = result["summary"]
        for key, expected in {
            "total_tss_period": 210, "avg_daily_load": 30, "avg_active_day_load": 70,
            "days_with_activity": 3, "rest_days": 4, "missing_days": 0,
            "total_calendar_days": 7, "data_coverage_pct": 100,
        }.items():
            self.assertEqual(summary[key], expected, key)

    def test_unknown_or_unscored_activity_is_never_rest(self):
        self.activity(1, START, original_tss=42)
        self.activity(2, START + DAY, original_tss=55)
        self.activity(3, START + DAY, garmin_training_load=180)
        record_coverage(self.db, START + 3 * DAY, START + 3 * DAY)
        payload = self.service.calculate_training_load_metrics(START, START + 3 * DAY)["data"]
        rows = payload["daily_data"]
        self.assertEqual([r["coverage_status"] for r in rows], ["activity", "incomplete", "unknown", "rest"])
        self.assertEqual([r["tss"] for r in rows], [42, None, None, 0])
        self.assertIsNone(rows[2]["form"])
        self.assertEqual(rows[0]["atl"], 6)
        self.assertEqual(rows[-1]["atl"], 5.1)
        self.assertEqual(payload["summary"]["data_coverage_pct"], 50.0)
        self.assertEqual(payload["summary"]["avg_daily_load"], 21.0)

    def test_watch_date_overrides_utc_and_legacy_falls_back_to_configured_zone(self):
        row = self.activity(1, START, original_tss=25)
        row.start_time = datetime(2025, 3, 29, 23, 30)
        self.activity(2, END + DAY, original_tss=45, local_start_date=END)
        self.db.flush()
        with patch("app.services.activity_time.settings.ACTIVITY_TIMEZONE", "Europe/Oslo"):
            result = self.service.calculate_training_load_metrics(END, END)["data"]
        self.assertEqual(result["daily_data"][0]["tss"], 70)
        self.assertEqual(len(result["activities"]), 2)

    def test_causal_history_incremental_matches_full_and_repairs_late_changes(self):
        first = END - 500 * DAY
        record_coverage(self.db, first, END)
        for i in range(0, 501, 5):
            self.activity(i, first + i * DAY, original_tss=i % 103)
        self.db.commit()
        reference = self.service.daily_load(first, END)
        self.assertEqual(self.service.refresh_daily_load(END), 501)
        self.db.commit()
        self.assertEqual(self.service.refresh_daily_load(END), 0)
        for days in (1, 7, 30, 90, 365):
            self.assertEqual(self.service.daily_load(END - (days - 1) * DAY, END), reference[-days:])
        self.db.get(Activity, "495").original_tss = 210
        self.assertEqual(self.service.refresh_daily_load(END - 5 * DAY), 6)
        self.db.commit()
        updated = self.service.daily_load(START, END)
        self.assertNotEqual(reference[-1]["ctl"], updated[-1]["ctl"])
        self.db.query(DailyTrainingLoad).delete()
        self.db.flush()
        self.assertEqual(self.service.daily_load(START, END), updated)

    def test_late_coverage_and_removed_activities_invalidate_subsequent_cache_only(self):
        self.activity(1, START, original_tss=80)
        last = self.activity(2, END, original_tss=80)
        self.service.refresh_daily_load(END)
        self.db.commit()
        record_coverage(self.db, END - DAY, END - DAY)
        self.assertEqual(self.service.refresh_daily_load(END), 2)
        self.db.commit()
        self.db.delete(last)
        self.assertEqual(self.service.refresh_daily_load(END), 1)
        self.db.commit()
        self.assertIsNone(self.service.daily_load(END, END)[0]["ctl"])

    def test_legacy_span_is_read_only_and_uses_only_tss(self):
        self.activity(1, START, original_tss=70, epoc=190)
        record_coverage(self.db, START, END)
        self.service.refresh_daily_load(END)
        self.db.commit()
        legacy = TrainingStressService(self.db, smoothing="legacy-span-v1")
        comparison = legacy.daily_load(START, END)
        self.assertEqual(comparison[0]["ctl"], 70)
        self.assertEqual(comparison[1]["atl"], 52.5)
        self.assertEqual(comparison[-1], legacy.daily_load(END, END)[0])
        with self.assertRaises(ValueError):
            legacy.refresh_daily_load(END)
        current = self.service.daily_load(START, END)
        self.assertNotEqual(comparison[0]["algorithm_version"], current[0]["algorithm_version"])
        self.assertEqual(current[0]["atl"], 10)

    def test_rebuild_resumes_from_committed_batch_after_failure(self):
        for i in range(3):
            self.activity(i, START + i * DAY, duration=3600, intensity_factor=1)
        self.db.commit()
        self.assertEqual(rebuild(self.db, START, END)["changes"], 3)
        self.assertEqual(self.db.query(ActivityLoadEstimate).count(), 0)
        batch = rebuild(self.db, START, END, apply=True, batch_size=2, max_batches=1)
        self.assertFalse(batch["complete"])
        with patch.object(TrainingStressService, "refresh_daily_load", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                rebuild(self.db, START, END, apply=True)
        self.assertEqual(self.db.query(ActivityLoadEstimate).count(), 2)
        result = rebuild(self.db, START, END, apply=True)
        self.assertTrue(result["resumed"])
        self.assertEqual(result["changes"], 1)
        self.assertEqual(result["days_updated"], 7)
        self.assertEqual(rebuild(self.db, START, END, apply=True)["changes"], 0)
        self.assertEqual(self.db.query(ActivityLoadEstimate).count(), 3)

    def quality(self, end, start=None):
        return self.service.calculate_training_load_metrics(start or end, end)["data"]["summary"]

    def fill(self, start, days, *, tss=40, skip=()):
        end = start + (days - 1) * DAY
        segment_start = None
        for offset in range(days):
            day = start + offset * DAY
            if offset in skip:
                if segment_start is not None:
                    record_coverage(self.db, segment_start, day - DAY)
                    segment_start = None
                continue
            if segment_start is None:
                segment_start = day
            self.activity(f"{start.isoformat()}-{offset}", day, original_tss=tss)
        if segment_start is not None:
            record_coverage(self.db, segment_start, end)
        self.db.flush()
        return end

    def test_complete_history_is_good_when_windows_are_full(self):
        end = self.fill(START, 60)
        summary = self.quality(end)
        self.assertEqual(summary["atl_quality"], "GOOD")
        self.assertEqual(summary["ctl_quality"], "GOOD")
        self.assertEqual(summary["form_quality"], "GOOD")
        self.assertEqual(summary["coverage_last_7_days"], 1)
        self.assertEqual(summary["coverage_last_42_days"], 1)
        self.assertEqual(summary["missing_days_last_7_days"], 0)
        self.assertEqual(summary["consecutive_known_days"], 60)
        row = self.service.daily_load(end, end)[0]
        self.assertEqual(row["ctl"], summary["current_ctl"])
        self.assertEqual(row["atl"], summary["current_atl"])
        self.assertEqual(row["form"], summary["current_form"])

    def test_seven_confirmed_rest_days_are_known_load(self):
        rest_end = START + 6 * DAY
        record_coverage(self.db, START, rest_end)
        rest = self.quality(rest_end, START)
        self.assertEqual(rest["atl_quality"], "GOOD")
        self.assertEqual(rest["missing_days_last_7_days"], 0)
        self.assertEqual(rest["coverage_last_7_days"], 1)
        self.assertEqual(rest["ctl_quality"], "INSUFFICIENT_HISTORY")
        self.assertEqual(rest["form_quality"], "INSUFFICIENT_HISTORY")
        self.assertEqual(self.service.daily_load(START, rest_end)[-1]["coverage_status"], "rest")

    def test_confirmed_rest_before_first_activity_ignores_view_period(self):
        end = START + 41 * DAY
        record_coverage(self.db, START, end)
        self.activity("late", end, original_tss=40)
        self.db.flush()
        short = self.service.calculate_training_load_metrics(end - 6 * DAY, end)["data"]
        long = self.service.calculate_training_load_metrics(START, end)["data"]
        for field in (
            "coverage_last_7_days", "coverage_last_42_days", "missing_days_last_7_days",
            "missing_days_last_42_days", "longest_gap_last_42_days", "consecutive_known_days",
            "atl_quality", "ctl_quality", "form_quality",
        ):
            self.assertEqual(short["summary"][field], long["summary"][field], field)
        self.assertEqual(short["summary"]["ctl_quality"], "GOOD")
        self.assertEqual(short["summary"]["form_quality"], "GOOD")
        self.assertEqual(short["daily_data"][-1]["ctl"], long["daily_data"][-1]["ctl"])
        self.assertEqual(short["daily_data"][-1]["atl"], long["daily_data"][-1]["atl"])
        self.assertEqual(short["daily_data"][-1]["form"], long["daily_data"][-1]["form"])

    def test_missing_week_days_and_long_gap_reduce_quality(self):
        end = self.fill(START, 60, skip={54, 56, 58})
        summary = self.quality(end)
        self.assertEqual(summary["missing_days_last_7_days"], 3)
        self.assertEqual(summary["atl_quality"], "LOW")
        self.assertEqual(summary["ctl_quality"], "MODERATE")
        self.assertEqual(summary["form_quality"], "LOW")
        gap_start = START + 80 * DAY
        self.fill(gap_start, 60, skip=set(range(45, 55)))
        gap = self.quality(gap_start + 54 * DAY)
        self.assertEqual(gap["longest_gap_last_42_days"], 10)
        self.assertEqual(gap["atl_quality"], "LOW")
        self.assertEqual(gap["ctl_quality"], "LOW")
        first_after = self.quality(gap_start + 55 * DAY)
        self.assertNotEqual(first_after["atl_quality"], "GOOD")
        self.assertNotEqual(first_after["ctl_quality"], "GOOD")
        self.assertNotEqual(first_after["form_quality"], "GOOD")

    def test_quality_recovers_gradually_and_ignores_later_days_and_view_period(self):
        gap_start = START
        end = self.fill(gap_start, 50, skip=set(range(30, 40)))
        first_after = self.quality(gap_start + 40 * DAY)
        self.assertNotEqual(first_after["atl_quality"], "GOOD")
        self.assertNotEqual(first_after["ctl_quality"], "GOOD")
        later = self.quality(end)
        self.assertEqual(later["consecutive_known_days"], 10)
        self.assertEqual(later["atl_quality"], "GOOD")
        self.assertNotEqual(later["ctl_quality"], "GOOD")
        short = self.service.calculate_training_load_metrics(end - 6 * DAY, end)["data"]["summary"]
        long = self.service.calculate_training_load_metrics(gap_start, end)["data"]["summary"]
        for field in (
            "coverage_last_7_days", "coverage_last_42_days", "missing_days_last_7_days",
            "missing_days_last_42_days", "longest_gap_last_42_days", "consecutive_known_days",
            "atl_quality", "ctl_quality", "form_quality",
        ):
            self.assertEqual(short[field], long[field], field)
        historical = self.quality(gap_start + 20 * DAY)
        self.activity("later", end + DAY, original_tss=90)
        record_coverage(self.db, end + DAY, end + DAY)
        self.db.flush()
        self.assertEqual(self.quality(gap_start + 20 * DAY)["form_quality"], historical["form_quality"])
        self.assertEqual(self.quality(gap_start + 20 * DAY)["ctl_quality"], historical["ctl_quality"])
        before = self.service.daily_load(end, end)[0]
        self.assertEqual(before["ctl"], later["current_ctl"])
        self.assertEqual(before["atl"], later["current_atl"])
        self.assertEqual(before["form"], later["current_form"])

    def test_short_history_and_unscored_activity_are_not_good(self):
        end = self.fill(START, 5)
        summary = self.quality(end)
        self.assertEqual(summary["atl_quality"], "INSUFFICIENT_HISTORY")
        self.assertEqual(summary["ctl_quality"], "INSUFFICIENT_HISTORY")
        self.assertEqual(summary["form_quality"], "INSUFFICIENT_HISTORY")
        self.activity("missing-tss", START + 5 * DAY, duration=3600)
        record_coverage(self.db, START + 5 * DAY, START + 5 * DAY)
        self.db.flush()
        incomplete = self.quality(START + 5 * DAY)
        self.assertEqual(incomplete["missing_days_last_7_days"], 1)
        self.assertEqual(incomplete["atl_quality"], "INSUFFICIENT_HISTORY")
        established = self.fill(START + 20 * DAY, 42)
        self.activity("no-tss", established, duration=1800)
        self.db.flush()
        scored = self.quality(established)
        self.assertEqual(scored["missing_days_last_7_days"], 1)
        self.assertNotEqual(scored["atl_quality"], "GOOD")
        self.assertIsNone(self.service.daily_load(established, established)[0]["tss"])

    def test_nullable_api_and_exact_summary_length(self):
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = lambda: self.db
        self.activity(1, START, epoc=90, training_stress_score=90)
        self.db.commit()
        with TestClient(app, base_url="http://testserver/training-stress/") as client:
            payload = client.get("summary", params={"days": 30}).json()["data"]
            self.assertEqual(len(payload["daily_data"]), 30)
            self.assertIsNone(payload["summary"]["current_ctl"])
            self.assertEqual(client.get("summary", params={"days": 0}).status_code, 422)
            self.assertEqual(client.get("summary", params={"smoothing": "bad"}).status_code, 422)
            params = {"start_date": str(END), "end_date": str(START)}
            self.assertEqual(client.get("metrics", params=params).status_code, 422)
            detail = client.get("activity/1").json()
            self.assertIsNone(detail["tss"])
            self.assertEqual(detail["epoc"], 90)
            self.assertIsNone(client.get("recent-activities").json()["activities"][0]["tss"])
            self.assertEqual(client.get("activity/bogus").status_code, 404)
        self.assertEqual(self.db.query(DailyTrainingLoad).count(), 0)
        self.assertEqual(self.db.query(ActivityLoadEstimate).count(), 0)

    def test_short_ctl_history_explains_form_without_missing_days(self):
        short = self.quality(self.fill(START, 20))
        self.assertEqual(short["ctl_quality"], "INSUFFICIENT_HISTORY")
        self.assertEqual(short["limiting_metric"], "CTL")
        self.assertIn("kortere enn CTL-vinduet", short["primary_quality_reason"])
        self.assertNotIn("mangler belastningsdata", short["primary_quality_reason"])

    def test_form_explanation_follows_limiting_metric(self):
        moderate_low = self.fill(START, 60, skip=set(range(18, 28)) | {54, 56})
        summary = self.quality(moderate_low)
        self.assertEqual(summary["atl_quality"], "MODERATE")
        self.assertEqual(summary["ctl_quality"], "LOW")
        self.assertEqual(summary["limiting_metric"], "CTL")
        self.assertIn("42 dagene", summary["primary_quality_reason"])
        self.assertNotIn("siste 7 dagene", summary["primary_quality_reason"])
        self.assertNotIn("kortsiktige belastningen usikker", summary["primary_quality_reason"])

        limited, primary, _ = form_quality_explanation(60, 3, 2, 1, "LOW", "GOOD", "LOW")
        self.assertEqual(limiting_metric("LOW", "GOOD"), "ATL")
        self.assertEqual(limited, "ATL")
        self.assertIn("siste 7 dagene", primary)
        self.assertIn("kortsiktige belastningen", primary)
        self.assertNotIn("langsiktige belastningen usikker", primary)

        both_low_end = self.fill(START + 80 * DAY, 60, skip=set(range(40, 50)) | {57, 58, 59})
        both = self.quality(both_low_end)
        self.assertEqual(both["atl_quality"], "LOW")
        self.assertEqual(both["ctl_quality"], "LOW")
        self.assertEqual(both["limiting_metric"], "BOTH")
        self.assertIn("siste 7 dagene", both["primary_quality_reason"])
        self.assertIn("siste 42 dagene", both["primary_quality_reason"])

        good_end = self.fill(START + 160 * DAY, 60)
        good = self.quality(good_end)
        self.assertEqual((good["atl_quality"], good["ctl_quality"], good["form_quality"]), ("GOOD", "GOOD", "GOOD"))
        self.assertEqual(good["limiting_metric"], "NONE")
        self.assertIsNone(good["primary_quality_reason"])
        self.assertFalse(any("usikker" in reason for reason in good["quality_reasons"]))

        gap_end = self.fill(START + 280 * DAY, 60, skip=set(range(30, 40)))
        later = self.quality(gap_end)
        self.assertEqual(later["atl_quality"], "GOOD")
        self.assertGreaterEqual(later["longest_gap_last_42_days"], 7)
        self.assertEqual(later["limiting_metric"], "CTL")
        self.assertIn("sammenhengende hull", later["primary_quality_reason"])
        self.assertIn("langsiktige belastningen usikker", later["primary_quality_reason"])
        self.assertNotIn("kortsiktig belastning er usikker", later["primary_quality_reason"].lower())

    def test_seven_day_change_is_calendar_based_and_view_independent(self):
        end = self.fill(START, 100)
        baseline = {
            days: self.service.calculate_training_load_metrics(end - (days - 1) * DAY, end)["data"]
            for days in (5, 30, 90)
        }
        changes = [
            (payload["summary"]["ctl_change_7d"], payload["summary"]["atl_change_7d"], payload["summary"]["form_change_7d"])
            for payload in baseline.values()
        ]
        self.assertEqual(len(set(changes)), 1)
        self.assertEqual(len(baseline[5]["daily_data"]), 5)
        comparison = self.service.daily_load(end - 7 * DAY, end - 7 * DAY)[0]
        latest = self.service.daily_load(end, end)[0]
        summary = baseline[30]["summary"]
        self.assertEqual(summary["ctl_change_7d"], round(latest["ctl"] - comparison["ctl"], 1))
        self.assertEqual(summary["atl_change_7d"], round(latest["atl"] - comparison["atl"], 1))
        self.assertEqual(summary["form_change_7d"], round(latest["form"] - comparison["form"], 1))
        self.assertTrue(summary["trend_comparison_available"])
        self.assertIsNone(summary["trend_comparison_reason"])
        self.assertEqual(summary["current_ctl"], latest["ctl"])
        self.assertEqual(summary["current_atl"], latest["atl"])
        self.assertEqual(summary["current_form"], latest["form"])

        historical_end = START + 50 * DAY
        historical = self.quality(historical_end, historical_end - 4 * DAY)
        self.activity("future", end + DAY, original_tss=120)
        record_coverage(self.db, end + DAY, end + DAY)
        self.db.flush()
        again = self.quality(historical_end, START)
        for field in ("ctl_change_7d", "atl_change_7d", "form_change_7d", "current_ctl", "current_atl", "current_form"):
            self.assertEqual(again[field], historical[field], field)

        hole_end = self.fill(START + 120 * DAY, 40, skip={32})
        missing_compare = self.quality(hole_end)
        self.assertIsNone(self.service.daily_load(hole_end - 7 * DAY, hole_end - 7 * DAY)[0]["ctl"])
        self.assertIsNone(missing_compare["ctl_change_7d"])
        self.assertIsNone(missing_compare["atl_change_7d"])
        self.assertIsNone(missing_compare["form_change_7d"])
        self.assertFalse(missing_compare["trend_comparison_available"])
        self.assertIn("sammenligningsdatoen", missing_compare["trend_comparison_reason"])

        gap_end = self.fill(START + 180 * DAY, 50, skip={46})
        incomplete = self.quality(gap_end)
        self.assertIsNotNone(incomplete["ctl_change_7d"])
        self.assertFalse(incomplete["trend_comparison_available"])
        self.assertIn("mangler belastningsdata", incomplete["trend_comparison_reason"])
        self.assertIsNone(incomplete["trend_summary"])
