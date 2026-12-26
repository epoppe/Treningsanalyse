"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/utils/api";

export const dataQualityKeys = {
  overview: ["data-quality", "overview"] as const,
  matrix: (grain: string, value: string) => ["data-quality", "matrix", grain, value] as const,
  health: ["data-quality", "health"] as const,
  readiness: ["data-quality", "readiness"] as const,
  deviations: (severity: string, action: string) => ["data-quality", "deviations", severity, action] as const,
  activity: (activityId: string) => ["data-quality", "activity", activityId] as const,
  repairSummary: ["data-quality", "repair", "summary"] as const,
  repairSummaryPeriod: (startDate: string, endDate: string) =>
    ["data-quality", "repair", "summary", startDate, endDate] as const,
  repairHistory: ["data-quality", "repair", "history"] as const,
  repairStatus: (jobId: string) => ["data-quality", "repair", "status", jobId] as const,
};

const STALE_MS = 5 * 60 * 1000;

export function useDataQualityOverview(enabled: boolean) {
  return useQuery({
    queryKey: dataQualityKeys.overview,
    queryFn: () => api.getDataQualityOverview(),
    enabled,
    staleTime: STALE_MS,
    refetchOnWindowFocus: false,
    retry: 1,
  });
}

export function useDataQualityMatrix(enabled: boolean, grain: string, value: string) {
  return useQuery({
    queryKey: dataQualityKeys.matrix(grain, value),
    queryFn: () => api.getDataQualityMatrix({ grain, value }),
    enabled,
    staleTime: STALE_MS,
    refetchOnWindowFocus: false,
    retry: 1,
  });
}

export function useDataQualityHealth(enabled: boolean) {
  return useQuery({
    queryKey: dataQualityKeys.health,
    queryFn: () => api.getDataQualityHealth(),
    enabled,
    staleTime: STALE_MS,
    refetchOnWindowFocus: false,
    retry: 1,
  });
}

export function useDataQualityReadiness(enabled: boolean) {
  return useQuery({
    queryKey: dataQualityKeys.readiness,
    queryFn: () => api.getDataQualityReadiness(),
    enabled,
    staleTime: STALE_MS,
    refetchOnWindowFocus: false,
    retry: 1,
  });
}

export function useDataQualityDeviations(enabled: boolean, severity: string, action: string) {
  return useQuery({
    queryKey: dataQualityKeys.deviations(severity, action),
    queryFn: () =>
      api.getDataQualityDeviations({
        limit: 50,
        offset: 0,
        ...(severity ? { severity } : {}),
        ...(action ? { action } : {}),
      }),
    enabled,
    staleTime: STALE_MS,
    refetchOnWindowFocus: false,
    retry: 1,
  });
}

export function useDataRepairSummary(enabled: boolean, startDate?: string, endDate?: string) {
  return useQuery({
    queryKey: startDate && endDate
      ? dataQualityKeys.repairSummaryPeriod(startDate, endDate)
      : dataQualityKeys.repairSummary,
    queryFn: () => api.getDataRepairSummary(startDate, endDate),
    enabled,
    staleTime: STALE_MS,
    refetchOnWindowFocus: false,
    retry: 1,
  });
}

export function useDataQualityActivity(activityId: string, enabled: boolean) {
  return useQuery({
    queryKey: dataQualityKeys.activity(activityId),
    queryFn: () => api.getDataQualityActivity(activityId),
    enabled: enabled && Boolean(activityId),
    staleTime: STALE_MS,
    refetchOnWindowFocus: false,
    retry: 1,
  });
}
