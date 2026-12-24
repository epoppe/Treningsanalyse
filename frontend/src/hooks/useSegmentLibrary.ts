"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { SegmentEffort } from "./useActivitySegments";

export interface SegmentSummary {
  segmentId: string;
  name: string;
  distanceM: number;
  averageGrade?: number | null;
  elevationGainM?: number | null;
  topography?: string | null;
  activityCount?: number;
  effortCount?: number;
  bestElapsedSeconds?: number | null;
  medianElapsedSeconds?: number | null;
  lastElapsedSeconds?: number | null;
  lastEffortAt?: string | null;
  favorite?: boolean;
  sourceType?: string;
  quality?: string | null;
}

export interface SegmentLibraryPayload {
  total: number;
  summary: {
    segmentCount: number;
    favoriteCount: number;
    climbCount: number;
    flatCount: number;
    effortCount: number;
  };
  segments: SegmentSummary[];
}

async function readJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || `API-feil (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export function useSegmentLibrary(params: string) {
  return useQuery({
    queryKey: ["segment-library", params],
    queryFn: () => readJson<SegmentLibraryPayload>(`/api/segments?${params}`),
  });
}

export function useSegmentDetail(segmentId: string) {
  return useQuery({
    queryKey: ["segment-detail", segmentId],
    queryFn: () => readJson<Record<string, unknown>>(`/api/segments/${segmentId}`),
    enabled: Boolean(segmentId),
  });
}

export function useSegmentEfforts(segmentId: string) {
  return useQuery({
    queryKey: ["segment-efforts", segmentId],
    queryFn: () => readJson<{ total: number; efforts: SegmentEffort[] }>(`/api/segments/${segmentId}/efforts?limit=200`),
    enabled: Boolean(segmentId),
  });
}

export function useSegmentGeometry(segmentId: string) {
  return useQuery({
    queryKey: ["segment-geometry", segmentId],
    queryFn: () => readJson<{ points: number[][] }>(`/api/segments/${segmentId}/geometry`),
    enabled: Boolean(segmentId),
  });
}

export function useSegmentActions(segmentId: string) {
  const queryClient = useQueryClient();
  const patch = useMutation({
    mutationFn: (body: { name?: string; favorite?: boolean; hidden?: boolean }) =>
      readJson(`/api/segments/${segmentId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["segment-detail", segmentId] });
      void queryClient.invalidateQueries({ queryKey: ["segment-library"] });
    },
  });
  return { patch };
}
