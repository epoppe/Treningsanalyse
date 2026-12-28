"""Avgrenset GET-klient for dokumenterte Personal API-endepunkter."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Optional, Protocol
from urllib.parse import urlencode

from ..config import settings
from .garmin_personal_auth import GarminPersonalAuth, parse_retry_after, personal_base_url
from .garmin_personal_errors import (
    GarminPersonalAccessError,
    GarminPersonalAuthError,
    GarminPersonalError,
    GarminPersonalMissingDataError,
    GarminPersonalRateLimitError,
    GarminPersonalTransientError,
)

logger = logging.getLogger(__name__)

MAX_RETRY_WAIT_SECONDS = 20.0
TRANSIENT_ATTEMPTS = 3

# Dokumenterte periodegrenser fra swagger 1.0.0, lest 28. desember 2026.
RANGE_LIMIT_DAYS = {
    "sleep_summaries": 31,
    "hydration": 31,
    "steps": 28,
    "stress": 28,
    "daily_summaries": 366,
    "weight_all": 364,
    "body_battery": 31,
}


class HttpResponse(Protocol):
    status_code: int
    text: str
    headers: dict
    content: bytes

    def json(self) -> Any: ...


class HttpSession(Protocol):
    def get(self, url: str, headers: dict, timeout: float) -> HttpResponse: ...


def split_inclusive_range(start: str, end: str, max_days: int) -> list[tuple[str, str]]:
    from datetime import date, timedelta

    start_day = date.fromisoformat(start)
    end_day = date.fromisoformat(end)
    if start_day > end_day:
        raise ValueError("Startdato etter sluttdato")
    windows: list[tuple[str, str]] = []
    cursor = start_day
    while cursor <= end_day:
        window_end = min(end_day, cursor + timedelta(days=max_days - 1))
        windows.append((cursor.isoformat(), window_end.isoformat()))
        cursor = window_end + timedelta(days=1)
    return windows


class GarminPersonalClient:
    def __init__(
        self,
        auth: Optional[GarminPersonalAuth] = None,
        *,
        session: Optional[HttpSession] = None,
        base_url: Optional[str] = None,
        timeout: float = 30.0,
        max_concurrency: Optional[int] = None,
        sleeper=time.sleep,
    ):
        self.auth = auth or GarminPersonalAuth()
        self.base_url = (base_url or personal_base_url()).rstrip("/")
        self.timeout = timeout
        self._session = session
        self._sleeper = sleeper
        limit = max_concurrency or settings.GARMIN_PERSONAL_MAX_CONCURRENCY
        self._gate = threading.BoundedSemaphore(limit)
        self._refresh_lock = threading.Lock()

    def _session_or_default(self) -> HttpSession:
        if self._session is None:
            import requests
            self._session = requests.Session()
        return self._session

    def get_json(self, path: str, params: Optional[dict[str, Any]] = None) -> Any:
        response = self._request(path, params=params, accept="application/json")
        if response.status_code == 204 or not (response.text or "").strip():
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise GarminPersonalError("Personal API returnerte ugyldig JSON") from exc

    def get_bytes(self, path: str) -> bytes:
        response = self._request(path, accept="application/zip, application/octet-stream, */*")
        return response.content or b""

    def search_activities(self, *, start: int = 0, limit: int = 20, start_date: Optional[str] = None, end_date: Optional[str] = None) -> list:
        params: dict[str, Any] = {"start": start, "limit": limit}
        if start_date:
            params["startDate"] = start_date
        if end_date:
            params["endDate"] = end_date
        payload = self.get_json("/activitylist-service/activities/search/activities", params)
        if payload is None:
            return []
        if not isinstance(payload, list):
            raise GarminPersonalError("Aktivitetssøk returnerte ikke en liste")
        return payload

    def get_activity(self, activity_id: int) -> Any:
        return self.get_json(f"/activity-service/activity/{activity_id}")

    def get_activity_workouts(self, activity_id: int) -> list:
        payload = self.get_json(f"/activity-service/activity/{activity_id}/workouts")
        if payload is None:
            return []
        if not isinstance(payload, list):
            raise GarminPersonalError("Workout-svar var ikke en liste")
        return payload

    def download_activity_zip(self, activity_id: int) -> bytes:
        return self.get_bytes(f"/download-service/files/activity/{activity_id}")

    def get_heart_rate_zones(self) -> Any:
        # Swagger default er generateDefaults=true. Standardsoner er ikke brukerens konfigurasjon.
        return self.get_json("/biometric-service/heartRateZones/v2", {"generateDefaults": "false"})

    def search_activities_paged(
        self,
        *,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        page_size: int = 99,
        max_pages: int = 5,
    ) -> list:
        """Hent aktivitetssider til en kort side eller sidegrensen. Swagger-default er limit 99."""
        rows: list = []
        start = 0
        for _ in range(max_pages):
            page = self.search_activities(
                start=start,
                limit=page_size,
                start_date=start_date,
                end_date=end_date,
            )
            rows.extend(page)
            if len(page) < page_size:
                break
            start += page_size
        return rows

    def get_daily_sleep(self, calendar_date: str) -> Any:
        return self.get_json("/sleep-service/sleep/dailySleep", {"date": calendar_date})

    def get_sleep_summaries(self, start_date: str, end_date: str) -> list:
        rows: list = []
        for window_start, window_end in split_inclusive_range(start_date, end_date, RANGE_LIMIT_DAYS["sleep_summaries"]):
            payload = self.get_json(
                "/sleep-service/sleep/dailySleepSummariesByDate",
                {"startDate": window_start, "endDate": window_end},
            )
            if isinstance(payload, list):
                rows.extend(payload)
        return rows

    def get_daily_heart_rate(self, calendar_date: str) -> Any:
        return self.get_json("/wellness-service/wellness/dailyHeartRate", {"date": calendar_date})

    def get_daily_hrv(self, calendar_date: str) -> Any:
        return self.get_json(f"/hrv-service/hrv/{calendar_date}")

    def get_body_battery(self, start_date: str, end_date: str) -> list:
        rows: list = []
        for window_start, window_end in split_inclusive_range(start_date, end_date, RANGE_LIMIT_DAYS["body_battery"]):
            payload = self.get_json(
                "/wellness-service/wellness/bodyBattery/reports/daily",
                {"startDate": window_start, "endDate": window_end},
            )
            if isinstance(payload, list):
                rows.extend(payload)
        return rows

    def get_daily_summary(self, calendar_date: str) -> Any:
        return self.get_json("/usersummary-service/usersummary/daily", {"calendarDate": calendar_date})

    def get_stress_daily(self, start_date: str, end_date: str) -> list:
        return self._ranged_list(
            "/usersummary-service/stats/stress/daily/{start}/{end}",
            start_date,
            end_date,
            RANGE_LIMIT_DAYS["stress"],
        )

    def get_steps_daily(self, start_date: str, end_date: str) -> list:
        return self._ranged_list(
            "/usersummary-service/stats/steps/daily/{start}/{end}",
            start_date,
            end_date,
            RANGE_LIMIT_DAYS["steps"],
        )

    def get_spo2(self, calendar_date: str) -> Any:
        return self.get_json(f"/wellness-service/wellness/daily/spo2acclimation/{calendar_date}")

    def get_vo2_daily(self, start_date: str, end_date: str) -> Any:
        return self.get_json(f"/metrics-service/metrics/maxmet/daily/{start_date}/{end_date}")

    def get_weight_all(self, start_date: str, end_date: str) -> list:
        rows: list = []
        for window_start, window_end in split_inclusive_range(start_date, end_date, RANGE_LIMIT_DAYS["weight_all"]):
            payload = self.get_json(f"/weight-service/weight/all/{window_start}/{window_end}")
            if isinstance(payload, list):
                rows.extend(payload)
        return rows

    def _ranged_list(self, template: str, start_date: str, end_date: str, max_days: int) -> list:
        rows: list = []
        for window_start, window_end in split_inclusive_range(start_date, end_date, max_days):
            payload = self.get_json(template.format(start=window_start, end=window_end))
            if isinstance(payload, list):
                rows.extend(payload)
        return rows

    def _request(self, path: str, *, params: Optional[dict[str, Any]] = None, accept: str) -> HttpResponse:
        query = f"?{urlencode(params)}" if params else ""
        url = f"{self.base_url}{path}{query}"
        refreshed = False
        attempt = 0
        while True:
            attempt += 1
            token = self.auth.obtain_token()
            with self._gate:
                try:
                    response = self._session_or_default().get(
                        url,
                        headers={"Accept": accept, "Authorization": f"Bearer {token.access_token}"},
                        timeout=self.timeout,
                    )
                except GarminPersonalError:
                    raise
                except Exception as exc:
                    if attempt >= TRANSIENT_ATTEMPTS:
                        raise GarminPersonalTransientError("Personal API-kallet feilet") from exc
                    self._sleeper(min(MAX_RETRY_WAIT_SECONDS, 2 ** (attempt - 1)))
                    continue
            status = int(response.status_code)
            logger.info("Personal API GET %s status=%s", path, status)
            if status == 401 and not refreshed:
                with self._refresh_lock:
                    self.auth.invalidate()
                    self.auth.obtain_token(force_refresh=True)
                refreshed = True
                continue
            if status == 401:
                raise GarminPersonalAuthError("Personal API avviste tokenet", status_code=401)
            if status == 403:
                raise GarminPersonalAccessError("Personal API nektet tilgang", status_code=403)
            if status == 404:
                raise GarminPersonalMissingDataError("Personal API fant ikke data", status_code=404)
            if status == 429:
                retry_after = parse_retry_after(getattr(response, "headers", None))
                if attempt >= TRANSIENT_ATTEMPTS:
                    raise GarminPersonalRateLimitError(
                        "Personal API rate limit",
                        retry_after_seconds=retry_after,
                    )
                wait = retry_after if retry_after is not None else 2 ** (attempt - 1)
                self._sleeper(min(MAX_RETRY_WAIT_SECONDS, max(0.0, wait)))
                continue
            if status >= 500:
                if attempt >= TRANSIENT_ATTEMPTS:
                    raise GarminPersonalTransientError("Personal API feilet midlertidig", status_code=status)
                self._sleeper(min(MAX_RETRY_WAIT_SECONDS, 2 ** (attempt - 1)))
                continue
            if status >= 400:
                raise GarminPersonalError("Personal API-kallet feilet", status_code=status)
            return response
