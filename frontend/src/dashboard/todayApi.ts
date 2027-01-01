import type { DataQualityOverview, PlannedSession, TodayDashboardPayload } from "@/types/today";
import type {
  ComparableSessionsPayload,
  HistoricalSupportPayload,
  PostSyncSummaryPayload,
  RecommendationHistoryPayload,
  WhatChangedPayload,
} from "@/types/dashboard";
import { readApiError } from "@/utils/apiError";

async function getJson<T>(url: string, fallback: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(url, { headers: { Accept: "application/json" }, signal });
  if (!res.ok) {
    throw await readApiError(res, fallback);
  }
  return res.json() as Promise<T>;
}

export const todayApi = {
  today: (date?: string, persist = false, signal?: AbortSignal) => {
    const params = new URLSearchParams();
    if (date) params.set("target_date", date);
    if (persist) params.set("persist", "true");
    const q = params.toString();
    return getJson<TodayDashboardPayload>(
      `/api/dashboard/today${q ? `?${q}` : ""}`,
      "Kunne ikke hente dagens anbefaling.",
      signal,
    );
  },
  week: (date?: string, signal?: AbortSignal) => {
    const params = new URLSearchParams();
    if (date) params.set("target_date", date);
    const q = params.toString();
    return getJson<{ week_objective?: string; sessions?: PlannedSession[]; status?: string }>(
      `/api/dashboard/today/week${q ? `?${q}` : ""}`,
      "Kunne ikke hente ukeplanen.",
      signal,
    );
  },
  status: (date?: string, signal?: AbortSignal) => {
    const params = new URLSearchParams();
    if (date) params.set("target_date", date);
    const q = params.toString();
    return getJson<{
      coaching_status?: string;
      cache_status?: string;
      job_id?: string | null;
      last_successful_at?: string | null;
      data_version?: string;
    }>(
      `/api/dashboard/today/status${q ? `?${q}` : ""}`,
      "Kunne ikke hente anbefalingsstatus.",
      signal,
    );
  },
  saveCheck: (payload: Record<string, unknown>, date?: string) => {
    const params = new URLSearchParams();
    if (date) params.set("target_date", date);
    const q = params.toString();
    return fetch(`/api/dashboard/today/check${q ? `?${q}` : ""}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(payload),
    }).then(async (res) => {
      if (!res.ok) throw await readApiError(res, "Kunne ikke lagre dagsjekken.");
      return res.json();
    });
  },
  retry: (date?: string) => {
    const params = new URLSearchParams();
    if (date) params.set("target_date", date);
    const q = params.toString();
    return fetch(`/api/dashboard/today/retry${q ? `?${q}` : ""}`, { method: "POST" }).then(async (res) => {
      if (!res.ok) throw await readApiError(res, "Kunne ikke starte ny beregning.");
      return res.json();
    });
  },
  dataQuality: (date?: string, signal?: AbortSignal) => {
    const params = new URLSearchParams();
    if (date) params.set("target_date", date);
    const q = params.toString();
    return getJson<DataQualityOverview>(
      `/api/dashboard/data-quality${q ? `?${q}` : ""}`,
      "Kunne ikke hente datakvalitet.",
      signal,
    );
  },
  whatChanged: (refresh = true, wait = false, signal?: AbortSignal) =>
    getJson<WhatChangedPayload>(
      `/api/dashboard/what-changed?refresh=${refresh ? "true" : "false"}&wait=${wait ? "true" : "false"}`,
      "Kunne ikke hente endringer siden sist.",
      signal,
    ),
  postSyncSummary: (activityId: string) =>
    getJson<PostSyncSummaryPayload>(
      `/api/dashboard/post-sync-summary?activity_id=${encodeURIComponent(activityId)}`,
      "Kunne ikke hente øktoppsummeringen.",
    ),
  recommendationHistory: (limit = 30, execution?: string) => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (execution && execution !== "all") params.set("execution", execution);
    return getJson<RecommendationHistoryPayload>(
      `/api/dashboard/recommendation-history?${params.toString()}`,
      "Kunne ikke hente anbefalingshistorikken.",
    );
  },
  decisionHistoricalSupport: (workoutType?: string, date?: string) => {
    const params = new URLSearchParams();
    if (workoutType) params.set("workout_type", workoutType);
    if (date) params.set("target_date", date);
    const q = params.toString();
    return getJson<HistoricalSupportPayload>(
      `/api/dashboard/decision-historical-support${q ? `?${q}` : ""}`,
      "Kunne ikke hente sammenligningsgrunnlaget.",
    );
  },
  comparableSessions: (activityId: string) =>
    getJson<ComparableSessionsPayload>(
      `/api/dashboard/comparable-sessions?activity_id=${encodeURIComponent(activityId)}`,
      "Kunne ikke hente sammenlignbare økter.",
    ),
};
