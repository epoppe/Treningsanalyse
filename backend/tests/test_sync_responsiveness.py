"""Kontrollert HTTP-måling mens en reell spawn-prosess henger, uten kontakt med Garmin."""

import asyncio
import multiprocessing
import statistics
from datetime import datetime
from time import perf_counter

import httpx
from fastapi import FastAPI
from sqlalchemy.orm import sessionmaker

from app.database.models import Activity, Base
from app.database.session import create_db_engine
from app.dependencies import get_db
from app.middleware.cache_headers import CacheHeadersMiddleware
from app.routers import dashboard, sync
from app.services import sync_job_store, sync_run_service
from app.services.sync_modules import metric_isolation as isolation
from app.storage import DataStorage


def _snapshot(conn):
    conn.send({"ok": True})


def test_job_status_and_dashboard_available_during_hung_metric(tmp_path, monkeypatch):
    engine = create_db_engine(f"sqlite:///{tmp_path}/jobs.db")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    store = sync_job_store.PersistedSyncJobs()
    for module in (sync_job_store, sync_run_service, sync):
        monkeypatch.setattr(module, "SessionLocal", factory)
    monkeypatch.setattr(sync_job_store, "_store", store)
    monkeypatch.setattr(sync, "sync_jobs", store)
    app = FastAPI()
    app.add_middleware(CacheHeadersMiddleware)
    app.include_router(sync.router, prefix="/api/sync")
    app.include_router(dashboard.router)
    app.state.data_storage = DataStorage(str(tmp_path))

    def sessions():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = sessions
    with factory() as db:
        db.add(Activity(activity_id="hang", duration=1800, start_time=datetime.now()))
        isolation.update_derived_metrics_state(db, skipped=["hang"])
    calculator = isolation.IsolatedMetricCalculator
    started = asyncio.Event()

    class SlowMetric(calculator):
        def __init__(self, db):
            super().__init__(db, timeout_seconds=3, activity_target=isolation._isolation_test_worker,
                             snapshot_target=_snapshot)

        async def calculate_async(self, activity_id):
            started.set()
            return await super().calculate_async(activity_id)

    monkeypatch.setattr(isolation, "IsolatedMetricCalculator", SlowMetric)

    async def probe():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            job = asyncio.create_task(client.post("/api/sync/metrics/retry"))
            await asyncio.wait_for(started.wait(), timeout=5)
            key = next(iter(store))
            path = f"/api/sync/status/{key}"
            timings = []
            dashboard_call = asyncio.create_task(client.get("/api/dashboard/today"))
            for _ in range(40):
                start = perf_counter()
                response = await client.get(path)
                timings.append((perf_counter() - start) * 1000)
                assert response.json()["status"] == "processing"
                assert "no-store" in response.headers["cache-control"]
                await asyncio.sleep(0.02)
            view = await dashboard_call
            assert view.status_code == 200, view.text
            assert "no-store" in view.headers["cache-control"]
            assert not job.done()
            p95 = sorted(timings)[37]
            print(f"HTTP ASGI status n=40 p50={statistics.median(timings):.2f} ms "
                  f"p95={p95:.2f} ms max={max(timings):.2f} ms, dashboard={view.status_code}")
            assert p95 < 500
            assert (await job).status_code == 202
            assert (await client.get(path)).json()["status"] == "failed"
            assert not store._leases

    from app.services.coaching_job_runner import RUNNER

    before = set(multiprocessing.active_children())
    asyncio.run(probe())
    leftover = set(multiprocessing.active_children()) - before
    # GET /today kan starte en coaching-forhåndsvisning. Den hengende metrikkprosessen skal være borte.
    with RUNNER._lock:
        runner_pids = {proc.pid for proc in RUNNER._processes.values() if proc.pid}
    assert {proc.pid for proc in leftover} <= runner_pids
    RUNNER.reset_for_tests()
    assert not set(multiprocessing.active_children()) - before
    with factory() as db:
        assert db.get(Activity, "hang").duration == 1800
