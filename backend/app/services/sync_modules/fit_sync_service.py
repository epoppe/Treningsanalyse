from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
import asyncio
import logging
import re
import zipfile
import io
import xml.etree.ElementTree as ET

from fitparse import FitFile
from sqlalchemy import case, func

from ...database.models.activity import Activity, ActivityType
from ...services.route_analysis_service import RouteAnalysisService
from ...services.activity_data_validation import (
    max_hr_from_fit_records,
    validate_and_repair_activity,
)
from ...services.fit_record_normalizer import normalize_fit_records
from ...utils.activity_filters import is_indoor_type_key
from ..activity_time import activity_local_date
from ..phase_timing import measure_phase
from ..training_stress_service import activity_date_bounds
from .metric_isolation import DERIVED_METRICS_INCOMPLETE_FACTOR, IsolatedMetricCalculator

logger = logging.getLogger(__name__)


class FitSyncService:
    def __init__(self, sync_service: Any):
        self.sync_service = sync_service

    def extract_numeric_value(self, value) -> Optional[float]:
        if value is None:
            return None
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            match = re.search(r"[-+]?(?:\d*\.\d+|\d+)", value)
            if match:
                try:
                    return float(match.group())
                except ValueError:
                    return None
        return None

    def parse_fit_data(self, fit_data: bytes) -> Optional[dict]:
        if not fit_data:
            return None
        try:
            if fit_data.startswith(b"PK"):
                logger.info("FIT-data er en ZIP-fil, ekstrakterer FIT-fil...")
                try:
                    with zipfile.ZipFile(io.BytesIO(fit_data), "r") as zip_file:
                        fit_files = [name for name in zip_file.namelist() if name.lower().endswith(".fit")]
                        tcx_files = [name for name in zip_file.namelist() if name.lower().endswith(".tcx")]
                        if not fit_files and tcx_files:
                            tcx_filename = tcx_files[0]
                            logger.info(f"Ekstrakterer TCX-fil: {tcx_filename}")
                            return self.parse_tcx_data(zip_file.read(tcx_filename))
                        if not fit_files:
                            logger.warning("Ingen FIT- eller TCX-fil funnet i ZIP-arkivet")
                            return None
                        fit_filename = fit_files[0]
                        logger.info(f"Ekstrakterer FIT-fil: {fit_filename}")
                        fit_data = zip_file.read(fit_filename)
                except zipfile.BadZipFile:
                    logger.warning("Kunne ikke åpne som ZIP-fil, prøver som rå FIT-data")
                except Exception as exc:
                    logger.error(f"Feil ved ekstraksjon av ZIP-fil: {exc}")
                    return None

            fitfile = FitFile(io.BytesIO(fit_data))
            records = []
            total_ascent = None
            total_descent = None
            session_max_hr = None
            session_min_hr = None

            for message in fitfile.get_messages("session"):
                for field in message.fields:
                    if field.name == "total_ascent":
                        total_ascent = field.value
                    elif field.name == "total_descent":
                        total_descent = field.value
                    elif field.name == "max_heart_rate":
                        session_max_hr = self.extract_numeric_value(field.value)
                    elif field.name == "min_heart_rate":
                        session_min_hr = self.extract_numeric_value(field.value)

            for record in fitfile.get_messages("record"):
                parsed_record = {}
                for field in record.fields:
                    value = field.value
                    if field.name in ["position_lat", "position_long"] and value is not None:
                        value = value * (180 / (2**31))
                    elif hasattr(value, "isoformat"):
                        value = value.isoformat()
                    parsed_record[field.name] = value
                records.append(parsed_record)

            result = {"records": records}
            if total_ascent is not None:
                result["total_ascent"] = total_ascent
            if total_descent is not None:
                result["total_descent"] = total_descent
            if session_max_hr is not None:
                result["max_heart_rate"] = session_max_hr
            if session_min_hr is not None:
                result["min_heart_rate"] = session_min_hr

            logger.info(
                f"Parsed {len(records)} FIT-records, total_ascent={total_ascent}, total_descent={total_descent}"
            )
            return result
        except ImportError:
            logger.error("fitparse-biblioteket er ikke installert. Kan ikke parse FIT-data.")
            return None

    def parse_tcx_data(self, tcx_data: bytes) -> Optional[dict]:
        if not tcx_data:
            return None
        try:
            root = ET.fromstring(tcx_data)
            records = []
            total_ascent = 0.0
            total_descent = 0.0
            previous_altitude = None

            def local_name(tag: str) -> str:
                return tag.rsplit("}", 1)[-1]

            def child_text(element, name: str) -> Optional[str]:
                for child in list(element):
                    if local_name(child.tag) == name:
                        return child.text
                return None

            def nested_text(element, path: list[str]) -> Optional[str]:
                current = element
                for part in path:
                    current = next((child for child in list(current) if local_name(child.tag) == part), None)
                    if current is None:
                        return None
                return current.text

            for trackpoint in root.iter():
                if local_name(trackpoint.tag) != "Trackpoint":
                    continue
                timestamp = child_text(trackpoint, "Time")
                latitude = nested_text(trackpoint, ["Position", "LatitudeDegrees"])
                longitude = nested_text(trackpoint, ["Position", "LongitudeDegrees"])
                if not timestamp:
                    continue

                altitude = child_text(trackpoint, "AltitudeMeters")
                altitude_value = self.extract_numeric_value(altitude)
                if previous_altitude is not None and altitude_value is not None:
                    diff = altitude_value - previous_altitude
                    if diff > 0:
                        total_ascent += diff
                    elif diff < 0:
                        total_descent += abs(diff)
                if altitude_value is not None:
                    previous_altitude = altitude_value

                record = {
                    "timestamp": timestamp,
                    "position_lat": self.extract_numeric_value(latitude),
                    "position_long": self.extract_numeric_value(longitude),
                    "distance": self.extract_numeric_value(child_text(trackpoint, "DistanceMeters")),
                    "enhanced_altitude": altitude_value,
                    "heart_rate": self.extract_numeric_value(nested_text(trackpoint, ["HeartRateBpm", "Value"])),
                    "cadence": self.extract_numeric_value(child_text(trackpoint, "Cadence")),
                }
                records.append(record)

            result = {"records": records}
            if total_ascent > 0:
                result["total_ascent"] = total_ascent
            if total_descent > 0:
                result["total_descent"] = total_descent
            logger.info("Parsed %s TCX-trackpoints, total_ascent=%s, total_descent=%s", len(records), total_ascent, total_descent)
            return result
        except Exception as exc:
            logger.warning("Kunne ikke parse TCX-data: %s", exc)
            return None
        except BaseException as exc:
            logger.warning(f"Kunne ikke parse FIT-data: {exc}")
            return None

    def _to_parquet_records(self, activity_id: int, details_json: dict) -> list[dict]:
        parquet_records, _diagnostics = normalize_fit_records(activity_id, details_json)
        return parquet_records

    @staticmethod
    def _aggregate_metrics_counts(metrics_calculated: dict, metrics_result: dict | None) -> None:
        if not metrics_result:
            return
        if metrics_result.get("negative_split_calculated"):
            metrics_calculated["negative_split"] += 1
        if metrics_result.get("decoupling_calculated"):
            metrics_calculated["decoupling"] += 1
        if metrics_result.get("hrv_calculated"):
            metrics_calculated["hrv_available"] += 1
        if metrics_result.get("timed_out") or metrics_result.get("isolated_failure"):
            metrics_calculated["skipped"] = int(metrics_calculated.get("skipped", 0)) + 1
            metrics_calculated["metrics_confidence"] = "reduced"
            metrics_calculated["confidence_factor"] = DERIVED_METRICS_INCOMPLETE_FACTOR
        if metrics_result.get("snapshot_timed_out"):
            metrics_calculated["snapshot_timed_out"] = True
            metrics_calculated["metrics_confidence"] = "reduced"
            metrics_calculated["confidence_factor"] = DERIVED_METRICS_INCOMPLETE_FACTOR

    async def download_and_store_fit_file(
        self,
        activity_id: int,
        *,
        metrics_calculator: IsolatedMetricCalculator | None = None,
        defer_snapshots: bool = False,
        defer_segments: bool = False,
    ) -> tuple[bool, dict | None]:
        owned_calculator = False
        calculator = metrics_calculator
        try:
            logger.info(f"Laster ned FIT-data for aktivitet {activity_id}...")
            with measure_phase("fit_download"):
                fit_data = await self.sync_service.garmin_client.get_activity_details(activity_id)
            if not fit_data:
                logger.warning(f"Ingen FIT-data tilgjengelig for aktivitet {activity_id}")
                return False, None

            with measure_phase("fit_parse"):
                details_json = await asyncio.to_thread(self.parse_fit_data, fit_data)
            if not details_json or "records" not in details_json:
                logger.warning(f"Kunne ikke parse FIT-data for aktivitet {activity_id}")
                return False, None

            parquet_records = await asyncio.to_thread(self._to_parquet_records, activity_id, details_json)
            if not parquet_records:
                logger.warning(f"Ingen gyldige FIT-records funnet for aktivitet {activity_id}")
                return False, None

            await asyncio.to_thread(
                self.sync_service.storage.save_activity_details,
                parquet_records,
                replace_activity_ids=[activity_id],
            )
            logger.info(f"Lagret {len(parquet_records)} FIT-records for aktivitet {activity_id}")

            metrics_result = None
            activity = self.sync_service.db.query(Activity).filter_by(activity_id=activity_id).first()
            if activity:
                activity.detailed_metrics = details_json
                fit_max = details_json.get("max_heart_rate") or max_hr_from_fit_records(details_json)
                if fit_max is not None:
                    avg = activity.average_heart_rate
                    if avg is None or fit_max >= avg:
                        activity.max_heart_rate = fit_max
                fit_min = details_json.get("min_heart_rate")
                if fit_min is not None:
                    activity.min_heart_rate = fit_min
                validate_and_repair_activity(activity, storage=self.sync_service.storage)
                self.sync_service.db.commit()
                logger.info(f"Oppdaterte database med FIT-data for aktivitet {activity_id}")

                logger.info(f"Beregner metrics for aktivitet {activity_id} etter FIT-data nedlasting...")
                if calculator is None:
                    calculator = IsolatedMetricCalculator(self.sync_service.db)
                    owned_calculator = True
                metrics_result = await calculator.calculate_async(str(activity_id))
                if owned_calculator and not defer_snapshots:
                    snapshot = await calculator.recalculate_snapshots_async()
                    if not snapshot.get("ok"):
                        metrics_result = dict(metrics_result or {})
                        metrics_result["snapshot_timed_out"] = bool(snapshot.get("timed_out"))
                        metrics_result["snapshot_failed"] = True
                logger.info(
                    "Metrics-beregning for aktivitet %s: Negative split=%s, Decoupling=%s",
                    activity_id,
                    metrics_result.get("negative_split_calculated"),
                    metrics_result.get("decoupling_calculated"),
                )
                try:
                    route_result = RouteAnalysisService(self.sync_service.storage).analyze_activity(str(activity_id), self.sync_service.db)
                    logger.info("Ruteanalyse for aktivitet %s: %s", activity_id, route_result)
                except Exception as exc:
                    logger.warning("Kunne ikke beregne ruteanalyse for aktivitet %s: %s", activity_id, exc)
                try:
                    from app.services.segments.segment_index_service import SegmentIndexService

                    segment_result = SegmentIndexService(self.sync_service.storage).match_activity(
                        str(activity_id),
                        self.sync_service.db,
                    )
                    logger.info("Segmentmatching for aktivitet %s: %s", activity_id, segment_result)
                except Exception as exc:
                    logger.warning("Kunne ikke matche segmenter for aktivitet %s: %s", activity_id, exc)
                try:
                    from app.services.records.record_index_service import process_activity

                    record_result = process_activity(
                        self.sync_service.db,
                        self.sync_service.storage,
                        str(activity_id),
                        historical=False,
                    )
                    logger.info("Rekordanalyse for aktivitet %s: %s", activity_id, record_result.get("status"))
                except Exception as exc:
                    logger.warning("Kunne ikke oppdatere rekordarkiv for aktivitet %s: %s", activity_id, exc)
                try:
                    weather_changed = await self.sync_service.sync_activity_weather_for_activity(
                        str(activity_id),
                        force_refresh=True,
                    )
                    logger.info(
                        "Værberikelse for aktivitet %s: %s (temp=%s, vind=%s)",
                        activity_id,
                        weather_changed,
                        activity.temperature,
                        activity.wind_speed,
                    )
                except Exception as exc:
                    logger.warning("Kunne ikke berike vær for aktivitet %s: %s", activity_id, exc)
                if not defer_segments:
                    from .steady_segment_sync import run_steady_segment_batch

                    try:
                        segment_summary = await run_steady_segment_batch(
                            self.sync_service.db,
                            self.sync_service.storage,
                            [str(activity_id)],
                        )
                        metrics_result = dict(metrics_result or {})
                        metrics_result["steady_running_segments"] = segment_summary
                    except Exception as exc:
                        logger.warning(
                            "Segmentberegning feilet for aktivitet %s etter FIT-lagring: %s",
                            activity_id,
                            exc,
                        )
            return True, metrics_result
        except Exception as exc:
            self.sync_service.db.rollback()
            logger.error(f"Feil ved nedlasting av FIT-data for aktivitet {activity_id}: {exc}")
            return False, None
        finally:
            if owned_calculator and calculator is not None:
                calculator.close()

    def get_existing_fit_ids(self) -> set[int]:
        return {int(key) for key in self.sync_service.storage.existing_fit_ids() if key.isdecimal()}

    async def _missing_fit_ids(self, start=None, end=None, limit=None) -> list[int]:
        # activity_id er tekst i SQLite og heltall i Parquet. Ikke hent eller
        # deserialiser de store JSON-feltene bare for å teste om de har rader.
        existing = await asyncio.to_thread(self.get_existing_fit_ids)
        records = case(
            (func.json_valid(Activity.detailed_metrics) == 1,
             func.json_array_length(Activity.detailed_metrics, "$.records")),
            else_=0,
        )
        query = self.sync_service.db.query(
            Activity.activity_id, Activity.start_time, Activity.local_start_date,
            ActivityType.type_key, records.label("records"),
        ).outerjoin(ActivityType, ActivityType.id == Activity.activity_type_id)
        if start is not None:
            query = query.filter(activity_date_bounds(start.date(), end.date()))
        missing = []
        for row in query.order_by(Activity.start_time.desc()).yield_per(200):
            if is_indoor_type_key(row.type_key) or not row.activity_id.isdecimal():
                continue
            if start is not None and not start.date() <= activity_local_date(row) <= end.date():
                continue
            key = int(row.activity_id)
            if key not in existing or not row.records:
                missing.append(key)
                if limit and len(missing) >= limit:
                    break
        return missing

    async def download_fit_data_for_activities(self, activity_ids: list | None = None, limit: int | None = None):
        if not await self.sync_service.garmin_client.initialize():
            logger.error("Kunne ikke initialisere Garmin-klient for FIT-nedlasting.")
            return {"status": "Feil", "message": "Kunne ikke initialisere Garmin-klient"}
        try:
            if activity_ids is None:
                activity_ids = await self._missing_fit_ids(limit=limit)
            else:
                existing = await asyncio.to_thread(self.get_existing_fit_ids)
                activity_ids = [
                    key for key in dict.fromkeys(int(item) for item in activity_ids)
                    if key not in existing
                ]

            if not activity_ids:
                from .steady_segment_sync import run_steady_segment_batch

                segment_summary = await run_steady_segment_batch(
                    self.sync_service.db,
                    self.sync_service.storage,
                    [],
                )
                return {
                    "status": "Fullført",
                    "message": "Ingen aktiviteter mangler FIT-data",
                    "steady_running_segments": segment_summary,
                }

            success_count = 0
            total_count = len(activity_ids)
            metrics_calculated = {"negative_split": 0, "decoupling": 0, "hrv_available": 0, "skipped": 0}
            calculator = IsolatedMetricCalculator(self.sync_service.db)
            succeeded_ids = []

            try:
                for i, activity_id in enumerate(activity_ids):
                    logger.debug("Prosesserer aktivitet %s (%s/%s)", activity_id, i + 1, total_count)
                    ok, metrics_result = await self.download_and_store_fit_file(
                        activity_id,
                        metrics_calculator=calculator,
                        defer_snapshots=True,
                        defer_segments=True,
                    )
                    if ok:
                        success_count += 1
                        succeeded_ids.append(str(activity_id))
                        self._aggregate_metrics_counts(metrics_calculated, metrics_result)
                    await asyncio.sleep(0.5)
                snapshot = await calculator.recalculate_snapshots_async() if success_count else None
                if snapshot and not snapshot.get("ok"):
                    metrics_calculated["snapshot_failed"] = True
                    metrics_calculated["snapshot_timed_out"] = bool(snapshot.get("timed_out"))
                    metrics_calculated["metrics_confidence"] = "reduced"
                    metrics_calculated["confidence_factor"] = DERIVED_METRICS_INCOMPLETE_FACTOR
            finally:
                calculator.close()

            from .steady_segment_sync import empty_segment_summary, run_steady_segment_batch

            try:
                segment_summary = await run_steady_segment_batch(
                    self.sync_service.db,
                    self.sync_service.storage,
                    succeeded_ids,
                )
            except Exception:
                logger.exception("Segmentberegning feilet etter FIT-nedlasting")
                segment_summary = empty_segment_summary()
                segment_summary["segment_analysis_incomplete"] = True
                segment_summary["failed"] = 1

            message = f"Lastet ned FIT-data for {success_count} av {total_count} aktiviteter"
            logger.info(message)
            logger.info(
                "FIT-metrics beregnet: negative_split=%s, decoupling=%s, hrv=%s",
                metrics_calculated["negative_split"],
                metrics_calculated["decoupling"],
                metrics_calculated["hrv_available"],
            )
            return {
                "status": "Fullført",
                "message": message,
                "failed_count": total_count - success_count,
                "success_count": success_count,
                "total_count": total_count,
                "metrics_calculated": metrics_calculated,
                "steady_running_segments": segment_summary,
            }
        except Exception as exc:
            logger.error(f"Feil under FIT-data nedlasting: {exc}")
            return {"status": "Feil", "message": str(exc)}

    async def download_fit_data_for_period(self, start_date: datetime, end_date: datetime):
        try:
            ids = await self._missing_fit_ids(start_date, end_date)
            result = await self.download_fit_data_for_activities(ids)
            result["period"] = f"{start_date.date()} til {end_date.date()}"
            return result
        except Exception:
            logger.exception("Kunne ikke kontrollere FIT-data i perioden")
            return {"status": "Feil", "message": "Kunne ikke kontrollere lagrede FIT-data."}
