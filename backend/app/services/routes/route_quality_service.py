"""Datakvalitet for GPS-spor, adskilt fra geometrisk rutelikhet."""

from __future__ import annotations

from .route_preprocessing import PreparedTrack


def quality_label(score: float) -> str:
    if score >= 0.85:
        return "hoy"
    if score >= 0.6:
        return "middels"
    if score > 0:
        return "lav"
    return "mangler"


def track_quality_payload(track: PreparedTrack) -> dict:
    return {
        "qualityScore": round(track.quality_score, 3),
        "qualityLabel": quality_label(track.quality_score),
        "gpsCoverage": None if track.gps_coverage is None else round(track.gps_coverage, 3),
        "validPointCount": track.valid_point_count,
        "observedDistanceM": round(track.observed_distance_m, 1),
        "flags": list(track.quality_flags),
        "usable": track.usable,
    }
