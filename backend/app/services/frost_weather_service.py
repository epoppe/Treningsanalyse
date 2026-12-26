from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

import requests


logger = logging.getLogger(__name__)


class FrostWeatherService:
    """Henter historiske observasjoner fra MET Frost."""

    SOURCES_URL = "https://frost.met.no/sources/v0.jsonld"
    OBSERVATIONS_URL = "https://frost.met.no/observations/v0.jsonld"
    AVAILABLE_TIMESERIES_URL = "https://frost.met.no/observations/availableTimeSeries/v0.jsonld"
    TEMPERATURE_ELEMENT = "air_temperature"
    OPTIONAL_ELEMENTS = (
        "wind_speed",
        "wind_from_direction",
        "relative_humidity",
    )
    ELEMENTS = (TEMPERATURE_ELEMENT, *OPTIONAL_ELEMENTS)
    NEAREST_SOURCE_COUNT = 10
    MAX_SOURCE_ATTEMPTS = 6
    MAX_STATION_DISTANCE_KM = 40.0
    PREFERRED_STATION_DISTANCE_KM = 20.0
    PREFERRED_ELEVATION_DIFF_M = 250.0
    MAX_ELEVATION_DIFF_M = 400.0
    MAX_OBSERVATION_AGE = timedelta(minutes=90)
    MAX_QUALITY_CODE = 4
    ELEVATION_PENALTY_METERS = 150.0
    NO_DATA_STATUS_CODES = frozenset({404, 412})

    def __init__(self, client_id: str, timeout_seconds: float = 10.0):
        self.client_id = client_id.strip()
        self.timeout_seconds = timeout_seconds
        self._source_cache: Dict[Tuple[float, float, str], List[Dict[str, Any]]] = {}
        self._timeseries_cache: Dict[Tuple[str, str], Optional[set[str]]] = {}
        self._observation_cache: Dict[Tuple[str, str, str, str], Optional[List[Dict[str, Any]]]] = {}

    @property
    def enabled(self) -> bool:
        return bool(self.client_id)

    async def get_weather_snapshot(
        self,
        *,
        target_time: datetime,
        latitude: float,
        longitude: float,
        altitude: Optional[float] = None,
    ) -> Optional[Dict[str, Any]]:
        if not self.enabled:
            return None

        if target_time.tzinfo is None:
            target_time = target_time.replace(tzinfo=timezone.utc)
        else:
            target_time = target_time.astimezone(timezone.utc)

        sources = await self._get_nearest_sources(latitude, longitude, target_time)
        candidates: List[Dict[str, Any]] = []
        for source in sources[: self.MAX_SOURCE_ATTEMPTS]:
            snapshot = await self._get_observations(source["id"], target_time)
            if snapshot is None:
                continue
            snapshot["weather_station_distance_km"] = source.get("distance_km")
            snapshot["weather_station_masl"] = source.get("masl")
            if not self._is_acceptable_station(snapshot, altitude):
                continue
            candidates.append(snapshot)
            if self._is_preferred_station(snapshot, altitude):
                snapshot.pop("weather_station_masl", None)
                return snapshot
        if not candidates:
            return None
        best = min(candidates, key=lambda item: self._station_score(item, altitude))
        best.pop("weather_station_masl", None)
        return best

    async def _get_nearest_sources(
        self,
        latitude: float,
        longitude: float,
        target_time: datetime,
    ) -> List[Dict[str, Any]]:
        cache_key = (
            round(float(latitude), 3),
            round(float(longitude), 3),
            target_time.date().isoformat(),
        )
        cached = self._source_cache.get(cache_key)
        if cached is not None:
            return cached

        params = {
            "types": "SensorSystem",
            "elements": self.TEMPERATURE_ELEMENT,
            "geometry": f"nearest(POINT({float(longitude):.4f} {float(latitude):.4f}))",
            "nearestmaxcount": str(self.NEAREST_SOURCE_COUNT),
            "validtime": target_time.date().isoformat(),
            "fields": "id,name,geometry,distance,validFrom,validTo,countryCode,masl",
        }
        status, payload = await self._get_json(self.SOURCES_URL, params, context="source lookup")
        if status == "error":
            return []
        data = payload.get("data") if isinstance(payload, dict) else None
        sources: List[Dict[str, Any]] = []
        if isinstance(data, list):
            for item in data:
                if not isinstance(item, dict):
                    continue
                source_id = item.get("id")
                if not source_id:
                    continue
                distance = item.get("distance")
                try:
                    distance_km = float(distance) if distance is not None else None
                except (TypeError, ValueError):
                    distance_km = None
                if distance_km is not None and distance_km > self.MAX_STATION_DISTANCE_KM:
                    continue
                sources.append(
                    {
                        "id": str(source_id),
                        "distance_km": distance_km,
                        "masl": self._parse_masl(item.get("masl")),
                    }
                )

        self._source_cache[cache_key] = sources
        return sources

    async def _available_elements(
        self,
        source_id: str,
        target_time: datetime,
    ) -> Optional[set[str]]:
        cache_key = (source_id, target_time.date().isoformat())
        if cache_key in self._timeseries_cache:
            return self._timeseries_cache[cache_key]

        day = target_time.date()
        params = {
            "sources": source_id,
            "referencetime": f"{day.isoformat()}/{(day + timedelta(days=1)).isoformat()}",
            "elements": ",".join(self.ELEMENTS),
        }
        status, payload = await self._get_json(
            self.AVAILABLE_TIMESERIES_URL,
            params,
            context=f"availableTimeSeries {source_id}",
        )
        if status == "error":
            return None
        if status == "no_data" or payload is None:
            # 404/412 betyr at stasjonen ikke har disse seriene den dagen.
            self._timeseries_cache[cache_key] = set()
            return set()

        data = payload.get("data") if isinstance(payload, dict) else None
        elements: set[str] = set()
        window_start = target_time - self.MAX_OBSERVATION_AGE
        window_end = target_time + self.MAX_OBSERVATION_AGE
        if isinstance(data, list):
            for item in data:
                if not isinstance(item, dict):
                    continue
                element_id = item.get("elementId")
                if element_id not in self.ELEMENTS:
                    continue
                if self._series_overlaps(item, window_start, window_end):
                    elements.add(str(element_id))
        self._timeseries_cache[cache_key] = elements
        return elements

    async def _get_observations(
        self,
        source_id: str,
        target_time: datetime,
    ) -> Optional[Dict[str, Any]]:
        available = await self._available_elements(source_id, target_time)
        if available is not None and self.TEMPERATURE_ELEMENT not in available:
            return None

        start_time = (target_time - timedelta(hours=2)).replace(microsecond=0)
        end_time = (target_time + timedelta(hours=2)).replace(microsecond=0)
        temperature_rows = await self._get_element_observations(
            source_id,
            self.TEMPERATURE_ELEMENT,
            start_time,
            end_time,
        )
        temperature = self._closest_observation(temperature_rows, target_time)
        if temperature is None:
            return None

        values: Dict[str, Any] = {self.TEMPERATURE_ELEMENT: temperature["value"]}
        reference_time = temperature["reference_time"]
        optional_elements = [
            element
            for element in self.OPTIONAL_ELEMENTS
            if available is None or element in available
        ]
        for element in optional_elements:
            rows = await self._get_element_observations(source_id, element, start_time, end_time)
            closest = self._closest_observation(rows, target_time)
            if closest is not None:
                values[element] = closest["value"]

        if values.get("wind_from_direction") == -3:
            values["wind_from_direction"] = None

        return {
            "temperature": values.get(self.TEMPERATURE_ELEMENT),
            "wind_speed": values.get("wind_speed"),
            "wind_direction": values.get("wind_from_direction"),
            "humidity": values.get("relative_humidity"),
            "weather_source": "met_frost",
            "weather_reference_time": reference_time,
            "weather_station_id": source_id,
        }

    async def _get_element_observations(
        self,
        source_id: str,
        element: str,
        start_time: datetime,
        end_time: datetime,
    ) -> Optional[List[Dict[str, Any]]]:
        rounded_start = start_time.replace(minute=0, second=0, microsecond=0)
        rounded_end = (end_time.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
        cache_key = (
            source_id,
            element,
            rounded_start.isoformat(),
            rounded_end.isoformat(),
        )
        if cache_key in self._observation_cache:
            return self._observation_cache[cache_key]

        params = {
            "sources": source_id,
            "elements": element,
            "referencetime": f"{rounded_start.isoformat()}/{rounded_end.isoformat()}",
            "timeoffsets": "default",
            "levels": "default",
            "qualities": "0,1,2,3,4",
        }
        status, payload = await self._get_json(
            self.OBSERVATIONS_URL,
            params,
            context=f"observations {source_id} {element}",
        )
        if status == "error":
            return None
        rows = self._extract_observation_rows(payload, element) if payload else None
        self._observation_cache[cache_key] = rows
        return rows

    async def _get_json(
        self,
        url: str,
        params: Dict[str, str],
        *,
        context: str,
    ) -> Tuple[str, Optional[Dict[str, Any]]]:
        def _request() -> Tuple[int, Optional[Dict[str, Any]]]:
            response = requests.get(
                url,
                params=params,
                auth=(self.client_id, ""),
                timeout=self.timeout_seconds,
            )
            payload: Optional[Dict[str, Any]]
            try:
                parsed = response.json()
                payload = parsed if isinstance(parsed, dict) else None
            except ValueError:
                payload = None
            return response.status_code, payload

        try:
            status_code, payload = await asyncio.to_thread(_request)
        except Exception as exc:
            logger.warning("Frost-kall feilet (%s): %s", context, exc)
            return "error", None

        if status_code in self.NO_DATA_STATUS_CODES:
            logger.debug("Frost har ingen data for %s (HTTP %s)", context, status_code)
            return "no_data", None
        if status_code >= 400:
            logger.warning("Frost-kall feilet (%s): HTTP %s", context, status_code)
            return "error", None
        return "ok", payload

    @staticmethod
    def _series_overlaps(
        item: Dict[str, Any],
        window_start: datetime,
        window_end: datetime,
    ) -> bool:
        valid_from = FrostWeatherService._parse_time(item.get("validFrom"))
        valid_to = FrostWeatherService._parse_time(item.get("validTo"))
        if valid_from is not None and valid_from > window_end:
            return False
        if valid_to is not None and valid_to < window_start:
            return False
        return True

    @staticmethod
    def _extract_observation_rows(
        payload: Optional[Dict[str, Any]],
        element: str,
    ) -> Optional[List[Dict[str, Any]]]:
        if not isinstance(payload, dict):
            return None
        data = payload.get("data")
        if not isinstance(data, list) or not data:
            return None

        rows: List[Dict[str, Any]] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            parsed_time = FrostWeatherService._parse_time(item.get("referenceTime"))
            if parsed_time is None:
                continue
            observations = item.get("observations")
            if not isinstance(observations, list):
                continue
            for obs in observations:
                if not isinstance(obs, dict):
                    continue
                if obs.get("elementId") != element:
                    continue
                value = obs.get("value")
                if value is None:
                    continue
                quality = obs.get("qualityCode")
                if quality is not None:
                    try:
                        if int(quality) > FrostWeatherService.MAX_QUALITY_CODE:
                            continue
                    except (TypeError, ValueError):
                        continue
                rows.append(
                    {
                        "reference_time": item.get("referenceTime"),
                        "parsed_time": parsed_time,
                        "value": value,
                    }
                )
        return rows or None

    def _closest_observation(
        self,
        rows: Optional[Sequence[Dict[str, Any]]],
        target_time: datetime,
    ) -> Optional[Dict[str, Any]]:
        if not rows:
            return None
        best = None
        best_distance = None
        for row in rows:
            parsed_time = row.get("parsed_time")
            if not isinstance(parsed_time, datetime):
                continue
            distance = abs((parsed_time - target_time).total_seconds())
            if best_distance is None or distance < best_distance:
                best = row
                best_distance = distance
        if best is None or best_distance is None:
            return None
        if best_distance > self.MAX_OBSERVATION_AGE.total_seconds():
            return None
        return best

    def _is_acceptable_station(self, snapshot: Dict[str, Any], altitude: Optional[float]) -> bool:
        distance = snapshot.get("weather_station_distance_km")
        if distance is not None and float(distance) > self.MAX_STATION_DISTANCE_KM:
            return False
        masl = snapshot.get("weather_station_masl")
        if altitude is None or masl is None:
            return True
        elevation_diff = abs(float(altitude) - float(masl))
        if elevation_diff > self.MAX_ELEVATION_DIFF_M:
            return False
        if (
            distance is not None
            and float(distance) > self.PREFERRED_STATION_DISTANCE_KM
            and elevation_diff > self.PREFERRED_ELEVATION_DIFF_M
        ):
            return False
        return True

    def _is_preferred_station(self, snapshot: Dict[str, Any], altitude: Optional[float]) -> bool:
        if not self._is_acceptable_station(snapshot, altitude):
            return False
        distance = snapshot.get("weather_station_distance_km")
        if distance is None or float(distance) > self.PREFERRED_STATION_DISTANCE_KM:
            return False
        masl = snapshot.get("weather_station_masl")
        if altitude is None or masl is None:
            return True
        return abs(float(altitude) - float(masl)) <= self.PREFERRED_ELEVATION_DIFF_M

    def _station_score(self, snapshot: Dict[str, Any], altitude: Optional[float]) -> float:
        distance = snapshot.get("weather_station_distance_km")
        score = float(distance) if distance is not None else 0.0
        masl = snapshot.get("weather_station_masl")
        if altitude is not None and masl is not None:
            score += abs(float(altitude) - float(masl)) / self.ELEVATION_PENALTY_METERS
        return score

    @staticmethod
    def _parse_masl(raw_masl: Any) -> Optional[float]:
        if raw_masl is None:
            return None
        if isinstance(raw_masl, dict):
            raw_masl = raw_masl.get("value")
        try:
            return float(raw_masl)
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
