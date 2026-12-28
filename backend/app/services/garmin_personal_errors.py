"""Typede feil for Garmin Personal API. Meldinger inneholder aldri nøkkel eller token."""

from __future__ import annotations

from typing import Optional


class GarminPersonalError(Exception):
    category = "personal_api"

    def __init__(self, message: str, *, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


class GarminPersonalNotConfiguredError(GarminPersonalError):
    category = "not_configured"


class GarminPersonalAuthError(GarminPersonalError):
    category = "auth"


class GarminPersonalKeyExpiredError(GarminPersonalAuthError):
    category = "key_expired"


class GarminPersonalAccessError(GarminPersonalError):
    category = "access"


class GarminPersonalRateLimitError(GarminPersonalError):
    category = "rate_limit"

    def __init__(self, message: str, *, retry_after_seconds: Optional[float] = None, status_code: int = 429):
        super().__init__(message, status_code=status_code)
        self.retry_after_seconds = retry_after_seconds


class GarminPersonalMissingDataError(GarminPersonalError):
    category = "missing_data"


class GarminPersonalTransientError(GarminPersonalError):
    category = "transient"
