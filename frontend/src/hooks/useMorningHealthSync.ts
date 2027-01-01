"use client";

import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@/utils/api";
import { todayKeys } from "@/hooks/useTodayDashboard";
import type { MorningHealthBasis } from "@/types/today";

export type MorningHealthPhase = "idle" | "syncing" | "done" | "failed";

function localToday() {
  const now = new Date();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}-${month}-${day}`;
}

export function useMorningHealthSync(basis?: MorningHealthBasis, asOf?: string) {
  const queryClient = useQueryClient();
  const [phase, setPhase] = useState<MorningHealthPhase>("idle");
  const needsSync = Boolean(basis?.needs_sync) && (!asOf || asOf === localToday());

  useEffect(() => {
    if (!needsSync || phase !== "idle") return undefined;
    let cancelled = false;
    let timer = 0;

    const finish = async (next: MorningHealthPhase) => {
      if (cancelled) return;
      setPhase(next);
      await queryClient.invalidateQueries({ queryKey: todayKeys.all });
    };

    const poll = async (jobId: string) => {
      const status = await api.getSyncStatus(jobId);
      if (cancelled) return;
      if (status.status === "completed") {
        await finish("done");
        return;
      }
      if (status.status === "failed" || status.status === "not_found" || status.status === "stopped" || status.status === "cancelled") {
        await finish("failed");
        return;
      }
      timer = window.setTimeout(() => {
        void poll(jobId);
      }, 2000);
    };

    setPhase("syncing");
    void api.syncRecentHealth()
      .then((started) => {
        if (!started?.job_id) {
          void finish("failed");
          return;
        }
        void poll(started.job_id);
      })
      .catch(() => {
        void finish("failed");
      });

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [needsSync, phase, queryClient]);

  return { phase, waiting: needsSync && phase !== "done" && phase !== "failed" };
}
