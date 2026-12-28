"use client";

import { useQuery } from "@tanstack/react-query";
import { todayApi } from "@/dashboard/todayApi";
import { COCKPIT_QUERY_DEFAULTS } from "@/lib/cockpitQueryDefaults";

export const todayKeys = {
  all: ["today"] as const,
  dashboard: (date?: string) => [...todayKeys.all, "dashboard", date || "today"] as const,
  status: (date?: string) => [...todayKeys.all, "status", date || "today"] as const,
  week: (date?: string) => [...todayKeys.all, "week", date || "today"] as const,
  quality: (date?: string) => [...todayKeys.all, "quality", date || "today"] as const,
};

export function coachingPending(status?: string) {
  return status === "REFRESHING" || status === "MISSING" || status === "STALE" || status === "QUEUED" || status === "pending";
}

export function coachingTerminal(status?: string) {
  return status === "READY" || status === "FAILED" || status === "TIMEOUT";
}

function documentVisible() {
  return typeof document === "undefined" || document.visibilityState !== "hidden";
}

export function useTodayDashboard(date?: string, enabled = true) {
  return useQuery({
    queryKey: todayKeys.dashboard(date),
    queryFn: ({ signal }) => todayApi.today(date, false, signal),
    enabled,
    ...COCKPIT_QUERY_DEFAULTS,
  });
}

export function useTodayStatus(date?: string, enabled = true) {
  return useQuery({
    queryKey: todayKeys.status(date),
    queryFn: ({ signal }) => todayApi.status(date, signal),
    enabled,
    refetchInterval: (query) => {
      if (!documentVisible()) return false;
      return coachingPending(query.state.data?.coaching_status) ? 2000 : false;
    },
    ...COCKPIT_QUERY_DEFAULTS,
  });
}

export function useTodayWeek(date?: string, enabled = true) {
  return useQuery({
    queryKey: todayKeys.week(date),
    queryFn: ({ signal }) => todayApi.week(date, signal),
    enabled,
    ...COCKPIT_QUERY_DEFAULTS,
  });
}

export function useTodayDataQuality(date?: string, enabled = true) {
  return useQuery({
    queryKey: todayKeys.quality(date),
    queryFn: ({ signal }) => todayApi.dataQuality(date, signal),
    enabled,
    ...COCKPIT_QUERY_DEFAULTS,
  });
}
