"""Sammenheng mellom søvnvarighet og observert løpsfart ved samme puls."""

from __future__ import annotations

import math
import unittest
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, Sleep, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.services.segment_speed_at_hr_service import load_speed_observations, segment_speed_at_hr
from app.services.cumulative_sleep_deviation import deviation_group, index_sleep_nights
from app.services.sleep_speed_response_service import (
    match_sleep_for_activity,
    sleep_group,
    sleep_hours,
    sleep_speed_response,
)
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from tests.sqlite_test_utils import make_memory_engine


AS_OF = date(2026, 12, 20)
OSLO = ZoneInfo("Europe/Oslo")


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


def _utc(local: datetime) -> datetime:
    return local.astimezone(timezone.utc).replace(tzinfo=None)


class SleepSpeedResponseTests(unittest.TestCase):
    def setUp(self):
        engine = make_memory_engine()
        self.addCleanup(engine.dispose)
        self.engine = engine
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.running = ActivityType(type_key="running", type_name="Running")
        self.db.add(self.running)
        self.db.commit()
        self.hash = parameter_hash()

    def add_run(self, activity_id, start, *, local_day=None, duration=3000, temperature=8.0, speed=12.0, hr=150.0):
        day = local_day or start.date()
        self.db.add(
            Activity(
                activity_id=str(activity_id),
                activity_name=str(activity_id),
                start_time=start,
                local_start_date=day,
                activity_type=self.running,
                duration=duration,
                distance=10000,
                temperature=temperature,
                weather_source="met_frost",
            )
        )
        self.db.flush()
        self.db.add(
            SteadyRunningSegmentState(
                activity_id=str(activity_id),
                algorithm_version=ALGORITHM_VERSION,
                source_hash="source",
                parameter_hash=self.hash,
                status="CALCULATED",
                segment_count=1,
            )
        )
        self.db.add(
            SteadyRunningSegmentRecord(
                activity_id=str(activity_id),
                segment_index=0,
                start_timestamp="t0",
                end_timestamp="t1",
                start_offset_seconds=0,
                end_offset_seconds=300,
                duration_seconds=300,
                mean_speed_mps=_speed_mps(speed),
                mean_heart_rate=hr,
                mean_grade_pct=0.2,
                heart_rate_coverage_pct=98,
                speed_coverage_pct=99,
                grade_unknown=False,
                mean_temperature=temperature,
                heart_rate_drift_bpm=1.0,
                algorithm_version=ALGORITHM_VERSION,
            )
        )

    def add_sleep(self, sleep_date, *, wake, bedtime=None, hours=7.0, seconds=None):
        self.db.add(
            Sleep(
                sleep_date=sleep_date,
                bedtime=bedtime,
                wake_time=wake,
                total_sleep_time=seconds if seconds is not None else (None if hours is None else hours * 3600.0),
            )
        )

    def seed_series(self, count, *, hours_for, speed_for, start=date(2026, 6, 1), step=3, temperature=8.0, prefix="run"):
        for index in range(count):
            day = start + timedelta(days=index * step)
            wake = datetime.combine(day, datetime.min.time()).replace(hour=6)
            bedtime = wake - timedelta(hours=8)
            start_time = datetime.combine(day, datetime.min.time()).replace(hour=8)
            self.add_sleep(day, wake=wake, bedtime=bedtime, hours=hours_for(index))
            self.add_run(
                f"{prefix}-{index}",
                start_time,
                local_day=day,
                speed=speed_for(index),
                temperature=temperature,
            )
        self.db.commit()

    def payload(self, months=12):
        return sleep_speed_response(self.db, AS_OF, months, 150)

    def add_night(self, day, hours):
        wake = datetime.combine(day, datetime.min.time()).replace(hour=6)
        self.add_sleep(day, wake=wake, bedtime=wake - timedelta(hours=8), hours=hours)

    def seed_three_night_history(self, wake_day, *, night_hours, baseline_hours=7.0, baseline_nights=28):
        for offset in range(3):
            self.add_night(wake_day - timedelta(days=offset), night_hours[offset])
        for offset in range(3, 3 + baseline_nights):
            self.add_night(wake_day - timedelta(days=offset), baseline_hours)

    def test_matches_previous_night_and_converts_seconds(self):
        day = date(2026, 6, 10)
        self.add_sleep(day, wake=datetime(2026, 6, 10, 6, 0), bedtime=datetime(2026, 6, 9, 22, 30), seconds=7.5 * 3600)
        self.add_run("morning", datetime(2026, 6, 10, 8, 0), local_day=day, speed=12.0)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 1)
        self.assertAlmostEqual(result["coverage"]["median_sleep_hours"], 7.5)
        self.assertEqual(sleep_hours(7.5 * 3600)[0], 7.5)

    def test_sleep_crossing_midnight_morning_and_afternoon(self):
        day = date(2026, 6, 11)
        self.add_sleep(
            day,
            wake=datetime(2026, 6, 11, 6, 30),
            bedtime=datetime(2026, 6, 10, 23, 10),
            hours=7.0,
        )
        self.add_run("morning", datetime(2026, 6, 11, 7, 30), local_day=day, speed=11.5)
        self.add_run("afternoon", datetime(2026, 6, 11, 16, 0), local_day=day, speed=12.5)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["matched_sleep_count"], 2)
        self.assertEqual(result["coverage"]["valid_observation_count"], 1)
        self.assertEqual(result["coverage"]["exclusion_counts"]["MULTIPLE_ACTIVITIES_AFTER_SAME_SLEEP"], 1)
        self.assertAlmostEqual(result["coverage"]["median_sleep_hours"], 7.0)

    def test_wake_after_start_and_more_than_24_hours(self):
        self.add_sleep(date(2026, 6, 12), wake=datetime(2026, 6, 12, 9, 0), bedtime=datetime(2026, 6, 12, 1, 0), hours=7.0)
        self.add_run("early", datetime(2026, 6, 12, 8, 0), local_day=date(2026, 6, 12))
        self.add_sleep(date(2026, 6, 13), wake=datetime(2026, 6, 13, 6, 0), bedtime=datetime(2026, 6, 12, 22, 0), hours=7.0)
        self.add_run("late", datetime(2026, 6, 14, 8, 0), local_day=date(2026, 6, 14))
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 0)
        self.assertEqual(result["coverage"]["exclusion_counts"]["WAKE_AFTER_ACTIVITY_START"], 1)
        self.assertEqual(result["coverage"]["exclusion_counts"]["SLEEP_MATCH_OUTSIDE_24H"], 1)

    def test_dst_transition_uses_utc_instants(self):
        wake = _utc(datetime(2026, 3, 29, 7, 0, tzinfo=OSLO))
        start = _utc(datetime(2026, 3, 29, 9, 0, tzinfo=OSLO))
        bedtime = _utc(datetime(2026, 3, 28, 23, 0, tzinfo=OSLO))
        self.add_sleep(date(2026, 3, 29), wake=wake, bedtime=bedtime, hours=7.0)
        self.add_run("dst", start, local_day=date(2026, 3, 29), speed=12.2)
        winter_wake = _utc(datetime(2026, 10, 25, 7, 0, tzinfo=OSLO))
        winter_start = _utc(datetime(2026, 10, 25, 10, 0, tzinfo=OSLO))
        self.add_sleep(date(2026, 10, 25), wake=winter_wake, bedtime=_utc(datetime(2026, 10, 24, 23, 0, tzinfo=OSLO)), hours=7.2)
        self.add_run("winter", winter_start, local_day=date(2026, 10, 25), speed=12.0)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 2)

    def test_missing_wake_time_is_date_only_and_excluded(self):
        day = date(2026, 6, 15)
        self.add_sleep(day, wake=None, bedtime=None, hours=7.5)
        self.add_run("date-only", datetime(2026, 6, 15, 8, 0), local_day=day)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 0)
        self.assertEqual(result["coverage"]["exclusion_counts"]["DATE_ONLY_SLEEP_MATCH"], 1)
        self.assertEqual(result["coverage"]["exclusion_counts"]["UNCERTAIN_TIME_MATCH"], 1)
        matched = match_sleep_for_activity(
            datetime(2026, 6, 15, 8, 0, tzinfo=timezone.utc),
            day,
            [{"id": 1, "sleep_date": day, "wake_time": None, "bedtime": None, "total_sleep_time": 27000, "invalid_timestamp": False, "conflicting": False, "date_only": True}],
        )
        self.assertEqual(matched["reason"], "DATE_ONLY_SLEEP_MATCH")

    def test_invalid_sleep_values(self):
        cases = [
            ("none", None, "MISSING_SLEEP_DURATION"),
            ("nan", math.nan, "INVALID_SLEEP_DURATION"),
            ("inf", math.inf, "INVALID_SLEEP_DURATION"),
            ("neg", -10, "INVALID_SLEEP_DURATION"),
            ("zero", 0, "ZERO_SLEEP_DURATION"),
            ("short", 1.5 * 3600, "SLEEP_DURATION_OUT_OF_RANGE"),
            ("long", 15 * 3600, "SLEEP_DURATION_OUT_OF_RANGE"),
        ]
        for index, (name, seconds, _reason) in enumerate(cases):
            day = date(2026, 7, 1) + timedelta(days=index)
            self.add_sleep(day, wake=datetime.combine(day, datetime.min.time()).replace(hour=6), hours=None, seconds=seconds)
            self.add_run(name, datetime.combine(day, datetime.min.time()).replace(hour=8), local_day=day)
        conflict_day = date(2026, 7, 10)
        self.add_sleep(
            conflict_day,
            wake=datetime(2026, 7, 10, 6, 0),
            bedtime=datetime(2026, 7, 10, 7, 0),
            hours=7.0,
        )
        self.add_run("conflict", datetime(2026, 7, 10, 8, 0), local_day=conflict_day)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 0)
        counts = result["coverage"]["exclusion_counts"]
        # SQLite lagrer NaN som NULL, så databasen rapporterer manglende varighet.
        self.assertEqual(sleep_hours(math.nan), (None, "INVALID_SLEEP_DURATION"))
        self.assertEqual(sleep_hours(math.inf), (None, "INVALID_SLEEP_DURATION"))
        self.assertEqual(counts["MISSING_SLEEP_DURATION"], 2)
        self.assertEqual(counts["INVALID_SLEEP_DURATION"], 2)
        self.assertEqual(counts["ZERO_SLEEP_DURATION"], 1)
        self.assertEqual(counts["SLEEP_DURATION_OUT_OF_RANGE"], 2)
        self.assertEqual(counts["CONFLICTING_SLEEP_TIMES"], 1)

    def test_twenty_nine_and_thirty_observations(self):
        self.seed_series(29, hours_for=lambda index: 6.0 + (index % 5) * 0.4, speed_for=lambda index: 11.0 + index * 0.05)
        short = self.payload()
        self.assertIsNone(short["correlation"]["spearman_rho"])
        self.assertIn("INSUFFICIENT_OBSERVATIONS", short["correlation"]["quality_reasons"])
        self.assertEqual(short["coverage"]["valid_observation_count"], 29)

        day = date(2026, 6, 1) + timedelta(days=29 * 3)
        wake = datetime.combine(day, datetime.min.time()).replace(hour=6)
        self.add_sleep(day, wake=wake, bedtime=wake - timedelta(hours=8), hours=6.0 + (29 % 5) * 0.4)
        self.add_run("run-29", datetime.combine(day, datetime.min.time()).replace(hour=8), local_day=day, speed=11.0 + 29 * 0.05)
        self.db.commit()
        full = self.payload()
        self.assertEqual(full["coverage"]["valid_observation_count"], 30)
        self.assertNotIn("INSUFFICIENT_OBSERVATIONS", full["correlation"]["quality_reasons"])
        self.assertIsNotNone(full["correlation"]["spearman_rho"])

    def test_insufficient_sleep_variation_and_identical_speed(self):
        self.seed_series(30, hours_for=lambda _index: 7.0, speed_for=lambda index: 11.0 + index * 0.02)
        flat_sleep = self.payload()
        self.assertIsNone(flat_sleep["correlation"]["spearman_rho"])
        self.assertIn("INSUFFICIENT_SLEEP_VARIATION", flat_sleep["correlation"]["quality_reasons"])

        self.db.query(Sleep).delete()
        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_series(30, hours_for=lambda index: 6.0 + (index % 6) * 0.4, speed_for=lambda _index: 12.0)
        flat_speed = self.payload()
        self.assertIsNone(flat_speed["correlation"]["spearman_rho"])
        self.assertIn("NO_SPEED_VARIATION", flat_speed["correlation"]["quality_reasons"])

    def test_positive_and_negative_synthetic_correlation(self):
        self.seed_series(30, hours_for=lambda index: 5.5 + index * 0.08, speed_for=lambda index: 10.5 + index * 0.05)
        positive = self.payload()
        self.assertGreater(positive["correlation"]["spearman_rho"], 0.9)
        self.assertEqual(positive["status"], "VALID")

        self.db.query(Sleep).delete()
        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_series(30, hours_for=lambda index: 5.5 + index * 0.08, speed_for=lambda index: 13.5 - index * 0.05)
        negative = self.payload()
        self.assertLess(negative["correlation"]["spearman_rho"], -0.9)

    def test_group_boundaries(self):
        self.assertEqual(sleep_group(6.49), "SHORT")
        self.assertEqual(sleep_group(6.5), "INTERMEDIATE")
        self.assertEqual(sleep_group(7.49), "INTERMEDIATE")
        self.assertEqual(sleep_group(7.5), "LONG")
        days = [date(2026, 8, 1), date(2026, 8, 2), date(2026, 8, 3)]
        hours = [6.49, 6.5, 7.5]
        for day, value in zip(days, hours):
            wake = datetime.combine(day, datetime.min.time()).replace(hour=6)
            self.add_sleep(day, wake=wake, bedtime=wake - timedelta(hours=8), hours=value)
            self.add_run(f"g-{value}", datetime.combine(day, datetime.min.time()).replace(hour=8), local_day=day, speed=12.0)
        self.db.commit()
        groups = {item["group"]: item["activity_count"] for item in self.payload()["sleep_groups"]}
        self.assertEqual(groups["SHORT"], 1)
        self.assertEqual(groups["INTERMEDIATE"], 1)
        self.assertEqual(groups["LONG"], 1)
        short = next(item for item in self.payload()["sleep_groups"] if item["group"] == "SHORT")
        self.assertIsNone(short["median_speed_kmh"])
        self.assertIsNone(short["q1_speed_kmh"])

    def test_missing_temperature_is_reported(self):
        day = date(2026, 6, 18)
        self.add_sleep(day, wake=datetime(2026, 6, 18, 6, 0), bedtime=datetime(2026, 6, 17, 22, 0), hours=7.0)
        self.add_run("no-temp", datetime(2026, 6, 18, 8, 0), local_day=day, temperature=None)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 1)
        self.assertIn("MISSING_TEMPERATURE", result["quality_reasons"])
        group = next(item for item in result["sleep_groups"] if item["activity_count"] == 1)
        self.assertEqual(group["temperature_coverage_pct"], 0.0)

    def test_existing_speed_at_150_is_unchanged(self):
        self.seed_series(4, hours_for=lambda _index: 7.0, speed_for=lambda _index: 12.0)
        before = segment_speed_at_hr(self.db, AS_OF, 12)
        observations = load_speed_observations(self.db, AS_OF, date(2025, 12, 20), date(2026, 12, 19))
        sleep_speed_response(self.db, AS_OF, 12, 150)
        after = segment_speed_at_hr(self.db, AS_OF, 12)
        self.assertEqual(before, after)
        speeds = [row["speed_kmh"] for row in observations["observations"] if row["target_hr_bpm"] == 150.0]
        self.assertTrue(speeds)
        self.assertTrue(all(abs(speed - 12.0) < 1e-9 for speed in speeds))

    def test_query_count_does_not_grow_with_activities(self):
        self.seed_series(6, hours_for=lambda index: 6.5 + index * 0.2, speed_for=lambda index: 11.5 + index * 0.1)
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        sleep_speed_response(self.db, AS_OF, 12, 150)
        short = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        statements.clear()
        self.seed_series(
            6,
            hours_for=lambda index: 7.0 + index * 0.1,
            speed_for=lambda index: 12.0 + index * 0.05,
            start=date(2026, 8, 1),
            prefix="extra",
        )
        statements.clear()
        before_changes = self.db.connection().connection.total_changes
        sleep_speed_response(self.db, AS_OF, 12, 150)
        long = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(self.db.connection().connection.total_changes, before_changes)
        self.assertEqual(short, long)

    def test_future_and_incomplete_activities_are_excluded(self):
        self.add_sleep(AS_OF, wake=datetime(2026, 12, 20, 6, 0), bedtime=datetime(2026, 12, 19, 22, 0), hours=7.0)
        self.add_run("today", datetime(2026, 12, 20, 8, 0), local_day=AS_OF)
        day = date(2026, 6, 19)
        self.add_sleep(day, wake=datetime(2026, 6, 19, 6, 0), bedtime=datetime(2026, 6, 18, 22, 0), hours=7.0)
        self.add_run("incomplete", datetime(2026, 6, 19, 8, 0), local_day=day, duration=0)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["eligible_activity_count"], 0)
        self.assertEqual(result["coverage"]["exclusion_counts"].get("INCOMPLETE_ACTIVITY"), 1)

    def test_api_defaults_and_validation(self):
        self.seed_series(3, hours_for=lambda _index: 7.0, speed_for=lambda _index: 12.0)
        from app.dependencies import get_db
        from app.main import app

        def _db():
            yield self.db

        app.dependency_overrides[get_db] = _db
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)
        response = client.get("/api/analysis/personal/sleep-speed-response", params={"as_of_date": AS_OF.isoformat()})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["target_hr_bpm"], 150.0)
        self.assertEqual(body["analysis_period"]["months"], 12)
        for key in (
            "status",
            "coverage",
            "correlation",
            "sleep_groups",
            "quality_reasons",
            "limitations",
            "parameters",
            "calculation_seconds",
        ):
            self.assertIn(key, body)
        self.assertNotIn("sleep_series", body)
        self.assertIn("cumulative_sleep_response", body)
        bad = client.get("/api/analysis/personal/sleep-speed-response", params={"target_hr_bpm": 155, "as_of_date": AS_OF.isoformat()})
        self.assertEqual(bad.status_code, 400)

    def test_three_night_deviation_uses_personal_baseline(self):
        wake_day = date(2026, 6, 20)
        self.seed_three_night_history(wake_day, night_hours=(6.0, 6.0, 6.0))
        self.add_run("three", datetime(2026, 6, 20, 8, 0), local_day=wake_day, speed=12.0)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 1)
        cumulative = result["cumulative_sleep_response"]
        self.assertEqual(cumulative["coverage"]["valid_observation_count"], 1)
        self.assertEqual(cumulative["coverage"]["complete_three_night_count"], 1)
        self.assertAlmostEqual(cumulative["sleep_groups"][0]["activity_count"] + cumulative["sleep_groups"][1]["activity_count"] + cumulative["sleep_groups"][2]["activity_count"], 1)
        self.assertEqual(deviation_group(-1.5), "NEAR_USUAL")
        self.assertEqual(deviation_group(-1.51), "BELOW_USUAL")
        self.assertEqual(deviation_group(1.5), "NEAR_USUAL")
        self.assertEqual(deviation_group(1.51), "ABOVE_USUAL")
        below = next(item for item in cumulative["sleep_groups"] if item["group"] == "BELOW_USUAL")
        self.assertEqual(below["activity_count"], 1)
        self.assertIsNone(below["median_sleep_deviation_3d_hours"])

    def test_missing_earlier_night_is_not_replaced(self):
        wake_day = date(2026, 6, 21)
        self.add_night(wake_day, 7.0)
        self.add_night(wake_day - timedelta(days=2), 7.0)
        for offset in range(3, 31):
            self.add_night(wake_day - timedelta(days=offset), 7.0)
        self.add_run("missing-night", datetime(2026, 6, 21, 8, 0), local_day=wake_day, speed=12.0)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 1)
        cumulative = result["cumulative_sleep_response"]
        self.assertEqual(cumulative["coverage"]["valid_observation_count"], 0)
        self.assertEqual(cumulative["coverage"]["exclusion_counts"]["MISSING_EARLIER_NIGHTS"], 1)
        self.assertIsNone(cumulative["correlation"]["spearman_rho"])

    def test_baseline_requires_twenty_one_nights_and_excludes_current_window(self):
        wake_day = date(2026, 7, 20)
        self.seed_three_night_history(wake_day, night_hours=(4.0, 4.0, 4.0), baseline_hours=7.0, baseline_nights=20)
        self.add_run("short-baseline", datetime(2026, 7, 20, 8, 0), local_day=wake_day, speed=12.0)
        self.db.commit()
        short = self.payload()["cumulative_sleep_response"]
        self.assertEqual(short["coverage"]["complete_three_night_count"], 1)
        self.assertEqual(short["coverage"]["valid_observation_count"], 0)
        self.assertEqual(short["coverage"]["exclusion_counts"]["INSUFFICIENT_BASELINE_HISTORY"], 1)

        self.db.query(Sleep).delete()
        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed_three_night_history(wake_day, night_hours=(4.0, 4.0, 4.0), baseline_hours=7.0, baseline_nights=21)
        self.add_night(wake_day + timedelta(days=1), 12.0)
        self.add_run("enough-baseline", datetime(2026, 7, 20, 8, 0), local_day=wake_day, speed=12.0)
        self.db.commit()
        full = self.payload()["cumulative_sleep_response"]
        self.assertEqual(full["coverage"]["valid_observation_count"], 1)
        self.assertEqual(full["sleep_groups"][0]["group"], "BELOW_USUAL")
        self.assertEqual(full["sleep_groups"][0]["activity_count"], 1)

    def test_date_only_night_does_not_establish_wake_date(self):
        wake_day = date(2026, 8, 10)
        self.add_night(wake_day, 7.0)
        self.add_sleep(wake_day - timedelta(days=1), wake=None, bedtime=None, hours=7.0)
        self.add_night(wake_day - timedelta(days=2), 7.0)
        for offset in range(3, 31):
            self.add_night(wake_day - timedelta(days=offset), 7.0)
        self.add_run("date-only-earlier", datetime(2026, 8, 10, 8, 0), local_day=wake_day, speed=12.0)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 1)
        cumulative = result["cumulative_sleep_response"]
        self.assertEqual(cumulative["coverage"]["valid_observation_count"], 0)
        self.assertEqual(cumulative["coverage"]["exclusion_counts"]["MISSING_EARLIER_NIGHTS"], 1)

    def test_one_run_per_wake_date_and_last_night_result_stays(self):
        wake_day = date(2026, 8, 12)
        self.seed_three_night_history(wake_day, night_hours=(7.0, 7.0, 7.0))
        self.add_run("morning", datetime(2026, 8, 12, 8, 0), local_day=wake_day, speed=11.5)
        self.add_run("afternoon", datetime(2026, 8, 12, 16, 0), local_day=wake_day, speed=12.5)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 1)
        self.assertEqual(result["coverage"]["exclusion_counts"]["MULTIPLE_ACTIVITIES_AFTER_SAME_SLEEP"], 1)
        cumulative = result["cumulative_sleep_response"]
        self.assertEqual(cumulative["coverage"]["matched_last_night_count"], 2)
        self.assertEqual(cumulative["coverage"]["valid_observation_count"], 1)
        self.assertEqual(cumulative["coverage"]["exclusion_counts"]["MULTIPLE_ACTIVITIES_ON_SAME_WAKE_DATE"], 1)

    def test_distinct_sleep_periods_on_same_wake_date_conflict(self):
        wake_day = date(2026, 9, 8)
        self.seed_three_night_history(wake_day, night_hours=(7.0, 7.0, 7.0))
        evening_wake = datetime(2026, 9, 8, 18, 0)
        self.add_sleep(wake_day + timedelta(days=1), wake=evening_wake, bedtime=evening_wake - timedelta(hours=7), hours=7.0)
        self.add_run("split-night", datetime(2026, 9, 8, 20, 0), local_day=wake_day, speed=12.0)
        self.db.commit()
        cumulative = self.payload()["cumulative_sleep_response"]
        self.assertEqual(cumulative["coverage"]["valid_observation_count"], 0)
        self.assertEqual(cumulative["coverage"]["exclusion_counts"]["CONFLICTING_SLEEP_RECORDS"], 1)

    def test_identical_sleep_rows_count_as_one_night(self):
        wake = datetime(2026, 9, 9, 6, 0, tzinfo=timezone.utc)
        bedtime = wake - timedelta(hours=8)
        nights = index_sleep_nights(
            [
                {
                    "wake_time": wake,
                    "bedtime": bedtime,
                    "total_sleep_time": 7.0 * 3600,
                    "date_only": False,
                    "invalid_timestamp": False,
                    "conflicting": False,
                },
                {
                    "wake_time": wake,
                    "bedtime": bedtime,
                    "total_sleep_time": 7.0 * 3600,
                    "date_only": False,
                    "invalid_timestamp": False,
                    "conflicting": False,
                },
            ]
        )
        night = nights[date(2026, 9, 9)]
        self.assertEqual(night["hours"], 7.0)
        self.assertIsNone(night["reason"])
        self.assertEqual(night["duplicate_count"], 2)

    def test_older_sleep_outside_last_night_window_does_not_change_single_night(self):
        day = date(2026, 6, 10)
        self.add_sleep(day, wake=datetime(2026, 6, 10, 6, 0), bedtime=datetime(2026, 6, 9, 22, 0), hours=7.0)
        self.add_run("current", datetime(2026, 6, 10, 8, 0), local_day=day, speed=12.0)
        old = date(2025, 12, 1)
        self.add_sleep(old, wake=datetime(2025, 12, 1, 6, 0), bedtime=datetime(2025, 12, 1, 7, 0), hours=7.0)
        self.db.commit()
        result = self.payload()
        self.assertEqual(result["coverage"]["valid_observation_count"], 1)
        self.assertAlmostEqual(result["coverage"]["median_sleep_hours"], 7.0)
        self.assertNotIn("CONFLICTING_SLEEP_TIMES", result["coverage"]["exclusion_counts"])

    def test_cumulative_correlation_and_query_count(self):
        start = date(2026, 3, 1)
        last = start + timedelta(days=29 * 3)
        day = start - timedelta(days=30)
        while day <= last:
            hours = 5.5 if ((day - start).days // 6) % 2 == 0 else 8.2
            self.add_night(day, hours)
            day += timedelta(days=1)
        for index in range(30):
            run_day = start + timedelta(days=index * 3)
            self.add_run(
                f"cum-{index}",
                datetime.combine(run_day, datetime.min.time()).replace(hour=8),
                local_day=run_day,
                speed=11.0 + index * 0.04,
            )
        self.db.commit()
        result = self.payload()
        cumulative = result["cumulative_sleep_response"]
        self.assertGreaterEqual(cumulative["coverage"]["valid_observation_count"], 30)
        self.assertIsNotNone(cumulative["correlation"]["spearman_rho"])
        self.assertEqual(result["coverage"]["valid_observation_count"], 30)

        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        sleep_speed_response(self.db, AS_OF, 12, 150)
        short = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        statements.clear()
        extra_day = last + timedelta(days=3)
        self.add_night(extra_day, 7.0)
        self.add_run("cum-extra", datetime.combine(extra_day, datetime.min.time()).replace(hour=8), local_day=extra_day, speed=12.2)
        self.db.commit()
        statements.clear()
        sleep_speed_response(self.db, AS_OF, 12, 150)
        long = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(short, long)


if __name__ == "__main__":
    unittest.main()
