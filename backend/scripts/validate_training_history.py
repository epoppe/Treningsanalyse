"""Skrivebeskyttet historisk datakvalitetsanalyse mot lokal database.

Ingen Garmin-kall, ingen modelltrening, ingen etterfylling og ingen rekordendring.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import settings
from app.database.readonly_session import readonly_session
from app.services.data_quality.quality_report_service import build_full_report, build_overview
from app.storage import DataStorage


def _parse_date(value: str | None):
    if not value:
        return None
    return date.fromisoformat(value)


def to_markdown(report: dict) -> str:
    overview = report.get("overview") or report
    lines = [
        "# Historisk datakvalitet",
        "",
        f"- Aktiviteter: {overview.get('activity_count')}",
        f"- Løpeaktiviteter: {overview.get('running_count')}",
        f"- Aktivitetsdager: {overview.get('activity_days')}",
        f"- Første aktivitet: {overview.get('first_activity')}",
        f"- Siste aktivitet: {overview.get('last_activity')}",
        f"- Garmin-kall: {overview.get('garmin_calls', 0)}",
        "",
        "## Dekning",
    ]
    for metric in overview.get("metrics") or []:
        coverage = metric.get("coverage_pct")
        coverage_text = "ikke relevant" if coverage is None else f"{coverage} %"
        lines.append(
            f"- {metric.get('label') or metric.get('metric_id')}: "
            f"{metric.get('available_count')} av {metric.get('eligible_count')} ({coverage_text})"
        )
    return "\n".join(lines) + "\n"


def _period_bounds(args: argparse.Namespace) -> tuple[date | None, date | None]:
    date_from = _parse_date(args.date_from)
    date_to = _parse_date(args.date_to)
    if args.year:
        date_from = date_from or date(args.year, 1, 1)
        date_to = date_to or date(args.year, 12, 31)
    return date_from, date_to


def main() -> int:
    parser = argparse.ArgumentParser(description="Skrivebeskyttet historisk datakvalitet")
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--year", type=int)
    parser.add_argument("--date-from")
    parser.add_argument("--date-to")
    parser.add_argument("--activity-type")
    parser.add_argument("--include-sensor-analysis", action="store_true")
    parser.add_argument("--include-record-audit", action="store_true")
    parser.add_argument("--output")
    parser.add_argument("--format", choices=("json", "markdown"), default="json")
    args = parser.parse_args()
    date_from, date_to = _period_bounds(args)

    db, engine = readonly_session()
    try:
        storage = None
        if args.full or args.include_sensor_analysis:
            storage = DataStorage(settings.DATA_DIR)
        if args.full or args.include_sensor_analysis or args.include_record_audit:
            report = build_full_report(
                db,
                storage,
                include_series=args.full or args.include_sensor_analysis,
                include_record_audit=args.include_record_audit or args.full,
                date_from=date_from,
                date_to=date_to,
                activity_type=args.activity_type,
            )
        else:
            report = {
                "overview": build_overview(
                    db,
                    use_cache=False,
                    date_from=date_from,
                    date_to=date_to,
                    activity_type=args.activity_type,
                ),
                "garmin_calls": 0,
                "read_only": True,
            }
        text = json.dumps(report, ensure_ascii=False, indent=2, default=str) if args.format == "json" else to_markdown(report)
        if args.output:
            Path(args.output).write_text(text, encoding="utf-8")
        else:
            print(text)
        return 0
    finally:
        db.close()
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
