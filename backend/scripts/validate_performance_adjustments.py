#!/usr/bin/env python3
"""Skrivebeskyttet validering av temperatur- og terrengjustering.

Skriptet skriver ikke til databasen og konstruerer ikke personlige koeffisienter.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.database.session import SessionLocal  # noqa: E402
from app.services.adjustments.adjustment_service import build_snapshot, validation  # noqa: E402


def main() -> None:
    db = SessionLocal()
    try:
        snapshot = build_snapshot(db)
        report = {
            "coverage": snapshot["coverage"],
            "temperature_status": snapshot["temperature_status"],
            "grade_status": snapshot["grade_status"],
            "combined_status": snapshot["combined_status"],
            "equivalent_pace_status": snapshot["equivalent_pace_status"],
            "validation": validation(db),
            "temperature_qualification": snapshot["temperature_model"]["qualification"],
            "grade_qualification": snapshot["grade_model"]["qualification"],
        }
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    finally:
        db.close()


if __name__ == "__main__":
    main()
