"use client";

import { useQuery } from "@tanstack/react-query";
import type { RouteStatistics } from "./useRouteMatches";

export function useRouteStatistics(routeId: string | null | undefined, activityId: string) {
  return useQuery({
    queryKey: ["route-statistics", routeId, activityId],
    enabled: Boolean(routeId),
    queryFn: async () => {
      const response = await fetch(`/api/routes/${routeId}/statistics?activity_id=${activityId}`);
      if (!response.ok) throw new Error(`API-feil (${response.status})`);
      return response.json() as Promise<RouteStatistics>;
    },
  });
}
