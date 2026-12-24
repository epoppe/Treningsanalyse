"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

export interface RouteMatch {
  activityId: string;
  activityName?: string | null;
  startTime?: string | null;
  distanceM?: number | null;
  durationS?: number | null;
  elapsedDurationS?: number | null;
  movingDurationS?: number | null;
  averagePace?: number | null;
  averageHeartRate?: number | null;
  maxHeartRate?: number | null;
  temperature?: number | null;
  elevationGainM?: number | null;
  similarity?: number | null;
  direction?: string | null;
  coverage?: number | null;
  medianDistanceM?: number | null;
  sportType?: string | null;
  secure?: boolean;
  comparable?: boolean;
  gpsQuality?: string | null;
  reverseDirection?: boolean;
}

export interface RouteMatchPayload {
  status: string;
  activityId: string;
  routeId?: string | null;
  routeName?: string | null;
  routeQuality?: string | null;
  qualityScore?: number | null;
  gpsCoverage?: number | null;
  matchCount?: number;
  direction?: string | null;
  message?: string | null;
  previousActivityId?: string | null;
  previousActivityAt?: string | null;
  referenceTemperature?: number | null;
  matches?: RouteMatch[];
  statistics?: RouteStatistics | null;
  index?: { status?: string; processed?: number; total?: number };
}

export interface RouteStatistics {
  status: string;
  routeId: string;
  routeName?: string;
  activityCount?: number;
  rankedCount?: number;
  timeBasis?: string;
  bestTimeS?: number | null;
  bestActivityId?: string | null;
  averageTimeS?: number | null;
  medianTimeS?: number | null;
  bestPaceSPerKm?: number | null;
  averageHeartRate?: number | null;
  bestLast12MonthsTimeS?: number | null;
  placement?: number | null;
  deltaBestS?: number | null;
  deltaPreviousS?: number | null;
  previousActivityId?: string | null;
  firstActivityAt?: string | null;
  lastActivityAt?: string | null;
}

async function readJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    throw new Error(`API-feil (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export function useRouteMatches(activityId: string) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["route-matches", activityId],
    enabled: Boolean(activityId),
    queryFn: () => readJson<RouteMatchPayload>(`/api/activities/${activityId}/route-matches`),
    refetchInterval: (current) => {
      const status = current.state.data?.status;
      return status === "indexing" || status === "not_indexed" ? 2000 : false;
    },
  });

  const rebuild = useMutation({
    mutationFn: () => readJson("/api/routes/index/rebuild", { method: "POST" }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["route-matches", activityId] });
    },
  });

  return { query, rebuild };
}

export function useRouteGeometry(activityId: string, compareId: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ["route-geometry", activityId, compareId],
    enabled: enabled && Boolean(activityId),
    queryFn: () =>
      readJson<{
        status: string;
        points: number[][];
        comparison?: { points: number[][]; deviationsM: number[] };
      }>(
        `/api/activities/${activityId}/route-geometry${compareId ? `?compare_id=${compareId}` : ""}`,
      ),
  });
}
