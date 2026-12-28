"""Publisering av beregnede resultater.

READY betyr at leseren kan hente resultatet. Beregning alene er ikke publisering.
"""

from __future__ import annotations


class ResultPublishError(Exception):
    """Lagring feilet. Resultatet er ikke tilgjengelig for leseren."""


class StaleResultError(Exception):
    """Datagrunnlaget endret seg før publisering. Resultatet skal ikke lagres."""


def publish_missing_error() -> dict:
    return {
        "code": "RESULT_NOT_PUBLISHED",
        "message": "Beregningen ble ferdig, men resultatet ble ikke lagret. Prøv igjen.",
        "retryable": True,
    }
