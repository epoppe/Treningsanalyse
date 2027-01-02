"""Personal API-nøkkel og bearer-token, adskilt fra garminconnect-innlogging.

Tokenflyt dokumentert på
https://developer.garmin.com/gc-developer-program/personal/personal-api/
POST /personalapitoken-service/personal-api/personal-api-key/token
Authorization: ApiKey <nøkkel>

Swagger beskriver ikke svarkroppen. Garmin sin offisielle klient leser svaret
som et JWT og bruker exp-claim. Refresh-token finnes ikke. Token varer 24 timer
eller til nøkkelen utløper.
"""

from __future__ import annotations

import base64
import getpass
import hashlib
import json
import logging
import os
import subprocess
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from time import time
from typing import Callable, Iterator, Optional, Protocol

from ..config import settings
from .garmin_personal_errors import (
    GarminPersonalAuthError,
    GarminPersonalKeyExpiredError,
    GarminPersonalNotConfiguredError,
    GarminPersonalRateLimitError,
    GarminPersonalTransientError,
)

logger = logging.getLogger(__name__)


def restrict_private_file(path: Path) -> None:
    """Begrens tokenfilen til eieren. Unix bruker 0600. Windows bruker ACL, fordi chmod ikke fjerner Users/Everyone."""
    if os.name != "nt":
        os.chmod(path, 0o600)
        return
    user = (os.environ.get("USERNAME") or getpass.getuser() or "").strip()
    if not user:
        raise GarminPersonalAuthError("Kunne ikke begrense Personal API-tokenfilen")
    completed = subprocess.run(
        ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(R,W)"],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise GarminPersonalAuthError("Kunne ikke begrense Personal API-tokenfilen")


def _lock_file(handle) -> None:
    """Lås tokenfilen på Unix og Windows. `fcntl` finnes ikke på Windows."""
    if os.name == "nt":
        import msvcrt

        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        return
    import fcntl

    fcntl.flock(handle.fileno(), fcntl.LOCK_EX)


def _unlock_file(handle) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        return
    import fcntl

    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

# Én lås og én permanent feil per tokenfil, også når hver forespørsel lager en ny klient.
_REGISTRY_LOCK = threading.Lock()
_CONFIG_LOCKS: dict[str, threading.Lock] = {}
_PERMANENT_FAILURES: dict[str, GarminPersonalAuthError] = {}

TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"
REFRESH_WINDOW_SECONDS = 15 * 60
PERMANENT_TOKEN_STATUSES = {400, 401, 403}


class HttpResponse(Protocol):
    status_code: int
    text: str
    headers: dict


class HttpSession(Protocol):
    def post(self, url: str, headers: dict, timeout: float) -> HttpResponse: ...


@dataclass(frozen=True)
class PersonalBearerToken:
    access_token: str
    expires_at: float


def personal_base_url(is_cn: Optional[bool] = None) -> str:
    chinese = settings.GARMIN_IS_CN if is_cn is None else is_cn
    if chinese:
        return "https://personal.connectapi.garmin.cn"
    return "https://personal.connectapi.garmin.com"


def resolve_personal_api_key(
    *,
    explicit_key: Optional[str] = None,
    key_file: Optional[str] = None,
) -> str:
    """Les nøkkel fra eksplisitt verdi, fil eller innstilling. Returnerer aldri nøkkelen til logger."""
    if explicit_key is not None:
        key = explicit_key.strip()
        if not key:
            raise GarminPersonalNotConfiguredError("Personal API-nøkkel er tom")
        return key
    configured = (settings.GARMIN_PERSONAL_API_KEY or "").strip()
    if configured:
        return configured
    path_value = key_file if key_file is not None else settings.GARMIN_PERSONAL_API_KEY_FILE
    if not path_value:
        raise GarminPersonalNotConfiguredError("Personal API-nøkkel er ikke konfigurert")
    path = Path(path_value).expanduser()
    try:
        key = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise GarminPersonalNotConfiguredError("Personal API-nøkkelfil kan ikke leses") from exc
    if not key:
        raise GarminPersonalNotConfiguredError("Personal API-nøkkelfil er tom")
    return key


def jwt_expiration(access_token: str) -> float:
    try:
        payload_part = access_token.split(".")[1]
        padded = payload_part + "=" * (-len(payload_part) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        return float(payload["exp"])
    except (IndexError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise GarminPersonalAuthError("Token-endepunktet returnerte ikke et JWT med exp") from exc


def parse_retry_after(headers: Optional[dict]) -> Optional[float]:
    if not headers:
        return None
    raw = headers.get("Retry-After") or headers.get("retry-after")
    if raw is None:
        return None
    text = str(raw).strip()
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(text)
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


class GarminPersonalAuth:
    """Henter og cacher bearer-token. Én fornyelse om gangen per instans."""

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        token_file: Optional[Path] = None,
        session: Optional[HttpSession] = None,
        clock: Callable[[], float] = time,
        base_url: Optional[str] = None,
        timeout: float = 30.0,
    ):
        self._explicit_key = api_key
        self.base_url = (base_url or personal_base_url()).rstrip("/")
        self.timeout = timeout
        self._clock = clock
        self._session = session
        token_path = token_file
        if token_path is None:
            configured = (settings.GARMIN_PERSONAL_TOKEN_FILE or "").strip()
            token_path = Path(configured) if configured else Path(settings.TOKEN_DIR) / "garmin_personal_token.json"
        self.token_file = Path(token_path)

    def _config_key(self) -> str:
        return str(self.token_file.expanduser().resolve())

    def _thread_lock(self) -> threading.Lock:
        key = self._config_key()
        with _REGISTRY_LOCK:
            lock = _CONFIG_LOCKS.get(key)
            if lock is None:
                lock = threading.Lock()
                _CONFIG_LOCKS[key] = lock
            return lock

    @contextmanager
    def _exclusive(self) -> Iterator[None]:
        lock = self._thread_lock()
        lock.acquire()
        lock_path = Path(str(self.token_file) + ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(lock_path, "a+b")
        locked = False
        try:
            _lock_file(handle)
            locked = True
            yield
        finally:
            try:
                if locked:
                    _unlock_file(handle)
            finally:
                handle.close()
                lock.release()

    def _session_or_default(self) -> HttpSession:
        if self._session is None:
            import requests
            self._session = requests.Session()
        return self._session

    def fingerprint(self, api_key: str) -> str:
        return hashlib.sha256(f"{self.base_url}\0{api_key}".encode("utf-8")).hexdigest()

    def obtain_token(self, *, force_refresh: bool = False) -> PersonalBearerToken:
        api_key = resolve_personal_api_key(explicit_key=self._explicit_key)
        fingerprint = self.fingerprint(api_key)
        with self._exclusive():
            remembered = _PERMANENT_FAILURES.get(fingerprint)
            if remembered is not None and not force_refresh:
                raise remembered
            if not force_refresh:
                cached = self._read_cache(fingerprint)
                if cached is not None and cached.expires_at - self._clock() > REFRESH_WINDOW_SECONDS:
                    return cached
            token = self._exchange(api_key, fingerprint)
            self._write_cache(fingerprint, token)
            _PERMANENT_FAILURES.pop(fingerprint, None)
            return token

    def invalidate(self) -> None:
        with self._exclusive():
            try:
                self.token_file.unlink()
            except FileNotFoundError:
                return

    def _exchange(self, api_key: str, fingerprint: str) -> PersonalBearerToken:
        url = f"{self.base_url}{TOKEN_PATH}"
        logger.info("Henter Personal API-token")
        try:
            response = self._session_or_default().post(
                url,
                headers={"Accept": "*/*", "Authorization": f"ApiKey {api_key}"},
                timeout=self.timeout,
            )
        except Exception as exc:
            raise GarminPersonalTransientError("Kunne ikke nå Personal API-tokenendepunktet") from exc
        status = int(response.status_code)
        if status == 429:
            raise GarminPersonalRateLimitError(
                "Personal API begrenset tokenforespørselen",
                retry_after_seconds=parse_retry_after(getattr(response, "headers", None)),
            )
        if status in PERMANENT_TOKEN_STATUSES:
            error = GarminPersonalKeyExpiredError(
                "Personal API-nøkkelen ble avvist. Opprett en ny nøkkel lokalt.",
                status_code=status,
            )
            _PERMANENT_FAILURES[fingerprint] = error
            logger.warning("Personal API-nøkkel avvist med status %s", status)
            raise error
        if status >= 500:
            raise GarminPersonalTransientError("Personal API-tokenendepunktet feilet midlertidig", status_code=status)
        if status >= 400:
            raise GarminPersonalAuthError("Personal API-token kunne ikke hentes", status_code=status)
        access_token = (response.text or "").strip()
        if access_token.startswith("{"):
            raise GarminPersonalAuthError("Token-svaret var ikke et JWT i klartekst")
        expires_at = jwt_expiration(access_token)
        if expires_at <= self._clock():
            raise GarminPersonalAuthError("Personal API-token er allerede utløpt")
        return PersonalBearerToken(access_token=access_token, expires_at=expires_at)

    def _read_cache(self, fingerprint: str) -> Optional[PersonalBearerToken]:
        try:
            payload = json.loads(self.token_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, json.JSONDecodeError):
            logger.warning("Ignorerer ugyldig Personal API-tokenfil")
            return None
        if payload.get("fingerprint") != fingerprint:
            return None
        try:
            return PersonalBearerToken(
                access_token=str(payload["access_token"]),
                expires_at=float(payload["expires_at"]),
            )
        except (KeyError, TypeError, ValueError):
            return None

    def _write_cache(self, fingerprint: str, token: PersonalBearerToken) -> None:
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(self.token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "fingerprint": fingerprint,
                    "access_token": token.access_token,
                    "expires_at": token.expires_at,
                },
                handle,
            )
        restrict_private_file(self.token_file)
