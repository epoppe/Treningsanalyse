from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

import requests


logger = logging.getLogger(__name__)


class OpenMeteoWeatherService:
    """Historisk fallback når Frost mangler stasjonsdata for tid og sted."""

    ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
    FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
    ARCHIVE_LAG_DAYS = 6
    HOURLY_FIELDS = (
        "temperature_2m",
        "relative_humidity_2m",
        "wind_speed_10m",
        "wind_direction_10m",
    )

    def __init__(self, user_agent: str, timeout_seconds: float = 10.0):
        self.user_agent = user_agent
        self.timeout_seconds = timeout_seconds
        self._cache: Dict[Tuple[float, float, str, str], Optional[Dict[str, Any]]] = {}

    async def get_weather_snapshot(
        self,
        *,
        target_time: datetime,
        latitude: float,
        longitude: float,
    ) -> Optional[Dict[str, Any]]:
        if target_time.tzinfo is None:
            target_time = target_time.replace(tzinfo=timezone.utc)
        else:
            target_time = target_time.astimezone(timezone.utc)

        payload = await self._get_hourly_payload(target_time, latitude, longitude)
        if not payload:
            return None
        return self._extract_weather_from_payload(payload, target_time)

    async def _get_hourly_payload(
        self,
        target_time: datetime,
        latitude: float,
        longitude: float,
    ) -> Optional[Dict[str, Any]]:
        endpoint = self._endpoint_for_time(target_time)
        cache_key = (
            round(float(latitude), 3),
            round(float(longitude), 3),
            target_time.date().isoformat(),
            endpoint,
        )
        if cache_key in self._cache:
            return self._cache[cache_key]

        day = target_time.date().isoformat()
        params = {
            "latitude": f"{float(latitude):.4f}",
            "longitude": f"{float(longitude):.4f}",
            "hourly": ",".join(self.HOURLY_FIELDS),
            "timezone": "UTC",
            "wind_speed_unit": "ms",
            "start_date": day,
            "end_date": day,
        }
        if endpoint == self.FORECAST_URL:
            params["past_days"] = "7"
        headers = {"User-Agent": self.user_agent}

        def _request() -> Dict[str, Any]:
            response = requests.get(
                endpoint,
                params=params,
                headers=headers,
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("Open-Meteo returnerte uventet payload")
            return payload

        try:
            payload = await asyncio.to_thread(_request)
        except Exception as exc:
            logger.warning(
                "Open-Meteo-værkall feilet for lat=%s lon=%s: %s",
                latitude,
                longitude,
                exc,
            )
            self._cache[cache_key] = None
            return None

        self._cache[cache_key] = payload
        return payload

    def _endpoint_for_time(self, target_time: datetime) -> str:
        cutoff = datetime.now(timezone.utc) - timedelta(days=self.ARCHIVE_LAG_DAYS)
        if target_time <= cutoff:
            return self.ARCHIVE_URL
        return self.FORECAST_URL

    def _extract_weather_from_payload(
        self,
        payload: Dict[str, Any],
        target_time: datetime,
    ) -> Optional[Dict[str, Any]]:
        hourly = payload.get("hourly") if isinstance(payload, dict) else None
        if not isinstance(hourly, dict):
            return None
        times = hourly.get("time")
        temperatures = hourly.get("temperature_2m")
        if not isinstance(times, list) or not isinstance(temperatures, list):
            return None

        best_index = None
        best_time = None
        best_distance = None
        for index, raw_time in enumerate(times):
            parsed_time = self._parse_time(raw_time)
            if parsed_time is None:
                continue
            distance = abs((parsed_time - target_time).total_seconds())
            if best_distance is None or distance < best_distance:
                best_index = index
                best_time = parsed_time
                best_distance = distance

        if best_index is None or best_time is None or best_distance is None:
            return None
        if best_distance > timedelta(minutes=90).total_seconds():
            return None

        temperature = self._value_at(temperatures, best_index)
        if temperature is None:
            return None

        return {
            "temperature": temperature,
            "wind_speed": self._value_at(hourly.get("wind_speed_10m"), best_index),
            "wind_direction": self._value_at(hourly.get("wind_direction_10m"), best_index),
            "humidity": self._value_at(hourly.get("relative_humidity_2m"), best_index),
            "weather_source": "open_meteo",
            "weather_reference_time": best_time.isoformat(),
        }

    @staticmethod
    def _value_at(values: Any, index: int) -> Optional[float]:
        if not isinstance(values, list) or index >= len(values):
            return None
        value = values[index]
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _parse_time(raw_time: Any) -> Optional[datetime]:
        if not isinstance(raw_time, str) or not raw_time:
            return None
        try:
            parsed_time = datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed_time.tzinfo is None:
            parsed_time = parsed_time.replace(tzinfo=timezone.utc)
        return parsed_time.astimezone(timezone.utc)
