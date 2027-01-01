"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/utils/api";
import type { LastSyncResponse } from "@/types/syncJob";

export const lastSyncKeys = {
  all: ["sync", "last"] as const,
};

export function useLastSync() {
  return useQuery({
    queryKey: lastSyncKeys.all,
    queryFn: () => api.getLastSync() as Promise<LastSyncResponse>,
    staleTime: 15_000,
  });
}
