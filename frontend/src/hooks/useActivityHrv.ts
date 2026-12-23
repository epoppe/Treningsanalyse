"use client";

import { useEffect, useRef, useState } from "react";
import { activitiesApi } from "@/utils/api";
import type { Activity } from "@/types";

const CHUNK_SIZE = 100;
const MAX_PARALLEL = 3;
const hrvCache = new Map<string, number | null>();

function lastNightAvg(value: unknown): number | null {
  if (value && typeof value === "object" && "last_night_avg" in value) {
    const last = (value as { last_night_avg?: number | null }).last_night_avg;
    return last ?? null;
  }
  return null;
}

export function useActivityHrv(activities: Activity[]) {
  const [hrvData, setHrvData] = useState<Record<string, number | null | undefined>>({});
  const [isLoadingHrv, setIsLoadingHrv] = useState(false);
  const requestId = useRef(0);

  useEffect(() => {
    const currentRequest = requestId.current + 1;
    requestId.current = currentRequest;

    if (activities.length === 0) {
      setHrvData({});
      setIsLoadingHrv(false);
      return undefined;
    }

    const next: Record<string, number | null | undefined> = {};
    const missing: string[] = [];
    activities.forEach((activity) => {
      const year = new Date(activity.startTimeLocal).getFullYear();
      if (year < 2023) {
        next[activity.activityId] = null;
        return;
      }
      if (hrvCache.has(activity.activityId)) {
        next[activity.activityId] = hrvCache.get(activity.activityId) ?? null;
        return;
      }
      next[activity.activityId] = undefined;
      missing.push(activity.activityId);
    });
    setHrvData(next);

    if (missing.length === 0) {
      setIsLoadingHrv(false);
      return undefined;
    }

    setIsLoadingHrv(true);
    const chunks: string[][] = [];
    for (let i = 0; i < missing.length; i += CHUNK_SIZE) {
      chunks.push(missing.slice(i, i + CHUNK_SIZE));
    }

    const run = async () => {
      for (let i = 0; i < chunks.length; i += MAX_PARALLEL) {
        const batch = chunks.slice(i, i + MAX_PARALLEL);
        const results = await Promise.all(
          batch.map(async (chunk) => {
            try {
              const response = await activitiesApi.getHrvForMultipleActivities(chunk);
              return {
                chunk,
                data: (response?.hrv_data || {}) as Record<string, unknown>,
                failed: false,
              };
            } catch {
              return { chunk, data: {} as Record<string, unknown>, failed: true };
            }
          }),
        );
        if (requestId.current !== currentRequest) return;
        results.forEach(({ chunk, data, failed }) => {
          chunk.forEach((activityId) => {
            if (failed) {
              next[activityId] = null;
              return;
            }
            const value = lastNightAvg(data[activityId]);
            hrvCache.set(activityId, value);
            next[activityId] = value;
          });
        });
        setHrvData({ ...next });
      }
      if (requestId.current === currentRequest) setIsLoadingHrv(false);
    };

    void run();
    return undefined;
  }, [activities]);

  return { hrvData, isLoadingHrv };
}
