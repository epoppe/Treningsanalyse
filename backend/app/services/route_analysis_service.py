"""Kompatibilitetsfasade mot den GPS-baserte ruteindeksen.

Eldre endepunkter og MCP-verktøy bruker fortsatt denne klassen.
Selve matching, gruppering og indeksering ligger i app.services.routes.
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from ..database.models.activity import ActivityRouteFingerprint
from ..storage import DataStorage
from .routes.route_index_service import RouteIndexService


class RouteAnalysisService:
    """Analyserer GPS-spor fra FIT/parquet og lagrer sammenlignbare løperuter."""

    def __init__(self, storage: DataStorage):
        self.storage = storage
        self.index = RouteIndexService(storage)

    def analyze_activity(self, activity_id: str | int, db: Session) -> dict[str, Any]:
        result = self.index.index_activity(activity_id, db)
        status = result.get("status")
        mapped = "ok" if status in {"ok", "unchanged"} else "skipped" if status == "skipped" else status
        matches = []
        if mapped == "ok":
            matches = self.get_activity_matches(activity_id, db, same_route_only=True, limit=200)
        return {
            "status": mapped,
            "activity_id": str(activity_id),
            "route_group_key": result.get("routeId"),
            "same_route_count": len(matches),
            "comparison_count": result.get("comparisonCount", 0),
            "quality_score": result.get("qualityScore"),
            "reason": result.get("reason"),
        }

    def analyze_all_running_routes(self, db: Session, limit: Optional[int] = None) -> dict[str, Any]:
        summary = self.index.rebuild(db, resume=False, limit=limit)
        return {
            "status": "ok",
            "total_activities": summary.get("total", 0),
            "analyzed": summary.get("validGps", 0),
            "skipped": max(0, (summary.get("processed") or 0) - (summary.get("validGps") or 0)),
            "errors": summary.get("errors", 0),
            "results": [],
        }

    def get_activity_matches(
        self,
        activity_id: str | int,
        db: Session,
        *,
        same_route_only: bool = True,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        payload = self.index.activity_matches(str(activity_id), db, limit=limit)
        matches = payload.get("matches") or []
        if not same_route_only:
            matches = matches
        return [
            {
                "activityId": match["activityId"],
                "activityName": match.get("activityName"),
                "startTime": match.get("startTime"),
                "distance": match.get("distanceM"),
                "sameRoute": match.get("sameRoute"),
                "similarityScore": round((match.get("similarity") or 0) / 100.0, 4),
                "reverseDirection": match.get("reverseDirection"),
                "meanDistanceM": match.get("medianDistanceM"),
                "p90DistanceM": None,
                "startDistanceM": None,
                "endDistanceM": None,
                "distanceRatio": None if match.get("distanceSimilarity") is None else 1 - match["distanceSimilarity"],
                "overlapQuality": match.get("coverage"),
            }
            for match in matches[:limit]
        ]

    def list_route_groups(
        self,
        db: Session,
        *,
        min_activities: int = 2,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        listed = self.index.list_routes(db, limit=limit, offset=0)
        groups = []
        for route in listed["routes"]:
            if route["activityCount"] < min_activities:
                continue
            detail = self.index.route_activities(route["routeId"], db)
            activities = detail.get("activities") or []
            groups.append(
                {
                    "routeGroupKey": route["routeId"],
                    "activityCount": route["activityCount"],
                    "latestStartTime": route.get("lastActivityAt"),
                    "activities": [
                        {
                            "activityId": item["activityId"],
                            "activityName": None,
                            "startTime": item.get("startTime"),
                            "distance": item.get("distanceM"),
                        }
                        for item in activities[:10]
                    ],
                }
            )
        return groups[:limit]

    def _haversine_m(self, first, second) -> float:
        from .routes.geo import haversine_m

        return haversine_m(float(first[0]), float(first[1]), float(second[0]), float(second[1]))
