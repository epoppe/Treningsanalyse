"""Arbeidstid og arbeidsdrag fra eksisterende intervallstruktur."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.database.models.activity import Activity, ActivityLap, ActivityType
from app.database.models.lactate_threshold_history import LactateThresholdHistory
from app.services.classified_session_basis import classify_running_activities
from app.services.interval_intensity import assess_interval_intensity
from app.services.interval_structure import analyze_interval_structure
from app.services.interval_structure_resolver import resolve_interval_structure
from app.services.interval_work_summary import build_interval_work_summary
from app.services.session_classifier_service import SessionClassifierService
from app.services.threshold_time_service import build_activity_threshold_time
from app.storage import DataStorage
from tests.test_fit_interval_structure import intervals, series
from tests.test_interval_structure import interval_laps, lap


LT1 = 144.0
LT2 = 170.0
DAY = date(2026, 6, 1)


def selected(laps, *, lt1=LT1, lt2=LT2):
    structure = analyze_interval_structure(laps, lt1, lt2)
    structure["interval_intensity"] = assess_interval_intensity(structure, lt1, lt2)
    structure["interval_structure_source"] = "ACTIVITY_LAPS"
    return structure


def summary_for(laps, *, lt1=LT1, lt2=LT2):
    return build_interval_work_summary(
        selected(laps, lt1=lt1, lt2=lt2),
        lt2_hr=lt2,
        historical_thresholds_available=True,
    )


class IntervalWorkSummaryTests(unittest.TestCase):
    def test_four_by_four_work_duration_is_960_seconds(self):
        laps = interval_laps(
            4,
            work_s=240,
            recovery_s=180,
            work_hr=176,
            recovery_hr=140,
            work_speed=4.2,
            recovery_speed=2.6,
            work_distance=1008,
        )
        summary = summary_for(laps)
        self.assertEqual(summary["valid_work_bout_count"], 4)
        self.assertAlmostEqual(summary["work_duration_seconds"], 960)
        self.assertTrue(summary["work_duration_complete"])
        self.assertEqual(summary["work_duration_quality"], "COMPLETE")
        self.assertAlmostEqual(summary["mean_work_bout_duration_seconds"], 240)
        self.assertEqual(summary["interval_structure_source"], "ACTIVITY_LAPS")

    def test_five_by_three_work_duration_is_900_seconds(self):
        laps = interval_laps(
            5,
            work_s=180,
            recovery_s=90,
            work_hr=178,
            recovery_hr=138,
            work_speed=4.4,
            recovery_speed=2.5,
            work_distance=792,
        )
        summary = summary_for(laps)
        self.assertEqual(summary["detected_work_repeats"], 5)
        self.assertAlmostEqual(summary["work_duration_seconds"], 900)

    def test_three_by_ten_threshold_keeps_work_duration(self):
        laps = interval_laps(
            3,
            work_s=600,
            recovery_s=120,
            work_hr=164,
            recovery_hr=136,
            work_speed=3.7,
            recovery_speed=2.6,
            work_distance=2220,
        )
        summary = summary_for(laps)
        self.assertEqual(summary["interval_intensity_class"], "THRESHOLD_LIKE")
        self.assertAlmostEqual(summary["work_duration_seconds"], 1800)
        self.assertIsNone(summary["high_intensity_work_duration_seconds"])

    def test_unequal_work_bouts_keep_shortest_and_longest(self):
        laps = []
        number = 1
        for duration, hr in ((180, 176), (200, 177), (240, 178)):
            laps.append(lap(number, duration=duration, hr=hr, speed=4.1, distance=4.1 * duration))
            number += 1
            if duration != 240:
                laps.append(lap(number, duration=90, hr=136, speed=2.5, distance=225))
                number += 1
        summary = summary_for(laps)
        self.assertAlmostEqual(summary["work_duration_seconds"], 620)
        self.assertAlmostEqual(summary["shortest_work_bout_seconds"], 180)
        self.assertAlmostEqual(summary["longest_work_bout_seconds"], 240)
        self.assertAlmostEqual(summary["mean_work_bout_duration_seconds"], 620 / 3)

    def test_weighted_mean_heart_rate_is_forwarded(self):
        laps = interval_laps(
            4,
            work_s=240,
            recovery_s=120,
            work_hr=176,
            recovery_hr=138,
            work_speed=4.2,
            recovery_speed=2.5,
            work_distance=1008,
        )
        structure = selected(laps)
        intensity = structure["interval_intensity"]
        summary = build_interval_work_summary(structure, lt2_hr=LT2, historical_thresholds_available=True)
        self.assertAlmostEqual(summary["weighted_mean_work_hr_bpm"], intensity["weighted_mean_work_hr_bpm"])
        self.assertAlmostEqual(summary["work_duration_seconds"], intensity["work_duration_seconds"])

    def test_warmup_cooldown_and_recovery_are_excluded(self):
        laps = [lap(1, duration=600, hr=130, speed=2.8, distance=1680)]
        laps.extend(
            interval_laps(
                4,
                work_s=240,
                recovery_s=120,
                work_hr=176,
                recovery_hr=136,
                work_speed=4.2,
                recovery_speed=2.5,
                work_distance=1008,
            )
        )
        for index, item in enumerate(laps[1:], start=2):
            item.lap_number = index
        laps.append(lap(len(laps) + 1, duration=480, hr=128, speed=2.6, distance=1248))
        summary = summary_for(laps)
        self.assertAlmostEqual(summary["work_duration_seconds"], 960)
        self.assertEqual(len(summary["work_bouts"]), 4)

    def test_multiple_laps_in_one_work_bout_are_one_duration(self):
        laps = [
            lap(1, duration=60, hr=174, speed=4.1, distance=246),
            lap(2, duration=180, hr=178, speed=4.1, distance=738),
            lap(3, duration=90, hr=136, speed=2.5, distance=225),
            lap(4, duration=240, hr=176, speed=4.1, distance=984),
            lap(5, duration=90, hr=135, speed=2.5, distance=225),
            lap(6, duration=240, hr=177, speed=4.1, distance=984),
        ]
        summary = summary_for(laps)
        self.assertEqual(summary["detected_work_repeats"], 3)
        self.assertAlmostEqual(summary["work_bouts"][0]["duration_seconds"], 240)
        self.assertAlmostEqual(summary["work_duration_seconds"], 720)

    def test_missing_duration_on_one_bout_is_partial(self):
        structure = selected(
            interval_laps(
                4,
                work_s=240,
                recovery_s=120,
                work_hr=176,
                recovery_hr=136,
                work_speed=4.2,
                recovery_speed=2.5,
                work_distance=1008,
            )
        )
        structure["work_bouts"][1]["duration_seconds"] = None
        structure["interval_intensity"] = assess_interval_intensity(structure, LT1, LT2)
        self.assertNotIn("incomplete_work_bouts", structure["interval_intensity"])
        summary = build_interval_work_summary(structure, lt2_hr=LT2, historical_thresholds_available=True)
        self.assertIsNone(summary["work_duration_seconds"])
        self.assertAlmostEqual(summary["partial_work_duration_seconds"], 720)
        self.assertFalse(summary["work_duration_complete"])
        self.assertEqual(summary["work_duration_quality"], "PARTIAL")
        self.assertIn("INCOMPLETE_WORK_BOUT_DURATION", summary["work_duration_flags"])
        self.assertIsNone(summary["high_intensity_work_duration_seconds"])

    def test_missing_heart_rate_on_one_bout_keeps_duration(self):
        structure = selected(
            interval_laps(
                4,
                work_s=240,
                recovery_s=120,
                work_hr=176,
                recovery_hr=136,
                work_speed=4.2,
                recovery_speed=2.5,
                work_distance=1008,
            )
        )
        structure["work_bouts"][2]["average_hr_bpm"] = None
        structure["work_bouts"][2]["hr_data_coverage_pct"] = 0.0
        structure["interval_intensity"] = assess_interval_intensity(structure, LT1, LT2)
        summary = build_interval_work_summary(structure, lt2_hr=LT2, historical_thresholds_available=True)
        self.assertAlmostEqual(summary["work_duration_seconds"], 960)
        self.assertEqual(summary["valid_hr_work_bout_count"], 3)
        self.assertIsNone(summary["work_bouts"][2]["average_hr_bpm"])
        self.assertIsNotNone(summary["work_bouts_above_lt2"])

    def test_missing_heart_rate_on_all_bouts_keeps_known_duration(self):
        structure = selected(
            interval_laps(
                4,
                work_s=240,
                recovery_s=120,
                work_hr=176,
                recovery_hr=136,
                work_speed=4.2,
                recovery_speed=2.5,
                work_distance=1008,
            )
        )
        for bout in structure["work_bouts"]:
            bout["average_hr_bpm"] = None
            bout["hr_data_coverage_pct"] = 0.0
            bout["hr_relative_to_lt2_pct"] = None
        structure["interval_intensity"] = assess_interval_intensity(structure, LT1, LT2)
        summary = build_interval_work_summary(structure, lt2_hr=LT2, historical_thresholds_available=True)
        self.assertAlmostEqual(summary["work_duration_seconds"], 960)
        self.assertEqual(summary["valid_hr_work_bout_count"], 0)
        self.assertIsNone(summary["weighted_mean_work_hr_bpm"])
        self.assertIsNone(summary["work_bouts_above_lt2"])
        self.assertEqual(summary["interval_intensity_class"], "UNKNOWN")
        self.assertIsNone(summary["high_intensity_work_duration_seconds"])
        self.assertIn("MISSING_WORK_HR", summary["work_duration_flags"])
        self.assertIn("MISSING_INTENSITY_BASIS", summary["work_duration_flags"])

    def test_high_intensity_structure_reports_high_intensity_work_duration(self):
        summary = summary_for(
            interval_laps(
                4,
                work_s=240,
                recovery_s=120,
                work_hr=178,
                recovery_hr=138,
                work_speed=4.3,
                recovery_speed=2.5,
                work_distance=1032,
            )
        )
        self.assertEqual(summary["interval_intensity_class"], "HIGH_INTENSITY")
        self.assertIn(summary["interval_intensity_quality"], {"STRONG", "MODERATE"})
        self.assertAlmostEqual(summary["high_intensity_work_duration_seconds"], 960)
        self.assertAlmostEqual(summary["work_duration_seconds"], summary["high_intensity_work_duration_seconds"])

    def test_ambiguous_intensity_does_not_claim_high_intensity_duration(self):
        summary = summary_for(
            interval_laps(
                4,
                work_s=240,
                recovery_s=120,
                work_hr=172,
                recovery_hr=140,
                work_speed=4.0,
                recovery_speed=2.6,
                work_distance=960,
            )
        )
        self.assertEqual(summary["interval_intensity_class"], "AMBIGUOUS")
        self.assertAlmostEqual(summary["work_duration_seconds"], 960)
        self.assertIsNone(summary["high_intensity_work_duration_seconds"])

    def test_weak_structure_is_not_presented_as_complete_work_time(self):
        laps = [lap(index, duration=300, hr=160, speed=3.6, distance=1000) for index in range(1, 8)]
        summary = summary_for(laps)
        self.assertEqual(summary["interval_structure_quality"], "WEAK")
        self.assertIsNone(summary["work_duration_seconds"])
        self.assertEqual(summary["work_duration_quality"], "INSUFFICIENT")
        self.assertIn("INSUFFICIENT_INTERVAL_STRUCTURE", summary["work_duration_flags"])
        self.assertIsNone(summary["high_intensity_work_duration_seconds"])

    def test_no_interval_structure_is_not_zero_minutes(self):
        summary = summary_for([lap(index, duration=300, hr=132, speed=3.2, distance=960) for index in range(1, 6)])
        self.assertEqual(summary["work_bouts"], [])
        self.assertIsNone(summary["work_duration_seconds"])
        self.assertNotEqual(summary["work_duration_seconds"], 0)
        self.assertIn("NO_IDENTIFIED_WORK_BOUTS", summary["work_duration_flags"])

    def test_fit_source_is_preserved_without_merging_laps(self):
        lap_structure = analyze_interval_structure(
            [lap(index, duration=300, hr=140, speed=3.2, distance=960) for index in range(1, 5)],
            LT1,
            LT2,
        )
        fit = series(intervals(4, 240, 180, 4.2, 2.6, 178, 138))
        resolved = resolve_interval_structure(
            lap_structure,
            lap_data_available=True,
            use_fit_interval_fallback=True,
            fit_records=fit,
            lt1_hr=LT1,
            lt2_hr=LT2,
        )
        summary = build_interval_work_summary(resolved, lt2_hr=LT2, historical_thresholds_available=True)
        self.assertEqual(summary["interval_structure_source"], "FIT_TIMESERIES")
        self.assertEqual(summary["detected_work_repeats"], 4)
        self.assertAlmostEqual(summary["work_duration_seconds"], 960, delta=20)
        self.assertEqual(len(summary["work_bouts"]), 4)

    def test_lap_source_wins_and_fit_bouts_are_not_added(self):
        laps = interval_laps(
            4,
            work_s=240,
            recovery_s=120,
            work_hr=176,
            recovery_hr=136,
            work_speed=4.2,
            recovery_speed=2.5,
            work_distance=1008,
        )
        lap_structure = analyze_interval_structure(laps, LT1, LT2)
        resolved = resolve_interval_structure(
            lap_structure,
            lap_data_available=True,
            use_fit_interval_fallback=True,
            fit_records=series(intervals(5, 180, 90, 4.4, 2.5, 178, 136)),
            lt1_hr=LT1,
            lt2_hr=LT2,
        )
        summary = build_interval_work_summary(resolved, lt2_hr=LT2, historical_thresholds_available=True)
        self.assertEqual(summary["interval_structure_source"], "ACTIVITY_LAPS")
        self.assertEqual(summary["detected_work_repeats"], 4)
        self.assertAlmostEqual(summary["work_duration_seconds"], 960)
        self.assertEqual(len(summary["work_bouts"]), 4)


class IntervalWorkSummaryApiTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        engine = create_engine(f"sqlite:///{Path(self.tmpdir.name) / 'work.db'}")
        Base.metadata.create_all(engine)
        self.engine = engine
        self.db = sessionmaker(bind=engine)()
        self.storage = DataStorage(str(Path(self.tmpdir.name) / "data"))
        running = ActivityType(type_key="running", type_name="Running")
        self.db.add(running)
        self.db.flush()
        self.running_id = running.id
        self.db.add(
            LactateThresholdHistory(
                observed_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
                source="garmin",
                lactate_threshold_heart_rate=170,
                lactate_threshold_speed=3.5,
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

    def add_run(self, activity_id, *, duration, hr, name="Intervals"):
        start = datetime(2026, 6, 1, 8, tzinfo=timezone.utc)
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=name,
                start_time=start,
                local_start_date=DAY,
                duration=duration,
                distance=duration * 3.4,
                average_heart_rate=hr,
                average_speed=3.4,
                total_training_effect=4.2,
                activity_type_id=self.running_id,
            )
        )
        self.db.flush()
        return start

    def add_laps(self, activity_id, laps):
        for item in laps:
            self.db.add(
                ActivityLap(
                    activity_id=str(activity_id),
                    lap_number=item.lap_number,
                    duration=item.duration,
                    distance=item.distance,
                    average_speed=item.average_speed,
                    average_heart_rate=item.average_heart_rate,
                )
            )

    def save_hr_series(self, activity_id, start, phases):
        records = []
        elapsed = 0
        for duration, speed, hr in phases:
            for second in range(duration):
                records.append(
                    {
                        "activity_id": int(activity_id),
                        "timestamp": start + timedelta(seconds=elapsed + second),
                        "distance": speed * (elapsed + second),
                        "speed": speed,
                        "heart_rate": hr,
                        "cadence": 170,
                    }
                )
            elapsed += duration
        self.storage.save_activity_details(records)

    def test_classification_payload_includes_work_summary_and_keeps_old_fields(self):
        start = self.add_run(3101, duration=1800, hr=168)
        self.add_laps(
            3101,
            interval_laps(
                4,
                work_s=240,
                recovery_s=120,
                work_hr=178,
                recovery_hr=138,
                work_speed=4.2,
                recovery_speed=2.5,
                work_distance=1008,
            ),
        )
        self.save_hr_series(3101, start, [(60, 2.8, 130)] + [(240, 4.2, 150), (120, 2.5, 140)] * 3 + [(240, 4.2, 176)])
        self.db.commit()
        body = self.client.get("/api/activities/3101/classification").json()
        self.assertIn("automatic_session_type", body)
        self.assertIn("detected_work_repeats", body)
        summary = body["interval_work_summary"]
        self.assertAlmostEqual(summary["work_duration_seconds"], 960)
        self.assertEqual(summary["interval_structure_source"], "ACTIVITY_LAPS")
        threshold = build_activity_threshold_time(self.db, self.storage, "3101")
        self.assertIsNotNone(threshold["above_lt2_time_seconds"])
        self.assertNotAlmostEqual(summary["work_duration_seconds"], threshold["above_lt2_time_seconds"])

    def test_manual_correction_does_not_change_measured_work(self):
        self.add_run(3102, duration=2100, hr=150, name="Easy")
        self.add_laps(
            3102,
            [lap(index, duration=300, hr=132, speed=3.1, distance=930) for index in range(1, 6)],
        )
        self.db.commit()
        shown = self.client.get("/api/activities/3102/classification").json()
        before = shown["interval_work_summary"]
        corrected = self.client.put(
            "/api/activities/3102/classification",
            json={
                "decision": "correct",
                "session_type": "vo2_intervals",
                "expected_automatic_session_type": shown["automatic_session_type"],
                "expected_classifier_version": shown["classifier_version"],
            },
        ).json()
        self.assertEqual(corrected["manual_session_type"], "vo2_intervals")
        self.assertEqual(corrected["automatic_session_type"], shown["automatic_session_type"])
        self.assertEqual(corrected["interval_work_summary"], before)
        self.assertIsNone(corrected["interval_work_summary"]["high_intensity_work_duration_seconds"])
        reset = self.client.delete("/api/activities/3102/classification").json()
        self.assertEqual(reset["interval_work_summary"], before)

    def test_automatic_classification_is_unchanged(self):
        self.add_run(3103, duration=1800, hr=170)
        self.add_laps(
            3103,
            interval_laps(
                4,
                work_s=240,
                recovery_s=120,
                work_hr=178,
                recovery_hr=138,
                work_speed=4.3,
                recovery_speed=2.5,
                work_distance=1032,
            ),
        )
        self.db.commit()
        activity = self.db.query(Activity).filter(Activity.activity_id == "3103").one()
        before = classify_running_activities(self.db, self.storage, [activity])["3103"]["session_type"]
        body = self.client.get("/api/activities/3103/classification").json()
        after = classify_running_activities(self.db, self.storage, [activity])["3103"]["session_type"]
        self.assertEqual(before, after)
        self.assertEqual(body["automatic_session_type"], before)
        direct = SessionClassifierService(self.db, self.storage).classify_activity(
            activity,
            end_date=DAY,
            lt1_hr=LT1,
            lt2_hr=LT2,
        )
        self.assertEqual(direct["session_type"], before)

    def test_classification_does_not_read_fit_when_fallback_is_off(self):
        self.add_run(3104, duration=1800, hr=168)
        self.add_laps(
            3104,
            interval_laps(
                4,
                work_s=240,
                recovery_s=120,
                work_hr=176,
                recovery_hr=136,
                work_speed=4.2,
                recovery_speed=2.5,
                work_distance=1008,
            ),
        )
        self.db.commit()
        with patch.object(DataStorage, "get_activity_details_map", wraps=self.storage.get_activity_details_map) as reader:
            response = self.client.get("/api/activities/3104/classification")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(reader.call_count, 0)
        self.assertEqual(response.json()["interval_work_summary"]["detected_work_repeats"], 4)

    def test_fit_fallback_reads_details_once(self):
        start = self.add_run(3105, duration=1800, hr=168)
        rows = series(intervals(4, 240, 180, 4.2, 2.6, 178, 138, warmup=300, cooldown=240))
        records = []
        for row in rows:
            records.append(
                {
                    "activity_id": 3105,
                    "timestamp": row["timestamp"],
                    "distance": row["distance"],
                    "speed": row["speed"],
                    "heart_rate": 178 if row["speed"] > 3.5 else 138,
                    "cadence": 170,
                }
            )
        self.storage.save_activity_details(records)
        self.db.commit()
        with patch.object(DataStorage, "get_activity_details_map", wraps=self.storage.get_activity_details_map) as reader:
            response = self.client.get("/api/activities/3105/classification?use_fit_interval_fallback=true")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(reader.call_count, 1)
        summary = response.json()["interval_work_summary"]
        self.assertEqual(summary["interval_structure_source"], "FIT_TIMESERIES")
        self.assertAlmostEqual(summary["work_duration_seconds"], 960, delta=30)
        self.assertEqual(start.date(), DAY)
