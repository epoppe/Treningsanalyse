from __future__ import annotations

import math
from datetime import date, datetime, time, timezone, timedelta
from typing import Any, Dict, Iterable, List, Optional

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session, defer, joinedload

from ..database.models.activity import Activity, AnalyticsSnapshot
from ..storage import DataStorage
from ..utils.activity_filters import apply_running_activity_filter, is_running_activity
from .coaching_request_cache import cached_activity_details
from .power_service import PowerService


class PerformanceMetricsService:
    SPEED_CURVE_DURATIONS = [30, 60, 180, 300, 600, 1200, 2400, 3600]
    CRITICAL_SPEED_DURATIONS = [180, 360, 720, 1200, 1800]
    CRITICAL_SPEED_LOOKBACK_DAYS = 365

    # Maks plausible snittfart (m/s) per vinduslengde — filtrerer GPS-spikes i effort/CS.
    _MAX_AVG_SPEED_MPS: Dict[int, float] = {
        30: 8.5,
        60: 8.0,
        180: 7.8,
        360: 7.5,
        300: 7.5,
        600: 7.2,
        720: 7.0,
        1200: 6.8,
        1800: 6.5,
        2400: 6.5,
        3600: 6.2,
    }
    _ABSOLUTE_SAMPLE_SPEED_CAP_MPS = 8.5
    _ABSOLUTE_SAMPLE_POWER_CAP_W = 1200.0
    _MAX_AVG_POWER_WATTS: Dict[int, float] = {
        30: 900.0,
        60: 850.0,
        180: 750.0,
        300: 700.0,
        600: 650.0,
        1200: 600.0,
        2400: 550.0,
        3600: 500.0,
    }

    def __init__(self, db: Session, storage: DataStorage):
        self.db = db
        self.storage = storage
        self._power_service = PowerService(storage)
        self._details_cache: Dict[str, Optional[pd.DataFrame]] = {}
        self._effort_cache: Dict[str, List[Dict[str, Any]]] = {}
        self._speed_effort_cache: Dict[str, List[Dict[str, Any]]] = {}

    @property
    def _speed_duration_seconds(self) -> List[int]:
        """Alle varigheter vi rapporterer for fart (kurve + CS-tabell)."""
        return sorted(set(self.SPEED_CURVE_DURATIONS + self.CRITICAL_SPEED_DURATIONS))

    @property
    def critical_speed_pace_table_durations(self) -> List[int]:
        """Varigheter i pace-tabellen (CS-varigheter + 60 min)."""
        return sorted(set(self.CRITICAL_SPEED_DURATIONS + [3600]))

    def _normalize_speed_mps(
        self,
        speed: pd.Series,
        reference_speed_mps: Optional[float] = None,
    ) -> pd.Series:
        """Normaliserer FIT-fart til m/s. Eldre parquet kan ha km/t uten konvertering."""
        numeric = pd.to_numeric(speed, errors="coerce")
        positive = numeric[numeric > 0]
        if positive.empty:
            return numeric
        median = float(positive.median())
        if pd.notna(reference_speed_mps) and reference_speed_mps > 0:
            ratio = median / reference_speed_mps
            if 2.2 <= ratio <= 4.5:
                return numeric / 3.6
        if median > 8:
            return numeric / 3.6
        return numeric

    def _max_plausible_avg_power(self, duration_s: int) -> float:
        if duration_s in self._MAX_AVG_POWER_WATTS:
            return self._MAX_AVG_POWER_WATTS[duration_s]
        keys = sorted(self._MAX_AVG_POWER_WATTS)
        if duration_s <= keys[0]:
            return self._MAX_AVG_POWER_WATTS[keys[0]]
        if duration_s >= keys[-1]:
            return self._MAX_AVG_POWER_WATTS[keys[-1]]
        for lo, hi in zip(keys, keys[1:]):
            if lo <= duration_s <= hi:
                span = hi - lo
                weight = (duration_s - lo) / span if span else 0.0
                return (
                    self._MAX_AVG_POWER_WATTS[lo] * (1 - weight)
                    + self._MAX_AVG_POWER_WATTS[hi] * weight
                )
        return self._ABSOLUTE_SAMPLE_POWER_CAP_W

    def _max_plausible_avg_speed(self, duration_s: int) -> float:
        if duration_s in self._MAX_AVG_SPEED_MPS:
            return self._MAX_AVG_SPEED_MPS[duration_s]
        keys = sorted(self._MAX_AVG_SPEED_MPS)
        if duration_s <= keys[0]:
            return self._MAX_AVG_SPEED_MPS[keys[0]]
        if duration_s >= keys[-1]:
            return self._MAX_AVG_SPEED_MPS[keys[-1]]
        for lo, hi in zip(keys, keys[1:]):
            if lo <= duration_s <= hi:
                span = hi - lo
                weight = (duration_s - lo) / span if span else 0.0
                return (
                    self._MAX_AVG_SPEED_MPS[lo] * (1 - weight)
                    + self._MAX_AVG_SPEED_MPS[hi] * weight
                )
        return self._ABSOLUTE_SAMPLE_SPEED_CAP_MPS

    def _clip_speed_samples(self, df: pd.DataFrame) -> pd.DataFrame:
        """Klipper enkelt-sample fart som er åpenbare GPS-spikes."""
        reasonable = df.loc[df["speed_mps"] >= 1.0, "speed_mps"]
        if len(reasonable) >= 5:
            median = float(reasonable.median())
            cap = min(self._ABSOLUTE_SAMPLE_SPEED_CAP_MPS, max(6.0, median * 2.5))
        else:
            cap = self._ABSOLUTE_SAMPLE_SPEED_CAP_MPS
        df = df.copy()
        df["speed_mps"] = df["speed_mps"].clip(upper=cap)
        return df

    def _is_plausible_speed_effort(self, effort: Dict[str, Any]) -> bool:
        duration_s = int(effort.get("duration_seconds") or 0)
        speed_mps = effort.get("speed_mps", effort.get("value"))
        if duration_s <= 0 or speed_mps is None:
            return False
        return float(speed_mps) <= self._max_plausible_avg_speed(duration_s)

    def _is_plausible_power_effort(self, effort: Dict[str, Any]) -> bool:
        duration_s = int(effort.get("duration_seconds") or 0)
        power_watts = effort.get("power_watts", effort.get("value"))
        if duration_s <= 0 or power_watts is None:
            return False
        return float(power_watts) <= self._max_plausible_avg_power(duration_s)

    def _details_for_activity(self, activity: Activity) -> Optional[pd.DataFrame]:
        if activity.activity_id is None:
            return None
        key = str(activity.activity_id)
        if key in self._details_cache:
            return self._details_cache[key]
        frame = cached_activity_details(self.storage, activity.activity_id)
        self._details_cache[key] = frame
        return frame

    def _prefetch_details(self, activities: List[Activity]) -> None:
        if self.storage is None:
            return
        missing = []
        for activity in activities:
            if activity.activity_id is None:
                continue
            key = str(activity.activity_id)
            if key not in self._details_cache:
                missing.append(activity.activity_id)
        if not missing:
            return
        getter = getattr(self.storage, "get_activity_details_map", None)
        if getter is None:
            return
        try:
            result = getter(missing)
        except Exception:
            return
        if not isinstance(result, tuple) or len(result) != 2:
            return
        found, status = result
        if not isinstance(found, dict) or not isinstance(status, dict):
            return
        for activity_id in missing:
            key = str(activity_id)
            state = status.get(key)
            if key in found:
                self._details_cache[key] = found[key]
            elif state in {"activity_not_found", "empty_timeseries", "file_missing", "missing_columns"}:
                self._details_cache[key] = None

    def _prepare_samples(
        self,
        details_df: pd.DataFrame,
        drop_warmup: bool = True,
        reference_speed_mps: Optional[float] = None,
        estimate_power: bool = True,
    ) -> pd.DataFrame:
        if details_df is None or details_df.empty:
            return pd.DataFrame()
        if "timestamp" not in details_df.columns or "speed" not in details_df.columns:
            return pd.DataFrame()

        df = details_df.copy()
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
        df["speed_mps"] = self._normalize_speed_mps(df["speed"], reference_speed_mps)
        if "heart_rate" in df.columns:
            df["heart_rate"] = pd.to_numeric(df["heart_rate"], errors="coerce")
        else:
            df["heart_rate"] = np.nan
        if "cadence" in df.columns:
            df["cadence"] = pd.to_numeric(df["cadence"], errors="coerce")
        else:
            df["cadence"] = np.nan
        if "power" in df.columns:
            df["power"] = pd.to_numeric(df["power"], errors="coerce")
        else:
            df["power"] = np.nan

        df = df.dropna(subset=["timestamp", "speed_mps"])
        df = df.sort_values("timestamp").drop_duplicates(subset=["timestamp"], keep="last")
        df = df[df["speed_mps"] >= 0.5]
        if df.empty:
            return df

        df = self._clip_speed_samples(df)

        start = df["timestamp"].iloc[0]
        if drop_warmup and (df["timestamp"].iloc[-1] - start).total_seconds() > 600:
            df = df[df["timestamp"] >= start + pd.Timedelta(seconds=600)]
        df = df.reset_index(drop=True)
        if len(df) < 2:
            return pd.DataFrame()

        elapsed = (df["timestamp"] - df["timestamp"].iloc[0]).dt.total_seconds()
        df["elapsed_s"] = elapsed
        dt = df["elapsed_s"].diff().shift(-1)
        fallback_dt = dt[(dt > 0) & (dt <= 10)].median()
        if pd.isna(fallback_dt):
            fallback_dt = 1.0
        df["dt_s"] = dt.fillna(fallback_dt).clip(lower=0.1, upper=10)
        df["distance_delta_m"] = df["speed_mps"] * df["dt_s"]
        df["cum_distance_m"] = df["distance_delta_m"].cumsum()
        if estimate_power and df["power"].isna().all():
            df["power"] = self._estimate_power_series(df)
        return df

    def _grade_percent_series(self, samples: pd.DataFrame) -> pd.Series:
        """Stigning i prosent for power-estimat (FIT grade eller høyde+fart)."""
        if "grade" in samples.columns:
            grade = pd.to_numeric(samples["grade"], errors="coerce").fillna(0.0)
            if float(grade.abs().median()) <= 0.5:
                return grade * 100.0
            return grade
        if "altitude" not in samples.columns:
            return pd.Series(0.0, index=samples.index)
        delta_alt = pd.to_numeric(samples["altitude"], errors="coerce").diff().fillna(0.0)
        horizontal = samples["speed_mps"] * samples["dt_s"]
        grade_fraction = np.where(horizontal > 0.5, delta_alt / horizontal, 0.0)
        return pd.Series(grade_fraction, index=samples.index).clip(-0.45, 0.45) * 100.0

    def _estimate_power_series(self, samples: pd.DataFrame) -> pd.Series:
        """Estimer løpeeffekt per sample når rå power-kolonne mangler."""
        if samples.empty:
            return pd.Series(dtype=float)
        grade_pct = self._grade_percent_series(samples)
        vo_col = (
            "vertical_oscillation"
            if "vertical_oscillation" in samples.columns
            else None
        )
        gct_col = None
        for candidate in ("stance_time", "ground_contact_time"):
            if candidate in samples.columns:
                gct_col = candidate
                break

        mass_kg = self._power_service.MASS
        powers: List[float] = []
        prev_speed = float(samples["speed_mps"].iloc[0])
        for idx, row in samples.iterrows():
            speed = float(row["speed_mps"])
            grade = float(grade_pct.loc[idx]) if idx in grade_pct.index else 0.0
            vo = float(row[vo_col]) if vo_col and pd.notna(row.get(vo_col)) else 0.0
            gct = float(row[gct_col]) if gct_col and pd.notna(row.get(gct_col)) else 0.0
            powers.append(
                self._power_service.running_power(
                    mass_kg,
                    speed,
                    prev_speed,
                    grade,
                    vo,
                    gct,
                )
            )
            prev_speed = speed
        return (
            pd.Series(powers, index=samples.index, dtype=float)
            .clip(upper=self._ABSOLUTE_SAMPLE_POWER_CAP_W)
        )

    def _best_average_for_duration(
        self,
        samples: pd.DataFrame,
        duration_s: int,
        value_col: str,
    ) -> Optional[Dict[str, Any]]:
        if samples.empty or len(samples) < 2 or value_col not in samples.columns:
            return None
        if samples["elapsed_s"].iloc[-1] < duration_s:
            return None

        elapsed = samples["elapsed_s"].to_numpy()
        values = pd.to_numeric(samples[value_col], errors="coerce").to_numpy()
        if np.isnan(values).all():
            return None

        if value_col == "speed_mps":
            cumulative = samples["cum_distance_m"].to_numpy()
        else:
            dt = samples["dt_s"].to_numpy()
            cumulative = np.nancumsum(np.nan_to_num(values, nan=0.0) * dt)

        targets = elapsed + float(duration_s)
        end_indices = np.searchsorted(elapsed, targets, side="left")
        valid = end_indices < len(elapsed)
        # Same stop rule as the earlier scan: later starts cannot finish once a window runs past the last sample.
        invalid = np.flatnonzero(~valid)
        limit = int(invalid[0]) if len(invalid) else len(elapsed)
        if limit <= 0:
            return None
        start_indices = np.arange(limit)
        chosen_end = end_indices[:limit]
        start_cum = np.where(start_indices > 0, cumulative[start_indices - 1], 0.0)
        averages = (cumulative[chosen_end] - start_cum) / float(duration_s)
        best_start_idx = int(np.argmax(averages))
        best_end_idx = int(chosen_end[best_start_idx])
        best_value = float(averages[best_start_idx])

        if value_col == "speed_mps":
            speed_cap = self._max_plausible_avg_speed(duration_s)
            if best_value > speed_cap:
                return None

        return {
            "duration_seconds": duration_s,
            "value": best_value,
            "start_time": samples["timestamp"].iloc[best_start_idx].isoformat(),
            "end_time": samples["timestamp"].iloc[best_end_idx].isoformat(),
        }

    def extract_activity_best_efforts(
        self,
        activity: Activity,
        *,
        speed_only: bool = False,
    ) -> List[Dict[str, Any]]:
        cache_key = None if activity.activity_id is None else str(activity.activity_id)
        cache = self._speed_effort_cache if speed_only else self._effort_cache
        if cache_key is not None and cache_key in cache:
            return [dict(item) for item in cache[cache_key]]
        details = self._details_for_activity(activity)
        ref_speed = float(activity.average_speed) if activity.average_speed else None
        samples = (
            self._prepare_samples(
                details,
                drop_warmup=True,
                reference_speed_mps=ref_speed,
                estimate_power=not speed_only,
            )
            if details is not None
            else pd.DataFrame()
        )
        efforts: List[Dict[str, Any]] = []
        if samples.empty:
            if cache_key is not None:
                cache[cache_key] = []
            return efforts

        durations = (
            list(self.CRITICAL_SPEED_DURATIONS)
            if speed_only
            else sorted(set(self.SPEED_CURVE_DURATIONS + self.CRITICAL_SPEED_DURATIONS))
        )
        for duration_s in durations:
            speed_effort = self._best_average_for_duration(samples, duration_s, "speed_mps")
            if speed_effort and self._is_plausible_speed_effort(
                {"duration_seconds": duration_s, "speed_mps": speed_effort["value"]}
            ):
                speed_effort.update({
                    "metric_type": "speed",
                    "activity_id": activity.activity_id,
                    "activity_name": activity.activity_name,
                    "activity_start_time": activity.start_time.isoformat() if activity.start_time else None,
                    "speed_mps": speed_effort["value"],
                    "distance_m": speed_effort["value"] * duration_s,
                })
                efforts.append(speed_effort)

            if speed_only:
                continue
            power_effort = self._best_average_for_duration(samples, duration_s, "power")
            if (
                power_effort
                and power_effort["value"] > 0
                and self._is_plausible_power_effort(
                    {"duration_seconds": duration_s, "power_watts": power_effort["value"]}
                )
            ):
                power_effort.update({
                    "metric_type": "power",
                    "activity_id": activity.activity_id,
                    "activity_name": activity.activity_name,
                    "activity_start_time": activity.start_time.isoformat() if activity.start_time else None,
                    "power_watts": power_effort["value"],
                })
                efforts.append(power_effort)
        if cache_key is not None:
            cache[cache_key] = efforts
        return [dict(item) for item in efforts]

    def calculate_fatigue_resistance_for_activity(
        self,
        activity: Activity,
        force_recalculate: bool = False,
        *,
        commit: bool = True,
    ) -> Optional[Dict[str, Any]]:
        if not is_running_activity(activity):
            return None

        if activity.fatigue_resistance_score is not None and not force_recalculate:
            return {
                "activity_id": activity.activity_id,
                "fatigue_resistance_score": activity.fatigue_resistance_score,
                "pace_drop_pct": activity.pace_drop_pct,
                "hr_drift_pct": activity.hr_drift_pct,
                "cadence_drop_pct": activity.cadence_drop_pct,
                "ef_drop_pct": activity.ef_drop_pct,
                "calculation_method": "cached",
            }

        details = self._details_for_activity(activity)
        ref_speed = float(activity.average_speed) if activity.average_speed else None
        samples = (
            self._prepare_samples(details, drop_warmup=True, reference_speed_mps=ref_speed)
            if details is not None
            else pd.DataFrame()
        )
        if samples.empty or len(samples) < 20:
            return None

        total_activity_s = float(activity.duration or 0)
        if details is not None and not details.empty and "timestamp" in details.columns:
            ts = pd.to_datetime(details["timestamp"], errors="coerce").dropna()
            if len(ts) >= 2:
                total_activity_s = max(total_activity_s, (ts.iloc[-1] - ts.iloc[0]).total_seconds())

        if total_activity_s < 45 * 60:
            return None

        duration = samples["elapsed_s"].iloc[-1] - samples["elapsed_s"].iloc[0]
        if duration < 30 * 60:
            return None

        first_cut = samples["elapsed_s"].iloc[0] + duration * 0.35
        last_cut = samples["elapsed_s"].iloc[0] + duration * 0.65
        early = samples[samples["elapsed_s"] <= first_cut]
        late = samples[samples["elapsed_s"] >= last_cut]
        if len(early) < 8 or len(late) < 8:
            return None

        early_speed = early["speed_mps"].mean()
        late_speed = late["speed_mps"].mean()
        early_hr = early["heart_rate"].mean()
        late_hr = late["heart_rate"].mean()
        early_cadence = early["cadence"].mean()
        late_cadence = late["cadence"].mean()

        def pct_drop(first: float, second: float) -> Optional[float]:
            if pd.isna(first) or pd.isna(second) or first <= 0:
                return None
            return ((first - second) / first) * 100

        def pct_rise(first: float, second: float) -> Optional[float]:
            if pd.isna(first) or pd.isna(second) or first <= 0:
                return None
            return ((second - first) / first) * 100

        early_ef = early_speed / early_hr if pd.notna(early_hr) and early_hr > 0 else np.nan
        late_ef = late_speed / late_hr if pd.notna(late_hr) and late_hr > 0 else np.nan
        pace_drop_pct = pct_drop(early_speed, late_speed)
        hr_drift_pct = pct_rise(early_hr, late_hr)
        cadence_drop_pct = pct_drop(early_cadence, late_cadence)
        ef_drop_pct = pct_drop(early_ef, late_ef)

        penalty = 0.0
        for value, weight in [
            (pace_drop_pct, 2.0),
            (hr_drift_pct, 1.5),
            (cadence_drop_pct, 1.0),
            (ef_drop_pct, 2.0),
        ]:
            if value is not None and pd.notna(value) and value > 0:
                penalty += value * weight
        score = max(0.0, min(100.0, 100.0 - penalty))

        activity.fatigue_resistance_score = round(score, 1)
        activity.pace_drop_pct = round(pace_drop_pct, 2) if pace_drop_pct is not None else None
        activity.hr_drift_pct = round(hr_drift_pct, 2) if hr_drift_pct is not None else None
        activity.cadence_drop_pct = round(cadence_drop_pct, 2) if cadence_drop_pct is not None else None
        activity.ef_drop_pct = round(ef_drop_pct, 2) if ef_drop_pct is not None else None
        if commit:
            self.db.commit()
        else:
            self.db.flush()

        return {
            "activity_id": activity.activity_id,
            "fatigue_resistance_score": activity.fatigue_resistance_score,
            "pace_drop_pct": activity.pace_drop_pct,
            "hr_drift_pct": activity.hr_drift_pct,
            "cadence_drop_pct": activity.cadence_drop_pct,
            "ef_drop_pct": activity.ef_drop_pct,
            "calculation_method": "calculated",
        }

    def _running_activities(
        self,
        days: Optional[int] = None,
        *,
        include_treadmill: bool = False,
        end_date: Optional[date] = None,
    ) -> List[Activity]:
        end_dt = datetime.combine(end_date or date.today(), time.max).replace(tzinfo=timezone.utc)
        query = (
            self.db.query(Activity)
            .options(joinedload(Activity.activity_type))
            .filter(Activity.start_time <= end_dt)
            .order_by(Activity.start_time.asc())
        )
        if days is not None:
            cutoff = end_dt - timedelta(days=days)
            query = query.filter(Activity.start_time >= cutoff)
        query = apply_running_activity_filter(query, include_treadmill=include_treadmill)
        activities = query.all()
        return [
            activity
            for activity in activities
            if is_running_activity(activity, include_treadmill=include_treadmill)
        ]

    def _running_activities_for_calendar_year(
        self,
        year: int,
        *,
        include_treadmill: bool = False,
    ) -> List[Activity]:
        start = datetime(year, 1, 1)
        end = datetime(year + 1, 1, 1)
        query = (
            self.db.query(Activity)
            .options(joinedload(Activity.activity_type))
            .filter(Activity.start_time >= start, Activity.start_time < end)
            .order_by(Activity.start_time.asc())
        )
        query = apply_running_activity_filter(query, include_treadmill=include_treadmill)
        return [
            activity
            for activity in query.all()
            if is_running_activity(activity, include_treadmill=include_treadmill)
        ]

    def collect_best_efforts(
        self,
        days: Optional[int] = None,
        *,
        include_treadmill: bool = False,
        end_date: Optional[date] = None,
        speed_only: bool = False,
    ) -> List[Dict[str, Any]]:
        efforts: List[Dict[str, Any]] = []
        activities = self._running_activities(
            days=days,
            include_treadmill=include_treadmill,
            end_date=end_date,
        )
        self._prefetch_details(activities)
        for activity in activities:
            efforts.extend(self.extract_activity_best_efforts(activity, speed_only=speed_only))
        return efforts

    def collect_best_efforts_for_calendar_year(
        self,
        year: int,
        *,
        include_treadmill: bool = False,
    ) -> List[Dict[str, Any]]:
        efforts: List[Dict[str, Any]] = []
        activities = self._running_activities_for_calendar_year(
            year,
            include_treadmill=include_treadmill,
        )
        self._prefetch_details(activities)
        for activity in activities:
            efforts.extend(self.extract_activity_best_efforts(activity))
        return efforts

    def _build_duration_curve_from_efforts(
        self,
        efforts: List[Dict[str, Any]],
        *,
        days: Optional[int] = None,
        year: Optional[int] = None,
    ) -> Dict[str, Any]:
        curves: Dict[str, List[Dict[str, Any]]] = {"speed": [], "power": []}
        for metric_type in curves:
            metric_efforts = [e for e in efforts if e.get("metric_type") == metric_type]
            duration_list = (
                self._speed_duration_seconds
                if metric_type == "speed"
                else self.SPEED_CURVE_DURATIONS
            )
            for duration_s in duration_list:
                candidates = [e for e in metric_efforts if e["duration_seconds"] == duration_s]
                if not candidates:
                    continue
                if metric_type == "speed":
                    candidates = [e for e in candidates if self._is_plausible_speed_effort(e)]
                    if not candidates:
                        continue
                elif metric_type == "power":
                    candidates = [e for e in candidates if self._is_plausible_power_effort(e)]
                    if not candidates:
                        continue
                best = max(candidates, key=lambda e: e["value"])
                item = {
                    "duration_seconds": duration_s,
                    "activity_id": best.get("activity_id"),
                    "activity_name": best.get("activity_name"),
                    "activity_start_time": best.get("activity_start_time"),
                    "start_time": best.get("start_time"),
                    "end_time": best.get("end_time"),
                }
                if metric_type == "speed":
                    item["speed_mps"] = round(best["value"], 4)
                    item["pace_sec_per_km"] = round(1000 / best["value"], 1) if best["value"] > 0 else None
                else:
                    item["power_watts"] = round(best["value"], 1)
                curves[metric_type].append(item)
        result: Dict[str, Any] = {
            "days": days,
            "curves": curves,
            "effort_count": len(efforts),
        }
        if year is not None:
            result["year"] = year
        return result

    def build_duration_curve(
        self,
        days: Optional[int] = None,
        *,
        include_treadmill: bool = False,
        end_date: Optional[date] = None,
    ) -> Dict[str, Any]:
        return self._build_duration_curve_from_efforts(
            self.collect_best_efforts(
                days=days,
                include_treadmill=include_treadmill,
                end_date=end_date,
            ),
            days=days,
        )

    def build_duration_curve_for_calendar_year(
        self,
        year: int,
        *,
        include_treadmill: bool = False,
    ) -> Dict[str, Any]:
        return self._build_duration_curve_from_efforts(
            self.collect_best_efforts_for_calendar_year(year, include_treadmill=include_treadmill),
            year=year,
        )

    def build_critical_speed_pace_by_year(
        self,
        years: int = 3,
        *,
        include_treadmill: bool = False,
    ) -> Dict[str, Any]:
        """
        Beste pace per CS-varighet og kalenderår.
        Manglende kortere varigheter fylles fra samme økt som beste lengre
        varighet det året (f.eks. 6/12 min fra løpet som ga 20 min).
        """
        current_year = datetime.now(timezone.utc).year
        target_years = [current_year - offset for offset in range(years - 1, -1, -1)]
        rows: List[Dict[str, Any]] = [
            {
                "duration_seconds": duration_s,
                "paces_by_year": {str(year): None for year in target_years},
            }
            for duration_s in self.critical_speed_pace_table_durations
        ]
        row_by_dur = {row["duration_seconds"]: row for row in rows}
        table_durations = set(self.critical_speed_pace_table_durations)

        for year in target_years:
            speed_efforts = [
                e
                for e in self.collect_best_efforts_for_calendar_year(
                    year,
                    include_treadmill=include_treadmill,
                )
                if e.get("metric_type") == "speed"
                and int(e["duration_seconds"]) in table_durations
                and self._is_plausible_speed_effort(e)
            ]
            best_by_dur: Dict[int, Dict[str, Any]] = {}
            for effort in speed_efforts:
                duration_s = int(effort["duration_seconds"])
                speed_mps = float(effort["speed_mps"])
                if duration_s not in best_by_dur or speed_mps > float(best_by_dur[duration_s]["speed_mps"]):
                    best_by_dur[duration_s] = effort

            anchor_effort = None
            for duration_s in sorted(self.critical_speed_pace_table_durations, reverse=True):
                if duration_s in best_by_dur:
                    anchor_effort = best_by_dur[duration_s]
                    break

            if anchor_effort:
                anchor_id = str(anchor_effort.get("activity_id"))
                activity = self.db.query(Activity).filter_by(activity_id=anchor_id).first()
                for duration_s in self.critical_speed_pace_table_durations:
                    if duration_s in best_by_dur:
                        continue
                    same_act = next(
                        (
                            e
                            for e in speed_efforts
                            if str(e.get("activity_id")) == anchor_id
                            and int(e["duration_seconds"]) == duration_s
                        ),
                        None,
                    )
                    if same_act is None and activity is not None:
                        for effort in self.extract_activity_best_efforts(activity):
                            if (
                                effort.get("metric_type") == "speed"
                                and int(effort["duration_seconds"]) == duration_s
                                and self._is_plausible_speed_effort(
                                    {
                                        "duration_seconds": duration_s,
                                        "speed_mps": effort.get("speed_mps", effort.get("value")),
                                    }
                                )
                            ):
                                same_act = effort
                                break
                    if same_act is not None:
                        best_by_dur[duration_s] = {**same_act, "_from_anchor": True}

            for duration_s, effort in best_by_dur.items():
                speed_mps = float(effort["speed_mps"])
                row_by_dur[duration_s]["paces_by_year"][str(year)] = {
                    "pace_sec_per_km": round(1000 / speed_mps, 1),
                    "speed_mps": round(speed_mps, 4),
                    "activity_id": effort.get("activity_id"),
                    "source": "anchor_activity" if effort.get("_from_anchor") else "year_best",
                }

        return {
            "years": target_years,
            "rows": rows,
            "include_treadmill": include_treadmill,
        }

    def build_duration_curve_year_comparison(
        self,
        years: int = 3,
        *,
        include_treadmill: bool = False,
    ) -> List[Dict[str, Any]]:
        current_year = datetime.now(timezone.utc).year
        target_years = [current_year - offset for offset in range(years - 1, -1, -1)]
        return [
            {
                "year": year,
                **self.build_duration_curve_for_calendar_year(
                    year,
                    include_treadmill=include_treadmill,
                ),
            }
            for year in target_years
        ]

    def calculate_critical_speed(
        self,
        days: Optional[int] = CRITICAL_SPEED_LOOKBACK_DAYS,
        *,
        include_treadmill: bool = False,
        end_date: Optional[date] = None,
    ) -> Dict[str, Any]:
        """Fit critical speed from eligible efforts on or before `end_date`.

        Lookback is `days` (default 365) ending at `end_date`. Efforts after
        `end_date` are excluded. This is the only critical-speed fit.
        """
        efforts = self.collect_best_efforts(
            days=days,
            include_treadmill=include_treadmill,
            end_date=end_date,
            speed_only=True,
        )
        return self._fit_critical_speed(
            efforts,
            days=days,
            include_treadmill=include_treadmill,
            end_date=end_date,
        )

    def _fit_critical_speed(
        self,
        efforts: List[Dict[str, Any]],
        *,
        days: Optional[int],
        include_treadmill: bool,
        end_date: Optional[date],
    ) -> Dict[str, Any]:
        speed_efforts = [e for e in efforts if e.get("metric_type") == "speed"]
        best_by_duration: Dict[int, Dict[str, Any]] = {}
        for duration_s in self.CRITICAL_SPEED_DURATIONS:
            candidates = [
                e for e in speed_efforts
                if e["duration_seconds"] == duration_s and self._is_plausible_speed_effort(e)
            ]
            if candidates:
                best = max(candidates, key=lambda e: e["speed_mps"])
                speed_mps = float(best["speed_mps"])
                best["pace_sec_per_km"] = (
                    round(1000 / speed_mps, 1) if speed_mps > 0 else None
                )
                best_by_duration[duration_s] = best

        if len(best_by_duration) < 3:
            return {
                "critical_speed_mps": None,
                "critical_pace_sec_per_km": None,
                "d_prime": None,
                "model_r2": None,
                "model_quality": "insufficient_data",
                "efforts": list(best_by_duration.values()),
                "include_treadmill": include_treadmill,
                "lookback_days": days,
                "as_of": end_date.isoformat() if end_date else None,
            }

        times = np.array(sorted(best_by_duration.keys()), dtype=float)
        distances = np.array([best_by_duration[int(t)]["speed_mps"] * t for t in times], dtype=float)
        slope, intercept = np.polyfit(times, distances, 1)
        predictions = slope * times + intercept
        ss_res = float(np.sum((distances - predictions) ** 2))
        ss_tot = float(np.sum((distances - distances.mean()) ** 2))
        r2 = 1.0 if ss_tot == 0 else 1 - (ss_res / ss_tot)
        quality = "good" if r2 >= 0.95 else "fair" if r2 >= 0.85 else "low"
        pace = 1000 / slope if slope > 0 else None
        return {
            "critical_speed_mps": round(float(slope), 4),
            "critical_pace_sec_per_km": round(float(pace), 1) if pace else None,
            "d_prime": round(float(intercept), 1),
            "model_r2": round(float(r2), 4),
            "model_quality": quality,
            "efforts": list(best_by_duration.values()),
            "include_treadmill": include_treadmill,
            "lookback_days": days,
            "as_of": end_date.isoformat() if end_date else None,
        }

    def _cs_window_bounds(self, day: date, days: Optional[int]) -> tuple[Optional[datetime], datetime]:
        end_dt = datetime.combine(day, time.max).replace(tzinfo=timezone.utc)
        if days is None:
            return None, end_dt
        return end_dt - timedelta(days=days), end_dt

    def _start_time_in_window(
        self,
        start_time: Optional[datetime],
        cutoff: Optional[datetime],
        end_dt: datetime,
    ) -> bool:
        if start_time is None:
            return False
        stamp = start_time if start_time.tzinfo is not None else start_time.replace(tzinfo=timezone.utc)
        if stamp > end_dt:
            return False
        if cutoff is not None and stamp < cutoff:
            return False
        return True

    def critical_speed_series(
        self,
        start: date,
        end: date,
        *,
        days: Optional[int] = CRITICAL_SPEED_LOOKBACK_DAYS,
        include_treadmill: bool = False,
        on_days: Optional[Iterable[date]] = None,
    ) -> List[tuple[date, Optional[float], Optional[float]]]:
        """Kritisk fart med samme lookback og tilpasning som calculate_critical_speed.

        `on_days` begrenser hvilke datoer som tilpasses. Uten den fylles hver dag i [start, end].
        """
        range_cutoff, range_end = self._cs_window_bounds(start, days)
        _, series_end = self._cs_window_bounds(end, days)
        query = (
            self.db.query(Activity)
            .options(joinedload(Activity.activity_type), defer(Activity.detailed_metrics))
            .filter(Activity.start_time <= series_end)
            .order_by(Activity.start_time.asc())
        )
        if range_cutoff is not None:
            query = query.filter(Activity.start_time >= range_cutoff)
        query = apply_running_activity_filter(query, include_treadmill=include_treadmill)
        activities = [
            activity
            for activity in query.all()
            if is_running_activity(activity, include_treadmill=include_treadmill)
        ]
        self._prefetch_details(activities)
        efforts_by_id = {
            str(activity.activity_id): self.extract_activity_best_efforts(activity, speed_only=True)
            for activity in activities
            if activity.activity_id is not None
        }
        dated_activities = []
        for activity in activities:
            stamp = activity.start_time
            if stamp is None:
                continue
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            dated_activities.append((stamp, efforts_by_id.get(str(activity.activity_id), [])))
        if on_days is None:
            targets = []
            current = start
            while current <= end:
                targets.append(current)
                current += timedelta(days=1)
        else:
            targets = sorted({day for day in on_days if start <= day <= end})
        points: List[tuple[date, Optional[float], Optional[float]]] = []
        for current in targets:
            cutoff, end_dt = self._cs_window_bounds(current, days)
            efforts: List[Dict[str, Any]] = []
            for stamp, activity_efforts in dated_activities:
                if stamp > end_dt:
                    continue
                if cutoff is not None and stamp < cutoff:
                    continue
                efforts.extend(activity_efforts)
            payload = self._fit_critical_speed(
                efforts,
                days=days,
                include_treadmill=include_treadmill,
                end_date=current,
            )
            cs = payload.get("critical_speed_mps")
            w_prime = payload.get("d_prime")
            points.append(
                (
                    current,
                    None if cs is None else round(float(cs), 4),
                    None if w_prime is None else round(float(w_prime), 1),
                )
            )
        return points

    def resolve_critical_speed_payload(
        self,
        payload: Optional[Dict[str, Any]],
        *,
        include_treadmill: bool = False,
        days: int = CRITICAL_SPEED_LOOKBACK_DAYS,
    ) -> Dict[str, Any]:
        """Henter CS-variant fra snapshot (utendørs / med tredemølle), ellers beregner på nytt."""
        def fresh() -> Dict[str, Any]:
            return self.calculate_critical_speed(days=days, include_treadmill=include_treadmill)

        if not payload:
            return fresh()

        if payload.get("outdoor") is not None or payload.get("with_treadmill") is not None:
            key = "with_treadmill" if include_treadmill else "outdoor"
            variant = payload.get(key)
            if variant and variant.get("lookback_days") == days:
                resolved = dict(variant)
                resolved["calculated_at"] = payload.get("calculated_at")
                resolved["data_quality_score"] = payload.get("data_quality_score")
                resolved["model_quality"] = variant.get("model_quality") or payload.get("model_quality")
                return resolved
            return fresh()

        if payload.get("lookback_days") == days and payload.get("critical_speed_mps") is not None:
            legacy = dict(payload)
            legacy.setdefault("include_treadmill", False)
            return legacy

        return fresh()

    def _upsert_snapshot(
        self,
        metric_key: str,
        payload: Dict[str, Any],
        data_quality_score: Optional[float] = None,
        model_quality: Optional[str] = None,
        *,
        commit: bool = True,
    ) -> AnalyticsSnapshot:
        snapshot = self.db.query(AnalyticsSnapshot).filter_by(metric_key=metric_key).first()
        if snapshot is None:
            snapshot = AnalyticsSnapshot(metric_key=metric_key)
            self.db.add(snapshot)
        snapshot.payload = payload
        snapshot.calculated_at = datetime.now(timezone.utc)
        snapshot.data_quality_score = data_quality_score
        snapshot.model_quality = model_quality
        if commit:
            self.db.commit()
        else:
            self.db.flush()
        return snapshot

    def recalculate_performance_snapshots(self, *, commit: bool = True) -> Dict[str, Any]:
        critical_speed = {
            "outdoor": self.calculate_critical_speed(
                days=self.CRITICAL_SPEED_LOOKBACK_DAYS,
                include_treadmill=False,
            ),
            "with_treadmill": self.calculate_critical_speed(
                days=self.CRITICAL_SPEED_LOOKBACK_DAYS,
                include_treadmill=True,
            ),
        }
        curve_all = self.build_duration_curve(days=None)
        curve_90 = self.build_duration_curve(days=90)
        curve_365 = self.build_duration_curve(days=365)
        current_year = datetime.now(timezone.utc).year
        by_year = {
            str(year): self.build_duration_curve_for_calendar_year(year, include_treadmill=False)
            for year in range(current_year - 2, current_year + 1)
        }
        by_year_with_treadmill = {
            str(year): self.build_duration_curve_for_calendar_year(year, include_treadmill=True)
            for year in range(current_year - 2, current_year + 1)
        }
        duration_curve = {
            "all_time": curve_all,
            "last_90_days": curve_90,
            "last_365_days": curve_365,
            "by_year": by_year,
            "by_year_with_treadmill": by_year_with_treadmill,
        }

        outdoor_cs = critical_speed["outdoor"]
        self._upsert_snapshot(
            "critical_speed",
            critical_speed,
            data_quality_score=100.0 if outdoor_cs.get("critical_speed_mps") else 0.0,
            model_quality=outdoor_cs.get("model_quality"),
            commit=commit,
        )
        self._upsert_snapshot(
            "duration_curve",
            duration_curve,
            data_quality_score=100.0 if curve_all["effort_count"] else 0.0,
            model_quality="available" if curve_all["effort_count"] else "insufficient_data",
            commit=commit,
        )
        return {
            "critical_speed": critical_speed,
            "duration_curve": duration_curve,
        }

    def get_snapshot_payload(self, metric_key: str) -> Optional[Dict[str, Any]]:
        snapshot = self.db.query(AnalyticsSnapshot).filter_by(metric_key=metric_key).first()
        if not snapshot:
            return None
        payload = snapshot.payload or {}
        payload["calculated_at"] = snapshot.calculated_at.isoformat() if snapshot.calculated_at else None
        payload["data_quality_score"] = snapshot.data_quality_score
        payload["model_quality"] = snapshot.model_quality
        return payload
