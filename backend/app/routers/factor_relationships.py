from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from time import monotonic
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Set, Tuple
import math

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func as sa_func
from sqlalchemy.orm import Session, joinedload, load_only

from ..database.session import get_db
from ..database.models.activity import Activity, ActivityType
from ..database.models.sleep import HRV, RestingHeartRate, Sleep
from ..database.models.body_battery import BodyBattery
from ..database.models.stress import Stress
from ..services.training_stress_service import activity_tss

router = APIRouter(tags=["Factor Relationships"])

METRICS: Dict[str, Dict[str, str]] = {
    "distance": {"source": "activity", "label": "Distanse", "unit": "km"},
    "duration": {"source": "activity", "label": "Varighet", "unit": "min"},
    "average_hr": {"source": "activity", "label": "Snittpuls", "unit": "bpm"},
    "average_power": {"source": "activity", "label": "Snitteffekt", "unit": "W"},
    "training_stress_score": {"source": "activity", "label": "TSS", "unit": "score"},
    "epoc": {"source": "activity", "label": "EPOC", "unit": "load"},
    "total_training_effect": {"source": "activity", "label": "Aerob treningseffekt", "unit": "score"},
    "total_anaerobic_training_effect": {"source": "activity", "label": "Anaerob treningseffekt", "unit": "score"},
    "negative_split_percent": {"source": "activity", "label": "Negative split", "unit": "%"},
    "decoupling_percent": {"source": "activity", "label": "Decoupling", "unit": "%"},
    "training_readiness_score": {"source": "activity", "label": "Training readiness", "unit": "score"},
    "body_battery_start": {"source": "activity", "label": "Body Battery start", "unit": "score"},
    "sleep_score": {"source": "health", "label": "Søvnskår", "unit": "score"},
    "sleep_time": {"source": "health", "label": "Søvnlengde", "unit": "timer"},
    "hrv": {"source": "health", "label": "HRV", "unit": "ms"},
    "body_battery": {"source": "health", "label": "Body Battery", "unit": "score"},
    "stress_avg": {"source": "health", "label": "Stress", "unit": "score"},
    "average_speed": {"source": "activity", "label": "Snitthastighet", "unit": "km/t"},
    "grade_adjusted_speed": {"source": "activity", "label": "Stigningsjustert fart", "unit": "km/t"},
    "max_speed": {"source": "activity", "label": "Makshastighet", "unit": "km/t"},
    "total_ascent": {"source": "activity", "label": "Stigning", "unit": "m"},
    "total_descent": {"source": "activity", "label": "Nedstigning", "unit": "m"},
    "average_cadence": {"source": "activity", "label": "Kadens", "unit": "spm"},
    "stride_length": {"source": "activity", "label": "Steglengde", "unit": "m"},
    "ground_contact_time": {"source": "activity", "label": "Bakkekontakttid", "unit": "ms"},
    "vertical_oscillation": {"source": "activity", "label": "Vertikal oscillasjon", "unit": "cm"},
    "steady_state_ef": {"source": "activity", "label": "Efficiency Factor", "unit": "m/s per bpm"},
    "fatigue_resistance": {"source": "activity", "label": "Fatigue resistance", "unit": "score"},
    "vo2_max": {"source": "activity", "label": "VO2max", "unit": "ml/kg/min"},
    "garmin_training_load": {"source": "activity", "label": "Garmin treningsbelastning", "unit": "load"},
    "intensity_factor": {"source": "activity", "label": "Intensitetsfaktor", "unit": "ratio"},
    "temperature": {"source": "activity", "label": "Temperatur", "unit": "°C"},
    "humidity": {"source": "activity", "label": "Luftfuktighet", "unit": "%"},
    "wind_speed": {"source": "activity", "label": "Vind", "unit": "m/s"},
    "resting_hr": {"source": "health", "label": "Hvilepuls", "unit": "bpm"},
    "respiration": {"source": "health", "label": "Respirasjon", "unit": "pust/min"},
    "spo2": {"source": "health", "label": "SpO2", "unit": "%"},
}

FACTOR_METRIC_AVAILABILITY: Dict[str, Dict[str, Any]] = {
    "distance": {
        "candidates": [{"model": Activity, "column": Activity.distance}],
    },
    "duration": {
        "candidates": [{"model": Activity, "column": Activity.duration}],
    },
    "average_hr": {
        "candidates": [{"model": Activity, "column": Activity.average_heart_rate}],
    },
    "average_power": {
        "candidates": [{"model": Activity, "column": Activity.average_power}],
    },
    "training_stress_score": {
        "candidates": [{"model": Activity, "column": Activity.training_stress_score}],
    },
    "epoc": {
        "candidates": [{"model": Activity, "column": Activity.epoc}],
    },
    "total_training_effect": {
        "candidates": [{"model": Activity, "column": Activity.total_training_effect}],
    },
    "total_anaerobic_training_effect": {
        "candidates": [{"model": Activity, "column": Activity.total_anaerobic_training_effect}],
    },
    "negative_split_percent": {
        "candidates": [{"model": Activity, "column": Activity.negative_split_percent}],
    },
    "decoupling_percent": {
        "candidates": [{"model": Activity, "column": Activity.decoupling_percent}],
    },
    "training_readiness_score": {
        "candidates": [{"model": Activity, "column": Activity.training_readiness_score}],
        "empty_status": "not_ingested",
        "empty_reason": "Training readiness per aktivitet skrives ikke inn i activities ennå.",
    },
    "body_battery_start": {
        "candidates": [{"model": Activity, "column": Activity.body_battery_start}],
        "empty_status": "not_ingested",
        "empty_reason": "Body Battery ved aktivitetsstart skrives ikke inn i activities ennå.",
    },
    "sleep_score": {
        "candidates": [
            {"model": Sleep, "column": Sleep.sleep_score},
            {"model": Sleep, "column": Sleep.overall_score},
            {"model": Sleep, "column": Sleep.recovery_score},
        ],
    },
    "sleep_time": {
        "candidates": [{"model": Sleep, "column": Sleep.total_sleep_time}],
    },
    "hrv": {
        "candidates": [
            {"model": HRV, "column": HRV.rmssd},
            {"model": Sleep, "column": Sleep.heart_rate_variability},
        ],
    },
    "body_battery": {
        "candidates": [
            {"model": BodyBattery, "column": BodyBattery.max_body_battery},
            {"model": BodyBattery, "column": BodyBattery.body_battery_charged},
            {"model": BodyBattery, "column": BodyBattery.body_battery_charged_start},
            {"model": BodyBattery, "column": BodyBattery.min_body_battery},
        ],
    },
    "stress_avg": {
        "candidates": [{"model": Stress, "column": Stress.stress_level}],
    },
    "average_speed": {
        "candidates": [{"model": Activity, "column": Activity.average_speed}],
    },
    "grade_adjusted_speed": {
        "candidates": [{"model": Activity, "column": Activity.avg_grade_adjusted_speed}],
    },
    "max_speed": {
        "candidates": [{"model": Activity, "column": Activity.max_speed}],
    },
    "total_ascent": {
        "candidates": [{"model": Activity, "column": Activity.total_ascent}],
    },
    "total_descent": {
        "candidates": [{"model": Activity, "column": Activity.total_descent}],
    },
    "average_cadence": {
        "candidates": [{"model": Activity, "column": Activity.average_running_cadence}],
    },
    "stride_length": {
        "candidates": [{"model": Activity, "column": Activity.stride_length}],
    },
    "ground_contact_time": {
        "candidates": [{"model": Activity, "column": Activity.ground_contact_time}],
    },
    "vertical_oscillation": {
        "candidates": [{"model": Activity, "column": Activity.vertical_oscillation}],
    },
    "steady_state_ef": {
        "candidates": [
            {"model": Activity, "column": Activity.steady_state_efficiency_factor},
            {"model": Activity, "column": Activity.avg_efficiency_factor},
        ],
    },
    "fatigue_resistance": {
        "candidates": [{"model": Activity, "column": Activity.fatigue_resistance_score}],
    },
    "vo2_max": {
        "candidates": [
            {"model": Activity, "column": Activity.vo2_max_precise},
            {"model": Activity, "column": Activity.vo2_max},
        ],
    },
    "garmin_training_load": {
        "candidates": [{"model": Activity, "column": Activity.garmin_training_load}],
    },
    "intensity_factor": {
        "candidates": [{"model": Activity, "column": Activity.intensity_factor}],
    },
    "temperature": {
        "candidates": [{"model": Activity, "column": Activity.temperature}],
    },
    "humidity": {
        "candidates": [{"model": Activity, "column": Activity.humidity}],
    },
    "wind_speed": {
        "candidates": [{"model": Activity, "column": Activity.wind_speed}],
    },
    "resting_hr": {
        "candidates": [{"model": RestingHeartRate, "column": RestingHeartRate.resting_heart_rate}],
    },
    "respiration": {
        "candidates": [{"model": Sleep, "column": Sleep.average_respiration_rate}],
    },
    "spo2": {
        "candidates": [{"model": Sleep, "column": Sleep.average_spo2}],
    },
}

MIN_PERIOD_DAYS = 14
MAX_PERIOD_DAYS = 2000
METRIC_AVAILABILITY_CACHE_TTL_SECONDS = 60
_metric_availability_cache: Dict[str, Any] = {
    "expires_at": 0.0,
    "value": None,
}

# Ekstra Activity-kolonner per aktivitetsmetrikk (unngår full aktivitetsrad + JSON).
ACTIVITY_METRIC_COLUMNS: Dict[str, Tuple[Any, ...]] = {
    "distance": (Activity.distance,),
    "duration": (Activity.duration,),
    "average_hr": (Activity.average_heart_rate,),
    "average_power": (Activity.average_power,),
    "training_stress_score": (
        Activity.training_stress_score,
        Activity.original_tss,
        Activity.intensity_factor,
        Activity.duration,
        Activity.average_heart_rate,
        Activity.lactate_threshold_heart_rate,
    ),
    "epoc": (Activity.epoc,),
    "total_training_effect": (Activity.total_training_effect,),
    "total_anaerobic_training_effect": (Activity.total_anaerobic_training_effect,),
    "negative_split_percent": (Activity.negative_split_percent,),
    "decoupling_percent": (Activity.decoupling_percent,),
    "training_readiness_score": (Activity.training_readiness_score,),
    "body_battery_start": (Activity.body_battery_start,),
    "average_speed": (Activity.average_speed,),
    "grade_adjusted_speed": (Activity.avg_grade_adjusted_speed,),
    "max_speed": (Activity.max_speed,),
    "total_ascent": (Activity.total_ascent,),
    "total_descent": (Activity.total_descent,),
    "average_cadence": (Activity.average_running_cadence,),
    "stride_length": (Activity.stride_length,),
    "ground_contact_time": (Activity.ground_contact_time,),
    "vertical_oscillation": (Activity.vertical_oscillation,),
    "steady_state_ef": (Activity.steady_state_efficiency_factor, Activity.avg_efficiency_factor),
    "fatigue_resistance": (Activity.fatigue_resistance_score,),
    "vo2_max": (Activity.vo2_max_precise, Activity.vo2_max),
    "garmin_training_load": (Activity.garmin_training_load,),
    "intensity_factor": (Activity.intensity_factor,),
    "temperature": (Activity.temperature,),
    "humidity": (Activity.humidity,),
    "wind_speed": (Activity.wind_speed,),
}


def _unique_orm_columns(columns: List[Any]) -> List[Any]:
    seen: Set[str] = set()
    out: List[Any] = []
    for col in columns:
        key = getattr(col, "key", None)
        if key is None:
            continue
        if key not in seen:
            seen.add(key)
            out.append(col)
    return out


def _activity_load_columns(x_metric: str, y_metric: str) -> List[Any]:
    cols: Set[Any] = {
        Activity.activity_id,
        Activity.activity_name,
        Activity.start_time,
        Activity.activity_type_id,
        Activity.distance,
        Activity.duration,
    }
    for metric in (x_metric, y_metric):
        extra = ACTIVITY_METRIC_COLUMNS.get(metric)
        if extra:
            cols.update(extra)
    return list(cols)


def _speed_to_kmh(value: Any) -> Optional[float]:
    speed_mps = _safe_float(value)
    if speed_mps is None:
        return None
    return speed_mps * 3.6


def _safe_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        v = float(value)
        if math.isnan(v) or math.isinf(v):
            return None
        return v
    except Exception:
        return None


def _first_present_float(obj: Any, attr_names: List[str]) -> Optional[float]:
    for name in attr_names:
        v = _safe_float(getattr(obj, name, None))
        if v is not None:
            return v
    return None


def _avg_hrv_by_measurement_date(rows: List[Any]) -> Dict[date, float]:
    sums: Dict[date, float] = defaultdict(float)
    counts: Dict[date, int] = defaultdict(int)
    for row in rows:
        d = row.measurement_date
        if d is None:
            continue
        v = _safe_float(getattr(row, "rmssd", None))
        if v is None:
            continue
        sums[d] += v
        counts[d] += 1
    return {d: sums[d] / counts[d] for d in sums if counts[d] > 0}


def _pearson(xs: List[float], ys: List[float]) -> Optional[float]:
    if len(xs) < 3 or len(ys) < 3:
        return None
    try:
        corr = float(np.corrcoef(xs, ys)[0, 1])
        if math.isnan(corr):
            return None
        return corr
    except Exception:
        return None


def _avg(values: List[Optional[float]]) -> Optional[float]:
    cleaned = [v for v in values if v is not None]
    if not cleaned:
        return None
    return float(sum(cleaned) / len(cleaned))


def _row_count(db: Session, model: Any, cache: Dict[Any, int]) -> int:
    cached = cache.get(model)
    if cached is not None:
        return cached
    count = db.query(sa_func.count()).select_from(model).scalar() or 0
    cache[model] = int(count)
    return cache[model]


def _non_null_count(
    db: Session,
    model: Any,
    column: Any,
    cache: Dict[Tuple[str, str], int],
) -> int:
    key = (model.__tablename__, column.key)
    cached = cache.get(key)
    if cached is not None:
        return cached
    count = db.query(sa_func.count()).select_from(model).filter(column.isnot(None)).scalar() or 0
    cache[key] = int(count)
    return cache[key]


def _metric_availability(
    db: Session,
    metric_key: str,
    row_count_cache: Dict[Any, int],
    non_null_cache: Dict[Tuple[str, str], int],
) -> Dict[str, Any]:
    spec = FACTOR_METRIC_AVAILABILITY[metric_key]
    label = METRICS[metric_key]["label"]
    candidate_counts: List[int] = []
    has_source_rows = False

    for candidate in spec["candidates"]:
        model = candidate["model"]
        column = candidate["column"]
        has_source_rows = _row_count(db, model, row_count_cache) > 0 or has_source_rows
        candidate_counts.append(_non_null_count(db, model, column, non_null_cache))

    total_value_count = sum(candidate_counts)
    if total_value_count > 0:
        return {
            "availability": "supported",
            "availability_reason": f"Fant {total_value_count} lagrede verdier for {label.lower()} i databasen.",
            "value_count": total_value_count,
            "selectable": True,
        }

    empty_status = spec.get("empty_status", "empty_source")
    if has_source_rows and empty_status == "not_ingested":
        return {
            "availability": "not_ingested",
            "availability_reason": spec["empty_reason"],
            "value_count": 0,
            "selectable": False,
        }

    if has_source_rows:
        return {
            "availability": "empty_source",
            "availability_reason": f"Kildedata finnes, men {label.lower()} har ingen lagrede verdier ennå.",
            "value_count": 0,
            "selectable": False,
        }

    return {
        "availability": "empty_source",
        "availability_reason": f"Ingen kildedata tilgjengelig ennå for {label.lower()}.",
        "value_count": 0,
        "selectable": False,
    }


def _build_available_metrics(db: Session) -> Dict[str, Dict[str, Any]]:
    now = monotonic()
    cached = _metric_availability_cache.get("value")
    expires_at = float(_metric_availability_cache.get("expires_at", 0.0) or 0.0)
    if cached is not None and now < expires_at:
        return cached

    row_count_cache: Dict[Any, int] = {}
    non_null_cache: Dict[Tuple[str, str], int] = {}
    metrics = {
        key: {
            **meta,
            **_metric_availability(db, key, row_count_cache, non_null_cache),
        }
        for key, meta in METRICS.items()
    }
    _metric_availability_cache["value"] = metrics
    _metric_availability_cache["expires_at"] = now + METRIC_AVAILABILITY_CACHE_TTL_SECONDS
    return metrics


@router.get("/factor-relationships")
def get_factor_relationships(
    x_metric: str = Query("sleep_score"),
    y_metric: str = Query("training_stress_score"),
    days: int = Query(90, ge=MIN_PERIOD_DAYS, le=MAX_PERIOD_DAYS),
    activity_type: Optional[str] = Query(None),
    min_distance_km: float = Query(0.0, ge=0.0),
    db: Session = Depends(get_db),
):
    if x_metric not in METRICS or y_metric not in METRICS:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "unknown_metric",
                "allowed_metrics": list(METRICS.keys()),
            },
        )

    available_metrics = _build_available_metrics(db)

    start_dt = datetime.now() - timedelta(days=days)
    lookback_day = start_dt.date() - timedelta(days=1)

    active_metrics = {x_metric, y_metric}
    need_sleep = bool(active_metrics & {"sleep_score", "sleep_time", "hrv", "respiration", "spo2"})
    need_hrv = "hrv" in active_metrics
    need_body_battery = "body_battery" in active_metrics
    need_stress = "stress_avg" in active_metrics
    need_resting_hr = "resting_hr" in active_metrics

    activity_cols = _activity_load_columns(x_metric, y_metric)
    activities_query = (
        db.query(Activity)
        .options(
            load_only(*activity_cols),
            joinedload(Activity.activity_type).load_only(ActivityType.type_key, ActivityType.id),
        )
        .filter(Activity.start_time >= start_dt)
    )
    if activity_type:
        activities_query = activities_query.join(Activity.activity_type).filter_by(type_key=activity_type)

    activities = activities_query.order_by(Activity.start_time.asc()).all()

    sleep_by_date: Dict[date, Any] = {}
    if need_sleep:
        sleep_cols: List[Any] = [Sleep.sleep_date]
        if "sleep_score" in active_metrics:
            sleep_cols.extend([Sleep.sleep_score, Sleep.overall_score, Sleep.recovery_score])
        if "sleep_time" in active_metrics:
            sleep_cols.append(Sleep.total_sleep_time)
        if "hrv" in active_metrics:
            sleep_cols.append(Sleep.heart_rate_variability)
        if "respiration" in active_metrics:
            sleep_cols.append(Sleep.average_respiration_rate)
        if "spo2" in active_metrics:
            sleep_cols.append(Sleep.average_spo2)
        sleep_cols = _unique_orm_columns(sleep_cols)
        sleep_rows = (
            db.query(Sleep)
            .options(load_only(*sleep_cols))
            .filter(Sleep.sleep_date >= lookback_day)
            .all()
        )
        sleep_by_date = {row.sleep_date: row for row in sleep_rows if row.sleep_date is not None}

    hrv_by_date: Dict[date, float] = {}
    if need_hrv:
        hrv_rows = (
            db.query(HRV)
            .options(load_only(HRV.measurement_date, HRV.rmssd))
            .filter(HRV.measurement_date >= lookback_day)
            .all()
        )
        hrv_by_date = _avg_hrv_by_measurement_date(hrv_rows)

    bb_by_date: Dict[date, Any] = {}
    if need_body_battery:
        bb_rows = (
            db.query(
                BodyBattery.date,
                BodyBattery.max_body_battery,
                BodyBattery.body_battery_charged,
                BodyBattery.body_battery_charged_start,
                BodyBattery.min_body_battery,
            )
            .filter(BodyBattery.date >= lookback_day)
            .all()
        )
        for bb_date, max_bb, charged, charged_start, min_bb in bb_rows:
            if bb_date is None:
                continue
            bb_by_date[bb_date] = SimpleNamespace(
                max_body_battery=max_bb,
                body_battery_charged=charged,
                body_battery_charged_start=charged_start,
                min_body_battery=min_bb,
            )

    stress_by_date: Dict[date, Any] = {}
    if need_stress:
        stress_rows = (
            db.query(Stress.stress_date, Stress.stress_level)
            .filter(Stress.stress_date >= lookback_day)
            .all()
        )
        for s_date, level in stress_rows:
            if s_date is None:
                continue
            stress_by_date[s_date] = SimpleNamespace(stress_level=level)

    resting_hr_by_date: Dict[date, float] = {}
    if need_resting_hr:
        resting_rows = (
            db.query(RestingHeartRate.measurement_date, RestingHeartRate.resting_heart_rate)
            .filter(RestingHeartRate.measurement_date >= lookback_day)
            .all()
        )
        for resting_date, resting_hr in resting_rows:
            value = _safe_float(resting_hr)
            if resting_date is None or value is None:
                continue
            resting_hr_by_date[resting_date] = value

    def metric_value(metric: str, activity: Activity) -> Optional[float]:
        activity_day = activity.start_time.date() if activity.start_time else None
        if activity_day is None:
            return None
        prev_day = activity_day - timedelta(days=1)

        if metric == "distance":
            meters = _safe_float(activity.distance)
            if meters is None:
                return None
            return meters / 1000.0
        if metric == "duration":
            seconds = _safe_float(activity.duration)
            if seconds is None:
                return None
            return seconds / 60.0
        if metric == "average_hr":
            return _safe_float(activity.average_heart_rate)
        if metric == "average_power":
            return _safe_float(activity.average_power)
        if metric == "training_stress_score":
            return _safe_float(activity_tss(activity))
        if metric == "epoc":
            return _safe_float(activity.epoc)
        if metric == "total_training_effect":
            return _safe_float(activity.total_training_effect)
        if metric == "total_anaerobic_training_effect":
            return _safe_float(activity.total_anaerobic_training_effect)
        if metric == "negative_split_percent":
            return _safe_float(activity.negative_split_percent)
        if metric == "decoupling_percent":
            return _safe_float(activity.decoupling_percent)
        if metric == "training_readiness_score":
            return _safe_float(activity.training_readiness_score)
        if metric == "body_battery_start":
            return _safe_float(activity.body_battery_start)
        if metric == "sleep_score":
            row = sleep_by_date.get(prev_day)
            if row is None:
                return None
            return _first_present_float(
                row,
                ["sleep_score", "overall_score", "recovery_score"],
            )
        if metric == "sleep_time":
            row = sleep_by_date.get(prev_day)
            if row is None:
                return None
            total_sleep_time = getattr(row, "total_sleep_time", None)
            secs = _safe_float(total_sleep_time)
            if secs is None:
                return None
            return secs / 3600.0
        if metric == "hrv":
            v = hrv_by_date.get(prev_day)
            if v is not None:
                return v
            sleep_row = sleep_by_date.get(prev_day)
            if sleep_row is None:
                return None
            return _safe_float(getattr(sleep_row, "heart_rate_variability", None))
        if metric == "body_battery":
            row = bb_by_date.get(prev_day)
            if row is None:
                return None
            return _first_present_float(
                row,
                [
                    "max_body_battery",
                    "body_battery_charged",
                    "body_battery_charged_start",
                    "min_body_battery",
                ],
            )
        if metric == "average_speed":
            return _speed_to_kmh(activity.average_speed)
        if metric == "grade_adjusted_speed":
            return _speed_to_kmh(activity.avg_grade_adjusted_speed)
        if metric == "max_speed":
            return _speed_to_kmh(activity.max_speed)
        if metric == "total_ascent":
            return _safe_float(activity.total_ascent)
        if metric == "total_descent":
            return _safe_float(activity.total_descent)
        if metric == "average_cadence":
            return _safe_float(activity.average_running_cadence)
        if metric == "stride_length":
            return _safe_float(activity.stride_length)
        if metric == "ground_contact_time":
            return _safe_float(activity.ground_contact_time)
        if metric == "vertical_oscillation":
            return _safe_float(activity.vertical_oscillation)
        if metric == "steady_state_ef":
            return _first_present_float(
                activity,
                ["steady_state_efficiency_factor", "avg_efficiency_factor"],
            )
        if metric == "fatigue_resistance":
            return _safe_float(activity.fatigue_resistance_score)
        if metric == "vo2_max":
            precise = _safe_float(activity.vo2_max_precise)
            if precise is not None and precise > 0:
                return precise
            return _safe_float(activity.vo2_max)
        if metric == "garmin_training_load":
            return _safe_float(activity.garmin_training_load)
        if metric == "intensity_factor":
            return _safe_float(activity.intensity_factor)
        if metric == "temperature":
            return _safe_float(activity.temperature)
        if metric == "humidity":
            return _safe_float(activity.humidity)
        if metric == "wind_speed":
            return _safe_float(activity.wind_speed)
        if metric == "resting_hr":
            return resting_hr_by_date.get(prev_day)
        if metric == "respiration":
            row = sleep_by_date.get(prev_day)
            if row is None:
                return None
            return _safe_float(getattr(row, "average_respiration_rate", None))
        if metric == "spo2":
            row = sleep_by_date.get(prev_day)
            if row is None:
                return None
            return _safe_float(getattr(row, "average_spo2", None))
        if metric == "stress_avg":
            row = stress_by_date.get(prev_day)
            if row is None:
                return None
            return _first_present_float(row, ["stress_level"])
        return None

    points: List[Dict[str, Any]] = []
    x_vals: List[float] = []
    y_vals: List[float] = []

    for activity in activities:
        dist_m = _safe_float(activity.distance)
        distance_km = (dist_m / 1000.0) if dist_m is not None else 0.0
        if distance_km < min_distance_km:
            continue
        x_val = metric_value(x_metric, activity)
        y_val = metric_value(y_metric, activity)
        if x_val is None or y_val is None:
            continue
        x_vals.append(x_val)
        y_vals.append(y_val)
        dur_sec = _safe_float(activity.duration)
        duration_min = round(dur_sec / 60.0, 1) if dur_sec is not None else None
        points.append({
            "activity_id": activity.activity_id,
            "activity_name": activity.activity_name,
            "activity_type": getattr(activity.activity_type, "type_key", None),
            "date": activity.start_time.date().isoformat() if activity.start_time else None,
            "x": round(x_val, 3),
            "y": round(y_val, 3),
            "distance_km": round(distance_km, 2),
            "duration_min": duration_min,
        })

    corr = _pearson(x_vals, y_vals)
    strength = "insufficient"
    if corr is not None:
        abs_corr = abs(corr)
        if abs_corr >= 0.7:
            strength = "strong"
        elif abs_corr >= 0.4:
            strength = "moderate"
        elif abs_corr >= 0.2:
            strength = "weak"
        else:
            strength = "very weak"

    avg_x = _avg(x_vals)
    avg_y = _avg(y_vals)

    return {
        "x_metric": x_metric,
        "y_metric": y_metric,
        "days": days,
        "activity_type": activity_type,
        "point_count": len(points),
        "correlation": round(corr, 4) if corr is not None else None,
        "correlation_strength": strength,
        "x_meta": METRICS[x_metric],
        "y_meta": METRICS[y_metric],
        "summary": {
            "avg_x": round(avg_x, 3) if avg_x is not None else None,
            "avg_y": round(avg_y, 3) if avg_y is not None else None,
        },
        "available_metrics": available_metrics,
        "points": points,
    }
