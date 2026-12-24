"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/utils/api";

export const garminCoverageKeys = {
  all: ["garmin-coverage"] as const,
};

export const GARMIN_COVERAGE_STALE_MS = 5 * 60 * 1000;

export function useGarminCoverage(enabled: boolean) {
  return useQuery({
    queryKey: garminCoverageKeys.all,
    queryFn: () => api.getGarminCoverage(),
    enabled,
    staleTime: GARMIN_COVERAGE_STALE_MS,
    gcTime: 30 * 60 * 1000,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    retry: 1,
  });
}
