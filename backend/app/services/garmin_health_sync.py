"""Ordinær og historisk synk av utvidede Garmin-helsedata."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..database.models.garmin_health import GarminDailyWellness, GarminHistoryCheckpoint
from ..database.models.health_data_missing import HealthDataMissing
from ..database.models.sync_state import SyncState
from .garmin_auth import GarminRateLimitError, GarminReauthRequiredError
from .garmin_health_normalizers import (
    extract_daily_steps,
    extract_intensity_minutes,
    normalize_heart_rate_day,
    normalize_hrv_night,
    normalize_respiration_day,
    normalize_sleep_timeline,
    normalize_spo2_day,
    normalize_steps_intervals,
)
from .garmin_health_store import (
    pending_or_stored,
    replace_sleep_stages,
    timeseries_exists,
    upsert_daily_wellness,
    upsert_timeseries,
)
from .health_data_missing_helpers import clear_health_data_missing
from .stress_detail_series import payload_needs_backfill
from .training_effect_backfill import recover_training_effect_from_local_sources

logger = logging.getLogger(__name__)

HEALTH_METRIC_TYPES = (
    "stress_detail",
    "heart_rate_day",
    "hrv_night",
    "steps",
    "sleep_timeline",
    "intensity_minutes",
    "respiration_day",
    "spo2_day",
)
ACTIVITY_METRIC_TYPES = ("aerobic_te", "anaerobic_te", "garmin_training_load", "explicit_epoc")
ALL_METRIC_TYPES = HEALTH_METRIC_TYPES + ACTIVITY_METRIC_TYPES
DEFAULT_HEALTH_BATCH_DAYS = 30
DEFAULT_ACTIVITY_BATCH = 50
ORDINARY_HEALTH_LOOKBACK_DAYS = 14
STOP_STATE_KEY = "garmin_history_backfill_stop"


def _as_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _daterange(start: date, end: date) -> list[date]:
    days = []
    current = start
    while current <= end:
        days.append(current)
        current += timedelta(days=1)
    return days


def resolve_backfill_window(
    start_date: Optional[date],
    end_date: Optional[date],
    full_history: bool,
) -> tuple[date, date]:
    today = date.today()
    start = start_date or (date(2008, 1, 1) if full_history else today - timedelta(days=30))
    end = end_date or today
    return start, end


def normalize_metric_types(metric_types: Optional[list[str]]) -> list[str]:
    aliases = {"steps_interval": "steps"}
    selected = []
    for metric in metric_types or ALL_METRIC_TYPES:
        key = aliases.get(metric, metric)
        if key not in selected:
            selected.append(key)
    return selected


class GarminHealthSyncService:
    def __init__(self, sync_service: Any):
        self.sync = sync_service

    @property
    def db(self) -> Session:
        return self.sync.db

    @property
    def garmin(self):
        return self.sync.garmin_client

    def request_stop(self) -> None:
        row = self.db.query(SyncState).filter_by(key=STOP_STATE_KEY).first()
        if row is None:
            row = SyncState(key=STOP_STATE_KEY)
            self.db.add(row)
        row.meta = {"stop": True}
        row.last_synced_at = datetime.now(timezone.utc)
        self.db.commit()

    def clear_stop(self) -> None:
        row = self.db.query(SyncState).filter_by(key=STOP_STATE_KEY).first()
        if row is not None:
            row.meta = {"stop": False}
            self.db.commit()

    def stop_requested(self) -> bool:
        row = self.db.query(SyncState).filter_by(key=STOP_STATE_KEY).first()
        return bool(row and isinstance(row.meta, dict) and row.meta.get("stop"))

    async def sync_day(self, day: date, metric_types: set[str], *, complete_existing: bool = False) -> dict[str, str]:
        results: dict[str, str] = {}
        day_dt = datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc)
        date_str = day.isoformat()

        if "heart_rate_day" in metric_types:
            results["heart_rate_day"] = await self._sync_heart_rate(day, day_dt, complete_existing)
        if "hrv_night" in metric_types:
            results["hrv_night"] = await self._sync_hrv(day, day_dt, complete_existing)
        if "sleep_timeline" in metric_types or "respiration_day" in metric_types or "spo2_day" in metric_types:
            sleep_payload = None
            if "sleep_timeline" in metric_types:
                sleep_payload, results["sleep_timeline"] = await self._sync_sleep(day, day_dt, complete_existing)
            if "respiration_day" in metric_types:
                results["respiration_day"] = await self._sync_respiration(day, date_str, complete_existing, sleep_payload)
            if "spo2_day" in metric_types:
                results["spo2_day"] = await self._sync_spo2(day, date_str, complete_existing, sleep_payload)
        if "steps" in metric_types or "intensity_minutes" in metric_types:
            summary = await self.garmin.get_user_summary_raw(date_str)
            if "steps" in metric_types:
                results["steps"] = await self._sync_steps(day, date_str, summary, complete_existing)
            if "intensity_minutes" in metric_types:
                results["intensity_minutes"] = await self._sync_intensity(day, date_str, summary, complete_existing)
        if "stress_detail" in metric_types:
            results["stress_detail"] = await self._sync_stress(day, complete_existing)
        self.db.flush()
        return results

    async def _sync_heart_rate(self, day: date, day_dt: datetime, complete_existing: bool) -> str:
        if not complete_existing and timeseries_exists(self.db, day, "heart_rate_day"):
            return "DATA_AVAILABLE"
        payload = await self.garmin.get_daily_heart_rate_raw(day_dt)
        if not isinstance(payload, dict):
            return "NO_DATA"
        series = normalize_heart_rate_day(day.isoformat(), payload)
        stored = upsert_timeseries(self.db, series)
        resting = payload.get("restingHeartRate")
        from .health_series_quality import finite_number

        resting_value = finite_number(resting)
        if resting_value is not None:
            from ..database.models.sleep import RestingHeartRate
            from sqlalchemy.sql import func

            row = self.db.query(RestingHeartRate).filter_by(measurement_date=day).first()
            if row is None:
                row = RestingHeartRate(
                    measurement_date=day,
                    resting_heart_rate=resting_value,
                    measurement_method="automatic",
                    created_at=func.now(),
                    updated_at=func.now(),
                )
                self.db.add(row)
        return "DATA_AVAILABLE" if stored or series else "NO_DATA"

    async def _sync_hrv(self, day: date, day_dt: datetime, complete_existing: bool) -> str:
        if not complete_existing and timeseries_exists(self.db, day, "hrv_night"):
            return "DATA_AVAILABLE"
        payload = await self.garmin.get_hrv_raw(day_dt)
        if not isinstance(payload, dict):
            return "NO_DATA"
        series = normalize_hrv_night(day.isoformat(), payload)
        stored = upsert_timeseries(self.db, series)
        return "DATA_AVAILABLE" if stored else "NO_DATA"

    async def _sync_sleep(self, day: date, day_dt: datetime, complete_existing: bool) -> tuple[Optional[dict[str, Any]], str]:
        if not complete_existing and timeseries_exists(self.db, day, "sleep_timeline"):
            return None, "DATA_AVAILABLE"
        payload = await self.garmin.get_sleep_data_raw(day_dt)
        if not isinstance(payload, dict):
            return None, "NO_DATA"
        series = normalize_sleep_timeline(day.isoformat(), payload)
        stored = upsert_timeseries(self.db, series)
        if stored:
            replace_sleep_stages(self.db, day, series)
        return payload, "DATA_AVAILABLE" if stored else "NO_DATA"

    async def _sync_respiration(
        self,
        day: date,
        date_str: str,
        complete_existing: bool,
        sleep_payload: Optional[dict[str, Any]],
    ) -> str:
        if not complete_existing and timeseries_exists(self.db, day, "respiration_day"):
            return "DATA_AVAILABLE"
        payload = await self.garmin.get_respiration_raw(date_str)
        series = normalize_respiration_day(date_str, payload, context="unknown") if isinstance(payload, dict) else None
        if series is None and isinstance(sleep_payload, dict):
            series = normalize_respiration_day(date_str, sleep_payload, context="sleep")
        stored = upsert_timeseries(self.db, series)
        return "DATA_AVAILABLE" if stored else "NO_DATA"

    async def _sync_spo2(
        self,
        day: date,
        date_str: str,
        complete_existing: bool,
        sleep_payload: Optional[dict[str, Any]],
    ) -> str:
        if not complete_existing and timeseries_exists(self.db, day, "spo2_day"):
            return "DATA_AVAILABLE"
        payload = await self.garmin.get_spo2_raw(date_str)
        series = normalize_spo2_day(date_str, payload, context="unknown") if isinstance(payload, dict) else None
        if series is None and isinstance(sleep_payload, dict):
            series = normalize_spo2_day(date_str, sleep_payload, context="sleep")
        stored = upsert_timeseries(self.db, series)
        return "DATA_AVAILABLE" if stored else "NO_DATA"

    async def _sync_steps(
        self,
        day: date,
        date_str: str,
        summary: Optional[dict[str, Any]],
        complete_existing: bool,
    ) -> str:
        existing = pending_or_stored(self.db, GarminDailyWellness, calendar_date=day)
        if not complete_existing and existing and existing.steps is not None and timeseries_exists(self.db, day, "steps_interval"):
            return "DATA_AVAILABLE"
        daily = extract_daily_steps(summary or {})
        chart = await self.garmin.get_steps_chart_raw(date_str)
        series = normalize_steps_intervals(date_str, chart)
        stored_series = upsert_timeseries(self.db, series)
        stored_daily = False
        if daily["steps"] is not None or daily["step_goal"] is not None:
            stored_daily = upsert_daily_wellness(
                self.db,
                day,
                steps=daily["steps"] if isinstance(daily["steps"], int) else None,
                step_goal=daily["step_goal"] if isinstance(daily["step_goal"], int) else None,
                steps_source="GARMIN_USER_SUMMARY",
                source_endpoint="/usersummary-service/usersummary/daily/{username}",
            )
        return "DATA_AVAILABLE" if stored_series or stored_daily or daily["steps"] is not None else "NO_DATA"

    async def _sync_intensity(
        self,
        day: date,
        date_str: str,
        summary: Optional[dict[str, Any]],
        complete_existing: bool,
    ) -> str:
        existing = pending_or_stored(self.db, GarminDailyWellness, calendar_date=day)
        if (
            not complete_existing
            and existing
            and (existing.intensity_moderate_minutes is not None or existing.intensity_vigorous_minutes is not None)
        ):
            return "DATA_AVAILABLE"
        payload = summary if isinstance(summary, dict) else await self.garmin.get_intensity_minutes_raw(date_str)
        values = extract_intensity_minutes(payload or {})
        if all(values[key] is None for key in ("moderate_minutes", "vigorous_minutes", "weighted_minutes")):
            dedicated = await self.garmin.get_intensity_minutes_raw(date_str)
            values = extract_intensity_minutes(dedicated or {})
        if all(values[key] is None for key in ("moderate_minutes", "vigorous_minutes", "weighted_minutes", "weekly_goal")):
            return "NO_DATA"
        stored = upsert_daily_wellness(
            self.db,
            day,
            intensity_moderate_minutes=values["moderate_minutes"],
            intensity_vigorous_minutes=values["vigorous_minutes"],
            intensity_weighted_minutes=values["weighted_minutes"],
            intensity_weekly_goal=values["weekly_goal"],
            intensity_source="GARMIN_USER_SUMMARY",
            source_endpoint="/wellness-service/wellness/daily/im/{date}",
        )
        return "DATA_AVAILABLE" if stored else "NO_DATA"

    async def _sync_stress(self, day: date, complete_existing: bool) -> str:
        from ..database.models.stress import Stress

        row = self.db.query(Stress).filter_by(stress_date=day).first()
        if not complete_existing and row and not payload_needs_backfill(row.detailed_stress_data, day, date.today()):
            return "DATA_AVAILABLE"
        data = await self.garmin.get_stress_data(day, include_details=True, raise_on_api_error=True)
        if not data or not data.get("detailed_stress_data"):
            return "NO_DATA"
        if row is None:
            row = Stress(stress_date=day, created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc))
            self.db.add(row)
        incoming = data["detailed_stress_data"]
        if payload_needs_backfill(row.detailed_stress_data, day, date.today()) or complete_existing:
            row.detailed_stress_data = incoming
        return "DATA_AVAILABLE"

    def estimate_garmin_calls(self, metric_types: list[str], start: date, end: date, missing_only: bool) -> int:
        days = max(0, (end - start).days + 1)
        calls = 0
        selected = set(normalize_metric_types(metric_types))
        if "heart_rate_day" in selected:
            calls += days
        if "hrv_night" in selected:
            calls += days
        if "sleep_timeline" in selected:
            calls += days
        if "respiration_day" in selected:
            calls += days
        if "spo2_day" in selected:
            calls += days
        if "steps" in selected or "intensity_minutes" in selected:
            calls += days
        if "steps" in selected:
            calls += days
        if "stress_detail" in selected:
            calls += days
        activity_selected = selected & set(ACTIVITY_METRIC_TYPES)
        if activity_selected and activity_selected != {"explicit_epoc"}:
            calls += self._estimate_activity_calls(activity_selected, start, end, missing_only)
        return calls

    def _estimate_activity_calls(
        self,
        selected: set[str],
        start: date,
        end: date,
        missing_only: bool,
    ) -> int:
        from ..database.models.activity import Activity

        query = self.db.query(Activity.activity_id).filter(
            Activity.start_time >= datetime.combine(start, datetime.min.time()),
            Activity.start_time <= datetime.combine(end, datetime.max.time()),
        )
        if missing_only:
            query = query.filter(self._activity_needs_metrics_clause(selected))
        return int(query.count() or 0)

    def _activity_needs_metrics_clause(self, selected: set[str]):
        from sqlalchemy import or_
        from ..database.models.activity import Activity

        clauses = []
        if "aerobic_te" in selected:
            clauses.extend([
                Activity.total_training_effect.is_(None),
                Activity.total_training_effect < 0,
                Activity.total_training_effect > 5,
            ])
        if "anaerobic_te" in selected:
            clauses.extend([
                Activity.total_anaerobic_training_effect.is_(None),
                Activity.total_anaerobic_training_effect < 0,
                Activity.total_anaerobic_training_effect > 5,
            ])
        if "garmin_training_load" in selected:
            clauses.append(Activity.garmin_training_load.is_(None))
        if not clauses:
            clauses.append(Activity.activity_id.is_(None))
        return or_(*clauses)

    async def sync_recent(self, start: datetime, end: datetime, force_refresh_recent: bool = False) -> dict[str, Any]:
        start_day = _as_date(start)
        end_day = _as_date(end)
        # Ordinær synk skal ikke starte automatisk historisk massenedlasting.
        start_day = max(start_day, end_day - timedelta(days=ORDINARY_HEALTH_LOOKBACK_DAYS - 1))
        summary = {"examined_days": 0, "updated": 0, "errors": 0}
        for day in _daterange(start_day, end_day):
            try:
                await self.sync_day(day, set(HEALTH_METRIC_TYPES), complete_existing=force_refresh_recent)
                summary["examined_days"] += 1
                summary["updated"] += 1
            except (GarminRateLimitError, GarminReauthRequiredError):
                raise
            except Exception as exc:
                self.db.rollback()
                summary["errors"] += 1
                logger.warning("Utvidet helsesynk feilet for %s: %s", day, type(exc).__name__)
            await asyncio.sleep(0.2)
        self.db.commit()
        return summary

    async def backfill(
        self,
        *,
        metric_types: Optional[list[str]] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        full_history: bool = False,
        missing_only: bool = True,
        complete_existing: bool = False,
        local_only: bool = False,
        max_garmin_calls: Optional[int] = None,
        resume: bool = False,
        progress_callback=None,
    ) -> dict[str, Any]:
        selected = normalize_metric_types(metric_types)
        if isinstance(start_date, str):
            start_date = date.fromisoformat(start_date)
        if isinstance(end_date, str):
            end_date = date.fromisoformat(end_date)
        start, end = resolve_backfill_window(start_date, end_date, full_history)
        if resume:
            checkpoint = (
                self.db.query(GarminHistoryCheckpoint)
                .filter_by(job_key="garmin_history", metric_type="health")
                .first()
            )
            if checkpoint and checkpoint.last_completed_date and missing_only:
                start = max(start, checkpoint.last_completed_date + timedelta(days=1))
        self.clear_stop()
        report = {
            "status": "completed",
            "metric_types": selected,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "garmin_calls": 0,
            "examined_days": 0,
            "updated_days": 0,
            "results": {metric: {"updated": 0, "unavailable": 0, "failed": 0} for metric in selected},
            "stopped_reason": None,
            "estimated_garmin_calls": 0 if local_only else self.estimate_garmin_calls(selected, start, end, missing_only),
        }
        if local_only:
            from pathlib import Path
            from ..config import settings

            data_dir = Path(settings.DATA_DIR) if getattr(settings, "DATA_DIR", None) else None
            local = recover_training_effect_from_local_sources(self.db, data_dir=data_dir)
            report["training_effect"] = local
            report["local_only"] = True
            return report

        health_selected = set(selected) & set(HEALTH_METRIC_TYPES)
        days = _daterange(start, end) if start <= end and health_selected else []
        calls = 0
        for index, day in enumerate(days, 1):
            if self.stop_requested():
                report["status"] = "stopped"
                report["stopped_reason"] = "user_stop"
                break
            if max_garmin_calls is not None and calls >= max_garmin_calls:
                report["status"] = "stopped"
                report["stopped_reason"] = "max_garmin_calls"
                break
            try:
                day_result = await self.sync_day(day, health_selected, complete_existing=complete_existing or not missing_only)
                report["examined_days"] += 1
                calls += 1
                report["garmin_calls"] = calls
                for metric, status in day_result.items():
                    if metric not in report["results"]:
                        continue
                    if status == "DATA_AVAILABLE":
                        report["results"][metric]["updated"] += 1
                        report["updated_days"] += 1
                    else:
                        report["results"][metric]["unavailable"] += 1
                if index % DEFAULT_HEALTH_BATCH_DAYS == 0:
                    self.db.commit()
                    self._checkpoint("garmin_history", "health", day, None, calls, report)
            except GarminRateLimitError:
                self.db.rollback()
                report["status"] = "failed"
                report["stopped_reason"] = "RATE_LIMITED"
                break
            except GarminReauthRequiredError:
                self.db.rollback()
                report["status"] = "failed"
                report["stopped_reason"] = "AUTHENTICATION_ERROR"
                break
            except Exception as exc:
                self.db.rollback()
                logger.warning("Historisk helsedata-dag feilet %s: %s", day, type(exc).__name__)
                for metric in selected:
                    if metric in report["results"]:
                        report["results"][metric]["failed"] += 1
            if progress_callback:
                progress_callback(report)
            await asyncio.sleep(0.25)

        activity_selected = set(selected) & set(ACTIVITY_METRIC_TYPES)
        if activity_selected:
            from pathlib import Path
            from ..config import settings

            data_dir = Path(settings.DATA_DIR) if getattr(settings, "DATA_DIR", None) else None
            local = recover_training_effect_from_local_sources(self.db, data_dir=data_dir)
            report["training_effect_local"] = local
            if activity_selected == {"explicit_epoc"}:
                report["training_effect_garmin"] = {
                    "skipped": True,
                    "garmin_calls": 0,
                    "reason": (
                        "Eksplisitt EPOC masses ikke nedlastet. "
                        "Representativ kildeundersøkelse fant ingen epoc-felt. "
                        "Relatert belastning ligger i garmin_training_load."
                    ),
                }
            else:
                garmin_result = await self._backfill_activity_metrics(
                    selected=activity_selected,
                    start=start,
                    end=end,
                    missing_only=missing_only,
                    max_garmin_calls=(max_garmin_calls - calls) if max_garmin_calls is not None else None,
                )
                report["training_effect_garmin"] = garmin_result
                report["garmin_calls"] += garmin_result.get("garmin_calls", 0)

        self.db.commit()
        return report

    async def _backfill_activity_metrics(
        self,
        *,
        selected: set[str],
        start: date,
        end: date,
        missing_only: bool,
        max_garmin_calls: Optional[int] = None,
    ) -> dict[str, Any]:
        from ..database.models.activity import Activity
        from .training_effect_values import parse_training_effect

        query = self.db.query(Activity).filter(
            Activity.start_time >= datetime.combine(start, datetime.min.time()),
            Activity.start_time <= datetime.combine(end, datetime.max.time()),
        )
        if missing_only:
            query = query.filter(self._activity_needs_metrics_clause(selected))
        activities = query.order_by(Activity.start_time.desc()).all()
        examined = changed = aerobic_updated = anaerobic_updated = epoc_updated = load_updated = 0
        unavailable = failed = calls = 0
        for activity in activities:
            if self.stop_requested():
                break
            if max_garmin_calls is not None and calls >= max_garmin_calls:
                break
            examined += 1
            try:
                metrics = await self.garmin.get_activity_summary_metrics(str(activity.activity_id))
                calls += 1
                if not metrics:
                    unavailable += 1
                    continue
                before = (
                    activity.total_training_effect,
                    activity.total_anaerobic_training_effect,
                    activity.epoc,
                    activity.garmin_training_load,
                )
                self.sync._apply_activity_summary_metrics(activity, metrics)
                after_aerobic = parse_training_effect(activity.total_training_effect)
                after_anaerobic = parse_training_effect(activity.total_anaerobic_training_effect)
                if before[0] != activity.total_training_effect and after_aerobic is not None:
                    aerobic_updated += 1
                if before[1] != activity.total_anaerobic_training_effect and after_anaerobic is not None:
                    anaerobic_updated += 1
                if before[2] != activity.epoc and activity.epoc is not None:
                    epoc_updated += 1
                if before[3] != activity.garmin_training_load and activity.garmin_training_load is not None:
                    load_updated += 1
                if before != (
                    activity.total_training_effect,
                    activity.total_anaerobic_training_effect,
                    activity.epoc,
                    activity.garmin_training_load,
                ):
                    changed += 1
                elif after_aerobic is None and after_anaerobic is None:
                    unavailable += 1
            except (GarminRateLimitError, GarminReauthRequiredError):
                raise
            except Exception:
                failed += 1
            if examined % DEFAULT_ACTIVITY_BATCH == 0:
                self.db.commit()
            await asyncio.sleep(0.3)
        self.db.commit()
        return {
            "activities_examined": examined,
            "activities_changed": changed,
            "aerobic_te_updated": aerobic_updated,
            "anaerobic_te_updated": anaerobic_updated,
            "epoc_updated": epoc_updated,
            "garmin_training_load_updated": load_updated,
            "body_battery_updated": 0,
            "unchanged": max(0, examined - changed - failed),
            "unavailable_at_source": unavailable,
            "failed": failed,
            "garmin_calls": calls,
        }

    def _checkpoint(
        self,
        job_key: str,
        metric_type: str,
        last_date: Optional[date],
        last_activity_id: Optional[str],
        calls: int,
        result: dict[str, Any],
    ) -> None:
        row = (
            self.db.query(GarminHistoryCheckpoint)
            .filter_by(job_key=job_key, metric_type=metric_type)
            .first()
        )
        if row is None:
            row = GarminHistoryCheckpoint(job_key=job_key, metric_type=metric_type)
            self.db.add(row)
        row.last_completed_date = last_date
        row.last_activity_id = last_activity_id
        row.status = result.get("status") or "running"
        row.garmin_calls = calls
        row.result = {"examined_days": result.get("examined_days"), "updated_days": result.get("updated_days")}
        self.db.commit()
