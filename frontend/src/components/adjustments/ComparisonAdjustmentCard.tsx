"use client";

import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { InfoTooltip } from "@/components/ui/InfoTooltip";

interface AdjustmentPayload {
  activity_id: string;
  observed_value: number | null;
  adjusted_value: number | null;
  adjustment_type?: string;
  requested_adjustment_type?: string;
  exclusion_reasons: string[];
  observed_pace_s_per_km: number | null;
  coverage: number;
  confidence: string;
  error?: string;
  model_version?: string;
}

interface BatchPayload {
  adjustment_type: string;
  model_version: string;
  results: AdjustmentPayload[];
}

interface OverviewPayload {
  model_version: string;
  updated_for?: string;
}

const MODES = [
  ["observed", "Observerte verdier"],
  ["temperature", "Temperaturjustert"],
  ["grade", "Terrengjustert"],
  ["combined", "Kombinert justert"],
] as const;

async function fetchOverview(signal: AbortSignal): Promise<OverviewPayload> {
  const response = await fetch("/api/analysis/adjustments/overview", { signal });
  if (!response.ok) {
    throw new Error("Kunne ikke hente modellversjon");
  }
  return response.json() as Promise<OverviewPayload>;
}

async function fetchAdjustments(
  activityIds: string[],
  adjustmentType: string,
  referenceTemperatureC: number,
  signal: AbortSignal,
): Promise<BatchPayload> {
  const params = new URLSearchParams({
    activity_ids: activityIds.join(","),
    adjustment_type: adjustmentType,
    reference_temperature_c: String(referenceTemperatureC),
  });
  const response = await fetch(`/api/analysis/adjustments/activities?${params.toString()}`, { signal });
  if (!response.ok) {
    throw new Error("Kunne ikke hente justeringer");
  }
  return response.json() as Promise<BatchPayload>;
}

export function ComparisonAdjustmentCard({ activityIds }: { activityIds: string[] }) {
  const [mode, setMode] = useState<(typeof MODES)[number][0]>("observed");
  const ids = useMemo(() => activityIds.filter(Boolean), [activityIds]);
  const adjusted = mode !== "observed" && ids.length > 0;
  const overview = useQuery({
    queryKey: ["adjustments", "overview"],
    enabled: adjusted,
    staleTime: 5 * 60 * 1000,
    queryFn: ({ signal }) => fetchOverview(signal),
  });
  const modelVersion = overview.data?.model_version ?? "unknown";
  const dataVersion = overview.data?.updated_for ?? "unknown";
  const query = useQuery({
    queryKey: ["adjustments", "batch", ids, mode, 10, modelVersion, dataVersion],
    enabled: adjusted && overview.isSuccess,
    staleTime: 5 * 60 * 1000,
    queryFn: ({ signal }) => fetchAdjustments(ids, mode, 10, signal),
  });

  const rows = mode === "observed" ? [] : query.data?.results ?? [];
  const adjustedMissing = mode !== "observed" && rows.some((row) => row.adjusted_value == null);
  const loading = adjusted && (overview.isLoading || query.isLoading);

  return (
    <section className="rounded-lg border border-slate-200 p-3 text-sm">
      <div className="flex flex-wrap gap-2">
        {MODES.map(([id, label]) => (
          <button key={id} type="button" className={`rounded px-2 py-1 ${mode === id ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => setMode(id)}>
            {label}
          </button>
        ))}
      </div>
      <p className="mt-2 text-slate-600">
        {mode === "observed" ? "Observerte verdier." : "Justerte verdier vises bare når aktiviteten har gyldig korreksjon for valgt type."}
        {" "}
        <InfoTooltip metric="adjustment_combined_hr" />
      </p>
      {loading ? <p className="mt-1">Henter justeringer…</p> : null}
      {mode !== "observed" && (overview.isError || query.isError) ? (
        <p className="mt-1 text-amber-900">
          Justeringene kunne ikke hentes.
          {" "}
          <button
            type="button"
            className="underline"
            onClick={() => {
              void overview.refetch();
              void query.refetch();
            }}
          >
            Prøv igjen
          </button>
        </p>
      ) : null}
      {mode !== "observed" && !loading && rows.length === 0 && !overview.isError && !query.isError ? <p className="mt-1">Ingen aktiviteter å justere.</p> : null}
      {adjustedMissing ? <p className="mt-1 text-amber-900">Minst én aktivitet mangler gyldig justering. Øvrige gyldige aktiviteter vises fortsatt.</p> : null}
      {mode === "observed" ? null : (
        <table className="mt-2 min-w-full text-left text-sm">
          <thead>
            <tr className="border-b text-slate-600">
              <th className="py-1 pr-3">Aktivitet</th>
              <th className="py-1 pr-3">Observert puls</th>
              <th className="py-1 pr-3">Justert puls</th>
              <th className="py-1 pr-3">Observert tempo</th>
              <th className="py-1">Konfidens</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const typeOk = !row.requested_adjustment_type || row.requested_adjustment_type === mode;
              const adjustedValue = typeOk && row.adjusted_value != null && row.adjustment_type === mode ? row.adjusted_value : null;
              return (
                <tr key={row.activity_id} className="border-b border-slate-100">
                  <td className="py-1 pr-3">{row.activity_id}</td>
                  <td className="py-1 pr-3">{row.error ? "—" : row.observed_value ?? "—"}</td>
                  <td className="py-1 pr-3">{adjustedValue == null ? "Utilgjengelig" : adjustedValue.toFixed(1)}</td>
                  <td className="py-1 pr-3">{row.observed_pace_s_per_km == null ? "—" : `${Math.round(row.observed_pace_s_per_km)} s/km`}</td>
                  <td className="py-1">{row.error || row.confidence || "INSUFFICIENT"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}
