from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database.models.sync_state import SyncState
from app.services.activity_coverage import covered_dates, record_coverage


def test_only_committed_intervals_confirm_rest_days():
    engine = create_engine("sqlite://")
    SyncState.__table__.create(engine)
    days = [date(2026, 6, i) for i in range(1, 9)]
    with Session(engine, autoflush=False) as db:
        db.add(SyncState(key="activities", last_synced_date=days[-1]))
        db.commit()
        assert not covered_dates(db, days[0], days[-1])
        record_coverage(db, days[5], days[7])
        record_coverage(db, days[0], days[3])
        record_coverage(db, days[1], days[2])
        db.commit()
        assert covered_dates(db, days[1], days[6]) == set(days[1:7]) - {days[4]}
        record_coverage(db, days[4], days[4])
        assert covered_dates(db, days[0], days[-1]) == set(days)
        db.rollback()
    with Session(engine) as db:
        assert days[4] not in covered_dates(db, days[0], days[-1])
