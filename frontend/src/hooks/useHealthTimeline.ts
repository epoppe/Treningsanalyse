import { useQuery } from "@tanstack/react-query";
import { api } from "@/utils/api";
import type { TimelineResponse } from "@/lib/nightDay";

export const healthTimelineKeys = {
  all: ["health", "timeline"] as const,
  detail: (mode: string, day: string, timeZone: string, tracks: string) =>
    [...healthTimelineKeys.all, mode, day, timeZone, tracks] as const,
};

export function useHealthTimeline(mode: "night" | "day", day: string, timeZone: string, tracks: string[]) {
  const trackKey = tracks.join(",");
  return useQuery({
    queryKey: healthTimelineKeys.detail(mode, day, timeZone, trackKey),
    queryFn: ({ signal }) => api.getHealthTimeline(mode, day, timeZone, trackKey, signal) as Promise<TimelineResponse>,
    enabled: Boolean(day),
    staleTime: 10 * 60 * 1000,
    retry: 1,
  });
}
