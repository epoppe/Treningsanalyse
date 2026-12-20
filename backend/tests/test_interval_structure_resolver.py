"""Valgfri FIT-reservekilde for intervallstruktur."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base
from app.database.models.activity import ActivityLap
from app.database.models.lactate_threshold_history import LactateThresholdHistory
from app.services.classified_session_basis import classify_running_activities, load_running_activities
from app.services.fit_interval_structure_service import analyze_fit_interval_structure
from app.services.interval_structure import analyze_interval_structure
from app.services.interval_structure_resolver import (
    REASON_FIT_DATA_UNAVAILABLE,
    REASON_FIT_FALLBACK_DISABLED,
    REASON_FIT_QUALITY_REJECTED,
    REASON_FIT_STRUCTURE_INSUFFICIENT,
    REASON_FIT_STRUCTURE_SELECTED,
    REASON_LAP_STRUCTURE_SUFFICIENT,
    SOURCE_ACTIVITY_LAPS,
    SOURCE_FIT_TIMESERIES,
    SOURCE_NONE,
    resolve_interval_structure,
    summarize_interval_sources,
)
from app.services.session_classifier_service import SessionClassifierService
from app.services.threshold_speed_response_service import threshold_speed_response
from app.services.vo2_speed_response_service import vo2_speed_response
from app.storage import DataStorage
from tests.sqlite_test_utils import make_memory_engine
from tests.test_fit_interval_structure import intervals, series
from tests.test_interval_structure import interval_laps, km_laps, lap


LT1 = 144.0
LT2 = 170.0
DAY = date(2026, 6, 2)


def strong_laps():
    return interval_laps(
        4,
        work_s=200,
        recovery_s=90,
        work_hr=176,
        recovery_hr=130,
        work_speed=4.2,
        recovery_speed=2.5,
        work_distance=800,
    )


def moderate_laps():
    return [
        lap(1, duration=180, hr=176),
        lap(2, duration=120, hr=125),
        lap(3, duration=180, hr=177),
        lap(4, duration=120, hr=124),
        lap(5, duration=180, hr=178),
    ]


def weak_laps():
    return km_laps(6, hr=176, speed=4.0, duration=240)


class IntervalStructureResolverTests(unittest.TestCase):
    def test_strong_laps_do_not_need_fit(self):
        lap_structure = analyze_interval_structure(strong_laps(), LT1, LT2)
        self.assertEqual(lap_structure["interval_structure_quality"], "STRONG")
        with patch("app.services.interval_structure_resolver.analyze_fit_interval_structure") as analyze:
            resolved = resolve_interval_structure(
                lap_structure,
                lap_data_available=True,
                use_fit_interval_fallback=True,
                fit_records=series(intervals(4, 240, 180, 4.2, 2.6, 178, 140)),
                lt1_hr=LT1,
                lt2_hr=LT2,
            )
        analyze.assert_not_called()
        self.assertEqual(resolved["source_resolution"]["interval_structure_source"], SOURCE_ACTIVITY_LAPS)
        self.assertEqual(resolved["source_resolution"]["fit_fallback_reason"], REASON_LAP_STRUCTURE_SUFFICIENT)
        self.assertIsNone(resolved["source_resolution"]["fit_structure_quality"])
        self.assertFalse(resolved["source_resolution"]["fit_fallback_attempted"])

    def test_moderate_laps_keep_lap_result(self):
        lap_structure = analyze_interval_structure(moderate_laps(), LT1, LT2)
        self.assertEqual(lap_structure["interval_structure_quality"], "MODERATE")
        resolved = resolve_interval_structure(
            lap_structure,
            lap_data_available=True,
            use_fit_interval_fallback=True,
            lt1_hr=LT1,
            lt2_hr=LT2,
        )
        self.assertEqual(resolved["interval_structure_quality"], "MODERATE")
        self.assertEqual(resolved["source_resolution"]["fit_fallback_reason"], REASON_LAP_STRUCTURE_SUFFICIENT)
        self.assertFalse(resolved["source_resolution"]["fit_fallback_attempted"])

    def test_weak_laps_accept_strong_fit(self):
        lap_structure = analyze_interval_structure(weak_laps(), LT1, LT2)
        self.assertEqual(lap_structure["interval_structure_quality"], "WEAK")
        fit = analyze_fit_interval_structure(series(intervals(4, 240, 180, 4.2, 2.6, 178, 140)))
        self.assertEqual(fit["interval_structure_quality"], "STRONG")
        resolved = resolve_interval_structure(
            lap_structure,
            lap_data_available=True,
            use_fit_interval_fallback=True,
            fit_analysis=fit,
            lt1_hr=LT1,
            lt2_hr=LT2,
        )
        self.assertTrue(resolved["source_resolution"]["fit_fallback_used"])
        self.assertEqual(resolved["source_resolution"]["fit_fallback_reason"], REASON_FIT_STRUCTURE_SELECTED)
        self.assertEqual(resolved["interval_structure_source"], SOURCE_FIT_TIMESERIES)
        self.assertEqual(resolved["work_repeats"], 4)

    def test_missing_laps_accept_strong_fit(self):
        lap_structure = analyze_interval_structure([], LT1, LT2)
        fit = analyze_fit_interval_structure(series(intervals(4, 240, 180, 4.2, 2.6, 178, 140)))
        resolved = resolve_interval_structure(
            lap_structure,
            lap_data_available=False,
            use_fit_interval_fallback=True,
            fit_analysis=fit,
            lt1_hr=LT1,
            lt2_hr=LT2,
        )
        self.assertEqual(resolved["interval_structure_source"], SOURCE_FIT_TIMESERIES)

    def test_missing_laps_reject_moderate_fit(self):
        lap_structure = analyze_interval_structure([], LT1, LT2)
        fit = analyze_fit_interval_structure(series(intervals(4, 240, 180, 4.2, 2.6, 178, 140), with_hr=False))
        self.assertEqual(fit["interval_structure_quality"], "MODERATE")
        resolved = resolve_interval_structure(
            lap_structure,
            lap_data_available=False,
            use_fit_interval_fallback=True,
            fit_analysis=fit,
            lt1_hr=LT1,
            lt2_hr=LT2,
        )
        self.assertFalse(resolved["source_resolution"]["fit_fallback_used"])
        self.assertEqual(resolved["source_resolution"]["fit_structure_quality"], "MODERATE")
        self.assertEqual(resolved["source_resolution"]["fit_fallback_reason"], REASON_FIT_STRUCTURE_INSUFFICIENT)
        self.assertEqual(resolved["interval_structure_source"], SOURCE_NONE)
        self.assertNotEqual(resolved["interval_intensity"]["interval_intensity_class"], "HIGH_INTENSITY")

    def test_missing_laps_and_missing_fit(self):
        lap_structure = analyze_interval_structure([], LT1, LT2)
        resolved = resolve_interval_structure(
            lap_structure,
            lap_data_available=False,
            use_fit_interval_fallback=True,
            lt1_hr=LT1,
            lt2_hr=LT2,
        )
        self.assertEqual(resolved["source_resolution"]["fit_fallback_reason"], REASON_FIT_DATA_UNAVAILABLE)
        self.assertIsNone(resolved["source_resolution"]["fit_structure_quality"])

    def test_strong_fit_with_reject_flag_is_not_used(self):
        lap_structure = analyze_interval_structure([], LT1, LT2)
        fit = analyze_fit_interval_structure(series(intervals(4, 240, 180, 4.2, 2.6, 178, 140)))
        fit = dict(fit)
        fit["interval_structure_flags"] = list(fit["interval_structure_flags"]) + ["POSSIBLE_TERRAIN_INFLUENCE"]
        resolved = resolve_interval_structure(
            lap_structure,
            lap_data_available=False,
            use_fit_interval_fallback=True,
            fit_analysis=fit,
            lt1_hr=LT1,
            lt2_hr=LT2,
        )
        self.assertEqual(resolved["source_resolution"]["fit_fallback_reason"], REASON_FIT_QUALITY_REJECTED)
        self.assertFalse(resolved["source_resolution"]["fit_fallback_used"])

    def test_disabled_fallback_does_not_report_fit_quality(self):
        lap_structure = analyze_interval_structure([], LT1, LT2)
        resolved = resolve_interval_structure(
            lap_structure,
            lap_data_available=False,
            use_fit_interval_fallback=False,
            fit_records=series(intervals(4, 240, 180, 4.2, 2.6, 178, 140)),
            lt1_hr=LT1,
            lt2_hr=LT2,
        )
        self.assertEqual(resolved["source_resolution"]["fit_fallback_reason"], REASON_FIT_FALLBACK_DISABLED)
        self.assertIsNone(resolved["source_resolution"]["fit_structure_quality"])

    def test_summary_counts_unique_activities(self):
        rows = [
            {"activity_id": "1", "interval_structure_source": SOURCE_FIT_TIMESERIES, "fit_fallback_attempted": True, "fit_fallback_used": True, "fit_fallback_reason": REASON_FIT_STRUCTURE_SELECTED, "interval_structure_quality": "STRONG"},
            {"activity_id": "1", "interval_structure_source": SOURCE_FIT_TIMESERIES, "fit_fallback_attempted": True, "fit_fallback_used": True, "fit_fallback_reason": REASON_FIT_STRUCTURE_SELECTED, "interval_structure_quality": "STRONG"},
            {"activity_id": "2", "interval_structure_source": SOURCE_NONE, "fit_fallback_attempted": True, "fit_fallback_used": False, "fit_fallback_reason": REASON_FIT_DATA_UNAVAILABLE, "interval_structure_quality": "UNKNOWN"},
        ]
        summary = summarize_interval_sources(rows)
        self.assertEqual(summary["evaluated_activity_count"], 2)
        self.assertEqual(summary["fit_fallback_used_count"], 1)
        self.assertEqual(summary["fit_unavailable_count"], 1)


class FitIntervalFallbackIntegrationTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))
        self.running = ActivityType(type_key="running", type_name="Running")
        self.db.add(self.running)
        self.db.add(
            LactateThresholdHistory(
                observed_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                source="garmin",
                lactate_threshold_heart_rate=LT2,
                lactate_threshold_speed=3.5,
            )
        )
        self.db.commit()

    def add_activity(self, activity_id, *, name=None, hr=150.0, duration=1800):
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=name or str(activity_id),
                start_time=datetime.combine(DAY, datetime.min.time()).replace(hour=8),
                local_start_date=DAY,
                activity_type=self.running,
                duration=duration,
                distance=8000,
                average_heart_rate=hr,
                original_tss=40.0,
            )
        )
        self.db.flush()

    def save_fit(self, activity_id, rows):
        records = []
        for row in rows:
            records.append(
                {
                    "activity_id": int(activity_id),
                    "timestamp": row["timestamp"],
                    "distance": row.get("distance"),
                    "speed": row.get("speed"),
                    "heart_rate": row.get("heart_rate"),
                    "cadence": row.get("cadence"),
                    "altitude": row.get("altitude"),
                }
            )
        self.storage.save_activity_details(records)

    def classify(self, activity_id, *, fallback):
        activity = self.db.query(Activity).filter(Activity.activity_id == str(activity_id)).one()
        return SessionClassifierService(self.db, self.storage).classify_activity(
            activity,
            end_date=DAY,
            lt1_hr=LT1,
            lt2_hr=LT2,
            use_fit_interval_fallback=fallback,
        )

    def test_fit_four_by_four_becomes_vo2_when_enabled(self):
        self.add_activity(501, hr=160, duration=1500)
        rows = series(intervals(4, 240, 180, 4.2, 2.6, 182, 140))
        for row in rows:
            row["heart_rate"] = 182 if row["speed"] > 3.5 else 140
        self.save_fit(501, rows)
        self.db.commit()
        disabled = self.classify(501, fallback=False)
        enabled = self.classify(501, fallback=True)
        self.assertNotEqual(disabled["session_type"], "vo2_intervals")
        self.assertEqual(enabled["session_type"], "vo2_intervals")

    def test_fit_threshold_intervals(self):
        self.add_activity(502, hr=160, duration=2200)
        rows = series(intervals(3, 600, 120, 3.7, 2.6, 164, 136))
        for row in rows:
            row["heart_rate"] = 164 if row["speed"] > 3.2 else 136
        self.save_fit(502, rows)
        self.db.commit()
        enabled = self.classify(502, fallback=True)
        self.assertEqual(enabled["session_type"], "threshold")

    def test_continuous_and_progressive_are_not_reclassified_as_intervals(self):
        self.add_activity(503, hr=135, duration=3600)
        self.save_fit(503, series([(3600, 3.1, 135)]))
        self.add_activity(504, hr=145, duration=3000)
        self.save_fit(504, series([(300, 3.0 + index * 0.08, 140 + index) for index in range(10)]))
        self.db.commit()
        self.assertEqual(self.classify(503, fallback=True)["session_type"], self.classify(503, fallback=False)["session_type"])
        self.assertEqual(self.classify(504, fallback=True)["session_type"], self.classify(504, fallback=False)["session_type"])
        self.assertNotEqual(self.classify(503, fallback=True)["session_type"], "vo2_intervals")

    def test_race_name_is_not_reclassified(self):
        self.add_activity(505, name="Parkrun", hr=170, duration=1500)
        rows = series(intervals(4, 240, 180, 4.2, 2.6, 182, 140))
        for row in rows:
            row["heart_rate"] = 182 if row["speed"] > 3.5 else 140
        self.save_fit(505, rows)
        self.db.commit()
        self.assertEqual(self.classify(505, fallback=True)["session_type"], "race")

    def test_hilly_fit_is_not_used(self):
        self.add_activity(506, hr=150, duration=1200)

        def altitude(clock):
            phase = int(clock // 90) % 2
            return 40 + (clock % 90) * (0.18 if phase else -0.05)

        rows = series([(90, 2.7 if index % 2 else 3.6, 150) for index in range(12)], altitude=altitude)
        self.save_fit(506, rows)
        self.db.commit()
        service = SessionClassifierService(self.db, self.storage)
        activity = self.db.query(Activity).filter(Activity.activity_id == "506").one()
        interval = service._interval_structure(activity, LT1, LT2, True)
        self.assertFalse(interval["source_resolution"]["fit_fallback_used"])
        self.assertIn(interval["source_resolution"]["fit_structure_quality"], {"MODERATE", "WEAK", "UNKNOWN"})

    def test_missing_historical_thresholds_skip_fit(self):
        self.db.query(LactateThresholdHistory).delete()
        self.add_activity(507, hr=160, duration=1500)
        self.save_fit(507, series(intervals(4, 240, 180, 4.2, 2.6, 182, 140)))
        self.db.commit()
        activities = load_running_activities(self.db, DAY, DAY)
        with patch.object(self.storage, "get_activity_details_map", wraps=self.storage.get_activity_details_map) as reader:
            classified = classify_running_activities(self.db, self.storage, activities, True)
        reader.assert_not_called()
        self.assertEqual(classified["507"]["session_type"], "unknown")
        self.assertIsNone(classified["507"]["fit_structure_quality"])

    def test_future_threshold_is_not_used(self):
        self.db.add(
            LactateThresholdHistory(
                observed_at=datetime(2026, 7, 1, tzinfo=timezone.utc),
                source="garmin",
                lactate_threshold_heart_rate=190,
                lactate_threshold_speed=4.0,
            )
        )
        self.add_activity(508, hr=160, duration=1500)
        rows = series(intervals(4, 240, 180, 4.2, 2.6, 182, 140))
        for row in rows:
            row["heart_rate"] = 182 if row["speed"] > 3.5 else 140
        self.save_fit(508, rows)
        self.db.commit()
        activities = load_running_activities(self.db, DAY, DAY)
        classified = classify_running_activities(self.db, self.storage, activities, True)
        self.assertEqual(classified["508"]["lt2_hr"], 170.0)

    def test_disabled_fallback_matches_previous_classification(self):
        self.add_activity(509, hr=130, duration=1800)
        self.save_fit(509, series(intervals(4, 240, 180, 4.2, 2.6, 182, 140)))
        self.db.commit()
        before = self.classify(509, fallback=False)
        after = self.classify(509, fallback=False)
        self.assertEqual(before, after)
        self.assertNotEqual(before["session_type"], "vo2_intervals")

    def test_fallback_reads_parquet_once_and_analyzes_once(self):
        self.add_activity(510, hr=160, duration=1500)
        self.add_activity(511, hr=160, duration=1500)
        rows = series(intervals(4, 240, 180, 4.2, 2.6, 182, 140))
        self.save_fit(510, rows)
        self.save_fit(511, rows)
        self.db.commit()
        activities = load_running_activities(self.db, DAY, DAY)
        with patch.object(self.storage, "get_activity_details_map", wraps=self.storage.get_activity_details_map) as reader:
            with patch(
                "app.services.session_classifier_service.analyze_fit_interval_structure",
                wraps=analyze_fit_interval_structure,
            ) as analyze:
                classify_running_activities(self.db, self.storage, activities, True)
                classify_running_activities(self.db, self.storage, activities, False)
        self.assertEqual(reader.call_count, 1)
        self.assertEqual(analyze.call_count, 2)

    def test_disabled_path_does_not_read_fit_for_intervals(self):
        self.add_activity(512, hr=160, duration=1500)
        self.save_fit(512, series(intervals(4, 240, 180, 4.2, 2.6, 182, 140)))
        self.db.commit()
        activities = load_running_activities(self.db, DAY, DAY)
        with patch.object(self.storage, "get_activity_details_map", wraps=self.storage.get_activity_details_map) as reader:
            classify_running_activities(self.db, self.storage, activities, False)
        reader.assert_not_called()

    def test_one_bad_fit_series_does_not_stop_classification(self):
        self.add_activity(513, hr=160, duration=1500)
        self.add_activity(514, hr=160, duration=1500)
        rows = series(intervals(4, 240, 180, 4.2, 2.6, 182, 140))
        for row in rows:
            row["heart_rate"] = 182 if row["speed"] > 3.5 else 140
        self.save_fit(513, rows)
        self.save_fit(514, rows)
        self.db.commit()
        activities = load_running_activities(self.db, DAY, DAY)
        original = analyze_fit_interval_structure

        def flaky(records):
            frame_id = None
            if hasattr(records, "columns") and "activity_id" in records.columns and not records.empty:
                frame_id = str(int(records["activity_id"].iloc[0]))
            if frame_id == "513":
                raise ValueError("corrupt series")
            return original(records)

        with patch("app.services.session_classifier_service.analyze_fit_interval_structure", side_effect=flaky):
            classified = classify_running_activities(self.db, self.storage, activities, True)
        self.assertEqual(classified["513"]["fit_fallback_reason"], "FIT_PROCESSING_ERROR")
        self.assertEqual(classified["514"]["session_type"], "vo2_intervals")

    def test_enabled_and_disabled_caches_stay_separate(self):
        self.add_activity(515, hr=160, duration=1500)
        rows = series(intervals(4, 240, 180, 4.2, 2.6, 182, 140))
        for row in rows:
            row["heart_rate"] = 182 if row["speed"] > 3.5 else 140
        self.save_fit(515, rows)
        self.db.commit()
        service = SessionClassifierService(self.db, self.storage)
        activity = self.db.query(Activity).filter(Activity.activity_id == "515").one()
        disabled = service.classify_activity(activity, end_date=DAY, lt1_hr=LT1, lt2_hr=LT2, use_fit_interval_fallback=False)
        enabled = service.classify_activity(activity, end_date=DAY, lt1_hr=LT1, lt2_hr=LT2, use_fit_interval_fallback=True)
        disabled_again = service.classify_activity(activity, end_date=DAY, lt1_hr=LT1, lt2_hr=LT2, use_fit_interval_fallback=False)
        self.assertEqual(disabled, disabled_again)
        self.assertNotEqual(disabled["session_type"], enabled["session_type"])

    def test_analysis_endpoints_accept_fallback_flag(self):
        self.add_activity(516, hr=130, duration=1800)
        self.db.commit()
        plain = vo2_speed_response(self.db, date(2026, 12, 20), 24, 150, self.storage)
        flagged = vo2_speed_response(self.db, date(2026, 12, 20), 24, 150, self.storage, False)
        self.assertEqual(plain["blocks"], flagged["blocks"])
        enabled = threshold_speed_response(self.db, date(2026, 12, 20), 24, 150, self.storage, True)
        self.assertIn("interval_source_summary", enabled)
        self.assertNotIn("interval_source_summary", plain)


if __name__ == "__main__":
    unittest.main()
