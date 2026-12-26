import os
import gc
import importlib.util
import pandas as pd
import numpy as np
from datetime import datetime
from typing import List, Dict, Any, Optional
import logging
from datetime import timezone
import json
from io import BytesIO
import fitparse
import zipfile
from sqlalchemy.orm import Session
from .database.models.activity import Activity
from .config import settings
from .services.request_observability import add_fit_read

logger = logging.getLogger(__name__)


def _detail_activity_key(value: Any) -> str:
    """Gjør parquet-ID og forespurt aktivitets-ID sammenlignbare uten å endre lagrede data."""
    if isinstance(value, bool) or value is None:
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value).strip()
    try:
        return str(int(text))
    except (TypeError, ValueError):
        try:
            number = float(text)
        except (TypeError, ValueError):
            return text
        if number.is_integer():
            return str(int(number))
        return text


class DateTimeEncoder(json.JSONEncoder):
    """JSON encoder som håndterer datetime-objekter."""
    def default(self, obj):
        if isinstance(obj, datetime):
            return obj.isoformat()
        return super().default(obj)

class DataStorage:
    def __init__(self, data_dir: str = "data"):
        """Initialiserer DataStorage med definerte datamodeller og filbaner."""
        self.data_dir = data_dir
        self._ensure_data_directory()
        
        # Definer filbaner
        self.activities_file = os.path.join(self.data_dir, "activities.parquet")
        self.activity_details_file = os.path.join(self.data_dir, "activity_details.parquet")

        self.heart_rate_file = os.path.join(self.data_dir, "heart_rate.parquet")
        self.resting_heart_rate_file = os.path.join(self.data_dir, "resting_heart_rate.parquet")
        self.hrv_file = os.path.join(self.data_dir, "hrv.parquet")

        # Definer kolonner og datatyper for hver DataFrame
        self.activities_columns = {
            'activity_id': 'int64', 'activity_name': 'object', 'start_time': 'datetime64[ns]', 'distance': 'float64',
            'duration': 'float64', 'elapsed_duration': 'float64', 'moving_duration': 'float64', 'elevation_gain': 'float64',
            'elevation_loss': 'float64', 'average_speed': 'float64', 'max_speed': 'float64', 'average_hr': 'float64',
            'max_hr': 'float64', 'average_running_cadence': 'float64', 'max_running_cadence': 'float64', 'steps': 'int64',
            'calories': 'float64', 'activity_type': 'object', 'lap_count': 'int64'
        }
        self.activity_details_columns = {
            'activity_id': 'int64', 'timestamp': 'datetime64[ns]', 'latitude': 'float64', 'longitude': 'float64',
            'distance': 'float64', 'speed': 'float64', 'heart_rate': 'int64', 'cadence': 'int64', 'temperature': 'int64', 'altitude': 'float64'
        }

        self.heart_rate_columns = {'timestamp': 'datetime64[ns]', 'heart_rate': 'int64'}
        self.resting_heart_rate_columns = {'date': 'datetime64[ns]', 'resting_hr': 'int64'}
        self.hrv_columns = {
            'date': 'datetime64[ns]', 'last_night_avg': 'float64', 'last_night_5_min_high': 'float64', 
            'baseline_low_upper': 'float64', 'baseline_balanced_lower': 'float64', 
            'baseline_balanced_upper': 'float64', 'status': 'object'
        }
        
        # Last inn data ved initialisering (activity_details lazy — unngår 1M+ rader i minnet)
        self.activities_df = self._load_or_initialize_dataframe(self.activities_file, self.activities_columns, 'activity_id')
        self._activity_details_df: Optional[pd.DataFrame] = None

        self.heart_rate_df = self._load_or_initialize_dataframe(self.heart_rate_file, self.heart_rate_columns, 'timestamp')
        self.resting_heart_rate_df = self._load_or_initialize_dataframe(self.resting_heart_rate_file, self.resting_heart_rate_columns, 'date')
        self.hrv_df = self._load_or_initialize_dataframe(self.hrv_file, self.hrv_columns, 'date')

    @property
    def activity_details_df(self) -> pd.DataFrame:
        if self._activity_details_df is None:
            self._activity_details_df = self._load_or_initialize_dataframe(
                self.activity_details_file,
                self.activity_details_columns,
            )
        return self._activity_details_df

    @activity_details_df.setter
    def activity_details_df(self, value: pd.DataFrame) -> None:
        self._activity_details_df = value

    def invalidate_activity_details_cache(self) -> None:
        """Frigjør in-memory FIT-cache (fil på disk er fortsatt gyldig)."""
        self._activity_details_df = None
        gc.collect()

    def _ensure_data_directory(self):
        """Sikrer at datalagringskatalogen eksisterer."""
        os.makedirs(self.data_dir, exist_ok=True)

    def _load_or_initialize_dataframe(self, file_path: str, columns: Dict[str, str], index_col: Optional[str] = None) -> pd.DataFrame:
        """Laster en DataFrame fra en Parquet-fil eller initialiserer en ny hvis den ikke finnes."""
        if os.path.exists(file_path):
            try:
                df = pd.read_parquet(file_path)
                logger.info(f"Lastet DataFrame fra {file_path} ({len(df)} rader)")
            except Exception as e:
                logger.error(f"Kunne ikke lese Parquet-filen {file_path}: {e}. Oppretter en ny DataFrame.")
                df = pd.DataFrame({col: pd.Series(dtype=dt) for col, dt in columns.items()})
        else:
            logger.info(f"Oppretter ny DataFrame-struktur for {file_path}")
            df = pd.DataFrame({col: pd.Series(dtype=dt) for col, dt in columns.items()})

        if index_col:
            if index_col in df.columns:
                df[index_col] = pd.to_datetime(df[index_col])
                df.set_index(index_col, inplace=True)
                df.sort_index(inplace=True)
            elif df.index.name != index_col:
                 # Hvis index_col ikke er i kolonner, men vi forventer det, kan det være at df er tom
                df.index.name = index_col
        
        return df
    
    def _save_dataframe(self, df: pd.DataFrame, file_path: str, df_name: str):
        """Lagrer en DataFrame til en Parquet-fil og logger prosessen."""
        try:
            # Sanitér uønskede dtype-utvidelser (som Period) som kan krasje Parquet-serialisering
            try:
                df = df.copy()
                for col in df.columns:
                    try:
                        if isinstance(df[col].dtype, pd.PeriodDtype):
                            df[col] = df[col].astype(str)
                    except Exception:
                        pass
                # Håndter PeriodIndex dersom brukt som index
                try:
                    if getattr(df.index, 'dtype', None) is not None:
                        if str(df.index.dtype).startswith('period'):
                            df.index = df.index.astype(str)
                except Exception:
                    pass
            except Exception:
                pass
            # Bruk fastparquet når tilgjengelig, ellers pyarrow uten støyende fallback-warning.
            if importlib.util.find_spec("fastparquet") is not None:
                df.to_parquet(file_path, engine="fastparquet")
            else:
                import pyarrow  # sikre import
                df.to_parquet(file_path, engine="pyarrow")
            logger.info(f"Lagret {df_name}-data til {file_path} ({len(df)} rader).")
        except Exception as e:
            logger.error(f"Kunne ikke lagre DataFrame til {file_path}: {e}")
            
    def _convert_to_type(self, series: pd.Series, dtype_str: str, col_name: str) -> pd.Series:
        """Konverterer en pandas Series til spesifisert type, med feilhåndtering."""
        if 'datetime' in dtype_str:
            return pd.to_datetime(series, errors='coerce')
        try:
            return series.astype(dtype_str)
        except (ValueError, TypeError) as e:
            logger.warning(f"Kunne ikke konvertere kolonne '{col_name}' til {dtype_str}. "
                           f"Satt verdier som ikke kunne konverteres til NaN/NaT. Feil: {e}")
            return pd.to_numeric(series, errors='coerce') if 'int' in dtype_str or 'float' in dtype_str else series

    def _save_data_internal(self, new_data: List[Dict[str, Any]], df_attr: str, file_path: str, columns: Dict[str, str], merge_on: str, df_name: str):
        """Intern metode for å lagre data, sjekke for endringer og håndtere sammenslåing."""
        if not new_data:
            return
        
        new_df = pd.DataFrame(new_data)
        for col, dtype in columns.items():
            if col in new_df.columns:
                new_df[col] = self._convert_to_type(new_df[col], dtype, col)

        current_df = getattr(self, df_attr)
        
        if not current_df.empty:
            # For å unngå duplikater ved concat, må vi sørge for at indeksen er unik
            if current_df.index.name == merge_on:
                 current_df.reset_index(inplace=True)

            # Fjern duplikater fra new_df som allerede eksisterer i current_df
            new_df = new_df[~new_df[merge_on].isin(current_df[merge_on])]

        if new_df.empty:
            logger.info(f"Ingen nye data å legge til for {df_name}.")
            return

        combined_df = pd.concat([current_df, new_df], ignore_index=True)
        if merge_on in combined_df.columns:
            combined_df.set_index(merge_on, inplace=True)
            combined_df.sort_index(inplace=True)

        setattr(self, df_attr, combined_df)
        self._save_dataframe(combined_df, file_path, df_name)

    def get_all_activities(self) -> pd.DataFrame:
        return self.activities_df

    def get_activities(self) -> List[Dict[str, Any]]:
        """
        Leser Garmin-lignende aktiviteter fra JSON i data-mappen.
        Støtter activities.json, activities_*.json og lister pakket inn i {"activities": [...]}.
        """
        activities: List[Dict[str, Any]] = []
        seen_keys: set[str] = set()
        paths_to_try: List[str] = []
        primary = os.path.join(self.data_dir, "activities.json")
        if os.path.isfile(primary):
            paths_to_try.append(primary)
        try:
            for name in sorted(os.listdir(self.data_dir)):
                if name.startswith("activities_") and name.endswith(".json"):
                    p = os.path.join(self.data_dir, name)
                    if p not in paths_to_try:
                        paths_to_try.append(p)
        except OSError as e:
            logger.debug("Kunne ikke liste data-mappe for JSON-aktiviteter: %s", e)

        for path in paths_to_try:
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                batch: List[Dict[str, Any]] = []
                if isinstance(data, list):
                    batch = [x for x in data if isinstance(x, dict)]
                elif isinstance(data, dict):
                    inner = data.get("activities") or data.get("data")
                    if isinstance(inner, list):
                        batch = [x for x in inner if isinstance(x, dict)]
                for item in batch:
                    aid = item.get("activityId") or item.get("id")
                    key = str(aid) if aid is not None else None
                    if key is not None:
                        if key in seen_keys:
                            continue
                        seen_keys.add(key)
                    activities.append(item)
            except Exception as e:
                logger.warning("Kunne ikke lese aktiviteter fra %s: %s", path, e)

        return activities
    
    def reload_activity_details(self):
        """Laster aktivitetsdetaljene på nytt fra parquet-filen."""
        self._activity_details_df = self._load_or_initialize_dataframe(
            self.activity_details_file,
            self.activity_details_columns,
        )
        logger.info(f"Lastet aktivitetsdetaljer på nytt: {len(self._activity_details_df)} rader")

    def existing_fit_ids(self) -> set[str]:
        """Les bare ID-kolonnen én gang for en hel periode, ikke alle FIT-rader per økt."""
        import polars as pl

        if not os.path.exists(self.activity_details_file):
            return set()
        ids = (
            pl.scan_parquet(self.activity_details_file)
            .select("activity_id")
            .unique()
            .collect()["activity_id"]
        )
        return {str(value) for value in ids if value is not None}

    def get_activity_details(self, activity_id: int, force_reload: bool = False) -> Optional[pd.DataFrame]:
        """Henter FIT-rader for én aktivitet uten å laste hele parquet-filen."""
        started = datetime.now().timestamp()
        try:
            return self._read_activity_details(activity_id, force_reload)
        finally:
            add_fit_read((datetime.now().timestamp() - started) * 1000)

    def _read_activity_details(self, activity_id: int, force_reload: bool = False) -> Optional[pd.DataFrame]:
        if force_reload:
            self.invalidate_activity_details_cache()

        if not os.path.exists(self.activity_details_file):
            return None

        try:
            import pyarrow.parquet as pq

            table = pq.read_table(
                self.activity_details_file,
                filters=[("activity_id", "==", int(activity_id))],
            )
            if table.num_rows == 0:
                return None
            activity_data = table.to_pandas()
            # Parquet skrevet via pandas-append lagrer timestamp som index.
            if "timestamp" not in activity_data.columns and activity_data.index.name == "timestamp":
                activity_data = activity_data.reset_index()
            if "timestamp" in activity_data.columns:
                activity_data["timestamp"] = pd.to_datetime(
                    activity_data["timestamp"],
                    errors="coerce",
                    utc=True,
                ).dt.tz_convert(None)
            return activity_data.reset_index(drop=True)
        except Exception as exc:
            logger.debug(
                "PyArrow filtered read feilet for aktivitet %s, faller tilbake til cache: %s",
                activity_id,
                exc,
            )

        activity_data = self.activity_details_df
        if "activity_id" not in activity_data.columns:
            activity_data = activity_data.reset_index()
        activity_data = activity_data[activity_data["activity_id"] == int(activity_id)]
        if activity_data.empty:
            return None
        return activity_data.reset_index(drop=True)

    def get_activity_details_map(
        self,
        activity_ids: List[Any],
    ) -> tuple[Dict[str, Any], Dict[str, str]]:
        """Les FIT-rader for flere aktiviteter med ett filtrert parquet-oppslag."""
        started = datetime.now().timestamp()
        try:
            return self._read_activity_details_map(activity_ids)
        finally:
            add_fit_read((datetime.now().timestamp() - started) * 1000)

    def _read_activity_details_map(
        self,
        activity_ids: List[Any],
    ) -> tuple[Dict[str, Any], Dict[str, str]]:
        wanted = []
        seen = set()
        for activity_id in activity_ids:
            if activity_id is None:
                continue
            key = str(activity_id)
            if key in seen:
                continue
            seen.add(key)
            wanted.append(key)
        if not wanted:
            return {}, {}

        status: Dict[str, str] = {}
        numeric_ids: List[int] = []
        numeric_keys: List[str] = []
        for key in wanted:
            try:
                numeric_ids.append(int(key))
            except (TypeError, ValueError):
                status[key] = "invalid_activity_id"
                continue
            numeric_keys.append(key)

        if not numeric_keys:
            return {}, status
        if not os.path.exists(self.activity_details_file):
            for key in numeric_keys:
                status[key] = "file_missing"
            return {}, status
        try:
            import pyarrow.parquet as pq

            table = pq.read_table(
                self.activity_details_file,
                filters=[("activity_id", "in", numeric_ids)],
            )
            frame = table.to_pandas()
        except (OSError, ValueError, TypeError) as exc:
            logger.warning(
                "Filtrert FIT-lesing feilet for %s aktiviteter: %s",
                len(numeric_keys),
                type(exc).__name__,
            )
            for key in numeric_keys:
                status[key] = "processing_error"
            return {}, status
        except Exception as exc:
            logger.warning(
                "Uleselig FIT-tidsserie for %s aktiviteter: %s",
                len(numeric_keys),
                type(exc).__name__,
            )
            for key in numeric_keys:
                status[key] = "processing_error"
            return {}, status

        if "activity_id" not in frame.columns:
            for key in numeric_keys:
                status[key] = "missing_columns"
            return {}, status
        if frame.empty:
            for key in numeric_keys:
                status[key] = "activity_not_found"
            return {}, status
        if "timestamp" not in frame.columns and frame.index.name == "timestamp":
            frame = frame.reset_index()
        if "timestamp" not in frame.columns:
            for key in numeric_keys:
                status[key] = "missing_columns"
            return {}, status
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True).dt.tz_convert(None)

        found: Dict[str, Any] = {}
        grouped = {_detail_activity_key(activity_id): group for activity_id, group in frame.groupby("activity_id")}
        for key in numeric_keys:
            group = grouped.get(_detail_activity_key(key))
            if group is None:
                status[key] = "activity_not_found"
                continue
            if group.empty:
                status[key] = "empty_timeseries"
                continue
            found[key] = group.reset_index(drop=True)
            status[key] = "available"
        return found, status

    def get_activity_date_coverage(self) -> tuple[Optional[datetime], Optional[datetime]]:
        """
        Returnerer min/max starttid for lagrede aktiviteter (parquet).
        Brukes av sync for å finne hull i aktivitetsliste.
        """
        if self.activities_df.empty or "start_time" not in self.activities_df.columns:
            return None, None
        series = pd.to_datetime(self.activities_df["start_time"], errors="coerce").dropna()
        if series.empty:
            return None, None
        min_ts = series.min()
        max_ts = series.max()
        if getattr(min_ts, "tzinfo", None) is not None:
            min_ts = min_ts.tz_convert(None)
        if getattr(max_ts, "tzinfo", None) is not None:
            max_ts = max_ts.tz_convert(None)
        return min_ts.to_pydatetime(), max_ts.to_pydatetime()

    def get_hrv_data(self) -> Optional[pd.DataFrame]:
        """Henter HRV-data som en DataFrame."""
        if self.hrv_df.empty:
            return None
        return self.hrv_df.copy()

    def get_resting_heart_rate_data(self) -> pd.DataFrame:
        return self.resting_heart_rate_df

    def get_existing_activity_ids(self, db: Session, candidate_ids: Optional[List[str]] = None) -> set:
        """Henter eksisterende aktivitets-ID-er, helst avgrenset til aktuelle kandidater."""
        try:
            query = db.query(Activity.activity_id)
            if candidate_ids:
                normalized_ids = sorted({str(activity_id) for activity_id in candidate_ids if activity_id is not None})
                if not normalized_ids:
                    return set()
                query = query.filter(Activity.activity_id.in_(normalized_ids))
            existing_activities = query.all()
            existing_ids = {str(activity.activity_id) for activity in existing_activities}
            logger.info(f"Hentet {len(existing_ids)} eksisterende aktivitets-ID-er fra databasen")
            return existing_ids
        except Exception as e:
            logger.error(f"Feil ved henting av eksisterende aktivitets-ID-er: {e}")
            return set()

    def save_activities(self, activities_data: List[Dict[str, Any]]):
        self._save_data_internal(activities_data, 'activities_df', self.activities_file, self.activities_columns, 'activity_id', 'Aktiviteter')

    def _activity_details_as_columns(self, df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return df.copy()
        if df.index.name == "timestamp":
            return df.reset_index()
        return df.copy()

    def _activity_details_polars_schema(self) -> Dict[str, Any]:
        import polars as pl

        return {
            "activity_id": pl.Int64,
            "timestamp": pl.Datetime(time_unit="ns"),
            "latitude": pl.Float64,
            "longitude": pl.Float64,
            "distance": pl.Float64,
            "speed": pl.Float64,
            "heart_rate": pl.Float64,
            "cadence": pl.Float64,
            "temperature": pl.Float64,
            "altitude": pl.Float64,
        }

    def _details_dicts_to_polars(self, details_data: List[Dict[str, Any]]):
        import polars as pl

        columns = list(self.activity_details_columns.keys())
        df = pl.DataFrame(details_data)
        if df.is_empty():
            return df

        if "timestamp" in df.columns:
            df = df.with_columns(
                pl.col("timestamp").cast(pl.Datetime(time_zone="UTC"), strict=False).dt.replace_time_zone(None)
            )

        schema = self._activity_details_polars_schema()
        for col in columns:
            if col not in df.columns:
                df = df.with_columns(pl.lit(None).alias(col))
            if col in schema:
                df = df.with_columns(pl.col(col).cast(schema[col], strict=False))
        return df.select(columns)

    def _save_activity_details_polars(
        self,
        new_df,
        *,
        replace_activity_ids: Optional[List[int]] = None,
    ) -> None:
        import polars as pl

        columns = list(self.activity_details_columns.keys())
        path = self.activity_details_file
        if os.path.exists(path):
            existing = pl.read_parquet(path)
            for col in columns:
                if col not in existing.columns:
                    existing = existing.with_columns(pl.lit(None).alias(col))
            existing = existing.select(columns)
            new_df = new_df.select(columns)
            schema = self._activity_details_polars_schema()
            for col, dtype in schema.items():
                if col in columns:
                    existing = existing.with_columns(pl.col(col).cast(dtype, strict=False))
                    new_df = new_df.with_columns(pl.col(col).cast(dtype, strict=False))

            if replace_activity_ids:
                replace_set = [int(activity_id) for activity_id in replace_activity_ids]
                removed_count = existing.filter(pl.col("activity_id").is_in(replace_set)).height
                if removed_count:
                    logger.info(
                        "Erstatter parquet-detaljer for %s aktivitet(er): fjernet %s gamle rader",
                        len(replace_set),
                        removed_count,
                    )
                existing = existing.filter(~pl.col("activity_id").is_in(replace_set))
                combined = pl.concat([existing, new_df], how="vertical")
            else:
                deduped = new_df.join(
                    existing.select(["activity_id", "timestamp"]),
                    on=["activity_id", "timestamp"],
                    how="anti",
                )
                combined = pl.concat([existing, deduped], how="vertical")
        else:
            combined = new_df.select(columns)

        combined = combined.sort("timestamp")
        combined.write_parquet(path)
        logger.info("Lagret Aktivitetsdetaljer-data til %s (%s rader).", path, combined.height)
        self.invalidate_activity_details_cache()

    def remove_activity_details(self, activity_ids: List[int]) -> int:
        """Fjerner alle parquet-rader for gitte aktivitets-ID-er."""
        if not activity_ids or not os.path.exists(self.activity_details_file):
            return 0

        import polars as pl

        replace_set = [int(activity_id) for activity_id in activity_ids]
        existing = pl.read_parquet(self.activity_details_file)
        removed_count = existing.filter(pl.col("activity_id").is_in(replace_set)).height
        if removed_count == 0:
            return 0

        remaining = existing.filter(~pl.col("activity_id").is_in(replace_set))
        if remaining.is_empty():
            remaining.write_parquet(self.activity_details_file)
        else:
            remaining.sort("timestamp").write_parquet(self.activity_details_file)

        self.invalidate_activity_details_cache()
        logger.info(
            "Fjernet %s parquet-rader for aktivitet(er) %s",
            removed_count,
            sorted(replace_set),
        )
        return removed_count

    def save_activity_details(
        self,
        details_data: List[Dict[str, Any]],
        replace_activity_ids: Optional[List[int]] = None,
    ):
        """Lagrer aktivitetsdetaljer.

        Ved force refresh / re-download: sett ``replace_activity_ids`` slik at alle
        eksisterende rader for disse aktivitetene erstattes i stedet for å appendes.
        Uten replace dedupliseres på (activity_id, timestamp).
        """
        if not details_data:
            return

        # FIT-batch: skriv via Polars direkte til fil uten å holde 1M+ rader i pandas.
        if replace_activity_ids or not os.path.exists(self.activity_details_file):
            try:
                new_pl = self._details_dicts_to_polars(details_data)
                if new_pl.is_empty():
                    return
                self._save_activity_details_polars(new_pl, replace_activity_ids=replace_activity_ids)
                return
            except Exception as exc:
                logger.warning("Polars-lagring feilet, faller tilbake til pandas: %s", exc)

        new_df = pd.DataFrame(details_data)
        for col, dtype in self.activity_details_columns.items():
            if col in new_df.columns:
                new_df[col] = self._convert_to_type(new_df[col], dtype, col)
        if 'timestamp' in new_df.columns:
            new_df['timestamp'] = pd.to_datetime(
                new_df['timestamp'],
                errors='coerce',
                utc=True,
            ).dt.tz_convert(None)

        current_df = self._activity_details_as_columns(self.activity_details_df)

        if replace_activity_ids:
            replace_set = {int(activity_id) for activity_id in replace_activity_ids}
            if not current_df.empty and "activity_id" in current_df.columns:
                removed_count = int(current_df["activity_id"].isin(replace_set).sum())
                current_df = current_df.loc[~current_df["activity_id"].isin(replace_set)].copy()
                if removed_count:
                    logger.info(
                        "Erstatter parquet-detaljer for %s aktivitet(er): fjernet %s gamle rader",
                        len(replace_set),
                        removed_count,
                    )
        
        if not current_df.empty:
            if 'activity_id' in current_df.columns and 'timestamp' in current_df.columns and 'activity_id' in new_df.columns and 'timestamp' in new_df.columns:
                existing_keys = set(zip(current_df['activity_id'], current_df['timestamp']))
                new_keys = list(zip(new_df['activity_id'], new_df['timestamp']))
                mask = [key not in existing_keys for key in new_keys]
                new_df = new_df[mask]
            else:
                new_df = new_df[~new_df['timestamp'].isin(current_df['timestamp'])]

        if new_df.empty:
            if replace_activity_ids:
                if current_df.empty:
                    self.activity_details_df = pd.DataFrame(
                        {col: pd.Series(dtype=dt) for col, dt in self.activity_details_columns.items()}
                    )
                else:
                    current_df["timestamp"] = pd.to_datetime(
                        current_df["timestamp"],
                        errors="coerce",
                        utc=True,
                    ).dt.tz_convert(None)
                    current_df.set_index("timestamp", inplace=True)
                    current_df.sort_index(inplace=True)
                    self.activity_details_df = current_df
                self._save_dataframe(self.activity_details_df, self.activity_details_file, "Aktivitetsdetaljer")
                self.invalidate_activity_details_cache()
            else:
                logger.info("Ingen nye data å legge til for Aktivitetsdetaljer.")
            return

        combined_df = pd.concat([current_df, new_df], ignore_index=True)
        combined_df['timestamp'] = pd.to_datetime(
            combined_df['timestamp'],
            errors='coerce',
            utc=True,
        ).dt.tz_convert(None)
        combined_df.set_index('timestamp', inplace=True)
        combined_df.sort_index(inplace=True)

        self.activity_details_df = combined_df
        self._save_dataframe(combined_df, self.activity_details_file, 'Aktivitetsdetaljer')
        self.invalidate_activity_details_cache()


    
    def save_heart_rate_data(self, heart_rate_data: List[Dict[str, Any]]):
        self._save_data_internal(heart_rate_data, 'heart_rate_df', self.heart_rate_file, self.heart_rate_columns, 'timestamp', 'Puls')

    def save_resting_heart_rate_data(self, resting_hr_data: List[Dict[str, Any]]):
        self._save_data_internal(resting_hr_data, 'resting_heart_rate_df', self.resting_heart_rate_file, self.resting_heart_rate_columns, 'date', 'Resting Heart Rate')

    def save_hrv_data(self, hrv_data: List[Dict[str, Any]]):
        """Lagrer HRV-data, overskriver duplikater basert på dato."""
        if not hrv_data:
            logger.info("Ingen HRV-data å lagre.")
            return

        # 1. Konverter innkommende data til en DataFrame og sett 'date' som en UTC-tidsstemplet indeks
        new_data_df = pd.DataFrame(hrv_data)
        for col, dtype_str in self.hrv_columns.items():
            if col in new_data_df.columns:
                new_data_df[col] = self._convert_to_type(new_data_df[col], dtype_str, col)
        
        if 'date' not in new_data_df.columns:
            logger.warning("Innkommende HRV-data mangler 'date'-kolonne. Kan ikke lagre.")
            return
            
        new_data_df['date'] = pd.to_datetime(new_data_df['date'], utc=True)
        new_data_df.set_index('date', inplace=True)

        # 2. Hent eksisterende data og sikre at indeksen er UTC
        existing_df = self.hrv_df.copy()
        if not existing_df.empty:
            if existing_df.index.tz is None:
                existing_df.index = existing_df.index.tz_localize('UTC')
            else:
                existing_df.index = existing_df.index.tz_convert('UTC')

        # 3. Fjern rader fra eksisterende data som finnes i nye data for å unngå duplikater
        common_dates = existing_df.index.intersection(new_data_df.index)
        if not common_dates.empty:
            existing_df.drop(common_dates, inplace=True)
        
        # 4. Kombiner de gamle (filtrerte) dataene med de helt nye dataene
        if existing_df.empty:
            combined_df = new_data_df.copy()
        else:
            combined_df = pd.concat([existing_df, new_data_df])
        combined_df.sort_index(inplace=True)

        # 5. Lagre den oppdaterte DataFrame-en
        self.hrv_df = combined_df
        self._save_dataframe(self.hrv_df, self.hrv_file, 'HRV')

    def save_activity_from_fit(self, db: Session, fit_file_content: bytes, activity_id: int):
        # ... (eksisterende funksjon, ingen endringer)
        pass

# Global storage instance
_storage_instance = None

def get_storage() -> DataStorage:
    """Returnerer en global DataStorage instans."""
    global _storage_instance
    if _storage_instance is None:
        _storage_instance = DataStorage(settings.DATA_DIR)
    return _storage_instance
