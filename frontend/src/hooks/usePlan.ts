"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { planApi } from "@/dashboard/planApi";
import { COCKPIT_QUERY_DEFAULTS } from "@/lib/cockpitQueryDefaults";

export const planKeys = {
  all: ["plan"] as const,
  dashboard: (date?: string) => [...planKeys.all, "dashboard", date || "today"] as const,
};

function planPending(status?: string) {
  return status === "REFRESHING" || status === "QUEUED" || status === "STALE" || status === "MISSING";
}

function documentVisible() {
  return typeof document === "undefined" || document.visibilityState !== "hidden";
}

export function usePlan(date?: string) {
  return useQuery({
    queryKey: planKeys.dashboard(date),
    queryFn: ({ signal }) => planApi.plan(date, 5, signal),
    placeholderData: keepPreviousData,
    refetchInterval: (query) => {
      if (!documentVisible()) return false;
      return planPending(query.state.data?.plan_status) ? 2000 : false;
    },
    ...COCKPIT_QUERY_DEFAULTS,
  });
}
