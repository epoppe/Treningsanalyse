"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

export interface SegmentEffort {
  effortId: string;
  segmentId: string;
  activityId: string;
  passageNumber: number;
  startTimestamp?: string | null;
  endTimestamp?: string | null;
  elapsedSeconds?: number | null;
  equalLengthSeconds?: number | null;
  comparisonDistanceM?: number | null;
  actualDistanceM?: number | null;
  pace?: number | null;
  averageHr?: number | null;
  cadence?: number | null;
  power?: number | null;
  temperature?: number | null;
  distanceBeforeM?: number | null;
  quality?: string | null;
  flags?: string[];
  approved?: boolean;
  rankable?: boolean;
}

export interface ActivitySegmentRow {
  segmentId: string;
  name: string;
  distanceM: number;
  averageGrade?: number | null;
  topography?: string | null;
  direction?: string | null;
  passageCount: number;
  elapsedSeconds?: number | null;
  pace?: number | null;
  averageHr?: number | null;
  historicalPassages?: number;
  quality?: string | null;
  approved?: boolean;
  flags?: string[];
  startTimestamp?: string | null;
  endTimestamp?: string | null;
  efforts: SegmentEffort[];
}

export interface ActivitySegmentsPayload {
  status: string;
  activityId: string;
  segmentCount?: number;
  highQualityCount?: number;
  limitedQualityCount?: number;
  segments: ActivitySegmentRow[];
  message?: string;
}

export interface ComparableSegmentPassage {
  effortId: string;
  activityId: string;
  activityName?: string | null;
  date?: string | null;
  passageNumber: number;
  equalLengthSeconds: number;
  distanceM: number;
  pace?: number | null;
  current: boolean;
}

export interface ComparableSegmentRow {
  segmentId: string;
  name: string;
  distanceM: number;
  currentEffortId: string;
  currentEqualLengthSeconds: number;
  passageCount: number;
  passages: ComparableSegmentPassage[];
}

export interface ComparableSegmentsPayload {
  status: string;
  activityId: string;
  segmentCount?: number;
  segments: ComparableSegmentRow[];
}

async function readJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    throw new Error(`API-feil (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export function useActivitySegments(activityId: string) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["activity-segments", activityId],
    queryFn: () => readJson<ActivitySegmentsPayload>(`/api/activities/${activityId}/segments`),
    enabled: Boolean(activityId),
  });
  const discover = useMutation({
    mutationFn: () => readJson("/api/segments/discover", { method: "POST" }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["activity-segments", activityId] });
    },
  });
  return { query, discover };
}

export function useComparableSegments(activityId: string) {
  return useQuery({
    queryKey: ["activity-comparable-segments", activityId],
    queryFn: () => readJson<ComparableSegmentsPayload>(`/api/activities/${activityId}/comparable-segments`),
    enabled: Boolean(activityId),
    refetchInterval: (query) => (query.state.data?.status === "computing" ? 2000 : false),
  });
}
