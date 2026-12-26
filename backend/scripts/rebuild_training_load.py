"""Offline TSS replay: dry-run by default, resumable batches with --apply."""

from __future__ import annotations

import argparse
import json
from datetime import date

from sqlalchemy.orm import Session, defer

from app.database.models import Activity, SyncState
from app.database.session import SessionLocal
from app.services.activity_time import activity_local_date
from app.services.training_stress_service import (
    TSS_VERSION,
    TrainingStressService,
    activity_date_bounds,
    persist_activity_load,
    tss_needs_refresh,
)


def rebuild(
    db: Session,
    start: date,
    end: date,
    *,
    apply: bool = False,
    batch_size: int = 200,
    max_batches: int | None = None,
) -> dict:
    """Own the transaction. Resume the same range/version at the last committed ID."""
    if end < start or not 1 <= batch_size <= 1000 or (max_batches is not None and max_batches < 1):
        raise ValueError("Ugyldig datointervall, batchstørrelse eller antall batcher")
    key = f"load_rebuild:{TSS_VERSION}:{start}:{end}"
    state = db.query(SyncState).filter_by(key=key).one_or_none() if apply else None
    after = (state.meta or {}).get("after") if state else None
    report = {
        "algorithm_version": TSS_VERSION, "dry_run": not apply, "resumed": after is not None,
        "checked": 0, "changes": 0, "batches": 0, "days_updated": 0, "complete": False,
    }
    try:
        while max_batches is None or report["batches"] < max_batches:
            query = db.query(Activity).options(defer(Activity.detailed_metrics)).filter(
                activity_date_bounds(start, end)
            )
            if after is not None:
                query = query.filter(Activity.activity_id > after)
            rows = query.order_by(Activity.activity_id).limit(batch_size + 1).all()
            for row in rows[:batch_size]:
                after = row.activity_id
                if start <= activity_local_date(row) <= end:
                    report["checked"] += 1
                    changed = persist_activity_load(db, row) if apply else tss_needs_refresh(row, db)
                    report["changes"] += int(changed)
            report["batches"] += 1
            report["complete"] = len(rows) <= batch_size
            if apply:
                if state is None:
                    state = SyncState(key=key)
                    db.add(state)
                # Complete the checkpoint only after the dependent daily state
                # succeeds. On failure both cursor and batch roll back together.
                if report["complete"]:
                    report["days_updated"] = TrainingStressService(db).refresh_daily_load(end)
                state.meta = {"after": None if report["complete"] else after}
                db.commit()
            if report["complete"]:
                break
        return report
    except Exception:
        db.rollback()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--batch-size", type=int, default=200)
    parser.add_argument("--max-batches", type=int)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    with SessionLocal() as db:
        result = rebuild(
            db, args.start, args.end, apply=args.apply,
            batch_size=args.batch_size, max_batches=args.max_batches,
        )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
