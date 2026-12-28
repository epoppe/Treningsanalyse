"""Hent og beregn alle Garmin-data så langt tilbake som kilden har dem.

Logger bare dekning, ikke måleverdier.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import joinedload

from app.config import settings
from app.database.models.activity import Activity, ActivityType
from app.database.models.sleep import Sleep
from app.database.models.steady_running_segment import SteadyRunningSegmentState
from app.database.session import SessionLocal
from app.services.body_battery_service import BodyBatteryService
from app.services.garmin_client import GarminClient
from app.services.sleep_data_mapping import apply_sleep_data_to_row
from app.services.sync_modules.metrics_service import SyncMetricsService
from app.services.sync_modules.steady_segment_sync import run_steady_segment_batch
from app.services.sync_service import SyncService
from app.storage import DataStorage
from app.utils.activity_filters import is_running_activity

ACTIVITY_START = datetime(2008, 4, 16, tzinfo=timezone.utc)
SLEEP_START = datetime(2021, 1, 1, tzinfo=timezone.utc)
PERFORMANCE_START = datetime(2015, 1, 11, tzinfo=timezone.utc)
WELLNESS_START = datetime(2021, 7, 7, tzinfo=timezone.utc)
HRV_START = datetime(2022, 7, 30, tzinfo=timezone.utc)
DETAIL_SERIES_START = date(2026, 8, 1)
RUN_KEYS = {
    "running",
    "trail_running",
    "street_running",
    "track_running",
    "treadmill_running",
    "indoor_running",
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("backfill_full_history")


VERTICAL_RATIO_FLOOR = date(2016, 2, 26)
ANAEROBIC_TE_FLOOR = date(2021, 1, 1)
SUMMARY_ATTEMPT_FILE = "_backfill_summary_attempted.json"


def _activity_day(activity: Activity) -> date | None:
    if activity.start_time is None:
        return None
    return activity.start_time.date()


def _missing_dynamics(activity: Activity) -> bool:
    fields = ["ground_contact_time", "stride_length", "vertical_oscillation"]
    day = _activity_day(activity)
    if day is None or day >= VERTICAL_RATIO_FLOOR:
        fields.append("vertical_ratio")
    return any(getattr(activity, field) is None for field in fields)


def _missing_summary(activity: Activity) -> bool:
    running = is_running_activity(activity, include_treadmill=True)
    day = _activity_day(activity)
    missing_anaerobic = (
        activity.total_anaerobic_training_effect is None
        and (day is None or day >= ANAEROBIC_TE_FLOOR)
    )
    return (
        (running and _missing_dynamics(activity))
        or activity.total_training_effect is None
        or missing_anaerobic
    )


def _load_summary_attempts() -> set[str]:
    from pathlib import Path
    import json
    import re

    attempted: set[str] = set()
    path = Path(__file__).with_name(SUMMARY_ATTEMPT_FILE)
    if path.exists():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            attempted.update(str(item) for item in payload)
        except Exception:
            pass
    return attempted


def _save_summary_attempts(attempted: set[str]) -> None:
    from pathlib import Path
    import json

    path = Path(__file__).with_name(SUMMARY_ATTEMPT_FILE)
    path.write_text(json.dumps(sorted(attempted)), encoding="utf-8")


async def refresh_activity_summaries(sync: SyncService) -> dict:
    activities = (
        sync.db.query(Activity)
        .options(joinedload(Activity.activity_type))
        .join(ActivityType, Activity.activity_type_id == ActivityType.id)
        .filter(Activity.start_time >= datetime(2015, 2, 2, tzinfo=timezone.utc))
        .order_by(Activity.start_time.asc())
        .all()
    )
    examined = updated = unavailable = failed = skipped_attempted = 0
    attempted = _load_summary_attempts()
    for activity in activities:
        if not _missing_summary(activity):
            continue
        activity_id = str(activity.activity_id)
        if activity_id in attempted:
            skipped_attempted += 1
            continue
        examined += 1
        try:
            metrics = await sync.garmin_client.get_activity_summary_metrics(activity_id)
            attempted.add(activity_id)
            if examined % 20 == 0:
                _save_summary_attempts(attempted)
            if not metrics:
                unavailable += 1
                continue
            before = (
                activity.ground_contact_time,
                activity.stride_length,
                activity.vertical_oscillation,
                activity.vertical_ratio,
                activity.vo2_max,
                activity.total_training_effect,
                activity.total_anaerobic_training_effect,
            )
            sync._apply_activity_summary_metrics(activity, metrics)
            after = (
                activity.ground_contact_time,
                activity.stride_length,
                activity.vertical_oscillation,
                activity.vertical_ratio,
                activity.vo2_max,
                activity.total_training_effect,
                activity.total_anaerobic_training_effect,
            )
            if after != before:
                updated += 1
            else:
                unavailable += 1
            if examined % 20 == 0:
                sync.db.commit()
                logger.info(
                    "Aktivitetsdetaljer examined=%s updated=%s unavailable=%s failed=%s",
                    examined,
                    updated,
                    unavailable,
                    failed,
                )
            await asyncio.sleep(0.35)
        except Exception as exc:
            failed += 1
            logger.warning("Aktivitetsdetaljer feilet: %s", type(exc).__name__)
    sync.db.commit()
    _save_summary_attempts(attempted)
    return {
        "examined": examined,
        "updated": updated,
        "unavailable": unavailable,
        "failed": failed,
        "skipped_attempted": skipped_attempted,
    }


def remap_sleep_details_from_local(sync: SyncService) -> dict:
    rows = (
        sync.db.query(Sleep)
        .filter(Sleep.sleep_date >= date(2021, 1, 1), Sleep.detailed_sleep_data.isnot(None))
        .order_by(Sleep.sleep_date.asc())
        .all()
    )
    examined = updated = 0
    for row in rows:
        examined += 1
        before = (
            row.average_spo2,
            row.average_respiration_rate,
            row.average_heart_rate,
            row.lowest_spo2,
            row.lowest_heart_rate,
            row.highest_heart_rate,
        )
        apply_sleep_data_to_row(row, {"detailed_sleep_data": row.detailed_sleep_data})
        after = (
            row.average_spo2,
            row.average_respiration_rate,
            row.average_heart_rate,
            row.lowest_spo2,
            row.lowest_heart_rate,
            row.highest_heart_rate,
        )
        if after != before:
            updated += 1
        if examined % 200 == 0:
            sync.db.commit()
    sync.db.commit()
    return {"examined": examined, "updated": updated, "garmin_calls": 0}


async def refresh_sleep_details(sync: SyncService) -> dict:
    local = remap_sleep_details_from_local(sync)
    logger.info("Søvndetaljer lokalt remappet %s", local)
    rows = (
        sync.db.query(Sleep)
        .filter(
            Sleep.sleep_date >= date(2021, 1, 1),
            Sleep.detailed_sleep_data.is_(None),
        )
        .order_by(Sleep.sleep_date.asc())
        .all()
    )
    examined = updated = unavailable = failed = 0
    for row in rows:
        examined += 1
        try:
            payload = await sync.garmin_client.get_sleep_data(
                datetime.combine(row.sleep_date, datetime.min.time(), tzinfo=timezone.utc)
            )
            if not payload:
                unavailable += 1
                continue
            before = (row.average_spo2, row.average_respiration_rate, row.average_heart_rate)
            apply_sleep_data_to_row(row, payload)
            after = (row.average_spo2, row.average_respiration_rate, row.average_heart_rate)
            if after != before:
                updated += 1
            else:
                unavailable += 1
            if examined % 25 == 0:
                sync.db.commit()
                logger.info(
                    "Søvndetaljer examined=%s updated=%s unavailable=%s failed=%s",
                    examined,
                    updated,
                    unavailable,
                    failed,
                )
            await asyncio.sleep(0.25)
        except Exception as exc:
            failed += 1
            logger.warning("Søvndetaljer feilet: %s", type(exc).__name__)
    sync.db.commit()
    return {
        "local": local,
        "examined": examined,
        "updated": updated,
        "unavailable": unavailable,
        "failed": failed,
    }


def _previously_unavailable_fit_ids() -> set[int]:
    from pathlib import Path
    import re

    log_path = Path(__file__).with_name("_backfill_full_history.log")
    if not log_path.exists():
        return set()
    raw = log_path.read_bytes()
    text = raw.decode("utf-16") if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff") else raw.decode("utf-8", errors="replace")
    ids = set(re.findall(r"Ingen FIT-data tilgjengelig for aktivitet (\d+)", text))
    ids |= set(re.findall(r"Ingen gyldige FIT-records funnet for aktivitet (\d+)", text))
    ids |= set(re.findall(r"Download failed for path '/download-service/files/activity/(\d+)'", text))
    if "FIT ferdig success=0" in text:
        ids |= set(re.findall(r"Laster ned FIT-data for aktivitet (\d+)", text))
    return {int(item) for item in ids}


def missing_fit_ids(sync: SyncService) -> list[int]:
    existing = sync.fit_sync.get_existing_fit_ids()
    missing: list[int] = []
    for (activity_id,) in sync.db.query(Activity.activity_id).order_by(Activity.start_time.asc()):
        if not str(activity_id).isdecimal():
            continue
        key = int(activity_id)
        if key not in existing:
            missing.append(key)
    return missing


def _needs_recalc(activity: Activity) -> bool:
    has_tss = (
        activity.training_stress_score is not None
        or activity.legacy_training_stress_score is not None
        or activity.original_tss is not None
    )
    if not has_tss:
        return True
    if is_running_activity(activity, include_treadmill=True) and activity.avg_efficiency_factor is None:
        return True
    return False


def recalculate_metrics(sync: SyncService) -> dict:
    activities = [
        activity
        for activity in sync.db.query(Activity).order_by(Activity.start_time.asc()).all()
        if _needs_recalc(activity)
    ]
    metrics = SyncMetricsService(sync)
    metrics.begin_batch()
    ok = 0
    failed = 0
    run_ids: list[str] = []
    calculated_ids = {
        str(row.activity_id)
        for row in sync.db.query(SteadyRunningSegmentState.activity_id)
        .filter(
            SteadyRunningSegmentState.status.in_(
                ("CALCULATED", "NO_VALID_SEGMENTS", "NOT_APPLICABLE", "MISSING_FIT_DATA")
            )
        )
        .all()
    }
    for index, activity in enumerate(activities, start=1):
        try:
            metrics.calculate_metrics_for_new_activity(str(activity.activity_id), skip_snapshot_recalc=True)
            sync.db.commit()
            ok += 1
        except Exception as exc:
            sync.db.rollback()
            failed += 1
            logger.warning("Beregning feilet: %s", type(exc).__name__)
        if is_running_activity(activity, include_treadmill=False) and str(activity.activity_id) not in calculated_ids:
            run_ids.append(str(activity.activity_id))
        if index % 50 == 0:
            logger.info("Beregning fremdrift %s/%s ok=%s failed=%s", index, len(activities), ok, failed)
    metrics.end_batch()
    missing_segments = [
        str(activity.activity_id)
        for activity in sync.db.query(Activity).order_by(Activity.start_time.asc()).all()
        if is_running_activity(activity, include_treadmill=False)
        and str(activity.activity_id) not in calculated_ids
    ]
    return {
        "activities": len(activities),
        "ok": ok,
        "failed": failed,
        "run_ids": list(dict.fromkeys(run_ids + missing_segments)),
    }


async def sync_body_battery_history(sync: SyncService, start: date, end: date) -> None:
    service = BodyBatteryService(sync.garmin_client)
    cursor = start
    while cursor <= end:
        chunk_end = min(end, date(cursor.year, 12, 31))
        logger.info("Body Battery %s -> %s", cursor.isoformat(), chunk_end.isoformat())
        await service.sync_body_battery_data_to_database(sync.db, cursor.isoformat(), chunk_end.isoformat())
        cursor = chunk_end + timedelta(days=1)


async def main() -> None:
    db = SessionLocal()
    storage = DataStorage(settings.DATA_DIR)
    client = GarminClient(
        email=settings.GARMIN_EMAIL,
        password=settings.GARMIN_PASSWORD,
        token_dir=settings.TOKEN_DIR,
    )
    sync = SyncService(client, storage, db)
    end = datetime.now(timezone.utc)
    today = date.today()
    try:
        if not await client.initialize():
            raise RuntimeError("Garmin-klient kunne ikke initialiseres")

        existing_activities = db.query(Activity).count()
        last_activity = db.query(Activity.start_time).order_by(Activity.start_time.desc()).first()
        if existing_activities >= 2200 and last_activity and last_activity[0] is not None:
            recent_start = last_activity[0]
            if recent_start.tzinfo is None:
                recent_start = recent_start.replace(tzinfo=timezone.utc)
            recent_start = recent_start - timedelta(days=1)
            logger.info(
                "Hopper over historisk aktivitetsliste, %s aktiviteter ligger allerede lokalt. Sjekker bare nye fra %s",
                existing_activities,
                recent_start.date(),
            )
            activities = await sync.sync_activities(
                recent_start,
                end,
                ignore_sync_state=True,
                skip_fit_download=True,
            )
        else:
            logger.info("Synkroniserer aktiviteter fra %s", ACTIVITY_START.date())
            activities = await sync.sync_activities(
                ACTIVITY_START,
                end,
                ignore_sync_state=True,
                skip_fit_download=True,
            )
        logger.info(
            "Aktiviteter ferdig fetched=%s inserted=%s updated=%s",
            activities.get("total_fetched"),
            activities.get("inserted") or activities.get("added_count"),
            activities.get("updated") or activities.get("updated_count"),
        )

        missing_fit = missing_fit_ids(sync)
        previously_unavailable = _previously_unavailable_fit_ids()
        missing_fit = [activity_id for activity_id in missing_fit if activity_id not in previously_unavailable]
        logger.info(
            "Laster ned manglende FIT-filer: %s (hopper over %s allerede forsøkt uten lokal fil)",
            len(missing_fit),
            len(previously_unavailable),
        )
        fit_result = (
            await sync.download_fit_data_for_activities(missing_fit)
            if missing_fit
            else {"success_count": 0, "failed_count": 0}
        )
        logger.info(
            "FIT ferdig success=%s failed=%s",
            fit_result.get("success_count"),
            fit_result.get("failed_count"),
        )

        logger.info("Henter HRV fra %s", HRV_START.date())
        await sync.hrv_sync.sync_hrv_data(HRV_START, end, force_refresh_recent=False)

        logger.info("Henter hvilepuls fra %s", WELLNESS_START.date())
        await sync.rhr_sync.sync_resting_heart_rate_data(WELLNESS_START, end, force_refresh_recent=False)

        logger.info("Henter Body Battery fra %s", WELLNESS_START.date())
        await sync_body_battery_history(sync, WELLNESS_START.date(), today)

        logger.info("Henter søvn fra %s", SLEEP_START.date())
        await sync.sleep_sync.sync_sleep_data(SLEEP_START, end, force_refresh_recent=False)
        sleep_details = await refresh_sleep_details(sync)
        logger.info("Søvndetaljer ferdig %s", sleep_details)

        logger.info("Henter stress fra %s", WELLNESS_START.date())
        await sync.stress_sync.sync_stress_data(WELLNESS_START, end, force_refresh_recent=False)
        stress_details = await sync.backfill_detailed_stress(
            start_date=DETAIL_SERIES_START,
            end_date=today,
        )
        logger.info(
            "Stressdetaljer ferdig %s",
            {
                k: stress_details.get(k)
                for k in ("updated_days", "examined_days", "skipped_complete_days", "unavailable_days", "status")
                if isinstance(stress_details, dict)
            },
        )

        logger.info("Henter manglende aktivitetsdetaljer fra 2015")
        summaries = await refresh_activity_summaries(sync)
        logger.info("Aktivitetsdetaljer ferdig %s", summaries)

        logger.info("Henter prestasjonsmetrikker fra %s", PERFORMANCE_START.date())
        performance = await sync.sync_garmin_performance_metrics(
            PERFORMANCE_START,
            end,
            force_refresh_recent=False,
            ignore_sync_state=True,
        )
        logger.info(
            "Prestasjon ferdig updated=%s skipped=%s failed=%s",
            performance.get("updated_count"),
            performance.get("skipped_count"),
            performance.get("failed_count"),
        )

        logger.info("Henter vær for aktiviteter som mangler det")
        weather = await sync.sync_activity_weather(
            ACTIVITY_START,
            end,
            force_refresh_recent=False,
            ignore_sync_state=True,
            skip_existing_local=True,
        )
        logger.info("Vær ferdig %s", {k: weather.get(k) for k in list(weather)[:8]} if isinstance(weather, dict) else weather)

        logger.info("Beregner aktivitetsmetrikker for hele historikken")
        calc = recalculate_metrics(sync)
        run_ids = calc.pop("run_ids")
        logger.info("Beregning ferdig %s", calc)

        logger.info("Beregner stabile løpssegmenter for %s løp", len(run_ids))
        segments = await run_steady_segment_batch(db, storage, run_ids)
        logger.info(
            "Segmenter ferdig calculated=%s no_valid=%s failed=%s",
            segments.get("calculated"),
            segments.get("no_valid_segments"),
            segments.get("failed"),
        )

        logger.info("Henter manglende steg og intensitet fra %s", WELLNESS_START.date())
        daily = await sync.garmin_health_sync.backfill(
            metric_types=["steps", "intensity_minutes"],
            start_date=WELLNESS_START.date(),
            end_date=today,
            missing_only=True,
            complete_existing=False,
        )
        logger.info(
            "Dags-steg/intensitet status=%s examined_days=%s garmin_calls=%s",
            daily.get("status"),
            daily.get("examined_days"),
            daily.get("garmin_calls") or daily.get("actual_garmin_requests"),
        )

        logger.info("Henter manglende dags-puls og stressdetaljer fra %s", DETAIL_SERIES_START.isoformat())
        recent_series = await sync.garmin_health_sync.backfill(
            metric_types=["heart_rate_day", "stress_detail"],
            start_date=DETAIL_SERIES_START,
            end_date=today,
            missing_only=True,
            complete_existing=False,
        )
        logger.info(
            "Nylige dags-serier status=%s examined_days=%s garmin_calls=%s",
            recent_series.get("status"),
            recent_series.get("examined_days"),
            recent_series.get("garmin_calls") or recent_series.get("actual_garmin_requests"),
        )

        logger.info("Henter detaljerte natt-/døgnserier fra %s", DETAIL_SERIES_START.isoformat())
        details = await sync.garmin_health_sync.backfill(
            metric_types=["hrv_night", "sleep_timeline", "respiration_day", "spo2_day"],
            start_date=DETAIL_SERIES_START,
            end_date=today,
            missing_only=True,
            complete_existing=False,
        )
        logger.info(
            "Detaljserier status=%s examined_days=%s garmin_calls=%s",
            details.get("status"),
            details.get("examined_days"),
            details.get("garmin_calls") or details.get("actual_garmin_requests"),
        )
        print("BACKFILL_FULL_HISTORY_DONE", flush=True)
    finally:
        db.close()


if __name__ == "__main__":
    asyncio.run(main())
