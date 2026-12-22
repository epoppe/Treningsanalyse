from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import func
from typing import List, Optional
from datetime import datetime, date, timedelta, timezone
from ..database.models.summaries import DailySummary, WeeklySummary, MonthlySummary
from ..database.models.sync_state import SyncState
from ..services.analysis_service import AnalysisService
from ..services.sleep_data_mapping import apply_sleep_data_to_row
from ..storage import DataStorage
from ..dependencies import get_analysis_service, get_db, get_data_storage, get_garmin_client
from ..services.garmin_client import GarminClient
import logging
from ..database.models.activity import Activity
from ..services.comparable_session_service import personal_baselines
from ..services.segment_hr_history_service import DEFAULT_HISTORY_MONTHS, segment_hr_history
from ..services.segment_hr_trend_service import DEFAULT_WINDOW_DAYS, segment_hr_trend
from ..services.segment_speed_standardization_service import segment_speed_at_hr_with_mode
from ..services.load_speed_response_service import (
    DEFAULT_MONTHS as LOAD_SPEED_DEFAULT_MONTHS,
    DEFAULT_TARGET_HR_BPM,
    load_speed_response,
)
from ..services.threshold_speed_response_service import threshold_speed_response
from ..services.vo2_speed_response_service import vo2_speed_response
from ..services.easy_volume_speed_response_service import easy_volume_speed_response
from ..services.threshold_time_response_service import threshold_time_response
from ..services.session_classification_quality_service import session_classification_quality
from ..services.hrv_speed_response_service import (
    DEFAULT_MONTHS as HRV_SPEED_DEFAULT_MONTHS,
    hrv_speed_response,
)
from ..services.quality_session_spacing_response_service import (
    DEFAULT_MONTHS as QUALITY_SPACING_DEFAULT_MONTHS,
    quality_session_spacing_response,
)
from ..services.resting_hr_speed_response_service import (
    DEFAULT_MONTHS as RESTING_HR_SPEED_DEFAULT_MONTHS,
    resting_hr_speed_response,
)
from ..services.sleep_speed_response_service import (
    DEFAULT_MONTHS as SLEEP_SPEED_DEFAULT_MONTHS,
    sleep_speed_response,
)
from ..services.recovery_analysis_coverage_service import recovery_analysis_coverage
from ..services.training_response_evidence_service import training_response_evidence
from ..services.grade_hr_model_service import grade_hr_model
from ..services.temperature_hr_model_service import DEFAULT_MODEL_MONTHS, temperature_hr_model
from ..services.goal_context_service import performance_history
from ..services.recommendation_outcome_service import advice_history
from ..services.vo2_max_resolver import build_vo2_max_precise_lookup, resolve_effective_vo2_max
import json

logger = logging.getLogger(__name__)

router = APIRouter(
    tags=["Analysis"]
)

def _aggregate_breakdown_for_types(breakdown: dict, activity_types: List[str]) -> tuple[dict, dict]:
    """Summerer faktiske verdier per valgt aktivitetstype fra breakdown."""
    filtered_breakdown = {}
    totals = {"count": 0, "distance": 0.0, "duration": 0.0, "calories": 0.0, "ascent": 0.0}

    for activity_type in activity_types:
        entry = breakdown.get(activity_type)
        if not entry:
            continue
        filtered_breakdown[activity_type] = entry
        totals["count"] += int(entry.get("count") or 0)
        totals["distance"] += float(entry.get("distance") or 0)
        totals["duration"] += float(entry.get("duration") or 0)
        totals["calories"] += float(entry.get("calories") or 0)
        totals["ascent"] += float(entry.get("ascent") or 0)

    return filtered_breakdown, totals


def filter_summaries_by_activity_types(summaries, activity_types: List[str]):
    """Filtrer sammendrag basert på aktivitetstyper"""
    if not activity_types:
        return summaries
    
    filtered_summaries = []
    for summary in summaries:
        if not summary.activity_types_breakdown:
            continue
        
        # Parse JSON
        try:
            breakdown = json.loads(summary.activity_types_breakdown) if isinstance(summary.activity_types_breakdown, str) else summary.activity_types_breakdown
        except Exception:
            continue
        
        if not any(activity_type in breakdown for activity_type in activity_types):
            continue

        filtered_breakdown, totals = _aggregate_breakdown_for_types(breakdown, activity_types)
        if totals["count"] <= 0:
            continue

        summary.total_activities = totals["count"]
        summary.total_distance = totals["distance"]
        summary.total_duration = totals["duration"]
        summary.total_calories = totals["calories"]
        if totals["ascent"] > 0:
            summary.total_ascent = totals["ascent"]
        elif summary.total_ascent and breakdown:
            total_distance_all = sum(float(data.get("distance") or 0) for data in breakdown.values())
            if total_distance_all > 0:
                summary.total_ascent = summary.total_ascent * (totals["distance"] / total_distance_all)
            else:
                summary.total_ascent = 0

        summary.activity_types_breakdown = json.dumps(filtered_breakdown)
        filtered_summaries.append(summary)
    
    return filtered_summaries

@router.get("/daily-summaries")
async def get_daily_summaries(
    start_date: Optional[date] = Query(None, description="Start date (YYYY-MM-DD)"),
    end_date: Optional[date] = Query(None, description="End date (YYYY-MM-DD)"),
    limit: int = Query(30, ge=1, le=365, description="Number of days to return"),
    activity_types: Optional[List[str]] = Query(None, description="Activity types to filter by"),
    db: Session = Depends(get_db)
):
    """Hent daglige sammendrag"""
    try:
        query = db.query(DailySummary)
        
        if start_date:
            query = query.filter(DailySummary.date >= start_date)
        if end_date:
            query = query.filter(DailySummary.date <= end_date)
        
        summaries = query.order_by(DailySummary.date.desc()).limit(limit).all()
        
        # Filtrer basert på aktivitetstyper hvis spesifisert
        if activity_types:
            summaries = filter_summaries_by_activity_types(summaries, activity_types)
        
        return summaries
    except Exception as e:
        logger.error(f"Feil ved henting av daglige sammendrag: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/weekly-summaries")
async def get_weekly_summaries(
    start_date: Optional[date] = Query(None, description="Start date (YYYY-MM-DD)"),
    end_date: Optional[date] = Query(None, description="End date (YYYY-MM-DD)"),
    limit: int = Query(12, ge=1, le=104, description="Number of weeks to return"),
    activity_types: Optional[List[str]] = Query(None, description="Activity types to filter by"),
    db: Session = Depends(get_db)
):
    """Hent ukentlige sammendrag"""
    try:
        query = db.query(WeeklySummary)
        
        if start_date:
            query = query.filter(WeeklySummary.week_start_date >= start_date)
        if end_date:
            query = query.filter(WeeklySummary.week_end_date <= end_date)
        
        summaries = query.order_by(WeeklySummary.week_start_date.desc()).limit(limit).all()
        
        # Filtrer basert på aktivitetstyper hvis spesifisert
        if activity_types:
            summaries = filter_summaries_by_activity_types(summaries, activity_types)
        
        return summaries
    except Exception as e:
        logger.error(f"Feil ved henting av ukentlige sammendrag: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/monthly-summaries")
async def get_monthly_summaries(
    start_date: Optional[date] = Query(None, description="Start date (YYYY-MM-DD)"),
    end_date: Optional[date] = Query(None, description="End date (YYYY-MM-DD)"),
    limit: int = Query(12, ge=1, le=60, description="Number of months to return"),
    activity_types: Optional[List[str]] = Query(None, description="Activity types to filter by"),
    db: Session = Depends(get_db)
):
    """Hent månedlige sammendrag"""
    try:
        query = db.query(MonthlySummary)
        
        if start_date:
            query = query.filter(MonthlySummary.month_start_date >= start_date)
        if end_date:
            query = query.filter(MonthlySummary.month_end_date <= end_date)
        
        summaries = query.order_by(MonthlySummary.month_start_date.desc()).limit(limit).all()
        
        # Filtrer basert på aktivitetstyper hvis spesifisert
        if activity_types:
            summaries = filter_summaries_by_activity_types(summaries, activity_types)
        
        return summaries
    except Exception as e:
        logger.error(f"Feil ved henting av månedlige sammendrag: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/sleep/range")
async def get_sleep_range_from_db(
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    garmin_client: GarminClient = Depends(get_garmin_client)
):
    """Server-first søvn: les fra DB, fyll inn manglende dager fra Garmin og persister før retur."""
    try:
        from ..database.models.sleep import Sleep
        from ..database.models.sync_state import SyncState

        # Standardperiode: siste 30 dager
        today = date.today()
        if end_date is None:
            end_date = today
        if start_date is None:
            start_date = end_date - timedelta(days=30)

        # Hent eksisterende rader i området
        q = db.query(Sleep).filter(Sleep.sleep_date >= start_date, Sleep.sleep_date <= end_date)
        rows = q.order_by(Sleep.sleep_date.asc()).all()
        existing_by_date = {r.sleep_date: r for r in rows}

        # Finn manglende datoer
        missing_dates = []
        cur = start_date
        while cur <= end_date:
            if cur not in existing_by_date:
                missing_dates.append(cur)
            cur += timedelta(days=1)

        # Hent og persister KUN manglende dager (unngå å hente hele intervallet når mesteparten finnes)
        if missing_dates:
            saved = 0
            for missing_day in missing_dates:
                one = await garmin_client.get_sleep_data(datetime.combine(missing_day, datetime.min.time()))
                if not one:
                    continue
                # Må matche health.py / Garmin: DailySleep kan gi overall_score uten sleep_score eller varigheter
                if not any(one.get(k) for k in [
                    "sleep_time",
                    "total_sleep",
                    "deep_sleep",
                    "light_sleep",
                    "rem_sleep",
                    "sleep_score",
                    "overall_score",
                ]):
                    continue

                d_date = datetime.strptime(one.get("date"), "%Y-%m-%d").date() if one.get("date") else None
                if d_date is None:
                    d_date = missing_day

                row = existing_by_date.get(d_date)
                if row is None:
                    from sqlalchemy.sql import func as sa_func
                    row = Sleep(sleep_date=d_date, created_at=sa_func.now(), updated_at=sa_func.now())
                    db.add(row)
                    existing_by_date[d_date] = row

                apply_sleep_data_to_row(row, one)

                from sqlalchemy.sql import func as sa_func
                row.updated_at = sa_func.now()
                saved += 1

            if saved > 0:
                db.commit()
                # Oppdater SyncState for sleep
                state = db.query(SyncState).filter_by(key="sleep").first()
                if not state:
                    state = SyncState(key="sleep")
                    db.add(state)
                state.last_synced_date = end_date
                state.last_synced_at = datetime.now(timezone.utc)
                db.commit()

        # Returner samlet resultat fra DB
        rows = db.query(Sleep).filter(Sleep.sleep_date >= start_date, Sleep.sleep_date <= end_date).order_by(Sleep.sleep_date.asc()).all()
        result = []
        for r in rows:
            result.append({
                "date": r.sleep_date.isoformat(),
                "sleep_time": (r.total_sleep_time/60.0) if r.total_sleep_time is not None else None,
                "total_sleep": (r.total_sleep_time/60.0) if r.total_sleep_time is not None else None,
                "deep_sleep": (r.deep_sleep_time/60.0) if r.deep_sleep_time is not None else None,
                "light_sleep": (r.light_sleep_time/60.0) if r.light_sleep_time is not None else None,
                "rem_sleep": (r.rem_sleep_time/60.0) if r.rem_sleep_time is not None else None,
                "awake_time": (r.awake_time/60.0) if r.awake_time is not None else None,
                "sleep_score": r.sleep_score,
                "overall_score": r.overall_score,
            })
        return result
    except Exception as e:
        logger.error(f"Feil ved henting/persist av søvn: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/monthly-comparison")
async def get_monthly_comparison(
    end_date: Optional[date] = Query(None, description="End date (YYYY-MM-DD), default=last day of current month"),
    months: int = Query(12, ge=1, le=36, description="Antall måneder å sammenligne (nåværende vs samme måned i fjor)"),
    activity_types: Optional[List[str]] = Query(None, description="Aktivitetstyper å filtrere på"),
    db: Session = Depends(get_db)
):
    """
    Returnerer server-beregnet månedstabell for de siste N månedene, med sammenligning mot samme måned i fjor.
    """
    try:
        # Sett slutt-dato til siste dag i inneværende måned hvis ikke spesifisert
        from calendar import monthrange
        today = date.today()
        if end_date is None:
            last_day = monthrange(today.year, today.month)[1]
            end_date = date(today.year, today.month, last_day)

        # Hjelpere
        def first_day_of_month(y: int, m: int) -> date:
            return date(y, m, 1)

        def add_months(d: date, delta: int) -> date:
            y = d.year + (d.month - 1 + delta) // 12
            m = (d.month - 1 + delta) % 12 + 1
            return first_day_of_month(y, m)

        end_month_start = first_day_of_month(end_date.year, end_date.month)
        start_month_start = add_months(end_month_start, -(months - 1))
        prev_year_start = add_months(start_month_start, -12)

        # Hent alle relevante månedlige sammendrag i ett spørring (24 måneder)
        query = db.query(MonthlySummary).filter(
            MonthlySummary.month_start_date >= prev_year_start,
            MonthlySummary.month_end_date <= end_date
        ).order_by(MonthlySummary.month_start_date.asc())
        summaries: List[MonthlySummary] = query.all()

        # Filtrer på aktivitetstyper om spesifisert
        if activity_types:
            summaries = filter_summaries_by_activity_types(summaries, activity_types)

        # Map: YYYY-MM -> summary
        def ym_key(d: date) -> str:
            return f"{d.year}-{str(d.month).zfill(2)}"

        by_month = {ym_key(s.month_start_date): s for s in summaries}

        # Bygg resultat for siste N måneder
        results = []
        for i in range(months):
            cur_month_start = add_months(start_month_start, i)
            cur_key = ym_key(cur_month_start)
            prev_key = f"{cur_month_start.year - 1}-{str(cur_month_start.month).zfill(2)}"

            cur = by_month.get(cur_key)
            prev = by_month.get(prev_key)

            def extract_payload(s: MonthlySummary):
                if not s:
                    return None
                return {
                    "total_activities": s.total_activities,
                    "total_distance": s.total_distance,
                    "total_duration": s.total_duration,
                    "avg_heart_rate": s.avg_heart_rate,
                    "avg_pace": s.avg_pace,
                }

            cur_payload = extract_payload(cur)
            prev_payload = extract_payload(prev)

            def pct(a: float, b: float) -> float:
                if b in (None, 0):
                    return 100.0 if (a or 0) > 0 else 0.0
                return ((a or 0) - (b or 0)) / b * 100.0

            deltas = None
            if cur_payload and prev_payload:
                deltas = {
                    "distance_pct": pct(cur_payload["total_distance"] or 0, prev_payload["total_distance"] or 0),
                    "duration_pct": pct(cur_payload["total_duration"] or 0, prev_payload["total_duration"] or 0),
                    "activities_pct": pct(cur_payload["total_activities"] or 0, prev_payload["total_activities"] or 0),
                }

            results.append({
                "year": cur_month_start.year,
                "month": cur_month_start.month,
                "current": cur_payload,
                "previous": prev_payload,
                "deltas": deltas,
            })

        return results
    except Exception as e:
        logger.error(f"Feil ved henting av monthly comparison: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/refresh-summaries")
async def refresh_summaries():
    """Oppdater alle sammendragstabeller basert på aktiviteter i databasen"""
    try:
        from ..services.summary_service import SummaryService
        
        summary_service = SummaryService()
        
        # Beregn alle sammendrag
        daily_count = summary_service.calculate_daily_summaries()
        weekly_count = summary_service.calculate_weekly_summaries()
        monthly_count = summary_service.calculate_monthly_summaries()
        
        logger.info(f"Sammendrag oppdatert: {daily_count} daglige, {weekly_count} ukentlige, {monthly_count} månedlige")
        
        return {
            "message": "Sammendrag er oppdatert med aktiviteter fra databasen",
            "daily_summaries": daily_count,
            "weekly_summaries": weekly_count, 
            "monthly_summaries": monthly_count
        }
    except Exception as e:
        logger.error(f"Feil ved oppdatering av sammendrag: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/sync-state")
async def get_sync_state(db: Session = Depends(get_db)):
    """Admin: Hent SyncState for alle nøkler."""
    try:
        states = db.query(SyncState).filter(~SyncState.key.startswith("activity_source:")).all()
        return [
            {
                "key": s.key,
                "last_synced_date": s.last_synced_date,
                "last_synced_at": s.last_synced_at,
                "meta": s.meta,
            }
            for s in states
        ]
    except Exception as e:
        logger.error(f"Feil ved henting av sync-state: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/sync-state/reset/{key}")
async def reset_sync_state(key: str, db: Session = Depends(get_db)):
    """Admin: Nullstill SyncState for en gitt nøkkel."""
    try:
        state = db.query(SyncState).filter_by(key=key).first()
        if not state:
            state = SyncState(key=key)
            db.add(state)
        state.last_synced_date = None
        state.last_synced_at = None
        state.meta = None
        db.commit()
        return {"message": f"SyncState '{key}' er nullstilt."}
    except Exception as e:
        logger.error(f"Feil ved nullstilling av sync-state: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/personal/baselines")
def get_personal_baselines(
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
) -> dict:
    return personal_baselines(db, day or date.today())


@router.get("/personal/segment-hr-trend")
def get_segment_hr_trend(
    window_days: int = Query(DEFAULT_WINDOW_DAYS),
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return segment_hr_trend(db, day or date.today(), window_days)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/segment-speed-at-hr")
def get_segment_speed_at_hr(
    months: int = Query(DEFAULT_HISTORY_MONTHS),
    day: Optional[date] = Query(None),
    adjustment_mode: Optional[str] = Query("observed"),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return segment_speed_at_hr_with_mode(db, day or date.today(), months, adjustment_mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/load-speed-response")
def get_load_speed_response(
    target_hr_bpm: float = Query(DEFAULT_TARGET_HR_BPM),
    months: int = Query(LOAD_SPEED_DEFAULT_MONTHS),
    as_of_date: Optional[date] = Query(None),
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
) -> dict:
    if as_of_date is not None and day is not None and as_of_date != day:
        raise HTTPException(status_code=400, detail="as_of_date og day må være samme dato")
    try:
        return load_speed_response(db, as_of_date or day or date.today(), months, target_hr_bpm)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/threshold-speed-response")
def get_threshold_speed_response(
    target_hr_bpm: float = Query(DEFAULT_TARGET_HR_BPM),
    months: int = Query(LOAD_SPEED_DEFAULT_MONTHS),
    as_of_date: Optional[date] = Query(None),
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    storage: DataStorage = Depends(get_data_storage),
    use_fit_interval_fallback: bool = Query(False),
    use_manual_session_reviews: bool = Query(False),
) -> dict:
    if as_of_date is not None and day is not None and as_of_date != day:
        raise HTTPException(status_code=400, detail="as_of_date og day må være samme dato")
    try:
        return threshold_speed_response(
            db,
            as_of_date or day or date.today(),
            months,
            target_hr_bpm,
            storage,
            use_fit_interval_fallback,
            use_manual_session_reviews,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/vo2-speed-response")
def get_vo2_speed_response(
    target_hr_bpm: float = Query(DEFAULT_TARGET_HR_BPM),
    months: int = Query(LOAD_SPEED_DEFAULT_MONTHS),
    as_of_date: Optional[date] = Query(None),
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    storage: DataStorage = Depends(get_data_storage),
    use_fit_interval_fallback: bool = Query(False),
    use_manual_session_reviews: bool = Query(False),
) -> dict:
    if as_of_date is not None and day is not None and as_of_date != day:
        raise HTTPException(status_code=400, detail="as_of_date og day må være samme dato")
    try:
        return vo2_speed_response(
            db,
            as_of_date or day or date.today(),
            months,
            target_hr_bpm,
            storage,
            use_fit_interval_fallback,
            use_manual_session_reviews,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/training-response-evidence")
def get_training_response_evidence(
    target_hr_bpm: float = Query(DEFAULT_TARGET_HR_BPM),
    months: int = Query(LOAD_SPEED_DEFAULT_MONTHS),
    as_of_date: Optional[date] = Query(None),
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    storage: DataStorage = Depends(get_data_storage),
    use_fit_interval_fallback: bool = Query(False),
    use_manual_session_reviews: bool = Query(False),
) -> dict:
    if as_of_date is not None and day is not None and as_of_date != day:
        raise HTTPException(status_code=400, detail="as_of_date og day må være samme dato")
    try:
        return training_response_evidence(
            db,
            as_of_date or day or date.today(),
            months,
            target_hr_bpm,
            storage,
            use_fit_interval_fallback,
            use_manual_session_reviews,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/easy-volume-speed-response")
def get_easy_volume_speed_response(
    target_hr_bpm: float = Query(DEFAULT_TARGET_HR_BPM),
    months: int = Query(LOAD_SPEED_DEFAULT_MONTHS),
    as_of_date: Optional[date] = Query(None),
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    storage: DataStorage = Depends(get_data_storage),
    use_fit_interval_fallback: bool = Query(False),
    use_manual_session_reviews: bool = Query(False),
) -> dict:
    if as_of_date is not None and day is not None and as_of_date != day:
        raise HTTPException(status_code=400, detail="as_of_date og day må være samme dato")
    try:
        return easy_volume_speed_response(
            db,
            as_of_date or day or date.today(),
            months,
            target_hr_bpm,
            storage,
            use_fit_interval_fallback,
            use_manual_session_reviews,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/threshold-time-response")
def get_threshold_time_response(
    target_hr_bpm: float = Query(DEFAULT_TARGET_HR_BPM),
    months: int = Query(LOAD_SPEED_DEFAULT_MONTHS),
    as_of_date: Optional[date] = Query(None),
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    storage: DataStorage = Depends(get_data_storage),
) -> dict:
    if as_of_date is not None and day is not None and as_of_date != day:
        raise HTTPException(status_code=400, detail="as_of_date og day må være samme dato")
    try:
        return threshold_time_response(
            db,
            storage,
            as_of_date or day or date.today(),
            months,
            target_hr_bpm,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/sleep-speed-response")
def get_sleep_speed_response(
    target_hr_bpm: float = Query(DEFAULT_TARGET_HR_BPM),
    months: int = Query(SLEEP_SPEED_DEFAULT_MONTHS),
    as_of_date: Optional[date] = Query(None),
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
) -> dict:
    if as_of_date is not None and day is not None and as_of_date != day:
        raise HTTPException(status_code=400, detail="as_of_date og day må være samme dato")
    try:
        return sleep_speed_response(db, as_of_date or day or date.today(), months, target_hr_bpm)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/hrv-speed-response")
def get_hrv_speed_response(
    target_hr_bpm: float = Query(DEFAULT_TARGET_HR_BPM),
    months: int = Query(HRV_SPEED_DEFAULT_MONTHS),
    as_of_date: Optional[date] = Query(None),
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
) -> dict:
    if as_of_date is not None and day is not None and as_of_date != day:
        raise HTTPException(status_code=400, detail="as_of_date og day må være samme dato")
    try:
        return hrv_speed_response(db, as_of_date or day or date.today(), months, target_hr_bpm)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/resting-hr-speed-response")
def get_resting_hr_speed_response(
    target_hr_bpm: float = Query(DEFAULT_TARGET_HR_BPM),
    months: int = Query(RESTING_HR_SPEED_DEFAULT_MONTHS),
    as_of_date: Optional[date] = Query(None),
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
) -> dict:
    if as_of_date is not None and day is not None and as_of_date != day:
        raise HTTPException(status_code=400, detail="as_of_date og day må være samme dato")
    try:
        return resting_hr_speed_response(db, as_of_date or day or date.today(), months, target_hr_bpm)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/quality-session-spacing")
def get_quality_session_spacing(
    target_hr_bpm: float = Query(DEFAULT_TARGET_HR_BPM),
    months: int = Query(QUALITY_SPACING_DEFAULT_MONTHS),
    as_of_date: Optional[date] = Query(None),
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    storage: DataStorage = Depends(get_data_storage),
    use_fit_interval_fallback: bool = Query(False),
    use_manual_session_reviews: bool = Query(False),
) -> dict:
    if as_of_date is not None and day is not None and as_of_date != day:
        raise HTTPException(status_code=400, detail="as_of_date og day må være samme dato")
    try:
        return quality_session_spacing_response(
            db,
            as_of_date or day or date.today(),
            months,
            target_hr_bpm,
            storage,
            use_fit_interval_fallback,
            use_manual_session_reviews,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/recovery-analysis-coverage")
def get_recovery_analysis_coverage(
    target_hr_bpm: float = Query(DEFAULT_TARGET_HR_BPM),
    as_of_date: Optional[date] = Query(None),
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    storage: DataStorage = Depends(get_data_storage),
    use_fit_interval_fallback: bool = Query(False),
    use_manual_session_reviews: bool = Query(False),
) -> dict:
    if as_of_date is not None and day is not None and as_of_date != day:
        raise HTTPException(status_code=400, detail="as_of_date og day må være samme dato")
    try:
        return recovery_analysis_coverage(
            db,
            as_of_date or day or date.today(),
            target_hr_bpm,
            storage,
            use_fit_interval_fallback,
            use_manual_session_reviews,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/session-classification-quality")
def get_session_classification_quality(
    months: int = Query(LOAD_SPEED_DEFAULT_MONTHS),
    as_of_date: Optional[date] = Query(None),
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
) -> dict:
    if as_of_date is not None and day is not None and as_of_date != day:
        raise HTTPException(status_code=400, detail="as_of_date og day må være samme dato")
    try:
        return session_classification_quality(db, as_of_date or day or date.today(), months)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/segment-hr-history")
def get_segment_hr_history(
    months: int = Query(DEFAULT_HISTORY_MONTHS),
    day: Optional[date] = Query(None),
    temperature_adjustment: Optional[bool] = Query(None),
    adjustment_mode: Optional[str] = Query(None),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return segment_hr_history(
            db,
            day or date.today(),
            months,
            temperature_adjustment,
            adjustment_mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/temperature-hr-model")
def get_temperature_hr_model(
    months: int = Query(DEFAULT_MODEL_MONTHS),
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return temperature_hr_model(db, day or date.today(), months)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/grade-hr-model")
def get_grade_hr_model(
    months: int = Query(DEFAULT_MODEL_MONTHS),
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return grade_hr_model(db, day or date.today(), months)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/personal/goals")
def get_personal_goals(
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    storage: DataStorage = Depends(get_data_storage),
) -> dict:
    return performance_history(db, day or date.today(), storage)


@router.get("/personal/advice")
def get_personal_advice(
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    storage: DataStorage = Depends(get_data_storage),
) -> dict:
    return advice_history(db, day or date.today(), storage)


@router.get("/summary-stats")
async def get_summary_stats(db: Session = Depends(get_db)):
    """Hent oversikt over sammendragstabeller"""
    try:
        daily_count = db.query(DailySummary).count()
        weekly_count = db.query(WeeklySummary).count()
        monthly_count = db.query(MonthlySummary).count()
        
        # Finn datoområder
        daily_range = db.query(
            func.min(DailySummary.date).label('min_date'),
            func.max(DailySummary.date).label('max_date')
        ).first()
        
        weekly_range = db.query(
            func.min(WeeklySummary.week_start_date).label('min_date'),
            func.max(WeeklySummary.week_end_date).label('max_date')
        ).first()
        
        monthly_range = db.query(
            func.min(MonthlySummary.month_start_date).label('min_date'),
            func.max(MonthlySummary.month_end_date).label('max_date')
        ).first()
        
        return {
            "daily": {
                "count": daily_count,
                "date_range": {
                    "start": daily_range.min_date if daily_range else None,
                    "end": daily_range.max_date if daily_range else None
                }
            },
            "weekly": {
                "count": weekly_count,
                "date_range": {
                    "start": weekly_range.min_date if weekly_range else None,
                    "end": weekly_range.max_date if weekly_range else None
                }
            },
            "monthly": {
                "count": monthly_count,
                "date_range": {
                    "start": monthly_range.min_date if monthly_range else None,
                    "end": monthly_range.max_date if monthly_range else None
                }
            }
        }
    except Exception as e:
        logger.error(f"Feil ved henting av sammendragstatistikk: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/hrv")
async def get_hrv_data(
    start_date: Optional[str] = Query(None, description="Start date (YYYY-MM-DD)"),
    end_date: Optional[str] = Query(None, description="End date (YYYY-MM-DD)"),
    storage: DataStorage = Depends(get_data_storage),
    db: Session = Depends(get_db)
):
    """Hent HRV-data over tid med valgfri datofiltrering. HRV-data er kun tilgjengelig fra 2023 og fremover."""
    try:
        # HRV-data er kun tilgjengelig fra 2023 og fremover
        if start_date:
            start_dt = datetime.strptime(start_date, "%Y-%m-%d")
            if start_dt.year < 2023:
                start_date = "2023-01-01"
                logger.info(f"HRV-startdato justert fra {start_date} til 2023-01-01 (HRV-data kun tilgjengelig fra 2023)")
        
        # Bruk HRVService for å hente data fra databasen
        from ..services.hrv_service import HRVService
        hrv_service = HRVService(storage)
        hrv_data = hrv_service.get_hrv_over_time(db, start_date, end_date)
        return hrv_data
    except Exception as e:
        logger.error(f"Feil ved henting av HRV-data: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/hrv/statistics")
async def get_hrv_statistics(
    storage: DataStorage = Depends(get_data_storage),
    db: Session = Depends(get_db)
):
    """Hent statistikk over HRV-data i databasen."""
    try:
        from ..services.hrv_service import HRVService
        hrv_service = HRVService(storage)
        statistics = hrv_service.get_hrv_statistics(db)
        return statistics
    except Exception as e:
        logger.error(f"Feil ved henting av HRV-statistikk: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/hrv/by-activity/{activity_id}", response_model=dict)
def get_hrv_for_activity(
    activity_id: int,
    analysis_service: AnalysisService = Depends(get_analysis_service),
    db: Session = Depends(get_db)
):
    """
    Henter HRV-data for den dagen en spesifikk aktivitet ble utført.
    """
    try:
        hrv_data = analysis_service.get_hrv_for_activity_date(activity_id, db)
        if hrv_data is None:
            raise HTTPException(status_code=404, detail="Ingen HRV-data funnet for denne aktiviteten")
        return hrv_data
    except HTTPException as e:
        # Re-raise kjente HTTP-feil
        raise e
    except Exception as e:
        logger.error(f"Error fetching HRV data for activity {activity_id}: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

@router.get("/hrv/by-activities")
async def get_hrv_for_multiple_activities(
    activity_ids: str = Query(..., description="Comma-separated list of activity IDs"),
    storage: DataStorage = Depends(get_data_storage),
    db: Session = Depends(get_db)
):
    """Henter HRV-data for flere aktiviteter på en gang fra databasen med bulk-query (optimalisert)."""
    try:
        # Parse activity IDs
        activity_id_list = [int(id.strip()) for id in activity_ids.split(',') if id.strip()]
        
        if not activity_id_list:
            return {"hrv_data": {}}
        
        logger.info(f"📊 HRV Bulk: Henter HRV-data for {len(activity_id_list)} aktiviteter...")
        
        # Bulk-query: Hent alle aktiviteter på en gang
        from ..database.models import Activity, HRV
        from sqlalchemy import func, cast, Date
        
        # Konverter til string for database-query
        activity_id_str_list = [str(id) for id in activity_id_list]
        
        # Hent aktiviteter med deres datoer (bulk query)
        activities = db.query(
            Activity.activity_id,
            Activity.start_time
        ).filter(
            Activity.activity_id.in_(activity_id_str_list)
        ).all()
        
        # Bygg mapping fra activity_id til dato (konverter datetime til date)
        activity_date_map = {}
        for act in activities:
            activity_date = act.start_time.date() if act.start_time else None
            if activity_date:
                activity_date_map[str(act.activity_id)] = activity_date
        
        logger.info(f"📅 Aktivitetsdatoer: {list(activity_date_map.values())[:5]}...")
        
        # Hent alle unike datoer
        unique_dates = list(set(activity_date_map.values()))
        logger.info(f"🔍 Søker etter HRV for {len(unique_dates)} unike datoer")
        
        # Bulk-query: Hent HRV-data for alle relevante datoer på en gang
        hrv_records = db.query(HRV).filter(
            HRV.measurement_date.in_(unique_dates)
        ).all()
        
        logger.info(f"💾 Fant {len(hrv_records)} HRV-records i database")
        
        # Bygg mapping fra dato til HRV-data
        hrv_by_date = {}
        for hrv in hrv_records:
            hrv_by_date[hrv.measurement_date] = {
                "date": hrv.measurement_date.strftime('%Y-%m-%d'),
                "last_night_avg": hrv.rmssd,
                "measurement_time": hrv.measurement_time.isoformat() if hrv.measurement_time else None,
                "measurement_type": hrv.measurement_type
            }
        
        logger.info(f"📊 HRV-dato-map har {len(hrv_by_date)} entries")
        
        # Bygg resultat: Map aktivitets-ID til HRV-data via dato
        hrv_results = {}
        for activity_id in activity_id_list:
            activity_id_str = str(activity_id)
            activity_date = activity_date_map.get(activity_id_str)
            
            if activity_date and activity_date in hrv_by_date:
                # HRV-data finnes for denne datoen
                hrv_results[activity_id_str] = hrv_by_date[activity_date]
            else:
                # Ingen HRV-data for denne aktiviteten
                hrv_results[activity_id_str] = None
        
        activities_with_hrv = len([v for v in hrv_results.values() if v is not None])
        logger.info(f"✅ HRV Bulk: Returnerer {activities_with_hrv}/{len(activity_id_list)} aktiviteter med HRV-data")
        
        return {
            "hrv_data": hrv_results,
            "total_activities": len(activity_id_list),
            "activities_with_hrv": activities_with_hrv
        }
        
    except Exception as e:
        logger.error(f"❌ HRV Bulk: Feil ved henting av HRV-data: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/body-battery/by-activity/{activity_id}", response_model=dict)
def get_body_battery_for_activity(
    activity_id: int,
    analysis_service: AnalysisService = Depends(get_analysis_service),
    db: Session = Depends(get_db)
):
    """
    Henter Body Battery-nivå ved start av en spesifikk aktivitet.
    Basert på søvn, HRV, stress og restitusjonsdata.
    """
    try:
        body_battery_data = analysis_service.calculate_body_battery_start(activity_id, db)
        if body_battery_data is None:
            raise HTTPException(status_code=404, detail="Could not calculate Body Battery for this activity")
        return body_battery_data
    except HTTPException as e:
        # Re-raise kjente HTTP-feil
        raise e
    except Exception as e:
        logger.error(f"Error calculating Body Battery for activity {activity_id}: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

@router.get("/body-battery")
async def get_body_battery_data(
    start_date: Optional[str] = Query(None, description="Start date (YYYY-MM-DD)"),
    end_date: Optional[str] = Query(None, description="End date (YYYY-MM-DD)"),
    storage: DataStorage = Depends(get_data_storage),
    db: Session = Depends(get_db)
):
    """Henter Body Battery-data for en tidsperiode fra databasen"""
    try:
        from ..services.body_battery_service import BodyBatteryService
        from ..services.garmin_client import GarminClient
        from ..config import settings
        
        # Initialiser Body Battery service
        garmin_client = GarminClient(
            email=settings.GARMIN_EMAIL,
            password=settings.GARMIN_PASSWORD,
            token_dir=settings.TOKEN_DIR
        )
        body_battery_service = BodyBatteryService(garmin_client)
        
        # Bruk standard tidsperiode hvis ikke spesifisert
        if not start_date:
            start_date = (datetime.now() - timedelta(days=30)).strftime('%Y-%m-%d')
        if not end_date:
            end_date = datetime.now().strftime('%Y-%m-%d')
        
        # Hent data fra databasen
        result = body_battery_service.get_body_battery_over_time(db, start_date, end_date)
        
        return result
        
    except Exception as e:
        logger.error(f"Feil ved henting av Body Battery-data: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/body-battery/statistics")
async def get_body_battery_statistics(
    storage: DataStorage = Depends(get_data_storage),
    db: Session = Depends(get_db)
):
    """Henter statistikk for Body Battery-data"""
    try:
        from ..services.body_battery_service import BodyBatteryService
        from ..services.garmin_client import GarminClient
        from ..config import settings
        
        # Initialiser Body Battery service
        garmin_client = GarminClient(
            email=settings.GARMIN_EMAIL,
            password=settings.GARMIN_PASSWORD,
            token_dir=settings.TOKEN_DIR
        )
        body_battery_service = BodyBatteryService(garmin_client)
        
        # Hent statistikk fra databasen
        result = body_battery_service.get_body_battery_statistics(db)
        
        return result
        
    except Exception as e:
        logger.error(f"Feil ved henting av Body Battery-statistikk: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/vo2max/history")
async def get_vo2max_history(
    start_date: Optional[date] = Query(None, description="Startdato (YYYY-MM-DD)"),
    end_date: Optional[date] = Query(None, description="Sluttdato (YYYY-MM-DD)"),
    db: Session = Depends(get_db)
):
    """Henter VO2Max historikk fra aktiviteter."""
    try:
        from sqlalchemy.orm import joinedload
        from datetime import datetime as dt
        from ..database.models import ActivityType
        
        # Bygg query med eager loading
        query = db.query(Activity).options(
            joinedload(Activity.activity_type)
        ).filter(
            Activity.vo2_max.isnot(None),
            Activity.vo2_max > 0
        )
        
        # Filtrer på aktivitetstype - alle løpetyper (Garmin gir VO2max for disse)
        query = query.join(ActivityType).filter(
            ActivityType.type_key.in_(['running', 'trail_running', 'treadmill_running', 'street_running'])
        )
        
        if start_date:
            start_datetime = dt.combine(start_date, dt.min.time())
            query = query.filter(Activity.start_time >= start_datetime)
        
        if end_date:
            end_datetime = dt.combine(end_date, dt.max.time())
            query = query.filter(Activity.start_time <= end_datetime)
        
        activities = query.order_by(Activity.start_time).all()
        vo2_precise_lookup = build_vo2_max_precise_lookup(db, activities)
        
        result = []
        for act in activities:
            if not act.activity_type:
                continue
            vo2max_value = resolve_effective_vo2_max(act, vo2_precise_lookup)
            if vo2max_value is None:
                continue
            result.append({
                "date": act.start_time.date().isoformat(),
                "datetime": act.start_time.isoformat(),
                "vo2max": vo2max_value,
                "activity_id": act.activity_id,
                "activity_name": act.activity_name,
                "distance": act.distance,
                "duration": act.duration,
                "average_pace": act.average_pace,
                "average_heart_rate": act.average_heart_rate
            })
        
        logger.info(f"Returnerer {len(result)} VO2Max-målinger for perioden")
        return {
            "vo2max_history": result,
            "total_records": len(result)
        }
        
    except Exception as e:
        logger.error(f"Feil ved henting av VO2Max historikk: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/training-overview")
async def get_training_overview(
    days: int = Query(30, description="Antall dager å analysere"),
    db: Session = Depends(get_db)
):
    """Henter treningsoversikt basert på tilgjengelige data."""
    try:
        logger.info(f"Henter treningsoversikt for siste {days} dager...")
        from datetime import datetime as dt, timedelta
        from ..database.models import HRV, BodyBattery, Stress
        from sqlalchemy import func
        
        end_date = dt.now().date()
        start_date = end_date - timedelta(days=days)
        
        # Hent VO2Max trend
        vo2max_activities = db.query(Activity).filter(
            Activity.vo2_max.isnot(None),
            Activity.vo2_max > 0,
            Activity.start_time >= dt.combine(start_date, dt.min.time())
        ).order_by(Activity.start_time.desc()).limit(10).all()
        
        vo2_precise_lookup = build_vo2_max_precise_lookup(db, vo2max_activities)
        vo2max_data = []
        for act in vo2max_activities:
            vo2max_value = resolve_effective_vo2_max(act, vo2_precise_lookup)
            if vo2max_value is None:
                continue
            vo2max_data.append({
                "date": act.start_time.date().isoformat(),
                "vo2max": vo2max_value,
                "activity_name": act.activity_name
            })
        
        # Beregn gjennomsnittsverdig VO2Max
        avg_vo2max = sum([d["vo2max"] for d in vo2max_data]) / len(vo2max_data) if vo2max_data else None
        
        # Hent treningsfrekvens
        activity_count = db.query(func.count(Activity.activity_id)).filter(
            Activity.start_time >= dt.combine(start_date, dt.min.time())
        ).scalar()
        
        # Hent gjennomsnittlig Body Battery
        avg_body_battery = db.query(func.avg(BodyBattery.max_body_battery)).filter(
            BodyBattery.date >= start_date
        ).scalar()
        
        # Hent gjennomsnittlig HRV
        avg_hrv = db.query(func.avg(HRV.rmssd)).filter(
            HRV.measurement_date >= start_date
        ).scalar()
        
        # Hent gjennomsnittlig stress
        avg_stress = db.query(func.avg(Stress.stress_level)).filter(
            Stress.stress_date >= start_date
        ).scalar()
        
        # Hent total treningstid (i minutter)
        total_training_time = db.query(func.sum(Activity.duration)).filter(
            Activity.start_time >= dt.combine(start_date, dt.min.time())
        ).scalar()
        total_training_minutes = int(total_training_time / 60) if total_training_time else 0
        
        # Hent total distanse (i km)
        total_distance = db.query(func.sum(Activity.distance)).filter(
            Activity.start_time >= dt.combine(start_date, dt.min.time())
        ).scalar()
        total_distance_km = round(total_distance / 1000, 1) if total_distance else 0
        
        result = {
            "period_days": days,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "vo2max": {
                "average": round(avg_vo2max, 1) if avg_vo2max else None,
                "recent_values": vo2max_data,
                "trend": "improving" if len(vo2max_data) >= 2 and vo2max_data[0]["vo2max"] > vo2max_data[-1]["vo2max"] else "stable"
            },
            "training_frequency": {
                "total_activities": activity_count,
                "activities_per_week": round(activity_count / (days / 7), 1) if days > 0 else 0
            },
            "training_volume": {
                "total_time_minutes": total_training_minutes,
                "total_distance_km": total_distance_km,
                "avg_time_per_week_minutes": round(total_training_minutes / (days / 7), 0) if days > 0 else 0
            },
            "recovery_metrics": {
                "avg_body_battery": round(float(avg_body_battery), 1) if avg_body_battery is not None else None,
                "avg_hrv": round(float(avg_hrv), 1) if avg_hrv is not None else None,
                "avg_stress": round(float(avg_stress), 1) if avg_stress is not None else None
            }
        }
        
        logger.info(f"Treningsoversikt generert for {days} dager")
        return result
        
    except Exception as e:
        logger.error(f"Feil ved henting av treningsoversikt: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# Readiness chat - plassert her for å unngå 404 med training_readiness-router
class ReadinessChatRequest(BaseModel):
    message: str
    date: str  # YYYY-MM-DD


def _readiness_recommendation(status: str) -> str:
    recommendations = {
        "optimal": "Du er klar for intensiv trening. Gå for det!",
        "good": "Du kan gjøre moderat til intensiv trening. Lytt til kroppen.",
        "moderate": "Gjør lett til moderat trening. Fokuser på teknikk og form.",
        "poor": "Gjør lett trening eller hvile. Prioriter recovery.",
        "very_poor": "Ta en hviledag. Fokuser på søvn og recovery.",
        "unknown": "Ikke nok data til å gi anbefaling."
    }
    return recommendations.get(status, "Ingen anbefaling tilgjengelig.")


@router.post("/readiness-chat")
async def readiness_chat(body: ReadinessChatRequest):
    """Chat-endepunkt for spørsmål om training readiness."""
    from ..services.training_readiness_service import TrainingReadinessService
    try:
        target = date.fromisoformat(body.date) if body.date else date.today()
        service = TrainingReadinessService()
        readiness = service.calculate_training_readiness(target)
    except ValueError:
        raise HTTPException(status_code=400, detail="Ugyldig datoformat (bruk YYYY-MM-DD)")
    except Exception as e:
        logger.error(f"Feil ved henting av readiness for chat: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

    msg = body.message.lower().strip()
    score = readiness.get("total_score", 0)
    status = readiness.get("readiness_status", "unknown")
    components = readiness.get("components", {})
    rec = _readiness_recommendation(status)

    if any(k in msg for k in ["søvn", "sleep", "sovn"]):
        s = components.get("sleep_score")
        if s is not None:
            return {"response": f"Søvnscore for {body.date} er {round(s)}/100. " + (
                "God søvnkvalitet." if s >= 70 else "Moderat søvn." if s >= 50 else "Søvn kan forbedres – prioriter recovery."
            )}
        return {"response": "Ingen søvndata tilgjengelig for denne datoen."}

    if any(k in msg for k in ["hrv", "hjerte", "heart"]):
        s = components.get("hrv_score")
        if s is not None:
            return {"response": f"HRV-score er {round(s)}/100. " + (
                "HRV er innenfor normalt område." if s >= 70 else "HRV kan indikere økt stress eller tretthet." if s >= 50 else "Lav HRV – vurder hvile og recovery."
            )}
        return {"response": "Ingen HRV-data tilgjengelig for denne datoen."}

    if any(k in msg for k in ["form", "tsb", "fatigue", "utmattelse"]):
        s = components.get("form_score")
        if s is not None:
            return {"response": f"Form/TSB-score er {round(s)}/100. " + rec}
        return {"response": f"Form-data ikke tilgjengelig. Anbefaling: {rec}"}

    if any(k in msg for k in ["klar", "ready", "anbefal", "anbefaling", "trening", "tren", "hva", "hvordan", "er jeg", "begrunn"]):
        return {"response": (
            f"Readiness for {body.date}: {round(score)}/100 ({status}). {rec} "
            f"Komponenter: Søvn {round(components.get('sleep_score', 0))}, "
            f"HRV {round(components.get('hrv_score', 0))}, Form {round(components.get('form_score', 0))}."
        )}

    return {"response": f"Readiness-score: {round(score)}/100. {rec}"}
