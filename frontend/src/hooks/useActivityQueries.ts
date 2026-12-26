"use client";

import { useQuery } from "@tanstack/react-query";
import type { Activity } from "@/types";
import type { AsyncLoadState } from "@/utils/metricState";

export const activityKeys = {
  all: ["activity"] as const,
  latest: () => ["activity", "latest"] as const,
  summary: (id: string) => ["activity", id, "summary"] as const,
  details: (id: string) => ["activity", id, "details"] as const,
  list: (params: string) => ["activity", "list", params] as const,
};

async function fetchSummary(id: string): Promise<Activity | null> {
  const response = await fetch(`/api/activities?activity_ids=${encodeURIComponent(id)}`);
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`Kunne ikke hente aktivitet (${response.status})`);
  const data = await response.json();
  if (!Array.isArray(data) || data.length === 0) return null;
  return data[0] as Activity;
}

async function fetchDetails(id: string, signal?: AbortSignal): Promise<Record<string, unknown>[]> {
  const response = await fetch(`/api/activities/${id}/details`, { signal });
  if (response.status === 404) return [];
  if (!response.ok) throw new Error(`Kunne ikke hente aktivitetsdetaljer (${response.status})`);
  const data = await response.json();
  return Array.isArray(data) ? data : [];
}

export function useActivitySummary(activityId: string, enabled = true) {
  return useQuery({
    queryKey: activityKeys.summary(activityId),
    queryFn: () => fetchSummary(activityId),
    enabled: enabled && Boolean(activityId),
  });
}

export function useActivityDetails(activityId: string, enabled = true) {
  return useQuery({
    queryKey: activityKeys.details(activityId),
    queryFn: ({ signal }) => fetchDetails(activityId, signal),
    enabled: enabled && Boolean(activityId),
  });
}

export function detailsLoadState(
  enabled: boolean,
  query: { isLoading: boolean; isError: boolean; data?: Record<string, unknown>[] | undefined },
): AsyncLoadState {
  if (!enabled) return "missing";
  if (query.isLoading) return "loading";
  if (query.isError) return "error";
  if (!query.data || query.data.length === 0) return "missing";
  return "ready";
}

export function useActivitySearch(query: string, enabled = true) {
  const params = new URLSearchParams({ limit: "20", offset: "0" });
  if (query.trim()) params.set("q", query.trim());
  return useQuery({
    queryKey: activityKeys.list(params.toString()),
    queryFn: async () => {
      const response = await fetch(`/api/activities?${params.toString()}`);
      if (!response.ok) throw new Error("Kunne ikke søke etter aktiviteter");
      return response.json() as Promise<Activity[]>;
    },
    enabled,
  });
}

export function useLatestActivity() {
  return useQuery({
    queryKey: activityKeys.latest(),
    queryFn: async ({ signal }) => {
      const response = await fetch("/api/activities?limit=1&offset=0", { signal });
      if (!response.ok) throw new Error("Kunne ikke hente siste aktivitet");
      const data = await response.json();
      return Array.isArray(data) && data[0] ? (data[0] as Activity) : null;
    },
  });
}
