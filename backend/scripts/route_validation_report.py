"""Lokal valideringsrapport for GPS-rutegjenkjenning.

Kjør fra backend:
    .venv/bin/python scripts/route_validation_report.py

Rapporten bruker lagrede fingeravtrykk og skriver ikke GPS-spor til eksterne tjenester.
Precision og recall beregnes bare når en merket fasitfil er oppgitt.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from app.database.session import SessionLocal
from app.database.models.activity import ActivityRouteFingerprint, ActivityRouteMatch
from app.database.models.route import RouteGroup, RouteMembership
from app.services.routes.config import ALGORITHM_VERSION


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="/tmp/route-validation-report.md")
    parser.add_argument("--labels", default="")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        fingerprints = db.query(ActivityRouteFingerprint).filter(
            ActivityRouteFingerprint.method_version == ALGORITHM_VERSION
        ).all()
        groups = db.query(RouteGroup).order_by(RouteGroup.activity_count.desc()).all()
        matches = db.query(ActivityRouteMatch).filter(ActivityRouteMatch.similarity_pct.isnot(None)).all()
        memberships = db.query(RouteMembership).all()
    finally:
        db.close()

    scores = [match.similarity_pct for match in matches if match.similarity_pct is not None]
    buckets = Counter()
    for score in scores:
        if score >= 95:
            buckets["95-100"] += 1
        elif score >= 90:
            buckets["90-94.99"] += 1
        elif score >= 80:
            buckets["80-89.99"] += 1
        elif score >= 65:
            buckets["65-79.99"] += 1
        else:
            buckets["under 65"] += 1

    secure = [match for match in matches if match.secure]
    uncertain = [match for match in matches if match.same_route and not match.secure]
    lines = [
        "# Valideringsrapport for rutegjenkjenning",
        "",
        f"Algoritme: {ALGORITHM_VERSION}",
        f"Indekserte GPS-spor: {len(fingerprints)}",
        f"Rutegrupper: {len(groups)}",
        f"Medlemskap: {len(memberships)}",
        f"Lagrede par: {len(matches)}",
        "",
        "## Fordeling av rutelikhet",
        "",
    ]
    for label in ("95-100", "90-94.99", "80-89.99", "65-79.99", "under 65"):
        lines.append(f"- {label}: {buckets[label]}")
    lines.extend(["", "## Mest brukte ruter", ""])
    for group in groups[:20]:
        lines.append(
            f"- {group.route_id}: {group.user_name or group.auto_name}, "
            f"{group.activity_count} gjennomføringer, representant {group.representative_activity_id}"
        )
    lines.extend(["", "## Sikre treff", ""])
    for match in secure[:10]:
        lines.append(
            f"- {match.activity_id} / {match.matched_activity_id}: "
            f"{match.similarity_pct}, {match.direction}, dekning {match.overlap_quality}"
        )
    lines.extend(["", "## Usikre treff", ""])
    for match in uncertain[:10]:
        lines.append(
            f"- {match.activity_id} / {match.matched_activity_id}: "
            f"{match.similarity_pct}, {match.direction}"
        )
    lines.extend(
        [
            "",
            "## Precision og recall",
            "",
        ]
    )
    if not args.labels:
        lines.append(
            "Precision og recall er ikke rapportert. Det finnes ikke et uavhengig merket fasitgrunnlag i denne kjøringen."
        )
    else:
        labels = json.loads(Path(args.labels).read_text())
        lines.append(f"Merket fasit inneholder {len(labels)} par. Beregning krever manuell gjennomgang av etikettene.")
    lines.extend(
        [
            "",
            "## Visuell kontroll",
            "",
            "Bruk `GET /api/activities/{id}/route-geometry?compare_id=` for å hente forenklet geometri lokalt.",
            "Aktivitetssiden viser referanse, overlapp og avvik uten eksterne kartkall.",
            "",
        ]
    )
    Path(args.output).write_text("\n".join(lines), encoding="utf-8")
    print(args.output)


if __name__ == "__main__":
    main()
