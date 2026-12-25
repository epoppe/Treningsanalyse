"use client";

import { useEffect, useRef } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { JOB_ACTIVE_STATUSES, JOB_TERMINAL_STATUSES } from "@/utils/statusLabels";
import { isValidCustomPeriod } from "@/utils/displayFormat";

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`/api${path}`);
  if (!response.ok) {
    throw new Error(`Kunne ikke hente ${path}`);
  }
  return response.json() as Promise<T>;
}

function periodReady(period: string, dateFrom?: string, dateTo?: string) {
  if (period !== "CUSTOM_PERIOD") return true;
  return isValidCustomPeriod(dateFrom, dateTo);
}

function withPeriod(path: string, period: string, dateFrom?: string, dateTo?: string, qualityStatus?: string) {
  const params = new URLSearchParams({ period });
  if (dateFrom) params.set("date_from", dateFrom);
  if (dateTo) params.set("date_to", dateTo);
  if (qualityStatus) params.set("quality_status", qualityStatus);
  return `${path}?${params.toString()}`;
}

export function useRecordsOverview(enabled = true) {
  return useQuery({
    queryKey: ["records", "overview"],
    queryFn: () => getJson<any>("/records/overview"),
    enabled,
  });
}

export function useRecordDistances(
  period: string,
  dateFrom?: string,
  dateTo?: string,
  qualityStatus?: string,
  enabled = true,
) {
  return useQuery({
    queryKey: ["records", "distances", period, dateFrom, dateTo, qualityStatus],
    queryFn: () => getJson<any>(withPeriod("/records/distances", period, dateFrom, dateTo, qualityStatus)),
    enabled: enabled && periodReady(period, dateFrom, dateTo),
  });
}

export function useRecordRanking(
  definitionId: string | null,
  mode: string,
  period = "ALL_TIME",
  dateFrom?: string,
  dateTo?: string,
  enabled = true,
) {
  const params = new URLSearchParams({ limit: "25", ranking_mode: mode, period });
  if (dateFrom) params.set("date_from", dateFrom);
  if (dateTo) params.set("date_to", dateTo);
  return useQuery({
    queryKey: ["records", "ranking", definitionId, mode, period, dateFrom, dateTo],
    enabled: enabled && Boolean(definitionId) && periodReady(period, dateFrom, dateTo),
    queryFn: () => getJson<any>(`/records/${definitionId}/ranking?${params.toString()}`),
  });
}

export function useRecordCategory(
  path: string,
  period: string,
  dateFrom?: string,
  dateTo?: string,
  enabled = true,
) {
  return useQuery({
    queryKey: ["records", path, period, dateFrom, dateTo],
    queryFn: () => getJson<any>(withPeriod(path, period, dateFrom, dateTo)),
    enabled: enabled && periodReady(period, dateFrom, dateTo),
  });
}

export function useRecordHistory(definitionId: string | null, enabled = true) {
  return useQuery({
    queryKey: ["records", "history", definitionId],
    enabled: enabled && Boolean(definitionId),
    queryFn: () => getJson<any>(`/records/${definitionId}/history`),
  });
}

export function useRecordReview(enabled = true) {
  return useQuery({
    queryKey: ["records", "review"],
    queryFn: () => getJson<any>("/records/review"),
    enabled,
  });
}

export function useRecordMilestones(enabled = true) {
  return useQuery({
    queryKey: ["records", "milestones"],
    queryFn: () => getJson<any>("/records/milestones"),
    enabled,
  });
}

export function useRecordAge(enabled = true) {
  return useQuery({
    queryKey: ["records", "age"],
    queryFn: () => getJson<any>("/records/age"),
    enabled,
  });
}

export function useRecordMatrix(by: string, enabled = true) {
  return useQuery({
    queryKey: ["records", "matrix", by],
    queryFn: () => getJson<any>(`/records/matrix?by=${by}`),
    enabled,
  });
}

export function useActivityAchievements(activityId: string) {
  return useQuery({
    queryKey: ["records", "achievements", activityId],
    queryFn: () => getJson<any>(`/activities/${activityId}/achievements`),
  });
}

export function useRecentAchievements() {
  return useQuery({ queryKey: ["records", "recent"], queryFn: () => getJson<any>("/records/recent") });
}

export function useRecordIndexStatus(enabled = true) {
  const client = useQueryClient();
  const previous = useRef<string | null>(null);
  const query = useQuery({
    queryKey: ["records", "index"],
    queryFn: () => getJson<any>("/records/index/status"),
    enabled,
    refetchInterval: (current) => {
      if (typeof document !== "undefined" && document.hidden) return false;
      const status = current.state.data?.status;
      return JOB_ACTIVE_STATUSES.has(status) ? 4000 : false;
    },
    refetchIntervalInBackground: false,
  });

  useEffect(() => {
    const status = query.data?.status as string | undefined;
    if (!status) return;
    if (previous.current && JOB_ACTIVE_STATUSES.has(previous.current) && JOB_TERMINAL_STATUSES.has(status)) {
      void client.invalidateQueries({ queryKey: ["records"] });
    }
    previous.current = status;
  }, [client, query.data?.status]);

  return query;
}

export function useRebuildRecords() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const response = await fetch("/api/records/index/rebuild", { method: "POST" });
      if (!response.ok) throw new Error("Kunne ikke starte rekordanalyse");
      return response.json();
    },
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["records", "index"] });
    },
  });
}

export function useRecordOverride() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ candidateId, action, comment }: { candidateId: string; action: string; comment?: string }) => {
      const response = await fetch(`/api/records/candidates/${candidateId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, comment }),
      });
      if (!response.ok) throw new Error("Kunne ikke lagre rekordbeslutning");
      return response.json();
    },
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["records"] });
    },
  });
}
