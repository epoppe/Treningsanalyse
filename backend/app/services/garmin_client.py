import asyncio
import logging
import random
import traceback
import uuid
from collections import OrderedDict
from datetime import datetime, timedelta, date, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from app.config import settings
from app.services.activity_field_extraction import extract_activity_summary_fields
from app.services.hrv_fetch import HrvLiveResult, normalize_garmin_hrv_raw
from app.services.garmin_activity_errors import (
    GarminActivityPaginationError,
    GarminActivityResponseError,
    classify_activity_error,
)
from app.services.garmin_auth import (
    ACTIVITY_LIST_PATH,
    GarminAuthManager,
    GarminApiError,
    GarminAuthError,
    GarminMFARequiredError,
    GarminNotFoundError,
    GarminRateLimitError,
    GarminReauthRequiredError,
    is_not_found_error,
)
from app.services.telegram_notifier import build_notifier_from_settings
from app.services.stress_detail_series import build_detailed_stress_payload
from app.services.training_effect_values import (
    extract_aerobic_training_effect,
    extract_anaerobic_training_effect,
    extract_explicit_epoc,
    extract_garmin_training_load,
    parse_training_effect,
)
from app.utils.body_battery_timeseries import enrich_body_battery_day_data

# Sett opp logging tidlig så den er tilgjengelig
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Kontrakt verifisert mot garminconnect 0.3.22 Garmin.get_activities_by_date.
ACTIVITY_PAGE_SIZE = 20
MAX_ACTIVITY_PAGES = 2000
ACTIVITY_PAGE_ATTEMPTS = 3
MAX_RETRY_WAIT_SECONDS = 60


def garmin_activity_id(row: dict) -> str:
    raw = row.get("activityId")
    if not isinstance(raw, (str, int)) or not str(raw).isascii() or not str(raw).isdigit():
        raise GarminActivityResponseError("Mangler gyldig Garmin activityId")
    if len(str(raw)) > 19 or not 0 < int(raw) <= 2**63 - 1:
        raise GarminActivityResponseError("Garmin activityId utenfor støttet område")
    return str(int(raw))


# Pydantic-modeller for HRV-data
class HrvSummary(BaseModel):
    last_night_avg: Optional[int] = None
    last_night_5_min_high: Optional[int] = None
    weekly_avg: Optional[int] = None
    status: Optional[str] = None
    baseline_low_upper: Optional[int] = None
    baseline_balanced_lower: Optional[int] = None
    baseline_balanced_upper: Optional[int] = None

class HRVData(BaseModel):
    hrv_summary: Optional[HrvSummary] = None


def _merge_garmin_daily_and_sleep_detail(
    daily: Optional[Dict[str, Any]],
    detail: Optional[Dict[str, Any]],
    date_str: str,
) -> Optional[Dict[str, Any]]:
    """Kombinerer DailySleep og SleepData med preferanse for detaljverdier."""
    if not daily and not detail:
        return None
    merged: Dict[str, Any] = {"date": date_str}
    for key in set((daily or {}).keys()) | set((detail or {}).keys()):
        if key == "date":
            continue
        detail_value = detail.get(key) if detail else None
        daily_value = daily.get(key) if daily else None
        merged[key] = detail_value if detail_value is not None else daily_value
    if merged.get("total_sleep") is None:
        deep = merged.get("deep_sleep")
        light = merged.get("light_sleep")
        rem = merged.get("rem_sleep")
        if any(x is not None for x in (deep, light, rem)):
            merged["total_sleep"] = (deep or 0) + (light or 0) + (rem or 0)
    if any(v is not None for k, v in merged.items() if k != "date"):
        return merged
    return None


def _garmin_to_serializable(value: Any, depth: int = 3) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if depth <= 0:
        return str(value)
    if isinstance(value, dict):
        return {str(k): _garmin_to_serializable(v, depth - 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_garmin_to_serializable(v, depth - 1) for v in value]
    if hasattr(value, "to_dict"):
        try:
            return _garmin_to_serializable(value.to_dict(), depth - 1)
        except Exception:
            pass
    if hasattr(value, "dict"):
        try:
            return _garmin_to_serializable(value.dict(), depth - 1)
        except Exception:
            pass
    if hasattr(value, "__dict__"):
        try:
            return {
                str(k): _garmin_to_serializable(v, depth - 1)
                for k, v in vars(value).items()
                if not str(k).startswith("_")
            }
        except Exception:
            pass
    return str(value)


def _garmin_first_value(data: Dict[str, Any], candidates: List[str]) -> Any:
    for key in candidates:
        if key in data and data[key] is not None:
            return data[key]
    return None


def _garmin_first_float(data: Dict[str, Any], candidates: List[str]) -> Optional[float]:
    value = _garmin_first_value(data, candidates)
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _garmin_first_int(data: Dict[str, Any], candidates: List[str]) -> Optional[int]:
    value = _garmin_first_value(data, candidates)
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _garmin_first_datetime(data: Dict[str, Any], candidates: List[str]) -> Optional[str]:
    value = _garmin_first_value(data, candidates)
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, datetime.min.time(), tzinfo=timezone.utc)
    elif isinstance(value, (int, float)):
        numeric = float(value)
        if numeric > 1_000_000_000_000:
            numeric /= 1000.0
        try:
            parsed = datetime.fromtimestamp(numeric, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.isoformat()


def _garmin_sleep_quality(overall_score: Optional[float], sleep_score: Optional[float]) -> Optional[str]:
    score = overall_score if overall_score is not None else sleep_score
    if score is None:
        return None
    if score >= 85:
        return "excellent"
    if score >= 70:
        return "good"
    if score >= 55:
        return "fair"
    return "poor"


def _extract_sleep_scores_nested(data: Dict[str, Any]) -> Dict[str, Any]:
    """Hent score/prosent fra Garmin DailySleepDTO sleep_scores."""
    scores = data.get("sleep_scores") or data.get("sleepScores")
    if not isinstance(scores, dict):
        return {}

    def block_value(key: str) -> Optional[float]:
        block = scores.get(key)
        if not isinstance(block, dict):
            return None
        value = block.get("value")
        if isinstance(value, (int, float)):
            return float(value)
        return None

    result: Dict[str, Any] = {}
    overall = block_value("overall")
    if overall is not None:
        result["overall_score"] = overall
    for score_key, attr in (
        ("deep_percentage", "deep_sleep_percent"),
        ("light_percentage", "light_sleep_percent"),
        ("rem_percentage", "rem_sleep_percent"),
    ):
        value = block_value(score_key)
        if value is not None:
            result[attr] = value
    return result


def _extract_sleep_detail_metrics(data: Dict[str, Any]) -> Dict[str, Any]:
    nested_scores = _extract_sleep_scores_nested(data)
    overall_score = _garmin_first_float(data, ["overall_score", "overallScore"]) or nested_scores.get("overall_score")
    sleep_score = _garmin_first_float(data, ["sleep_score", "sleepScore", "score"]) or overall_score
    sleep_latency = _garmin_first_float(
        data,
        [
            "sleepLatencyInSeconds",
            "sleepLatencySeconds",
            "timeToFallAsleepSeconds",
            "sleep_latency",
            "sleepLatency",
            "timeToFallAsleep",
        ],
    )
    result = {
        "overall_score": overall_score,
        "sleep_score": sleep_score,
        "bedtime": _garmin_first_datetime(
            data,
            [
                "bedtime",
                "bedTime",
                "sleepStartTimestampGMT",
                "sleepStartTimeGMT",
                "sleepStartTimestampLocal",
                "sleepStartTimeLocal",
                "sleep_start_timestamp_gmt",
                "sleep_start_timestamp_local",
            ],
        ),
        "wake_time": _garmin_first_datetime(
            data,
            [
                "wake_time",
                "wakeTime",
                "sleepEndTimestampGMT",
                "sleepEndTimeGMT",
                "sleepEndTimestampLocal",
                "sleepEndTimeLocal",
                "sleep_end_timestamp_gmt",
                "sleep_end_timestamp_local",
            ],
        ),
        "sleep_efficiency": _garmin_first_float(data, ["sleep_efficiency", "sleepEfficiency", "efficiency"]),
        "sleep_latency": sleep_latency,
        "wake_episodes": _garmin_first_int(
            data,
            ["wake_episodes", "wakeEpisodes", "numberOfWakeEvents", "awake_count", "awakeCount"],
        ),
        "average_heart_rate": _garmin_first_float(
            data,
            [
                "average_heart_rate",
                "averageHeartRate",
                "avgHeartRate",
                "average_sp_o2_hr_sleep",
                "averageSpO2HrSleep",
                "averageSpO2HRSleep",
            ],
        ),
        "lowest_heart_rate": _garmin_first_float(data, ["lowest_heart_rate", "lowestHeartRate", "minHeartRate"]),
        "highest_heart_rate": _garmin_first_float(data, ["highest_heart_rate", "highestHeartRate", "maxHeartRate"]),
        "heart_rate_variability": _garmin_first_float(
            data,
            ["heart_rate_variability", "heartRateVariability", "averageHrv", "average_hrv"],
        ),
        "average_spo2": _garmin_first_float(
            data,
            [
                "average_spo2",
                "averageSpo2",
                "avgSpo2",
                "average_sp_o2_value",
                "averageSpo2Value",
                "averageSpO2Value",
                "avgSleepSpO2",
            ],
        ),
        "lowest_spo2": _garmin_first_float(
            data,
            [
                "lowest_spo2",
                "lowestSpo2",
                "minSpo2",
                "lowest_sp_o2_value",
                "lowestSpo2Value",
                "lowestSpO2Value",
                "lowestSpO2",
            ],
        ),
        "average_respiration_rate": _garmin_first_float(
            data,
            [
                "average_respiration_rate",
                "averageRespirationRate",
                "averageRespiration",
                "avgRespirationRate",
                "average_respiration_value",
                "averageRespirationValue",
            ],
        ),
        "stress_score": _garmin_first_float(data, ["stress_score", "stressScore", "avg_sleep_stress", "avgSleepStress"]),
        "recovery_score": _garmin_first_float(data, ["recovery_score", "recoveryScore"]),
        "movement_score": _garmin_first_float(data, ["movement_score", "movementScore"]),
        "restless_moments": _garmin_first_int(data, ["restless_moments", "restlessMoments", "restlessMomentCount"]),
        "deep_sleep_percent": _garmin_first_float(data, ["deep_sleep_percent", "deepSleepPercent", "deepSleepPercentage"])
        or nested_scores.get("deep_sleep_percent"),
        "light_sleep_percent": _garmin_first_float(data, ["light_sleep_percent", "lightSleepPercent", "lightSleepPercentage"])
        or nested_scores.get("light_sleep_percent"),
        "rem_sleep_percent": _garmin_first_float(data, ["rem_sleep_percent", "remSleepPercent", "remSleepPercentage"])
        or nested_scores.get("rem_sleep_percent"),
        "awake_percent": _garmin_first_float(data, ["awake_percent", "awakePercent", "awakePercentage"]),
        "sleep_quality": _garmin_first_value(data, ["sleep_quality", "sleepQuality"]) or _garmin_sleep_quality(overall_score, sleep_score),
        "device_name": _garmin_first_value(data, ["device_name", "deviceName"]),
        "detailed_sleep_data": _garmin_to_serializable(data),
    }

    sleep_seconds = _garmin_first_float(data, ["sleep_time_seconds", "sleepTimeSeconds"])
    awake_seconds = _garmin_first_float(data, ["awake_sleep_seconds", "awakeSleepSeconds"])
    if result["sleep_efficiency"] is None and sleep_seconds is not None and awake_seconds is not None:
        time_in_bed = sleep_seconds + awake_seconds
        if time_in_bed > 0:
            result["sleep_efficiency"] = round(sleep_seconds / time_in_bed * 100.0, 1)

    if result["overall_score"] is None and nested_scores.get("overall_score") is not None:
        result["overall_score"] = nested_scores["overall_score"]

    return result


class GarminClient:
    """Garmin Connect-klient basert på python-garminconnect.

    All innlogging og token-fornyelse går via `GarminAuthManager` (garminconnect).
    garth brukes ikke for auth; en eksisterende garth-token behandles kun som en
    midlertidig legacy fallback (se GarminAuthManager).
    """

    _instance = None
    _lock = asyncio.Lock()

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super(GarminClient, cls).__new__(cls)
        return cls._instance

    def __init__(self, email: str, password: str, token_dir: str):
        self.email = email
        self.password = password
        self.token_dir = Path(token_dir)
        self.client_id = str(uuid.uuid4())
        self._initialized = False
        self._response_cache: OrderedDict[tuple[Any, ...], Any] = OrderedDict()
        self._response_cache_limit = 48
        self.notifier = build_notifier_from_settings(settings)
        self.auth = GarminAuthManager(
            email=email,
            password=password,
            token_dir=str(token_dir),
            token_file=getattr(settings, "GARMIN_TOKEN_FILE", None),
            notifier=self.notifier,
            is_cn=getattr(settings, "GARMIN_IS_CN", False),
        )
        logger.info(
            f"GarminClient instance {self.client_id} __init__. Token directory: {self.token_dir}. "
            "Auth-backend: python-garminconnect."
        )

    async def initialize_or_raise(self) -> bool:
        """Aktivitetssynk må skille innloggingsfeil fra nettverksfeil og 429."""
        self._initialized = False
        await asyncio.to_thread(self.auth.authenticate)
        self._initialized = True
        return True

    async def initialize(self) -> bool:
        """Initialiserer Garmin-klienten via garminconnect.

        Bruker lagret token/session når den finnes, ellers full innlogging.
        Ved MFA/401/endret pålogging feiler vi kontrollert (returnerer False),
        og GarminAuthManager varsler i Telegram at re-innlogging kreves.
        """
        logger.info(
            f"GarminClient instance {self.client_id} initialize. Initialiserer Garmin Client for {self.email}..."
        )
        try:
            await self.initialize_or_raise()
            logger.info("Garmin-klient initialisert (garminconnect).")
            return True
        except GarminMFARequiredError as exc:
            logger.error("Garmin krever MFA – kontrollert stopp: %s", exc)
            self._initialized = False
            return False
        except GarminReauthRequiredError as exc:
            logger.error("Garmin krever ny innlogging – kontrollert stopp: %s", exc)
            self._initialized = False
            return False
        except GarminRateLimitError as exc:
            logger.error("Garmin rate limit ved innlogging: %s", exc)
            self._initialized = False
            return False
        except Exception as exc:
            logger.error(f"Uventet feil ved Garmin-innlogging: {exc}")
            logger.error(traceback.format_exc())
            self._initialized = False
            return False

    def is_authenticated(self) -> bool:
        """Sjekker om klienten har en gyldig (innlogget) session."""
        return self.auth.is_authenticated

    # ------------------------------------------------------------------ #
    #  Transport-hjelpere (auto-refresh + typede unntak)                 #
    # ------------------------------------------------------------------ #

    def _cache_key(self, path: str, params: Optional[Dict[str, Any]] = None) -> tuple[Any, ...]:
        frozen_params = tuple(sorted((params or {}).items()))
        return (path, frozen_params)

    def _remember_response(self, key: tuple[Any, ...], value: Any) -> Any:
        self._response_cache[key] = value
        self._response_cache.move_to_end(key)
        while len(self._response_cache) > self._response_cache_limit:
            self._response_cache.popitem(last=False)
        return value

    async def _connect_api(
        self,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        *,
        cache: bool = False,
    ) -> Any:
        """GET mot Garmin connectapi. Fornyer token før kall ved behov."""
        key = self._cache_key(path, params)
        if cache and key in self._response_cache:
            self._response_cache.move_to_end(key)
            return self._response_cache[key]
        if params is not None:
            data = await asyncio.to_thread(self.auth.connectapi, path, params=params)
        else:
            data = await asyncio.to_thread(self.auth.connectapi, path)
        if cache:
            self._remember_response(key, data)
        return data

    async def _download(self, path: str) -> bytes:
        """Nedlasting (FIT-fil) via garminconnect med auto-refresh."""
        return await asyncio.to_thread(self.auth.download, path)

    def _username(self) -> Optional[str]:
        """Garmin display_name (tilsvarer garth client.username)."""
        return self.auth.display_name

    async def _activity_page(self, params: dict[str, str]) -> Any:
        for attempt in range(ACTIVITY_PAGE_ATTEMPTS):
            try:
                return await self._connect_api(ACTIVITY_LIST_PATH, params=params)
            except Exception as exc:
                category, retry, delay = classify_activity_error(exc)
                if not retry or attempt + 1 == ACTIVITY_PAGE_ATTEMPTS or delay > MAX_RETRY_WAIT_SECONDS:
                    raise
                wait = max(delay, 2**attempt + random.uniform(0.0, 0.5))
                logger.warning("%s: prøver samme Garmin-side igjen om %.2fs", category.value, wait)
                await asyncio.sleep(wait)

    async def get_activities(self, start_date: datetime, end_date: datetime) -> List[Dict[str, Any]]:
        """Hent hele datointervallet eller kast. Bare en tom liste bekrefter slutten.

        Garmin bruker offset i rå rader, ikke unike ID-er. En kort side er
        ikke bevis på at alle økter er lest. Ved overlapp vinner siste rad.
        """
        if not self.is_authenticated():
            raise GarminReauthRequiredError("Ikke autentisert mot Garmin")
        if start_date.date() > end_date.date():
            raise ValueError("Startdato etter sluttdato")
        by_id: dict[str, dict] = {}
        offset = 0
        for _ in range(MAX_ACTIVITY_PAGES):
            page = await self._activity_page({
                "startDate": start_date.date().isoformat(),
                "endDate": end_date.date().isoformat(),
                "start": str(offset),
                "limit": str(ACTIVITY_PAGE_SIZE),
            })
            if not isinstance(page, list):
                raise GarminActivityResponseError("Forventet en liste fra Garmin")
            if not page:
                return list(by_id.values())
            previous_count = len(by_id)
            for row in page:
                if not isinstance(row, dict):
                    raise GarminActivityResponseError("Ugyldig Garmin-aktivitetsrad")
                by_id[garmin_activity_id(row)] = row
            if len(by_id) == previous_count:
                raise GarminActivityPaginationError("Garmin returnerte en side uten nye ID-er")
            offset += len(page)
        raise GarminActivityPaginationError("Overskred maksimalt antall Garmin-sider")

    async def get_activity_details(self, activity_id: str) -> Optional[bytes]:
        """Henter detaljerte data (FIT-fil) for en aktivitet."""
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente aktivitetsdetaljer.")
            return None

        try:
            logger.info(f"Henter detaljer for aktivitet {activity_id}")

            fit_data = await self._download(
                f"/download-service/files/activity/{activity_id}"
            )

            if isinstance(fit_data, bytes):
                logger.info(f"Hentet FIT-data for aktivitet {activity_id} ({len(fit_data)} bytes)")
                return fit_data
            else:
                logger.warning(f"Uventet respons ved henting av FIT-data for aktivitet {activity_id}")
                return None

        except GarminReauthRequiredError:
            raise
        except GarminNotFoundError:
            logger.info(f"Ingen FIT-data funnet for aktivitet {activity_id}")
            return None
        except (GarminRateLimitError, GarminApiError) as e:
            logger.error(f"API-feil ved henting av FIT-data for aktivitet {activity_id}: {e}")
            return None
        except Exception as e:
            logger.error(f"Feil ved henting av FIT-data for aktivitet {activity_id}: {e}")
            logger.error(traceback.format_exc())
            return None

    async def get_hrv_data_alternative(self, date: datetime) -> Optional[Dict[str, Any]]:
        """Bakoverkompatibel wrapper rundt fetch_hrv_live."""
        live_result = await self.fetch_hrv_live(date)
        return live_result.data

    @staticmethod
    def _map_hrv_summary(summary: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """Mapper Garmin sitt camelCase hrvSummary til normalisert (snake_case) payload."""
        if not isinstance(summary, dict):
            return None
        last_night_avg = summary.get("lastNightAvg", summary.get("last_night_avg"))
        if not last_night_avg:
            return None
        baseline = summary.get("baseline") or {}
        if not isinstance(baseline, dict):
            baseline = {}
        return {
            "hrv_summary": {
                "last_night_avg": last_night_avg,
                "last_night_5_min_high": summary.get(
                    "lastNight5MinHigh", summary.get("last_night_5_min_high")
                ),
                "weekly_avg": summary.get("weeklyAvg", summary.get("weekly_avg")),
                "status": summary.get("status"),
                "baseline_low_upper": baseline.get("lowUpper", baseline.get("low_upper")),
                "baseline_balanced_lower": baseline.get(
                    "balancedLow", baseline.get("balanced_low", baseline.get("balanced_lower"))
                ),
                "baseline_balanced_upper": baseline.get(
                    "balancedUpper", baseline.get("balanced_upper")
                ),
            }
        }

    async def fetch_hrv_live(self, date: datetime) -> HrvLiveResult:
        """Henter HRV direkte fra Garmin med eksplisitt live-status.

        Bruker garminconnect-endepunktet /hrv-service/hrv/{dato} som returnerer
        hrvSummary (camelCase). Faller tilbake til eldre endepunkter ved behov.
        """
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente HRV-data.")
            return HrvLiveResult(
                data=None,
                live_status="not_authenticated",
                message="Garmin-klienten er ikke autentisert.",
            )

        date_str = date.strftime("%Y-%m-%d")
        logger.debug(f"Henter live HRV-data for {date_str}")

        try:
            raw_hrv = await self._connect_api(f"/hrv-service/hrv/{date_str}", cache=True)
        except GarminReauthRequiredError:
            raise
        except GarminNotFoundError:
            return HrvLiveResult(
                data=None,
                live_status="not_found",
                message=f"Ingen live HRV hos Garmin for {date_str}.",
            )
        except (GarminRateLimitError, GarminApiError) as api_error:
            logger.error(f"HTTP-feil ved henting av HRV-data for {date_str}: {api_error}")
            return HrvLiveResult(data=None, live_status="error", message=str(api_error))
        except Exception as exc:
            logger.error(f"En uventet feil oppstod under henting av HRV-data for {date_str}: {exc}")
            logger.error(traceback.format_exc())
            return HrvLiveResult(data=None, live_status="error", message=str(exc))

        if raw_hrv in (None, {}, []):
            return HrvLiveResult(
                data=None,
                live_status="empty",
                message=f"Tomt HRV-svar fra Garmin for {date_str}.",
            )

        summary = None
        if isinstance(raw_hrv, dict):
            summary = raw_hrv.get("hrvSummary") or raw_hrv.get("hrv_summary")
        payload = self._map_hrv_summary(summary)
        if payload:
            normalized = normalize_garmin_hrv_raw(payload, HRVData.model_validate)
            if normalized:
                logger.debug(f"Validerte live HRV-data for {date_str}")
                return HrvLiveResult(data=normalized, live_status="ok")

        # Fallback: prøv å normalisere råstruktur direkte (eldre formater)
        normalized = normalize_garmin_hrv_raw(raw_hrv, HRVData.model_validate)
        if normalized:
            return HrvLiveResult(data=normalized, live_status="ok")

        return HrvLiveResult(
            data=None,
            live_status="empty",
            message=f"Garmin returnerte HRV uten brukbar last_night_avg for {date_str}.",
        )

    async def get_hrv_raw(self, date: datetime) -> Optional[Dict[str, Any]]:
        """Returner hele HRV-responsen, inkludert hrvReadings."""
        if not self.is_authenticated():
            return None
        date_str = date.strftime("%Y-%m-%d")
        try:
            raw_hrv = await self._connect_api(f"/hrv-service/hrv/{date_str}", cache=True)
        except GarminNotFoundError:
            return None
        return raw_hrv if isinstance(raw_hrv, dict) else None

    async def get_hrv_data(self, date: datetime) -> Optional[Dict[str, Any]]:
        """Henter HRV-data for en spesifikk dato."""
        live_result = await self.fetch_hrv_live(date)
        return live_result.data

    async def get_resting_heart_rate_data(
        self, target_date: date | datetime | str
    ) -> Optional[Dict[str, Any]]:
        """Henter hvilepuls fra Garmin dailyHeartRate-endepunktet."""
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente hvilepuls.")
            return None

        if isinstance(target_date, datetime):
            date_str = target_date.strftime("%Y-%m-%d")
        elif isinstance(target_date, date):
            date_str = target_date.strftime("%Y-%m-%d")
        else:
            date_str = str(target_date)

        try:
            logger.info(f"Henter hvilepuls for {date_str}")
            data = await self.get_daily_heart_rate_raw(date_str)
            if not isinstance(data, dict):
                logger.info(f"Uventet hvilepuls-respons for {date_str}: {type(data).__name__}")
                return None

            resting = data.get("restingHeartRate")
            if resting is None:
                logger.info(f"Ingen hvilepulsverdi tilgjengelig for {date_str}")
                return None

            return {
                "date": date_str,
                "resting_heart_rate": resting,
                "min_heart_rate": data.get("minHeartRate"),
                "max_heart_rate": data.get("maxHeartRate"),
                "last_seven_days_avg_resting_heart_rate": data.get("lastSevenDaysAvgRestingHeartRate"),
                "measurement_method": "automatic",
            }
        except GarminReauthRequiredError:
            raise
        except GarminNotFoundError:
            logger.info(f"Ingen hvilepulsdata funnet for {date_str}")
            return None
        except (GarminRateLimitError, GarminApiError) as e:
            logger.error(f"API-feil ved henting av hvilepuls for {date_str}: {e}")
            return None
        except Exception as e:
            logger.error(f"Feil ved henting av hvilepuls for {date_str}: {e}")
            logger.error(traceback.format_exc())
            return None

    async def get_daily_heart_rate_raw(self, target_date: date | datetime | str) -> Optional[Dict[str, Any]]:
        """Returner dailyHeartRate-responsen uten å forkaste heartRateValues."""
        if not self.is_authenticated():
            return None
        if isinstance(target_date, datetime):
            date_str = target_date.strftime("%Y-%m-%d")
        elif isinstance(target_date, date):
            date_str = target_date.strftime("%Y-%m-%d")
        else:
            date_str = str(target_date)
        try:
            data = await self._connect_api(
                f"/wellness-service/wellness/dailyHeartRate/{self._username()}",
                params={"date": date_str},
                cache=True,
            )
            return data if isinstance(data, dict) else None
        except GarminNotFoundError:
            return None

    async def get_sleep_data_raw(self, date: datetime) -> Optional[Dict[str, Any]]:
        """Returner detaljert dailySleepData uten tidlig aggregat-retur."""
        if not self.is_authenticated():
            return None
        date_str = date.strftime("%Y-%m-%d")
        username = self._username()
        try:
            data = await self._connect_api(
                f"/wellness-service/wellness/dailySleepData/{username}",
                params={"date": date_str, "nonSleepBufferMinutes": 60},
                cache=True,
            )
            return data if isinstance(data, dict) else None
        except GarminNotFoundError:
            return None

    async def get_user_summary_raw(self, date_str: str) -> Optional[Dict[str, Any]]:
        if not self.is_authenticated():
            return None
        try:
            data = await self._connect_api(
                f"/usersummary-service/usersummary/daily/{self._username()}",
                params={"calendarDate": date_str},
                cache=True,
            )
            return data if isinstance(data, dict) else None
        except GarminNotFoundError:
            return None

    async def get_steps_chart_raw(self, date_str: str) -> Any:
        if not self.is_authenticated():
            return None
        try:
            return await self._connect_api(
                f"/wellness-service/wellness/dailySummaryChart/{self._username()}",
                params={"date": date_str},
            )
        except GarminNotFoundError:
            return None

    async def get_intensity_minutes_raw(self, date_str: str) -> Optional[Dict[str, Any]]:
        if not self.is_authenticated():
            return None
        try:
            data = await self._connect_api(f"/wellness-service/wellness/daily/im/{date_str}")
            return data if isinstance(data, dict) else None
        except GarminNotFoundError:
            return None

    async def get_respiration_raw(self, date_str: str) -> Optional[Dict[str, Any]]:
        if not self.is_authenticated():
            return None
        try:
            data = await self._connect_api(f"/wellness-service/wellness/daily/respiration/{date_str}")
            return data if isinstance(data, dict) else None
        except GarminNotFoundError:
            return None

    async def get_spo2_raw(self, date_str: str) -> Optional[Dict[str, Any]]:
        if not self.is_authenticated():
            return None
        try:
            data = await self._connect_api(f"/wellness-service/wellness/daily/spo2/{date_str}")
            return data if isinstance(data, dict) else None
        except GarminNotFoundError:
            return None

    async def get_activity_epoc_data(self, activity_id: str) -> Optional[Dict[str, Any]]:
        """Henter EPOC (Exercise Post Oxygen Consumption) data for en aktivitet."""
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente EPOC-data.")
            return None

        try:
            logger.info(f"Henter EPOC data for aktivitet {activity_id}")

            activity_data = await self._connect_api(
                f"/activity-service/activity/{activity_id}"
            )

            if isinstance(activity_data, dict) and 'summaryDTO' in activity_data:
                summary = activity_data['summaryDTO']

                epoc_data = {
                    "activity_training_load": extract_garmin_training_load(summary),
                    "epoc": extract_explicit_epoc(summary),
                    "training_effect": summary.get('trainingEffect'),
                    "aerobic_training_effect": extract_aerobic_training_effect(
                        summary, allow_summary_training_effect=True
                    ),
                    "anaerobic_training_effect": extract_anaerobic_training_effect(summary),
                    "training_effect_label": summary.get('trainingEffectLabel'),
                    "aerobic_te_message": summary.get('aerobicTrainingEffectMessage'),
                    "anaerobic_te_message": summary.get('anaerobicTrainingEffectMessage'),
                    "elevation_gain": summary.get('elevationGain') or summary.get('totalElevationGain'),
                    "elevation_loss": summary.get('elevationLoss') or summary.get('totalElevationLoss')
                }

                logger.info(f"Hentet EPOC data for aktivitet {activity_id}: "
                           f"Training Load={epoc_data['activity_training_load']}, "
                           f"Elevation Gain={epoc_data['elevation_gain']}")

                return epoc_data
            else:
                logger.warning(f"Uventet respons fra activity-service for aktivitet {activity_id}")
                return None

        except GarminReauthRequiredError:
            raise
        except GarminNotFoundError:
            logger.info(f"Ingen EPOC data funnet for aktivitet {activity_id}")
            return None
        except (GarminRateLimitError, GarminApiError) as e:
            logger.error(f"API-feil ved henting av EPOC data for aktivitet {activity_id}: {e}")
            return None
        except Exception as e:
            logger.error(f"Feil ved henting av EPOC data for aktivitet {activity_id}: {e}")
            logger.error(traceback.format_exc())
            return None

    async def get_activity_training_effect(self, activity_id: str) -> Optional[Dict[str, Any]]:
        """Henter Training Effect data for en spesifikk aktivitet fra activity-service."""
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente Training Effect data.")
            return None

        try:
            logger.info(f"Henter Training Effect data for aktivitet {activity_id}")

            activity_data = await self._connect_api(
                f"/activity-service/activity/{activity_id}"
            )

            if isinstance(activity_data, dict) and 'summaryDTO' in activity_data:
                summary = activity_data['summaryDTO']

                training_effect_data = {
                    # Garmin: 'aerobicTrainingEffect' er aerob TE. Generisk trainingEffect brukes ikke.
                    "aerobic_training_effect": extract_aerobic_training_effect(
                        summary, allow_summary_training_effect=True
                    ),
                    "anaerobic_training_effect": extract_anaerobic_training_effect(summary),
                    "aerobic_te_message": summary.get('aerobicTrainingEffectMessage'),
                    "anaerobic_te_message": summary.get('anaerobicTrainingEffectMessage'),
                    "training_effect_label": summary.get('trainingEffectLabel'),
                    "training_load": extract_garmin_training_load(summary),
                    "epoc": extract_explicit_epoc(summary),
                }

                logger.info(
                    "Hentet Training Effect for aktivitet %s: aerob_present=%s anaerobic_present=%s",
                    activity_id,
                    training_effect_data["aerobic_training_effect"] is not None,
                    training_effect_data["anaerobic_training_effect"] is not None,
                )

                return training_effect_data
            else:
                logger.warning(f"Uventet respons fra activity-service for aktivitet {activity_id}")
                return None

        except GarminReauthRequiredError:
            raise
        except GarminNotFoundError:
            logger.info(f"Ingen detaljerte data funnet for aktivitet {activity_id}")
            return None
        except (GarminRateLimitError, GarminApiError) as e:
            logger.error(f"API-feil ved henting av Training Effect for aktivitet {activity_id}: {e}")
            return None
        except Exception as e:
            logger.error(f"Feil ved henting av Training Effect for aktivitet {activity_id}: {e}")
            logger.error(traceback.format_exc())
            return None

    @staticmethod
    def _extract_grade_adjusted_speed_mps(activity_data: Dict[str, Any], summary: Dict[str, Any]) -> Optional[float]:
        """Hent avgGradeAdjustedSpeed fra summaryDTO, rot-nivå eller alternative Garmin-nøkler."""
        candidate_keys = (
            "avgGradeAdjustedSpeed",
            "averageGradeAdjustedSpeed",
            "gradeAdjustedSpeed",
            "avgGradeAdjustedSpeedMps",
        )
        for source in (summary, activity_data):
            if not isinstance(source, dict):
                continue
            for key in candidate_keys:
                value = source.get(key)
                if value is not None:
                    try:
                        numeric = float(value)
                    except (TypeError, ValueError):
                        continue
                    if numeric > 0:
                        return numeric
        return None

    @staticmethod
    def _extract_activity_recovery_time_minutes(
        activity_data: Dict[str, Any],
        summary: Dict[str, Any],
    ) -> Optional[int]:
        """
        Hent anbefalt recovery time fra activity-service (minutter).

        Garmin bruker varierende nøkler; feltet finnes sjelden i activitylist.
        """
        candidate_keys = (
            "recoveryTime",
            "timeToRecover",
            "recommendedRecoveryTime",
            "postActivityRecoveryTime",
        )
        for source in (summary, activity_data):
            if not isinstance(source, dict):
                continue
            for key in candidate_keys:
                value = source.get(key)
                if value is None:
                    continue
                try:
                    minutes = int(round(float(value)))
                except (TypeError, ValueError):
                    continue
                if minutes > 0:
                    return minutes
        return None

    def _extract_activity_summary_metrics(self, activity_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Normaliserer nyttige summaryDTO-felter fra activity-service."""
        if not isinstance(activity_data, dict):
            return None
        summary = activity_data.get("summaryDTO")
        if not isinstance(summary, dict):
            return None

        summary_fields = extract_activity_summary_fields(summary)

        return {
            "vo2_max": summary.get("vO2MaxValue"),
            "vo2_max_precise": summary.get("vO2MaxPreciseValue"),
            "average_heart_rate": summary.get("averageHR"),
            "max_heart_rate": summary.get("maxHR"),
            "min_heart_rate": summary.get("minHR"),
            "average_moving_speed": summary.get("averageMovingSpeed"),
            "avg_grade_adjusted_speed": self._extract_grade_adjusted_speed_mps(activity_data, summary),
            "ground_contact_time": summary.get("groundContactTime"),
            "stride_length": summary.get("strideLength"),
            "vertical_oscillation": summary.get("verticalOscillation"),
            "vertical_ratio": summary.get("verticalRatio"),
            "begin_potential_stamina": summary.get("beginPotentialStamina"),
            "end_potential_stamina": summary.get("endPotentialStamina"),
            "min_available_stamina": summary.get("minAvailableStamina"),
            "recovery_time": self._extract_activity_recovery_time_minutes(activity_data, summary),
            "activity_body_battery_delta": summary.get("differenceBodyBattery"),
            "training_load": extract_garmin_training_load(summary),
            "epoc": extract_explicit_epoc(summary),
            "aerobic_training_effect": extract_aerobic_training_effect(
                summary, allow_summary_training_effect=True
            ),
            "anaerobic_training_effect": extract_anaerobic_training_effect(summary),
            "generic_training_effect": parse_training_effect(summary.get("trainingEffect")),
            "training_effect_label": summary.get("trainingEffectLabel"),
            "aerobic_training_effect_message": summary.get("aerobicTrainingEffectMessage"),
            "anaerobic_training_effect_message": summary.get("anaerobicTrainingEffectMessage"),
            "elevation_gain": summary.get("elevationGain") or summary.get("totalElevationGain"),
            "elevation_loss": summary.get("elevationLoss") or summary.get("totalElevationLoss"),
            "total_steps": summary_fields["total_steps"],
            "max_running_cadence": summary_fields["max_running_cadence"],
            **summary_fields,
        }

    async def get_activity_summary_metrics(self, activity_id: str) -> Optional[Dict[str, Any]]:
        """Henter utvidede aktivitetsfelter fra Garmin activity-service."""
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente activity summary metrics.")
            return None

        try:
            activity_data = await self._connect_api(
                f"/activity-service/activity/{activity_id}",
            )
            metrics = self._extract_activity_summary_metrics(activity_data)
            if metrics:
                logger.info(f"Hentet utvidede activity summary metrics for {activity_id}")
            return metrics
        except GarminReauthRequiredError:
            raise
        except GarminNotFoundError:
            logger.info(f"Ingen activity summary metrics funnet for aktivitet {activity_id}")
            return None
        except (GarminRateLimitError, GarminApiError) as e:
            logger.error(f"API-feil ved henting av activity summary metrics for {activity_id}: {e}")
            return None
        except Exception as e:
            logger.error(f"Feil ved henting av activity summary metrics for {activity_id}: {e}")
            logger.error(traceback.format_exc())
            return None

    def _first_primary_map_value(self, data: Optional[Dict[str, Any]], map_key: str) -> Optional[Dict[str, Any]]:
        if not isinstance(data, dict):
            return None
        value_map = data.get(map_key)
        if not isinstance(value_map, dict):
            return None
        fallback = None
        for value in value_map.values():
            if isinstance(value, dict):
                if fallback is None:
                    fallback = value
                if value.get("primaryTrainingDevice"):
                    return value
        return fallback

    def _extract_daily_garmin_performance_metrics(
        self,
        date_str: str,
        maxmet: Optional[Dict[str, Any]],
        load_balance: Optional[Dict[str, Any]],
        training_status: Optional[Dict[str, Any]],
        endurance_score: Optional[Dict[str, Any]],
        hill_score: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        generic = maxmet.get("generic", {}) if isinstance(maxmet, dict) else {}
        heat_altitude = maxmet.get("heatAltitudeAcclimation", {}) if isinstance(maxmet, dict) else {}
        load = self._first_primary_map_value(load_balance, "metricsTrainingLoadBalanceDTOMap") or {}
        status = dict(self._first_primary_map_value(training_status, "latestTrainingStatusData") or {})
        acute_load = status.pop("acuteTrainingLoadDTO", None) if isinstance(status, dict) else None
        if isinstance(acute_load, dict):
            status = {**status, **acute_load}

        return {
            "date": date_str,
            "vo2_max": generic.get("vo2MaxValue"),
            "vo2_max_precise": generic.get("vo2MaxPreciseValue"),
            "fitness_age": generic.get("fitnessAge"),
            "max_met_category": generic.get("maxMetCategory"),
            "altitude_acclimation": heat_altitude.get("altitudeAcclimation"),
            "previous_altitude_acclimation": heat_altitude.get("previousAltitudeAcclimation"),
            "heat_acclimation_percentage": heat_altitude.get("heatAcclimationPercentage"),
            "previous_heat_acclimation_percentage": heat_altitude.get("previousHeatAcclimationPercentage"),
            "current_altitude": heat_altitude.get("currentAltitude"),
            "heat_trend": heat_altitude.get("heatTrend"),
            "altitude_trend": heat_altitude.get("altitudeTrend"),
            "monthly_load_aerobic_low": load.get("monthlyLoadAerobicLow"),
            "monthly_load_aerobic_high": load.get("monthlyLoadAerobicHigh"),
            "monthly_load_anaerobic": load.get("monthlyLoadAnaerobic"),
            "monthly_load_aerobic_low_target_min": load.get("monthlyLoadAerobicLowTargetMin"),
            "monthly_load_aerobic_low_target_max": load.get("monthlyLoadAerobicLowTargetMax"),
            "monthly_load_aerobic_high_target_min": load.get("monthlyLoadAerobicHighTargetMin"),
            "monthly_load_aerobic_high_target_max": load.get("monthlyLoadAerobicHighTargetMax"),
            "monthly_load_anaerobic_target_min": load.get("monthlyLoadAnaerobicTargetMin"),
            "monthly_load_anaerobic_target_max": load.get("monthlyLoadAnaerobicTargetMax"),
            "training_balance_feedback_phrase": load.get("trainingBalanceFeedbackPhrase"),
            "training_status": status.get("trainingStatus"),
            "training_status_feedback_phrase": status.get("trainingStatusFeedbackPhrase"),
            "sport": status.get("sport"),
            "sub_sport": status.get("subSport"),
            "fitness_trend": status.get("fitnessTrend"),
            "fitness_trend_sport": status.get("fitnessTrendSport"),
            "acwr_percent": status.get("acwrPercent"),
            "acwr_status": status.get("acwrStatus"),
            "acwr_status_feedback": status.get("acwrStatusFeedback"),
            "daily_training_load_acute": status.get("dailyTrainingLoadAcute"),
            "daily_training_load_chronic": status.get("dailyTrainingLoadChronic"),
            "daily_acute_chronic_workload_ratio": status.get("dailyAcuteChronicWorkloadRatio"),
            "load_tunnel_min": status.get("loadTunnelMin"),
            "load_tunnel_max": status.get("loadTunnelMax"),
            "endurance_score": endurance_score.get("overallScore") if isinstance(endurance_score, dict) else None,
            "endurance_classification": endurance_score.get("classification") if isinstance(endurance_score, dict) else None,
            "hill_score": hill_score.get("overallScore") if isinstance(hill_score, dict) else None,
            "hill_endurance_score": hill_score.get("enduranceScore") if isinstance(hill_score, dict) else None,
            "hill_strength_score": hill_score.get("strengthScore") if isinstance(hill_score, dict) else None,
            "raw_maxmet": maxmet,
            "raw_training_load_balance": load_balance,
            "raw_training_status": training_status,
            "raw_endurance_score": endurance_score,
            "raw_hill_score": hill_score,
        }

    async def get_daily_garmin_performance_metrics(self, target_date: date | datetime | str) -> Dict[str, Any]:
        """Henter dagsbaserte Garmin performance-metrikker."""
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente Garmin performance metrics.")
            return {}

        if isinstance(target_date, datetime):
            date_str = target_date.strftime("%Y-%m-%d")
        elif isinstance(target_date, date):
            date_str = target_date.strftime("%Y-%m-%d")
        else:
            date_str = str(target_date)

        failed_sources: list[str] = []

        async def _fetch(name: str, endpoint: str, params: Optional[Dict[str, Any]] = None):
            try:
                data = await self._connect_api(endpoint, params=params)
                return name, data
            except GarminReauthRequiredError:
                raise
            except GarminNotFoundError:
                logger.info(f"Ingen Garmin performance-data fra {endpoint} for {date_str}")
                return name, None
            except Exception as exc:
                logger.warning(f"Kunne ikke hente {endpoint} for {date_str}: {exc}")
                failed_sources.append(name)
                return name, None

        results = await asyncio.gather(
            _fetch("maxmet", f"/metrics-service/metrics/maxmet/latest/{date_str}"),
            _fetch("load_balance", f"/metrics-service/metrics/trainingloadbalance/latest/{date_str}"),
            _fetch("training_status", f"/metrics-service/metrics/trainingstatus/daily/{date_str}"),
            _fetch("endurance_score", "/metrics-service/metrics/endurancescore", {"calendarDate": date_str}),
            _fetch("hill_score", "/metrics-service/metrics/hillscore", {"calendarDate": date_str}),
        )
        data = {name: value for name, value in results}
        metrics = self._extract_daily_garmin_performance_metrics(
            date_str,
            data.get("maxmet"),
            data.get("load_balance"),
            data.get("training_status"),
            data.get("endurance_score"),
            data.get("hill_score"),
        )
        if failed_sources:
            metrics["_incomplete"] = failed_sources
        return metrics

    async def get_training_status(self) -> Optional[Dict[str, Any]]:
        """Henter treningstatus fra Garmin Connect."""
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente treningstatus.")
            return None

        try:
            logger.info("Henter treningstatus...")

            stats_data = await self._connect_api(
                "/userstats-service/stats"
            )

            if isinstance(stats_data, dict):
                logger.info(f"Hentet treningstatus-data med {len(stats_data)} nøkler")
                return stats_data
            else:
                logger.warning(f"Uventet data-type: {type(stats_data)}")
                return None

        except GarminReauthRequiredError:
            raise
        except GarminNotFoundError:
            logger.info("Ingen treningstatus-data funnet (404)")
            return None
        except (GarminRateLimitError, GarminApiError) as e:
            logger.error(f"API-feil ved henting av treningstatus: {e}")
            return None
        except Exception as e:
            logger.error(f"Feil ved henting av treningstatus: {e}", exc_info=True)
            return None

    async def get_body_battery_data(self, date) -> Optional[Dict[str, Any]]:
        """Henter body battery data for en spesifikk dato."""
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente body battery data.")
            return None

        try:
            if hasattr(date, 'date'):
                date_str = date.date().strftime("%Y-%m-%d")
            else:
                date_str = date.strftime("%Y-%m-%d")
            logger.info(f"Henter body battery data for {date_str}")

            # garminconnect-endepunkt: offisiell charged/drained + intradag-tidsserie
            data_list = await self._connect_api(
                "/wellness-service/wellness/bodyBattery/reports/daily",
                params={"startDate": date_str, "endDate": date_str},
            )
            day = None
            if isinstance(data_list, list) and data_list:
                day = data_list[0]
            elif isinstance(data_list, dict):
                day = data_list
            if not isinstance(day, dict):
                logger.info(f"Ingen body battery data funnet for {date_str}")
                return None

            raw_arr = day.get("bodyBatteryValuesArray") or []
            # Normaliser til [ts, status, value, x] slik resten av koden forventer
            values_array = [
                [entry[0], "MEASURED", entry[1], 0]
                for entry in raw_arr
                if isinstance(entry, (list, tuple)) and len(entry) >= 2 and isinstance(entry[1], (int, float))
            ]
            values = [entry[2] for entry in values_array]

            charged = day.get("charged")
            drained = day.get("drained")
            if charged is None and drained is None and not values_array:
                logger.info(f"Ingen body battery data funnet for {date_str}")
                return None

            result = {
                "date": date_str,
                "body_battery_charged": charged,
                "body_battery_drained": drained,
                "body_battery_charged_start": None,
                "body_battery_drained_start": None,
                "max_body_battery": max(values) if values else None,
                "min_body_battery": min(values) if values else None,
                "body_battery_values_array": values_array,
                "net_charge": (charged or 0) - (drained or 0) if (charged is not None or drained is not None) else None,
            }
            result = enrich_body_battery_day_data(result)
            logger.info(
                f"Hentet body battery for {date_str}: charged={result.get('body_battery_charged')}, "
                f"drained={result.get('body_battery_drained')}, max={result.get('max_body_battery')}"
            )
            return result

        except GarminReauthRequiredError:
            raise
        except GarminNotFoundError:
            logger.info(f"Ingen body battery data funnet for {date_str}")
            return None
        except (GarminRateLimitError, GarminApiError) as e:
            logger.error(f"API-feil ved henting av body battery data for {date_str}: {e}")
            return None
        except Exception as e:
            logger.error(f"Feil ved henting av body battery data for {date_str}: {e}")
            return None

    async def get_body_battery_range(self, start_date, end_date) -> List[Dict[str, Any]]:
        """Henter body battery data for en datoperiode."""
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente body battery data.")
            return []

        try:
            if hasattr(start_date, 'date'):
                start_date_str = start_date.date().strftime("%Y-%m-%d")
            else:
                start_date_str = start_date.strftime("%Y-%m-%d")

            if hasattr(end_date, 'date'):
                end_date_str = end_date.date().strftime("%Y-%m-%d")
            else:
                end_date_str = end_date.strftime("%Y-%m-%d")

            logger.info(f"Henter body battery data fra {start_date_str} til {end_date_str}")

            all_data = []
            if hasattr(start_date, 'date'):
                current_date = datetime.combine(start_date.date(), datetime.min.time())
                end_datetime = datetime.combine(end_date.date(), datetime.min.time())
            else:
                current_date = start_date
                end_datetime = end_date

            while current_date <= end_datetime:
                data = await self.get_body_battery_data(current_date)
                if data:
                    all_data.append(data)

                current_date += timedelta(days=1)
                await asyncio.sleep(0.5)  # Rate limiting

            logger.info(f"Hentet {len(all_data)} dager med body battery data")
            return all_data

        except GarminReauthRequiredError:
            raise
        except Exception as e:
            logger.error(f"Feil ved henting av body battery range: {e}")
            return []

    async def get_sleep_data(self, date: datetime) -> Optional[Dict[str, Any]]:
        """Henter søvndata for en spesifikk dato via wellness-/usersummary-endepunkter."""
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente søvndata.")
            return None

        try:
            date_str = date.strftime("%Y-%m-%d")
            logger.info(f"Henter søvndata for {date_str}")
            username = self._username()

            # 1) Prøv usersummary allMetrics
            try:
                sleep_data = await self.get_user_summary_raw(date_str)
                if isinstance(sleep_data, dict) and 'allMetrics' in sleep_data:
                    metrics = sleep_data.get('allMetrics', {}).get('metricsMap', {})
                    sleep_time = metrics.get('SLEEP_TIME', {}).get('value')
                    sleep_goal = metrics.get('SLEEP_GOAL', {}).get('value')
                    sleep_score = metrics.get('SLEEP_SCORE', {}).get('value')
                    deep_sleep = metrics.get('DEEP_SLEEP', {}).get('value')
                    light_sleep = metrics.get('LIGHT_SLEEP', {}).get('value')
                    rem_sleep = metrics.get('REM_SLEEP', {}).get('value')
                    awake_time = metrics.get('AWAKE_TIME', {}).get('value')
                    result = {
                        "date": date_str,
                        "sleep_time": sleep_time,
                        "sleep_goal": sleep_goal,
                        "sleep_score": sleep_score,
                        "deep_sleep": deep_sleep,
                        "light_sleep": light_sleep,
                        "rem_sleep": rem_sleep,
                        "awake_time": awake_time,
                        "total_sleep": (deep_sleep or 0) + (light_sleep or 0) + (rem_sleep or 0)
                    }
                    result.update(_extract_sleep_detail_metrics(metrics))
                    if any(v is not None for k, v in result.items() if k != 'date'):
                        result = await self._enrich_sleep_details_from_wellness(date_str, username, result)
                        logger.info(f"Hentet søvndata (usersummary) for {date_str}")
                        return result
            except GarminReauthRequiredError:
                raise
            except Exception as e:
                logger.debug(f"usersummary sleep feilet {date_str}: {e}")

            # 2) Prøv wellness-service dailySleepData rå-endepunkt
            for params in ({"date": date_str}, {"calendarDate": date_str}):
                try:
                    data = await self._connect_api(
                        f"/wellness-service/wellness/dailySleepData/{username}",
                        params=params,
                    )
                    if isinstance(data, dict):
                        summary = data.get('dailySleepDTO') or data.get('summary') or data

                        def find_score_summary(d: dict):
                            for k in ['sleepScore', 'sleep_score', 'overallScore', 'overall_score', 'score']:
                                v = d.get(k)
                                if isinstance(v, (int, float)):
                                    return v
                            scores = d.get('scores') if isinstance(d.get('scores'), dict) else None
                            if scores:
                                for k in ['overall', 'overallScore', 'sleep', 'sleepScore']:
                                    v = scores.get(k)
                                    if isinstance(v, (int, float)):
                                        return v
                            return None

                        to_min = lambda s: (s / 60.0) if isinstance(s, (int, float)) else None
                        total = to_min(summary.get('totalSleepSeconds') or summary.get('total_sleep_seconds'))
                        deep = to_min(summary.get('deepSleepSeconds') or summary.get('deep_sleep_seconds'))
                        light = to_min(summary.get('lightSleepSeconds') or summary.get('light_sleep_seconds'))
                        rem = to_min(summary.get('remSleepSeconds') or summary.get('rem_sleep_seconds'))
                        awake = to_min(summary.get('awakeSeconds') or summary.get('awake_seconds'))
                        score = find_score_summary(summary)
                        result = {
                            "date": date_str,
                            "sleep_time": total,
                            "sleep_goal": None,
                            "sleep_score": score,
                            "deep_sleep": deep,
                            "light_sleep": light,
                            "rem_sleep": rem,
                            "awake_time": awake,
                            "total_sleep": total if total is not None else ((deep or 0) + (light or 0) + (rem or 0))
                        }
                        result.update(_extract_sleep_detail_metrics(summary))
                        if any(v is not None for k, v in result.items() if k != 'date'):
                            logger.info(f"Hentet søvndata (wellness dailySleepData) for {date_str}")
                            return result
                except GarminReauthRequiredError:
                    raise
                except Exception as e:
                    logger.debug(f"wellness dailySleepData feilet {date_str}: {e}")

            logger.info(f"Ingen søvndata funnet for {date_str}")
            return None

        except GarminReauthRequiredError:
            raise
        except Exception as e:
            logger.error(f"Feil ved henting av søvndata for {date_str}: {e}")
            return None

    async def _enrich_sleep_details_from_wellness(
        self,
        date_str: str,
        username: str,
        result: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Fyll manglende søvndetaljer fra dailySleepData når usersummary er tynn."""
        needed = (
            "average_spo2",
            "lowest_spo2",
            "average_respiration_rate",
            "average_heart_rate",
            "heart_rate_variability",
            "bedtime",
            "wake_time",
        )
        if all(result.get(key) is not None for key in needed):
            return result
        try:
            data = await self._connect_api(
                f"/wellness-service/wellness/dailySleepData/{username}",
                params={"date": date_str},
            )
        except GarminReauthRequiredError:
            raise
        except Exception as exc:
            logger.debug("Kunne ikke berike søvndetaljer for %s: %s", date_str, exc)
            return result
        if not isinstance(data, dict):
            return result
        summary = data.get("dailySleepDTO") or data.get("summary") or data
        if not isinstance(summary, dict):
            return result
        details = _extract_sleep_detail_metrics(summary)
        for key, value in details.items():
            if result.get(key) is None and value is not None:
                result[key] = value
        if result.get("detailed_sleep_data") is None:
            result["detailed_sleep_data"] = details.get("detailed_sleep_data")
        return result

    async def get_sleep_range(self, start_date: datetime, end_date: datetime) -> List[Dict[str, Any]]:
        """Henter søvndata for en datoperiode."""
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente søvndata.")
            return []

        try:
            logger.info(f"Henter søvndata fra {start_date.date()} til {end_date.date()}")

            all_data = []
            current_date = start_date

            while current_date <= end_date:
                data = await self.get_sleep_data(current_date)
                if data:
                    all_data.append(data)

                current_date += timedelta(days=1)
                await asyncio.sleep(0.5)  # Rate limiting

            logger.info(f"Hentet {len(all_data)} dager med søvndata")
            return all_data

        except GarminReauthRequiredError:
            raise
        except Exception as e:
            logger.error(f"Feil ved henting av søvndata range: {e}")
            return []

    @staticmethod
    def _compute_stress_buckets(date_str: str, stress_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Beregner minutter per stress-sone fra Garmin sin intradag stress-tidsserie.

        Garmin stress-nivåer: <0 = ikke målt, 0-25 hvile, 26-50 lav, 51-75 middels,
        76-100 høy. Hvert punkt dekker et fast intervall (utledes fra tidsstemplene).
        """
        values_array = stress_data.get("stressValuesArray") or []
        if not values_array:
            return None

        # Utled intervall (minutter) fra tidsstempler; fallback 3 min.
        interval_min = 3.0
        ts = [row[0] for row in values_array if isinstance(row, (list, tuple)) and len(row) >= 2 and isinstance(row[0], (int, float))]
        if len(ts) >= 2:
            diffs = [ (ts[i + 1] - ts[i]) / 60000.0 for i in range(len(ts) - 1) if ts[i + 1] > ts[i] ]
            diffs = [d for d in diffs if 0 < d <= 30]
            if diffs:
                interval_min = min(diffs)

        rest = low = medium = high = 0
        for row in values_array:
            if not (isinstance(row, (list, tuple)) and len(row) >= 2):
                continue
            level = row[1]
            if not isinstance(level, (int, float)) or level < 0:
                continue
            if level <= 25:
                rest += 1
            elif level <= 50:
                low += 1
            elif level <= 75:
                medium += 1
            else:
                high += 1

        rest_min = round(rest * interval_min)
        low_min = round(low * interval_min)
        medium_min = round(medium * interval_min)
        high_min = round(high * interval_min)
        stress_min = low_min + medium_min + high_min

        return {
            "date": date_str,
            "stress_level": stress_data.get("avgStressLevel"),
            "max_stress_level": stress_data.get("maxStressLevel"),
            "rest_time": rest_min,
            "low_stress_time": low_min,
            "medium_stress_time": medium_min,
            "high_stress_time": high_min,
            "stress_time": stress_min,
            "total_time": rest_min + stress_min,
        }

    async def get_stress_data(
        self,
        date_input,
        *,
        include_details: bool = False,
        raise_on_api_error: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Henter stressdata for en spesifikk dato via dailyStress-endepunktet.

        Aggregatene beregnes som før. Når ``include_details`` er satt, legges den
        kompakte tidsserien ved fra samme Garmin-respons uten ekstra API-kall.
        """
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente stressdata.")
            return None

        date_str = ""
        try:
            if isinstance(date_input, datetime):
                date_obj = date_input.date()
            elif isinstance(date_input, date):
                date_obj = date_input
            else:
                date_obj = date_input.date() if hasattr(date_input, 'date') else date_input

            date_str = date_obj.strftime("%Y-%m-%d") if hasattr(date_obj, 'strftime') else str(date_obj)
            logger.info(f"Henter stressdata for {date_str}")

            # garminconnect-endepunkt: gir avg/max-nivå + intradag stress-tidsserie.
            # Minutter i hver stress-sone beregnes fra tidsserien.
            stress_data = await self._connect_api(
                f"/wellness-service/wellness/dailyStress/{date_str}"
            )

            details = None
            if include_details and isinstance(stress_data, dict):
                details = build_detailed_stress_payload(date_str, stress_data.get("stressValuesArray"))

            if isinstance(stress_data, dict) and stress_data.get("stressValuesArray"):
                result = self._compute_stress_buckets(date_str, stress_data)
                if result and (result.get("stress_time") or result.get("rest_time")):
                    logger.info(
                        f"Hentet stressaggregater for {date_str}"
                    )
                    if details:
                        result = {**result, "detailed_stress_data": details}
                    return result
                if details:
                    logger.info(f"Lagret bare detaljserie for {date_str}; aggregater mangler")
                    return {"date": date_str, "detailed_stress_data": details}
                logger.info(f"Ingen målbar stressdata for {date_str}")
                return None

            if details:
                return {"date": date_str, "detailed_stress_data": details}
            logger.info(f"Ingen stressdata funnet for {date_str}")
            return None

        except GarminReauthRequiredError:
            raise
        except GarminNotFoundError:
            logger.info(f"Ingen stressdata funnet for {date_str}")
            return None
        except (GarminRateLimitError, GarminApiError) as e:
            logger.error(f"API-feil ved henting av stressdata for {date_str}: {e}")
            if raise_on_api_error:
                raise
            return None
        except Exception as e:
            logger.error(f"Feil ved henting av stressdata for {date_str}: {e}")
            if raise_on_api_error:
                raise
            return None

    async def get_stress_range(self, start_date, end_date) -> List[Dict[str, Any]]:
        """Henter stressdata for en datoperiode."""
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente stressdata.")
            return []

        try:
            if isinstance(start_date, date) and not isinstance(start_date, datetime):
                start_datetime = datetime.combine(start_date, datetime.min.time())
            elif isinstance(start_date, datetime):
                start_datetime = start_date
            else:
                start_datetime = start_date

            if isinstance(end_date, date) and not isinstance(end_date, datetime):
                end_datetime = datetime.combine(end_date, datetime.max.time())
            elif isinstance(end_date, datetime):
                end_datetime = end_date
            else:
                end_datetime = end_date

            start_date_str = start_datetime.date().isoformat() if isinstance(start_datetime, datetime) else str(start_datetime)
            end_date_str = end_datetime.date().isoformat() if isinstance(end_datetime, datetime) else str(end_datetime)
            logger.info(f"Henter stressdata fra {start_date_str} til {end_date_str}")

            all_data = []
            current_date = start_datetime

            while current_date <= end_datetime:
                data = await self.get_stress_data(current_date)
                if data:
                    all_data.append(data)

                current_date += timedelta(days=1)
                await asyncio.sleep(0.5)  # Rate limiting

            logger.info(f"Hentet {len(all_data)} dager med stressdata")
            return all_data

        except GarminReauthRequiredError:
            raise
        except Exception as e:
            logger.error(f"Feil ved henting av stressdata range: {e}", exc_info=True)
            return []

    async def get_hrv_range(self, start_date: datetime, end_date: datetime) -> List[Dict[str, Any]]:
        """Henter HRV-data for en datoperiode."""
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente HRV-data.")
            return []

        try:
            logger.info(f"Henter HRV-data fra {start_date.date()} til {end_date.date()}")

            all_data = []
            current_date = start_date

            while current_date <= end_date:
                data = await self.get_hrv_data(current_date)
                if data:
                    all_data.append(data)

                current_date += timedelta(days=1)
                await asyncio.sleep(0.5)  # Rate limiting

            logger.info(f"Hentet {len(all_data)} dager med HRV-data")
            return all_data

        except GarminReauthRequiredError:
            raise
        except Exception as e:
            logger.error(f"Feil ved henting av HRV-data range: {e}")
            return []

    async def get_daily_metrics_summary(self, date: datetime) -> Dict[str, Any]:
        """Henter et sammendrag av alle tilgjengelige metrics for en dato."""
        if not self.is_authenticated():
            logger.error("Ikke autentisert. Kan ikke hente metrics sammendrag.")
            return {}

        try:
            date_str = date.strftime("%Y-%m-%d")
            logger.info(f"Henter metrics sammendrag for {date_str}")

            summary_data = await self._connect_api(
                f"/usersummary-service/usersummary/daily/{self._username()}",
                params={"calendarDate": date_str},
            )

            if isinstance(summary_data, dict) and 'allMetrics' in summary_data:
                metrics = summary_data.get('allMetrics', {}).get('metricsMap', {})

                result = {
                    "date": date_str,
                    "metrics": {}
                }

                for metric_name, metric_data in metrics.items():
                    if isinstance(metric_data, dict) and 'value' in metric_data:
                        result["metrics"][metric_name] = metric_data['value']

                logger.info(f"Hentet metrics sammendrag for {date_str} med {len(result['metrics'])} metrics")
                return result
            else:
                logger.info(f"Ingen metrics sammendrag funnet for {date_str}")
                return {"date": date_str, "metrics": {}}

        except GarminReauthRequiredError:
            raise
        except GarminNotFoundError:
            logger.info(f"Ingen metrics sammendrag funnet for {date_str}")
            return {"date": date_str, "metrics": {}}
        except (GarminRateLimitError, GarminApiError) as e:
            logger.error(f"API-feil ved henting av metrics sammendrag for {date_str}: {e}")
            return {"date": date_str, "metrics": {}}
        except Exception as e:
            logger.error(f"Feil ved henting av metrics sammendrag for {date_str}: {e}")
            return {"date": date_str, "metrics": {}}

    async def get_lactate_threshold_info(self) -> Optional[Dict[str, Any]]:
        """Henter terskelinfo fra Garmin, med fallback til konfigurasjon ved behov."""
        try:
            raw_speed = None
            heart_rate = None

            if self.is_authenticated():
                logger.info("Henter lactate threshold speed fra Garmin Connect")

                try:
                    user_settings = await self._connect_api(
                        "/userprofile-service/userprofile/user-settings"
                    )
                    user_data = user_settings.get("userData") if isinstance(user_settings, dict) else None

                    if isinstance(user_data, dict):
                        raw_speed = user_data.get("lactateThresholdSpeed")
                        heart_rate = user_data.get("lactateThresholdHeartRate")
                        if raw_speed is not None:
                            logger.info(f"Lactate threshold speed hentet fra Garmin: {raw_speed} (råverdi)")
                            normalized_speed = self._normalize_lactate_threshold_speed(raw_speed)
                            if normalized_speed is not None:
                                logger.info(
                                    f"Lactate threshold speed normalisert fra Garmin-råverdi {raw_speed} "
                                    f"til {normalized_speed} m/s"
                                )
                                return {
                                    "speed_mps": normalized_speed,
                                    "heart_rate_bpm": heart_rate,
                                    "raw_speed_mps": raw_speed,
                                    "source": "garmin_connect",
                                    "is_fallback": False,
                                }
                            logger.warning(
                                f"Lactate threshold speed {raw_speed} fra Garmin kunne ikke normaliseres "
                                "til et forventet m/s-område. Bruker fallback fra konfigurasjon."
                            )
                        else:
                            logger.warning("Lactate threshold speed ikke tilgjengelig i user_data")
                    else:
                        logger.warning("user_data ikke tilgjengelig")

                except GarminReauthRequiredError:
                    raise
                except Exception as e:
                    logger.warning(f"Kunne ikke hente lactate threshold speed via user-settings: {e}")
            else:
                logger.warning("Garmin-klient ikke autentisert")

            if settings.LACTATE_THRESHOLD_SPEED is not None:
                logger.info(f"Bruker konfigurert lactate threshold speed: {settings.LACTATE_THRESHOLD_SPEED} m/s")
                return {
                    "speed_mps": settings.LACTATE_THRESHOLD_SPEED,
                    "heart_rate_bpm": heart_rate,
                    "raw_speed_mps": raw_speed,
                    "source": "config_fallback",
                    "is_fallback": True,
                }

            logger.info("Ingen lactate threshold speed tilgjengelig fra Garmin eller konfigurasjon")
            return None

        except GarminReauthRequiredError:
            raise
        except Exception as e:
            logger.error(f"Uventet feil ved henting av lactate threshold speed: {e}")
            return None

    async def get_lactate_threshold_speed(self) -> Optional[float]:
        """
        Henter lactate threshold speed fra Garmin Connect eller konfigurasjon.

        Returns:
            Optional[float]: Lactate threshold speed i m/s, eller None hvis ikke tilgjengelig
        """
        info = await self.get_lactate_threshold_info()
        return info.get("speed_mps") if info else None

    @staticmethod
    def _normalize_lactate_threshold_speed(raw_speed: Any) -> Optional[float]:
        """Normaliserer Garmin-råverdi for terskelfart til m/s."""
        try:
            speed = float(raw_speed)
        except (TypeError, ValueError):
            return None

        if speed <= 0:
            return None

        if 2.0 <= speed <= 6.0:
            return speed

        # Garmin user-settings kan returnere terskelfart i en komprimert desimalform
        # som må skaleres opp til m/s for å samsvare med pace i Garmin UI.
        if 0.2 <= speed <= 0.7:
            normalized_speed = speed * 10.0
            if 2.0 <= normalized_speed <= 6.0:
                return normalized_speed

        return None
