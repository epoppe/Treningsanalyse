"use client";

import { keepPreviousData, useQueries, useQuery } from "@tanstack/react-query";
import type { Activity } from "@/types";
import type { FitRecord } from "@/utils/activityComparison";

const DETAIL_CONCURRENCY = 2;
let activeDetailCalls = 0;
const detailWaiters: Array<() => void> = [];

function apiBase(): string {
  if (typeof window !== "undefined") return "";
  return process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";
}

function apiUrl(path: string): string {
  return `${apiBase().replace(/\/$/, "")}${path}`;
}

async function withDetailSlot<T>(task: () => Promise<T>): Promise<T> {
  if (activeDetailCalls >= DETAIL_CONCURRENCY) {
    await new Promise<void>((resolve) => {
      detailWaiters.push(resolve);
    });
  }
  activeDetailCalls += 1;
  try {
    return await task();
  } finally {
    activeDetailCalls -= 1;
    const next = detailWaiters.shift();
    if (next) next();
  }
}

export const activityComparisonKeys = {
  details: (activityId: string) => ["activity-details", activityId] as const,
  aggregates: (activityIds: string[]) => ["activity-comparison-aggregates", ...activityIds] as const,
};

async function fetchComparisonDetails(activityId: string): Promise<FitRecord[] | null> {
  return withDetailSlot(async () => {
    const response = await fetch(apiUrl(`/api/activities/${activityId}/details`));
    if (response.status === 404) return null;
    if (!response.ok) throw new Error("Kunne ikke hente FIT-detaljer for sammenligningen");
    const data = await response.json();
    if (!Array.isArray(data) || data.length === 0) return null;
    return data as FitRecord[];
  });
}

export function useComparisonDetails(activityId: string | null) {
  return useQuery({
    queryKey: activityComparisonKeys.details(activityId || ""),
    enabled: Boolean(activityId),
    staleTime: 5 * 60 * 1000,
    gcTime: 10 * 60 * 1000,
    queryFn: () => fetchComparisonDetails(activityId || ""),
  });
}

export function useComparisonDetailsList(activityIds: string[]) {
  return useQueries({
    queries: activityIds.map((activityId) => ({
      queryKey: activityComparisonKeys.details(activityId),
      enabled: Boolean(activityId),
      staleTime: 5 * 60 * 1000,
      gcTime: 10 * 60 * 1000,
      queryFn: () => fetchComparisonDetails(activityId),
    })),
  });
}

export function useComparisonAggregates(currentId: string, comparisonIds: string[]) {
  const ids = [currentId, ...comparisonIds.filter((id) => id && id !== currentId)];
  return useQuery({
    queryKey: activityComparisonKeys.aggregates(ids),
    enabled: Boolean(currentId && comparisonIds.length > 0),
    staleTime: 5 * 60 * 1000,
    gcTime: 10 * 60 * 1000,
    placeholderData: keepPreviousData,
    queryFn: async (): Promise<Record<string, Activity | null>> => {
      const query = ids.map((id) => encodeURIComponent(id)).join(",");
      const response = await fetch(apiUrl(`/api/activities?activity_ids=${query}`));
      if (!response.ok) throw new Error("Kunne ikke hente aktivitetsverdier for sammenligningen");
      const rows = (await response.json()) as Activity[];
      const byId = new Map(rows.map((row) => [String(row.activityId), row]));
      return Object.fromEntries(ids.map((id) => [id, byId.get(String(id)) ?? null]));
    },
  });
}
