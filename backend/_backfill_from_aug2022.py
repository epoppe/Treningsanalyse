"""Hent og beregn manglende detaljer fra 2022-08-01. Logger bare dekning, ikke måleverdier."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timezone

from sqlalchemy.orm import joinedload

from app.config import settings
from app.database.models.activity import Activity, ActivityType
from app.database.session import SessionLocal
from app.services.garmin_client import GarminClient
from app.services.sync_modules.metrics_service import SyncMetricsService
from app.services.sync_modules.steady_segment_sync import run_steady_segment_batch
from app.services.sync_service import SyncService
from app.storage import DataStorage
from app.utils.activity_filters import is_running_activity

START = datetime(2022, 8, 1, tzinfo=timezone.utc)
RUN_KEYS = {
    "running",
    "trail_running",
    "street_running",
    "track_running",
    "treadmill_running",
    "indoor_running",
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("backfill_aug2022")


def _missing_dynamics(activity: Activity) -> bool:
    return any(
        getattr(activity, field) is None
        for field in (
            "ground_contact_time",
            "stride_length",
            "vertical_oscillation",
            "vertical_ratio",
        )
    )


async def refresh_running_dynamics(sync: SyncService) -> dict:
    activities = (
        sync.db.query(Activity)
        .options(joinedload(Activity.activity_type))
        .join(ActivityType, Activity.activity_type_id == ActivityType.id)
        .filter(Activity.start_time >= START, ActivityType.type_key.in_(RUN_KEYS))
        .order_by(Activity.start_time.asc())
        .all()
    )
    examined = updated = unavailable = failed = 0
    for activity in activities:
        if not _missing_dynamics(activity):
            continue
        examined += 1
        try:
            metrics = await sync.garmin_client.get_activity_summary_metrics(str(activity.activity_id))
            if not metrics:
                unavailable += 1
                continue
            before = (
                activity.ground_contact_time,
                activity.stride_length,
                activity.vertical_oscillation,
                activity.vertical_ratio,
            )
            sync._apply_activity_summary_metrics(activity, metrics)
            after = (
                activity.ground_contact_time,
                activity.stride_length,
                activity.vertical_oscillation,
                activity.vertical_ratio,
            )
            if after != before:
                updated += 1
            elif _missing_dynamics(activity):
                unavailable += 1
            if examined % 20 == 0:
                sync.db.commit()
                logger.info(
                    "Dynamikk fremdrift examined=%s updated=%s unavailable=%s failed=%s",
                    examined,
                    updated,
                    unavailable,
                    failed,
                )
            await asyncio.sleep(0.4)
        except Exception as exc:
            failed += 1
            logger.warning("Dynamikk-henting feilet for en aktivitet: %s", type(exc).__name__)
    sync.db.commit()
    return {
        "examined": examined,
        "updated": updated,
        "unavailable": unavailable,
        "failed": failed,
    }


def recalculate_metrics(sync: SyncService) -> dict:
    activities = (
        sync.db.query(Activity)
        .filter(Activity.start_time >= START)
        .order_by(Activity.start_time.asc())
        .all()
    )
    metrics = SyncMetricsService(sync)
    metrics.begin_batch()
    ok = 0
    failed = 0
    run_ids: list[str] = []
    for index, activity in enumerate(activities, start=1):
        try:
            metrics.calculate_metrics_for_new_activity(str(activity.activity_id), skip_snapshot_recalc=True)
            sync.db.commit()
            ok += 1
        except Exception as exc:
            sync.db.rollback()
            failed += 1
            logger.warning("Beregning feilet for en aktivitet: %s", type(exc).__name__)
        if is_running_activity(activity, include_treadmill=False):
            run_ids.append(str(activity.activity_id))
        if index % 50 == 0:
            logger.info("Beregning fremdrift %s/%s ok=%s failed=%s", index, len(activities), ok, failed)
    metrics.end_batch()
    return {"activities": len(activities), "ok": ok, "failed": failed, "run_ids": run_ids}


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
    try:
        if not await client.initialize():
            raise RuntimeError("Garmin-klient kunne ikke initialiseres")

        logger.info("Starter helsesynk fra %s", START.date())
        await sync.sync_health_data(START, end, force_refresh_recent=False)
        logger.info("Helsesynk ferdig")

        logger.info("Henter manglende løpsdynamikk")
        dynamics = await refresh_running_dynamics(sync)
        logger.info("Dynamikk ferdig %s", dynamics)

        logger.info("Henter prestasjonsmetrikker")
        performance = await sync.sync_garmin_performance_metrics(
            START, end, force_refresh_recent=False, ignore_sync_state=True
        )
        logger.info(
            "Prestasjon ferdig updated=%s skipped=%s failed=%s",
            performance.get("updated_count"),
            performance.get("skipped_count"),
            performance.get("failed_count"),
        )

        logger.info("Beregner aktivitetsmetrikker")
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

        logger.info("Starter historisk helsetidsserie-etterfylling")
        health = await sync.garmin_health_sync.backfill(
            metric_types=None,
            start_date=date(2022, 8, 1),
            end_date=date.today(),
            missing_only=True,
            complete_existing=False,
        )
        logger.info(
            "Tidsserie-backfill status=%s examined_days=%s garmin_calls=%s",
            health.get("status"),
            health.get("examined_days"),
            health.get("garmin_calls") or health.get("actual_garmin_requests"),
        )
        print("BACKFILL_AUG2022_DONE", flush=True)
    finally:
        db.close()


if __name__ == "__main__":
    asyncio.run(main())
