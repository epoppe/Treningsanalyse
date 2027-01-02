"use client";

import { useCallback, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@/utils/api";
import { lastSyncKeys, useLastSync } from "@/hooks/useLastSync";
import { formatLastSyncLabel } from "@/utils/lastSyncFormat";
import { messageFromApiError } from "@/utils/httpErrorMessage";
import { todayKeys } from "@/hooks/useTodayDashboard";
import { invalidateAfterSync } from "@/lib/queryInvalidation";
import type { SyncJobStatusResponse } from "@/types/syncJob";

const POLL_MS = 2000;
const MAX_POLL_ERRORS = 15;
const MAX_WAIT_TICKS = 900;
const MAX_START_RETRIES = 4;

type SyncPhase = "idle" | "syncing" | "success" | "error";

function sleep(ms: number) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function jobErrorMessage(status: SyncJobStatusResponse): string {
  const category = status.result?.error_category || status.result?.sync_status;
  if (category === "RATE_LIMITED") return "Garmin ber oss vente. Prøv igjen senere.";
  if (category === "AUTH_REQUIRED") return "Koble til Garmin på nytt, og prøv igjen.";
  if (category === "NETWORK_ERROR") return "Forbindelsen til Garmin ble brutt. Sjekk nettet og prøv igjen.";
  if (category === "TIMEOUT") return "Garmin svarte ikke i tide. Prøv igjen senere.";
  if (typeof status.error === "string" && status.error.trim()) return status.error;
  if (typeof status.result?.message === "string" && status.result.message.trim()) return status.result.message;
  if (typeof status.message === "string" && status.message.trim()) return status.message;
  return "Synkroniseringen feilet. Prøv igjen.";
}

function startErrorMessage(error: unknown): string {
  const status = (error as { response?: { status?: number } })?.response?.status;
  const detail = messageFromApiError(error);
  if (status === 409) return "En synkronisering kjører allerede. Vent til den er ferdig, og prøv igjen.";
  if (status === 422) return detail;
  if (status === 429) return "Garmin ber oss vente. Prøv igjen senere.";
  if (status === 503) {
    return detail && !detail.startsWith("Request failed")
      ? detail
      : "Kunne ikke starte synkronisering akkurat nå. Vent litt og prøv igjen.";
  }
  if (detail.startsWith("Request failed with status code")) {
    return "Kunne ikke starte synkronisering. Prøv igjen om litt.";
  }
  return detail;
}

function isActive(status: SyncJobStatusResponse): boolean {
  return status.is_active === true || status.status === "processing" || status.status === "queued";
}

export function SyncNowBar() {
  const queryClient = useQueryClient();
  const lastSync = useLastSync();
  const [phase, setPhase] = useState<SyncPhase>("idle");
  const [message, setMessage] = useState<string | null>(null);
  const runningRef = useRef(false);

  const refreshAfterSync = useCallback(async (status: SyncJobStatusResponse) => {
    window.dispatchEvent(new CustomEvent("syncCompleted", { detail: { jobId: status.job_id, status } }));
    invalidateAfterSync(queryClient);
    await queryClient.invalidateQueries({ queryKey: lastSyncKeys.all });
    await queryClient.invalidateQueries({ queryKey: todayKeys.all });
    await queryClient.refetchQueries({ queryKey: lastSyncKeys.all });
  }, [queryClient]);

  const waitForJob = useCallback(async (jobId: string): Promise<SyncJobStatusResponse> => {
    let consecutiveErrors = 0;
    for (let tick = 0; tick < MAX_WAIT_TICKS; tick += 1) {
      try {
        const status = await api.getSyncStatus(jobId);
        consecutiveErrors = 0;
        if (isActive(status)) {
          setMessage(status.message || "Synkroniserer fra Garmin…");
          await sleep(POLL_MS);
          continue;
        }
        return status;
      } catch {
        consecutiveErrors += 1;
        if (consecutiveErrors >= MAX_POLL_ERRORS) {
          throw new Error("Kunne ikke hente synkroniseringsstatus. Sjekk at backend kjører.");
        }
        await sleep(POLL_MS);
      }
    }
    throw new Error("Synkroniseringen tok for lang tid. Prøv igjen senere.");
  }, []);

  const waitForIdleLock = useCallback(async () => {
    for (let tick = 0; tick < MAX_WAIT_TICKS; tick += 1) {
      try {
        const lock = await api.getSyncLock();
        if (!lock.locked) return;
        if (lock.owner) {
          setMessage("En synkronisering kjører allerede. Venter til den er ferdig…");
          const status = await waitForJob(lock.owner);
          if (status.status === "failed") {
            throw new Error(jobErrorMessage(status));
          }
          return;
        }
      } catch (error) {
        if (error instanceof Error && error.message.startsWith("Synkroniseringen")) throw error;
        if (error instanceof Error && !("response" in error)) throw error;
      }
      await sleep(POLL_MS);
    }
    throw new Error("En annen synkronisering tar for lang tid. Prøv igjen senere.");
  }, [waitForJob]);

  const startNewActivities = useCallback(async () => {
    let lastError: unknown;
    for (let attempt = 0; attempt < MAX_START_RETRIES; attempt += 1) {
      try {
        return await api.syncNewActivities() as { job_id?: string; message?: string };
      } catch (error) {
        lastError = error;
        const status = (error as { response?: { status?: number } })?.response?.status;
        if (status !== 503 && status !== 409) throw error;
        setMessage("Venter på at synkroniseringen skal bli ledig…");
        await waitForIdleLock();
      }
    }
    throw lastError;
  }, [waitForIdleLock]);

  const startSync = useCallback(async () => {
    if (runningRef.current) return;
    runningRef.current = true;
    setPhase("syncing");
    setMessage("Starter synkronisering…");
    try {
      await waitForIdleLock();
      const started = await startNewActivities();
      if (!started?.job_id) {
        setPhase("error");
        setMessage(started?.message || "Serveren returnerte ikke jobb-id. Prøv igjen.");
        return;
      }
      const status = await waitForJob(started.job_id);
      if (status.status === "completed") {
        await refreshAfterSync(status);
        setPhase("success");
        setMessage("Synkroniseringen er fullført. Anbefalingen oppdateres med ferske data.");
        return;
      }
      setPhase("error");
      setMessage(jobErrorMessage(status));
    } catch (error) {
      setPhase("error");
      setMessage(error instanceof Error && !("response" in error) ? error.message : startErrorMessage(error));
    } finally {
      runningRef.current = false;
    }
  }, [refreshAfterSync, startNewActivities, waitForIdleLock, waitForJob]);

  const lastLabel = lastSync.isError
    ? "Kunne ikke hente tidspunkt for siste synkronisering."
    : lastSync.isLoading
      ? "Henter tidspunkt for siste synkronisering…"
      : formatLastSyncLabel(lastSync.data?.last_successful_at);

  const syncing = phase === "syncing";

  return (
    <section
      className="border-t border-slate-200 bg-slate-50 px-3 py-2 md:px-4"
      aria-label="Synkronisering"
    >
      <div className="mx-auto flex max-w-6xl flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <p className="text-sm font-medium text-slate-900" data-testid="last-sync-label">
            {lastLabel}
          </p>
          {message ? (
            <p
              className={`mt-0.5 text-sm ${phase === "error" ? "text-rose-800" : "text-slate-600"}`}
              role={phase === "error" ? "alert" : "status"}
            >
              {message}
            </p>
          ) : null}
        </div>
        <button
          type="button"
          onClick={() => { void startSync(); }}
          disabled={syncing}
          aria-busy={syncing}
          className="inline-flex min-h-10 shrink-0 items-center justify-center rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-400"
        >
          {syncing ? "Synkroniserer…" : "Synkroniser nå"}
        </button>
      </div>
    </section>
  );
}
