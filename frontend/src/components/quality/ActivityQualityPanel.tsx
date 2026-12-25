"use client";

import { useEffect, useState } from "react";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { ErrorState, LoadingState } from "@/components/ui/PagePrimitives";
import { api } from "@/utils/api";
import { reasonLabel, statusLabel } from "@/utils/statusLabels";

export function ActivityQualityPanel({ activityId, autoLoad = false }: { activityId: string; autoLoad?: boolean }) {
  const [payload, setPayload] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await api.getDataQualityActivity(activityId);
      setPayload(result as Record<string, unknown>);
    } catch {
      setError("Kunne ikke laste aktivitetsdiagnostikk.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (autoLoad) void load();
    // Last på nytt når aktiviteten endres.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activityId, autoLoad]);

  const heartRate = (payload?.heart_rate || {}) as Record<string, unknown>;
  const gps = (payload?.gps || {}) as Record<string, unknown>;
  const lock = (heartRate.cadence_lock || {}) as Record<string, unknown>;
  const intervals = (lock.intervals || []) as Array<Record<string, unknown>>;

  return (
    <section className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
      <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Datakvalitet</p>
      <h2 className="mt-1 text-lg font-semibold text-slate-900">
        Puls- og GPS-kvalitet
        <InfoTooltip metric="observed_hr_coverage" />
        <InfoTooltip metric="possible_cadence_lock" />
      </h2>
      <p className="mt-2 text-sm text-slate-600">
        Detaljert serieanalyse kjøres bare når du ber om det. Originale målinger endres ikke.
      </p>
      {!autoLoad ? (
        <button
          type="button"
          className="mt-3 rounded-md bg-slate-900 px-3 py-1.5 text-sm text-white"
          onClick={load}
          disabled={loading}
        >
          {loading ? "Analyserer…" : "Undersøk sensorkvalitet"}
        </button>
      ) : null}
      {loading ? <LoadingState label="Undersøker sensorkvalitet…" /> : null}
      {error ? <ErrorState title={error} onRetry={() => { void load(); }} /> : null}
      {payload ? (
        <div className="mt-3 space-y-1 text-sm text-slate-700">
          {payload.series_available ? (
            <>
              <p>Pulsstatus: {statusLabel(String(heartRate.status || ""))}</p>
              <p>Observert pulsdekning: {formatRatio(heartRate.observed_time_coverage)}</p>
              <p>Interpolert dekning: {formatRatio(heartRate.interpolated_time_coverage)}</p>
              <p>GPS-status: {statusLabel(String(gps.status || ""))}</p>
              <p>Kadenslåsing: {statusLabel(String(lock.status || "INSUFFICIENT_EVIDENCE"))}</p>
              {intervals.length ? (
                <ul className="list-disc pl-5">
                  {intervals.map((interval) => (
                    <li key={`${interval.start_elapsed_s}-${interval.end_elapsed_s}`}>
                      {String(interval.start_elapsed_s)}–{String(interval.end_elapsed_s)} s
                    </li>
                  ))}
                </ul>
              ) : null}
              <details className="mt-2">
                <summary className="cursor-pointer text-xs text-slate-500">Tekniske detaljer</summary>
                <p className="mt-1 text-xs">{reasonLabel(String(heartRate.reason || gps.reason || ""))}</p>
              </details>
            </>
          ) : (
            <p>Ingen detaljert serie er lagret for denne aktiviteten.</p>
          )}
        </div>
      ) : null}
    </section>
  );
}

function formatRatio(value: unknown) {
  if (typeof value !== "number") return "ukjent";
  return `${(value * 100).toFixed(1).replace(".", ",")} %`;
}
