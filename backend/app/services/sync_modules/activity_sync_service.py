"""Importer for aktivitets-synk (liste / JSON / FIT-orkestrering).

Del av SyncService-oppdelingen: coordinator beholder offentlig API.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import defer

from ...config import settings
from ...database.models.activity import Activity, ActivityType
from ...database.models.sync_state import SyncState
from ..activity_coverage import covered_dates, record_coverage
from ..activity_time import parse_activity_start_from_json
from ..activity_upsert import apply_activity_field_updates
from ..garmin_activity_errors import ActivitySyncStatus, GarminActivityResponseError, classify_activity_error
from ..garmin_auth import GarminReauthRequiredError
from ..metric_provenance_service import compute_source_hash
from ..phase_timing import measure_phase
from .activity_import import ImportRow, ordered_rows
from ..sync_run_service import (
    advance_activities_sync_state,
    update_sync_run_checkpoint,
)
from ...utils.activity_filters import is_indoor_type_key
from .metric_isolation import (
    aggregate_confidence,
    confidence_payload,
    merge_pending_metric_ids,
    run_metric_batch_async,
    update_derived_metrics_state,
)

logger = logging.getLogger(__name__)

ACTIVITY_SYNC_COMMIT_BATCH_SIZE = 100
ACTIVITY_INTERVAL_DAYS = 90


def refresh_summaries_after_sync(start: date, end: date) -> Dict[str, Any]:
    """Oppdater sammendrag for perioden som nettopp ble synket.

    Sammendraget bygges fra committet grunndata (distanse, tid, puls).
    Hvis avledede metrikker ble hoppet over, merkes confidence som redusert.
    """
    from ..summary_service import SummaryService

    counts: Dict[str, Any] = SummaryService().bulk_update_summaries(start, end)
    counts["data_basis"] = "base_activity_fields"
    try:
        from ...database.session import SessionLocal

        db = SessionLocal()
        try:
            counts.update(confidence_payload(db))
        finally:
            db.close()
    except Exception:
        logger.debug("Kunne ikke lese metrikk-confidence etter sammendrag", exc_info=True)
        counts.setdefault("metrics_confidence", "normal")
        counts.setdefault("confidence_factor", 1.0)
    return counts


def _link_recommendation_execution(db, activity: Activity) -> None:
    try:
        from ..recommendation_execution_service import RecommendationExecutionService

        db.flush()
        RecommendationExecutionService(db).link_activity(activity, commit=False)
    except Exception:
        logger.debug("Kunne ikke koble aktivitet %s til recommendation ledger", getattr(activity, "activity_id", None), exc_info=True)


class ActivitySyncService:
    def __init__(self, sync_service: Any):
        self._sync = sync_service

    # --- proxy til SyncService-ressurser / delte hjelpere ---
    @property
    def db(self):
        return self._sync.db

    @property
    def storage(self):
        return self._sync.storage

    @property
    def garmin_client(self):
        return self._sync.garmin_client

    @property
    def fit_sync(self):
        return self._sync.fit_sync

    @property
    def metrics_service(self):
        return self._sync.metrics_service

    def _parse_fit_data(self, fit_data: bytes):
        return self._sync._parse_fit_data(fit_data)

    def _record_lactate_threshold_history(self, *args, **kwargs):
        return self._sync._record_lactate_threshold_history(*args, **kwargs)

    async def sync_health_data(self, *args, **kwargs):
        return await self._sync.sync_health_data(*args, **kwargs)

    async def sync_training_effect_data(self, *args, **kwargs):
        return await self._sync.sync_training_effect_data(*args, **kwargs)

    async def sync_activity_weather(self, *args, **kwargs):
        return await self._sync.sync_activity_weather(*args, **kwargs)

    def _commit_activity_batch(
        self,
        *,
        buffered_parquet_records: Optional[List[Dict[str, Any]]] = None,
        refreshed_parquet_activity_ids: Optional[List[int]] = None,
    ) -> None:
        """Commit én batch: evt. parquet først, deretter DB-transaksjon."""
        if buffered_parquet_records:
            parquet_batch = list(buffered_parquet_records)
            replace_ids = (
                list(refreshed_parquet_activity_ids)
                if refreshed_parquet_activity_ids
                else None
            )
            try:
                logger.info(
                    "Lagrer %s bufrede FIT-records til parquet (batch-commit)...",
                    len(parquet_batch),
                )
                self.storage.save_activity_details(
                    parquet_batch,
                    replace_activity_ids=replace_ids,
                )
            except Exception as e:
                logger.error("Feil ved batch-lagring av FIT-data til parquet: %s", e)
            buffered_parquet_records.clear()
            if refreshed_parquet_activity_ids is not None:
                refreshed_parquet_activity_ids.clear()
        self.db.commit()

    async def sync_json_to_db(self) -> dict:
        """
        Leser alle aktiviteter fra JSON-filer og synkroniserer dem til databasen.
        """
        logger.info("Starter synkronisering fra JSON-filer til database.")

        # 1. Hent alle aktiviteter fra JSON-filene
        json_activities = self.storage.get_activities()
        if not json_activities:
            logger.warning("Fant ingen JSON-filer å synkronisere.")
            return {"status": "Ingen JSON-filer funnet", "added": 0, "skipped": 0}

        rows = {}
        for data in json_activities:
            try:
                row = ImportRow.parse(data)
            except GarminActivityResponseError:
                continue
            rows[row.activity_id] = row
        added, updated = 0, 0
        unique = list(rows.values())
        for offset in range(0, len(unique), ACTIVITY_SYNC_COMMIT_BATCH_SIZE):
            batch = unique[offset:offset + ACTIVITY_SYNC_COMMIT_BATCH_SIZE]
            new_ids, changed_ids, _ = self._upsert_batch(batch, None)
            self._commit_activity_batch()
            added += len(new_ids)
            updated += len(changed_ids)
        skipped = len(json_activities) - added - updated
        return {
            "status": "Fullført", "added": added, "added_count": added, "inserted": added,
            "updated": updated, "updated_count": updated,
            "skipped": skipped, "skipped_count": skipped, "unchanged_count": skipped,
        }

    def _calculate_missing_periods(
        self,
        start_date_req: datetime,
        end_date_req: datetime,
        max_days_per_request: int = 90
    ) -> List[Tuple[datetime, datetime]]:
        """Bruk bekreftede intervaller, ikke MIN/MAX av aktivitetsrader."""
        if max_days_per_request <= 0:
            raise ValueError("Ugyldig intervallengde")
        covered = covered_dates(self.db, start_date_req.date(), end_date_req.date())
        left = start_date_req
        periods = []
        while left.date() <= end_date_req.date():
            if left.date() in covered:
                left += timedelta(days=1)
                continue
            right = left
            while (right.date() < end_date_req.date()
                   and (right - left).days + 1 < max_days_per_request
                   and (right + timedelta(days=1)).date() not in covered):
                right += timedelta(days=1)
            periods.append((left, right))
            left = right + timedelta(days=1)
        return periods

    async def sync_activities_with_fit_data(
        self,
        start_date: datetime,
        end_date: datetime,
        force_refresh_recent: bool = False,
        fit_data_limit: int = 100,
        ignore_sync_state: bool = False,
        fit_download_mode: str = "chunked",
        sync_run_id: Optional[int] = None,
    ) -> dict:
        """
        Synkroniserer aktiviteter og laster automatisk ned FIT-data, HRV-data og Training Effect for aktiviteter som mangler det.
        
        Args:
            start_date: Startdato for synkronisering
            end_date: Sluttdato for synkronisering  
            force_refresh_recent: Om nylige data skal oppdateres selv om de eksisterer
            fit_data_limit: Maksimalt antall aktiviteter å laste ned FIT-data for
        """
        logger.info(f"Starter utvidet aktivitetssynkronisering med automatisk FIT-data, HRV og Training Effect nedlasting")
        
        # Først, gjør vanlig aktivitetssynkronisering
        sync_result = await self.sync_activities(
            start_date,
            end_date,
            force_refresh_recent,
            ignore_sync_state,
            sync_run_id=sync_run_id,
            fit_data_limit=fit_data_limit,
        )
        fit_result = sync_result.get("fit_data_result") or {
            "status": "Ikke kjørt", "success_count": 0, "total_count": 0,
        }
        if not sync_result["success"]:
            return {
                **sync_result, "sync_result": sync_result, "fit_data_result": fit_result,
                "summary": {"activities_synced": sync_result["total_fetched"]},
            }

        # Synkroniser HRV-data for samme periode
        hrv_result = {"status": "Ikke kjørt", "message": "Ikke kjørt"}
        try:
            logger.info(f"Starter automatisk HRV-synkronisering for perioden {start_date.date()} til {end_date.date()}...")
            await self.sync_health_data(start_date, end_date, force_refresh_recent)
            hrv_result = {"status": "Fullført", "message": "HRV-data synkronisert"}
            logger.info("HRV-synkronisering fullført")
        except Exception as e:
            logger.error(f"Feil under HRV-synkronisering: {e}")
            hrv_result = {"status": "Feil", "message": str(e)}
        
        # Synkroniser Training Effect data for samme periode
        te_result = {"status": "Ikke kjørt", "message": "Ikke kjørt"}
        try:
            logger.info(f"Starter automatisk Training Effect synkronisering for perioden {start_date.date()} til {end_date.date()}...")
            te_result = await self.sync_training_effect_data(
                start_date, end_date, force_refresh_recent, ignore_sync_state=ignore_sync_state,
            )
            logger.info(f"Training Effect synkronisering fullført: {te_result.get('message', 'Ukjent status')}")
        except Exception as e:
            logger.error(f"Feil under Training Effect synkronisering: {e}")
            te_result = {"status": "Feil", "message": str(e)}

        weather_result = {"status": "Ikke kjørt", "message": "Ikke kjørt"}
        try:
            logger.info(
                "Starter automatisk værsynkronisering for perioden %s til %s...",
                start_date.date(),
                end_date.date(),
            )
            weather_result = await self.sync_activity_weather(
                start_date,
                end_date,
                force_refresh_recent=force_refresh_recent,
                ignore_sync_state=ignore_sync_state,
            )
            logger.info("Værsynkronisering fullført: %s", weather_result)
        except Exception as e:
            logger.error(f"Feil under værsynkronisering: {e}")
            weather_result = {"status": "Feil", "message": str(e)}

        # TSS kan ha fått nye kildedata i detaljsynken.
        post_te_metrics = {"status": "Ikke kjørt"}
        if te_result.get("status") != "Feil":
            try:
                post_te_metrics = self.metrics_service.refresh_metrics_after_te_sync(start_date, end_date)
                logger.info(
                    "TSS oppdatert etter Training Effect: %s av %s aktiviteter i perioden",
                    post_te_metrics.get("tss_refreshed"),
                    post_te_metrics.get("activities_checked"),
                )
            except Exception as e:
                logger.error(f"Feil ved oppfriskning av TSS etter Training Effect: {e}")
                post_te_metrics = {"status": "Feil", "message": str(e)}
        
        # Oppdater sammendragstabeller automatisk hvis nye aktiviteter ble synkronisert
        summary_result = {"status": "Ikke kjørt", "message": "Ingen nye aktiviteter"}
        if sync_result.get("total_fetched", 0) > 0:
            try:
                logger.info("Starter automatisk oppdatering av sammendragstabeller...")
                with measure_phase("summaries"):
                    summary_counts = refresh_summaries_after_sync(start_date.date(), end_date.date())
                logger.info(
                    "Oppdaterte sammendrag for berørt periode: "
                    f"dag={summary_counts.get('daily_count', 0)}, "
                    f"uke={summary_counts.get('weekly_count', 0)}, "
                    f"måned={summary_counts.get('monthly_count', 0)}, "
                    f"år={summary_counts.get('yearly_count', 0)}"
                )
                
                summary_counts.update(aggregate_confidence(sync_result, summary_counts, post_te_metrics))
                confidence_note = ""
                if summary_counts.get("metrics_confidence") == "reduced":
                    confidence_note = " Confidence er senket fordi avledede metrikker mangler."
                    logger.warning(
                        "Sammendrag oppdatert fra grunndata med lavere confidence (faktor %s).",
                        summary_counts.get("confidence_factor"),
                    )
                summary_result = {
                    "status": "Fullført",
                    "message": (
                        f"Sammendrag oppdatert for perioden {start_date.date()} til {end_date.date()} "
                        f"(dag={summary_counts.get('daily_count', 0)}, "
                        f"uke={summary_counts.get('weekly_count', 0)}, "
                        f"måned={summary_counts.get('monthly_count', 0)}, "
                        f"år={summary_counts.get('yearly_count', 0)})."
                        f"{confidence_note}"
                    ),
                    "metrics_confidence": summary_counts.get("metrics_confidence", "normal"),
                    "confidence_factor": summary_counts.get("confidence_factor", 1.0),
                    "data_basis": summary_counts.get("data_basis", "base_activity_fields"),
                }
                logger.info("Sammendragstabeller oppdatert automatisk")
            except Exception as e:
                logger.error(f"Feil under automatisk oppdatering av sammendrag: {e}")
                summary_result = {"status": "Feil", "message": str(e)}
        
        confidence = aggregate_confidence(
            sync_result, fit_result, fit_result.get("metrics_calculated"), summary_result, post_te_metrics,
        )
        metrics_confidence = confidence["metrics_confidence"]
        confidence_factor = confidence["confidence_factor"]
        combined_status = "Fullført med FIT-data, HRV, Training Effect, vær og sammendrag"
        if metrics_confidence == "reduced":
            combined_status = (
                "Fullført med grunndata. Avledede metrikker er ufullstendige, "
                "så sammendrag og råd bruker lavere confidence."
            )
        partial = metrics_confidence == "reduced" or bool(fit_result.get("remaining_count")) or any(
            part.get("status") == "Feil" or part.get("failed_count")
            for part in (fit_result, hrv_result, te_result, weather_result, post_te_metrics, summary_result)
        )
        if partial and metrics_confidence != "reduced":
            combined_status = "Grunndata lagret, men noen tilleggsdata mangler"
        combined_result = {
            "sync_status": "PARTIAL_SUCCESS" if partial else sync_result["sync_status"],
            "success": sync_result["success"],
            "error_category": sync_result["error_category"],
            "sync_result": sync_result,
            "fit_data_result": fit_result,
            "hrv_result": hrv_result,
            "te_result": te_result,
            "weather_result": weather_result,
            "post_te_metrics": post_te_metrics,
            "summary_result": summary_result,
            "metrics_confidence": metrics_confidence,
            "confidence_factor": confidence_factor,
            "status": combined_status,
            "summary": {
                "activities_synced": sync_result.get("total_fetched", 0),
                "fit_data_downloaded": fit_result.get("success_count", 0),
                "fit_data_attempted": fit_result.get("total_count", 0),
                "fit_data_remaining": fit_result.get("remaining_count", 0),
                "hrv_synced": hrv_result.get("status") == "Fullført",
                "te_synced": te_result.get("status") == "Fullført",
                "weather_synced": weather_result.get("status") == "Fullført",
                "summaries_updated": summary_result.get("status") == "Fullført",
                "metrics_calculated": {
                    "from_sync": sync_result.get("metrics_calculated", {}),
                    "from_fit_data": fit_result.get("metrics_calculated", {})
                },
                "steady_running_segments": sync_result.get("steady_running_segments") or {},
                "sync_status": sync_result["sync_status"],
                "fit_status": fit_result.get("status", "Ukjent"),
                "hrv_status": hrv_result.get("status", "Ukjent"),
                "te_status": te_result.get("status", "Ukjent"),
                "weather_status": weather_result.get("status", "Ukjent"),
                "summary_status": summary_result.get("status", "Ukjent"),
                "post_te_metrics": post_te_metrics,
                "metrics_confidence": metrics_confidence,
                "confidence_factor": confidence_factor,
                "data_basis": "base_activity_fields",
            }
        }
        
        logger.info(f"Utvidet synkronisering fullført: {combined_result['summary']}")
        return combined_result

    async def _sync_missing_fit(
        self, pending: list[str], limit: int | None, seen: set[str], parquet_ids: set[str] | None,
    ) -> dict:
        """Berik kun manglende FIT etter commit. Én metrikkbatch kjøres til slutt."""
        # Gamle køelementer kan ha blitt fylt av en separat FIT-jobb.
        older = [key for key in pending if key not in seen]
        if older:
            if parquet_ids is None:
                parquet_ids = await asyncio.to_thread(self.storage.existing_fit_ids)
            missing = set()
            for offset in range(0, len(older), ACTIVITY_SYNC_COMMIT_BATCH_SIZE):
                present = Activity.detailed_metrics["records"][0].as_string().is_not(None)
                batch = older[offset:offset + ACTIVITY_SYNC_COMMIT_BATCH_SIZE]
                query = self.db.query(Activity.activity_id, ActivityType.type_key, present).outerjoin(
                    ActivityType, Activity.activity_type_id == ActivityType.id
                ).filter(Activity.activity_id.in_(batch))
                missing.update(
                    key for key, type_key, ok in query
                    if not is_indoor_type_key(type_key) and (not ok or key not in parquet_ids)
                )
            pending = [key for key in pending if key in seen or key in missing]
        candidates = pending[:max(0, limit)] if limit is not None else pending
        succeeded = []
        for offset in range(0, len(candidates), ACTIVITY_SYNC_COMMIT_BATCH_SIZE):
            details_by_id, records = {}, []
            for activity_id in candidates[offset:offset + ACTIVITY_SYNC_COMMIT_BATCH_SIZE]:
                try:
                    with measure_phase("fit_download"):
                        data = await self.garmin_client.get_activity_details(activity_id)
                    if not data:
                        continue
                    with measure_phase("fit_parse"):
                        details = await asyncio.to_thread(self._parse_fit_data, data)
                        if not details or not details.get("records"):
                            continue
                        parsed = await asyncio.to_thread(self.fit_sync._to_parquet_records, int(activity_id), details)
                    if parsed:
                        records.extend(parsed)
                        details_by_id[activity_id] = details
                except Exception:
                    logger.warning("FIT-berikelse feilet for %s", activity_id, exc_info=True)
            if not records:
                continue
            try:
                await asyncio.to_thread(
                    self.storage.save_activity_details, records, replace_activity_ids=list(map(int, details_by_id)),
                )
                activities = self.db.query(Activity).options(defer(Activity.detailed_metrics)).filter(
                    Activity.activity_id.in_(list(details_by_id))
                )
                for activity in activities:
                    details = details_by_id[activity.activity_id]
                    activity.detailed_metrics = details
                    if activity.total_ascent is None:
                        activity.total_ascent = details.get("total_ascent")
                    if activity.total_descent is None:
                        activity.total_descent = details.get("total_descent")
                self.db.commit()
                succeeded.extend(details_by_id)
            except Exception:
                self.db.rollback()
                logger.exception("Kunne ikke lagre FIT-batch; grunndata er bevart")
        failed = len(candidates) - len(succeeded)
        # Legg feil sist slik at en utilgjengelig fil ikke sulter resten av køen.
        done = set(succeeded)
        remaining = pending[len(candidates):] + [key for key in candidates if key not in done]
        state = self.db.query(SyncState).filter_by(key="activities").one()
        state.meta = {**state.meta, "pending_fit_ids": remaining}
        self.db.commit()
        return {
            "status": "Delvis fullført" if remaining else "Fullført",
            "activity_ids": succeeded, "success_count": len(succeeded),
            "total_count": len(candidates), "failed_count": failed,
            "remaining_count": len(remaining), "deferred_count": len(pending) - len(candidates),
            "sync_status": "PARTIAL_SUCCESS" if remaining else "SUCCESS",
        }

    def _periods(
        self, start: datetime, end: datetime, ignore_sync_state: bool,
    ) -> list[tuple[datetime, datetime]]:
        """Garmin tar inklusive lokale datoer, ikke et UTC-tidsintervall."""
        left, right = start.date(), end.date()
        if left > right:
            raise ValueError("Startdato etter sluttdato")
        state = self.db.query(SyncState).filter_by(key="activities").one_or_none()
        meta = (state.meta or {}) if state else {}
        if (meta.get("requested_start") == left.isoformat()
                and meta.get("requested_end") == right.isoformat() and meta.get("resume_from")):
            left = max(left, date.fromisoformat(meta["resume_from"]))
        elif not ignore_sync_state and state and state.last_synced_date:
            latest = state.last_synced_date
            if left <= latest <= right:
                # En vannstand alene beviser ikke at vi har alle historiske dager.
                covered = covered_dates(self.db, left, latest)
                overlap = latest - timedelta(days=settings.ACTIVITY_SYNC_OVERLAP_DAYS)
                while left < overlap and left in covered:
                    left += timedelta(days=1)

        periods = []
        while left <= right:
            last = min(left + timedelta(days=ACTIVITY_INTERVAL_DAYS - 1), right)
            periods.append((
                start if left == start.date() else datetime.combine(left, datetime.min.time(), tzinfo=timezone.utc),
                end if last == right else datetime.combine(last, datetime.max.time(), tzinfo=timezone.utc),
            ))
            left = last + timedelta(days=1)
        return periods

    def _upsert_batch(
        self, rows: list[ImportRow], parquet_ids: set[str] | None,
    ) -> tuple[list[str], list[str], list[str]]:
        """Last bare metadata for ID-ene i batchen, aldri komplette FIT-serier."""
        if not rows:
            return [], [], []
        ids = [row.activity_id for row in rows]
        query = self.db.query(Activity).options(defer(Activity.detailed_metrics)).filter(
            Activity.activity_id.in_(ids)
        )
        has_fit = set()
        if parquet_ids is not None:
            present = Activity.detailed_metrics["records"][0].as_string().is_not(None)
            pairs = query.add_columns(present).all()
            existing = {a.activity_id: a for a, _ in pairs}
            has_fit = {a.activity_id for a, ok in pairs if ok and a.activity_id in parquet_ids}
        else:
            existing = {a.activity_id: a for a in query}
        sources = {s.key: s for s in self.db.query(SyncState).filter(
            SyncState.key.in_([row.source_key for row in rows])
        )}
        type_ids = dict(self.db.query(ActivityType.type_key, ActivityType.id).all())
        type_keys = {v: k for k, v in type_ids.items()}
        inserted, updated, fit_candidates = [], [], []
        for row in rows:
            activity = existing.get(row.activity_id)
            block = row.data.get("activityType") or {}
            key = block.get("typeKey")
            if key and key not in type_ids:
                kind = ActivityType(type_key=key, parent_type_key=block.get("parentTypeKey", "unknown"))
                self.db.add(kind)
                self.db.flush()
                type_ids[key] = kind.id
            fields = row.fields(type_ids.get(key))
            source = sources.get(row.source_key)
            if source is None:
                source = SyncState(key=row.source_key)
                self.db.add(source)
            previous = source.meta or {}
            basis = row.time_basis
            if (basis["timezone_uncertain"] and previous.get("timezone_uncertain") is False
                    and activity and fields["start_time"] == activity.start_time):
                # Ikke la et mindre detaljert svar flytte en reiseøkt til Oslo.
                fields["local_start_date"] = activity.local_start_date
                basis = {key: previous.get(key) for key in basis}
            fingerprint = compute_source_hash(fields)
            source.meta = {**basis, "source_hash": fingerprint}
            if activity is None:
                activity = Activity(activity_id=row.activity_id, **fields)
                self.db.add(activity)
                inserted.append(row.activity_id)
                _link_recommendation_execution(self.db, activity)
            elif previous.get("source_hash") != fingerprint:
                # En ny listelesing skal ikke fjerne eller erstatte mer detaljerte
                # data med en verdi utledet bare fra distanse og tid.
                if row.data.get("steps") is None and activity.total_steps is not None:
                    fields.pop("total_steps")
                if activity.weather_source in {"met_frost", "met_locationforecast", "open_meteo"} or activity.weather_condition not in (
                    None,
                    "garmin_list",
                ):
                    fields.pop("weather_condition", None)
                    fields.pop("temperature", None)
                    fields.pop("weather_source", None)
                changed, _ = apply_activity_field_updates(activity, fields)
                if changed:
                    updated.append(row.activity_id)
            type_key = key or type_keys.get(activity.activity_type_id)
            if parquet_ids is not None and row.activity_id not in has_fit and not is_indoor_type_key(type_key):
                fit_candidates.append(row.activity_id)
        return inserted, updated, fit_candidates

    def _commit_interval(
        self, rows: list[ImportRow], summary: dict,
        start: date, end: date, sync_run_id: int | None, parquet_ids: set[str] | None,
    ) -> list[str]:
        """Bare siste batch bekrefter intervallet. Også en tom liste bekrefter datoene."""
        candidates = []
        for offset in range(0, max(1, len(rows)), ACTIVITY_SYNC_COMMIT_BATCH_SIZE):
            batch = rows[offset:offset + ACTIVITY_SYNC_COMMIT_BATCH_SIZE]
            inserted, updated, missing = self._upsert_batch(batch, parquet_ids)
            candidates.extend(missing)
            added_count = summary["added_count"] + len(inserted)
            updated_count = summary["updated_count"] + len(updated)
            processed = summary["processed"] + len(batch)
            unchanged = processed - added_count - updated_count
            confirmed = offset + len(batch) == len(rows)
            complete = confirmed and end.isoformat() == summary["requested_end"]
            if confirmed:
                record_coverage(self.db, start, end)
                state = advance_activities_sync_state(self.db, end, commit=False)
                # Kø og vannstand lagres atomisk. Også en senere tom Garmin-liste
                # må kunne hente resten, selv etter omstart eller utenfor overlapp.
                pending = (state.meta or {}).get("pending_fit_ids", [])
                if parquet_ids is not None:
                    resolved = {row.activity_id for row in rows}.difference(candidates)
                    pending = list(dict.fromkeys([key for key in pending if key not in resolved] + candidates))
                state.meta = {
                    **(state.meta or {}),
                    "pending_fit_ids": pending,
                    "requested_start": summary["requested_start"],
                    "requested_end": summary["requested_end"],
                    "resume_from": None if complete else (end + timedelta(days=1)).isoformat(),
                }
            if sync_run_id is not None:
                checkpoint = {
                    "last_activity_id": batch[-1].activity_id if batch else None,
                    "last_start_date": batch[-1].local_day.isoformat() if batch else None,
                    "last_confirmed_date": end.isoformat() if confirmed else summary["last_confirmed_date"],
                    "processed": processed,
                    "complete": complete,
                }
                update_sync_run_checkpoint(
                    self.db, sync_run_id, checkpoint, inserted=added_count,
                    updated=updated_count, skipped=unchanged, commit=False,
                )
            self._commit_activity_batch()
            summary["activity_ids"].extend(inserted)
            summary["updated_activity_ids"].extend(updated)
            summary.update(
                processed=processed, total_fetched=added_count + updated_count,
                added_count=added_count, inserted=added_count,
                updated_count=updated_count, updated=updated_count,
                skipped_count=unchanged, unchanged_count=unchanged,
            )
            if confirmed:
                summary["periods_synced"] += 1
                summary["last_confirmed_date"] = end.isoformat()
        return pending

    async def _run_isolated_metric_batch(self, summary: dict, metrics_ids: list[str]) -> None:
        """Ingen aktive ID-er kan fortsatt bety en ventende snapshot-retry."""
        try:
            metrics = (await run_metric_batch_async(self.db, metrics_ids))["summary"]
            self.db.expire_all()
            metrics.update(aggregate_confidence(metrics, confidence_payload(self.db)))
        except Exception:
            logger.exception("Metrikkberegning feilet etter lagring av aktivitetslisten")
            self.db.rollback()
            try:
                update_derived_metrics_state(
                    self.db, skipped=metrics_ids, snapshot_failed=True if not metrics_ids else None,
                )
            except Exception:
                self.db.rollback()
                logger.exception("Kunne ikke merke ventende metrikker")
            metrics = {
                "total_activities": len(metrics_ids), "skipped_activities": len(metrics_ids),
                **aggregate_confidence("reduced"),
            }
            summary["metrics_error"] = "Kunne ikke fullføre avledede metrikker"
        summary["metrics_calculated"] = metrics
        summary.update(aggregate_confidence(summary, metrics))

    def _run_record_batch(self, summary: dict, activity_ids: list[str]) -> None:
        """Oppdater rekordarkivet etter FIT. Feil skal ikke rulle tilbake grunndata."""
        from ..records.record_index_service import process_activity

        unique_ids = list(dict.fromkeys(str(activity_id) for activity_id in activity_ids if activity_id))
        processed = 0
        failed = 0
        for activity_id in unique_ids:
            try:
                process_activity(self.db, self.storage, activity_id, historical=False)
                processed += 1
            except Exception:
                self.db.rollback()
                failed += 1
                logger.warning("Rekordanalyse feilet for aktivitet %s", activity_id, exc_info=True)
        summary["record_archive"] = {
            "processed": processed,
            "failed": failed,
            "total_activities": len(unique_ids),
        }

    async def _run_steady_segment_batch(self, summary: dict, fresh_ids: list[str]) -> None:
        """Segmentfeil skal ikke endre metrikk-confidence eller stoppe synken."""
        from .steady_segment_sync import empty_segment_summary, run_steady_segment_batch

        fit_ids = (summary.get("fit_data_result") or {}).get("activity_ids") or []
        confidence = summary.get("metrics_confidence")
        factor = summary.get("confidence_factor")
        try:
            summary["steady_running_segments"] = await run_steady_segment_batch(
                self.db,
                self.storage,
                list(fresh_ids) + list(fit_ids),
            )
        except Exception:
            logger.exception("Kunne ikke beregne stabile løpssegmenter etter synk")
            summary["steady_running_segments"] = empty_segment_summary()
            summary["steady_running_segments"]["segment_analysis_incomplete"] = True
            summary["steady_running_segments"]["failed"] = 1
        if confidence is not None:
            summary["metrics_confidence"] = confidence
        if factor is not None:
            summary["confidence_factor"] = factor

    async def sync_activities(
        self,
        start_date: datetime,
        end_date: datetime,
        force_refresh_recent: bool = False,
        ignore_sync_state: bool = False,
        skip_fit_download: bool = False,
        sync_run_id: Optional[int] = None,
        fit_data_limit: int | None = None,
    ) -> dict:
        """Importer bekreftede intervaller før separat FIT- og metrikkarbeid."""
        summary = {
            "requested_start": start_date.date().isoformat(), "requested_end": end_date.date().isoformat(),
            "total_fetched": 0, "processed": 0, "periods_synced": 0, "last_confirmed_date": None,
            "added_count": 0, "inserted": 0, "updated_count": 0, "updated": 0,
            "skipped_count": 0, "unchanged_count": 0, "activity_ids": [], "updated_activity_ids": [],
            "success": False, "error_category": None, "failed": 0,
        }
        seen, candidates = set(), []
        checked_fit = False
        parquet_ids = None
        try:
            periods = self._periods(start_date, end_date, ignore_sync_state or force_refresh_recent)
            initialize = getattr(self.garmin_client, "initialize_or_raise", self.garmin_client.initialize)
            with measure_phase("garmin_api"):
                if not await initialize():
                    raise GarminReauthRequiredError("Innlogging hos Garmin mislyktes")
            for left, right in periods:
                with measure_phase("garmin_api"):
                    rows = ordered_rows(await self.garmin_client.get_activities(left, right))
                rows = [row for row in rows if row.activity_id not in seen]
                seen.update(row.activity_id for row in rows)
                if rows and not checked_fit and not skip_fit_download:
                    checked_fit = True
                    try:
                        parquet_ids = await asyncio.to_thread(self.storage.existing_fit_ids)
                    except Exception:
                        logger.warning("Kunne ikke lese FIT-indeks; beholder aktivitetslisten", exc_info=True)
                        summary["fit_data_result"] = {"status": "Feil", "failed_count": 1}
                    try:
                        threshold = await self.garmin_client.get_lactate_threshold_info() or {}
                        if threshold:
                            self._record_lactate_threshold_history(threshold, sync_context="activity_sync")
                    except Exception:
                        self.db.rollback()
                        logger.warning("Kunne ikke hente terskeldata", exc_info=True)
                with measure_phase("database"):
                    candidates = self._commit_interval(
                        rows, summary, left.date(), right.date(), sync_run_id,
                        parquet_ids=parquet_ids,
                    )
        except Exception as exc:
            self.db.rollback()
            category, _, _ = classify_activity_error(exc)
            partial = summary["periods_synced"] or summary["processed"]
            summary.update(
                sync_status=ActivitySyncStatus.PARTIAL_SUCCESS.value if partial else category.value,
                error_category=category.value, failed=1, status="Feil: Ubekreftet aktivitetsintervall",
            )
            logger.error("Aktivitetsimport stoppet: %s (%s)", category.value, type(exc).__name__)
            if not partial:
                return summary
        else:
            summary.update(
                sync_status=(ActivitySyncStatus.SUCCESS if seen else ActivitySyncStatus.SUCCESS_EMPTY).value,
                status="Fullført" if seen else "Ingen aktiviteter i perioden", success=True,
            )

        fresh = summary["activity_ids"] + summary["updated_activity_ids"]
        if skip_fit_download:
            summary["metrics_calculated"] = {"skipped": True, "total_activities": len(fresh)}
            summary.update(aggregate_confidence(confidence_payload(self.db)))
            self._run_record_batch(summary, fresh)
            return summary
        if summary["success"] and candidates and "fit_data_result" not in summary:
            try:
                fit_result = await self._sync_missing_fit(candidates, fit_data_limit, seen, parquet_ids)
                summary["fit_data_result"] = fit_result
                fresh.extend(fit_result["activity_ids"])
            except Exception:
                self.db.rollback()
                logger.exception("Kunne ikke behandle FIT-kø; grunndata er bevart")
                summary["fit_data_result"] = {"status": "Feil", "failed_count": 1}
        if candidates:
            summary.setdefault("fit_data_result", {}).setdefault("remaining_count", len(candidates))
        await self._run_isolated_metric_batch(summary, merge_pending_metric_ids(self.db, fresh))
        self._run_record_batch(summary, fresh)
        await self._run_steady_segment_batch(summary, fresh)
        if summary["success"] and summary.get("metrics_confidence") == "reduced":
            summary["status"] = "Fullført med ufullstendige metrikker"
        try:
            from ..change_hooks import record_activity_sync, record_fit_backfill

            record_activity_sync(self.db, summary, source_ref=str(sync_run_id or summary.get("requested_start")))
            fit_ids = (summary.get("fit_data_result") or {}).get("activity_ids") or []
            if fit_ids:
                record_fit_backfill(self.db, fit_ids, source_ref=str(sync_run_id or "fit"))
        except Exception:
            logger.exception("Kunne ikke registrere årsak etter aktivitetssynk")
        return summary
