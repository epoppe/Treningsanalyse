"""Kontrakt-, auth-, lagrings- og regresjonstester for Garmin Personal API."""

from __future__ import annotations

import base64
import json
import logging
import os
import tempfile
import threading
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.migrations import run_migrations
from app.database.models.activity import Activity
from app.database.models.garmin_personal import GarminPersonalSleepExtra, GarminPersonalWeight
from app.database.models.sleep import Sleep, Weight
from app.services import garmin_personal_auth
from app.services.garmin_personal_auth import GarminPersonalAuth, jwt_expiration
from app.services.garmin_personal_client import GarminPersonalClient, split_inclusive_range
from app.services.garmin_personal_compare import build_comparison_report, compare_values
from app.services.garmin_personal_errors import (
    GarminPersonalKeyExpiredError,
    GarminPersonalNotConfiguredError,
    GarminPersonalRateLimitError,
)
from app.services.garmin_personal_import import import_context
from app.services.garmin_personal_normalize import (
    normalize_activity_detail,
    normalize_heart_rate_day,
    normalize_sleep,
    normalize_weight,
    normalize_workout,
    normalize_zones,
)
from app.services.garmin_personal_store import read_sleep_extra, read_workouts, store_sleep_extra, store_weights, store_workouts, store_zones
from app.services.garmin_provider import provider_decision, provider_diagnostics


def _jwt(exp: float) -> str:
    def encode(payload: dict) -> str:
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    return f"{encode({'alg': 'none'})}.{encode({'exp': exp})}.sig"


class FakeResponse:
    def __init__(self, status_code: int, payload=None, headers=None, content: bytes | None = None):
        self.status_code = status_code
        self.headers = headers or {}
        if content is not None:
            self.content = content
            self.text = content.decode("latin1")
        elif isinstance(payload, str):
            self.text = payload
            self.content = payload.encode("utf-8")
        else:
            self.text = "" if payload is None else json.dumps(payload)
            self.content = self.text.encode("utf-8")
        self._payload = payload

    def json(self):
        if isinstance(self._payload, str):
            return json.loads(self._payload)
        return self._payload


class FakeSession:
    def __init__(self):
        self.posts = []
        self.gets = []
        self.post_responses = []
        self.get_handlers = {}
        self.lock = threading.Lock()

    def post(self, url, headers, timeout):
        with self.lock:
            self.posts.append({"url": url, "authorization": headers.get("Authorization")})
            if not self.post_responses:
                raise AssertionError("unexpected token post")
            return self.post_responses.pop(0)

    def get(self, url, headers, timeout):
        self.gets.append(url)
        for suffix, response in self.get_handlers.items():
            if suffix in url:
                if callable(response):
                    return response(url, headers)
                return response
        return FakeResponse(404, {"error": "missing"})


class PersonalAuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.token_file = Path(self.tmp.name) / "token.json"
        self.session = FakeSession()
        self.now = 1_800_000_000.0
        garmin_personal_auth._PERMANENT_FAILURES.clear()

    def tearDown(self):
        self.tmp.cleanup()

    def auth(self, key="personal-secret-key"):
        return GarminPersonalAuth(
            api_key=key,
            token_file=self.token_file,
            session=self.session,
            clock=lambda: self.now,
            base_url="https://personal.connectapi.garmin.com",
        )

    def test_valid_cached_token_is_reused(self):
        token = _jwt(self.now + 3600 * 5)
        self.session.post_responses.append(FakeResponse(200, token))
        first = self.auth().obtain_token()
        second = self.auth().obtain_token()
        self.assertEqual(first.access_token, token)
        self.assertEqual(second.access_token, token)
        self.assertEqual(len(self.session.posts), 1)
        if os.name == "nt":
            import subprocess

            acl = subprocess.check_output(["icacls", str(self.token_file)], text=True, encoding="utf-8", errors="replace")
            self.assertNotIn("Everyone", acl)
            self.assertNotIn("BUILTIN\\Users", acl)
            self.assertIn(os.environ.get("USERNAME", ""), acl)
        else:
            self.assertEqual(self.token_file.stat().st_mode & 0o777, 0o600)

    def test_expired_token_is_refreshed(self):
        expired = _jwt(self.now - 10)
        fresh = _jwt(self.now + 3600 * 5)
        self.session.post_responses.extend([FakeResponse(200, expired), FakeResponse(200, fresh)])
        auth = self.auth()
        with self.assertRaises(Exception):
            auth.obtain_token()
        self.session.post_responses.append(FakeResponse(200, fresh))
        # Første svar var allerede utløpt og ble ikke cachet som gyldig etter validering.
        token = auth.obtain_token()
        self.assertEqual(token.access_token, fresh)

    def test_revoked_key_is_permanent_until_key_changes(self):
        self.session.post_responses.append(FakeResponse(401, "no"))
        auth = self.auth()
        with self.assertRaises(GarminPersonalKeyExpiredError):
            auth.obtain_token()
        with self.assertRaises(GarminPersonalKeyExpiredError):
            auth.obtain_token()
        self.assertEqual(len(self.session.posts), 1)

    def test_concurrent_refresh_posts_once(self):
        token = _jwt(self.now + 3600 * 5)
        started = threading.Event()
        release = threading.Event()

        def slow_post(url, headers, timeout):
            started.set()
            release.wait(2)
            return FakeResponse(200, token)

        self.session.post = slow_post
        auth = self.auth()
        results = []

        def worker():
            results.append(auth.obtain_token().access_token)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for thread in threads:
            thread.start()
        self.assertTrue(started.wait(2))
        release.set()
        for thread in threads:
            thread.join(2)
        self.assertEqual(results, [token] * 4)

    def test_logs_do_not_contain_secret(self):
        secret = "super-secret-personal-key"
        self.session.post_responses.append(FakeResponse(401, "denied"))
        logger = logging.getLogger("app.services.garmin_personal_auth")
        with self.assertLogs(logger, level="INFO") as captured:
            with self.assertRaises(GarminPersonalKeyExpiredError):
                self.auth(secret).obtain_token()
        joined = "\n".join(captured.output)
        self.assertNotIn(secret, joined)
        self.assertNotIn("ApiKey", joined)

    def test_rejected_key_is_not_retried_by_a_new_client(self):
        self.session.post_responses.append(FakeResponse(401, "no"))
        with self.assertRaises(GarminPersonalKeyExpiredError):
            self.auth().obtain_token()
        with self.assertRaises(GarminPersonalKeyExpiredError):
            self.auth().obtain_token()
        self.assertEqual(len(self.session.posts), 1)

    def test_two_clients_share_one_refresh(self):
        token = _jwt(self.now + 3600 * 5)
        started = threading.Event()
        release = threading.Event()
        posts = {"n": 0}

        def slow_post(url, headers, timeout):
            posts["n"] += 1
            started.set()
            release.wait(2)
            return FakeResponse(200, token)

        self.session.post = slow_post
        results = []

        def worker():
            results.append(self.auth().obtain_token().access_token)

        threads = [threading.Thread(target=worker) for _ in range(3)]
        for thread in threads:
            thread.start()
        self.assertTrue(started.wait(2))
        release.set()
        for thread in threads:
            thread.join(2)
        self.assertEqual(results, [token] * 3)
        self.assertEqual(posts["n"], 1)

    def test_missing_key_does_not_block_resolution_error_type(self):
        with patch("app.services.garmin_personal_auth.settings") as fake_settings:
            fake_settings.GARMIN_PERSONAL_API_KEY = ""
            fake_settings.GARMIN_PERSONAL_API_KEY_FILE = None
            from app.services.garmin_personal_auth import resolve_personal_api_key
            with self.assertRaises(GarminPersonalNotConfiguredError):
                resolve_personal_api_key()


class PersonalContractTests(unittest.TestCase):
    def test_null_and_zero_stay_distinct(self):
        zero = compare_values("steps", 0, 0, 0)
        missing = compare_values("steps", None, 0, 0)
        self.assertTrue(zero["within_tolerance"])
        self.assertTrue(missing["null_vs_zero"])
        self.assertFalse(missing["within_tolerance"])

    def test_unknown_fields_are_ignored_and_units_documented(self):
        row = normalize_weight({
            "calendarDate": "2026-12-01",
            "timestampGMT": 1_798_761_600_000,
            "weight": 72.4,
            "boneMass": 3100,
            "unexpected": "keep-out",
        })
        self.assertEqual(row["weight_kg"], 72.4)
        self.assertEqual(row["weight_unit"], "kg")
        self.assertEqual(row["composition_unit_status"], "undocumented")
        self.assertNotIn("unexpected", row)

    def test_sleep_midnight_and_nap_separation(self):
        payload = {
            "calendarDate": "2026-12-02",
            "sleepTimeSeconds": 0,
            "napTimeSeconds": 1800,
            "sleepStartTimestampGMT": "2026-12-01T22:30:00.0",
            "sleepEndTimestampGMT": "2026-12-02T06:10:00.0",
            "sleepNeed": {"baseline": 480, "actual": 500},
            "dailyNapDTOS": [{"napTimeSec": 1800, "napSource": 1, "napStartTimestampGMT": 1_798_761_600_000}],
            "extraUnknown": True,
        }
        sleep = normalize_sleep(payload)
        self.assertEqual(sleep["sleep_time_seconds"], 0)
        self.assertEqual(sleep["nap_time_seconds"], 1800)
        self.assertEqual(sleep["nap_count"], 1)
        self.assertEqual(sleep["naps"][0]["source_label"], "manual_device")
        self.assertEqual(sleep["sleep_need_unit_status"], "undocumented")
        self.assertFalse(sleep["sleep_levels_present"])
        self.assertTrue(sleep["sleep_start_utc"].startswith("2026-12-01T22:30:00"))

    def test_heart_rate_series_keeps_zero_and_status_codes(self):
        payload = {
            "calendarDate": {"localDate": "2026-12-03"},
            "restingHeartRate": 0,
            "heartRateValueDescriptors": [{"index": 0, "key": "timestamp"}, {"index": 1, "key": "heartrate"}],
            "heartRateValues": [[1, 0], [2, None], [3, -1], [4, 61]],
        }
        normalized = normalize_heart_rate_day(payload)
        self.assertEqual(normalized["calendar_date"], "2026-12-03")
        self.assertEqual(normalized["resting_heart_rate"], 0)
        self.assertEqual(normalized["zero_count"], 1)
        self.assertEqual(normalized["null_count"], 1)
        self.assertEqual(normalized["status_code_count"], 1)
        self.assertEqual(normalized["valid_count"], 2)

    def test_training_effect_names_are_not_treated_as_epoc(self):
        detail = normalize_activity_detail({
            "activityId": 9,
            "summaryDTO": {
                "trainingEffect": 3.2,
                "anaerobicTrainingEffect": 1.1,
                "activityTrainingLoad": 84,
                "distance": 10000,
                "duration": 3000,
            },
        })
        self.assertEqual(detail["aerobic_training_effect"], 3.2)
        self.assertEqual(detail["activity_training_load"], 84)
        self.assertFalse(detail["epoc_present"])
        self.assertIsNone(detail["epoc"])

    def test_range_split_respects_documented_limit(self):
        windows = split_inclusive_range("2026-01-01", "2026-02-05", 28)
        self.assertEqual(windows[0], ("2026-01-01", "2026-01-28"))
        self.assertEqual(windows[-1][1], "2026-02-05")
        self.assertTrue(all(
            (date.fromisoformat(end) - date.fromisoformat(start)).days <= 27
            for start, end in windows
        ))

    def test_empty_and_partial_payloads(self):
        self.assertIsNone(normalize_sleep(None))
        self.assertEqual(normalize_zones([]), [])
        self.assertEqual(normalize_zones({"sport": "RUNNING"}), [])

    def test_zones_are_sport_specific(self):
        zones = normalize_zones([
            {"sport": "RUNNING", "trainingMethod": "HR_MAX", "zone1Floor": 100, "zone2Floor": 120},
            {"sport": "CYCLING", "trainingMethod": "LACTATE_THRESHOLD", "zone1Floor": 95},
        ])
        self.assertEqual([row["sport"] for row in zones], ["RUNNING", "CYCLING"])
        self.assertEqual(zones[0]["unit_status"], "undocumented")

    def test_workout_steps_are_planned_not_laps(self):
        workout = normalize_workout("42", {
            "index": 0,
            "workoutName": "Terskel",
            "steps": [{"stepIndex": 0, "intensity": "ACTIVE", "durationType": "TIME", "durationValue": 600}],
        }, 0)
        self.assertEqual(workout["kind"], "planned_steps")
        self.assertEqual(workout["steps"][0]["duration_type"], "TIME")


class PersonalClientTests(unittest.TestCase):
    def test_rate_limit_uses_retry_after_then_succeeds(self):
        session = FakeSession()
        now = 1_800_000_000.0
        session.post_responses.append(FakeResponse(200, _jwt(now + 8000)))
        calls = {"n": 0}

        def handler(url, headers):
            calls["n"] += 1
            if calls["n"] == 1:
                return FakeResponse(429, {"error": "slow"}, headers={"Retry-After": "0"})
            return FakeResponse(200, [])

        session.get_handlers["/activities/search/activities"] = handler
        waits = []
        auth = GarminPersonalAuth(api_key="k", token_file=Path(tempfile.mkdtemp()) / "t.json", session=session, clock=lambda: now)
        client = GarminPersonalClient(auth, session=session, sleeper=waits.append)
        rows = client.search_activities(start=0, limit=5)
        self.assertEqual(rows, [])
        self.assertEqual(waits, [0.0])

    def test_pagination_defaults_are_explicit(self):
        session = FakeSession()
        now = 1_800_000_000.0
        session.post_responses.append(FakeResponse(200, _jwt(now + 8000)))
        session.get_handlers["start=0"] = FakeResponse(200, [{"activityId": 1}])
        auth = GarminPersonalAuth(api_key="k", token_file=Path(tempfile.mkdtemp()) / "t.json", session=session, clock=lambda: now)
        client = GarminPersonalClient(auth, session=session, sleeper=lambda _s: None)
        rows = client.search_activities(start=0, limit=20, start_date="2026-12-01", end_date="2026-12-01")
        self.assertEqual(rows[0]["activityId"], 1)
        self.assertIn("limit=20", session.gets[0])

    def test_activity_search_pages_until_short_page(self):
        session = FakeSession()
        now = 1_800_000_000.0
        session.post_responses.append(FakeResponse(200, _jwt(now + 8000)))

        def handler(url, headers):
            if "start=0" in url:
                return FakeResponse(200, [{"activityId": index} for index in range(99)])
            return FakeResponse(200, [{"activityId": 99}])

        session.get_handlers["/activities/search/activities"] = handler
        auth = GarminPersonalAuth(api_key="k", token_file=Path(tempfile.mkdtemp()) / "t.json", session=session, clock=lambda: now)
        client = GarminPersonalClient(auth, session=session, sleeper=lambda _s: None)
        rows = client.search_activities_paged(start_date="2026-12-01", end_date="2026-12-01")
        self.assertEqual(len(rows), 100)
        self.assertTrue(any("start=99" in url and "limit=99" in url for url in session.gets))

    def test_zones_request_disables_generated_defaults(self):
        session = FakeSession()
        now = 1_800_000_000.0
        session.post_responses.append(FakeResponse(200, _jwt(now + 8000)))
        session.get_handlers["heartRateZones"] = FakeResponse(200, [])
        auth = GarminPersonalAuth(api_key="k", token_file=Path(tempfile.mkdtemp()) / "t.json", session=session, clock=lambda: now)
        client = GarminPersonalClient(auth, session=session, sleeper=lambda _s: None)
        self.assertEqual(client.get_heart_rate_zones(), [])
        self.assertIn("generateDefaults=false", session.gets[0])


class PersonalStoreTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        run_migrations(self.engine, "sqlite://")
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_weight_keeps_two_measurements_same_day_and_is_idempotent(self):
        rows = [
            {"calendarDate": "2026-12-04", "timestampGMT": 1_798_761_600_000, "weight": 70.1},
            {"calendarDate": "2026-12-04", "timestampGMT": 1_798_765_200_000, "weight": 70.4},
        ]
        self.assertEqual(store_weights(self.db, rows), 2)
        self.assertEqual(store_weights(self.db, rows), 0)
        self.db.commit()
        stored = self.db.query(GarminPersonalWeight).all()
        self.assertEqual(len(stored), 2)
        self.assertEqual(self.db.query(Weight).count(), 0)

    def test_missing_workout_is_recorded_without_reconstructing_plan(self):
        store_workouts(self.db, "77", [])
        self.db.commit()
        payload = read_workouts(self.db, "77")
        self.assertEqual(payload["status"], "garmin_reported_none")
        self.assertEqual(payload["workouts"], [])
        self.assertEqual(read_workouts(self.db, "88")["status"], "not_synced")

    def test_sleep_extras_do_not_change_night_sleep_row(self):
        self.db.add(Sleep(sleep_date=date(2026, 12, 5), total_sleep_time=25000))
        self.db.commit()
        store_sleep_extra(self.db, {
            "calendarDate": "2026-12-05",
            "sleepTimeSeconds": 25000,
            "napTimeSeconds": 1200,
            "dailyNapDTOS": [{"napTimeSec": 1200, "napSource": 0}],
        })
        self.db.commit()
        extra = read_sleep_extra(self.db, date(2026, 12, 5))
        self.assertEqual(extra["sleep_time_seconds"], 25000)
        self.assertEqual(extra["nap_time_seconds"], 1200)
        self.assertTrue(extra["night_sleep_excludes_naps"])
        sleep = self.db.query(Sleep).filter(Sleep.sleep_date == date(2026, 12, 5)).one()
        self.assertEqual(sleep.total_sleep_time, 25000)

    def test_zones_do_not_rewrite_activity_history(self):
        self.db.add(Activity(activity_id="1", start_time=datetime(2026, 12, 1, 8, 0, 0), average_heart_rate=140))
        self.db.commit()
        store_zones(self.db, [{"sport": "RUNNING", "zone1Floor": 110, "trainingMethod": "HR_MAX"}], snapshot_key="2026-12-28")
        self.db.commit()
        activity = self.db.query(Activity).filter(Activity.activity_id == "1").one()
        self.assertEqual(activity.average_heart_rate, 140)

    def test_compare_mode_does_not_write(self):
        self.db.add(Activity(activity_id="5", start_time=datetime(2026, 12, 6, 7, 0, 0), distance=5000, duration=1500))
        self.db.commit()
        before = self.db.query(Activity).count()
        report = build_comparison_report(
            self.db,
            None,
            training_date=date(2026, 12, 6),
            rest_date=date(2026, 12, 7),
            overnight_date=date(2026, 12, 7),
        )
        self.assertFalse(report["writes_production"])
        self.assertEqual(report["personal_status"], "not_configured")
        self.assertEqual(self.db.query(Activity).count(), before)
        self.assertEqual(self.db.query(GarminPersonalSleepExtra).count(), 0)

    def test_compare_with_fixture_client_does_not_write(self):
        self.db.add(Sleep(sleep_date=date(2026, 12, 6), total_sleep_time=20000))
        self.db.commit()

        class FixtureClient:
            def get_daily_sleep(self, calendar_date):
                return {"calendarDate": calendar_date, "sleepTimeSeconds": 20000, "napTimeSeconds": 0, "dailyNapDTOS": []}

            def get_daily_hrv(self, calendar_date):
                return {"hrvSummary": {"calendarDate": calendar_date, "lastNightAvg": 40}, "hrvReadings": []}

            def get_daily_heart_rate(self, calendar_date):
                return {"calendarDate": calendar_date, "restingHeartRate": 0, "heartRateValues": []}

            def get_steps_daily(self, start_date, end_date):
                return [{"calendarDate": start_date, "totalSteps": 0}]

        report = build_comparison_report(
            self.db,
            FixtureClient(),
            training_date=date(2026, 12, 6),
            rest_date=date(2026, 12, 7),
            overnight_date=date(2026, 12, 7),
        )
        self.assertEqual(report["personal_status"], "configured")
        self.assertFalse(report["writes_production"])
        self.assertEqual(len(report["samples"]), 3)
        sleep_field = report["samples"][0]["fields"][0]
        self.assertEqual(sleep_field["field"], "sleep_seconds")
        self.assertTrue(sleep_field["within_tolerance"])
        resting = report["samples"][0]["fields"][2]
        self.assertTrue(resting["personal"] == 0)
        self.assertEqual(self.db.query(GarminPersonalSleepExtra).count(), 0)
        self.assertEqual(self.db.query(Sleep).one().total_sleep_time, 20000)

    def test_provider_default_stays_garminconnect(self):
        decision = provider_decision("sleep")
        self.assertEqual(decision["effective_provider"], "garminconnect")
        diagnostics = provider_diagnostics()
        self.assertFalse(diagnostics["automatic_fallback"])
        self.assertTrue(diagnostics["frontend_reads_local_only"])
        context = provider_decision("weight")
        self.assertEqual(context["effective_provider"], "garmin_personal")
        self.assertFalse(context["production_write"])


class PersonalImportTests(unittest.TestCase):
    def test_import_is_bounded_and_idempotent(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        run_migrations(engine, "sqlite://")
        db = sessionmaker(bind=engine)()
        session = FakeSession()
        now = 1_800_000_000.0
        session.post_responses.append(FakeResponse(200, _jwt(now + 8000)))
        session.get_handlers["heartRateZones"] = FakeResponse(200, [{"sport": "DEFAULT", "zone1Floor": 90}])
        session.get_handlers["/weight/all/"] = FakeResponse(200, [
            {"calendarDate": "2026-12-08", "timestampGMT": 1_798_761_600_000, "weight": 71.0},
        ])
        session.get_handlers["dailySleep"] = FakeResponse(200, {
            "calendarDate": "2026-12-08",
            "sleepTimeSeconds": 24000,
            "napTimeSeconds": 0,
            "dailyNapDTOS": [],
        })
        session.get_handlers["/workouts"] = FakeResponse(200, [])
        auth = GarminPersonalAuth(api_key="k", token_file=Path(tempfile.mkdtemp()) / "t.json", session=session, clock=lambda: now)
        client = GarminPersonalClient(auth, session=session, sleeper=lambda _s: None)
        with tempfile.TemporaryDirectory() as tmp:
            with patch("app.services.garmin_personal_import.settings") as fake:
                fake.DATA_DIR = tmp
                first = import_context(db, client, start=date(2026, 12, 8), end=date(2026, 12, 8), activity_ids=["15"])
                second = import_context(db, client, start=date(2026, 12, 8), end=date(2026, 12, 8), activity_ids=["15"])
        self.assertEqual(first["status"], "completed")
        self.assertEqual(second["status"], "completed")
        self.assertEqual(db.query(GarminPersonalWeight).count(), 1)
        self.assertFalse(first["updates_data_version"])
        db.close()
        engine.dispose()

    def test_partial_import_and_stop_are_reported(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        run_migrations(engine, "sqlite://")
        db = sessionmaker(bind=engine)()
        session = FakeSession()
        now = 1_800_000_000.0
        session.post_responses.append(FakeResponse(200, _jwt(now + 8000)))
        session.get_handlers["heartRateZones"] = FakeResponse(200, [])
        session.get_handlers["/weight/all/"] = FakeResponse(200, [])
        session.get_handlers["dailySleep"] = FakeResponse(500, {"error": "temp"})
        auth = GarminPersonalAuth(api_key="k", token_file=Path(tempfile.mkdtemp()) / "t.json", session=session, clock=lambda: now)
        client = GarminPersonalClient(auth, session=session, sleeper=lambda _s: None)
        with tempfile.TemporaryDirectory() as tmp:
            with patch("app.services.garmin_personal_import.settings") as fake:
                fake.DATA_DIR = tmp
                partial = import_context(db, client, start=date(2026, 12, 9), end=date(2026, 12, 10))
                self.assertEqual(partial["status"], "partial")
                self.assertTrue(partial["partial"])
                session.get_handlers["dailySleep"] = lambda url, headers: FakeResponse(200, {
                    "calendarDate": "2026-12-09",
                    "sleepTimeSeconds": 1000,
                    "napTimeSeconds": 0,
                    "dailyNapDTOS": [],
                })
                stopped_client = GarminPersonalClient(auth, session=session, sleeper=lambda _s: None)

                def stop_after_first(calendar_date):
                    from app.services.garmin_personal_import import request_stop
                    request_stop()
                    return {
                        "calendarDate": calendar_date,
                        "sleepTimeSeconds": 1000,
                        "napTimeSeconds": 0,
                        "dailyNapDTOS": [],
                    }

                stopped_client.get_daily_sleep = stop_after_first
                stopped = import_context(
                    db,
                    stopped_client,
                    start=date(2026, 12, 9),
                    end=date(2026, 12, 10),
                    resume=True,
                )
        self.assertEqual(stopped["status"], "stopped")
        self.assertTrue(stopped["partial"])
        db.close()
        engine.dispose()

    def test_failed_commit_does_not_mark_dates_completed(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        run_migrations(engine, "sqlite://")
        db = sessionmaker(bind=engine)()
        session = FakeSession()
        now = 1_800_000_000.0
        session.post_responses.append(FakeResponse(200, _jwt(now + 8000)))
        session.get_handlers["heartRateZones"] = FakeResponse(200, [])
        session.get_handlers["/weight/all/"] = FakeResponse(200, [])
        session.get_handlers["dailySleep"] = FakeResponse(200, {
            "calendarDate": "2026-12-11",
            "sleepTimeSeconds": 1800,
            "napTimeSeconds": 0,
            "dailyNapDTOS": [],
        })
        auth = GarminPersonalAuth(api_key="k", token_file=Path(tempfile.mkdtemp()) / "t.json", session=session, clock=lambda: now)
        client = GarminPersonalClient(auth, session=session, sleeper=lambda _s: None)
        with tempfile.TemporaryDirectory() as tmp:
            with patch("app.services.garmin_personal_import.settings") as fake:
                fake.DATA_DIR = tmp
                real_commit = db.commit
                db.commit = lambda: (_ for _ in ()).throw(RuntimeError("commit failed"))
                with self.assertRaises(RuntimeError):
                    import_context(db, client, start=date(2026, 12, 11), end=date(2026, 12, 11))
                from app.services.garmin_personal_import import read_checkpoint
                checkpoint = read_checkpoint()
                self.assertNotIn("2026-12-11", checkpoint.get("completed_dates") or [])
                db.rollback()
                self.assertEqual(db.query(GarminPersonalSleepExtra).count(), 0)
                db.commit = real_commit
                resumed = import_context(
                    db,
                    client,
                    start=date(2026, 12, 11),
                    end=date(2026, 12, 11),
                    resume=True,
                )
        self.assertEqual(resumed["status"], "completed")
        self.assertEqual(db.query(GarminPersonalSleepExtra).count(), 1)
        db.close()
        engine.dispose()

    def test_successful_resume_clears_previous_errors(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        run_migrations(engine, "sqlite://")
        db = sessionmaker(bind=engine)()
        session = FakeSession()
        now = 1_800_000_000.0
        session.post_responses.append(FakeResponse(200, _jwt(now + 8000)))
        session.get_handlers["heartRateZones"] = FakeResponse(200, [])
        session.get_handlers["/weight/all/"] = FakeResponse(200, [])
        session.get_handlers["dailySleep"] = FakeResponse(500, {"error": "temp"})
        auth = GarminPersonalAuth(api_key="k", token_file=Path(tempfile.mkdtemp()) / "t.json", session=session, clock=lambda: now)
        client = GarminPersonalClient(auth, session=session, sleeper=lambda _s: None)
        with tempfile.TemporaryDirectory() as tmp:
            with patch("app.services.garmin_personal_import.settings") as fake:
                fake.DATA_DIR = tmp
                partial = import_context(db, client, start=date(2026, 12, 12), end=date(2026, 12, 12))
                self.assertEqual(partial["status"], "partial")
                session.get_handlers["dailySleep"] = FakeResponse(200, {
                    "calendarDate": "2026-12-12",
                    "sleepTimeSeconds": 2200,
                    "napTimeSeconds": 0,
                    "dailyNapDTOS": [],
                })
                resumed = import_context(
                    db,
                    client,
                    start=date(2026, 12, 12),
                    end=date(2026, 12, 12),
                    resume=True,
                )
        self.assertEqual(resumed["status"], "completed")
        self.assertEqual(resumed["checkpoint"]["error_count"], 0)
        self.assertEqual(db.query(GarminPersonalSleepExtra).count(), 1)
        db.close()
        engine.dispose()


class PersonalRegressionTests(unittest.TestCase):
    def test_existing_garmin_client_still_uses_garminconnect(self):
        from app.services import garmin_client
        source = Path(garmin_client.__file__).read_text(encoding="utf-8")
        self.assertIn("python-garminconnect", source)
        self.assertNotIn("GarminPersonalClient", source)

    def test_frontend_health_reads_stay_local(self):
        from app.routers import health
        source = Path(health.__file__).read_text(encoding="utf-8")
        self.assertNotIn("GarminPersonalClient", source)
        self.assertNotIn("garmin_personal_client", source)

    def test_jwt_helper_reads_exp(self):
        self.assertEqual(jwt_expiration(_jwt(1234.0)), 1234.0)

    def test_auth_module_imports_without_fcntl(self):
        import builtins
        import importlib
        import sys

        real_import = builtins.__import__

        def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "fcntl":
                raise ModuleNotFoundError("No module named 'fcntl'")
            return real_import(name, globals, locals, fromlist, level)

        previous = sys.modules.pop("app.services.garmin_personal_auth", None)
        sys.modules.pop("fcntl", None)
        try:
            with patch("builtins.__import__", side_effect=guarded_import):
                module = importlib.import_module("app.services.garmin_personal_auth")
            self.assertTrue(hasattr(module, "GarminPersonalAuth"))
        finally:
            sys.modules.pop("app.services.garmin_personal_auth", None)
            if previous is not None:
                sys.modules["app.services.garmin_personal_auth"] = previous
                import app.services.garmin_personal_auth as restored
                globals()["garmin_personal_auth"] = restored

    def test_windows_token_lock_uses_msvcrt(self):
        import sys
        import types

        calls = []
        fake_msvcrt = types.SimpleNamespace(
            LK_LOCK=1,
            LK_UNLCK=2,
            locking=lambda fd, mode, nbytes: calls.append((mode, nbytes)),
        )
        lock_path = Path(tempfile.mkdtemp()) / "token.lock"
        with patch.dict(sys.modules, {"msvcrt": fake_msvcrt}):
            with patch.object(garmin_personal_auth.os, "name", "nt"):
                with open(lock_path, "a+b") as handle:
                    garmin_personal_auth._lock_file(handle)
                    garmin_personal_auth._unlock_file(handle)
        self.assertEqual(calls, [(1, 1), (2, 1)])
        self.assertGreater(lock_path.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
