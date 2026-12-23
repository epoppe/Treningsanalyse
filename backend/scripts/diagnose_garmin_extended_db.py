"""Lokal 6A-diagnostikk uten Garmin-kall.

Kjør fra backend:
  python scripts/diagnose_garmin_extended_db.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import settings
from app.database.session import SessionLocal
from app.services.garmin_coverage_report import build_garmin_coverage_report
from app.services.training_effect_backfill import recover_training_effect_from_local_sources


def main() -> int:
    db = SessionLocal()
    try:
        recover = "--recover-local" in sys.argv
        data_dir = Path(settings.DATA_DIR)
        fit_root = Path(settings.FIT_DATA_DIR or (data_dir / "fit"))
        if recover:
            report = recover_training_effect_from_local_sources(db, data_dir=fit_root.parent)
        else:
            report = build_garmin_coverage_report(db)
        fit_files = 0
        if fit_root.exists():
            fit_files = sum(1 for _ in fit_root.rglob("*.fit"))
        payload = {
            "database": "configured",
            "garmin_calls": 0,
            "fit_files_found": fit_files,
            "live_garmin_verified": False,
            "report": report,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
