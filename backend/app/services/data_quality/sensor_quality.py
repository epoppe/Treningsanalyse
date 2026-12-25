"""Sensor- og enhetshistorikk. Enhet på én aktivitet dokumenterer ikke senere bruk."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Optional


KNOWN_WATCHES = ("fenix 6", "fenix", "forerunner", "epix", "instinct")
KNOWN_STRAPS = ("hrm-tri", "hrm-swim", "hrm-600", "hrm 600", "hrm-pro", "hrm-run")


def classify_device(name: Optional[str]) -> dict[str, str]:
    if not name:
        return {"kind": "UNKNOWN", "evidence": "UNKNOWN", "label": "Ukjent"}
    lowered = name.lower()
    if any(token in lowered for token in KNOWN_STRAPS):
        return {"kind": "STRAP", "evidence": "DOCUMENTED", "label": name}
    if any(token in lowered for token in KNOWN_WATCHES):
        return {"kind": "WATCH", "evidence": "DOCUMENTED", "label": name}
    return {"kind": "OTHER", "evidence": "DOCUMENTED", "label": name}


def summarize_devices(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        name = row.get("device_name") or "UNKNOWN"
        item = grouped.setdefault(name, {
            "device_name": name,
            "classification": classify_device(None if name == "UNKNOWN" else name),
            "first_date": row.get("date"),
            "last_date": row.get("date"),
            "activity_count": 0,
            "hr_available": 0,
            "dynamics_available": 0,
            "power_available": 0,
        })
        item["activity_count"] += 1
        if row.get("date"):
            item["first_date"] = min(filter(None, [item["first_date"], row.get("date")]))
            item["last_date"] = max(filter(None, [item["last_date"], row.get("date")]))
        if row.get("average_heart_rate") is not None:
            item["hr_available"] += 1
        if row.get("ground_contact_time") is not None:
            item["dynamics_available"] += 1
        if row.get("average_power") is not None:
            item["power_available"] += 1
    result = []
    for item in grouped.values():
        count = item["activity_count"] or 1
        item["hr_coverage_pct"] = round(100.0 * item["hr_available"] / count, 1)
        item["dynamics_coverage_pct"] = round(100.0 * item["dynamics_available"] / count, 1)
        item["power_coverage_pct"] = round(100.0 * item["power_available"] / count, 1)
        result.append(item)
    result.sort(key=lambda item: item["first_date"] or "")
    return result


def device_change_markers(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    markers = []
    previous = None
    for item in devices:
        if previous and item["device_name"] != previous["device_name"]:
            markers.append({
                "date": item["first_date"],
                "from_device": previous["device_name"],
                "to_device": item["device_name"],
                "evidence": item["classification"]["evidence"],
            })
        previous = item
    return markers
