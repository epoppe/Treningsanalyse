"""Eksplisitt providervalg. Produksjonsskriving blir på garminconnect."""

from __future__ import annotations

import json
import logging
from typing import Any

from ..config import settings

logger = logging.getLogger(__name__)

PRODUCTION_PROVIDER = "garminconnect"
KNOWN_PROVIDERS = {"garminconnect", "garmin_personal"}

# Eksisterende datatyper som dagens synk skriver. Personal API kan ikke overta
# disse før live-kompatibilitet er dokumentert.
PRODUCTION_DATA_TYPES = (
    "activities",
    "activity_fit",
    "training_effect",
    "training_load",
    "heart_rate_day",
    "resting_heart_rate",
    "hrv_night",
    "sleep",
    "stress",
    "body_battery",
    "steps",
    "intensity_minutes",
    "respiration",
    "spo2",
    "vo2max",
    "training_status",
    "load_balance",
    "endurance_score",
    "hill_score",
    "recovery_time",
    "lactate_threshold",
)

CONTEXT_DATA_TYPES = (
    "heart_rate_zones",
    "weight",
    "activity_workout",
    "sleep_extras",
)


def requested_overrides() -> dict[str, str]:
    raw = (settings.GARMIN_PROVIDER_OVERRIDES or "").strip()
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("GARMIN_PROVIDER_OVERRIDES er ikke gyldig JSON og ignoreres")
        return {}
    if not isinstance(payload, dict):
        return {}
    cleaned: dict[str, str] = {}
    for key, value in payload.items():
        provider = str(value).strip().lower()
        if provider in KNOWN_PROVIDERS:
            cleaned[str(key)] = provider
    return cleaned


def provider_decision(data_type: str) -> dict[str, Any]:
    overrides = requested_overrides()
    requested = overrides.get(data_type) or settings.GARMIN_SYNC_PROVIDER or PRODUCTION_PROVIDER
    if data_type in CONTEXT_DATA_TYPES:
        effective = "garmin_personal"
        reason = "Kontekstdata hentes bare fra Personal API og bare ved eksplisitt import."
    else:
        effective = PRODUCTION_PROVIDER
        reason = "Produksjonsdata skrives av garminconnect til kompatibilitet er live-dokumentert."
    fallback = None
    if requested != effective:
        fallback = {
            "requested": requested,
            "effective": effective,
            "automatic": False,
            "visible": True,
            "reason": reason,
        }
    return {
        "data_type": data_type,
        "requested_provider": requested,
        "effective_provider": effective,
        "production_write": data_type in PRODUCTION_DATA_TYPES,
        "fallback": fallback,
    }


def provider_diagnostics() -> dict[str, Any]:
    types = list(PRODUCTION_DATA_TYPES) + list(CONTEXT_DATA_TYPES)
    decisions = [provider_decision(item) for item in types]
    return {
        "default_provider": PRODUCTION_PROVIDER,
        "configured_provider": settings.GARMIN_SYNC_PROVIDER,
        "personal_api_configured": settings.personal_api_key_configured(),
        "automatic_fallback": False,
        "frontend_reads_local_only": True,
        "decisions": decisions,
    }
