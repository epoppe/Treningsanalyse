"""Grunnimport er autoritativ. Berikelse kan forringe, men aldri reparere status."""

from typing import Any

_REASONS = {
    "AUTH_REQUIRED": "Koble til Garmin på nytt.",
    "RATE_LIMITED": "Garmin ber oss vente. Prøv igjen senere.",
    "NETWORK_ERROR": "Forbindelsen til Garmin ble brutt. Sjekk nettet og prøv igjen.",
    "TIMEOUT": "Garmin svarte ikke i tide. Prøv igjen senere.",
    "PROVIDER_ERROR": "Garmin kunne ikke levere øktene. Prøv igjen senere.",
    "INVALID_RESPONSE": "Svaret fra Garmin var ufullstendig eller uleselig. Prøv igjen.",
}


def base_result(result: dict) -> dict:
    activities = result.get("activities")
    if not isinstance(activities, dict):
        activities = result
    return activities.get("sync_result") or activities


def activity_outcome(result: dict) -> dict[str, Any]:
    base = base_result(result)
    status = base.get("sync_status")
    ok = status in {"SUCCESS", "SUCCESS_EMPTY"} and base.get("success") is not False
    activity = result.get("activities") or result
    saved = int(base.get("added_count") or 0) + int(base.get("updated_count") or 0)
    category = None
    if not ok:
        category = base.get("error_category") or status
        if category not in _REASONS:
            category = "INVALID_RESPONSE"
        status = "PARTIAL_SUCCESS" if saved or status == "PARTIAL_SUCCESS" else category
        message = f"Importen ble avbrutt. {_REASONS[category]}"
        if saved:
            message = f"{saved} økt(er) lagret før avbruddet. {_REASONS[category]}"
    else:
        partial = any(
            isinstance(part, dict) and (
                part.get("status") == "Feil" or part.get("failed_count")
                or part.get("success") is False or part.get("sync_status") == "PARTIAL_SUCCESS"
            )
            for part in (*activity.values(), *result.values())
        )
        fit = activity.get("fit_data_result") or {}
        partial = partial or (fit.get("success_count", 0) < fit.get("total_count", 0))
        message = "Ingen nye eller endrede økter." if not saved else f"Opprettet eller oppdatert {saved} økt(er)."
        if partial:
            status = "PARTIAL_SUCCESS"
            message += " Noen tilleggsdata mangler."
        if activity.get("metrics_confidence") == "reduced" or base.get("metrics_confidence") == "reduced":
            status = "PARTIAL_SUCCESS"
            message += " Noen beregninger mangler. Treningsrådet kan derfor være mer usikkert."
    return {"sync_status": status, "base_sync_success": ok, "error_category": category, "message": message}
