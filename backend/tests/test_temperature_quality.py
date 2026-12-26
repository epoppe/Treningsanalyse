"""Temperaturkvalitet for puls ved standardisert løpsfart."""

from __future__ import annotations

import math
import unittest
from datetime import date, datetime, timedelta

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import Activity, ActivityType, Base, SteadyRunningSegmentRecord, SteadyRunningSegmentState
from app.services.segment_hr_history_service import segment_hr_history
from app.services.segment_hr_trend_service import load_segment_observations, segment_hr_trend
from app.services.steady_running_segment_service import ALGORITHM_VERSION
from app.services.steady_running_segment_store import parameter_hash
from app.services.temperature_quality import (
    assess_temperature,
    compare_temperature_periods,
    finite_temperature,
    summarize_temperature,
)
from tests.sqlite_test_utils import make_memory_engine


DAY = date(2026, 6, 20)


def _speed_mps(kmh: float) -> float:
    return kmh / 3.6


class TemperatureQualityTests(unittest.TestCase):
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

    def add_run(self, key, day, *, temperature=None, weather_condition=None, weather_source=None):
        self.db.add(
            Activity(
                activity_id=str(key),
                activity_name=str(key),
                start_time=datetime.combine(day, datetime.min.time()).replace(hour=8),
                local_start_date=day,
                activity_type=self.running,
                duration=3000,
                distance=10000,
                temperature=temperature,
                weather_condition=weather_condition,
                weather_source=weather_source,
            )
        )
        self.db.flush()

    def add_state(self, activity_id):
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

    def add_segment(self, activity_id, index, **kwargs):
        self.db.add(
            SteadyRunningSegmentRecord(
                activity_id=str(activity_id),
                segment_index=index,
                start_timestamp="t0",
                end_timestamp="t1",
                start_offset_seconds=0,
                end_offset_seconds=300,
                duration_seconds=300,
                mean_speed_mps=_speed_mps(12.0),
                mean_heart_rate=kwargs.get("mean_heart_rate", 150),
                mean_grade_pct=0.2,
                heart_rate_coverage_pct=98,
                speed_coverage_pct=99,
                grade_unknown=False,
                mean_temperature=kwargs.get("mean_temperature", 10),
                algorithm_version=ALGORITHM_VERSION,
            )
        )

    def seed(
        self,
        prefix,
        start,
        count,
        *,
        hr=150,
        temperature=10,
        activity_temperature=None,
        weather_condition=None,
        weather_source=None,
        segments=1,
    ):
        for offset in range(count):
            activity_id = f"{prefix}-{offset}"
            self.add_run(
                activity_id,
                start + timedelta(days=offset),
                temperature=activity_temperature,
                weather_condition=weather_condition,
                weather_source=weather_source,
            )
            self.add_state(activity_id)
            for index in range(segments):
                self.add_segment(activity_id, index, mean_heart_rate=hr, mean_temperature=temperature)
        self.db.commit()

    def speed_row(self, payload):
        return next(row for row in payload["speeds"] if row["target_speed_kmh"] == 12.0)

    def test_finite_temperature_accepts_zero_and_negative_and_rejects_invalid(self):
        self.assertEqual(finite_temperature(0), 0.0)
        self.assertEqual(finite_temperature(-4.5), -4.5)
        self.assertIsNone(finite_temperature(None))
        self.assertIsNone(finite_temperature(math.nan))
        self.assertIsNone(finite_temperature(math.inf))
        self.assertIsNone(finite_temperature(-math.inf))
        self.assertIsNone(finite_temperature("varm"))
        self.assertIsNone(finite_temperature(80))

    def test_source_difference_and_no_external_weather_without_stored_source(self):
        assessed = assess_temperature(12, 19, "clearsky_day")
        self.assertEqual(assessed["temperature_source"], "FIT_RECORDED")
        self.assertEqual(assessed["activity_temperature_source"], "UNKNOWN")
        self.assertNotEqual(assessed["temperature_source"], "EXTERNAL_WEATHER")
        self.assertAlmostEqual(assessed["source_difference_c"], 7)
        self.assertIn("LARGE_SOURCE_DIFFERENCE", assessed["temperature_flags"])
        reported = assess_temperature(8, 8, "garmin_list")
        self.assertEqual(reported["activity_temperature_source"], "ACTIVITY_REPORTED")
        self.assertEqual(reported["fit_temperature_c"], 8)
        self.assertEqual(reported["activity_temperature_c"], 8)
        close = assess_temperature(10, 12.5, "garmin_list")
        self.assertNotIn("MODERATE_SOURCE_DIFFERENCE", close["temperature_flags"])
        moderate = assess_temperature(10, 14, "garmin_list")
        self.assertIn("MODERATE_SOURCE_DIFFERENCE", moderate["temperature_flags"])
        self.assertNotIn("LARGE_SOURCE_DIFFERENCE", moderate["temperature_flags"])
        frost = assess_temperature(18, 4, "garmin_list", "met_frost")
        self.assertEqual(frost["temperature_c"], 4)
        self.assertEqual(frost["temperature_source"], "EXTERNAL_WEATHER")
        open_meteo = assess_temperature(18, 5, "garmin_list", "open_meteo")
        self.assertEqual(open_meteo["temperature_c"], 5)
        self.assertEqual(open_meteo["temperature_source"], "EXTERNAL_WEATHER")
        self.assertEqual(frost["fit_temperature_c"], 18)
        self.assertNotIn("TEMPERATURE_SOURCE_UNCERTAIN", frost["temperature_flags"])
        unverified = assess_temperature(None, 4, "clearsky_day")
        self.assertIsNone(unverified["temperature_c"])
        self.assertEqual(unverified["temperature_source"], "MISSING")

    def test_coverage_thresholds(self):
        def rows(total, with_temp):
            return [
                {"temperature": 10.0 if index < with_temp else None, "temperature_source": "FIT_RECORDED" if index < with_temp else "MISSING", "temperature_flags": []}
                for index in range(total)
            ]

        full = summarize_temperature(rows(10, 10))
        self.assertEqual(full["temperature_coverage_pct"], 100)
        self.assertEqual(full["temperature_quality"], "GOOD")
        eighty = summarize_temperature(rows(10, 8))
        self.assertEqual(eighty["temperature_coverage_pct"], 80)
        self.assertEqual(eighty["temperature_quality"], "GOOD")
        sixty = summarize_temperature(rows(10, 6))
        self.assertEqual(sixty["temperature_coverage_pct"], 60)
        self.assertEqual(sixty["temperature_quality"], "MODERATE")
        one = summarize_temperature(rows(10, 1))
        self.assertEqual(one["temperature_activity_count"], 1)
        self.assertEqual(one["temperature_quality"], "LOW")
        missing = summarize_temperature(rows(10, 0))
        self.assertEqual(missing["temperature_quality"], "MISSING")
        self.assertIsNone(missing["median_temperature_c"])
        low_with_difference = summarize_temperature(
            [
                {
                    "temperature": 10.0,
                    "temperature_source": "FIT_RECORDED",
                    "temperature_flags": ["LARGE_SOURCE_DIFFERENCE"],
                }
                for _ in range(2)
            ]
        )
        self.assertEqual(low_with_difference["temperature_quality"], "LOW")
        self.assertEqual(low_with_difference["median_temperature_c"], 10)
        self.assertIn("LARGE_SOURCE_DIFFERENCE", low_with_difference["temperature_quality_reasons"])

        fit_period = summarize_temperature(rows(8, 8))
        other_period = summarize_temperature(
            [
                {
                    "temperature": 10.0,
                    "temperature_source": "UNKNOWN",
                    "temperature_flags": ["TEMPERATURE_SOURCE_UNCERTAIN"],
                }
                for _ in range(8)
            ]
        )
        mismatch = compare_temperature_periods(fit_period, other_period)
        self.assertIn("TEMPERATURE_SOURCE_MISMATCH", mismatch["reasons"])
        self.assertFalse(mismatch["downgrade"])

    def test_period_coverage_zero_negative_and_single_measurement(self):
        self.seed("prev", date(2026, 4, 1), 10, hr=150, temperature=4)
        self.seed("recent", date(2026, 5, 20), 10, hr=146, temperature=4)
        full = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertEqual(full["recent_temperature_coverage_pct"], 100)
        self.assertEqual(full["recent_temperature_quality"], "GOOD")
        self.assertAlmostEqual(full["recent_median_hr"], 146)
        self.assertAlmostEqual(full["previous_median_hr"], 150)

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed("prev0", date(2026, 4, 1), 8, temperature=0)
        self.seed("recent0", date(2026, 5, 20), 8, temperature=-3)
        cold = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertEqual(cold["previous_median_temperature_c"], 0)
        self.assertEqual(cold["recent_median_temperature_c"], -3)

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed("prev1", date(2026, 4, 1), 10, hr=150, temperature=None)
        self.seed("recent1", date(2026, 5, 20), 10, hr=146, temperature=None)
        first = self.db.query(Activity).filter(Activity.activity_id == "recent1-0").one()
        segment = self.db.query(SteadyRunningSegmentRecord).filter(SteadyRunningSegmentRecord.activity_id == first.activity_id).one()
        segment.mean_temperature = 22
        previous_segment = (
            self.db.query(SteadyRunningSegmentRecord).filter(SteadyRunningSegmentRecord.activity_id == "prev1-0").one()
        )
        previous_segment.mean_temperature = 4
        self.db.commit()
        sparse = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertEqual(sparse["recent_temperature_activity_count"], 1)
        self.assertEqual(sparse["recent_temperature_quality"], "LOW")
        self.assertIn("INSUFFICIENT_TEMPERATURE_DATA", sparse["quality_reasons"])
        self.assertNotIn("TEMPERATURE_DIFFERENCE", sparse["quality_reasons"])
        self.assertEqual(sparse["quality"], "GOOD")
        self.assertAlmostEqual(sparse["delta_hr_bpm"], -4)

    def test_temperature_difference_requires_coverage(self):
        self.seed("prev", date(2026, 4, 1), 8, hr=150, temperature=4)
        self.seed("recent", date(2026, 5, 20), 8, hr=146, temperature=16)
        covered = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertIn("TEMPERATURE_DIFFERENCE", covered["quality_reasons"])
        self.assertEqual(covered["quality"], "MODERATE")
        self.assertAlmostEqual(covered["temperature_delta_c"], 12)
        self.assertAlmostEqual(covered["delta_hr_bpm"], -4)

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed("prev", date(2026, 4, 1), 8, hr=150, temperature=None)
        self.seed("recent", date(2026, 5, 20), 8, hr=146, temperature=None)
        bare = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertEqual(bare["recent_temperature_quality"], "MISSING")
        self.assertIn("INSUFFICIENT_TEMPERATURE_DATA", bare["quality_reasons"])
        self.assertNotIn("TEMPERATURE_DIFFERENCE", bare["quality_reasons"])
        self.assertEqual(bare["quality"], "GOOD")
        self.assertAlmostEqual(bare["recent_median_hr"], 146)

    def test_source_mismatch_invalid_values_and_segment_weighting(self):
        self.seed("prev", date(2026, 4, 1), 6, temperature=10, activity_temperature=10, weather_condition="garmin_list")
        self.seed("recent", date(2026, 5, 20), 6, temperature=10)
        # Gjør siste periode uten FIT-temperatur, men med aktivitetstemperatur. Analysen skal ikke bytte kilde.
        for row in self.db.query(SteadyRunningSegmentRecord).filter(SteadyRunningSegmentRecord.activity_id.like("recent-%")):
            row.mean_temperature = None
        for row in self.db.query(Activity).filter(Activity.activity_id.like("recent-%")):
            row.temperature = 18
            row.weather_condition = "garmin_list"
        self.db.commit()
        mismatch = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertEqual(mismatch["previous_temperature_quality"], "GOOD")
        self.assertEqual(mismatch["recent_temperature_quality"], "MISSING")
        self.assertIn("INSUFFICIENT_TEMPERATURE_DATA", mismatch["quality_reasons"])
        self.assertNotIn("TEMPERATURE_DIFFERENCE", mismatch["quality_reasons"])

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed(
            "frost-prev",
            date(2026, 4, 1),
            6,
            temperature=18,
            activity_temperature=4,
            weather_source="met_frost",
        )
        self.seed(
            "frost-recent",
            date(2026, 5, 20),
            6,
            temperature=18,
            activity_temperature=5,
            weather_source="met_locationforecast",
        )
        frost = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertEqual(frost["previous_median_temperature_c"], 4)
        self.assertEqual(frost["recent_median_temperature_c"], 5)
        self.assertEqual(frost["previous_temperature_source_counts"], {"EXTERNAL_WEATHER": 6})
        self.assertNotIn("TEMPERATURE_SOURCE_UNCERTAIN", frost["quality_reasons"])
        self.assertAlmostEqual(frost["previous_median_hr"], 150)

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed("prev", date(2026, 4, 1), 5, hr=150, temperature=math.nan)
        self.seed("recent", date(2026, 5, 20), 5, hr=148, temperature=math.inf)
        invalid = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertEqual(invalid["recent_temperature_quality"], "MISSING")
        self.assertAlmostEqual(invalid["previous_median_hr"], 150)
        self.assertAlmostEqual(invalid["recent_median_hr"], 148)

        self.db.query(SteadyRunningSegmentRecord).delete()
        self.db.query(SteadyRunningSegmentState).delete()
        self.db.query(Activity).delete()
        self.db.commit()
        self.seed("prev", date(2026, 4, 1), 5, temperature=9, segments=6)
        self.seed("recent", date(2026, 5, 20), 5, temperature=9, segments=6)
        weighted = self.speed_row(segment_hr_trend(self.db, DAY, 42))
        self.assertEqual(weighted["recent_activity_count"], 5)
        self.assertEqual(weighted["recent_temperature_activity_count"], 5)
        self.assertEqual(weighted["recent_segment_count"], 30)

    def test_history_matches_period_assessment_and_query_count_stays_constant(self):
        self.seed("apr", date(2026, 4, 2), 6, hr=149, temperature=7, segments=3)
        history = segment_hr_history(self.db, DAY, 3)
        point = next(item for item in history["series"][3]["points"] if item["month"] == "2026-04")
        loaded = load_segment_observations(self.db, DAY, date(2026, 4, 1), date(2026, 4, 30))
        rows = [item for item in loaded["observations"] if item["target_speed_kmh"] == 12.0]
        summary = summarize_temperature(rows)
        self.assertEqual(point["temperature_activity_count"], summary["temperature_activity_count"])
        self.assertEqual(point["temperature_coverage_pct"], summary["temperature_coverage_pct"])
        self.assertEqual(point["temperature_quality"], summary["temperature_quality"])
        self.assertEqual(point["temperature_source_counts"], summary["temperature_source_counts"])
        self.assertEqual(point["median_temperature"], summary["median_temperature_c"])
        self.assertAlmostEqual(point["median_hr"], 149)
        self.assertEqual(point["temperature_activity_count"], 6)

        self.seed("early", date(2025, 6, 2), 6, hr=152, temperature=4)
        self.seed("late", date(2026, 5, 2), 6, hr=148, temperature=None)
        history = segment_hr_history(self.db, DAY, 12)
        summary = next(item["summary"] for item in history["series"] if item["target_speed_kmh"] == 12.0)
        self.assertIn("INSUFFICIENT_TEMPERATURE_DATA", summary["quality_reasons"])
        self.assertNotIn("TEMPERATURE_DIFFERENCE", summary["quality_reasons"])
        self.assertAlmostEqual(summary["early_median_hr"], 152)
        self.assertIsNotNone(summary["late_median_hr"])
        self.assertIsNotNone(summary["delta_hr_bpm"])

        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture)
        segment_hr_trend(self.db, DAY, 42)
        trend_before = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        statements.clear()
        segment_hr_history(self.db, DAY, 3)
        history_short = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        self.seed("extra", date(2026, 5, 21), 4, temperature=7)
        statements.clear()
        segment_hr_trend(self.db, DAY, 42)
        trend_after = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        statements.clear()
        segment_hr_history(self.db, DAY, 36)
        history_long = sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))
        event.remove(self.engine, "before_cursor_execute", capture)
        self.assertEqual(trend_before, trend_after)
        self.assertEqual(history_short, history_long)
        self.assertLessEqual(trend_before, 4)
        self.assertLessEqual(history_short, 4)


if __name__ == "__main__":
    unittest.main()
