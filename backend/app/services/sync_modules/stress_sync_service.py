from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo
import asyncio
import logging

from ...config import settings
from ...database.models import Stress
from ...database.models.health_data_missing import HealthDataMissing
from ...services.health_data_missing_helpers import (
    clear_health_data_missing,
    should_retry_health_data_missing,
)
from ...database.models.sync_state import SyncState
from ...services.garmin_auth import GarminRateLimitError, GarminReauthRequiredError
from ...services.stress_detail_series import (
    merge_detailed_stress_payloads,
    payload_needs_backfill,
)

logger = logging.getLogger(__name__)

STRESS_HISTORY_FLOOR = date(2021, 1, 1)
DETAIL_BACKFILL_STATE_KEY = "stress_details_backfill"


class StressSyncService:
    def __init__(self, sync_service: Any):
        self.sync_service = sync_service

    def _today(self) -> date:
        return datetime.now(ZoneInfo(settings.ACTIVITY_TIMEZONE)).date()

    def _to_sec(self, minutes):
        if minutes is None:
            return None
        return float(minutes) * 60.0

    def _apply_aggregates(self, row: Stress, stress_data: dict[str, Any]) -> None:
        row.stress_level = stress_data.get("stress_level")
        row.total_time = self._to_sec(stress_data.get("total_time"))
        row.stress_time = self._to_sec(stress_data.get("stress_time"))
        row.rest_time = self._to_sec(stress_data.get("rest_time"))
        row.low_stress_time = self._to_sec(stress_data.get("low_stress_time"))
        row.medium_stress_time = self._to_sec(stress_data.get("medium_stress_time"))
        row.high_stress_time = self._to_sec(stress_data.get("high_stress_time"))
        row.updated_at = datetime.now(timezone.utc)

    def _apply_details(self, row: Stress, incoming: Any, calendar_date: date) -> bool:
        merged = merge_detailed_stress_payloads(
            row.detailed_stress_data,
            incoming,
            calendar_date.isoformat(),
        )
        if merged == row.detailed_stress_data:
            return False
        if not merged:
            return False
        row.detailed_stress_data = merged
        row.updated_at = datetime.now(timezone.utc)
        return True

    def _ensure_row(self, calendar_date: date) -> Stress:
        row = (
            self.sync_service.db.query(Stress)
            .filter_by(stress_date=calendar_date)
            .first()
        )
        if row:
            return row
        row = Stress(
            stress_date=calendar_date,
            created_at=datetime.now(timezone.utc),
        )
        self.sync_service.db.add(row)
        return row

    def _has_aggregates(self, stress_data: Optional[dict[str, Any]]) -> bool:
        return bool(stress_data and (stress_data.get("stress_time") or stress_data.get("rest_time")))

    async def sync_stress_data(
        self,
        start_date: datetime,
        end_date: datetime,
        force_refresh_recent: bool = False,
    ):
        stress_state = self.sync_service.db.query(SyncState).filter_by(key="stress").first()
        stress_start_date = max(start_date, datetime(2020, 1, 1, tzinfo=timezone.utc))
        if stress_state and stress_state.last_synced_date and not force_refresh_recent:
            if start_date.date() > stress_state.last_synced_date:
                stress_start_date = max(
                    stress_start_date,
                    datetime.combine(stress_state.last_synced_date, datetime.min.time(), tzinfo=timezone.utc)
                    + timedelta(days=1),
                )

        existing_rows = {
            row.stress_date: row
            for row in self.sync_service.db.query(Stress)
            .filter(Stress.stress_date >= stress_start_date.date(), Stress.stress_date <= end_date.date())
            .all()
        }
        existing_stress_dates = set(existing_rows)
        stress_missing_dates = {
            r.missing_date
            for r in self.sync_service.db.query(HealthDataMissing.missing_date)
            .filter(
                HealthDataMissing.data_type == "stress",
                HealthDataMissing.missing_date >= stress_start_date.date(),
                HealthDataMissing.missing_date <= end_date.date(),
            )
            .all()
        }
        pending_missing_dates: set[date] = set()
        recent_cutoff = datetime.now(timezone.utc) - timedelta(days=2)
        today = self._today()

        missing_count = max(
            0, (end_date - stress_start_date).days + 1 - len(existing_stress_dates) - len(stress_missing_dates)
        )
        logger.info(
            f"Starter stress-synk: {stress_start_date.date()} -> {end_date.date()} (mangler {missing_count} dager)"
        )

        current_date = stress_start_date
        saved = 0
        while current_date <= end_date:
            day = current_date.date()
            is_recent = current_date >= recent_cutoff
            row = existing_rows.get(day)
            details_incomplete = bool(row) and payload_needs_backfill(row.detailed_stress_data, day, today)
            refresh_recent_details = day >= today - timedelta(days=1) and details_incomplete
            if day in existing_stress_dates and not (force_refresh_recent and is_recent) and not refresh_recent_details:
                current_date += timedelta(days=1)
                continue
            if day in stress_missing_dates:
                if not should_retry_health_data_missing(is_recent, force_refresh_recent):
                    current_date += timedelta(days=1)
                    continue
                logger.debug(
                    "Prøver stress på nytt for %s (force_refresh_recent=True).",
                    day,
                )
            try:
                stress_data = await self.sync_service.garmin_client.get_stress_data(
                    current_date,
                    include_details=True,
                    raise_on_api_error=True,
                )
                if self._has_aggregates(stress_data) or (stress_data and stress_data.get("detailed_stress_data")):
                    row = self._ensure_row(day)
                    if self._has_aggregates(stress_data):
                        self._apply_aggregates(row, stress_data)
                    if stress_data.get("detailed_stress_data"):
                        self._apply_details(row, stress_data.get("detailed_stress_data"), day)
                    existing_stress_dates.add(day)
                    existing_rows[day] = row
                    clear_health_data_missing(self.sync_service.db, "stress", day)
                    stress_missing_dates.discard(day)
                    pending_missing_dates.discard(day)
                    saved += 1
                else:
                    try:
                        if day not in stress_missing_dates and day not in pending_missing_dates and day not in existing_stress_dates:
                            self.sync_service.db.add(
                                HealthDataMissing(data_type="stress", missing_date=day)
                            )
                            pending_missing_dates.add(day)
                        if day not in existing_stress_dates:
                            stress_missing_dates.add(day)
                    except Exception as add_exc:
                        logger.debug(f"Kunne ikke lagre stress manglende dato {day}: {add_exc}")
                await asyncio.sleep(0.3)
            except (GarminRateLimitError, GarminReauthRequiredError):
                self.sync_service.db.commit()
                raise
            except Exception as exc:
                logger.debug("Stress-dag feilet %s: %s", day, type(exc).__name__)
            current_date += timedelta(days=1)

        if saved > 0:
            self.sync_service.db.commit()
            if not stress_state:
                stress_state = SyncState(key="stress")
                self.sync_service.db.add(stress_state)
            if stress_state.last_synced_date is None or end_date.date() > stress_state.last_synced_date:
                stress_state.last_synced_date = end_date.date()
            stress_state.last_synced_at = datetime.now(timezone.utc)
            self.sync_service.db.commit()
            logger.info(f"Stress-synk lagret {saved} dager")

        if pending_missing_dates:
            try:
                self.sync_service.db.commit()
            except Exception as exc:
                self.sync_service.db.rollback()
                logger.warning(f"Kunne ikke committe manglende stress-datoer: {exc}")

    def _candidate_dates(self, start: date, end: date) -> list[date]:
        rows = {
            row.stress_date: row
            for row in self.sync_service.db.query(Stress)
            .filter(Stress.stress_date >= start, Stress.stress_date <= end)
            .all()
        }
        today = self._today()
        days: list[date] = []
        current = start
        while current <= end:
            row = rows.get(current)
            if row is None or payload_needs_backfill(row.detailed_stress_data, current, today):
                days.append(current)
            current += timedelta(days=1)
        return days

    async def backfill_detailed_stress(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        batch_size: Optional[int] = None,
        progress_callback=None,
    ) -> dict[str, Any]:
        """Historisk etterfylling av detaljserier. Endrer ikke ordinær last_synced_date."""
        today = self._today()
        start = max(start_date or STRESS_HISTORY_FLOOR, STRESS_HISTORY_FLOOR)
        end = min(end_date or today, today)
        max_batch = settings.STRESS_DETAIL_BACKFILL_MAX_BATCH_DAYS
        size = batch_size or settings.STRESS_DETAIL_BACKFILL_BATCH_DAYS
        size = max(1, min(int(size), max_batch))

        ordinary_state = self.sync_service.db.query(SyncState).filter_by(key="stress").first()
        ordinary_last = ordinary_state.last_synced_date if ordinary_state else None

        candidates = self._candidate_dates(start, end)
        summary = {
            "status": "completed",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "batch_size": size,
            "examined_days": 0,
            "updated_days": 0,
            "unavailable_days": 0,
            "skipped_complete_days": max(0, (end - start).days + 1 - len(candidates)),
            "error_days": 0,
            "remaining_days": len(candidates),
            "stopped_reason": None,
        }

        consecutive_errors = 0
        processed_in_batch = 0
        for day in candidates:
            summary["examined_days"] += 1
            summary["remaining_days"] = len(candidates) - summary["examined_days"]
            if progress_callback:
                progress_callback(summary)
            try:
                stress_data = await self.sync_service.garmin_client.get_stress_data(
                    day,
                    include_details=True,
                    raise_on_api_error=True,
                )
                consecutive_errors = 0
                incoming = (stress_data or {}).get("detailed_stress_data")
                row = (
                    self.sync_service.db.query(Stress)
                    .filter_by(stress_date=day)
                    .first()
                )
                if incoming:
                    if row is None:
                        row = self._ensure_row(day)
                    if self._has_aggregates(stress_data) and row.stress_time is None and row.rest_time is None:
                        self._apply_aggregates(row, stress_data)
                    if self._apply_details(row, incoming, day):
                        summary["updated_days"] += 1
                    clear_health_data_missing(self.sync_service.db, "stress", day)
                elif row is None:
                    summary["unavailable_days"] += 1
                else:
                    summary["unavailable_days"] += 1
            except GarminRateLimitError:
                summary["status"] = "failed"
                summary["stopped_reason"] = "rate_limit"
                self.sync_service.db.commit()
                break
            except GarminReauthRequiredError:
                summary["status"] = "failed"
                summary["stopped_reason"] = "auth"
                self.sync_service.db.commit()
                break
            except Exception as exc:
                consecutive_errors += 1
                summary["error_days"] += 1
                logger.warning("Stressdetalj-etterfylling feilet for %s: %s", day, type(exc).__name__)
                if consecutive_errors >= settings.STRESS_DETAIL_BACKFILL_MAX_CONSECUTIVE_ERRORS:
                    summary["status"] = "failed"
                    summary["stopped_reason"] = "repeated_errors"
                    self.sync_service.db.commit()
                    break
            processed_in_batch += 1
            if processed_in_batch >= size:
                self.sync_service.db.commit()
                processed_in_batch = 0
            await asyncio.sleep(0.3)

        self.sync_service.db.commit()
        remaining = self._candidate_dates(start, end)
        summary["remaining_days"] = len(remaining)

        checkpoint = self.sync_service.db.query(SyncState).filter_by(key=DETAIL_BACKFILL_STATE_KEY).first()
        if checkpoint is None:
            checkpoint = SyncState(key=DETAIL_BACKFILL_STATE_KEY)
            self.sync_service.db.add(checkpoint)
        checkpoint.last_synced_at = datetime.now(timezone.utc)
        checkpoint.meta = {
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "remaining_days": summary["remaining_days"],
            "updated_days": summary["updated_days"],
        }
        self.sync_service.db.commit()

        ordinary_after = self.sync_service.db.query(SyncState).filter_by(key="stress").first()
        if ordinary_last is not None and ordinary_after is not None:
            ordinary_after.last_synced_date = ordinary_last
            self.sync_service.db.commit()
        return summary
