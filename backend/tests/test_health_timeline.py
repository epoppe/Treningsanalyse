"""Lokal natt- og døgnlesing uten Garmin-kall."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.database.models import Activity, Base, BodyBattery, Sleep, SleepStage, Stress
from app.database.models.garmin_health import GarminHealthTimeseries
from app.database.models.health_data_missing import HealthDataMissing
from app.dependencies import get_db
from app.routers import health
from app.services.health_timeline_read import local_day_bounds, read_health_timeline
from tests.sqlite_test_utils import dispose_engine, make_memory_engine


def _ms(stamp: datetime) -> int:
    return int(stamp.timestamp() * 1000)


class HealthTimelineTests(unittest.TestCase):
    def setUp(self):
        self.engine = make_memory_engine()
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()

    def tearDown(self):
        self.db.close()
        dispose_engine(self.engine)

    def _series(self, day, metric, samples, *, unit="bpm", coverage="complete", invalid=0):
        stamps = []
        for sample in samples:
            stamp = sample["start_ms"] if isinstance(sample, dict) else sample[0]
            if isinstance(stamp, (int, float)):
                stamps.append(stamp)
        first = datetime.fromtimestamp(min(stamps) / 1000, tz=timezone.utc).replace(tzinfo=None) if stamps else None
        last = datetime.fromtimestamp(max(stamps) / 1000, tz=timezone.utc).replace(tzinfo=None) if stamps else None
        self.db.add(GarminHealthTimeseries(
            calendar_date=day,
            metric_type=metric,
            source="test",
            source_endpoint="/test",
            measurement_unit=unit,
            timestamp_unit="epoch_ms",
            sample_count=len(samples) + invalid,
            valid_sample_count=len(samples),
            invalid_sample_count=invalid,
            first_sample_utc=first,
            last_sample_utc=last,
            nominal_interval_seconds=120,
            coverage_status=coverage,
            samples=samples,
        ))

    def _night(self):
        zone = ZoneInfo("Europe/Oslo")
        start = datetime(2026, 11, 28, 22, 0, tzinfo=zone).astimezone(timezone.utc)
        end = datetime(2026, 11, 29, 6, 0, tzinfo=zone).astimezone(timezone.utc)
        self._series(date(2026, 11, 29), "sleep_timeline", [
            {"start_ms": _ms(start), "end_ms": _ms(start + timedelta(hours=3)), "stage": "LIGHT", "garmin_code": 1},
            {"start_ms": _ms(start + timedelta(hours=3)), "end_ms": _ms(start + timedelta(hours=3, minutes=10)), "stage": "AWAKE", "garmin_code": 3},
            {"start_ms": _ms(start + timedelta(hours=3, minutes=10)), "end_ms": _ms(end), "stage": "DEEP", "garmin_code": 0},
        ], unit="stage")
        previous = datetime(2026, 11, 28, 23, 0, tzinfo=zone).astimezone(timezone.utc)
        current = datetime(2026, 11, 29, 0, 30, tzinfo=zone).astimezone(timezone.utc)
        self._series(date(2026, 11, 28), "heart_rate_day", [[_ms(previous), 58], [_ms(previous + timedelta(minutes=2)), 0]])
        self._series(date(2026, 11, 29), "heart_rate_day", [
            [_ms(current), 55],
            [_ms(current + timedelta(hours=2)), 62],
        ])
        self.db.add(Sleep(
            sleep_date=date(2026, 11, 29),
            bedtime=start.replace(tzinfo=None),
            wake_time=end.replace(tzinfo=None),
            total_sleep_time=0,
            awake_time=600,
            wake_episodes=0,
            sleep_score=80,
        ))
        self.db.commit()
        return start, end

    def test_night_crosses_midnight_and_reads_both_heart_rate_partitions(self):
        start, end = self._night()
        payload = read_health_timeline(self.db, mode="night", day=date(2026, 11, 29), timezone_name="Europe/Oslo")
        self.assertEqual(payload["date_meaning"], "oppvakningsdato")
        self.assertEqual(payload["window"]["basis"], "sleep_timeline")
        self.assertEqual(payload["window"]["start_utc"], start.isoformat().replace("+00:00", "Z"))
        heart = next(item for item in payload["tracks"] if item["id"] == "heart_rate")
        values = [point["v"] for point in heart["points"]]
        self.assertIn(58, values)
        self.assertIn(55, values)
        self.assertIn(0, values)
        self.assertEqual(payload["sleep"]["garmin_wake_episodes"], 0)
        self.assertEqual(payload["sleep"]["derived_awake_period_count"], 1)
        self.assertEqual(payload["sleep"]["sleep_seconds"], 0)
        heart = next(item for item in payload["tracks"] if item["id"] == "heart_rate")
        self.assertEqual(heart["status"], "partial")
        self.assertTrue(any("del av det valgte tidsrommet" in item for item in heart["limitations"]))

    def test_daylight_saving_days_are_not_assumed_to_be_24_hours(self):
        spring_start, spring_end = local_day_bounds(date(2026, 3, 29), ZoneInfo("Europe/Oslo"))
        autumn_start, autumn_end = local_day_bounds(date(2026, 10, 25), ZoneInfo("Europe/Oslo"))
        york_start, york_end = local_day_bounds(date(2026, 3, 8), ZoneInfo("America/New_York"))
        self.assertEqual((spring_end - spring_start).total_seconds(), 23 * 3600)
        self.assertEqual((autumn_end - autumn_start).total_seconds(), 25 * 3600)
        self.assertEqual((york_end - york_start).total_seconds(), 23 * 3600)
        payload = read_health_timeline(self.db, mode="day", day=date(2026, 3, 29), timezone_name="Europe/Oslo")
        self.assertEqual(payload["window"]["duration_seconds"], 23 * 3600)
        other = read_health_timeline(self.db, mode="day", day=date(2026, 3, 8), timezone_name="America/New_York")
        self.assertEqual(other["timezone"], "America/New_York")
        self.assertEqual(other["window"]["duration_seconds"], 23 * 3600)

    def test_duplicate_unordered_and_invalid_samples(self):
        day = date(2026, 6, 1)
        start, _end = local_day_bounds(day, ZoneInfo("Europe/Oslo"))
        self._series(day, "heart_rate_day", [
            [_ms(start + timedelta(minutes=4)), 70],
            [_ms(start + timedelta(minutes=2)), 66],
            [_ms(start + timedelta(minutes=2)), 90],
            ["bad", 10],
            [_ms(start + timedelta(minutes=6)), None],
        ])
        self.db.commit()
        payload = read_health_timeline(
            self.db, mode="day", day=day, timezone_name="Europe/Oslo", tracks=["heart_rate"],
        )
        heart = payload["tracks"][0]
        self.assertEqual([point["v"] for point in heart["points"]], [66, 70])
        self.assertTrue(any("Like tidsstempler" in item for item in heart["limitations"]))

    def test_missing_zero_gap_and_partial_tracks(self):
        day = date(2026, 6, 2)
        start, _end = local_day_bounds(day, ZoneInfo("Europe/Oslo"))
        self._series(day, "heart_rate_day", [
            [_ms(start + timedelta(minutes=1)), 0],
            [_ms(start + timedelta(hours=3)), 72],
        ], coverage="partial")
        self.db.add(HealthDataMissing(data_type="hrv", missing_date=day))
        self.db.commit()
        payload = read_health_timeline(
            self.db, mode="night", day=day, timezone_name="Europe/Oslo", tracks=["heart_rate", "hrv", "respiration"],
        )
        by_id = {item["id"]: item for item in payload["tracks"]}
        self.assertEqual(by_id["heart_rate"]["status"], "partial")
        self.assertEqual(by_id["heart_rate"]["summary"]["min"], 0)
        self.assertGreater(by_id["heart_rate"]["points"][1]["t"] - by_id["heart_rate"]["points"][0]["t"], by_id["heart_rate"]["gap_ms"])
        self.assertEqual(by_id["hrv"]["status"], "garmin_reported_none")
        self.assertEqual(by_id["respiration"]["status"], "not_synced")
        self.assertEqual(by_id["respiration"]["points"], [])

    def test_stress_codes_are_not_converted_to_zero(self):
        day = date(2026, 6, 3)
        start, _end = local_day_bounds(day, ZoneInfo("Europe/Oslo"))
        self.db.add(Stress(
            stress_date=day,
            detailed_stress_data={"samples": [
                [_ms(start + timedelta(minutes=3)), -1],
                [_ms(start + timedelta(minutes=6)), 0],
                [_ms(start + timedelta(minutes=9)), 44],
            ]},
        ))
        self.db.commit()
        track = read_health_timeline(
            self.db, mode="day", day=day, timezone_name="Europe/Oslo", tracks=["stress"],
        )["tracks"][0]
        self.assertEqual([point["v"] for point in track["points"]], [0, 44])
        self.assertEqual(track["status_points"][0]["code"], -1)
        self.assertEqual(track["summary"]["min"], 0)

    def test_steps_and_stages_keep_interval_bounds(self):
        day = date(2026, 6, 4)
        start, _end = local_day_bounds(day, ZoneInfo("Europe/Oslo"))
        step_start = _ms(start + timedelta(hours=8))
        self._series(day, "steps_interval", [{
            "start_ms": step_start,
            "end_ms": step_start + 15 * 60 * 1000,
            "steps": 0,
            "kind": "interval",
        }], unit="steps")
        self.db.add(SleepStage(
            sleep_date=day,
            start_time=(start + timedelta(hours=1)).replace(tzinfo=None),
            end_time=(start + timedelta(hours=2)).replace(tzinfo=None),
            stage="awake",
            duration=3600,
        ))
        self.db.commit()
        payload = read_health_timeline(
            self.db, mode="day", day=day, timezone_name="Europe/Oslo", tracks=["steps", "sleep_stages"],
        )
        steps = next(item for item in payload["tracks"] if item["id"] == "steps")
        stages = next(item for item in payload["tracks"] if item["id"] == "sleep_stages")
        self.assertEqual(steps["intervals"][0]["steps"], 0)
        self.assertEqual(steps["intervals"][0]["end"] - steps["intervals"][0]["start"], 15 * 60 * 1000)
        self.assertEqual(steps["summary"]["steps"], 0)
        self.assertEqual(stages["intervals"][0]["stage"], "AWAKE")

    def test_downsampling_keeps_summary_and_stage_bounds(self):
        day = date(2026, 6, 5)
        start, _end = local_day_bounds(day, ZoneInfo("Europe/Oslo"))
        samples = [[_ms(start + timedelta(minutes=index)), 60 + (index % 7)] for index in range(900)]
        self._series(day, "heart_rate_day", samples)
        self.db.commit()
        track = read_health_timeline(
            self.db, mode="day", day=day, timezone_name="Europe/Oslo", tracks=["heart_rate"],
        )["tracks"][0]
        self.assertTrue(track["aggregated"])
        self.assertLessEqual(len(track["points"]), 400)
        self.assertEqual(track["summary"]["count"], 900)
        self.assertEqual(track["summary"]["min"], 60)
        self.assertEqual(track["summary"]["max"], 66)

    def test_body_battery_curve_is_not_invented(self):
        self.db.add(BodyBattery(date=date(2026, 6, 6), body_battery_charged=40, body_battery_drained=25))
        self.db.add(Activity(
            activity_id="42",
            activity_name="Morgenløp",
            start_time=datetime(2026, 6, 6, 6, 0),
            end_time=datetime(2026, 6, 6, 7, 0),
            duration=3600,
        ))
        self.db.commit()
        payload = read_health_timeline(
            self.db, mode="day", day=date(2026, 6, 6), timezone_name="UTC", tracks=["body_battery", "activities"],
        )
        battery = payload["tracks"][0]
        activity = payload["tracks"][1]
        self.assertEqual(battery["status"], "not_stored")
        self.assertEqual(battery["points"], [])
        self.assertEqual(battery["summary"]["daily"][0]["charged"], 40)
        self.assertEqual(activity["intervals"][0]["href"], "/activities/42")

    def test_day_activities_ignore_older_rows_without_end_time(self):
        self.db.add(Activity(
            activity_id="old",
            activity_name="Gammel økt",
            start_time=datetime(2026, 5, 1, 6, 0),
            end_time=None,
            duration=3600,
            detailed_metrics={"samples": [1, 2, 3]},
        ))
        self.db.add(Activity(
            activity_id="42",
            activity_name="Morgenløp",
            start_time=datetime(2026, 6, 6, 6, 0),
            end_time=None,
            duration=3600,
        ))
        self.db.add(Activity(
            activity_id="43",
            activity_name="Kveldsøkt",
            start_time=datetime(2026, 6, 5, 23, 30),
            end_time=None,
            duration=3600,
        ))
        self.db.commit()
        activity = read_health_timeline(
            self.db, mode="day", day=date(2026, 6, 6), timezone_name="UTC", tracks=["activities"],
        )["tracks"][0]
        ids = [item["activity_id"] for item in activity["intervals"]]
        self.assertEqual(ids, ["43", "42"])
        self.assertNotIn("old", ids)

    def test_get_reads_locally_and_does_not_write(self):
        self._night()
        app = FastAPI()
        app.include_router(health.router, prefix="/api/health")

        def override():
            yield self.db

        app.dependency_overrides[get_db] = override
        client = TestClient(app)
        before = self.db.query(GarminHealthTimeseries).count()
        response = client.get("/api/health/timeline", params={
            "mode": "night",
            "date": "2026-11-29",
            "timezone": "Europe/Oslo",
            "tracks": "sleep_stages,heart_rate",
        })
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual([item["id"] for item in body["tracks"]], ["sleep_stages", "heart_rate"])
        self.assertEqual(self.db.query(GarminHealthTimeseries).count(), before)
        bad = client.get("/api/health/timeline", params={"mode": "week", "date": "2026-11-29"})
        self.assertEqual(bad.status_code, 422)

    def test_negative_source_codes_are_not_plotted(self):
        day = date(2026, 6, 7)
        start, end = local_day_bounds(day, ZoneInfo("Europe/Oslo"))
        samples = [[_ms(start + timedelta(minutes=index * 2)), 60] for index in range(0, 720)]
        samples[3] = [samples[3][0], -1]
        self._series(day, "heart_rate_day", samples)
        self.db.commit()
        track = read_health_timeline(
            self.db, mode="day", day=day, timezone_name="Europe/Oslo", tracks=["heart_rate"],
        )["tracks"][0]
        self.assertNotIn(-1, [point["v"] for point in track["points"]])
        self.assertEqual(track["status_points"][0]["code"], -1)
        self.assertEqual(track["summary"]["min"], 60)
        self.assertLess(track["points"][-1]["t"], _ms(end))

    def test_missing_stage_series_does_not_invent_awake_count(self):
        payload = read_health_timeline(
            self.db, mode="night", day=date(2026, 6, 8), timezone_name="Europe/Oslo", tracks=["sleep_stages"],
        )
        self.assertEqual(payload["window"]["basis"], "local_calendar_fallback")
        self.assertIsNone(payload["sleep"]["derived_awake_period_count"])
        self.assertIsNone(payload["sleep"]["garmin_wake_episodes"])


if __name__ == "__main__":
    unittest.main()
