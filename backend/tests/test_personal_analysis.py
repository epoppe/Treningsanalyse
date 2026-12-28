"""Personlige baselines, distanseestimat og rådhistorikk uten fremtidig lekkasje."""

import random
import time
import unittest
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityLap, ActivityType, Base, HRV
from app.services.comparable_session_service import (
    HR_SPEED_MAX_SPEED_DIFF,
    ComparableSessionService,
    _absolute_relative_diff,
    _optimal_hr_speed_pairs,
    _pair_score,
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

    def test_running_baselines_include_treadmill_and_personal_steady_speed(self):
        mill = self.add_run(
            "mill-easy",
            self.day - timedelta(days=2),
            average_speed=2.4,
            average_heart_rate=138,
            running_economy=10.4,
            decoupling_percent=3.2,
        )
        mill.activity_type = self.treadmill
        peer = self.add_run(
            "mill-peer",
            self.day - timedelta(days=4),
            average_speed=2.45,
            average_heart_rate=140,
            running_economy=10.6,
            decoupling_percent=2.8,
        )
        peer.activity_type = self.treadmill
        self.db.commit()
        payload = personal_baselines(self.db, self.day)
        self.assertEqual(payload["metrics"]["hr_at_standardized_speed"]["n"], 2)
        self.assertEqual(payload["metrics"]["running_economy"]["n"], 2)
        self.assertEqual(payload["metrics"]["aerobic_decoupling"]["n"], 2)
        self.assertIsNone(payload["metrics"]["recovery_after_hard_h"])
        self.assertIn("restitusjonstid", payload["missing_reasons"]["recovery_after_hard_h"])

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

    def _session(self, activity_id, *, speed=3.0, duration=3000.0, heart_rate=150.0, **kwargs):
        return {
            "activity_id": activity_id,
            "date": kwargs.get("date", self.day),
            "duration": duration,
            "speed": speed,
            "heart_rate": heart_rate,
            "temperature": kwargs.get("temperature", 12.0),
            "wind_speed": kwargs.get("wind_speed", 2.0),
            "ascent_per_km": kwargs.get("ascent_per_km", 4.0),
            "surface": kwargs.get("surface", "running"),
        }

    def _pair_ids(self, payload):
        return [(pair["recent_activity_id"], pair["previous_activity_id"]) for pair in payload["pairs"]]

    def test_optimal_matching_finds_more_pairs_than_greedy(self):
        previous_start = self.day - timedelta(days=80)
        recent_start = self.day - timedelta(days=20)
        self.add_run("recent-a", recent_start, average_speed=3.00, average_heart_rate=148, duration=3000, temperature=12, total_ascent=40)
        self.add_run("recent-b", recent_start + timedelta(days=1), average_speed=3.05, average_heart_rate=149, duration=3000, temperature=12, total_ascent=40)
        self.add_run("prev-x", previous_start, average_speed=3.00, average_heart_rate=152, duration=3000, temperature=12, total_ascent=40)
        self.add_run("prev-y", previous_start + timedelta(days=1), average_speed=2.95, average_heart_rate=151, duration=3000, temperature=12, total_ascent=40)
        self.db.commit()
        payload = self.comparison()
        self.assertEqual(payload["pair_count"], 2)
        self.assertEqual(self._pair_ids(payload), [("recent-a", "prev-y"), ("recent-b", "prev-x")])

        recent = [
            self._session("recent-a", speed=3.00),
            self._session("recent-b", speed=3.05),
        ]
        previous = [
            self._session("prev-x", speed=3.00),
            self._session("prev-y", speed=2.95),
        ]
        greedy_candidates = []
        for recent_row in recent:
            for previous_row in previous:
                score = _pair_score(recent_row, previous_row, {})
                if score is None:
                    continue
                greedy_candidates.append((-score, recent_row["activity_id"], previous_row["activity_id"]))
        greedy_candidates.sort()
        used_recent = set()
        used_previous = set()
        greedy_pairs = []
        for _score, recent_id, previous_id in greedy_candidates:
            if recent_id in used_recent or previous_id in used_previous:
                continue
            used_recent.add(recent_id)
            used_previous.add(previous_id)
            greedy_pairs.append((recent_id, previous_id))
        self.assertEqual(len(greedy_pairs), 1)
        self.assertEqual(len(_optimal_hr_speed_pairs(recent, previous, {})), 2)

    def test_matching_prefers_higher_total_score_at_same_pair_count(self):
        recent = [
            self._session("recent-1", speed=3.00),
            self._session("recent-2", speed=3.04),
        ]
        previous = [
            self._session("prev-1", speed=3.00),
            self._session("prev-2", speed=3.04),
        ]
        matched = _optimal_hr_speed_pairs(recent, previous, {})
        pairs = [(left["activity_id"], right["activity_id"]) for left, right, _score in matched]
        self.assertEqual(pairs, [("recent-1", "prev-1"), ("recent-2", "prev-2")])
        chosen = sum(score for _left, _right, score in matched)
        crossed = (
            _pair_score(recent[0], previous[1], {})
            + _pair_score(recent[1], previous[0], {})
        )
        self.assertGreater(chosen, crossed)

    def test_identical_candidates_are_deterministic_when_input_is_shuffled(self):
        recent = [self._session(f"recent-{index}") for index in range(4)]
        previous = [self._session(f"prev-{index}") for index in range(4)]
        first = [
            (left["activity_id"], right["activity_id"])
            for left, right, _score in _optimal_hr_speed_pairs(recent, previous, {})
        ]
        rng = random.Random(7)
        shuffled_recent = list(recent)
        shuffled_previous = list(previous)
        rng.shuffle(shuffled_recent)
        rng.shuffle(shuffled_previous)
        second = [
            (left["activity_id"], right["activity_id"])
            for left, right, _score in _optimal_hr_speed_pairs(shuffled_recent, shuffled_previous, {})
        ]
        self.assertEqual(first, second)
        self.assertEqual(len(first), 4)
        self.assertEqual(len({item[0] for item in first}), 4)
        self.assertEqual(len({item[1] for item in first}), 4)

    def test_heart_rate_does_not_change_selected_pairs(self):
        previous_start = self.day - timedelta(days=80)
        recent_start = self.day - timedelta(days=20)
        self.add_run("recent-a", recent_start, average_speed=3.00, average_heart_rate=148, duration=3000, temperature=12, total_ascent=40)
        self.add_run("recent-b", recent_start + timedelta(days=1), average_speed=3.05, average_heart_rate=160, duration=3000, temperature=12, total_ascent=40)
        self.add_run("prev-x", previous_start, average_speed=3.00, average_heart_rate=152, duration=3000, temperature=12, total_ascent=40)
        self.add_run("prev-y", previous_start + timedelta(days=1), average_speed=2.95, average_heart_rate=141, duration=3000, temperature=12, total_ascent=40)
        self.db.commit()
        before = self._pair_ids(self.comparison())
        for activity_id in ("recent-a", "recent-b", "prev-x", "prev-y"):
            row = self.db.query(Activity).filter_by(activity_id=activity_id).one()
            row.average_heart_rate = 170 if activity_id.startswith("recent") else 155
        self.db.commit()
        after = self._pair_ids(self.comparison())
        self.assertEqual(before, after)
        self.assertEqual(before, [("recent-a", "prev-y"), ("recent-b", "prev-x")])

    def test_speed_limit_boundary_is_inclusive(self):
        previous_speed = 3.0
        slower_at_limit = previous_speed * (1.0 - HR_SPEED_MAX_SPEED_DIFF)
        faster_at_limit = previous_speed / (1.0 - HR_SPEED_MAX_SPEED_DIFF)
        self.assertAlmostEqual(_absolute_relative_diff(slower_at_limit, previous_speed), HR_SPEED_MAX_SPEED_DIFF, places=12)
        self.assertAlmostEqual(_absolute_relative_diff(faster_at_limit, previous_speed), HR_SPEED_MAX_SPEED_DIFF, places=12)

        previous = self._session("prev", speed=previous_speed)
        self.assertIsNotNone(_pair_score(self._session("under", speed=slower_at_limit + 1e-6), previous, {}))
        self.assertIsNotNone(_pair_score(self._session("at", speed=slower_at_limit), previous, {}))
        self.assertIsNone(_pair_score(self._session("over", speed=slower_at_limit - 1e-4), previous, {}))
        self.assertIsNotNone(_pair_score(self._session("under-fast", speed=faster_at_limit - 1e-6), previous, {}))
        self.assertIsNotNone(_pair_score(self._session("at-fast", speed=faster_at_limit), previous, {}))
        self.assertIsNone(_pair_score(self._session("over-fast", speed=faster_at_limit + 1e-4), previous, {}))

        closer = _pair_score(self._session("close", speed=3.00), previous, {})
        farther = _pair_score(self._session("far", speed=3.04), previous, {})
        self.assertGreater(closer, farther)
        shorter = _pair_score(self._session("dur-close", duration=3000), self._session("dur-prev", duration=3000), {})
        longer_gap = _pair_score(self._session("dur-far", duration=3300), self._session("dur-prev", duration=3000), {})
        self.assertGreater(shorter, longer_gap)

    def test_same_activity_is_never_reused(self):
        recent = [
            self._session("recent-a", speed=3.00),
            self._session("recent-b", speed=3.01),
            self._session("recent-c", speed=3.02),
        ]
        previous = [
            self._session("prev-x", speed=3.00),
            self._session("prev-y", speed=3.01),
        ]
        matched = _optimal_hr_speed_pairs(recent, previous, {})
        recent_ids = [left["activity_id"] for left, _right, _score in matched]
        previous_ids = [right["activity_id"] for _left, right, _score in matched]
        self.assertEqual(len(matched), 2)
        self.assertEqual(len(recent_ids), len(set(recent_ids)))
        self.assertEqual(len(previous_ids), len(set(previous_ids)))

    def _brute_force_optimum(self, recent, previous, routes):
        recent_rows = list(recent)
        previous_rows = list(previous)
        best_count = -1
        best_score = float("-inf")

        def search(index, used, count, total):
            nonlocal best_count, best_score
            if index == len(recent_rows):
                if count > best_count or (count == best_count and total > best_score + 1e-12):
                    best_count = count
                    best_score = total
                return
            search(index + 1, used, count, total)
            recent_row = recent_rows[index]
            for prev_index, previous_row in enumerate(previous_rows):
                if prev_index in used:
                    continue
                score = _pair_score(recent_row, previous_row, routes)
                if score is None:
                    continue
                used.add(prev_index)
                search(index + 1, used, count + 1, total + score)
                used.remove(prev_index)

        search(0, set(), 0, 0.0)
        return best_count, best_score

    def test_small_datasets_match_brute_force_optimum(self):
        rng = random.Random(42)
        for size in (0, 1, 3, 5):
            recent = [
                self._session(
                    f"recent-{index}",
                    speed=3.0 + rng.uniform(-0.04, 0.04),
                    duration=3000 + rng.uniform(-200, 200),
                    temperature=12 + rng.uniform(-3, 3),
                )
                for index in range(size)
            ]
            previous = [
                self._session(
                    f"prev-{index}",
                    speed=3.0 + rng.uniform(-0.04, 0.04),
                    duration=3000 + rng.uniform(-200, 200),
                    temperature=12 + rng.uniform(-3, 3),
                )
                for index in range(size + 1)
            ]
            matched = _optimal_hr_speed_pairs(recent, previous, {})
            count, total = self._brute_force_optimum(recent, previous, {})
            self.assertEqual(len(matched), count)
            self.assertAlmostEqual(sum(score for _left, _right, score in matched), total, places=9)

        crafted_recent = [
            self._session("recent-a", speed=3.00),
            self._session("recent-b", speed=3.05),
        ]
        crafted_previous = [
            self._session("prev-x", speed=3.00),
            self._session("prev-y", speed=2.95),
        ]
        matched = _optimal_hr_speed_pairs(crafted_recent, crafted_previous, {})
        count, total = self._brute_force_optimum(crafted_recent, crafted_previous, {})
        self.assertEqual(len(matched), 2)
        self.assertEqual(count, 2)
        self.assertAlmostEqual(sum(score for _left, _right, score in matched), total, places=9)

    def test_empty_and_unequal_periods(self):
        self.assertEqual(_optimal_hr_speed_pairs([], [], {}), [])
        self.assertEqual(_optimal_hr_speed_pairs([self._session("recent-a")], [], {}), [])
        self.assertEqual(_optimal_hr_speed_pairs([], [self._session("prev-x")], {}), [])
        recent = [self._session(f"recent-{index}", speed=3.0) for index in range(2)]
        previous = [self._session(f"prev-{index}", speed=3.0) for index in range(7)]
        matched = _optimal_hr_speed_pairs(recent, previous, {})
        self.assertEqual(len(matched), 2)
        self.assertEqual(len({right["activity_id"] for _left, right, _score in matched}), 2)

        payload = self.comparison()
        self.assertEqual(payload["pair_count"], 0)
        self.assertEqual(payload["pairs"], [])
        self.assertEqual(payload["quality"], "INSUFFICIENT_DATA")

        previous_start = self.day - timedelta(days=80)
        recent_start = self.day - timedelta(days=20)
        for index in range(5):
            self.add_run(
                f"prev-many-{index}",
                previous_start + timedelta(days=index),
                average_speed=3.0,
                average_heart_rate=150,
                duration=3000,
                temperature=12,
                total_ascent=40,
            )
        self.add_run("recent-one", recent_start, average_speed=3.0, average_heart_rate=146, duration=3000, temperature=12, total_ascent=40)
        self.db.commit()
        unequal = self.comparison()
        self.assertEqual(unequal["pair_count"], 1)
        self.assertEqual(len({pair["previous_activity_id"] for pair in unequal["pairs"]}), 1)

    def test_matching_runtime_on_synthetic_periods(self):
        timings = {}
        for size in (20, 50, 100):
            recent = [self._session(f"recent-{index:03d}", speed=3.0 + (index % 5) * 0.005) for index in range(size)]
            previous = [self._session(f"prev-{index:03d}", speed=3.0 + (index % 5) * 0.005) for index in range(size)]
            started = time.perf_counter()
            matched = _optimal_hr_speed_pairs(recent, previous, {})
            timings[size] = time.perf_counter() - started
            self.assertEqual(len(matched), size)
        print(f"hr-speed matching runtime seconds: {timings}")
        self.assertLess(timings[100], 5.0)
