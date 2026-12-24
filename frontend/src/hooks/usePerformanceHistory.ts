"use client";

import { useQuery } from "@tanstack/react-query";

export interface PerformanceFilters {
  preset: string;
  asOf: string;
  dateFrom: string;
  dateTo: string;
  referenceFrom: string;
  referenceTo: string;
  targetHr: string;
  targetSpeed: string;
  targetPace: string;
  method: string;
  segmentId: string;
  routeId: string;
  activityType: string;
  distanceM: string;
  grouping: string;
}

export const DEFAULT_FILTERS: PerformanceFilters = {
  preset: "90",
  asOf: "",
  dateFrom: "",
  dateTo: "",
  referenceFrom: "",
  referenceTo: "",
  targetHr: "145",
  targetSpeed: "12",
  targetPace: "",
  method: "direct",
  segmentId: "",
  routeId: "",
  activityType: "",
  distanceM: "600",
  grouping: "distance",
};

export function performanceQuery(filters: PerformanceFilters): string {
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([key, value]) => {
    if (!value) return;
    const apiKey = key.replace(/[A-Z]/g, (letter) => `_${letter.toLowerCase()}`);
    params.set(apiKey === "as_of" ? "as_of" : apiKey, value);
  });
  return params.toString();
}

async function readJson<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) {
    throw new Error(`Kunne ikke hente formutvikling (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export function usePerformanceEndpoint<T>(path: string, filters: PerformanceFilters, enabled = true) {
  const query = performanceQuery(filters);
  return useQuery({
    queryKey: ["performance-history", path, query],
    queryFn: () => readJson<T>(`/api/analysis/performance/${path}?${query}`),
    enabled,
    staleTime: 60_000,
  });
}
