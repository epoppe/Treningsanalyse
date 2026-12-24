"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`/api${path}`);
  if (!response.ok) {
    throw new Error(`Kunne ikke hente ${path}`);
  }
  return response.json() as Promise<T>;
}

export function useRecordsOverview() {
  return useQuery({ queryKey: ["records", "overview"], queryFn: () => getJson<any>("/records/overview") });
}

export function useRecordDistances(period: string, dateFrom?: string, dateTo?: string, qualityStatus?: string) {
  const params = new URLSearchParams({ period });
  if (dateFrom) params.set("date_from", dateFrom);
  if (dateTo) params.set("date_to", dateTo);
  if (qualityStatus) params.set("quality_status", qualityStatus);
  return useQuery({
    queryKey: ["records", "distances", period, dateFrom, dateTo, qualityStatus],
    queryFn: () => getJson<any>(`/records/distances?${params.toString()}`),
  });
}

export function useRecordRanking(definitionId: string | null, mode: string) {
  return useQuery({
    queryKey: ["records", "ranking", definitionId, mode],
    enabled: Boolean(definitionId),
    queryFn: () => getJson<any>(`/records/${definitionId}/ranking?limit=25&ranking_mode=${mode}`),
  });
}

export function useRecordCategory(path: string, period: string) {
  return useQuery({
    queryKey: ["records", path, period],
    queryFn: () => getJson<any>(`${path}?period=${period}`),
  });
}

export function useRecordHistory(definitionId: string | null) {
  return useQuery({
    queryKey: ["records", "history", definitionId],
    enabled: Boolean(definitionId),
    queryFn: () => getJson<any>(`/records/${definitionId}/history`),
  });
}

export function useRecordReview() {
  return useQuery({ queryKey: ["records", "review"], queryFn: () => getJson<any>("/records/review") });
}

export function useRecordMilestones() {
  return useQuery({ queryKey: ["records", "milestones"], queryFn: () => getJson<any>("/records/milestones") });
}

export function useRecordAge() {
  return useQuery({ queryKey: ["records", "age"], queryFn: () => getJson<any>("/records/age") });
}

export function useRecordMatrix(by: string) {
  return useQuery({ queryKey: ["records", "matrix", by], queryFn: () => getJson<any>(`/records/matrix?by=${by}`) });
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

export function useRecordIndexStatus() {
  return useQuery({
    queryKey: ["records", "index"],
    queryFn: () => getJson<any>("/records/index/status"),
    refetchInterval: 4000,
  });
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
      client.invalidateQueries({ queryKey: ["records"] });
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
