"""Importer for aktivitetsvær (Frost/MET).

Del av SyncService-oppdelingen: coordinator beholder offentlig API,
denne klassen eier vær-sampling og lagring.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import logging
import math
from typing import Any, Dict, List, Optional

import pandas as pd

from ...database.models.activity import Activity, ActivityRouteFingerprint
from ...database.models.sync_state import SyncState
from ...utils.activity_filters import is_indoor_activity
from ..temperature_quality import VERIFIED_WEATHER_SOURCES, finite_temperature

logger = logging.getLogger(__name__)

SOURCE_PRIORITY = ("met_frost", "met_locationforecast", "open_meteo")
MIN_SAMPLE_COVERAGE = 0.5
MAX_WEATHER_SAMPLES = 16
GPS_WINDOW_PADDING = timedelta(minutes=10)
MAX_GPS_SAMPLE_GAP = timedelta(minutes=15)
WEATHER_VALUE_FIELDS = (
    "temperature",
    "wind_speed",
    "wind_direction",
    "humidity",
    "weather_condition",
    "weather_source",
)


class WeatherSyncService:
    def __init__(self, sync_service: Any):
        self.sync_service = sync_service

    @property
    def db(self):
        return self.sync_service.db

    @property
    def storage(self):
        return self.sync_service.storage

    @property
    def weather_service(self):
        return self.sync_service.weather_service

    @property
    def frost_weather_service(self):
        return self.sync_service.frost_weather_service

    @property
    def open_meteo_weather_service(self):
        return getattr(self.sync_service, "open_meteo_weather_service", None)

    def activity_weather_altitude(self, activity: Activity) -> Optional[float]:
        values = [
            float(value)
            for value in (activity.min_elevation, activity.max_elevation)
            if value is not None
        ]
        if not values:
            return None
        return sum(values) / len(values)

    @staticmethod
    def _activity_window(
        activity: Activity,
        activity_time: Optional[datetime],
    ) -> Optional[tuple[datetime, datetime]]:
        if activity_time is None:
            return None
        duration_seconds = None
        for attr in ("duration", "elapsed_duration", "moving_duration"):
            value = getattr(activity, attr, None)
            if value is None:
                continue
            try:
                duration_seconds = float(value)
            except (TypeError, ValueError):
                continue
            if duration_seconds > 0:
                break
        if duration_seconds is None or duration_seconds <= 0:
            duration_seconds = 3 * 3600
        start = activity_time - GPS_WINDOW_PADDING
        end = activity_time + timedelta(seconds=duration_seconds) + GPS_WINDOW_PADDING
        return start, end

    def _filter_gps_to_activity_window(
        self,
        frame: pd.DataFrame,
        activity: Activity,
        activity_time: Optional[datetime],
    ) -> pd.DataFrame:
        window = self._activity_window(activity, activity_time)
        if window is None or frame.empty:
            return frame
        start, end = window
        mask = (frame["timestamp"] >= pd.Timestamp(start)) & (frame["timestamp"] <= pd.Timestamp(end))
        filtered = frame.loc[mask]
        if filtered.empty:
            logger.debug(
                "Vær-GPS for %s lå utenfor aktivitetsvinduet og ble forkastet",
                activity.activity_id,
            )
        return filtered

    @staticmethod
    def _limit_sample_points(points: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if len(points) <= MAX_WEATHER_SAMPLES:
            return points
        last_index = len(points) - 1
        chosen = {
            round(index * last_index / (MAX_WEATHER_SAMPLES - 1))
            for index in range(MAX_WEATHER_SAMPLES)
        }
        return [points[index] for index in sorted(chosen)]

    @staticmethod
    def _valid_coordinates(latitude: Any, longitude: Any) -> bool:
        try:
            lat = float(latitude)
            lon = float(longitude)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(lat) or not math.isfinite(lon):
            return False
        if abs(lat) < 1e-6 and abs(lon) < 1e-6:
            return False
        return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0

    @staticmethod
    def _fingerprint_coordinates(route: ActivityRouteFingerprint) -> tuple[Optional[float], Optional[float]]:
        if WeatherSyncService._valid_coordinates(route.centroid_latitude, route.centroid_longitude):
            return route.centroid_latitude, route.centroid_longitude
        if WeatherSyncService._valid_coordinates(route.start_latitude, route.start_longitude):
            return route.start_latitude, route.start_longitude
        return None, None

    def _clear_verified_weather(self, activity: Activity, *, commit: bool = True) -> bool:
        if activity.weather_source not in VERIFIED_WEATHER_SOURCES:
            return False
        changed = False
        for attr in WEATHER_VALUE_FIELDS:
            if getattr(activity, attr, None) is not None:
                setattr(activity, attr, None)
                changed = True
        if changed and commit:
            self.db.commit()
        return changed

    def _has_fit_gps(self, activity: Activity) -> bool:
        details = self.get_activity_details_frame(str(activity.activity_id))
        if details is None or not {"latitude", "longitude"}.issubset(details.columns):
            return False
        return not details.dropna(subset=["latitude", "longitude"]).empty

    def activity_route_fingerprint(self, activity_id: str) -> Optional[ActivityRouteFingerprint]:
        return (
            self.db.query(ActivityRouteFingerprint)
            .filter_by(activity_id=str(activity_id))
            .first()
        )

    def get_activity_details_frame(self, activity_id: str) -> Optional[pd.DataFrame]:
        try:
            try:
                details = self.storage.get_activity_details(int(activity_id))
            except (TypeError, ValueError):
                details = self.storage.get_activity_details(activity_id)  # type: ignore[arg-type]
        except Exception as exc:
            logger.debug(
                "Kunne ikke hente aktivitetsdetaljer for værsampling %s: %s",
                activity_id,
                exc,
            )
            return None

        if details is None or details.empty:
            return None
        return details.copy()

    def build_weather_sample_points(
        self,
        activity: Activity,
        *,
        interval_minutes: int = 15,
    ) -> List[Dict[str, Any]]:
        details = self.get_activity_details_frame(str(activity.activity_id))
        activity_time = activity.start_time
        if activity_time is not None and activity_time.tzinfo is None:
            activity_time = activity_time.replace(tzinfo=timezone.utc)
        if details is not None and {"timestamp", "latitude", "longitude"}.issubset(details.columns):
            valid = details.dropna(subset=["timestamp", "latitude", "longitude"]).copy()
            if not valid.empty:
                valid["timestamp"] = pd.to_datetime(valid["timestamp"], errors="coerce", utc=True)
                valid = valid.dropna(subset=["timestamp"]).sort_values("timestamp")
                valid = self._filter_gps_to_activity_window(valid, activity, activity_time)
                if not valid.empty:
                    detail_points = [
                        {
                            "target_time": row.timestamp.to_pydatetime().astimezone(timezone.utc),
                            "latitude": float(row.latitude),
                            "longitude": float(row.longitude),
                        }
                        for row in valid.itertuples(index=False)
                        if self._valid_coordinates(row.latitude, row.longitude)
                    ]
                    if not detail_points:
                        valid = valid.iloc[0:0]
                if not valid.empty and detail_points:
                    window = self._activity_window(activity, activity_time)
                    if window is not None and activity_time is not None:
                        duration_seconds = (window[1] - window[0]).total_seconds() - (2 * GPS_WINDOW_PADDING.total_seconds())
                        start_time = activity_time
                        end_time = activity_time + timedelta(seconds=max(duration_seconds, 0))
                    else:
                        start_time = detail_points[0]["target_time"]
                        end_time = detail_points[-1]["target_time"]
                    sample_targets: List[datetime] = []
                    current_time = start_time
                    interval = timedelta(minutes=interval_minutes)
                    while current_time <= end_time:
                        sample_targets.append(current_time)
                        current_time += interval
                    if sample_targets and sample_targets[-1] != end_time:
                        sample_targets.append(end_time)
                    elif not sample_targets:
                        sample_targets = [start_time]

                    selected: List[Dict[str, Any]] = []
                    used_keys = set()
                    for target_time in sample_targets:
                        nearest = min(
                            detail_points,
                            key=lambda point: abs(
                                (point["target_time"] - target_time).total_seconds()
                            ),
                        )
                        gps_gap = abs((nearest["target_time"] - target_time).total_seconds())
                        if gps_gap > MAX_GPS_SAMPLE_GAP.total_seconds():
                            continue
                        if not self._valid_coordinates(nearest["latitude"], nearest["longitude"]):
                            continue
                        sample = {
                            "target_time": target_time,
                            "latitude": nearest["latitude"],
                            "longitude": nearest["longitude"],
                        }
                        key = (
                            sample["target_time"].isoformat(),
                            round(sample["latitude"], 5),
                            round(sample["longitude"], 5),
                        )
                        if key in used_keys:
                            continue
                        used_keys.add(key)
                        selected.append(sample)
                    if selected:
                        return self._limit_sample_points(selected)

        if activity_time is None:
            return []

        route = self.activity_route_fingerprint(str(activity.activity_id))
        if route is not None:
            latitude, longitude = self._fingerprint_coordinates(route)
            if latitude is not None and longitude is not None:
                return [
                    {
                        "target_time": activity_time,
                        "latitude": float(latitude),
                        "longitude": float(longitude),
                    }
                ]

        return []

    async def get_weather_for_sample_point(
        self,
        *,
        target_time: datetime,
        latitude: float,
        longitude: float,
        altitude: Optional[float],
    ) -> Optional[Dict[str, Any]]:
        weather = None
        if self.frost_weather_service.enabled:
            weather = await self.frost_weather_service.get_weather_snapshot(
                target_time=target_time,
                latitude=latitude,
                longitude=longitude,
                altitude=altitude,
            )
        if weather is None:
            weather = await self.weather_service.get_weather_snapshot(
                target_time=target_time,
                latitude=latitude,
                longitude=longitude,
                altitude=altitude,
            )
        if weather is None and self.open_meteo_weather_service is not None:
            weather = await self.open_meteo_weather_service.get_weather_snapshot(
                target_time=target_time,
                latitude=latitude,
                longitude=longitude,
            )
        return weather

    @staticmethod
    def aggregate_weather_snapshots(
        snapshots: List[Dict[str, Any]],
        *,
        attempted_samples: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        if not snapshots:
            return None

        snapshots = WeatherSyncService._select_consistent_source_snapshots(snapshots)
        if not snapshots:
            return None
        temperature_samples = [
            snapshot
            for snapshot in snapshots
            if finite_temperature(snapshot.get("temperature")) is not None
        ]
        if attempted_samples and attempted_samples >= 3:
            required = max(1, int(math.ceil(attempted_samples * MIN_SAMPLE_COVERAGE)))
            if len(temperature_samples) < required:
                return None

        result: Dict[str, Any] = {}
        for field in ("temperature", "wind_speed", "humidity"):
            values = [
                float(snapshot[field])
                for snapshot in snapshots
                if snapshot.get(field) is not None
            ]
            if values:
                result[field] = sum(values) / len(values)

        directions = [
            float(snapshot["wind_direction"])
            for snapshot in snapshots
            if snapshot.get("wind_direction") is not None
        ]
        if directions:
            if len(directions) == 1:
                result["wind_direction"] = directions[0]
            else:
                sin_sum = sum(math.sin(math.radians(direction)) for direction in directions)
                cos_sum = sum(math.cos(math.radians(direction)) for direction in directions)
                angle = math.degrees(
                    math.atan2(sin_sum / len(directions), cos_sum / len(directions))
                )
                if angle < 0:
                    angle += 360.0
                result["wind_direction"] = angle

        conditions = [
            snapshot.get("weather_condition")
            for snapshot in snapshots
            if snapshot.get("weather_condition")
        ]
        if conditions:
            result["weather_condition"] = Counter(conditions).most_common(1)[0][0]

        sources = [
            snapshot.get("weather_source")
            for snapshot in snapshots
            if snapshot.get("weather_source") in VERIFIED_WEATHER_SOURCES
            and finite_temperature(snapshot.get("temperature")) is not None
        ]
        if sources and finite_temperature(result.get("temperature")) is not None:
            result["weather_source"] = Counter(sources).most_common(1)[0][0]

        return result if result else None

    @staticmethod
    def _select_consistent_source_snapshots(
        snapshots: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        for source in SOURCE_PRIORITY:
            selected = [
                snapshot
                for snapshot in snapshots
                if snapshot.get("weather_source") == source
                and finite_temperature(snapshot.get("temperature")) is not None
            ]
            if selected:
                return selected
        temperature_snapshots = [
            snapshot
            for snapshot in snapshots
            if finite_temperature(snapshot.get("temperature")) is not None
        ]
        if temperature_snapshots:
            return temperature_snapshots
        return [
            snapshot
            for snapshot in snapshots
            if finite_temperature(snapshot.get("temperature")) is None
        ]

    def apply_garmin_list_weather_if_missing(self, activity: Activity) -> bool:
        """Ingen JSON-fallback: temperatur settes i Activity-kolonner ved sync."""
        return False

    async def sync_activity_weather_for_activity(
        self,
        activity_id: str,
        *,
        force_refresh: bool = False,
    ) -> bool:
        activity = self.db.query(Activity).filter_by(activity_id=str(activity_id)).first()
        if activity is None:
            return False

        has_verified_weather = (
            activity.weather_source in VERIFIED_WEATHER_SOURCES
            and finite_temperature(activity.temperature) is not None
        )
        if has_verified_weather and not force_refresh:
            return False

        activity_time = activity.start_time
        if activity_time is None:
            logger.debug("Vær hoppet over %s: mangler start_time", activity_id)
            return False
        if activity_time.tzinfo is None:
            activity_time = activity_time.replace(tzinfo=timezone.utc)

        if is_indoor_activity(activity):
            logger.debug("Vær hoppet over %s: innendørs aktivitet", activity_id)
            if force_refresh:
                return self._clear_verified_weather(activity)
            return False

        sample_points = self.build_weather_sample_points(activity)
        if not sample_points:
            logger.debug("Vær hoppet over %s: ingen GPS-punkter for sampling", activity_id)
            if force_refresh and activity.weather_source in VERIFIED_WEATHER_SOURCES:
                return self._clear_verified_weather(activity)
            return self.apply_garmin_list_weather_if_missing(activity)

        snapshots: List[Dict[str, Any]] = []
        altitude = self.activity_weather_altitude(activity)
        for sample in sample_points:
            weather = await self.get_weather_for_sample_point(
                target_time=sample["target_time"],
                latitude=float(sample["latitude"]),
                longitude=float(sample["longitude"]),
                altitude=altitude,
            )
            if weather:
                snapshots.append(weather)

        weather = self.aggregate_weather_snapshots(
            snapshots,
            attempted_samples=len(sample_points),
        )
        changed = False
        if weather:
            for source_key, attr in (
                ("temperature", "temperature"),
                ("wind_speed", "wind_speed"),
                ("wind_direction", "wind_direction"),
                ("humidity", "humidity"),
                ("weather_condition", "weather_condition"),
                ("weather_source", "weather_source"),
            ):
                value = weather.get(source_key)
                if source_key == "weather_source" and finite_temperature(weather.get("temperature")) is None:
                    continue
                if source_key == "temperature" and finite_temperature(value) is None:
                    continue
                if value is not None and getattr(activity, attr, None) != value:
                    setattr(activity, attr, value)
                    changed = True
        elif force_refresh and activity.weather_source in VERIFIED_WEATHER_SOURCES:
            changed = self._clear_verified_weather(activity, commit=False)
        elif activity.temperature is None:
            changed = self.apply_garmin_list_weather_if_missing(activity)

        if changed:
            self.db.commit()
        elif not weather and activity.temperature is None:
            if not self.frost_weather_service.enabled:
                logger.debug(
                    "Vær-API ga ingen data for %s (Frost, MET locationforecast og Open-Meteo "
                    "ga ingen historisk verdi)",
                    activity_id,
                )
        return changed

    async def sync_activity_weather(
        self,
        start_date: datetime,
        end_date: datetime,
        force_refresh_recent: bool = False,
        ignore_sync_state: bool = False,
        force_refresh_all: bool = False,
        skip_existing_local: bool = False,
    ) -> dict:
        # Inkrementell synkstatus skal ikke hoppe over aktiviteter som mangler
        # dokumentert Frost/MET-kilde. Allerede verifiserte rader hoppes over per aktivitet.
        effective_start = start_date
        if effective_start > end_date:
            return {
                "status": "Fullført",
                "updated_count": 0,
                "skipped_count": 0,
                "failed_count": 0,
            }

        activities = (
            self.db.query(Activity)
            .filter(Activity.start_time >= effective_start, Activity.start_time <= end_date)
            .order_by(Activity.start_time.asc())
            .all()
        )

        updated_count = 0
        skipped_count = 0
        failed_count = 0
        recent_cutoff = datetime.now(timezone.utc) - timedelta(days=2)

        for activity in activities:
            activity_time = activity.start_time
            if activity_time is None:
                skipped_count += 1
                continue
            if activity_time.tzinfo is None:
                activity_time = activity_time.replace(tzinfo=timezone.utc)
            is_recent = activity_time >= recent_cutoff
            has_verified_weather = (
                activity.weather_source in VERIFIED_WEATHER_SOURCES
                and finite_temperature(activity.temperature) is not None
            )
            refresh_this = force_refresh_all or (force_refresh_recent and is_recent)
            has_local_temperature = finite_temperature(activity.temperature) is not None
            if skip_existing_local and has_local_temperature and not refresh_this:
                skipped_count += 1
                continue
            if has_verified_weather and not refresh_this:
                skipped_count += 1
                continue

            try:
                changed = await self.sync_activity_weather_for_activity(
                    str(activity.activity_id),
                    force_refresh=refresh_this,
                )
                if changed:
                    updated_count += 1
                else:
                    skipped_count += 1
            except Exception as exc:
                logger.warning(
                    "Kunne ikke synkronisere vær for aktivitet %s: %s",
                    activity.activity_id,
                    exc,
                )
                failed_count += 1
            processed = updated_count + skipped_count + failed_count
            if processed % 25 == 0:
                logger.info(
                    "Værsynk fremdrift %s/%s oppdatert=%s hoppet=%s feilet=%s",
                    processed,
                    len(activities),
                    updated_count,
                    skipped_count,
                    failed_count,
                )

        try:
            state = self.db.query(SyncState).filter_by(key="activity_weather").first()
            if not state:
                state = SyncState(key="activity_weather")
                self.db.add(state)
            state.last_synced_date = end_date.date()
            state.last_synced_at = datetime.now(timezone.utc)
            self.db.commit()
        except Exception as exc:
            logger.warning("Kunne ikke oppdatere SyncState for activity_weather: %s", exc)

        return {
            "status": "Fullført",
            "updated_count": updated_count,
            "skipped_count": skipped_count,
            "failed_count": failed_count,
            "period": {"start": str(effective_start.date()), "end": str(end_date.date())},
        }
