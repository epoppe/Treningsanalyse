"""Reproduserbar måling av gjentatt import; ingen Garmin-konto eller eksisterende DB.

Kjør fra backend med PYTHONPATH=. Samme skript kan kjøres mot en annen worktree.
"""

import asyncio
import json
import logging
import os
import statistics
import tempfile
from datetime import datetime, timedelta, timezone
from time import perf_counter
from unittest.mock import patch


class SyntheticGarmin:
    downloads = 0

    async def initialize(self):
        return True

    async def get_lactate_threshold_info(self):
        return None

    async def get_lactate_threshold_speed(self):
        return None

    async def get_activities(self, start, end):
        return [
            {
                "activityId": i,
                "activityName": f"Tur {i}",
                "activityType": {"typeKey": "running"},
                "startTimeGMT": (end - timedelta(hours=i)).strftime("%Y-%m-%d %H:%M:%S"),
                "duration": 1800,
                "distance": 5000,
                "elevationGain": 50,
            }
            for i in range(1, 25)
        ]

    async def get_activity_details(self, activity_id):
        self.downloads += 1
        await asyncio.sleep(0.005)  # Fast simulert I/O, ikke målt Garmin-latenstid
        return None


async def benchmark():
    from sqlalchemy import event, text
    from app.database.models import Activity, Base
    from app.database.session import engine, SessionLocal
    from app.services.sync_service import SyncService
    from app.services.sync_validation import build_sync_validation_report
    from app.storage import DataStorage

    Base.metadata.create_all(engine)
    client = SyntheticGarmin()
    end = datetime(2025, 6, 8, 12, tzinfo=timezone.utc)
    start = end - timedelta(days=7)
    with SessionLocal() as db:
        service = SyncService(client, DataStorage(os.environ["DATA_DIR"]), db)
        await service.sync_activities(start, end, ignore_sync_state=True, skip_fit_download=True)
        activities = db.query(Activity).all()
        assert len(activities) == 24
        records = []
        for activity in activities:
            activity.detailed_metrics = {"records": [{"heart_rate": 145}] * 600}
            records.append({"activity_id": int(activity.activity_id), "timestamp": activity.start_time, "heart_rate": 145})
        db.commit()
        service.storage.save_activity_details(records)
        query_count = 0

        @event.listens_for(engine, "before_cursor_execute")
        def count(*args):
            nonlocal query_count
            query_count += 1

        times, validation, counts, changes = [], [], [], []
        for _ in range(21):
            query_count = 0
            t = perf_counter()
            # Mål import, ikke kostnaden ved å faktisk starte 24 prosesser per runde.
            with patch.object(service.activity_sync, "_run_isolated_metric_batch", return_value=None):
                result = await service.sync_activities(start, end, force_refresh_recent=True, ignore_sync_state=True)
            t2 = perf_counter()
            assert result.get("unchanged_count", 0) + result.get("updated_count", 0) == 24, result
            changes.append(result["updated_count"])
            report = build_sync_validation_report(db, service.storage, start, end)
            validation.append((perf_counter() - t2) * 1000)
            assert report["with_fit"] == 24
            times.append((t2 - t) * 1000)
            counts.append(query_count)
        plan = db.execute(text(
            "EXPLAIN QUERY PLAN SELECT activity_id FROM activities "
            "WHERE start_time >= :start AND start_time <= :end ORDER BY start_time DESC"
        ), {"start": start, "end": end}).all()
        print("Plan:", [row[-1] for row in plan])
        print("Markert oppdatert per identiske import (median):", statistics.median(changes[1:]))
        print("Antall SQL-kall (median):", statistics.median(counts[1:]), "FIT-forsøk (21 runder):", client.downloads)
        for name, values in (("import", times[1:]), ("validation", validation[1:])):
            print(json.dumps({"phase": name, "n": len(values), "p50_ms": round(statistics.median(values), 2),
                              "p95_ms": round(sorted(values)[18], 2), "max_ms": round(max(values), 2)}))
    engine.dispose()


if __name__ == "__main__":
    logging.disable(logging.INFO)
    with tempfile.TemporaryDirectory() as root:
        os.environ.update(TRAININGSANALYSE_DATA_DIR=root, DATA_DIR=root, SKIP_GARMIN_INIT="true",
                          DATABASE_URL=f"sqlite:///{root}/bench.db")
        asyncio.run(benchmark())
