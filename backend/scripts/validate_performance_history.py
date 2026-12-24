"""Kjørbar validering av historisk formutvikling mot lokal database."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.database.session import SessionLocal  # noqa: E402
from app.services.performance_history.service import PerformanceHistoryService  # noqa: E402


def main() -> None:
    db = SessionLocal()
    try:
        service = PerformanceHistoryService(db)
        quality = service.quality_view({"preset": "365", "asOf": None})
        latest = quality.get("latestObservationDate")
        params = {"preset": "90", "asOf": None}
        if latest:
            from datetime import date
            params["asOf"] = date.fromisoformat(latest)
        overview = service.overview(params)
        fixed = service.fixed_hr({**params, "targetHr": 145, "method": "direct"})
        report = {
            "quality": {
                "segmentObservations": quality.get("segmentObservations"),
                "activities": quality.get("activities"),
                "activityDays": quality.get("activityDays"),
                "segments": quality.get("segments"),
                "withHeartRate": quality.get("withHeartRate"),
                "byYear": quality.get("byYear"),
                "latestObservationDate": latest,
            },
            "overviewConfidence": (overview.get("fixedHr") or {}).get("confidence"),
            "fixedHrChangePct": (fixed.get("result") or {}).get("changePct"),
            "fixedHrClassification": (fixed.get("result") or {}).get("classification"),
            "note": "Garmin VO2max, laktatterskel og score er supplerende indikatorer og ikke fasit. Denne kjøringen rapporterer bare lokalt datagrunnlag.",
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    main()
