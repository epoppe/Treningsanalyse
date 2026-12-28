"use client";

import { useCallback } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useAppDispatch } from "@/store/hooks";
import { useSyncListener } from "@/hooks/useSyncListener";
import { todayKeys } from "@/hooks/useTodayDashboard";
import { whatChangedKeys } from "@/hooks/useDashboard";
import { todayApi } from "@/dashboard/todayApi";
import { refreshActivitiesAfterSync } from "@/utils/syncRefresh";
import { activityKeys } from "@/hooks/useActivityQueries";
import { invalidateAfterSync } from "@/lib/queryInvalidation";
import type { SyncJobStatusResponse } from "@/types/syncJob";
import { useCockpitSync } from "@/components/cockpit/CockpitSyncProvider";

export function SyncRefreshBridge() {
  const queryClient = useQueryClient();
  const dispatch = useAppDispatch();
  const { pushToast, setPostSyncSummary, setLastWhatChanged } = useCockpitSync();

  const handleSyncComplete = useCallback(
    async (status?: SyncJobStatusResponse) => {
      if (status) {
        refreshActivitiesAfterSync(dispatch, status);
      }

      queryClient.invalidateQueries({ queryKey: activityKeys.all });
      queryClient.invalidateQueries({ queryKey: activityKeys.latest() });
      queryClient.invalidateQueries({ queryKey: todayKeys.all });

      try {
        const delta = await todayApi.whatChanged(true, false);
        setLastWhatChanged(delta);
        if (delta.recommendation_changed) {
          pushToast({
            title: "Ny treningsanbefaling etter oppdatering",
            description: delta.summary,
            tone: "warning",
          });
        } else {
          pushToast({
            title: "Data oppdatert — anbefalingen er uendret",
            description: delta.summary,
            tone: "info",
          });
        }
        queryClient.setQueryData(whatChangedKeys.latest(false), delta);

        const result = status?.result as Record<string, unknown> | undefined;
        const syncedIds = (result?.synced_activity_ids as string[] | undefined) ?? [];
        if (syncedIds.length > 0) {
          const summary = await todayApi.postSyncSummary(syncedIds[0]);
          setPostSyncSummary(summary);
        } else {
          setPostSyncSummary(null);
        }
      } catch {
        pushToast({
          title: "Data oppdatert",
          description: "Kunne ikke hente endringsoppsummering.",
          tone: "info",
        });
      }

      invalidateAfterSync(queryClient);
    },
    [dispatch, pushToast, queryClient, setLastWhatChanged, setPostSyncSummary],
  );

  useSyncListener(handleSyncComplete);
  return null;
}
