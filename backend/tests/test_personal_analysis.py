"""Personlige baselines, distanseestimat og rådhistorikk uten fremtidig lekkasje."""

import unittest
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityLap, ActivityType, Base, HRV
from app.services.comparable_session_service import (
    ComparableSessionService,
    compare_hr_at_comparable_speed,
    format_pace_min_per_km,
    personal_baselines,
    speed_kmh,
)
from app.services.goal_context_service import performance_history
from app.services.recommendation_outcome_service import advice_history
from app.services.summary_service import SummaryService
from tests.sqlite_test_utils import make_memory_engine


class PersonalAnalysisTests(unittest.TestCase):
    day = date(2026, 6, 20)

    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.running = ActivityType(type_key="running", type_name="Running")
        self.treadmill = ActivityType(type_key="treadmill_running", type_name="Treadmill")
        self.db.add_all([self.running, self.treadmill])
        self.db.commit()

    def add_run(self, key, day, **kwargs):
        row = Activity(
            activity_id=str(key),
            activity_name=kwargs.pop("activity_name", f"Run {key}"),
            start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
            local_start_date=day,
            activity_type=self.running,
            duration=kwargs.pop("duration", 3000),
            distance=kwargs.pop("distance", 10000),
            average_heart_rate=kwargs.pop("average_heart_rate", 145),
            average_speed=kwargs.pop("average_speed", 3.0),
            **kwargs,
        )
        self.db.add(row)
        self.db.flush()
        return row

    def test_baseline_ignores_as_of_day_and_later_readings(self):
        for offset, value in enumerate((40, 42, 44, 90)):
            self.db.add(HRV(measurement_date=self.day - timedelta(days=3 - offset), rmssd=value))
        self.db.commit()
        payload = personal_baselines(self.db, self.day)
        window = payload["by_window"]["7"]["hrv_rmssd"]
        self.assertEqual(window["n"], 3)
        self.assertEqual(window["median"], 42)
        self.assertEqual(payload["baseline_ends"], "2026-06-19")

    def test_comparable_sessions_separate_treadmill_from_outdoor(self):
        reference = self.add_run("ref", self.day - timedelta(days=1), distance=10000, duration=3000)
        self.add_run("earlier", self.day - timedelta(days=8), distance=10100, duration=3050)
        treadmill = self.add_run("mill", self.day - timedelta(days=4), distance=10000, duration=3000)
        treadmill.activity_type = self.treadmill
        self.db.commit()
        payload = ComparableSessionService(self.db).find_comparable_sessions(reference.activity_id)
        ids = {item["activity_id"] for item in payload["matches"]}
        self.assertIn("earlier", ids)
        self.assertNotIn("mill", ids)
        self.assertEqual(payload["surface"], "outdoor")

    def test_short_distance_does_not_use_endurance_model(self):
        self.add_run(
            "half",
            self.day - timedelta(days=10),
            distance=21097,
            duration=5400,
            average_speed=3.9,
        )
        self.db.commit()
        payload = performance_history(self.db, self.day)
        by_key = {item["distance"]: item for item in payload["distances"]}
        self.assertIsNone(by_key["600m"]["estimate_sec"])
        self.assertEqual(by_key["600m"]["model"], "unavailable")
        self.assertIsNone(by_key["1k"]["estimate_sec"])
        self.assertNotEqual(by_key["half"]["model"], "critical_speed")

    def test_near_distance_effort_sets_estimate_and_ignores_future(self):
        self.add_run("5k-old", self.day - timedelta(days=40), distance=5000, duration=1200)
        self.add_run("5k-future", self.day + timedelta(days=2), distance=5000, duration=1100)
        self.db.commit()
        payload = performance_history(self.db, self.day)
        five = next(item for item in payload["distances"] if item["distance"] == "5k")
        self.assertEqual(five["estimate_sec"], 1200.0)
        self.assertEqual(five["sample_count"], 1)
        self.assertEqual(five["efforts"][0]["activity_id"], "5k-old")

    def test_advice_history_is_observational_and_does_not_train(self):
        payload = advice_history(self.db, self.day)
        self.assertFalse(payload["causal_claim"])
        self.assertFalse(payload["adaptive_model"]["trained"])
        self.assertFalse(payload["adaptive_model"]["activated"])
        self.assertEqual(payload["count"], 0)
        self.assertIn("ikke at rådet forårsaket", payload["note"])

    def test_recovery_baseline_converts_garmin_minutes_to_hours(self):
        self.add_run(
            "hard",
            self.day - timedelta(days=2),
            total_training_effect=4.0,
            recovery_time=1440,
        )
        self.db.commit()
        payload = personal_baselines(self.db, self.day)
        recovery = payload["metrics"]["recovery_after_hard_h"]
        self.assertEqual(recovery["median"], 24)
        match = ComparableSessionService(self.db).find_comparable_sessions("hard")
        self.assertEqual(match["status"], "ok")

    def test_comparable_match_reports_recovery_in_hours(self):
        reference = self.add_run("ref", self.day - timedelta(days=1), distance=10000, duration=3000)
        self.add_run(
            "peer",
            self.day - timedelta(days=6),
            distance=10050,
            duration=3010,
            recovery_time=90,
        )
        self.db.commit()
        payload = ComparableSessionService(self.db).find_comparable_sessions(reference.activity_id)
        peer = next(item for item in payload["matches"] if item["activity_id"] == "peer")
        self.assertEqual(peer["recovery_time_h"], 1.5)

    def test_monthly_summary_does_not_treat_legacy_score_as_tss(self):
        self.add_run(
            "legacy",
            date(2026, 5, 4),
            training_stress_score=180,
            epoc=180,
            duration=3600,
        )
        self.db.commit()
        service = SummaryService.__new__(SummaryService)
        service.db = self.db
        summary = service.calculate_monthly_summary(2026, 5, commit=False)
        self.assertIsNone(summary.total_tss)

    def add_pair_runs(self, count, *, previous_hr=150, recent_hr=145, speed=3.0, duration=3000, **kwargs):
        previous_start = self.day - timedelta(days=84)
        recent_start = self.day - timedelta(days=42)
        for index in range(count):
            self.add_run(
                f"prev-{index}",
                previous_start + timedelta(days=index),
                average_heart_rate=previous_hr,
                average_speed=speed,
                duration=duration,
                temperature=kwargs.get("temperature", 12),
                total_ascent=kwargs.get("ascent", 40),
            )
            self.add_run(
                f"recent-{index}",
                recent_start + timedelta(days=index),
                average_heart_rate=recent_hr,
                average_speed=speed,
                duration=duration,
                temperature=kwargs.get("temperature", 12),
                total_ascent=kwargs.get("ascent", 40),
            )
        self.db.commit()

    def comparison(self):
        return personal_baselines(self.db, self.day)["comparable_hr_at_speed"]

    def test_comparable_hr_detects_lower_unchanged_and_higher_pulse(self):
        self.add_pair_runs(6, previous_hr=150, recent_hr=145)
        lower = self.comparison()
        self.assertEqual(lower["pair_count"], 6)
        self.assertEqual(lower["median_hr_delta"], -5)
        self.assertEqual(lower["median_hr_previous"], 150)
        self.assertEqual(lower["median_hr_recent"], 145)
        self.assertIn("lavere", lower["explanation"])
        self.assertNotIn("VO2", lower["explanation"])
        self.assertNotIn("løpsøkonomi", lower["explanation"].lower())

        self.db.query(Activity).delete()
        self.db.commit()
        self.add_pair_runs(6, previous_hr=148, recent_hr=148)
        same = self.comparison()
        self.assertEqual(same["median_hr_delta"], 0)
        self.assertIn("usikker", same["explanation"])

        self.db.query(Activity).delete()
        self.db.commit()
        self.add_pair_runs(6, previous_hr=145, recent_hr=151)
        higher = self.comparison()
        self.assertEqual(higher["median_hr_delta"], 6)
        self.assertIn("høyere", higher["explanation"])

    def test_lower_hr_from_clearly_slower_pace_is_not_matched(self):
        previous_start = self.day - timedelta(days=80)
        recent_start = self.day - timedelta(days=20)
        for index in range(6):
            self.add_run(f"fast-{index}", previous_start + timedelta(days=index), average_speed=3.2, average_heart_rate=155)
            self.add_run(f"slow-{index}", recent_start + timedelta(days=index), average_speed=2.6, average_heart_rate=140)
        self.db.commit()
        payload = self.comparison()
        self.assertEqual(payload["pair_count"], 0)
        self.assertEqual(payload["quality"], "INSUFFICIENT_DATA")
        self.assertFalse(payload["conclude"])

    def test_duration_gap_treadmill_and_intervals_are_excluded(self):
        previous_start = self.day - timedelta(days=80)
        recent_start = self.day - timedelta(days=20)
        self.add_run("short-prev", previous_start, duration=1500, average_speed=3.0, average_heart_rate=150)
        self.add_run("long-recent", recent_start, duration=3000, average_speed=3.0, average_heart_rate=145)
        mill = self.add_run("mill-prev", previous_start + timedelta(days=1), average_speed=3.0, average_heart_rate=150)
        mill.activity_type = self.treadmill
        self.add_run("mill-recent-peer", recent_start + timedelta(days=1), average_speed=3.0, average_heart_rate=145)
        interval = self.add_run(
            "interval-prev",
            previous_start + timedelta(days=2),
            average_speed=3.0,
            average_heart_rate=150,
            activity_name="Intervall 5x1000",
        )
        for lap_no, speed in enumerate((3.6, 2.4, 3.6, 2.4, 3.6, 2.4), start=1):
            self.db.add(ActivityLap(
                activity_id=interval.activity_id,
                lap_number=lap_no,
                duration=180,
                average_speed=speed,
                average_heart_rate=160,
            ))
        self.add_run("interval-peer", recent_start + timedelta(days=2), average_speed=3.0, average_heart_rate=144)
        self.db.commit()
        payload = self.comparison()
        used = {pair["previous_activity_id"] for pair in payload["pairs"]} | {pair["recent_activity_id"] for pair in payload["pairs"]}
        self.assertNotIn("short-prev", used)
        self.assertNotIn("mill-prev", used)
        self.assertNotIn("interval-prev", used)
        self.assertEqual(payload["pair_count"], 0)

    def test_missing_temperature_still_matches_and_extreme_hr_does_not_dominate(self):
        self.add_pair_runs(6, previous_hr=150, recent_hr=145, temperature=None)
        missing = self.comparison()
        self.assertEqual(missing["pair_count"], 6)
        self.assertEqual(missing["median_hr_delta"], -5)
        self.assertIn("missing_context", missing["quality_reasons"])

        outlier = self.db.query(Activity).filter_by(activity_id="recent-0").one()
        outlier.average_heart_rate = 195
        self.db.commit()
        robust = self.comparison()
        self.assertEqual(robust["median_hr_delta"], -5)

    def test_matching_is_unique_deterministic_and_ignores_future(self):
        self.add_pair_runs(4, previous_hr=150, recent_hr=146)
        extra = self.add_run(
            "recent-extra",
            self.day - timedelta(days=10),
            average_heart_rate=146,
            average_speed=3.0,
        )
        self.add_run("future", self.day + timedelta(days=1), average_heart_rate=120, average_speed=3.0)
        self.add_run("as-of", self.day, average_heart_rate=120, average_speed=3.0)
        self.db.commit()
        first = self.comparison()
        used_recent = [pair["recent_activity_id"] for pair in first["pairs"]]
        used_previous = [pair["previous_activity_id"] for pair in first["pairs"]]
        self.assertEqual(len(used_recent), len(set(used_recent)))
        self.assertEqual(len(used_previous), len(set(used_previous)))
        self.assertEqual(first["pair_count"], 4)
        self.assertNotIn("future", used_recent)
        self.assertNotIn("as-of", used_recent)
        self.assertNotIn(extra.activity_id, used_previous)

        activities = self.db.query(Activity).all()
        reversed_payload = compare_hr_at_comparable_speed(list(reversed(activities)), self.day)
        self.assertEqual(
            [(pair["recent_activity_id"], pair["previous_activity_id"]) for pair in first["pairs"]],
            [(pair["recent_activity_id"], pair["previous_activity_id"]) for pair in reversed_payload["pairs"]],
        )

        self.db.query(Activity).delete()
        self.db.commit()
        self.add_pair_runs(2)
        insufficient = self.comparison()
        self.assertEqual(insufficient["quality"], "INSUFFICIENT_DATA")
        self.assertFalse(insufficient["conclude"])

    def test_speed_unit_conversion(self):
        self.assertEqual(round(speed_kmh(2.9166667), 1), 10.5)
        self.assertEqual(format_pace_min_per_km(10.5 / 3.6), "5:43")
        self.assertEqual(format_pace_min_per_km(3.0), "5:33")
