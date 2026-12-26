"use client";

import { useQuery } from "@tanstack/react-query";
import { todayApi } from "@/dashboard/todayApi";
import { COCKPIT_QUERY_DEFAULTS } from "@/lib/cockpitQueryDefaults";

export const todayKeys = {
  all: ["today"] as const,
  dashboard: (date?: string) => [...todayKeys.all, "dashboard", date || "today"] as const,
  week: (date?: string) => [...todayKeys.all, "week", date || "today"] as const,
  quality: (date?: string) => [...todayKeys.all, "quality", date || "today"] as const,
};

function coachingPending(status?: string) {
  return status === "REFRESHING" || status === "MISSING" || status === "STALE" || status === "pending";
}

export function useTodayDashboard(date?: string, enabled = true) {
  return useQuery({
    queryKey: todayKeys.dashboard(date),
    queryFn: ({ signal }) => todayApi.today(date, false, signal),
    enabled,
    refetchInterval: (query) => (coachingPending(query.state.data?.coaching_status) ? 2000 : false),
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
