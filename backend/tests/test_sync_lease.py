from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from sqlalchemy.orm import sessionmaker

from app.database.models import Base, SyncJob, SyncRun
from app.database.session import create_db_engine
from app.services import sync_job_store as jobs
from app.services.sync_lock_service import GLOBAL_SYNC_LOCK, release_lock, try_acquire_lock


def test_concurrent_claim_only_one_winner(tmp_path):
    engine = create_db_engine(f"sqlite:///{tmp_path}/lock.db")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    barrier = Barrier(2)

    def claim(owner):
        with factory() as db:
            barrier.wait(timeout=5)
            return try_acquire_lock(db, GLOBAL_SYNC_LOCK, owner)

    with ThreadPoolExecutor(2) as pool:
        winners = list(pool.map(claim, ["a", "b"]))
    assert sum(winners) == 1
    with factory() as db:
        assert not release_lock(db, GLOBAL_SYNC_LOCK, "b" if winners[0] else "a")


def test_restart_keeps_checkpoint_and_does_not_replay_live_job(tmp_path, monkeypatch):
    engine = create_db_engine(f"sqlite:///{tmp_path}/restart.db")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(jobs, "SessionLocal", factory)
    monkeypatch.setattr(jobs, "_store", None)
    with factory() as db:
        db.add(SyncJob(job_id="old", status="processing", job_type="full_sync"))
        db.add(SyncRun(job_id="old", status="processing", job_type="full_sync", checkpoint={"processed": 100}))
        assert try_acquire_lock(db, GLOBAL_SYNC_LOCK, "old", ttl_seconds=-1)
    assert jobs.get_job("old")["status"] == "failed"
    new_id, job, reused = jobs.acquire_job_slot("full_sync")
    assert not reused
    monkeypatch.setattr(jobs, "_store", None)
    assert jobs.acquire_job_slot("full_sync")[0] == new_id
    job.update(status="completed")
    assert jobs.get_job(new_id)["status"] == "completed"
    with factory() as db:
        old = db.query(SyncRun).one()
        assert old.status == "failed"
        assert old.checkpoint == {"processed": 100}
