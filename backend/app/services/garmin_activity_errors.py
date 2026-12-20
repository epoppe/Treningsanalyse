"""Maskinlesbar feilklassifisering for Garmin-aktiviteter, uten rå feilmeldinger."""

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from enum import Enum
from json import JSONDecodeError

import requests

from .garmin_auth import (
    GarminApiError,
    GarminAuthError,
    GarminNotFoundError,
    GarminRateLimitError,
)


class ActivitySyncStatus(str, Enum):
    SUCCESS = "SUCCESS"
    SUCCESS_EMPTY = "SUCCESS_EMPTY"
    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    RATE_LIMITED = "RATE_LIMITED"
    NETWORK_ERROR = "NETWORK_ERROR"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    INVALID_RESPONSE = "INVALID_RESPONSE"
    TIMEOUT = "TIMEOUT"


class GarminActivityResponseError(GarminApiError):
    """En respons som ikke kan bekrefte at intervallet er komplett."""


class GarminActivityPaginationError(GarminActivityResponseError):
    """Ingen fremdrift eller for mange sider; delresultatet må ikke brukes."""


def _causes(exc: BaseException):
    # GarminAuthManager og garminconnect pakker begge inn transportfeil.
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or exc.__context__


def _retry_after(value: str) -> float:
    try:
        if value.isdigit():
            return float(value)
        return max(0.0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return 0.0


def classify_activity_error(exc: Exception) -> tuple[ActivitySyncStatus, bool, float]:
    """Returner kategori, om ny GET kan hjelpe og eventuell Retry-After i sekunder."""
    causes = list(_causes(exc))
    response = next((e.response for e in causes if getattr(e, "response", None) is not None), None)
    status = getattr(response, "status_code", None)
    delay = _retry_after(str(getattr(response, "headers", {}).get("Retry-After", "")))
    if status in (401, 403) or any(isinstance(e, GarminAuthError) for e in causes):
        return ActivitySyncStatus.AUTH_REQUIRED, False, 0
    if status == 429 or any(isinstance(e, GarminRateLimitError) for e in causes):
        return ActivitySyncStatus.RATE_LIMITED, True, delay
    if any(isinstance(e, (GarminActivityResponseError, JSONDecodeError)) for e in causes):
        return ActivitySyncStatus.INVALID_RESPONSE, False, 0
    if status == 408 or any(isinstance(e, (TimeoutError, requests.Timeout)) for e in causes):
        return ActivitySyncStatus.TIMEOUT, True, delay
    if any(isinstance(e, (OSError, requests.ConnectionError)) and
           not isinstance(e, requests.HTTPError) for e in causes):
        return ActivitySyncStatus.NETWORK_ERROR, True, delay
    retry = status is not None and 500 <= status < 600
    if status is None:
        retry = isinstance(exc, GarminApiError) and not isinstance(exc, GarminNotFoundError)
    return ActivitySyncStatus.PROVIDER_ERROR, retry, delay
