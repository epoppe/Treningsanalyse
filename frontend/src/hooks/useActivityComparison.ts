"use client";

import { useQuery } from "@tanstack/react-query";
import type { Activity } from "@/types";
import type { FitRecord } from "@/utils/activityComparison";

function apiBase(): string {
  if (typeof window !== "undefined") return "";
  return process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";
}

function apiUrl(path: string): string {
  return `${apiBase().replace(/\/$/, "")}${path}`;
}

export const activityComparisonKeys = {
  details: (activityId: string) => ["activity-details", activityId] as const,
  aggregates: (currentId: string, comparisonId: string) =>
    ["activity-comparison-aggregates", currentId, comparisonId] as const,
};

export function useComparisonDetails(activityId: string | null) {
  return useQuery({
    queryKey: activityComparisonKeys.details(activityId || ""),
    enabled: Boolean(activityId),
    staleTime: 5 * 60 * 1000,
    gcTime: 10 * 60 * 1000,
    queryFn: async (): Promise<FitRecord[] | null> => {
      const response = await fetch(apiUrl(`/api/activities/${activityId}/details`));
      if (response.status === 404) return null;
      if (!response.ok) throw new Error("Kunne ikke hente FIT-detaljer for sammenligningen");
      const data = await response.json();
      if (!Array.isArray(data) || data.length === 0) return null;
      return data as FitRecord[];
    },
  });
}

export function useComparisonAggregates(currentId: string, comparisonId: string | null) {
  return useQuery({
    queryKey: activityComparisonKeys.aggregates(currentId, comparisonId || ""),
    enabled: Boolean(currentId && comparisonId),
    staleTime: 5 * 60 * 1000,
    gcTime: 10 * 60 * 1000,
    queryFn: async (): Promise<{ current: Activity | null; previous: Activity | null }> => {
      const ids = `${encodeURIComponent(currentId)},${encodeURIComponent(comparisonId || "")}`;
      const response = await fetch(apiUrl(`/api/activities?activity_ids=${ids}`));
      if (!response.ok) throw new Error("Kunne ikke hente aktivitetsverdier for sammenligningen");
      const rows = (await response.json()) as Activity[];
      const byId = new Map(rows.map((row) => [String(row.activityId), row]));
      return {
        current: byId.get(String(currentId)) ?? null,
        previous: byId.get(String(comparisonId)) ?? null,
      };
    },
  });
}
