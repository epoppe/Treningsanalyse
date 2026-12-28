from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..database.models.activity import GarminPerformanceMetric
from ..dependencies import get_db
from ..services.health_local_read import (
    read_heart_rate_day,
    read_local_overview,
    read_resting_heart_rate,
    read_training_status,
)

router = APIRouter()


@router.get("/garmin-performance")
async def get_garmin_performance_metrics(
    start_date: date = Query(..., description="Startdato YYYY-MM-DD"),
    end_date: date = Query(..., description="Sluttdato YYYY-MM-DD"),
    db: Session = Depends(get_db),
):
    """Hent lagrede Garmin VO2max/status/load/endurance/hill-metrikker fra databasen."""
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())
    rows = (
        db.query(GarminPerformanceMetric)
        .filter(GarminPerformanceMetric.date >= start_dt)
        .filter(GarminPerformanceMetric.date <= end_dt)
        .order_by(GarminPerformanceMetric.date)
        .all()
    )
    return [
        {
            column.name: getattr(row, column.name)
            for column in GarminPerformanceMetric.__table__.columns
        }
        for row in rows
    ]


@router.get("/heart-rate")
async def get_heart_rate(date: Optional[str] = None, db: Session = Depends(get_db)):
    """Les lagret hvilepuls og søvnpuls. Vanlig GET kaller ikke Garmin."""
    try:
        target = datetime.strptime(date, "%Y-%m-%d").date() if date else datetime.now().date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Ugyldig datoformat. Bruk YYYY-MM-DD.")
    return read_heart_rate_day(db, target)


@router.get("/resting-heart-rate/{date}")
async def get_resting_heart_rate(date: str, db: Session = Depends(get_db)):
    """Les lagret hvilepuls. Manglende lokal verdi gir null, ikke Garmin-kall."""
    try:
        day = datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Ugyldig datoformat. Bruk YYYY-MM-DD")
    return read_resting_heart_rate(db, day)


@router.get("/training-status")
async def get_training_status(
    days: int = Query(7, description="Antall dager å hente data for"),
    db: Session = Depends(get_db),
):
    """Les lagret treningsstatus. Endepunktet henter ikke live fra Garmin."""
    return read_training_status(db, days)


@router.get("/all")
async def get_all_data(
    days: int = Query(7, description="Antall dager å hente data for"),
    db: Session = Depends(get_db),
):
    """Les lagrede aktiviteter, hvilepuls, stress og treningsstatus for perioden."""
    return read_local_overview(db, days)
