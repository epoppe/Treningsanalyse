"""Bekreftede lokale kalenderdager. En siste synkdato beviser ikke dekning bakover."""

from datetime import date, timedelta

from sqlalchemy.orm import Session

from ..database.models.sync_state import SyncState

_KEY = "activity_coverage_v1"
_DAY = timedelta(days=1)


def _intervals(state: SyncState | None) -> list[tuple[date, date]]:
    if state is None:
        return []
    return [
        (date.fromisoformat(left), date.fromisoformat(right))
        for left, right in (state.meta or {}).get("intervals", [])
    ]


def record_coverage(db: Session, start: date, end: date) -> None:
    """Kalles først ved bekreftet intervall, i samme transaksjon som sjekkpunktet."""
    if end < start:
        raise ValueError("Sluttdato er før startdato")
    state = db.query(SyncState).filter_by(key=_KEY).one_or_none()
    intervals = _intervals(state)
    merged: list[tuple[date, date]] = []
    for left, right in sorted([*intervals, (start, end)]):
        if merged and left - merged[-1][1] <= _DAY:
            merged[-1] = (merged[-1][0], max(right, merged[-1][1]))
        else:
            merged.append((left, right))
    if merged == intervals:
        return
    if state is None:
        state = SyncState(key=_KEY)
        db.add(state)
    state.meta = {"intervals": [[a.isoformat(), b.isoformat()] for a, b in merged]}
    db.flush()


def earliest_covered_day(db: Session, end: date) -> date | None:
    """Første bekreftede dag på eller før sluttdato. Leser intervallene én gang."""
    starts = [left for left, _right in _intervals(
        db.query(SyncState).filter_by(key=_KEY).one_or_none()
    ) if left <= end]
    return min(starts) if starts else None


def covered_dates(db: Session, start: date, end: date) -> set[date]:
    state = db.query(SyncState).filter_by(key=_KEY).one_or_none()
    days = set()
    for left, right in _intervals(state):
        first = max(left, start)
        days.update(first + i * _DAY for i in range((min(right, end) - first).days + 1))
    return days
